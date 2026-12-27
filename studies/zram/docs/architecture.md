# zram System Architecture Document (SAD)

System-level architecture, source map, object ownership, and global locking
hierarchy for Linux `zram` and `zsmalloc` at upstream mainline
`Linux v7.4-rc2-24879-g19ccdec18fd3`
(`19ccdec18fd37b0d8444f1eccf231f2e344450a2`). Detailed mechanism designs,
bit-level layouts, and multi-CPU interleaving timelines live in the modular
feature SDDs indexed in [design.md](design.md).

## 1. System Context and Architectural Trade-offs

`zram` exposes a virtual block device (`/dev/zramX`) backed by compressed RAM
pages in `zsmalloc` and an optional secondary block device for idle or
incompressible offload. Four architectural decisions shape the entire codebase:

1. **Bio-synchronous RAM path vs. async offload path**: `zram_devops` registers
   `.submit_bio` with no block request queue scheduler. In-RAM reads and writes
   complete synchronously inside `submit_bio()`. Only backing-device writeback
   and `ZRAM_WB` reads drop the slot lock and cross an asynchronous bio or
   workqueue boundary.
2. **Metadata density vs. lock granularity**: a 4 GiB disk with 4 KiB pages
   requires 1,048,576 slot entries. `struct zram_table_entry` packs its handle,
   compressed byte length, page flags, access timestamp, and sleeping bit-wait
   lock into 16 bytes on 64-bit kernels (16 MiB total metadata).
3. **Split read/write compression streams**: `zcomp` separates compression
   (`zcomp_cstrm`) from decompression (`zcomp_dstrm`) streams. Stateless
   decompressors share per-CPU streams concurrently under `rw_semaphore` read
   locks, while stateful decompressors borrow idle streams across online CPUs.
4. **Caller-embedded `zs_handle`**: embedding `struct zs_handle` directly
   inside `zram_table_entry` removes per-object `handle_cachep` slab allocation
   and indirection. `zsmalloc` stores a back-pointer to the embedded handle and
   updates it during page migration and compaction.

```mermaid
flowchart TB
    subgraph VM["User Space and VM"]
        swap["Swap Subsystem"]
        fs["Filesystems / Direct IO"]
        sysfs["sysfs / debugfs"]
    end

    subgraph BLK["Block Layer"]
        bdev["gendisk / zram_devops"]
    end

    subgraph DRV["drivers/block/zram/zram_drv.c"]
        bio["BIO Dispatch"]
        tbl["Metadata Table (zs_handle)"]
        pcpu["Per-CPU Hot Stats"]
        pp["Post-Processing (zram_pp_ctl)"]
        wb["Writeback Engine (zram_wb_ctl)"]
    end

    subgraph COMP["drivers/block/zram/zcomp.c"]
        cstrm["Compress Streams (zcomp_cstrm)"]
        dstrm["Decompress Streams (zcomp_dstrm)"]
        ops["Direct Backends (zcomp_ops)"]
    end

    subgraph ZS["mm/zsmalloc.c"]
        cls["Size Classes"]
        zp["zspage / zpdesc"]
        cmpt["Compaction / Migrate"]
    end

    subgraph STORE["Underlying Storage"]
        buddy["Buddy Allocator"]
        back["Backing Block Dev"]
    end

    swap --> bdev
    fs --> bdev
    sysfs --> tbl
    sysfs --> pcpu
    sysfs --> pp
    bdev --> bio
    bio --> tbl
    bio --> pcpu
    bio --> cstrm
    bio --> dstrm
    bio --> wb
    pp --> tbl
    pp --> cstrm
    pp --> wb
    cstrm --> ops
    dstrm --> ops
    bio --> cls
    bio --> zp
    tbl --> cls
    pp --> cmpt
    cls --> zp
    cmpt --> zp
    zp --> buddy
    wb --> back
```

*Figure 1: Five-layer architecture of `zram` and `zsmalloc` at `Linux v7.4-rc2-24879-g19ccdec18fd3`. Control-plane configuration flows from sysfs into metadata and post-processing. Data-plane I/O flows synchronously through `zcomp` and `zsmalloc`, crossing into async block I/O only on writeback paths.*

## 2. Source Code Map

Line counts reflect `Linux v7.4-rc2-24879-g19ccdec18fd3`
(`19ccdec18fd37b0d8444f1eccf231f2e344450a2`).

| Path | Lines | Role |
| --- | ---: | --- |
| `drivers/block/zram/Kconfig` | 147 | Feature toggles, backend selection, default compressor |
| `drivers/block/zram/Makefile` | 12 | Links `zcomp.o`, `zram_drv.o`, and enabled `backend_*.o` |
| `drivers/block/zram/zram_drv.h` | 179 | `zram`, `zram_table_entry`, `zram_pageflags`, `zram_pcpu_stats`, `zram_stats` |
| `drivers/block/zram/zram_drv.c` | 3395 | Block ops, slot locking, I/O, sysfs, debugfs, writeback, recompress |
| `drivers/block/zram/zcomp.h` | 131 | `zcomp`, `zcomp_ops`, `zcomp_params`, `zcomp_cstrm`, `zcomp_dstrm`, `zcomp_req` |
| `drivers/block/zram/zcomp.c` | 536 | Split R/W stream lifecycle, hotplug, compress/decompress dispatch |
| `drivers/block/zram/backend_lzorle.c` / `.h` | 69 / 10 | `lzo-rle` backend (stateless decompressor) |
| `drivers/block/zram/backend_lzo.c` / `.h` | 69 / 10 | `lzo` backend (stateless decompressor) |
| `drivers/block/zram/backend_lz4.c` / `.h` | 111 / 10 | `lz4` backend (stateless decompressor) |
| `drivers/block/zram/backend_lz4hc.c` / `.h` | 117 / 10 | `lz4hc` backend (stateless decompressor) |
| `drivers/block/zram/backend_zstd.c` / `.h` | 255 / 10 | `zstd` backend (stateful decompressor via `create_dctx`) |
| `drivers/block/zram/backend_deflate.c` / `.h` | 191 / 10 | `deflate` backend (stateful decompressor via `create_dctx`) |
| `drivers/block/zram/backend_842.c` / `.h` | 71 / 10 | `842` backend (stateless decompressor) |
| `include/linux/zsmalloc.h` | 68 | `struct zs_handle`, public `zsmalloc` API, `zsmalloc_mops` |
| `mm/zsmalloc.c` | 2392 | Size classes, `zspage` management, `zs_store`, SG read API, compaction, migration |
| `mm/zpdesc.h` | 169 | `struct zpdesc` page descriptor helpers for `zsmalloc` |
| `Documentation/admin-guide/blockdev/zram.rst` | 612 | Upstream usage and feature documentation |
| `Documentation/mm/zsmalloc.rst` | 273 | Upstream `zsmalloc` design overview |
| `tools/testing/selftests/zram/zram.sh` | 18 | Selftest entry point |
| `tools/testing/selftests/zram/zram01.sh` | 75 | Multi-algorithm and filesystem functional test |
| `tools/testing/selftests/zram/zram02.sh` | 44 | Memory limit enforcement test |
| `tools/testing/selftests/zram/zram_lib.sh` | 269 | Shared selftest helpers |

## 3. Core Object Ownership and Memory Footprint

```mermaid
classDiagram
    class zram {
        +zram_table_entry* table
        +zs_pool* mem_pool
        +zcomp* comps[4]
        +zcomp_params params[4]
        +zram_pcpu_stats* pcpu_stats
        +rw_semaphore dev_lock
        +zs_handle recomp_handle
        +ulong* bitmap
    }
    class zram_table_entry {
        +zs_handle handle / element / blk_idx
        +ulong __lock / flags / ac_time
    }
    class zram_pcpu_stats {
        +u64_stats_sync syncp
        +s64 stat[6]
    }
    class zcomp {
        +zcomp_cstrm* cstream
        +zcomp_cstrm* recomp_cstream
        +zcomp_dstrm* dstream
        +zcomp_ops* ops
        +zcomp_params* params
    }
    class zcomp_cstrm {
        +mutex lock
        +void* buffer
        +zcomp_ctx ctx
    }
    class zcomp_dstrm {
        +rw_semaphore lock
        +mutex excl_lock
        +void* local_copy
        +zcomp_ctx ctx
    }
    class zs_handle {
        -ulong obj
    }
    class zs_pool {
        +size_class* size_class[]
        +rwlock_t lock
        +atomic_t compaction_in_progress
    }
    class size_class {
        +spinlock_t lock
        +list_head fullness_list[]
        +int size
    }
    class zspage {
        +uint inuse
        +uint freeobj
        +zpdesc* first_zpdesc
        +zspage_lock zsl
    }
    class zpdesc

    zram "1" *-- "N" zram_table_entry : vzalloc
    zram "1" *-- "NR_CPUS" zram_pcpu_stats : per-CPU
    zram "1" o-- "1..4" zcomp : comps
    zram "1" --> "1" zs_pool : mem_pool
    zram "1" *-- "1" zs_handle : recomp_handle
    zram_table_entry *-- zs_handle : embedded
    zcomp "1" *-- "NR_CPUS" zcomp_cstrm : primary
    zcomp "1" *-- "0..1" zcomp_cstrm : recomp
    zcomp "1" *-- "NR_CPUS" zcomp_dstrm : per-CPU
    zs_pool "1" *-- "K" size_class : classes
    size_class "1" o-- "N" zspage : fullness
    zspage "1" o-- "1..16" zpdesc : chained
    zs_handle ..> zspage : encoded obj
    zspage ..> zs_handle : back-pointer
```

*Figure 2: Core object ownership across `zram_drv`, `zcomp`, and `zsmalloc`. Solid diamonds denote lifetime ownership. Dashed links denote cross-layer object location (`zs_handle` -> `zspage`) and asynchronous migration updates (`zspage` -> `zs_handle`).*

Key ownership boundaries:

- **`struct zram`** (`drivers/block/zram/zram_drv.h`): one instance per
  `/dev/zramX`, indexed in `zram_index_idr` and referenced via
  `disk->private_data`. Owns `table`, `pcpu_stats`, `mem_pool`, `comps[]`,
  `recomp_handle`, and optional writeback state (`backing_dev`, `bdev`,
  `bitmap`, `bitmap_cursor`).
- **`struct zram_table_entry`**: 16 bytes per logical page slot on 64-bit
  kernels (`vzalloc()` array). Word 0 unions `zs_handle`, `element`, and
  `blk_idx`. Word 1 unions `__lock` with `attr.flags` and `attr.ac_time`. See
  [design/io-path.md](design/io-path.md) for the exact bit layout.
- **`struct zram_pcpu_stats`**: holds six hot counters (`PAGES_STORED`,
  `COMPR_DATA_SIZE`, `SAME_PAGES`, `HUGE_PAGES`, `HUGE_PAGES_SINCE`,
  `NOTIFY_FREE`) guarded by `u64_stats_sync` to avoid cacheline bouncing across
  concurrent swap frees (`16f768dea59e`).
- **`struct zcomp`**: owns per-CPU `dstream`, `dstrm_waitq`, and either per-CPU
  `cstream` (primary) or singleton `recomp_cstream` (secondary). See
  [design/zcomp.md](design/zcomp.md).
- **`struct zs_handle`**: caller-embedded `unsigned long __private obj`
  encoding `[PFN | class_idx | 1-based obj_idx]`. See
  [design/zsmalloc.md](design/zsmalloc.md).

## 4. Global Locking Hierarchy and Execution Contexts

```mermaid
flowchart TD
    subgraph CTRL["Control Plane (Sleepable)"]
        idx["zram_index_mutex"]
        open["disk->open_mutex"]
        dev["zram->dev_lock (rw_semaphore)"]
    end

    subgraph SLOT["Per-Slot and Split Streams (Sleepable)"]
        slot["slot_lock(index) (bit-wait)"]
        pcstrm["primary zcomp_cstrm->lock"]
        rcstrm["recomp_cstream->lock"]
        dstrm["zcomp_dstrm->lock (rw_semaphore)"]
        excl["zcomp_dstrm->excl_lock (mutex)"]
    end

    subgraph WB["Writeback Completion (Atomic)"]
        wblck["wb_ctl->done_lock (spinlock)"]
    end

    subgraph ZS["zsmalloc (Atomic / Preemptible Read)"]
        pool["zs_pool->lock (rwlock)"]
        cls["size_class->lock (spinlock)"]
        zp["zspage->zsl (preemptible read)"]
    end

    dev --> slot
    pcstrm --> slot
    slot --> rcstrm
    slot --> pool
    slot --> dstrm
    dstrm --> excl
    slot --> cls
    pool --> zp
    pool --> cls
```

*Figure 3: Lock acquisition ordering across `zram`, `zcomp`, and `zsmalloc`. Arrows point from outer lock to inner lock. `primary zcomp_cstrm->lock` (acquired before `slot_lock()` in `zram_write_page()`) and `recomp_cstream->lock` (acquired under `slot_lock()` in `recompress_slot()`) are disjoint lock classes. `wb_ctl->done_lock` is a leaf spinlock taken in `zram_writeback_endio()`.*

| Lock | Primitive | Context | Protects and Ordering Notes |
| --- | --- | --- | --- |
| `zram_index_mutex` | `mutex` | Sleepable | Serializes `zram_index_idr` add/remove (`hot_add`, `hot_remove`, module exit) |
| `disk->open_mutex` | `mutex` | Block layer | Serializes `zram_open()` vs. `reset_store()` / `zram_remove()` toggling `zram->claim` |
| `zram->dev_lock` | `rw_semaphore` | Sleepable | Write-locked by control stores (`disksize`, `reset`, `writeback`, `recompress`, params/algo/limits) and guards `recomp_handle`. Read-locked by stat readers and `idle_store`. Not acquired on bio hot paths |
| `slot_lock(zram, idx)` | Bit-wait on `__lock` | Sleepable (`slot_trylock` in atomic) | Exclusive ownership of embedded `handle`/`element`/`blk_idx`, `flags`, `ac_time`, `slot_free()`, and `zs_store()`. Released before backing-device I/O |
| `zcomp_cstrm->lock` | `mutex` | Sleepable | Exclusive use of compression `buffer` and `ctx`, serialized against `zcomp_cpu_dead()` |
| `zcomp_dstrm->lock` | `rw_semaphore` | Sleepable | Read-locked by all decompressors. Write-locked only by CPU hotplug callbacks publishing or clearing `local_copy` |
| `zcomp_dstrm->excl_lock` | `mutex` | Sleepable | Exclusive access to mutable `local_copy` and stateful `dctx` (or fallback bounce buffer in shared mode) |
| `wb_ctl->done_lock` | `spinlock_t` | IRQ/atomic safe | Protects `wb_ctl->done_reqs` between `zram_writeback_endio()` and `zram_complete_done_reqs()` |
| `zs_pool->lock` | `rwlock_t` | Atomic (no sleep) | Read-locked briefly in `zs_obj_read_sg_begin()` before taking `zspage_read_lock()` (skipped on 64-bit `zs_free()` and `zs_rebind_handle()`). Write-locked during compaction/migration |
| `size_class->lock` | `spinlock_t` | Atomic | Protects class `fullness_list[]`, `zspage` free lists, and class stats |
| `zspage->zsl` | Custom `zspage_lock` | Read lock is preemptible | Prevents page migration during `zcomp_decompress()` or `zs_store()` payload copy. Write lock is exclusive for migration and freeing |

## 5. Modular Feature SDDs

Continue to [design.md](design.md) for the index of feature-level Software
Design Documents covering:

- [design/lifecycle.md](design/lifecycle.md): device registration, init, reset,
  and removal protocol.
- [design/io-path.md](design/io-path.md): slot bit layout, state machine,
  read/write/discard hot paths, and `slot_free_notify`.
- [design/zcomp.md](design/zcomp.md): split R/W compression streams, backend
  modes, and CPU hotplug safety.
- [design/post-processing.md](design/post-processing.md): `zram_pp_ctl`
  bucketing, recompression, batched writeback, and `bitmap_cursor`.
- [design/zsmalloc.md](design/zsmalloc.md): size classes, `zspage`/`zpdesc`
  geometry, embedded `zs_handle`, `zs_store()`, lockless `zs_free()`, and
  migration.
