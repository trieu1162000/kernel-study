# SDD: Block I/O Hot Paths and Slot State Machine

Feature Software Design Document covering the 16-byte slot table, sleeping
bit-wait slot locking, per-CPU hot statistics, read/write/discard hot paths,
and swap-slot-free notification at `Linux v7.4-rc2-24879-g19ccdec18fd3`
(`19ccdec18fd37b0d8444f1eccf231f2e344450a2`). Primary sources:
`drivers/block/zram/zram_drv.h` and `drivers/block/zram/zram_drv.c`.

## 1. Design Goal and Trade-offs

Block I/O executes synchronously on the caller's thread for RAM-backed slots,
so per-slot metadata density and low lock contention dominate scalability:

- **16-byte slot density**: packing handle, byte length, flags, access time,
  and a sleeping bit-wait lock into two `unsigned long` words keeps metadata
  overhead at 0.39% of logical capacity (4 KiB pages on 64-bit kernels).
- **Bit-wait lock vs. `struct mutex`**: a full `mutex` per slot would more than
  double `zram_table_entry` size. `wait_on_bit_lock()` /
  `clear_and_wake_up_bit()` reuses one bit inside `attr.flags` at zero extra
  storage cost, while allowing `slot_lock()` owners to sleep during
  decompression or `zs_store()`.
- **Compression outside `slot_lock()`, `zs_store()` inside `slot_lock()`**:
  checking `zram_can_store_page()` before compressing rejects over-limit writes
  early. Compressing outside `slot_lock()` keeps CPU-heavy work off contended
  slots, while calling `zs_store()` inside `slot_lock()` guarantees the
  embedded `struct zs_handle` is never mutated concurrently with `slot_free()`.
- **Per-CPU hot counters (`zram_pcpu_stats`)**: moving the six counters
  updated on every store and free off shared `atomic64_t` fields prevents
  cacheline bouncing during concurrent swap frees (`16f768dea59e`).

## 2. Data Structures and Bit/Memory Layout

```text
struct zram_table_entry (16 bytes on 64-bit, PAGE_SHIFT = 12, ZRAM_FLAG_SHIFT = 13)

Word 0 (offset 0, 64 bits): union
+------------------------------------------------------------------------+
| struct zs_handle handle  (when !ZRAM_SAME && !ZRAM_WB)                 |
| unsigned long element    (when ZRAM_SAME, repeated word fill pattern)  |
| unsigned long blk_idx    (when ZRAM_WB, backing block index)           |
+------------------------------------------------------------------------+

Word 1 (offset 8, 64 bits): union { unsigned long __lock; struct attr attr; }

  64-bit Little-Endian (ZRAM_ENTRY_LOCK_BIT = ZRAM_ENTRY_LOCK = 14):
  63                           32 31             22 21  13 12           0
  +------------------------------+-----------------+------+--------------+
  |         attr.ac_time         |   (unused u32)  |flags |  size (13b)  |
  +------------------------------+-----------------+------+--------------+
                                                    ^
                                     bit 14 = ZRAM_ENTRY_LOCK

  64-bit Big-Endian (ZRAM_ENTRY_LOCK_BIT = ZRAM_ENTRY_LOCK + 32 = 46):
  63             54 53  45 44           32 31                           0
  +----------------+------+---------------+------------------------------+
  |   (unused u32) |flags |  size (13b)   |         attr.ac_time         |
  +----------------+------+---------------+------------------------------+
                    ^
     bit 46 = ZRAM_ENTRY_LOCK_BIT (shifted so bit-lock hits attr.flags)
```

Exact flag positions (`enum zram_pageflags`, `zram_drv.h:40`):

| Flag | Bit (4 KiB page) | Category | Meaning |
| --- | ---: | --- | --- |
| `ZRAM_SAME` | 13 | Storage state | Page filled with repeated `element` word (zero bytes in `zsmalloc`) |
| `ZRAM_ENTRY_LOCK` | 14 | Synchronization | Bit-wait lock bit (shifted `+32` on 64-bit big-endian) |
| `ZRAM_WB` | 15 | Storage state | Payload stored at `blk_idx` on `backing_dev` |
| `ZRAM_PP_SLOT` | 16 | Post-processing | Selected in `zram_pp_ctl`, cleared on access or free |
| `ZRAM_HUGE` | 17 | Storage state / marker | Incompressible `PAGE_SIZE` entry (retained as marker after `ZRAM_WB`) |
| `ZRAM_IDLE` | 18 | Access tracking | Marked idle, cleared on read, write, or recompress |
| `ZRAM_INCOMPRESSIBLE` | 19 | Post-processing | Highest-priority compressor failed to save a size class |
| `ZRAM_COMP_PRIORITY_BIT1/2` | 20–21 | Metadata | 2-bit compressor priority index (`0..3`) |

## 3. Protocol, Control Flow, and State Transitions

### Slot Storage State Machine

```mermaid
stateDiagram-v2
    [*] --> EMPTY
    EMPTY --> SAME : write same-fill
    EMPTY --> COMPRESSED : write comp_len < huge
    EMPTY --> HUGE : write comp_len >= huge
    COMPRESSED --> COMPRESSED : overwrite / recompress
    COMPRESSED --> SAME : overwrite same-fill
    COMPRESSED --> HUGE : overwrite huge
    HUGE --> COMPRESSED : overwrite / recompress
    HUGE --> SAME : overwrite same-fill
    COMPRESSED --> WB : writeback complete
    HUGE --> WB : writeback complete (keeps HUGE)
    SAME --> EMPTY : slot_free / discard / notify
    COMPRESSED --> EMPTY : slot_free / discard / notify
    HUGE --> EMPTY : slot_free / discard / notify
    WB --> EMPTY : slot_free / overwrite / discard
```

*Figure 1: Storage state transitions for one `zram_table_entry`. An `EMPTY` slot has `handle.obj == 0` with both `ZRAM_SAME` and `ZRAM_WB` clear. A `ZRAM_SAME` slot can legitimately store `element == 0` (all-zero page), so readers always test `ZRAM_SAME` before `zs_handle_is_allocated()`.*

### Write Path

```mermaid
sequenceDiagram
    autonumber
    participant BLK as Block Layer
    participant DRV as zram_drv
    participant CMP as zcomp
    participant TBL as Slot Table
    participant ZS as zsmalloc

    BLK->>DRV: zram_submit_bio(REQ_OP_WRITE)
    DRV->>DRV: page_same_filled()
    alt Same-element page
        DRV->>TBL: slot_lock(index)
        DRV->>TBL: slot_free(index)
        DRV->>TBL: set ZRAM_SAME, element, accessed
        DRV->>TBL: slot_unlock(index)
    else Normal page
        DRV->>DRV: zram_can_store_page()
        DRV->>CMP: zcomp_cstrm_get(comps[0])
        DRV->>CMP: zcomp_compress(mem, comp_len)
        alt comp_len >= huge_class_size
            DRV->>CMP: zcomp_cstrm_put(zstrm)
            DRV->>TBL: slot_lock(index)
            DRV->>TBL: slot_free(index)
            DRV->>ZS: zs_store(handle, src, PAGE_SIZE)
            DRV->>TBL: set ZRAM_HUGE, size, accessed
            DRV->>TBL: slot_unlock(index)
        else Compressible page
            DRV->>TBL: slot_lock(index)
            DRV->>TBL: slot_free(index)
            DRV->>ZS: zs_store(handle, buffer, comp_len)
            DRV->>CMP: zcomp_cstrm_put(zstrm)
            DRV->>TBL: set size, mark_slot_accessed
            DRV->>TBL: slot_unlock(index)
        end
        DRV->>DRV: zram_stat_add(pcpu_stats)
    end
    DRV->>BLK: bio_endio()
```

*Figure 2: Write path (`zram_drv.c:2807-2831`, `2344-2402`). Compression executes outside `slot_lock()`, while `zs_store()` writes directly into `&zram->table[index].handle` under `slot_lock()`. Partial writes invoke `zram_bvec_write_partial()` for a page-aligned read-modify-write cycle.*

### Read Path

```mermaid
sequenceDiagram
    autonumber
    participant BLK as Block Layer
    participant DRV as zram_drv
    participant TBL as Slot Table
    participant ZS as zsmalloc
    participant CMP as zcomp
    participant BDEV as Backing Dev
    participant WQ as Workqueue

    BLK->>DRV: zram_submit_bio(REQ_OP_READ)
    DRV->>TBL: slot_lock(index)
    DRV->>TBL: mark_slot_accessed(index)
    alt ZRAM_WB is set
        DRV->>TBL: read blk_idx
        DRV->>TBL: slot_unlock(index)
        DRV->>BDEV: read_from_bdev(blk_idx, parent)
        BDEV-->>DRV: zram_async_read_endio()
        alt compressed_wb == true
            DRV->>WQ: queue zram_deferred_decompress
            WQ->>CMP: decompress_bdev_page()
            WQ->>BLK: bio_endio(parent)
        else compressed_wb == false
            DRV->>BLK: bio_endio(parent)
        end
    else In-RAM slot
        alt ZRAM_SAME or unallocated
            DRV->>DRV: read_same_filled_page()
        else ZRAM_HUGE
            DRV->>ZS: read_incompressible_page()
        else Compressed slot
            DRV->>ZS: zs_obj_read_sg_begin(handle, sg)
            DRV->>CMP: zcomp_dstrm_get(mode)
            DRV->>CMP: zcomp_decompress(sg, size, dst)
            DRV->>CMP: zcomp_dstrm_put(mode)
            DRV->>ZS: zs_obj_read_sg_end(handle)
        end
        DRV->>TBL: slot_unlock(index)
    end
    DRV->>BLK: bio_endio()
```

*Figure 3: Read path (`zram_drv.c:2780-2805`, `2243-2266`, `2169-2196`). `mark_slot_accessed()` runs inside the existing `slot_lock()` section (`b1619aa8a711`). Compressed reads call `zs_obj_read_sg_begin()` before `zcomp_dstrm_get()`, while `ZRAM_WB` reads unlock before issuing backing-device I/O.*

### Cleanup, Discard, and Swap Free Notification

- **`slot_free()` (`zram_drv.c:2085`)**: clears `ac_time`, `ZRAM_IDLE`,
  `ZRAM_INCOMPRESSIBLE`, `ZRAM_PP_SLOT`, and compression priority. Subtracts
  `ZRAM_STAT_HUGE_PAGES` only when `ZRAM_HUGE` is set and `ZRAM_WB` is clear.
  Releases `blk_idx` for `ZRAM_WB`, decrements `SAME_PAGES` for `ZRAM_SAME`, or
  calls `zs_free()` when `zs_handle_is_allocated()` is true, then decrements
  `PAGES_STORED` and zeroes `element` and `size`.
- **`zram_bio_discard()` (`zram_drv.c:2742`)**: skips any unaligned head
  fragment because storage is managed at `PAGE_SIZE` granularity, frees each
  whole page under `slot_lock()`, and increments per-CPU `NOTIFY_FREE`.
- **`zram_slot_free_notify()` (`zram_drv.c:2857`)**: runs when the swap layer
  releases a slot (potentially in atomic context), so it uses
  `slot_trylock()`. On contention it increments `stats.miss_free` and returns.

## 4. Concurrency, Locking, and Interleaving Timelines

```text
CPU 0 (zram_write_page, index=42)       CPU 1 (zram_slot_free_notify, index=42)
--------------------------------------  ---------------------------------------
zram_can_store_page() -> true
zcomp_cstrm_get()
zcomp_compress()  [outside slot_lock]
slot_lock(42)     [sets lock bit]
  slot_free(42)                         atomic64_inc(notify_free)
                                        slot_trylock(42) -> false (bit busy!)
                                        atomic64_inc(miss_free)
                                        return  [leaves slot untouched]
  zs_store(&table[42].handle, ...)
  set_slot_size(42, comp_len)
  mark_slot_accessed(42)
slot_unlock(42)
```

Because `zram_slot_free_notify()` is advisory (the swap layer owns slot reuse
and will overwrite index 42 on the next swap-out), returning immediately on
`slot_trylock()` contention keeps the atomic caller non-blocking at the cost of
temporarily retaining stale compressed bytes until overwrite or discard.

## 5. Invariants and Historical Fault Lines

- `ZRAM_ENTRY_LOCK_BIT` must land inside `attr.flags` on both little-endian
  and 64-bit big-endian targets (`a8b5875741d4`).
- Slot indexes use `unsigned long` across `zram_drv.c` to prevent overflow on
  large disks (`184bf187c45b`).
- `zs_store()` runs under `slot_lock()` (`70fa04832b4a`) after checking
  `zram_can_store_page()` (`04a608b16a0b`).
- `mark_slot_accessed()` sits inside existing `slot_lock()` regions in
  `zram_read_page()`, `write_same_filled_page()`, `write_incompressible_page()`,
  and `zram_write_page()` (`b1619aa8a711`).
- Hot counters in `zram_pcpu_stats` use `u64_stats_update_begin/end()` on
  writers and `u64_stats_fetch_begin/retry()` on readers (`16f768dea59e`).
