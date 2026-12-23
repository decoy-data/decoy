Status: proposal

# TNR-POSTCHECK-ONE stub: one post-mask check engine

This is a stub, not a plan. It is not ready for review or for a builder. It holds the FRAME for row
TNR-POSTCHECK-ONE ([health group](../../roadmap/groups/health.md)) and an outline for the plan author, who turns it into a full plan in
`docs/plans/` and has that plan reviewed alone. Counts are from engine `2e1a8bd` and CLI `22d343a`
and must be measured again on fresh `main`. Source: the [structure review record](../../records/2026-12-23-structure-review-pass-2.md). Repo:
engine. Paths: `E:` is `decoy-engine/src/decoy_engine/`, `C:` is `decoy/src/decoy/`.

## FRAME

**Problem.** Three packages check the masked output. `E:validation/post/` (1,652 lines) returns a
`QualitySummary`. `E:validators/` (3,889 lines) returns a `ValidationReport`. `E:verification/postmask/`
(4,454 lines) returns post-scan findings. Each has its own runner, finding type and config switch
(`post_validation`, `validators:`, `post_scan`). "Every child key resolves to a parent" is written in
all three (`validation/post/_checks/_fk_validity.py`, `validators/_fk_validators.py`,
`verification/postmask/fk_preservation.py`). The source-to-output leak check is written twice, and
`validation/post/_checks/_leakage.py` imports a private constant from `validators/_leak_check.py`.

**Done when.** One engine runs every post-mask check. Each check exists once. The three result types are
built from that engine's result. The three config switches keep their meaning.

**Boundaries.** No config key, report schema, reason code or exit code changes. No check becomes stricter or
weaker. Moving the checks off pandas is POSTCHECK-ARROW, not this row.

**Risk.** R2: these checks decide whether a run reports success, and one of them is the leak check.

**Rules to read.** dev-rules `00-universal.md`, `risk-and-exceptions.md`, `development-loop.md`, `refactoring.md`, `proportionality.md`, `reuse-first.md`, `testing.md`, `architecture.md`, `security.md`, `api-and-compatibility.md`.

**Reuse checked.** The fold and session model in `E:validators/` already runs in batches and is the candidate
engine. POSTCHECK-ARROW moves all three stacks to Arrow; plan the two together so each check is moved
once. POSTMASK-KEYCHECK changes how the key check gets its counts and should target the one check.

## PLAN outline

**Approach.**

1. Write the difference table first: for each duplicated check, what each copy does on orphans
   under each orphan policy, on nulls, on composite keys and on row-level judging. This is a record,
   and it is the input to every later step.
2. Tests only: one fixture per row of the difference table, asserting today's result from each stack.
3. Express the `validation/post` checks as folds. `QualitySummary` becomes a projection of the fold
   results. Delete `validation/post/_scan.py`, `_runner.py` and the duplicated checks.
4. Do the same for the `verification/postmask` checks that overlap. Checks with no twin stay where
   they are, registered in the one registry.

**Must not change.** Every report field and finding for the step-2 fixtures. Which switch turns which check on. The
fail-closed result when a check cannot run.

**Failure modes.**

- Two copies disagree today on an edge case. Step 1 finds it; the plan names which behavior
  wins and why, and the other becomes a recorded change.
- A check that ran when `post_validation` was on stops running because its fold is registered under
  another switch. One test per switch lists the checks that ran.
- The single engine reads a table once where a stack read it twice with different sampling.

**Acceptance tests.**

- The step-2 fixtures pass unchanged at every step.
- A test per switch that asserts the exact set of check ids that ran.
- The leak check finds a planted value through every entry point that could find it before.

**Prevention (choke point and guard).** Rule: a post-mask check is registered in one registry and run by one engine. Guard: a sentry
that fails when a module under `validation/`, `validators/` or `verification/` defines a check that
the registry does not list. Mutation that must turn it red: add a check function that a runner calls
directly.

**Size and placement.** Touches the three packages. Adds no package. Expected: 1,500 to 2,500 lines removed
(estimate; depends on the difference table). Likely 5 or more slices.

**Open questions for the plan.**

- Do the three stacks differ on purpose anywhere? The record that proposed this row read entry
  points, not every check body.
- Does the platform read `QualitySummary` or `ValidationReport` field by field?

**Still owed by the full plan.** The "Rules consulted" line, the established-solutions search, the
placement table against CODEMAP, line counts before and after for each file, and design notes.
