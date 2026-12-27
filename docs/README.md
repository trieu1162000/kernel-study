# Documentation guide

This repository records kernel study material as durable, reviewable
documentation and reproducible artifacts.

## Study layout

A study under `studies/<topic>/` uses this structure:

```text
studies/<topic>/
├── README.md                 # scope, questions, and index
├── docs/
│   ├── architecture.md       # components, data flow, and code map
│   ├── design.md             # mechanism and implementation details
│   └── evaluation.md         # benchmark protocol and curated results
├── scripts/                  # benchmark and test harnesses
├── configs/                  # study-specific kernel config fragments
├── experiments/              # machine-readable experiment manifests
└── results/                  # curated CSV/JSON summaries and notes
```

Keep raw logs and large binary artifacts out of Git. Commit only curated
summaries, manifests, scripts, and concise logs needed to reproduce a result.

## Documentation rules

- Write in English.
- Pin every architecture or code-path note to a kernel version and commit hash.
- Reference source files by repository-relative path and commit, not by a
  machine-specific checkout path.
- Keep a single canonical limitations section per study and link to it instead
  of repeating caveats.
- State evaluated kernel versions, config fragments, guest size, host CPU
  topology, and benchmark scope with every result.
- Derive every reported number from a committed summary file. Keep negative
  results and measured failures.
- Put non-public working notes, raw logs, and scratch files outside the tracked
  tree. Never commit credentials, tokens, hostnames, or absolute local paths.
- Use descriptive, role-based names for files and scripts. Extend an existing
  cohesive document or script instead of creating versioned copies.
- Avoid semicolon punctuation in prose. Use periods, commas, or colons to
  connect clauses. Keep semicolons only where code syntax requires them.

## Figures

Keep figure sources and rendering intermediates outside the tracked tree when
they are not needed to rebuild the public artifact. Commit rendered SVG or PNG
files with captions that explain the measured scope.

## Kernel testing

See [kernel-testing.md](kernel-testing.md) for the minimal kernel-fix and
userspace `scx` scheduler workflows, virtme-ng options, and config fragments.

## Patch review

See [review-workflow.md](review-workflow.md) for the Sashiko-style staged
review workflow, false-positive checks, severity rubric, and fix loop used
before sending kernel patches.

## Checks

Run `make check` before committing. The checks validate Markdown links,
tracked-tree content hygiene, and commit message format.
