# kernel-study

Public study notes, architecture documentation, reproducible benchmark
harnesses, and curated results for Linux kernel subsystems. The initial study
focuses on zram.

## Scope

- architecture and code-path documentation pinned to a kernel version and
  commit.
- design notes whose mechanism claims are traceable to source.
- benchmark harnesses, kernel config fragments, and test scripts.
- curated measurement summaries with reproducibility instructions.

## Getting started

From the repository root, link `ks` into `/usr/bin`:

```bash
sudo ln -s "$PWD/scripts/ks" /usr/bin/ks
```

If you prefer another `bin` directory, create the symlink there and ensure
that directory is on your `PATH`.

Run `ks setup` to prepare or update the Linux mirror, create `src/base`, and
build the base kernel. To use an existing Linux checkout instead of cloning
from the network, pass its path:

```bash
ks setup --source "$HOME/workspace/external/linux"
```

`--source` links the existing repository's Git metadata into the workspace
mirror. If a non-bare directory already occupies `mirrors/linux.git`, `ks`
preserves it as a timestamped backup before creating the link. Use
`--base-task <name>` to choose a base task name other than `base`.
For a regular checkout, the mirror link points to its Git directory rather
than creating a second clone.

To prepare the mirror and base task manually:

```bash
mkdir -p mirrors
git clone --mirror https://git.kernel.org/pub/scm/linux/kernel/git/torvalds/linux.git mirrors/linux.git
ks bases
ks new base --base linux:master
ks build base
```

Install `ccache` to share compiler cache entries with later task builds. The
script resolves its symlink to find the repository root.

See the [documentation guide](docs/README.md) for repository conventions and
[kernel testing with virtme-ng](docs/kernel-testing.md) for the local test
workflow. Study directories under `studies/<topic>/` hold topic-specific
notes, harnesses, and curated results.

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
