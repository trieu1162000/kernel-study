# Kernel Subsystem Study Methodology

This guide defines a repeatable workflow for learning a Linux kernel subsystem
from scratch and progressing toward patch review and maintainership. It applies
to any subsystem study under `studies/<topic>/`, including `zram` and
`sched_ext`.

## Upstream Foundation Documents

Read the canonical process documentation inside the Linux source tree before
submitting patches:

- `Documentation/process/howto.rst`: repository layout, development cycle, and
  community expectations.
- `Documentation/process/coding-style.rst`: formatting, naming, locking, and
  comment conventions.
- `Documentation/process/submitting-patches.rst`: patch decomposition, commit
  messages, trailers, and `git send-email` workflow.
- `Documentation/process/maintainer-handbook.rst`: patch triage, tree hygiene,
  merge-window cadence, and reviewer responsibilities.
- `MAINTAINERS`: authoritative list of subsystem maintainers, reviewers,
  mailing lists, source paths, and git trees.

For a target subsystem, locate its entry in `MAINTAINERS` first and inspect
all listed `Documentation/`, `include/`, source, and `tools/testing/selftests/`
paths.

## Six-Step Study Loop

Reading kernel source line by line without structure leads to context overload.
Work top-down through these six steps, recording verified notes pinned to a
single upstream kernel version and commit hash.

### 1. User-Space ABI and Lifecycle First

Map how user space creates, configures, observes, and destroys subsystem
objects before reading internal implementation details:

- Identify all `Kconfig` options and `Makefile` compilation units.
- List entry points across syscalls, sysfs, debugfs, ioctl, netlink, or BPF.
- Read and run existing selftests under `tools/testing/selftests/`.
- Trace device or object creation, initialization, active operation, and
  teardown from the user-space boundary.

### 2. Data Structures Before Control Flow

Core structs dictate ownership, memory cost, state transitions, and lock
granularity. For each primary struct, write down:

- Who allocates it, who holds references to it, and who frees it.
- Field packing, bit flags, unions, and per-object memory overhead.
- Relationships to neighboring subsystems (block layer, mm, scheduler, BPF).
- Invariants that must hold before and after every state transition.

### 3. Concurrency and Locking Model

Kernel subsystems fail most often at concurrency boundaries. Build an explicit
locking table covering:

- Every lock primitive (`mutex`, `rw_semaphore`, `spinlock_t`, `rwlock_t`,
  bit-wait lock, RCU, or atomic state) and the exact fields it protects.
- Execution context compatibility (sleeping vs. atomic, interrupt/softirq,
  preemptibility).
- Lock acquisition order across subsystem layers to prove deadlock freedom.
- Lockless fast paths, memory barriers, and race windows where locks are
  deliberately dropped.

### 4. End-to-End Hot Paths and State Machines

With structs and locks clear, trace complete call paths rather than isolated
functions:

- Primary hot paths (read, write, enqueue, dispatch, reclaim).
- Secondary and error paths (allocation failure, partial I/O, OOM, hotplug).
- State diagrams for each core object and transition guards.
- Async boundaries (workqueues, bio `end_io` callbacks, RCU callbacks).

### 5. Dynamic Verification in a VM Lab

Static reading misses runtime ordering and contention. Verify every hypothesis
inside a disposable `virtme-ng` guest as described in
[kernel-testing.md](kernel-testing.md):

- Run subsystem selftests with debug configs (`lockdep`, `KASAN`, `KCSAN`).
- Trace live call chains with `ftrace` (`function_graph`) and inspect exposed
  sysfs/debugfs state during real workloads.
- Stress lifecycle transitions concurrently with I/O (such as resize, compact,
  reconfigure, and reset).
- Keep notes on how failures manifest in dmesg and how to reproduce them.

### 6. Git Archaeology and Mailing-List Review

Current code shows what the subsystem does. Git history shows why:

- Run `git log -n 30 --oneline -- <subsystem-path>` to identify active design
  directions, recent refactors, and recurring bug classes.
- Read full commit messages with `git show <commit>` to learn rejected
  approaches and subtle invariants.
- Follow the subsystem mailing list on `lore.kernel.org` and apply the staged
  checklist in [review-workflow.md](review-workflow.md) to real incoming patch
  series.

## Two-Tier Design Documentation Standard (SAD + Modular SDD)

Enterprise document templates drift rapidly against kernel code. Instead, keep
design notes split across two tight abstraction layers:

### Tier 1: System Architecture Document (`docs/architecture.md`)

Answers *what the subsystem is and how its pieces fit together*:

- System context and primary architectural trade-offs.
- Layered component diagram and complete source code map with line counts.
- Core object ownership and per-object memory footprint.
- Global locking hierarchy and execution context constraints.

### Tier 2: SDD Index and Feature SDDs (`docs/design.md`, `docs/design/<feature>.md`)

`docs/design.md` indexes the feature SDDs and lists cross-mechanism invariants.
Each focused feature SDD covers one cohesive mechanism using a five-section
academic contract:

1. **Design Goal and Trade-offs**: problem statement and chosen compromise.
2. **Data Structures and Bit/Memory Layout**: exact packing, alignment, and
   ownership.
3. **Protocol, Control Flow, and State Transitions**: normal, error, and async
   paths pinned to symbols and lines.
4. **Concurrency, Locking, and Interleaving Timelines**: lock ordering plus
   explicit multi-CPU race diagrams where locks are dropped or bypassed.
5. **Invariants and Historical Fault Lines**: properties that must hold and
   upstream commits that illustrate real bugs or redesigns.

## Diagramming Standard

Select diagram formats by target environment so figures remain accurate,
version-controlled, and readable without brittle toolchains:

| Target | Primary Formats | Best Fit |
| --- | --- | --- |
| Living Markdown studies (GitHub, VS Code) | **Mermaid** embedded in `.md` + **ASCII/UTF-8 schematics** | Mermaid for architecture, class ownership, sequence, state, and locking graphs. ASCII for bit layouts, memory geometry, and 2-CPU race timelines |
| Upstream Linux `Documentation/` (`Sphinx` + `kfigure.py`) | **ASCII**, **Graphviz DOT** (`.. kernel-render:: DOT`), and rendered **SVG** (`.. kernel-figure::`) | Kernel Sphinx does not run Mermaid or PlantUML natively. Practice ASCII layouts early for patch comments and `lore.kernel.org` reviews |

Keep Mermaid node labels to two to four words, quote labels containing
parentheses or brackets, avoid HTML tags inside labels, and place a concise
numbered caption (`*Figure N: ...*`) directly below each figure.

## Path to Maintainership

Kernel maintainership grows from consistent technical judgment and review
volume rather than formal titles:

1. **Documentation and selftest improvements**: fix stale docs, missing test
   coverage, or build warnings to practice mailing-list mechanics.
2. **Bug reproduction and targeted fixes**: reproduce real bugs with stock
   tools and selftests, verify root causes, and send minimal fixes with clear
   `Fixes:` tags.
3. **Regular patch review**: read patches on the subsystem mailing list, trace
   locking and error paths using [review-workflow.md](review-workflow.md), test
   patches in a VM, and send grounded `Reviewed-by:` or `Tested-by:` tags.
4. **Subsystem stewardship**: contribute cohesive features, track regressions
   across release candidates, and earn delegation or co-maintainership from
   existing maintainers.

## Study Directory Convention

Keep each subsystem study self-contained under `studies/<topic>/`:

```text
studies/<topic>/
├── README.md                 # baseline pin, maintainers, reading order, scope
└── docs/
    ├── roadmap.md            # staged learning checklist with exit criteria
    ├── usage-and-api.md      # Kconfig, ABI, sysfs/debugfs reference, recipes
    ├── architecture.md       # SAD: layers, source map, ownership, locking
    ├── design.md             # SDD index and cross-mechanism invariants
    ├── design/
    │   └── <feature>.md      # modular feature SDDs (5-section contract)
    └── labs.md               # VM, tracing, debug, and review exercises
```

## License

This documentation is licensed under CC BY-SA 4.0. See [LICENSE.md](LICENSE.md).
