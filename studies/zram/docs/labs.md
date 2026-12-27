# zram Hands-On Labs

Six progressive VM labs to verify `zram` and `zsmalloc` behavior against live
kernel code at `Linux v7.4-rc2-24879-g19ccdec18fd3`
(`19ccdec18fd37b0d8444f1eccf231f2e344450a2`). All commands assume the
`virtme-ng` workflow described in
[docs/kernel-testing.md](../../../docs/kernel-testing.md).

## Lab 1: Boot and Run Upstream Selftests

Build a test kernel combining [configs/zram.config](../../../configs/zram.config)
with a virtme configuration (or run `ks build <task> --variant default` in your
local workspace), then run upstream selftests inside the guest:

```sh
vng --run "$BUILD_DIR" --cpus 4 --memory 4G --exec '
  uname -a
  cat /sys/block/zram0/comp_algorithm
  make -C tools/testing/selftests/zram run_tests
'
```

Verify:

- `comp_algorithm` lists `[lzo-rle] lzo lz4 lz4hc zstd deflate 842`.
- `zram01.sh` and `zram02.sh` pass or report explicit skipped checks if a
  userspace tool is missing.
- Read `tools/testing/selftests/zram/zram_lib.sh` to see how upstream sets up,
  verifies, and tears down devices.

## Lab 2: Measure `mm_stat` Across Three Page Distributions

Boot an interactive guest and write 64 MiB of three distinct patterns to a
256 MiB `zram0` device:

```sh
echo lz4 > /sys/block/zram0/comp_algorithm
echo 256M > /sys/block/zram0/disksize

# 1. Zero-filled (expect same_pages = 16384, mem_used_total = 0)
dd if=/dev/zero of=/dev/zram0 bs=4k count=16384 status=none
cat /sys/block/zram0/mm_stat

# 2. Repetitive compressible data (expect compr_data_size << orig_data_size)
yes "zram study line 0123456789abcdef" | dd of=/dev/zram0 bs=4k count=16384 status=none
cat /sys/block/zram0/mm_stat

# 3. Incompressible random bytes (expect huge_pages increase)
dd if=/dev/urandom of=/dev/zram0 bs=4k count=16384 status=none
cat /sys/block/zram0/mm_stat

# Compare before and after compaction
echo 1 > /sys/block/zram0/compact
cat /sys/block/zram0/mm_stat
echo 1 > /sys/block/zram0/reset
```

Questions to answer in your study notes:

- Why does `mem_used_total` exceed `compr_data_size` for compressible writes?
- Why does `huge_pages` track current huge entries while `huge_pages_since`
  never decreases until `reset`?
- What is the ratio between `compr_data_size` and `mem_used_total` (allocator
  space efficiency) in step 2?

## Lab 3: Trace Live I/O Hot Paths with `ftrace`

Use `function_graph` inside the guest to watch real calls for write and read
operations:

```sh
echo lz4 > /sys/block/zram0/comp_algorithm
echo 64M > /sys/block/zram0/disksize
cd /sys/kernel/tracing
echo 0 > tracing_on
echo function_graph > current_tracer
echo zram_submit_bio > set_graph_function
echo 1 > tracing_on

yes "zram trace payload 0123456789abcdef" | dd of=/dev/zram0 bs=4k count=2 status=none
dd if=/dev/zram0 of=/dev/null bs=4k count=2 status=none

echo 0 > tracing_on
head -n 90 trace
```

Observe:

- On write: `zram_bio_write` -> `zram_bvec_write` -> `zram_write_page` ->
  `zcomp_cstrm_get` -> `zcomp_compress` -> `slot_lock` -> `slot_free` ->
  `zs_store` -> `zcomp_cstrm_put` -> `slot_unlock`.
- On read: `zram_bio_read` -> `zram_bvec_read` -> `zram_read_page` ->
  `slot_lock` -> `read_from_zspool` -> `read_compressed_page` ->
  `zs_obj_read_sg_begin` -> `zcomp_dstrm_get` -> `zcomp_decompress` ->
  `zcomp_dstrm_put` -> `zs_obj_read_sg_end` -> `slot_unlock`.
- Switch `comp_algorithm` to `zstd` before `disksize` and compare `zcomp_dstrm_get`
  behavior (exclusive mode borrowing idle CPU streams vs. `lz4` shared mode).

## Lab 4: Idle, Recompression, Writeback, and `block_state`

Configure multi-algorithm recompression and a loopback backing device before
setting `disksize`:

```sh
truncate -s 64M /tmp/backing.img
LOOP=$(losetup --find --show /tmp/backing.img)

echo lzo-rle > /sys/block/zram0/comp_algorithm
echo "algo=zstd priority=1" > /sys/block/zram0/recomp_algorithm
echo "priority=1 level=3" > /sys/block/zram0/algorithm_params
echo "$LOOP" > /sys/block/zram0/backing_dev
echo 64M > /sys/block/zram0/disksize

# Populate compressible text plus incompressible pages
yes "compressible zram payload abcdef0123456789" | dd of=/dev/zram0 bs=4k count=512 status=none
dd if=/dev/urandom of=/dev/zram0 bs=4k seek=512 count=64 status=none

echo all > /sys/block/zram0/idle
head -n 5 /sys/kernel/debug/zram/zram0/block_state
sed -n '513,517p' /sys/kernel/debug/zram/zram0/block_state

echo "type=idle priority=1" > /sys/block/zram0/recompress
cat /sys/block/zram0/mm_stat
head -n 5 /sys/kernel/debug/zram/zram0/block_state

echo "type=huge" > /sys/block/zram0/writeback
cat /sys/block/zram0/bd_stat
sed -n '513,517p' /sys/kernel/debug/zram/zram0/block_state

echo 1 > /sys/block/zram0/reset
losetup -d "$LOOP"
rm -f /tmp/backing.img
```

Verify the flag transitions in `block_state`: `i` appears after `idle`, `r`
appears on slots shrunk by `zstd`, `h` marks random pages, and `w` appears
after writeback. Also retry with `echo 1 > /sys/block/zram0/compressed_writeback`
before `disksize` and inspect `bd_stat` and `ftrace` for
`zram_deferred_decompress`.

## Lab 5: Concurrency Stress Under `lockdep` and `KASAN`

Build a debug kernel combining [configs/zram.config](../../../configs/zram.config),
[configs/lockdep.config](../../../configs/lockdep.config), and
[configs/kasan.config](../../../configs/kasan.config). Inside the guest, run
concurrent writers, readers, and `compact` while monitoring `dmesg`:

```sh
echo 128M > /sys/block/zram0/disksize

(
  i=0
  while [ "$i" -lt 200 ]; do
    dd if=/dev/urandom of=/dev/zram0 bs=4k seek=$((i % 1024)) count=8 status=none
    i=$((i + 1))
  done
) &
P1=$!

(
  i=0
  while [ "$i" -lt 200 ]; do
    dd if=/dev/zram0 of=/dev/null bs=4k skip=$((i % 1024)) count=8 status=none
    echo 1 > /sys/block/zram0/compact
    i=$((i + 1))
  done
) &
P2=$!

wait "$P1" "$P2"
dmesg | grep -iE 'lockdep|kasan|bug:|warning:|call trace' || echo "clean"
echo 1 > /sys/block/zram0/reset
```

Check `debug_stat` after testing a swap workload to see `miss_free`, and keep
cleanup strictly PID-scoped (`wait "$P1" "$P2"`).

## Lab 6: Git Archaeology and Sashiko-Style Patch Review

Practice reviewing real upstream commits before writing your own patches. Run
`git show <commit>` on commits from the curated table in
[roadmap.md](roadmap.md) (for example `8c04aed724cd`, `a8869aa1c361`,
`7132ac6e462a`, and `494334f65a10`). For each commit, answer the review stages
from [docs/review-workflow.md](../../../docs/review-workflow.md):

1. **Goal**: what invariant or scalability problem motivated the change?
2. **Execution flow**: trace the caller chain 1 to 2 hops above and below.
3. **Locking / resources**: verify lock acquisition/release order and unwind
   paths on every error return against the cross-mechanism invariants in
   [design.md](design.md).
4. **Verification**: could you trigger the issue with stock tools (`echo`, `dd`,
   `cat`) and verify the fix in `virtme-ng`?

Once comfortable with past commits, read recent `zram:` and `zsmalloc:` threads
on `lore.kernel.org` and draft your own review checklist notes locally before
sending public `Reviewed-by:` or `Tested-by:` replies.
