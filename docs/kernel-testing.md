# Kernel testing with virtme-ng

`virtme-ng` (`vng`) boots a built Linux kernel in a lightweight QEMU guest
using the host root filesystem through a read-only 9p mount with a temporary
overlay. The `ks` helper wraps the local workflow for isolated task worktrees,
incremental out-of-tree builds, paired baseline builds, and `sched_ext` tests.

## Requirements

- Linux host with KVM (`/dev/kvm`). Without KVM, `vng` falls back to TCG and
  runs much slower.
- `qemu-system-x86_64` and `virtme-ng` >= 1.26 (`vng`,
  `virtme-configkernel`) on `PATH`. `ks build` needs
  `virtme-configkernel --no-update` (added in 1.23) and `--configitem`
  (added in 1.26). Older distro packages, such as 1.22 on Ubuntu 24.04,
  fail with `unrecognized arguments`. Install a newer release with
  `pip3 install --user --upgrade virtme-ng` and ensure
  `$HOME/.local/bin` precedes `/usr/bin` on `PATH`.
- kernel build dependencies and a kernel source tree managed under the
  local `ks` workspace. Keep the source tree clean of in-tree build
  leftovers such as `.config` and `include/config/` because `ks` uses
  out-of-tree `O=<build-dir>` builds and `make` refuses a dirty source
  tree with `The source tree is not clean`. Run `make mrproper` in the
  affected `src/<task>` worktree to clean it.
- a writable out-of-tree build directory for the kernel.

## 1. Minimal workflow for a kernel fix

Use one task worktree for the fix. The example below fixes a `sched_ext`
kernel bug, so it builds with `configs/scx.config`.

```bash
# Create the task worktree from the target mirror and base ref.
ks new my-fix --base sched-ext:for-7.5-fixes

# Edit and commit the fix in src/my-fix, then build the patched kernel and
# its baseline from meta.txt.
ks build my-fix --config scx --with-base

# Boot the patched kernel, interactively or with one command.
ks run my-fix --variant default --cpus 4 --memory 4G
ks run my-fix --variant default --cpus 4 --memory 4G --exec 'uname -a'

# Boot the baseline kernel built from the same config.
ks run my-fix --variant default-base --cpus 4 --memory 4G
```

What `ks build my-fix --config scx --with-base` does:

- builds the current `src/my-fix` worktree into `build/my-fix/default`
- builds the pinned `base_commit` into `build/my-fix/default-base`
- caches the baseline source worktree under `src/.base/<mirror>-<short>`
- uses the host architecture target (`bzImage` on x86_64, `Image` on arm64)
- builds `bzImage modules` and updates `artifacts/my-fix/build-*.txt`

Useful details:

- `--variant default` selects the patched kernel and `--variant default-base`
  selects its paired baseline.
- `--with-base` does not fetch remote branches. The baseline stays pinned to
  `base_commit` in `artifacts/my-fix/meta.txt` until `ks rebase my-fix --base
  <mirror>:<ref>` updates it.
- Reusing the same build directory and requested config reuses the existing
  `.config` and compiles incrementally.
- Changing `--config`, `--configitem`, or `--compiler` regenerates `.config`
  and rebuilds affected objects while retaining the build directory.
- `build/<task>/<variant>/.ks-config-hash` records the requested config
  fingerprint so a config change is not silently skipped.
- `ks run` defaults to four guest CPUs, `4G` memory, and the `root` user.
- `ks run` passes `LANG=C.UTF-8` and `LC_ALL=C.UTF-8` to the guest kernel
  command line so readline and terminal input handle UTF-8 characters, including
  Vietnamese text. Pass `--append LANG=...` or `--append LC_ALL=...` to override
  either locale.
- `ks run` disables the QEMU monitor by default so `Ctrl-A` reaches Bash
  directly as beginning-of-line. Pass `--monitor` to keep the virtme-ng monitor
  enabled and use `Ctrl-A` as the QEMU escape prefix.

## 2. Minimal workflow for a userspace scx scheduler

The `scx` workflow builds a scheduler binary, stages it, and runs it against
a chosen kernel task.

### Set up an scx userspace workspace (Optional)

Required only for userspace `sched_ext` scheduler testing. Clone the
`sched_ext` userspace repository into a named workspace:

```bash
ks scx setup scx-dev
ks scx status
```

To clone from an existing local checkout or start from a specific branch:

```bash
ks scx setup scx-dev --source $HOME/workspace/sched_ext/scx
ks scx setup scx-dev --branch main
```

Workspaces are stored under `studies/sched_ext/scx/<name>`. Use `--src
<name>` or the workspace name where a command expects it.

### Build and run

```bash
# Build and stage the patched scheduler plus its baseline.
# Workspace resolution finds the workspace containing the scheduler crate.
ks scx build scx_p2dq --src scx-dev --with-base
```

Staged binaries and metadata are written under:

```text
build/scx/<workspace>/<profile>/<sched>-patched
build/scx/<workspace>/<profile>/<sched>-base
```

For example, `scx_p2dq` in workspace `scx-dev` is staged at:

```text
build/scx/scx-dev/release/scx_p2dq-patched
build/scx/scx-dev/release/scx_p2dq-base
```

Run the patched scheduler with the patched kernel and an interactive shell:

```bash
ks scx run scx_p2dq --kernel my-fix
```

The interactive command automatically:

1. starts `scx_p2dq` as root in the guest background
2. waits for `/sys/kernel/sched_ext/state` to become `enabled`
3. opens an interactive guest shell in a PTY with `SCX_BIN`, `SCX_SCHED`,
   and `SCX_KERNEL_CONFIG` exported and `LANG`/`LC_ALL` set to `C.UTF-8`
4. stops the scheduler and verifies `disabled` when you exit the shell using
   `exit` or `Ctrl-D`

`--user <name>` opens the interactive shell as that guest user while the
scheduler continues to start as root, which is required to load sched_ext.
In `--script` and `--exec` mode, `--user <name>` runs the custom command as
that user. The `--user` default is `root`. Pressing `Ctrl-C` interrupts the
foreground guest command without stopping the VM or the scheduler. Exit the
shell with `exit` or `Ctrl-D` to stop the scheduler.

### Guest banner

`ks build` sets `LOCALVERSION=-<task>` so `uname -r` identifies each task
build. For interactive `ks run` and `ks scx run` sessions on `x86_64`,
`ks setup` and `ks run` sync [tools/virtme-ng-init](../tools/virtme-ng-init)
into `virtme/guest/bin/virtme-ng-init` (backing up any stock binary to
`.orig`) when that directory is writable. On read-only system packages,
`ks setup` keeps `virtme-ng`'s default banner and prints an optional
`sudo install` command.

The interactive prompt shows the running kernel version (without any legacy
`-virtme` suffix), the scheduler name, and the current directory, for
example `7.4.0-my-fix scx_p2dq ~/workspace/kernel_study#`. The directory uses Bash
`\w` with `PROMPT_DIRTRIM=2`, so `$HOME` is abbreviated as `~` and deep paths
stay compact. The PTY provides normal line editing, Tab completion, and
UTF-8 input for Vietnamese and other non-ASCII text. Toggle any host input
method to English while typing shell commands, because a composition method
such as Telex can transform words before the guest receives them.

For an automated workload test with a clean start and shutdown check:

```bash
ks scx test scx_p2dq --kernel my-fix \
  --workload 'stress-ng --cpu 4 --timeout 3s'
```

Without `--workload`, `ks scx test` sleeps for the default `--duration 3`
seconds before checking clean shutdown.

### Baseline comparisons for scx

Choose the kernel baseline and the scheduler baseline independently:

| Comparison | Command |
|---|---|
| patched kernel + patched scheduler | `ks scx run <sched> --kernel <task>` |
| baseline kernel + patched scheduler | `ks scx run <sched> --kernel <task> --variant default-base` |
| patched kernel + baseline scheduler | `ks scx run <sched> --kernel <task> --base` |
| baseline kernel + baseline scheduler | `ks scx run <sched> --kernel <task> --variant default-base --base` |

`--variant default-base` selects the kernel built at `base_commit`. `--base`
selects the staged scheduler binary built from the scheduler workspace
baseline. `--with-base` is a build option only and is not valid for `ks scx
run` or `ks scx test`.

### Custom script or command mode

Passing `--script` or `--exec` keeps the runner non-automated. The command
runs with `SCX_BIN`, `SCX_SCHED`, and `SCX_KERNEL_CONFIG` exported, and the
script controls when to start and stop the scheduler:

```bash
ks scx run scx_p2dq --kernel my-fix --script bench.sh
ks scx run scx_p2dq --kernel my-fix --exec 'echo "$SCX_BIN"; echo "$SCX_SCHED"'
```

The wrapper exports the scheduler path and metadata. `ks scx test` is the
automated start-workload-stop mode. `ks scx run` without `--script` or
`--exec` is the interactive auto-start mode described above.

Additional useful options:

- `--sched-args '<flags>'`: pass flags to the scheduler in interactive
  auto-start or in `ks scx test`.
- `--ready-timeout <sec>`: bound the wait for `state=enabled` (default 20).
- `--user <name>`: choose the interactive shell or custom command user,
  default `root`.
- `--profile <name>`: choose the Cargo profile, default `release`.
- `--src <path|name>`: override workspace auto-resolution.
- `--bin <path>`: use an explicit scheduler binary instead of staged lookup.

`ks scx build` stages the binary after building. If a patched scheduler has
not been staged, `ks scx run` and `ks scx test` fall back to the workspace
`target/<profile>/<sched>` binary and print a notice. The `--base` scheduler
requires a staged `<sched>-base` binary.

### Scx workspace review and branch switching

`ks scx list` follows the same table layout and summary style as `ks list` and
shows each Cargo workspace, current branch, local branch count, dirty count,
Cargo cache size, and staged binary size.

Each scx Cargo workspace keeps one git checkout. This avoids duplicating large
Cargo target directories and keeps `ks scx build`, `run`, and `test` mapped to
a stable workspace path. Use `ks scx switch` to move between branches in that
checkout and `ks scx review` to inspect the diff before building.

```bash
ks scx review scx-dev --branches
ks scx review scx-dev
ks scx review scx-dev <branch>
ks scx review scx-dev --branch <branch>
ks scx review scx-dev --base upstream/main --full
ks scx switch scx-dev <branch>
ks scx switch <branch> --src scx-dev
ks scx switch <branch> --src scx-dev --autostash
```

`ks scx review <workspace> --branches` lists the local branches in a workspace
with a `*` current marker, head hash, commits ahead of the default upstream
base, and the latest subject line. The positional shorthand
`ks scx review <workspace> branches` is also accepted. The ahead count is `-`
when a shallow checkout has no merge-base with the available `upstream/main`,
`origin/main`, or `main` ref.

`ks scx review` resolves a workspace name, scheduler crate name, or path and
prints the branch, base commit, commits under review, and diffstat. By default
it reviews the branch checked out in that workspace. A second positional
branch argument or `--branch <branch>` reviews another local branch or ref
read-only without switching the worktree. Its default base is the merge-base
with `upstream/main`, `origin/main`, or `main`, and `--base <ref>` selects an
explicit base.

`ks scx switch` switches to an existing local branch or creates a local
tracking branch from the matching `upstream` or `origin` remote branch. It
refuses tracked uncommitted changes unless `--autostash` is passed, and
`--dry-run` prints the planned commands. Staged binaries are not rebuilt by a
switch, so rebuild with `ks scx build` before testing a different branch.

### Rebase an scx workspace branch

`ks scx rebase` and its `sync` alias rebase the branch currently checked out in
one workspace onto the upstream target branch. A positional workspace name or
`--src` selects the workspace. The default target is `<remote>/main`, using
`upstream` when present and otherwise `origin`. Pass `--base <ref>` to choose
another target, `--no-fetch` to use local refs, `--autostash` to preserve
tracked changes, or `--reset` to hard-reset instead of rebasing.

```bash
ks scx rebase scx-dev --base upstream/main --autostash
ks scx rebase --src scx-dev --base upstream/main --no-fetch --dry-run
ks scx sync scx-dev --base origin/main
```

`ks scx rebase` refuses detached HEAD and tracked uncommitted changes unless
`--autostash` is given. To rebase another branch in the single-worktree
workflow, switch to it first with `ks scx switch`.

### Kernel config for sched_ext

Use `configs/scx.config` for the kernel when testing `sched_ext` and
userspace `scx` schedulers. It enables `CONFIG_SCHED_CLASS_EXT`, BPF/BTF,
`CONFIG_KALLSYMS_ALL`, cgroup scheduling, ftrace/kprobes, `schedutil`, and
`CONFIG_IKCONFIG_PROC`. `CONFIG_IKCONFIG` and `CONFIG_IKCONFIG_PROC` expose
`/proc/config.gz` so `libbpf` can resolve BPF `__kconfig` externs such as
`CONFIG_NO_HZ_IDLE` in `scx_lavd` without failing load with `-EINVAL`.
Combine `configs/scx.config` with `configs/lockdep.config` or
`configs/kasan.config` when debugging locking or memory lifetimes.

## Direct virtme-ng invocation

When a direct `vng` run is needed, configure an out-of-tree build with a
virtme-ready base and the required fragment, then boot the build directory:

```bash
KERNEL_SRC=../linux
BUILD_DIR="$PWD/out/linux"
(cd "$KERNEL_SRC" && virtme-configkernel --defconfig --no-update \
    --custom "$OLDPWD/configs/scx.config" O="$BUILD_DIR")
make -C "$KERNEL_SRC" O="$BUILD_DIR" -j"$(nproc)" bzImage modules
vng --run "$BUILD_DIR" --cpus 4 --memory 4G --exec 'uname -a'
```

Use a separate build directory for each config variant. Pass the build
directory to `vng --run` rather than only `arch/x86/boot/bzImage` so the guest
can load modules from the same build. Omit `--exec` for an interactive shell.

## Runtime and guest notes

- `--cpus N` and `--memory SIZE` set guest CPU count and memory.
- `--exec 'command'` runs a command and exits. Omit it for interactive use.
- `--rwdir PATH` exposes a host directory read-write in the guest. Prefer it
  over a read-write host root.
- `--disk PATH` attaches a disk image. `--append ARG` adds a kernel command
  line option.
- `ks run` passes `--disable-monitor` by default, so the QEMU monitor is not
  muxed with the serial console. Pass `--monitor` to enable it and use `Ctrl-A`
  as the QEMU escape prefix, where `Ctrl-A` twice sends one literal `Ctrl-A` to
  the guest.
- Avoid multiple concurrent `vng --pin` guests on this host.
- Multi-line guest commands cannot use `vng --exec` directly. Use `ks run
  --exec-file <script>` or `ks scx run --script <script>`.
