Status: proposal

# TNR-CHECK-TABLE stub: one table of plan compile checks

This is a stub, not a plan. It is not ready for review or for a builder. It holds the FRAME for row
TNR-CHECK-TABLE ([health group](../../roadmap/groups/health.md)) and an outline for the plan author, who turns it into a full plan in
`docs/plans/` and has that plan reviewed alone. Counts are from engine `2e1a8bd` and CLI `22d343a`
and must be measured again on fresh `main`. Source: the [structure review record](../../records/2026-12-23-structure-review-pass-2.md). Repo:
engine. Paths: `E:` is `decoy-engine/src/decoy_engine/`, `C:` is `decoy/src/decoy/`.

## FRAME

**Problem.** `E:plan/_compile.py` (673 lines, pinned by the size census) writes the sequence of check
calls twice, in `compile_plan` and in `run_config_only_checks`, and writes the tuple of check names
three times. The names are typed by hand, not taken from what ran. `check_nested_columns` and
`check_when_grammar` run in both paths but are in no name tuple, so `checks_passed` never reports
them. `checks_passed` is a field of `PlanCompileResult` and is written by `plan/_serialize.py`. A new
check needs three to five edits that must agree.

**Done when.** One ordered table lists every check with its name, its function and the inputs it needs.
`compile_plan` and `run_config_only_checks` both walk it. `checks_passed` and `checks_skipped` are
produced by the walk. `_compile.py` is under 600 lines and its census entry is removed.

**Boundaries.** No check is added, removed or reordered. No refusal text or reason code changes. The checks
themselves are not rewritten; typed strategy options are TNR-DESCRIPTORS.

**Risk.** R2: `checks_passed` is serialized with the plan, so the names that appear in it are a
compatibility question.

**Rules to read.** dev-rules `00-universal.md`, `risk-and-exceptions.md`, `development-loop.md`, `refactoring.md`, `proportionality.md`, `reuse-first.md`, `testing.md`, `cross-cutting-concerns.md`, `api-and-compatibility.md`.

**Reuse checked.** `plan/checks/_strategy_sites.py` is already the one walker over strategy sites and has a
sentry. The check table follows the same pattern one level up.

## PLAN outline

**Approach.**

1. Tests only: record `checks_passed` and `checks_skipped` for a matrix of configs (profile and
   no profile, shapes and no shapes, config-only), and the first refusal for one failing config per
   check.
2. Add the table and the walker beside `_compile.py`. `compile_plan` walks it. The name tuples are
   deleted. The order of the recorded names is kept.
3. `run_config_only_checks` walks the rows whose inputs are config only.
4. Decide the names that run but are not listed today (see open questions) and apply the answer.

**Must not change.** Which check refuses first for every failing config. Every refusal's code and text. The
relative order of the names that `checks_passed` lists today.

**Failure modes.**

- A check that needs the profile runs in the config-only path, or the reverse. The step-1 matrix
  catches it.
- The walker changes which of two failing checks reports first. One fixture with two faults per
  adjacent pair of checks.
- A stored plan from an older engine is read and its `checks_passed` is compared with the new list.
  Find every reader of the field before step 4.

**Acceptance tests.**

- The step-1 matrix passes unchanged after steps 2 and 3.
- Every `check_*` function exported by `plan/checks/` and `plan/_checks*.py` is in the table exactly
  once, or in a short named list of helpers.

**Prevention (choke point and guard).** Rule: a plan check runs only through the table. Guard: a sentry that fails on a direct
`check_*(...)` call in `plan/_compile.py` or in any module that is not the walker. Mutation that must
turn it red: call one check directly from `compile_plan`. With the names produced by the walk, the
drift found here cannot recur.

**Size and placement.** Touches `plan/_compile.py` and its tests. Adds one module in `plan/` (the table and walker,
about 150 lines). Expected: `_compile.py` 673 to about 300 (estimate).

**Open questions for the plan.**

- Is adding the missing names to `checks_passed` additive under the compatibility contract, or
  does a consumer compare the list exactly? If exact, the names wait for a contract version.
- `plan/` holds both `_checks_*.py` files and a `checks/` package. Moving the first into the second is
  a separate slice or a separate row.

**Still owed by the full plan.** The "Rules consulted" line, the established-solutions search, the
placement table against CODEMAP, line counts before and after for each file, and design notes.
