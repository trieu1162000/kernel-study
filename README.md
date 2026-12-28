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

- Linux host with KVM (`/dev/kvm`), `qemu-system-x86_64`, standard kernel
  build dependencies, and `virtme-ng` >= 1.26 (`vng`,
  `virtme-configkernel`) on `PATH`.
- `ks build` uses `virtme-configkernel --no-update` (added in 1.23) and
  `--configitem` (added in 1.26). Older distro packages can fail with
  `unrecognized arguments`. Install a newer release with
  `pip3 install --user --upgrade virtme-ng` and put `$HOME/.local/bin` before
  `/usr/bin` on `PATH`.
- Keep kernel source worktrees under `src/` free of in-tree build leftovers
  such as `.config` and `include/config/`. `ks build` uses out-of-tree
  `O=<build-dir>` builds, and `make` refuses a dirty source tree with
  `The source tree is not clean`. Run `make mrproper` in the affected worktree
  to clean it.

See [kernel testing with virtme-ng](docs/kernel-testing.md) for details.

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

### Manual setup (Alternative)
To prepare the mirror and base task manually instead of using `ks setup`:

```bash
mkdir -p mirrors
git clone --mirror https://kernel.org mirrors/linux.git
ks bases
ks new base --base linux:master
ks build base
```

### Other
* **Conventions:** [Documentation guide](docs/README.md)
* **Testing:** [Kernel testing with virtme-ng](docs/kernel-testing.md)
* **Studies:** Topic-specific notes, harnesses, and curated results live under `studies/<topic>/`.

## Repository layout

- `docs/` — documentation guide, methodology, and shared figures.
- `studies/<topic>/` — per-topic study notes, harnesses, and results.
- `configs/` — reusable kernel configuration fragments.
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
