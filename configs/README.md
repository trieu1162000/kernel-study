# Kernel config fragments

Optional fragments for kernel study builds and virtme-ng test runs. Pass a
fragment with `vng --config <file>` or merge it into a base configuration with
`scripts/kconfig/merge_config.sh`.

- `virtme.config` — virtio, 9p, overlay, vsock, and pseudo-filesystem options
  for virtme-ng guests. `vng-configkernel` already adds most of these to its
  default configuration.
- `debug.config` — debug info, BTF, ftrace, kprobes, dynamic debug, and magic
  sysrq.
- `kasan.config` — KASAN with stack traces.
- `kcsan.config` — KCSAN strict mode.
- `lockdep.config` — lockdep and atomic-sleep checks.
- `bpf.config` — BPF syscall, JIT, tracing, and BTF options.
- `scx.config` — `sched_ext`, BPF/BTF, kallsyms, cgroup scheduling,
  ftrace/kprobes, `schedutil`, and `/proc/config.gz` (`IKCONFIG`) for `scx`
  schedulers.
- `zram.config` — zram, zsmalloc, multi-compression, all zram compression
  backends, writeback, and memory tracking.
