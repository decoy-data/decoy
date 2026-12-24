Status: proposal

# TNR-OOC-PASS stub: one per-table pass for the out-of-core route

This is a stub, not a plan. It is not ready for review or for a builder. It holds the FRAME for row
TNR-OOC-PASS ([health group](../../roadmap/groups/health.md)) and an outline for the plan author, who turns it into a full plan in
`docs/plans/` and has that plan reviewed alone. Counts are from engine `2e1a8bd` and CLI `22d343a`
and must be measured again on fresh `main`. Source: the [structure review record](../../records/2026-12-23-structure-review-pass-2.md). Repo:
engine. Paths: `E:` is `decoy-engine/src/decoy_engine/`, `C:` is `decoy/src/decoy/`.

## FRAME

**Problem.** The out-of-core route masks one table in two functions. `stream_table`
(`E:execution/out_of_core/_stream_driver.py`, 587 lines in the file, 26 parameters) serves the
batch-join lane. `_stream_table` (`_rewrite_pass.py`, 391 lines in the file, 23 parameters) serves the
reorder lane. Both repeat the code-set evidence, the sub-floor totals, the null counts, the phase
memory limits, the fixed schema, the declared-cast step and the publish step. `_runner.py` picks one
with a single `if route.reorder_caps is not None` and passes the same keyword set to both. A masking or
output change must be made twice. `_rewrite_pass` imports `_runner` and `_runner` imports it back, so
that test patches of `_runner.mask_batch` reach both.

**Done when.** One function owns the shared steps of a table pass. The two lanes differ only in a small
key-lane object. No out-of-core module imports a sibling to keep a test patch alive.
`StreamFkJoiner.iter_join_rows`, `require_disk` and `phase3_head_fit` are gone or have a production
caller.

**Boundaries.** No output change, no route change, no new decline. The reorder budgets and the join SQL keep
their values. Sequential and chunked routes are not touched.

**Risk.** R2: a broad refactor of a route that writes masked output and vault rows.

**Rules to read.** dev-rules `00-universal.md`, `risk-and-exceptions.md`, `development-loop.md`, `refactoring.md`, `proportionality.md`, `reuse-first.md`, `testing.md`, `architecture.md`, `performance.md`.

**Reuse checked.** The `stream_table` part of TNR-LIFECYCLE splits the same function into typed phases. Build
the two as one program, so the function is not cut twice. OOC-QUARANTINE, OOC-DATE-BUCKET and
OOC-FROM-PARENT edit both passes; land this before them or right after, never in between.

## PLAN outline

**Approach.**

1. Record today's behavior: byte-equal output, vault rows, evidence and warnings for both lanes
   on the existing out-of-core fixtures. Tests only.
2. Introduce one frozen pass context (the 20 or so values both functions take) and move the shared
   prelude and epilogue into one function. Both lanes call it. No lane logic moves yet.
3. Define the key-lane protocol (`stage`, `resolve`, `release`) with two implementations: batch join
   and reorder. `_runner` builds the lane and calls the one pass.
4. Point test patches at the module that owns `mask_batch` and the source batch reader. Delete the
   import of `_runner` from `_rewrite_pass` and the re-import in `_runner`.
5. Port the three test files that call `iter_join_rows` to `run_ordered_join`. Delete the shim, its
   three pass-through methods and the unused ledger functions.

**Must not change.** Output bytes, vault contents, evidence fields, warning text and counts, memory limits passed
to DuckDB, scratch use and cleanup on failure, for every fixture of both lanes.

**Failure modes.**

- A step that only one lane ran today starts to run on the other (for example the relation
  publish). The step-1 records catch it.
- Joiners are released at a different point, so peak scratch grows. Compare the peak scratch bytes of
  the largest fixture before and after.
- A test still patches the old module path and silently patches nothing. Each ported test asserts that
  its patch was called.

**Acceptance tests.**

- Byte-equal output and vault for every out-of-core fixture, both lanes.
- Peak scratch and peak memory within 5% of the step-1 record on the largest fixture.
- An import test: no module in `execution/out_of_core/` imports `_runner` except the package entry.

**Prevention (choke point and guard).** Rule: the shared steps of a table pass live in one function. Guard: a sentry that fails when
two modules of `execution/out_of_core/` import each other, with today's pairs as a shrink-only
baseline. Mutation that must turn it red: add `from ... import _runner` back to the pass module. A
second guard, shared with TNR-DEAD-PRIVATE: a `src` function whose only callers are tests fails.

**Size and placement.** Touches `_stream_driver.py`, `_rewrite_pass.py`, `_runner.py`, `_stream_join.py`,
`_reorder_budget.py` and three test files. Adds at most two modules in `execution/out_of_core/` (the
pass context and the key lanes). Expected net change: 250 to 400 lines removed (estimate, not
measured). `_stream_join.py` (665, census entry) should drop under 600.

**Open questions for the plan.**

- Does the reorder lane take a `Path` where the batch lane takes a `ScratchArena` for a reason
  that still holds?
- Are the `iter_join_rows` tests the only proof of the ordered join SQL? If so they move, they are not
  deleted.

**Still owed by the full plan.** The "Rules consulted" line, the established-solutions search, the
placement table against CODEMAP, line counts before and after for each file, and design notes.
