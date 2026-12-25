Status: proposal

# TNR-DEAD-PRIVATE stub: private engine code with no production caller

This is a stub, not a plan. It is not ready for review or for a builder. It holds the FRAME for row
TNR-DEAD-PRIVATE ([health group](../../roadmap/groups/health.md)) and an outline for the plan author, who turns it into a full plan in
`docs/plans/` and has that plan reviewed alone. Counts are from engine `2e1a8bd` and CLI `22d343a`
and must be measured again on fresh `main`. Source: the [structure review record](../../records/2026-12-23-structure-review-pass-2.md). Repo:
engine. Paths: `E:` is `decoy-engine/src/decoy_engine/`, `C:` is `decoy/src/decoy/`.

## FRAME

**Problem.** Private code that only tests call, small copies of things that have one owner, and modules
filed in the wrong package. The list, each item checked by a search of the engine, CLI and platform
source: `load_pack` and `predict_column` in `E:profiling/model_pack/trainer.py` (`load_pack` loads a
model file without the signature check that `loader.py` enforces); `run_pii_detection` on
`walk_dataframe` with `E:profile/_pii.py`; `PandasExecutionAdapter.run_sequential` and
`NativeOffPandasAdapter`; the delegate modules `E:kernel/_canonicalize.py`,
`E:signed_evidence/_canonical.py` and `E:generation/pool/_capacity.py`; hand-written Luhn and IBAN
check digits (`E:transforms/fpe.py`, `E:providers_v2/identifiers/_cusip.py`,
`E:detection/_validators.py`) beside `E:checksums.py`; `E:_capacity/adapter_tables.py` and
`E:_safe_text/_resource.py`, which are not about capacity or text.

**Done when.** Each item is deleted, or moved to its owner, or has a written reason to stay. Tests that used
a deleted helper use the production entry point.

**Boundaries.** Private names only. Public names with no caller are a question for the product owner, in the roadmap inbox.
No output change. A check-digit copy is replaced only where the registry function is proven
byte-equal on that copy's inputs.

**Risk.** R1: bounded and reversible, one small slice per item. The check-digit slice is R2, because a
check digit is part of masked output.

**Rules to read.** dev-rules `00-universal.md`, `risk-and-exceptions.md`, `development-loop.md`, `refactoring.md`, `proportionality.md`, `reuse-first.md`, `testing.md`, `scope-discipline.md`.

**Reuse checked.** `E:checksums.py` wraps python-stdnum and is the registry the copies should call.
`ModelPackLoader` and `classify_frame` replace the two trainer helpers in tests. The maintenance
candidate "Section 15 guards" already proposes a no-production-caller guard.

## PLAN outline

**Approach.**

One slice per item, in any order: the trainer helpers; `run_pii_detection`; the adapter method
and marker class; the three delegates; the two misfiled modules; the check digits last.

**Must not change.** Everything. This row changes no behavior.

**Failure modes.**

- An item has a caller the search missed (a plugin, a script, the platform on a branch). Each
  slice repeats the search on fresh `main` of all three repos.
- A check-digit copy differs from the registry on separators, length or non-digit input. Compare the
  two over a generated input set before the swap; keep the copy if they differ.
- A test loses coverage when its helper goes. The slice names the production test that covers it.

**Acceptance tests.**

- Check digits: the old and new function agree on a generated set that includes every scheme
  the copy serves.
- The model-pack golden test passes through `ModelPackLoader`.

**Prevention (choke point and guard).** Rule: `src` holds no function that only tests call. Guard: the no-production-caller sentry
from the maintenance candidates, with today's set as a shrink-only baseline. Mutation that must turn
it red: add a private function with one caller under `tests/`. For check digits: a sentry on the
doubling loop pattern outside `checksums.py`.

**Size and placement.** About six slices, each under 150 changed lines. Removes about 500 lines (estimate).

**Open questions for the plan.**

- `E:profiling/eval/bands.py` mentions `load_pack`; confirm it is not a caller.
- Is `pii_class` on the per-column profile read by the CLI? If so, the field stays and only the dead
  switch goes.

**Still owed by the full plan.** The "Rules consulted" line, the established-solutions search, the
placement table against CODEMAP, line counts before and after for each file, and design notes.
