# zram Study Roadmap

This six-stage roadmap breaks `zram` and `zsmalloc` into focused learning units
with concrete reading targets, hands-on tasks, and exit criteria. Follow the
stages in order. Every reference targets upstream mainline
`Linux v7.4-rc2-24879-g19ccdec18fd3`
(`19ccdec18fd37b0d8444f1eccf231f2e344450a2`).

For the general process behind these stages, see the
[study methodology](../../../docs/study-methodology.md).

## Stage 1: Environment and User-Space Mental Model

Goal: build and boot a `zram`-enabled kernel, run upstream selftests, and
understand every sysfs and debugfs control before touching implementation code.

- Read:
  - `Documentation/admin-guide/blockdev/zram.rst`
  - `tools/testing/selftests/zram/README` and `zram01.sh`, `zram02.sh`
  - [usage-and-api.md](usage-and-api.md)
  - Figure 1 in [architecture.md](architecture.md)
- Do:
  - Complete Lab 1 and Lab 2 in [labs.md](labs.md).
  - Run `swapon` and `mkfs.ext4` workflows manually inside a `virtme-ng` guest.
- Exit criteria:
  - You can create, configure, measure, and reset `/dev/zram0` from sysfs.
  - You can explain all 9 fields of `mm_stat`, all 4 fields of `io_stat`, and
    all 3 fields of `bd_stat`.
  - You can distinguish `compr_data_size` from `mem_used_total` and explain why
    `same_pages` consume no `zsmalloc` memory.

## Stage 2: Core Data Structures and Locking

Goal: understand how `zram` represents devices, slots, split R/W compression
streams, per-CPU hot stats, embedded `zs_handle`s, and locks before tracing
control flow.

- Read:
  - `drivers/block/zram/Kconfig` and `drivers/block/zram/Makefile`
  - `drivers/block/zram/zram_drv.h`
  - `drivers/block/zram/zcomp.h`
  - `include/linux/zsmalloc.h`
  - [architecture.md](architecture.md) (Figures 2 and 3)
  - [design/lifecycle.md](design/lifecycle.md) and
    [design/io-path.md](design/io-path.md) (bit-layout section)
- Do:
  - Sketch the 16-byte `struct zram_table_entry` layout on 64-bit little-endian
    and big-endian systems, noting the embedded `struct zs_handle`.
  - Compute the metadata table size for a 4 GiB zram device with 4 KiB pages
    (1,048,576 slots x 16 bytes = 16 MiB).
  - Trace which locks can sleep and which execute in atomic context.
- Exit criteria:
  - You can list every bit flag in `enum zram_pageflags` and identify which
    ones are mutually exclusive vs. orthogonal.
  - You can state why `slot_lock()` uses a bit-wait lock instead of a
    `struct mutex` per slot, and why hot counters moved to `zram_pcpu_stats`.
  - You can describe why `struct zs_handle` must never be copied, stacked, or
    placed in a `__packed` struct.

## Stage 3: I/O Hot Paths and Split Compression Streams

Goal: trace every block I/O operation from `zram_submit_bio()` down to
`zcomp_cstrm`/`zcomp_dstrm`, backends, and `zs_store()`/`zs_obj_read_sg_*()`.

- Read:
  - `drivers/block/zram/zram_drv.c`: `slot_free()`, `zram_bio_read()`,
    `zram_bio_write()`, `zram_bio_discard()`, `zram_submit_bio()`,
    `zram_slot_free_notify()`, `zram_read_page()`, `zram_write_page()`,
    `zram_bvec_read_partial()`, `zram_bvec_write_partial()`,
    `disksize_store()`, `reset_store()`, `zram_reset_device()`.
  - `drivers/block/zram/zcomp.c`
  - One stateless backend (`backend_lzorle.c`) and one stateful backend
    (`backend_zstd.c`).
  - [design/io-path.md](design/io-path.md) and
    [design/zcomp.md](design/zcomp.md).
- Do:
  - Complete Lab 3 in [labs.md](labs.md) using `ftrace` `function_graph`.
- Exit criteria:
  - You can explain why compression runs outside `slot_lock()` while
    `zs_store()` writes directly into `&zram->table[index].handle` under
    `slot_lock()`.
  - You can contrast `ZCOMP_DSTRM_SHARED` (stateless backends with
    `kmalloc` bounce buffer fallback) against `ZCOMP_DSTRM_EXCLUSIVE`
    (stateful backends borrowing idle per-CPU streams).
  - You can explain why `zram_slot_free_notify()` uses `slot_trylock()` and
    increments `miss_free` on contention.

## Stage 4: Allocator Internals (`zsmalloc`)

Goal: understand how `zsmalloc` packs variable-sized compressed objects into
physical pages while updating embedded caller handles during migration and
compaction.

- Read:
  - `Documentation/mm/zsmalloc.rst`
  - `mm/zpdesc.h`
  - `mm/zsmalloc.c`: handle encoding comments, `struct size_class`,
    `struct zs_pool`, `struct zspage`, `zs_obj_read_sg_begin()`,
    `zs_obj_read_sg_end()`, `zs_store()`, `zs_rebind_handle()`,
    `obj_class_get_and_lock()`, `zs_free()`, `zs_compact()`, and
    `zsmalloc_mops`.
  - [design/zsmalloc.md](design/zsmalloc.md).
- Do:
  - Trace `zs_store()` on a newly allocated `zspage` vs. an existing `zspage`
    and compare when `class->lock` and `zspage_read_lock()` are held.
  - Check how `zs_store()` uses 1-based `obj_idx` so a valid `obj` is never
    `0`, and how `zs_free()` batches page frees via `folio_batch`.
  - Observe how `zs_obj_read_sg_begin()` builds a 1-entry vs. 2-entry
    `struct scatterlist`.
- Exit criteria:
  - You can explain how `zsmalloc` updates an embedded `struct zs_handle`
    asynchronously through the object back-pointer during page migration.
  - You can explain why `class_idx` in `obj` allows 64-bit `zs_free()` and
    `zs_rebind_handle()` to avoid taking `pool->lock`.
  - You can describe how `zspage_read_lock()` remains preemptible during
    decompression while preventing page migration.

## Stage 5: Post-Processing, Writeback, and Recompression

Goal: master the two-phase slot post-processing framework shared by idle
tracking, multi-algorithm recompression, and backing-device writeback.

- Read:
  - `drivers/block/zram/zram_drv.c`: `zram_pp_ctl` helpers,
    `mark_slots_idle()`, `idle_store()`, `zram_wb_ctl` helpers,
    `zram_writeback_complete()`, `zram_writeback_slots()`, `writeback_store()`,
    `zram_async_read_endio()`, `zram_deferred_decompress()`,
    `read_from_bdev()`, `scan_slots_for_recompress()`, `recompress_slot()`,
    `recompress_store()`, and `zram_block_state_show()`.
  - [design/post-processing.md](design/post-processing.md).
- Do:
  - Complete Lab 4 and Lab 5 in [labs.md](labs.md).
- Exit criteria:
  - You can explain how `ZRAM_PP_SLOT` prevents post-processing from
    overwriting a concurrently updated or freed slot after `slot_unlock()`, and
    why `recompress_slot()` uses `zram->recomp_handle` plus
    `zs_rebind_handle()`.
  - You can trace why `ZRAM_WB` reads unlock the slot before I/O and why
    `compressed_wb` requires `system_highpri_wq` for decompression.
  - You can decode every flag in `/sys/kernel/debug/zram/zramX/block_state`
    (`s`, `w`, `h`, `i`, `r`, `n`).

## Stage 6: Git Archaeology, Dynamic Tracing, and Patch Review

Goal: learn real subsystem bug classes and maintainer expectations by reading
upstream commits and practicing structured patch review.

- Study these real commits from the pinned `Linux v7.4-rc2-24879-g19ccdec18fd3`
  history:

  | Commit | Area | What to learn |
  | --- | --- | --- |
  | `e26c5a875a8f` | `zsmalloc` | `embed struct zs_handle into zram and zswap entries` (cross-subsystem API redesign) |
  | `6dd137e3457f` | `zsmalloc` | `fold zs_obj_write() into zs_store()` (combining alloc and copy) |
  | `70fa04832b4a` | `zram` | `allocate zsmalloc object under slot lock` (slot ownership invariant) |
  | `93069ce4a264` | `zram` | `split zcomp into separate R/W streams` (stream architecture) |
  | `31a5392c8233` | `zram` | `introduce shared decompression streams` (reader scalability) |
  | `a825877ffb9d` | `zram` | `borrow idle decompression streams in exclusive mode` (work-stealing lock avoidance) |
  | `16f768dea59e` | `zram` | `keep the hot statistics per CPU` (cacheline bounce reduction) |
  | `8c04aed724cd` | `zram` | `fix quadratic writeback bitmap search` (`bitmap_cursor` algorithmic fix) |
  | `494334f65a10` | `zram` | `publish streams under lock in zcomp_cpu_up_prepare()` (hotplug locking) |
  | `7132ac6e462a` | `zram` | `avoid rollback UAF in zcomp_cpu_up_prepare()` (error-path lifetime) |
  | `8934f89c72b6` | `zsmalloc` | `free a zspage's pages in one batch` (folio batching) |
  | `59e88952a827` | `zsmalloc` | `drop pool->lock from zs_free on 64-bit systems` (lock contention reduction) |

- Do:
  - Complete Lab 6 in [labs.md](labs.md) using
    [review-workflow.md](../../../docs/review-workflow.md).
  - Track recent `zram:` and `zsmalloc:` threads on `lore.kernel.org`
    (`linux-kernel` and `linux-mm`).
  - Pick one small self-contained improvement (documentation fix, selftest
    coverage, or reproducible bug fix) and review it locally with `ks review`.
- Exit criteria:
  - You can audit a `zram` or `zsmalloc` patch for locking order, `ZRAM_PP_SLOT`
    races, `zs_handle` ownership, `slot_free()` accounting, hotplug rollback,
    and sysfs input bounds.
  - You have written at least one grounded review note following
    [review-workflow.md](../../../docs/review-workflow.md).
