# SDD: Split R/W Compression Frontend and Backends

Feature Software Design Document covering the direct `zcomp_ops` backend ABI,
split compression/decompression streams, shared vs. exclusive decompression
modes, singleton recompression stream, and CPU hotplug synchronization at
`Linux v7.4-rc2-24879-g19ccdec18fd3`
(`19ccdec18fd37b0d8444f1eccf231f2e344450a2`). Primary sources:
`drivers/block/zram/zcomp.h`, `drivers/block/zram/zcomp.c`, and
`drivers/block/zram/backend_*.c`.

## 1. Design Goal and Trade-offs

Earlier kernels wrapped `zram` compressors behind the generic `crypto_comp` API
and shared a single per-CPU mutex for both compression and decompression.
Current `zcomp` makes four targeted changes:

- **Direct `struct zcomp_ops` vtable**: removes crypto-API indirection and
  lets each backend validate parameters (`setup_params`) and manage scratch
  contexts (`create_cctx` / `create_dctx`) directly.
- **Split R/W streams (`zcomp_cstrm` vs. `zcomp_dstrm`)**: read-heavy swap-in
  bursts no longer serialize behind write-heavy swap-out compression on the
  same CPU (`93069ce4a264`).
- **Stateless shared vs. stateful exclusive decompression**: stateless backends
  avoid per-reader mutex contention via `rw_semaphore` read locks
  (`31a5392c8233`). Stateful backends cannot share mutable `dctx`, so readers
  borrow any idle online CPU's stream before blocking (`a825877ffb9d`).
- **Singleton `recomp_cstream`**: secondary compressors run only from
  `recompress_store()` (serialized by `zram->dev_lock`), so allocating a single
  per-device compression stream instead of `NR_CPUS` copies saves substantial
  memory for heavy algorithms like `zstd` (`ce72f86add86`).

## 2. Data Structures and Backend Capability Matrix

| Struct | Allocation Scope | Mutable State | Locks |
| --- | --- | --- | --- |
| `struct zcomp_params` | Per `comps[prio]` | Immutable after `setup_params()` | None (read-only on hot paths) |
| `struct zcomp_cstrm` | Per-CPU (primary) or singleton (recomp) | `buffer` (`2 * PAGE_SIZE`), `ctx` (`cctx`) | `struct mutex lock` |
| `struct zcomp_dstrm` | Per-CPU | `local_copy` (`PAGE_SIZE`), `ctx` (`dctx`) | `struct rw_semaphore lock` + `struct mutex excl_lock` |

Backend decompression capability (`zcomp_shared_decomp()`, `zcomp.c:181`,
returns `!comp->ops->create_dctx`):

| Backend | Source File | `create_dctx` | Decompression Mode |
| --- | --- | --- | --- |
| `lzo-rle` | `backend_lzorle.c` | `NULL` | `ZCOMP_DSTRM_SHARED` |
| `lzo` | `backend_lzo.c` | `NULL` | `ZCOMP_DSTRM_SHARED` |
| `lz4` | `backend_lz4.c` | `NULL` | `ZCOMP_DSTRM_SHARED` |
| `lz4hc` | `backend_lz4hc.c` | `NULL` | `ZCOMP_DSTRM_SHARED` |
| `842` | `backend_842.c` | `NULL` | `ZCOMP_DSTRM_SHARED` |
| `zstd` | `backend_zstd.c` | `zstd_create_dctx` | `ZCOMP_DSTRM_EXCLUSIVE` |
| `deflate` | `backend_deflate.c` | `deflate_create_dctx` | `ZCOMP_DSTRM_EXCLUSIVE` |

## 3. Protocol, Control Flow, and Stream Selection

```mermaid
flowchart LR
    subgraph W["Compression Path"]
        wc["zcomp_cstrm_get()"]
        pcpu_c["Per-CPU cstream"]
        sing_c["Singleton recomp_cstream"]
    end

    subgraph R["Decompression Path"]
        rd["zcomp_dstrm_get(mode)"]
        sh["SHARED: down_read(lock)"]
        ex["EXCLUSIVE: scan online CPUs"]
        wq["dstrm_waitq (if all busy)"]
    end

    subgraph SG["zcomp_decompress(sg)"]
        one["1 page: kmap_local in-place"]
        bn["2 pages SHARED: kmalloc bounce"]
        lc["Fallback / EXCL: local_copy (excl_lock)"]
    end

    wc -->|"primary"| pcpu_c
    wc -->|"recomp"| sing_c
    rd -->|"!create_dctx"| sh
    rd -->|"create_dctx"| ex
    ex -->|"none idle"| wq
    sh --> one
    sh --> bn
    bn -->|"kmalloc fail"| lc
    ex --> one
    ex --> lc
```

*Figure 1: Split stream selection in `drivers/block/zram/zcomp.c`. In `ZCOMP_DSTRM_SHARED`, multiple readers run concurrently on the same CPU. Two-page spanning objects attempt a non-blocking `kmalloc(src_len, GFP_NOWAIT | __GFP_NOWARN)` bounce buffer (`ef9970ea891d`) before falling back to `zstrm->local_copy` under `excl_lock`.*

1. **`zcomp_cstrm_get()` (`zcomp.c:148`)**: if `comp->recomp_cstream` is
   non-NULL, locks it directly and returns. Otherwise loops on
   `raw_cpu_ptr(comp->cstream)` -> `mutex_lock(&zstrm->lock)` ->
   `if (zstrm->buffer) return zstrm`.
2. **`zcomp_dstrm_get()` (`zcomp.c:221`)**:
   - In `ZCOMP_DSTRM_SHARED`, loops on `raw_cpu_ptr(comp->dstream)` ->
     `down_read(&zstrm->lock)` -> `if (zstrm->local_copy) return zstrm`.
   - In `ZCOMP_DSTRM_EXCLUSIVE`, calls `wait_event(comp->dstrm_waitq,
     (zstrm = zcomp_dstrm_excl_tryget(comp)))`. `zcomp_dstrm_excl_tryget()`
     scans online CPUs starting at `raw_smp_processor_id()` and tries
     `mutex_is_locked()` pre-check, `down_read_trylock(&zstrm->lock)`,
     `zstrm->local_copy != NULL`, and `mutex_trylock(&zstrm->excl_lock)`.
3. **`zcomp_dstrm_put()` (`zcomp.c:241`)**: releases `excl_lock` (if
   exclusive), drops `up_read(&zstrm->lock)`, and wakes `dstrm_waitq` when
   sleepers exist.
4. **`zcomp_decompress()` (`zcomp.c:281`)**: asserts `zstrm->lock` (and
   `excl_lock` when exclusive). For single-page objects (`sg_is_last(sg)`),
   maps with `kmap_local_page()` and decompresses in place. For two-page
   objects, uses `local_copy` in exclusive mode or tries `kmalloc()` first in
   shared mode, falling back to `local_copy` under `excl_lock` (and waking
   `dstrm_waitq` after unlock).

## 4. Concurrency, Locking, and Interleaving Timelines

### Timeline A: CPU Hotplug Direct-Reclaim Recursion Hazard

`zcomp_cpu_up_prepare()` (`zcomp.c:328`) allocates `ctx`, `buffer`
(`2 * PAGE_SIZE`), and `local_copy` (`PAGE_SIZE`) with `GFP_KERNEL` *before*
taking any stream lock, then publishes pointers under lock (`494334f65a10`):

```text
CPU 0 (zcomp_cpu_up_prepare, cpu=3)       Reclaim Path (same thread if locked)
----------------------------------------  ------------------------------------
alloc ctx + buffer (GFP_KERNEL)
  [may enter direct reclaim -> zram swap]
  [swap acquires cstrm->lock safely]
alloc dstrm ctx + local_copy (GFP_KERNEL)
mutex_lock(&cstrm->lock)
  cstrm->buffer = buffer                  <-- visible only after ctx ready
mutex_unlock(&cstrm->lock)
down_write(&dstrm->lock)
  dstrm->local_copy = local_copy          <-- visible only after dctx ready
up_write(&dstrm->lock)
```

Holding `cstrm->lock` across `vzalloc()` or `create_cctx()` would create a
self-deadlock whenever `GFP_KERNEL` triggers direct reclaim into `zram` swap.
Keeping `buffer` and `local_copy` as `NULL` until publication prevents any
reader or writer from observing a half-initialized `ctx`.

### Timeline B: Task Migration Against `zcomp_cpu_dead()`

```text
Task T (on CPU 2)                         Hotplug (zcomp_cpu_dead, cpu=2)
----------------------------------------  ------------------------------------
zstrm = raw_cpu_ptr(comp->cstream) [cpu2]
  [preempted, migrated to CPU 5]
                                          mutex_lock(&zstrm[2].lock)
                                            free buffer, free cctx
                                            zstrm[2].buffer = NULL
                                          mutex_unlock(&zstrm[2].lock)
mutex_lock(&zstrm[2].lock)
  checks zstrm[2].buffer == NULL!
mutex_unlock(&zstrm[2].lock)
retries loop on CPU 5 -> acquires zstrm[5]
```

## 5. Invariants and Historical Fault Lines

- `buffer` and `local_copy` are the publication sentinels for `cstrm` and
  `dstrm`: they must be written under stream locks after `ctx` initialization
  and cleared under stream locks before freeing (`494334f65a10`).
- On allocation failure in `zcomp_cpu_up_prepare()`, rollback frees only the
  local `buffer` and `cstrm` context that were not yet published, preventing
  rollback UAF (`7132ac6e462a`).
- `zstd_setup_params()` validates compression level before allocating
  parameters (`d6caf80ab23b`), and `zstd` avoids `kvzalloc()` for internal
  allocations (`782ba1e4069e`).
- `zstd` skips allocating empty compression/decompression dictionaries
  (`8476ae7b7049`), while `lz4`/`lz4hc` accept dictionaries larger than 64 KiB
  (`6d6d592a2147`).
