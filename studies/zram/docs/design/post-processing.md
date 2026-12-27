# SDD: Two-Phase Post-Processing, Recompression, and Writeback

Feature Software Design Document covering idle tracking, `zram_pp_ctl`
size-bucketed scanning, multi-algorithm recompression, batched async writeback,
and `bitmap_cursor` allocation at `Linux v7.4-rc2-24879-g19ccdec18fd3`
(`19ccdec18fd37b0d8444f1eccf231f2e344450a2`). Primary source:
`drivers/block/zram/zram_drv.c`.

## 1. Design Goal and Trade-offs

Recompression and backing-device writeback scan potentially millions of slots
while concurrent block I/O continues. Holding `slot_lock()` across an entire
scan or across slow block writes would stall foreground swap traffic. `zram`
separates these operations into two phases:

- **Phase 1 (scan) vs. Phase 2 (process)**: scanning briefly locks each slot,
  tags candidates with `ZRAM_PP_SLOT`, places them into size buckets, and
  releases `slot_lock()`. Phase 2 re-locks one slot at a time and skips any
  entry whose `ZRAM_PP_SLOT` flag was cleared by concurrent access or free.
- **64-byte size bucketing**: grouping slots into `NUM_PP_BUCKETS` buckets
  prioritizes larger compressed objects (highest memory payback per I/O or CPU
  cycle) during bounded `max_pages` or `bd_wb_limit` sweeps.
- **Bounded async writeback batching (`zram_wb_ctl`)**: up to
  `zram->wb_batch_size` (default `32`) preallocated requests keep the backing
  device queue saturated without unbounded bio memory consumption.
- **Circular `bitmap_cursor`**: remembers the last allocated backing-device
  block so repeated `find_next_zero_bit()` calls stay amortized O(1) instead of
  degrading to O(n^2) as the backing device fills (`8c04aed724cd`).

## 2. Data Structures and Memory Layout

```text
struct zram_pp_ctl (zram_drv.c:263)
PP_BUCKET_SIZE_RANGE = 64, NUM_PP_BUCKETS = (PAGE_SIZE / 64) + 1 = 65 (4 KiB)

pp_buckets[64]: [idx 912] -> [idx 407] -> ...  (objects ~4096 B, drained FIRST)
pp_buckets[63]: [idx 122] -> ...               (objects 4032..4095 B)
   ...
pp_buckets[ 1]: [idx  55] -> ...               (objects   64.. 127 B)
pp_buckets[ 0]: [idx  18] -> ...               (objects    1..  63 B, drained LAST)

Backing-device bitmap (zram->bitmap, length = zram->nr_pages)
  [1 1 1 1 1 1 0 1 1 1 | 0 0 1 0 0 0 0 ... 0]
                         ^
                   bitmap_cursor (search resumes here, wraps to [0..cursor))
```

Key structs:

- `struct zram_wb_ctl` (`zram_drv.c:522`): `idle_reqs`, `done_reqs` (protected
  by `done_lock`), `done_wait`, and `atomic_t num_inflight`. Allocation is
  deferred in `writeback_store()` until parameters validate (`7cf2b28e62e5`).
- `struct zram_wb_req` (`zram_drv.c:533`): embedded `bio`, `bio_vec`, scratch
  `page`, `blk_idx`, and owning `pps` pointer.
- `struct zram_rb_req` (`zram_drv.c:543`): backing-device read wrapper carrying
  `work_struct`, parent `bio` (async) or `error` (sync), `blk_idx`, and
  `index`.

## 3. Protocol, Control Flow, and State Transitions

```mermaid
sequenceDiagram
    autonumber
    participant USR as sysfs
    participant DRV as zram_drv
    participant TBL as Slot Table
    participant PP as zram_pp_ctl
    participant ZSC as zcomp / zsmalloc
    participant WB as zram_wb_ctl / bdev

    USR->>DRV: recompress_store / writeback_store
    DRV->>DRV: down_write(dev_lock)

    rect rgb(245, 245, 245)
        Note over DRV,PP: Phase 1: Scan
        loop index in range
            DRV->>TBL: slot_lock(index)
            alt Matches mode flags
                DRV->>TBL: set ZRAM_PP_SLOT
                DRV->>PP: place_pp_slot(bucket)
            end
            DRV->>TBL: slot_unlock(index)
        end
    end

    rect rgb(240, 245, 250)
        Note over DRV,WB: Phase 2: Process
        loop pps = select_pp_slot(PP)
            alt Recompress path
                DRV->>TBL: slot_lock(index)
                DRV->>TBL: verify ZRAM_PP_SLOT
                DRV->>ZSC: read_from_zspool() -> page
                DRV->>TBL: clear ZRAM_IDLE
                DRV->>ZSC: zcomp_cstrm_get(recomp_cstream)
                DRV->>ZSC: zcomp_compress(comps[prio])
                alt Saves class and below threshold
                    DRV->>ZSC: zs_store(recomp_handle)
                    DRV->>ZSC: zcomp_cstrm_put()
                    DRV->>TBL: slot_free(index)
                    DRV->>ZSC: zs_rebind_handle(handle, recomp_handle)
                else No savings
                    DRV->>ZSC: zcomp_cstrm_put()
                    DRV->>TBL: set ZRAM_INCOMPRESSIBLE (if max prio)
                end
                DRV->>TBL: slot_unlock(index)
            else Writeback path
                DRV->>WB: reserve req + blk_idx (bitmap_cursor)
                DRV->>TBL: slot_lock(index)
                DRV->>TBL: verify ZRAM_PP_SLOT
                DRV->>ZSC: read_from_zspool[_raw]()
                DRV->>TBL: slot_unlock(index)
                DRV->>WB: submit async write bio
                WB-->>DRV: zram_writeback_endio()
                DRV->>DRV: zram_writeback_complete()
            end
        end
    end

    DRV->>WB: wait num_inflight == 0
    DRV->>DRV: up_write(dev_lock)
```

*Figure 1: Two-phase post-processing shared by `recompress_store()` (`zram_drv.c:2597`) and `writeback_store()` (`zram_drv.c:1280`). Holding `dev_lock` for write serializes post-processing operations and exclusively guards `zram->recomp_handle`.*

### Recompression (`recompress_slot()`, `zram_drv.c:2495`)

1. Skips objects already smaller than `threshold`.
2. Decompresses into a temporary `page`, clears `ZRAM_IDLE`, and compresses
   using the singleton `recomp_cstream` of `zram->comps[prio]`.
3. Decrements `num_recomp_pages` even if compression fails to shrink the slot.
4. If `class_index_new >= class_index_old` or `threshold && comp_len_new >=
   threshold`, marks `ZRAM_INCOMPRESSIBLE` when `prio` is the highest
   configured priority and returns.
5. Otherwise stores into `zram->recomp_handle` via `zs_store()`, frees the old
   slot via `slot_free()`, transfers ownership via `zs_rebind_handle()`, sets
   size and priority, and updates per-CPU stats.

### Writeback (`zram_writeback_slots()`, `zram_drv.c:1071`)

1. Calls `zram_reserve_bdev_block()` (`zram_drv.c:831`), which searches
   `[bitmap_cursor, nr_pages)` then wraps to `[0, bitmap_cursor)`, advances
   `bitmap_cursor = blk_idx + 1`, sets the bit, and increments `bd_count`.
2. Copies payload into `req->page` under `slot_lock()` (raw compressed bytes
   via `read_from_zspool_raw()` when `compressed_wb` is enabled, or
   decompressed bytes via `read_from_zspool()`), then unlocks before bio
   submission.
3. `zram_writeback_endio()` appends `req` to `wb_ctl->done_reqs` under
   `done_lock` and wakes `done_wait`.
4. `zram_writeback_complete()` (`zram_drv.c:954`) runs in process context: on
   bio error it calls `zram_account_writeback_rollback()` and releases
   `blk_idx`. On success it re-locks the slot, checks `ZRAM_PP_SLOT` (releasing
   `blk_idx` if invalidated), clears `ZRAM_IDLE`, decrements
   `ZRAM_STAT_HUGE_PAGES` if huge (keeping `ZRAM_HUGE` as a marker for
   deferred decompression), frees the embedded `zs_handle`, writes
   `req->blk_idx`, and sets `ZRAM_WB`.
5. Drains until `wb_ctl->num_inflight == 0`.

### Idle Marking (`mark_slots_idle()`, `zram_drv.c:444`)

`idle_store()` acquires `dev_lock` for read. Writing `all` passes `cutoff = 0`
to mark every allocated slot `ZRAM_IDLE`. Writing an integer age in seconds
(with `CONFIG_ZRAM_TRACK_ENTRY_ACTIME=y`) marks slots with `ac_time` older than
`ktime_get_boottime_seconds() - age_sec`.

## 4. Concurrency, Locking, and Interleaving Timelines

```text
CPU 0 (writeback_store, index=17)       CPU 1 (zram_write_page, index=17)
--------------------------------------  --------------------------------------
Phase 1: slot_lock(17)
  set ZRAM_PP_SLOT
slot_unlock(17)

Phase 2: slot_lock(17)
  verify ZRAM_PP_SLOT == 1
  copy payload -> req->page
slot_unlock(17)
submit write bio (blk_idx = 5)          slot_lock(17)
  [I/O in flight to backing_dev]          slot_free(17)   [clears ZRAM_PP_SLOT]
                                          zs_store(new payload)
                                          mark_slot_accessed(17)
                                        slot_unlock(17)
zram_writeback_complete(req)
  slot_lock(17)
    sees ZRAM_PP_SLOT == 0!
    zram_release_bdev_block(5)          <-- discards stale writeback block
    leaves new data untouched
  slot_unlock(17)
```

Because `dev_lock` write lock prevents any second post-processor from setting
`ZRAM_PP_SLOT` while writeback runs, a cleared `ZRAM_PP_SLOT` unambiguously
means the slot changed after payload capture.

## 5. Invariants and Historical Fault Lines

- `zram_reserve_bdev_block()` updates `bitmap_cursor` to avoid quadratic bitmap
  search as backing utilization grows (`8c04aed724cd`).
- `writeback_store()` prevents queuing duplicate slots in batched writeback
  (`a8869aa1c361`) and avoids modifying const sysfs store buffers
  (`bbaf89558b21`).
- `idle_store()` guards against `age_sec >= uptime` unsigned underflow
  (`59042a88efe1`), and `mark_idle()` was renamed to `mark_slots_idle()`
  (`2aecf1f54969`).
- `zram_writeback_complete()` keeps `ZRAM_HUGE` set after decrementing
  `ZRAM_STAT_HUGE_PAGES` so `compressed_wb` reads know whether to skip
  decompression, and `slot_free()` checks `!ZRAM_WB` before decrementing
  `HUGE_PAGES`.
- `writeback_store()` checks page index bounds strictly (`894913e2d35c`), and
  `zram_wb_ctl` allocation is deferred until arguments parse cleanly
  (`7cf2b28e62e5`).
