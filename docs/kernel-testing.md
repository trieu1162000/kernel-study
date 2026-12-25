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
- `--rwdir PATH`: expose a host directory read-write inside the guest.
- `--disk PATH`: attach a disk image to the guest.
- `--root PATH`: boot with a specific root filesystem or chroot.
- `--append "ARG"`: add a kernel command-line option.

Pass the build directory (not only `arch/x86/boot/bzImage`) to `vng --run` so
the guest can load modules produced in the same build. Avoid `--rw`, which
exposes the host root filesystem read-write. Prefer `--rwdir` for controlled
data exchange. When using `--pin`, run only one pinned guest at a time because
multiple concurrent pinned guests are not supported.
