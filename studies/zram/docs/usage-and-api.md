# zram Usage and API Reference

Reference for `zram` Kconfig options, sysfs attributes, debugfs files, and
common operational workflows. All attributes and formats are verified against
upstream mainline `Linux v7.4-rc2-24879-g19ccdec18fd3`
(`19ccdec18fd37b0d8444f1eccf231f2e344450a2`) in `drivers/block/zram/zram_drv.c`
and `drivers/block/zram/Kconfig`.

## Kconfig Options

| Option | Depends / Selects | Purpose |
| --- | --- | --- |
| `CONFIG_ZRAM` | `BLOCK && SYSFS && MMU`, selects `ZSMALLOC` | Builds `/dev/zramX` driver (`zram.o`) |
| `CONFIG_ZRAM_BACKEND_LZO` | `ZRAM`, selects `LZO_COMPRESS`/`DECOMPRESS` | Enables `lzo` and `lzo-rle` backends (forced on if no other backend is selected) |
| `CONFIG_ZRAM_BACKEND_LZ4` | `ZRAM`, selects `LZ4_COMPRESS`/`DECOMPRESS` | Enables `lz4` backend |
| `CONFIG_ZRAM_BACKEND_LZ4HC` | `ZRAM`, selects `LZ4HC_COMPRESS`/`LZ4_DECOMPRESS` | Enables `lz4hc` backend |
| `CONFIG_ZRAM_BACKEND_ZSTD` | `ZRAM`, selects `ZSTD_COMPRESS`/`DECOMPRESS` | Enables `zstd` backend |
| `CONFIG_ZRAM_BACKEND_DEFLATE` | `ZRAM`, selects `ZLIB_DEFLATE`/`INFLATE` | Enables `deflate` backend |
| `CONFIG_ZRAM_BACKEND_842` | `ZRAM`, selects `842_COMPRESS`/`DECOMPRESS` | Enables `842` backend |
| `CONFIG_ZRAM_DEF_COMP` | `ZRAM` choice | Default primary compressor string (defaults to `lzo-rle`) |
| `CONFIG_ZRAM_WRITEBACK` | `ZRAM` | Enables `backing_dev`, `writeback`, and related sysfs attributes |
| `CONFIG_ZRAM_TRACK_ENTRY_ACTIME` | `ZRAM` | Tracks per-slot access time (`ac_time` in `struct zram_table_entry`) for age-based `idle` marking |
| `CONFIG_ZRAM_MEMORY_TRACKING` | `ZRAM && DEBUG_FS`, selects `ZRAM_TRACK_ENTRY_ACTIME` | Exposes `/sys/kernel/debug/zram/zramX/block_state` |
| `CONFIG_ZRAM_MULTI_COMP` | `ZRAM` | Enables up to 4 compressors (`ZRAM_MAX_COMPS = 4`), `recomp_algorithm`, and `recompress` |

Note that `CONFIG_ZSMALLOC_STAT` was removed upstream (`8e4090f74ec1`). See
[configs/zram.config](../../../configs/zram.config) for the study fragment
enabling all backends, multi-comp, writeback, and memory tracking.

## Control Class Sysfs (`/sys/class/zram-control/`)

Registered by `zram_control_class_attrs` (`drivers/block/zram/zram_drv.c:3309`).

| Attribute | Access | Behavior |
| --- | --- | --- |
| `hot_add` | RO | Reading creates a new `/dev/zram<id>` via `zram_add()` and prints `<id>` |
| `hot_remove` | WO | Writing `<id>` removes `/dev/zram<id>` via `zram_remove()` if not open or claimed |

## Per-Device Sysfs (`/sys/block/zramX/`)

Registered by `zram_disk_attrs` (`drivers/block/zram/zram_drv.c:3075`). Attributes
requiring `initstate == 0` return `-EBUSY` once `disksize` is set.

### Lifecycle and Core Configuration

| Attribute | Access | Init required | Behavior |
| --- | --- | --- | --- |
| `disksize` | RW | Must be 0 to write | Accepts `memparse()` size (e.g. `1G`, `512M`), page-aligns it, allocates metadata table, per-CPU stats, and `zsmalloc` pool, creates configured `zcomp` instances, and publishes disk capacity |
| `initstate` | RO | Any | Prints `1` if `disksize != 0`, else `0` |
| `reset` | WO | Any | Writing `1` fails if open or claimed, sets `zram->claim = true`, calls `sync_blockdev()`, resets device state and frees metadata |
| `mem_limit` | WO | Any | Sets `zram->limit_pages` using `memparse()` (`0` disables the limit) |
| `mem_used_max` | WO | Any | Writing `0` resets `stats.max_used_pages` to current usage |
| `compact` | WO | Any | Calls `zs_compact(zram->mem_pool)` to migrate sparse `zspage`s and free empty pages |
| `comp_algorithm` | RW | Must be 0 to write | Reading shows available backends with `[active]` in brackets. Writing selects primary algorithm (priority `0`) and resets its params |
| `algorithm_params` | WO | Must be 0 to write | Space-separated `key=value` options for a priority slot: `priority=<0..3>`, `algo=<name>`, `level=<int>`, `dict=<path>`, `deflate.winbits=<int>` |

### Idle Tracking and Writeback (`CONFIG_ZRAM_WRITEBACK`)

| Attribute | Access | Init required | Behavior |
| --- | --- | --- | --- |
| `idle` | WO | Must be 1 | Writes `all` to mark every allocated slot `ZRAM_IDLE`, or an integer age in seconds (requires `CONFIG_ZRAM_TRACK_ENTRY_ACTIME`) to mark slots older than `uptime - age_sec` |
| `backing_dev` | RW | Must be 0 to write | Sets backing block device path for writeback. Reading prints configured path or `none` |
| `writeback` | WO | Must be 1 and `backing_dev` set | Triggers slot writeback using `type=<idle\|huge\|huge_idle\|incompressible>`, `page_index=<idx>`, or `page_indexes=<lo>-<hi>`. Legacy valueless mode strings (`idle`, `huge`, `huge_idle`, `incompressible`) are also accepted |
| `writeback_limit` | RW | Any | Sets or displays `bd_wb_limit` in 4 KiB units (rounded down to `PAGE_SIZE / 4096`) |
| `writeback_limit_enable` | RW | Any | Enables (`1`) or disables (`0`) enforcing `bd_wb_limit` during writeback |
| `writeback_batch_size` | RW | Any | Maximum number of in-flight writeback requests in `zram_wb_ctl` (default `32`, must be `> 0`) |
| `compressed_writeback` | RW | Must be 0 to write | Enables (`1`) or disables (`0`, default) writing raw compressed bytes to `backing_dev` without decompressing |

Note on `writeback_limit`: `drivers/block/zram/zram_drv.c:3064` declares it as
`DEVICE_ATTR_RW(writeback_limit)`. Some older documentation tables still list
it as write-only.

### Multi-Compression (`CONFIG_ZRAM_MULTI_COMP`)

| Attribute | Access | Init required | Behavior |
| --- | --- | --- | --- |
| `recomp_algorithm` | RW | Must be 0 to write | Registers secondary/higher-priority algorithms using `algo=<name>` and optional `priority=<1..3>` (defaults to `1`) |
| `recompress` | WO | Must be 1 | Recompresses selected slots using `type=<idle\|huge\|huge_idle>`, `threshold=<bytes>`, `max_pages=<n>`, `algo=<name>`, and `priority=<1..3>` |

### Statistics Format

All counters are separated by whitespace on a single line (except `debug_stat`).
Hot counters updated on every store or free are accumulated per CPU in
`zram->pcpu_stats` (`struct zram_pcpu_stats`, `16f768dea59e`) and summed via
`zram_stat_read()` when read from sysfs.

#### `mm_stat` (9 columns, `mm_stat_show` at line 1990)

| Col | Field | Unit | Source |
| --- | --- | --- | --- |
| 1 | `orig_data_size` | bytes | `zram_stat_read(ZRAM_STAT_PAGES_STORED) << PAGE_SHIFT` |
| 2 | `compr_data_size` | bytes | `zram_stat_read(ZRAM_STAT_COMPR_DATA_SIZE)` (including `PAGE_SIZE` per huge page) |
| 3 | `mem_used_total` | bytes | `zs_get_total_pages(mem_pool) << PAGE_SHIFT` (includes allocator fragmentation and metadata) |
| 4 | `mem_limit` | bytes | `limit_pages << PAGE_SHIFT` |
| 5 | `mem_used_max` | bytes | `stats.max_used_pages << PAGE_SHIFT` |
| 6 | `same_pages` | pages | `zram_stat_read(ZRAM_STAT_SAME_PAGES)` (zero bytes in `zsmalloc`) |
| 7 | `pages_compacted` | pages | `pool_stats.pages_compacted` |
| 8 | `huge_pages` | pages | `zram_stat_read(ZRAM_STAT_HUGE_PAGES)` (currently stored uncompressed) |
| 9 | `huge_pages_since` | pages | `zram_stat_read(ZRAM_STAT_HUGE_PAGES_SINCE)` (cumulative since setup) |

#### `io_stat` (4 columns, `io_stat_show` at line 1974)

| Col | Field | Meaning |
| --- | --- | --- |
| 1 | `failed_reads` | Failed read bios (`stats.failed_reads`) |
| 2 | `failed_writes` | Failed write bios (`stats.failed_writes`) |
| 3 | `invalid_io` | Legacy slot, hardcoded to `0` in current source |
| 4 | `notify_free` | Slots freed by swap-slot-free notifications or `REQ_OP_DISCARD` (`ZRAM_STAT_NOTIFY_FREE`) |

#### `bd_stat` (3 columns, `bd_stat_show` at line 560)

All values are scaled to 4 KiB units via `FOUR_K()`.

| Col | Field | Meaning |
| --- | --- | --- |
| 1 | `bd_count` | Pages currently stored on `backing_dev` |
| 2 | `bd_reads` | Reads served from `backing_dev` |
| 3 | `bd_writes` | Successful writes sent to `backing_dev` |

#### `debug_stat` (`debug_stat_show` at line 2025)

Two lines: `version: 1` followed by `0 <miss_free>`, where `miss_free` counts
`zram_slot_free_notify()` calls that could not acquire `slot_trylock()`.

## Debugfs Interface

### `/sys/kernel/debug/zram/zramX/block_state`

Requires `CONFIG_ZRAM_MEMORY_TRACKING` (`zram_block_state_show`, line 1635).
Each line represents one allocated slot formatted as
`%12lu %12u.%06d %c%c%c%c%c%c\n`:

- Column 1: slot index (`unsigned long`).
- Column 2: last access timestamp (`attr.ac_time` in seconds since boot,
  microseconds printed as `000000`).
- Column 3: six single-character flags (`.` when unset):
  - `s`: `ZRAM_SAME` (same-element filled page)
  - `w`: `ZRAM_WB` (stored on `backing_dev`)
  - `h`: `ZRAM_HUGE` (incompressible full-page object)
  - `i`: `ZRAM_IDLE` (marked idle and not yet accessed again)
  - `r`: recompressed (`get_slot_comp_priority() != 0`)
  - `n`: `ZRAM_INCOMPRESSIBLE` (highest-priority algorithm could not shrink it)

## Common Operational Recipes

### 1. Swap Device

```sh
echo lz4 > /sys/block/zram0/comp_algorithm
echo 512M > /sys/block/zram0/disksize
mkswap /dev/zram0
swapon -p 100 /dev/zram0
cat /sys/block/zram0/mm_stat
```

### 2. Multi-Algorithm Recompression

Configure primary `lzo-rle` and secondary `zstd` (level 3) before setting
`disksize`:

```sh
echo lzo-rle > /sys/block/zram0/comp_algorithm
echo "algo=zstd priority=1" > /sys/block/zram0/recomp_algorithm
echo "priority=1 level=3" > /sys/block/zram0/algorithm_params
echo 256M > /sys/block/zram0/disksize

# After populating /dev/zram0:
echo all > /sys/block/zram0/idle
echo "type=idle threshold=1024 priority=1" > /sys/block/zram0/recompress
```

### 3. Loopback-Backed Writeback

```sh
truncate -s 128M /tmp/zram-backing.img
LOOP=$(losetup --find --show /tmp/zram-backing.img)
echo "$LOOP" > /sys/block/zram0/backing_dev
echo 1 > /sys/block/zram0/compressed_writeback   # optional, must precede disksize
echo 256M > /sys/block/zram0/disksize

# After populating /dev/zram0:
echo all > /sys/block/zram0/idle
echo "type=idle" > /sys/block/zram0/writeback
cat /sys/block/zram0/bd_stat
```

### 4. Clean Reset and Removal

```sh
swapoff /dev/zram0 2>/dev/null || true
umount /dev/zram0 2>/dev/null || true
echo 1 > /sys/block/zram0/reset
# For dynamically added devices (id from hot_add):
# echo <id> > /sys/class/zram-control/hot_remove
```
