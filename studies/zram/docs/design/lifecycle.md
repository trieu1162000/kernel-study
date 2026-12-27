# SDD: Device Lifecycle, Registration, and Reset Protocol

Feature Software Design Document covering `/dev/zramX` creation, sizing,
opening, resetting, and hot removal at `Linux v7.4-rc2-24879-g19ccdec18fd3`
(`19ccdec18fd37b0d8444f1eccf231f2e344450a2`). Primary source:
`drivers/block/zram/zram_drv.c`.

## 1. Design Goal and Trade-offs

A `zram` device can exist in `/dev/` long before its capacity, compression
algorithms, or backing device are configured. Splitting device registration from
backing-store allocation yields two benefits:

- **Zero idle memory footprint**: `zram_add()` allocates only `struct zram`,
  its per-CPU stats, and the `gendisk` with capacity `0`. The metadata table,
  `zsmalloc` pool, and compressor streams are deferred until `disksize_store()`.
- **Non-blocking reset exclusion**: holding `disk->open_mutex` across
  `sync_blockdev()` would stall opens of unrelated block operations. Instead,
  `reset_store()` sets `zram->claim = true` under `open_mutex`, drops the lock
  to drain pending I/O, and clears `claim` after `zram_reset_device()`.

The trade-off is a narrow window between `zram_reset_device()` and
`del_gendisk()` during `zram_remove()` where a concurrent `disksize_store()`
can reallocate metadata. `zram_remove()` closes that window with a second
`zram_reset_device()` call after `del_gendisk()`.

## 2. Data Structures and State Guards

| Field / Primitive | Owner | Role in Lifecycle |
| --- | --- | --- |
| `zram_index_idr` | Global (`zram_index_mutex`) | Maps device IDs (`0, 1, ...`) to `struct zram *` |
| `disk->open_mutex` | Block layer | Serializes `zram_open()`, `reset_store()`, and `zram_remove()` checking `disk_openers()` and `zram->claim` |
| `zram->claim` | `struct zram` (`open_mutex`) | Boolean gate causing `zram_open()` to return `-EBUSY` during reset or removal |
| `zram->dev_lock` | `struct zram` (`rw_semaphore`) | Write-locked during `disksize_store()` and `zram_reset_device()`, read-locked during stat queries |
| `zram->disksize` | `struct zram` (`dev_lock`) | Doubles as `init_done(zram)` predicate (`disksize != 0`) |
| `table_lock_map` / `table_lock_key` | `struct zram` | Per-device lockdep state anchored on `struct zram` so its lifetime matches the device rather than `table` |

## 3. Protocol, Control Flow, and State Transitions

```mermaid
stateDiagram-v2
    [*] --> UNREGISTERED
    UNREGISTERED --> UNINITIALIZED : zram_add()
    UNINITIALIZED --> INITIALIZED : disksize_store()
    INITIALIZED --> CLAIMED_RESET : reset_store()
    CLAIMED_RESET --> UNINITIALIZED : zram_reset_device()
    UNINITIALIZED --> REMOVING : zram_remove()
    INITIALIZED --> REMOVING : zram_remove() [no openers]
    REMOVING --> [*]
```

*Figure 1: `/dev/zramX` lifecycle state machine. `INITIALIZED` is entered only when `disksize_store()` succeeds in allocating `table`, `mem_pool`, and all configured `zcomp` instances. `REMOVING` is gated by `disk_openers(disk) == 0`.*

1. **Creation (`zram_add()`, `zram_drv.c:3110`)**: allocates `struct zram`,
   reserves an ID from `zram_index_idr`, allocates `pcpu_stats`, initializes
   `dev_lock`, sets defaults (`wb_batch_size = 32`, `compressed_wb = false`),
   allocates `gendisk` (`logical_block_size = 4096`, `physical_block_size =
   PAGE_SIZE`, `GENHD_FL_NO_PART`, `BLK_FEAT_STABLE_WRITES |
   BLK_FEAT_SYNCHRONOUS`), assigns `zram_devops`, sets capacity `0`, registers
   sysfs via `device_add_disk()`, and calls `zram_debugfs_register()`.
2. **Initialization (`disksize_store()`, `zram_drv.c:2934`)**: acquires
   `dev_lock` for write, rejects `init_done(zram)` with `-EBUSY`, page-aligns
   the requested size, checks `unsigned long` index overflow, calls
   `zram_meta_alloc()` (`vzalloc` table + `zs_create_pool()` + lockdep map
   init), creates `zcomp` instances via `zcomp_create(alg, params, recomp)`
   (passing `recomp = true` for secondary priority slots), stores
   `zram->disksize`, and calls `set_capacity_and_notify()`. On error, destroys
   created compressors and frees metadata in reverse order.
3. **Reset (`reset_store()`, `zram_drv.c:2990`, `zram_reset_device()`,
   `zram_drv.c:2903`)**: verifies `disk_openers(disk) == 0 && !zram->claim`
   under `open_mutex`, sets `zram->claim = true`, drops `open_mutex`, drains
   pending I/O via `sync_blockdev()`, runs `zram_reset_device()` under
   `dev_lock` write lock (zero capacity, zero stats, free `table` and
   `mem_pool`, destroy compressors, reset writeback state and detach
   `backing_dev`), and clears `zram->claim` under `open_mutex`.
4. **Removal (`zram_remove()`, `zram_drv.c:3203`)**: checks `disk_openers()`
   under `open_mutex`, records `claimed = zram->claim`, sets `claim = true` if
   not already claimed, drops `open_mutex`, unregisters debugfs, resets if it
   acquired the claim itself, calls `del_gendisk()` (which drains any active
   `reset_store()` or `disksize_store()` sysfs callers), executes a second
   `zram_reset_device()`, then frees `disk`, `pcpu_stats`, and `zram`.

## 4. Concurrency, Locking, and Interleaving Timelines

Bio hot paths (`zram_bio_read`, `zram_bio_write`, `zram_bio_discard`) do not
acquire `zram->dev_lock`. Safety rests on the block layer guaranteeing that
every active opener prevents `reset_store()` and `zram_remove()` from tearing
down `table` or `mem_pool`.

```text
CPU 0 (zram_remove)               CPU 1 (disksize_store)      CPU 2 (zram_open)
--------------------------------  --------------------------  -------------------------
lock(open_mutex)
  check disk_openers() == 0
  claim = true
unlock(open_mutex)
                                                              lock(open_mutex)
                                                                sees claim == true
                                                                returns -EBUSY
                                                              unlock(open_mutex)
sync_blockdev()
zram_reset_device()  [disksize=0]
                                  lock_write(dev_lock)
                                    init_done() == false
                                    allocates table, mem_pool
                                    sets disksize = 256M
                                  unlock_write(dev_lock)
del_gendisk()        [waits sysfs]
zram_reset_device()  [2nd pass!]  <-- frees table/mem_pool allocated on CPU 1
put_disk() / free_percpu() / kfree()
```

Note the two critical consequences in `zram_remove()` (`zram_drv.c:3234-3248`):

- `del_gendisk()` waits until any in-flight `reset_store()` finishes clearing
  `zram->claim` (guarded by `WARN_ON_ONCE(claimed && zram->claim)`).
- The second `zram_reset_device()` ensures that a `disksize_store()` running
  between the first reset and `del_gendisk()` cannot leak `table`, `mem_pool`,
  or `zcomp` streams.

## 5. Invariants and Historical Fault Lines

- `init_done(zram)` (`zram->disksize != 0`) is published only after `table`,
  `mem_pool`, and all configured `zcomp` instances succeed.
- On `zram_init()` failure, debugfs directories must be removed cleanly
  (`1769b3f6f965`), and `zram_init()` creates debugfs only after
  `register_blkdev()` succeeds (`5eae48f99bec`).
- `zram_reset_device()` resets all writeback state so a reused device never
  inherits stale flags or cursors (`3d520eee0d4a`).
- Anchoring `table_lock_map` and `table_lock_key` on `struct zram` prevents
  lockdep map lifetime bugs across repeated `disksize` / `reset` cycles
  (`dbb7ba9c7fa8`).
