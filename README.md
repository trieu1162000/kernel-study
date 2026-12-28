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

See the [documentation guide](docs/README.md) for repository conventions and
[kernel testing with virtme-ng](docs/kernel-testing.md) for `ks` setup and the
local test workflow. Study directories under `studies/<topic>/` hold
topic-specific notes, harnesses, and curated results.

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
