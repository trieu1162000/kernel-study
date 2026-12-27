# zram Study

This study documents the Linux `zram` compressed RAM block device and its
backing `zsmalloc` allocator through staged learning guides, a System
Architecture Document (SAD), modular feature Software Design Documents (SDDs)
with embedded Mermaid and ASCII schematics, and hands-on VM labs.

## Pinned Baseline

All source paths, line numbers, symbols, sysfs attributes, and behaviors in this
study are verified against upstream mainline:

- Kernel version: `Linux v7.4-rc2-24879-g19ccdec18fd3` (v7.5 merge window)
- Commit: `19ccdec18fd37b0d8444f1eccf231f2e344450a2`
- `zram` maintainers (`MAINTAINERS`): Minchan Kim (`minchan@kernel.org`),
  Sergey Senozhatsky (`senozhatsky@chromium.org`)
- `zram` mailing list: `linux-kernel@vger.kernel.org`
- `zsmalloc` mailing list: `linux-mm@kvack.org`
- Mainline paths: `drivers/block/zram/`, `include/linux/zsmalloc.h`,
  `mm/zsmalloc.c`, `mm/zpdesc.h`, `Documentation/admin-guide/blockdev/zram.rst`,
  `Documentation/mm/zsmalloc.rst`, `tools/testing/selftests/zram/`

## Reading Order

If you are new to kernel subsystem study, start with the reusable
[study methodology](../../docs/study-methodology.md), then work through these
documents in order:

1. [docs/roadmap.md](docs/roadmap.md): six-stage study checklist, exit
   criteria, curated upstream commits, and progression to patch review.
2. [docs/usage-and-api.md](docs/usage-and-api.md): Kconfig options, sysfs and
   debugfs ABI reference, stat columns, and practical recipes.
3. [docs/architecture.md](docs/architecture.md): SAD covering layered
   architecture, source map, object ownership, and global locking hierarchy.
4. [docs/design.md](docs/design.md): SDD index linking to five focused feature
   SDDs and cross-mechanism invariants:
   - [design/lifecycle.md](docs/design/lifecycle.md)
   - [design/io-path.md](docs/design/io-path.md)
   - [design/zcomp.md](docs/design/zcomp.md)
   - [design/post-processing.md](docs/design/post-processing.md)
   - [design/zsmalloc.md](docs/design/zsmalloc.md)
5. [docs/labs.md](docs/labs.md): six reproducible VM labs covering selftests,
   `mm_stat` experiments, `ftrace`, writeback/recompression, `lockdep`/`KASAN`
   stress testing, and Sashiko-style patch review.

## Scope and Limitations

This section is the single canonical scope and limitations statement for the
`zram` study.

- Documentation covers only the mainline `zram` and `zsmalloc` implementation
  at `Linux v7.4-rc2-24879-g19ccdec18fd3`
  (`19ccdec18fd37b0d8444f1eccf231f2e344450a2`). Out-of-tree prototypes and
  local experimental branches are excluded.
- Source line references reflect the pinned commit and may drift on newer or
  older kernels. Always check symbol names alongside line numbers when reading
  a different tree.
- No benchmark throughput or latency numbers are reported yet. Future
  evaluation results belong in `docs/evaluation.md` and `results/` backed by
  reproducible scripts and manifests.
- Architecture and design notes reflect 64-bit behavior by default. Where
  32-bit or big-endian behavior differs (such as `ZRAM_ENTRY_LOCK_BIT` or
  `ZS_OBJ_CLASS_BITS`), the difference is called out explicitly.

## Related Repository Guides

- [docs/kernel-testing.md](../../docs/kernel-testing.md): building and booting
  kernels with `virtme-ng`.
- [docs/review-workflow.md](../../docs/review-workflow.md): Sashiko-style
  staged patch review workflow.
- [configs/zram.config](../../configs/zram.config): config fragment enabling
  all `zram` backends, multi-comp, writeback, and memory tracking.

## License

Documentation is licensed under CC BY-SA 4.0. See
[docs/LICENSE.md](../../docs/LICENSE.md).
