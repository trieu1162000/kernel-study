# Patch review workflow

This project follows the Sashiko review model for kernel patches while
keeping the workflow usable without a hosted review service or an LLM API
key. Sashiko is an open-source Linux Foundation project under
<https://github.com/sashiko-dev/sashiko>. Its Linux review prompts are
derived from Chris Mason's review-prompts project. See the attribution and
license information in the upstream repository.

## What Sashiko bases a review on

Sashiko does not review only the diff hunk. It combines these inputs.

1. **Baseline detection.** It identifies the kernel tree and commit the
   series applies to, in this priority order: an explicit `base-commit:`
   trailer, a version tag in the subject, the subsystem tree listed in
   `MAINTAINERS`, `linux-next`, mainline, then configured custom remotes.
2. **Full patch context.** It reads the complete commit message, the diff,
   and related source, callers, and history from the repository.
3. **Code notes.** It loads source-verified notes for the reviewed kernel
   version that describe functions, locking, refcounts, return
   conventions, and related implementation facts. These notes are
   generated and checked against the source tree.
4. **Maintainer notes.** It selects subsystem notes under
   `projects/linux/prompts/maintainers/` by matching changed paths and
   symbols. These notes carry binding policies and noise filters, such as
   BPF comment style, selftest conventions, and locking judgment.
5. **Review procedures.** It applies dedicated guides for call-stack and
   error-path analysis, locking and race timelines, performance
   side-effects, false-positive filtering, severity classification, and
   report style.
6. **Multi-stage review.** Analysis stages cover goal and architecture,
   implementation, execution flow, resources, locking, security,
   performance, and hardware. Consolidation stages then verify findings,
   run post-verification checks against the repository, discard false
   positives, rate severity, and produce the report.

The public instance at <https://sashiko.dev> performs this workflow
automatically for patches sent to tracked `lore.kernel.org` mailing lists.
A local run can use `sashiko review` or `sashiko-cli local --force-local`
when Sashiko and an LLM provider key are configured.

## Local review workflow without an API key

Apply the same procedure manually or through a local reviewer.

### 1. Pin the review context

- Use `ks review <task>` for the review summary, commit list, and diffstat.
- Use `ks review <task> --full` to include the complete committed diff.
  Uncommitted changes are printed separately when present.
- Pass `--base <ref>` when the task metadata is missing or a different
  baseline is required.
- Record the baseline commit and kernel version.
- Read the full commit message and every patch in the series.
- Check trailers such as `Fixes:` and `Signed-off-by:` against repository
  history and the changed code.
- Read changed functions and their callers and callees one to two hops
  away. Do not judge from the diff alone.

### 2. Run the analysis stages

- **Goal:** architecture and design fit, conceptual correctness, UAPI or
  ABI impact, and consistency between the commit message and the code.
- **Implementation:** API contracts, error return conventions, side
  effects, naming, comments, and duplicated or missing helpers.
- **Execution flow:** caller and callee contracts, every early return and
  error label, unwind order, loop bounds, state machines, and conditional
  compilation paths.
- **Resources:** allocation and free pairing, reference budgets, object
  lifetimes, workqueue, timer, and RCU callback ownership, and error-path
  leaks.
- **Locking:** shared data, all access paths, lock context compatibility,
  lock ordering, RCU and lockless protection, and explicit interleaving
  timelines for candidate races.
- **Security:** input validation, bounds, TOCTOU issues, lifetime bugs,
  information exposure, and the kernel threat model boundary.
- **Performance:** hot-path callers, struct size or cacheline shifts,
  global work amplification, IPIs and barriers, rescan complexity, and
  avoidable allocation stalls.
- **Hardware:** register and DMA rules, memory barriers, and device state
  machine constraints.

### 3. Filter false positives

- Require a concrete execution path or a structurally possible path with
  proof for deadlocks, leaks, and corruption.
- Do not request defensive checks when invalid input cannot reach the
  code.
- Report missing checks for mandatory resource acquisition APIs, except
  documented cleanup, debugfs, or early-init exceptions.
- Verify comments and documentation against the implementation.
- Check subsystem invariants, compiler or verifier guarantees, and
  serialized lifecycle phases before claiming a race.
- Do not invent hypothetical callers for internal helper arguments.
- Trace ownership transfer and reference counts before reporting a
  use-after-free or leak.
- Keep pre-existing issues distinct from regressions introduced by the
  patch.

### 4. Rate severity

- **Critical:** catastrophic production failure or a real security
  boundary crossing.
- **High:** high-confidence kernel defect that crashes, corrupts state,
  leaks resources continuously, or breaks a primary feature on normal
  paths.
- **Medium:** real but contained bug, uncommon trigger, or speculative
  finding with proven mechanism.
- **Low:** minor tooling or test issue, improbable edge case, debug path,
  or maintainability requirement.

State consequence, threat-model boundary, and trigger preconditions before
assigning the level.

### 5. Report and apply fixes

- Report each finding concisely with the affected function, trigger,
  consequence, and the smallest evidence that proves it.
- Use plain technical English and question-led wording where the issue is
  a genuine question about the code.
- Verify each finding against source and tests before changing code.
- Apply valid fixes in the same task, rebuild and re-test, then amend the
  commit and regenerate the patch with `ks patch`.
- If a separate baseline is required, use `ks rebase` instead of creating a
  duplicate task. Use `ks clean <task>` to remove build output while keeping
  the source worktree. When a task is complete, run `ks patch` and
  `ks clean <task> --full` to release its worktree and build directory. Full
  cleanup keeps the task branch in the mirror and refuses dirty worktrees
  unless `--force` is passed. Use `--variant` only without `--full`.
- Do not send email replies or patches automatically.

## Upstream references

- Sashiko project: <https://github.com/sashiko-dev/sashiko>
- Linux maintainer guide: <https://github.com/sashiko-dev/sashiko/blob/main/projects/linux/MAINTAINERS_GUIDE.md>
- Review prompts: <https://github.com/sashiko-dev/sashiko/tree/main/projects/linux/prompts>
- Maintainer notes: <https://github.com/sashiko-dev/sashiko/tree/main/projects/linux/prompts/maintainers>
