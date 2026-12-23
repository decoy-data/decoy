Status: proposal

# TNR-CLI-RUN-STATE stub: typed run state in place of `RunContext`

This is a stub, not a plan. It is not ready for review or for a builder. It holds the FRAME for row
TNR-CLI-RUN-STATE ([health group](../../roadmap/groups/health.md)) and an outline for the plan author, who turns it into a full plan in
`docs/plans/` and has that plan reviewed alone. Counts are from engine `2e1a8bd` and CLI `22d343a`
and must be measured again on fresh `main`. Source: the [structure review record](../../records/2026-12-23-structure-review-pass-2.md). Repo:
CLI. Paths: `E:` is `decoy-engine/src/decoy_engine/`, `C:` is `decoy/src/decoy/`.

## FRAME

**Problem.** `RunContext` (`C:cli/run/_context.py`, 576 lines) is one mutable object of about 105
fields. About 46 default to `None` and 8 modules assign to it. Mode flags (`rows`, `sample`,
`chunked`, `explain_plan`, the sink mode) are tested at about 60 sites. `_phases` in `C:cli/run/_flow.py`
is one function with three flag-driven tails. `mask` in `C:api.py` (793 lines, at the cap) repeats the
gate, layout, sink, pre-scan, run, verify and deliver steps by hand, with a comment that the order
must match `decoy run`. The validated config is dumped to a dict (16 `model_dump()` calls) and probed
again with `.get(...)` and `isinstance` checks.

**Done when.** Run options are one frozen value. Each phase takes the options and the previous phase's
result and returns its own result. `decoy run`, preview, plan, sample and `decoy.mask` are small
drivers over the same phases. Code reads the config through one typed view.

**Boundaries.** No flag, output, exit code or `--json` shape changes. The engine API is not changed. Command
error handling is TNR-CLI-COMMANDS.

**Risk.** R2: a broad refactor of the main command and the public Python API.

**Rules to read.** dev-rules `00-universal.md`, `risk-and-exceptions.md`, `development-loop.md`, `refactoring.md`, `proportionality.md`, `reuse-first.md`, `testing.md`, `architecture.md`, `api-and-compatibility.md`.

**Reuse checked.** The engine's `PipelineConfig` model is the typed config; the CLI view wraps it and adds
`mask_tables`, `generate_tables` and `file_targets`, which are derived three times today. TNR-PLAN
gives the engine one run request; if it lands first, the CLI options map onto it.

## PLAN outline

**Approach.**

1. Tests only: a matrix of run shapes (run, preview, plan, sample, chunked, `decoy.mask`), each
   asserting stdout, stderr, `--json`, exit code and published files.
2. The typed config view, used first where the table split is derived today.
3. Frozen `RunOptions` built once from the parsed flags. Fields move off `RunContext` as their
   readers move.
4. Phase results (`Prepared`, `Executed`, `Delivered`), one phase per slice. `RunContext` shrinks
   each time.
5. `decoy.mask` calls the shared phases. Its hand-written sequence is deleted.

**Must not change.** The step-1 matrix at every slice.

**Failure modes.**

- A field that was set late and read early through the mutable object now has no value at the
  read. The type checker finds most; the matrix finds the rest.
- `decoy.mask` differs from `decoy run` on purpose somewhere (no terminal, no project). Step 1 records
  each difference before step 5 removes the copy.
- A half-migrated state where both the bag and the results carry a value. Each slice deletes the
  field it replaces.

**Acceptance tests.**

- The step-1 matrix.
- A test that `decoy.mask` and `decoy run` produce equal output files for the same config.

**Prevention (choke point and guard).** Rule: run state is either a frozen option or a phase result. Guard: a shrink-only cap on the
number of `RunContext` fields while it is taken apart, then a sentry that fails on attribute
assignment to a run-state object outside its constructor. Mutation that must turn it red: add a field
to `RunContext`.

**Size and placement.** Touches `C:cli/run/` (8 modules) and `C:api.py`. Adds two or three modules in `cli/run/`.
Expected: 800 to 1,200 lines removed, most of it defensive config probing (estimate). 6 or more
slices.

**Open questions for the plan.**

- Some `.get(...)` sites handle raw YAML before validation and must stay. The plan lists them.
- Does any plugin or test set `RunContext` fields from outside `cli/run/`?

**Still owed by the full plan.** The "Rules consulted" line, the established-solutions search, the
placement table against CODEMAP, line counts before and after for each file, and design notes.
