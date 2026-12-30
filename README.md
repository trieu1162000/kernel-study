# kernel-study

Public study notes, architecture documentation, reproducible benchmark
harnesses, and curated results for Linux kernel subsystems.

## Feature

- Architecture and code-path documentation, especially when studying some kernel subsystems.
- Seperating multiple worktree to work mutually when you have code changes in different subsystems or tasks.
- Quickly building/testing kernel code changes (utilizing and wrapping
[virtme-ng](https://github.com/arighi/virtme-ng)).
- Supporting kernel contributing (review workflows (mirror sashiko's style), patch generating, and so on).

## Prerequisites

- **Linux machine** with standard kernel build dependencies.
- **QEMU** (`qemu-system-x86_64`), with KVM (`/dev/kvm`) optional for x86 hardware acceleration.
- **`virtme-ng` >= 1.26** (see [virtme-ng](https://github.com/arighi/virtme-ng) for installation).

## Getting started

### Install `ks`
From the repository root, symlink `ks` into `/usr/bin` (or any directory in your `PATH`):

```bash
sudo ln -s $PWD/scripts/ks /usr/bin/ks
```
*`ks` resolves its symlink to locate the repository root. Install `ccache` to speed up subsequent kernel builds.*

### Initialize workspace
Prepare the Linux mirror, create `src/base`, and build the base kernel:

```bash
# Clone mirror from kernel.org
ks setup

# Or reuse an existing local Linux checkout
# Helpful only if you already clone kernel source in somewhere
ks setup --source $HOME/workspace/external/linux
```

* `--source <path>`: Links the local repo's `.git` metadata into `mirrors/linux.git`
(backs up any existing non-bare directory with a timestamp).
* `--base-task <name>`: Sets a custom base task name instead of `base`.
* Guest banner (optional): `ks setup` installs
  [tools/virtme-ng-init](tools/virtme-ng-init) when `virtme-ng`'s
  `guest/bin` directory is writable, or prints the `sudo install` command
  for system packages. See
  [Guest banner](docs/kernel-testing.md#guest-banner).

### Manual setup (Alternative)
To prepare the mirror and base task manually instead of using `ks setup`:

```bash
mkdir -p mirrors
git clone --mirror https://kernel.org mirrors/linux.git
ks bases
ks new base --base linux:master
ks build base
```

### Run a VM for testing
Boot the built kernel interactively or run a single command with `--exec`:

```bash
ks run base
ks run base --exec 'uname -mr'
```

```text
  _                        _           _             _
 | | _____ _ __ _ __   ___| |      ___| |_ _   _  __| |_   _
 | |/ / _ \ '__| '_ \ / _ \ |_____/ __| __| | | |/ _` | | | |
 |   <  __/ |  | | | |  __/ |_____\__ \ |_| |_| | (_| | |_| |
 |_|\_\___|_|  |_| |_|\___|_|     |___/\__|\__,_|\__,_|\__, |
                                                       |___/
   kernel version: 7.4.0-base x86_64
   (CTRL+d to exit)

root@virtme-ng:#
```

### Other
* **Conventions:** [Documentation guide](docs/README.md)
* **Testing:** [Kernel testing with virtme-ng](docs/kernel-testing.md)
* **Studies:** Topic-specific notes, harnesses, and curated results live under `studies/<topic>/`.

## Repository layout

- `docs/` — documentation guide, methodology, and shared figures.
- `studies/<topic>/` — per-topic study notes, harnesses, and results.
- `configs/` — reusable kernel configuration fragments.
- `tools/` — custom `x86_64` `virtme-ng-init` binary for the guest banner.
- `tests/` — repository checks.
- `.github/` — continuous integration checks.
- `.githooks/` — commit-message validation hook.

## Checks

Run the static checks before every commit:

```bash
make check
```

Install the commit-message hook once per clone:

```bash
make install-hooks
```

The checks validate Markdown links, repository content hygiene, and commit
message format.

## License

Documentation is licensed under CC BY-SA 4.0. See
[docs/LICENSE.md](docs/LICENSE.md). Source code and scripts are licensed under
GPL-2.0-only. See [LICENSE](LICENSE). Upstream source excerpts and third-party
assets retain their original licenses.
