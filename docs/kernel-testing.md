# Kernel testing with virtme-ng

`virtme-ng` (`vng`) boots a built Linux kernel in a lightweight QEMU guest
using the host root filesystem through a read-only 9p mount with a temporary
overlay. This supports a fast edit-build-test loop for kernel studies without
creating a separate root filesystem for every test.

## Requirements

- Linux host with KVM (`/dev/kvm`). Without KVM, `vng` falls back to TCG and
  runs much slower.
- `qemu-system-x86_64` and `virtme-ng` (`vng`, `virtme-configkernel`) on
  `PATH`.
- kernel build dependencies and a kernel source checkout.
- a writable out-of-tree build directory for the kernel.

## Build a test kernel

Configure an out-of-tree build with a virtme-ready base configuration and a
fragment from `configs/`:

```bash
export KERNEL_SRC=../linux
export BUILD_DIR="$PWD/out/linux"

(cd "$KERNEL_SRC" && virtme-configkernel --defconfig --no-update \
    --custom "$OLDPWD/configs/debug.config" O="$BUILD_DIR")

make -C "$KERNEL_SRC" O="$BUILD_DIR" -j"$(nproc)" bzImage modules
```

`virtme-configkernel` enables the virtio, 9p, overlay, and console options
required by the guest. On x86_64 the kernel targets are `bzImage modules`. On
arm64 they are `Image modules`. Use a separate build directory for each config
variant and keep it for incremental rebuilds.

## Example: boot and run a command

```bash
vng --run "$BUILD_DIR" --cpus 4 --memory 4G \
    --exec 'uname -a; cat /proc/version'
```

The command runs as root inside the guest and exits after the command
completes. Omit `--exec` to start an interactive shell in the guest. The
output of `uname -a` and `/proc/version` verifies which kernel release and
build configuration were booted.

## Runtime options

- `--cpus N`, `--memory SIZE`: set guest CPU count and memory size.
- `--exec "command"`: run one command non-interactively. Omit it for an
  interactive shell.
- `ks run` starts the guest as `root` by default; use `--user NAME` to select
  another guest account.
- `--rwdir PATH`: expose a host directory read-write inside the guest.
- `--disk PATH`: attach a disk image to the guest.
- `--root PATH`: boot with a specific root filesystem or chroot.
- `--append "ARG"`: add a kernel command-line option.

If the requested `ks run` variant has not been built, the error lists the
available variants that contain a kernel image. A missing value for
`--variant` prints the same choices.

Pass the build directory (not only `arch/x86/boot/bzImage`) to `vng --run` so
the guest can load modules produced in the same build. Avoid `--rw`, which
exposes the host root filesystem read-write. Prefer `--rwdir` for controlled
data exchange. When using `--pin`, run only one pinned guest at a time because
multiple concurrent pinned guests are not supported.

## Testing sched_ext schedulers

Use `configs/scx.config` when building a kernel for `sched_ext` and userspace
`scx` schedulers. It enables `CONFIG_SCHED_CLASS_EXT`, BPF/BTF,
`CONFIG_KALLSYMS_ALL`, cgroup scheduling, ftrace/kprobes, `schedutil`, and
`CONFIG_IKCONFIG_PROC`. `CONFIG_IKCONFIG` and `CONFIG_IKCONFIG_PROC` expose
`/proc/config.gz` so `libbpf` can resolve BPF `__kconfig` externs (such as
`CONFIG_NO_HZ_IDLE` in `scx_lavd`) without failing load with `-EINVAL`.
Combine `configs/scx.config` with `configs/lockdep.config` or
`configs/kasan.config` when debugging locking or memory lifetimes.

The local `ks scx` helper (`scripts/ks-scx`) builds Rust `scx` workspaces
using the workspace Cargo cache (`<workspace>/target` by default), stages the
resulting binaries under `build/scx/<workspace>/<profile>/` with separate
`<sched>-patched` and `<sched>-base` names, and tests them inside a `virtme-ng`
guest:

```bash
ks scx status
ks scx rebase --src <workspace>
ks scx build scx_lavd --src <workspace>
ks scx build scx_lavd --src <workspace> --with-base
ks scx test scx_lavd --src <workspace> --base --kernel <task> --variant repro
ks scx test scx_lavd --src <workspace> --kernel <task> --variant repro \
    --cpus 4 --memory 2G --sched-args '--balanced --stats 1' \
    --workload 'stress-ng --cpu 4 --timeout 3s'
ks scx run scx_lavd --src <workspace> --kernel <task> --script bench.sh
ks scx run scx_lavd --src <workspace> --kernel <task>
```

`ks scx rebase` (alias `sync`) fetches the upstream branch (defaulting to
`upstream/main`, then `origin/main`) and rebases the current branch. Pass
`--autostash` to preserve tracked changes, `--no-fetch` for local refs, or
`--reset` to hard-reset. `ks scx build` stages the current workspace binary as
`build/scx/<workspace>/<profile>/<sched>-patched` without touching any saved
baseline. Adding `--with-base` also builds the baseline commit (defaulting to
`merge-base` with `upstream/main`) and stages it as
`build/scx/<workspace>/<profile>/<sched>-base`, reusing the same Cargo target
cache. Each staged binary has a sidecar `.meta` file recording its ref and
commit. Pass `--base` to `ks scx test` or `ks scx run` to execute
`<sched>-base`, or omit `--base` to execute `<sched>-patched`.

`ks scx test` waits for `/sys/kernel/sched_ext/state` to report `enabled`, runs
the workload, stops the scheduler with PID-scoped `SIGTERM`, and checks that
`sched_ext` returns to `disabled`.

`ks scx run` has two modes. With `--script` or `--exec`, it runs that command
with `SCX_BIN`, `SCX_SCHED`, and `SCX_KERNEL_CONFIG` exported, and the command
controls when to start and stop the scheduler. Without `--script` or `--exec`,
it starts the selected scheduler in the background, waits for
`sched_ext/state=enabled`, and opens an interactive shell. Exiting the shell
stops the scheduler and verifies that `sched_ext` returns to `disabled`.
`--sched-args` passes flags to the scheduler in this interactive mode, and
`--ready-timeout` bounds the wait for `enabled`.

When `--src` is omitted, `ks scx` selects the workspace containing the named
scheduler crate or staged binary. For a patched scheduler without a staged
binary, it falls back to the workspace `target/<profile>/<sched>` binary and
prints a notice. For multi-line guest commands, pass `ks run --exec-file
<script>` or `ks scx run --script <script>` because `vng --exec` rejects
command strings containing newlines.
