# zram Feature Design Index (SDD)

Index of modular Software Design Documents (SDDs) for `zram` and `zsmalloc`
at upstream mainline `Linux v7.4-rc2-24879-g19ccdec18fd3`
(`19ccdec18fd37b0d8444f1eccf231f2e344450a2`). For system-wide layers, line
counts, object ownership, and the global lock hierarchy, start with the System
Architecture Document in [architecture.md](architecture.md).

## Feature SDD Catalog

Each feature SDD follows a five-section contract: design goal and trade-offs,
data structures and bit/memory layout, protocol and state transitions,
concurrency and multi-CPU interleaving timelines, and invariants with upstream
reference commits.

| Feature SDD | Subsystem Scope | Key Mechanisms Covered |
| --- | --- | --- |
| [design/lifecycle.md](design/lifecycle.md) | Device lifecycle | `zram_add()`, `disksize_store()`, `reset_store()`, `zram->claim`, `zram_remove()` second reset |
| [design/io-path.md](design/io-path.md) | Block I/O & slots | 16-byte `zram_table_entry`, bit-wait `slot_lock()`, `zram_pcpu_stats`, `slot_free()`, read/write/discard/notify paths |
| [design/zcomp.md](design/zcomp.md) | Compression frontend | Split `zcomp_cstrm`/`zcomp_dstrm`, shared vs. exclusive modes, bounce buffer, `recomp_cstream`, CPU hotplug |
| [design/post-processing.md](design/post-processing.md) | Recompress & writeback | `zram_pp_ctl` 64-byte buckets, `ZRAM_PP_SLOT` protocol, `recomp_handle` + `zs_rebind_handle()`, `zram_wb_ctl`, `bitmap_cursor` |
| [design/zsmalloc.md](design/zsmalloc.md) | Allocator internals | Embedded `zs_handle`, 1-based `obj_idx`, chained `zspage`/`zpdesc`, `zs_store()`, lockless 64-bit `zs_free()`, `folio_batch`, compaction |

## Cross-Mechanism Invariants

These subsystem-wide invariants span multiple feature SDDs and are the
highest-value checks during patch review:

| Invariant | Enforcing Functions | Failure Mode if Violated | Reference Commits |
| --- | --- | --- | --- |
| Caller-embedded `struct zs_handle` stays pinned, aligned, and unmodified until `zs_free()` or `zs_rebind_handle()` | `zs_store()`, `zs_rebind_handle()`, `slot_free()` | Memory corruption or UAF when page migration updates the back-pointer | `e26c5a875a8f`, `70fa04832b4a`, `9d7687994290` |
| `slot_lock()` is dropped before sleeping on backing-device I/O and before CPU-heavy `zcomp_compress()` on writes | `zram_write_page()`, `zram_read_page()` | Severe tail latency or deadlock under concurrent slot access and writeback | `70fa04832b4a`, `b1619aa8a711` |
| Any post-processor that drops `slot_lock()` must re-verify `ZRAM_PP_SLOT` before mutating or freeing the slot | `recompress_slot()`, `zram_writeback_slots()`, `zram_writeback_complete()` | Overwriting newly written slot data or double-freeing a replaced `zs_handle` | `a8869aa1c361`, `7cf2b28e62e5` |
| `zcomp_cpu_up_prepare()` allocates with `GFP_KERNEL` outside stream locks and publishes pointers under stream locks | `zcomp_cpu_up_prepare()`, `zcomp_cpu_dead()` | Direct-reclaim AB-BA deadlock or stale stream visibility across hotplug | `494334f65a10`, `7132ac6e462a` |
| `ZRAM_HUGE` stays set after writeback completion while `ZRAM_STAT_HUGE_PAGES` is decremented once | `zram_writeback_complete()`, `slot_free()` | Negative `huge_pages` counter or skipped deferred decompression | `3d520eee0d4a` |
| 64-bit `obj_class_get_and_lock()` re-reads `obj` after taking `size_class->lock` | `zs_free()`, `zs_rebind_handle()` | Reading a stale PFN if page migration relocated the `zspage` before lock acquisition | `59e88952a827`, `9909b088b1f0` |
