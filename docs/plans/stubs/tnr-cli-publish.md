Status: proposal

# TNR-CLI-PUBLISH stub: one publication mechanism

This is a stub, not a plan. It is not ready for review or for a builder. It holds the FRAME for row
TNR-CLI-PUBLISH ([health group](../../roadmap/groups/health.md)) and an outline for the plan author, who turns it into a full plan in
`docs/plans/` and has that plan reviewed alone. Counts are from engine `2e1a8bd` and CLI `22d343a`
and must be measured again on fresh `main`. Source: the [structure review record](../../records/2026-12-23-structure-review-pass-2.md). Repo:
engine, CLI. Paths: `E:` is `decoy-engine/src/decoy_engine/`, `C:` is `decoy/src/decoy/`.

## FRAME

**Problem.** The CLI holds a journaled multi-file publisher of about 2,400 lines: `C:_atomic.py` (788),
`C:_atomic_batch.py` (777, "split out of `_atomic` to keep that file under its size cap"),
`C:_private_file.py` (372) and `C:cli/io/_batch.py` (506). It mirrors the engine's file-access
recipe. `DeliverySink` (`C:cli/io/_delivery.py`, 780 lines) picks between the engine's
`DeliveryStage`, the CLI batch stage and a pass-through stage, and then branches on the stage kind
with `isinstance` at three points and on `mode == "strict"` at five. Crash safety is implemented in
two repos.

**Done when.** A `decoy run` output reaches its destination through the engine's publication code for every
destination kind. The CLI batch stage, the folder journal and `_atomic_batch.py` are deleted. The sink
calls one protocol and has no branch on the stage kind.

**Boundaries.** Same published files, modes, exit codes, reasons and recovery behavior. No new destination
kind. Atomic writes of single CLI files (settings, records) keep `_atomic.py`'s single-file path.

**Risk.** R2: publication decides whether a failed run leaves partial output.

**Rules to read.** dev-rules `00-universal.md`, `risk-and-exceptions.md`, `development-loop.md`, `refactoring.md`, `proportionality.md`, `reuse-first.md`, `testing.md`, `architecture.md`, `security.md`, `observability-and-resilience.md`, `api-and-compatibility.md`.

**Reuse checked.** `DeliveryStage` in `E:publication/_stage.py`. The corrective theme "Delivery journal, publish
and commit" asks for one publish protocol for every sink kind and is the design this row follows.
`DeliveryRoot` in `C:cli/io/_placement.py` is already a typed model of the destination.

## PLAN outline

**Approach.**

1. Read `E:publication/_stage.py` and answer the first open question. If the answer is no, this
   stub stops and the row is rewritten.
2. Tests only: the fault matrix for a fixed-folder destination on today's CLI stage (fail before
   stage, mid-stage, mid-publish, mid-rollback, and a crash with a journal on disk), asserting the
   files left behind and the exit code.
3. Engine: the delivery stage accepts a fixed folder as its root. Additive.
4. CLI: the sink opens the engine stage for fixed folders. The step-2 matrix runs on both until equal.
5. Delete the CLI batch stage, the folder journal and `_atomic_batch.py`. Recovery of a journal that
   an older CLI left on disk is decided in the plan.

**Must not change.** The step-2 matrix. File modes and ownership. That a failed multi-table run publishes no
table.

**Failure modes.**

- A journal written by an older CLI is on disk at upgrade. The plan states: recover it, or refuse
  with a named message.
- The engine stage needs a rename that a filesystem or Windows does not give atomically, which is why
  the mirror was written. Then the mirror stays for that case and the row shrinks.
- Hard-link and collision rules differ between the two implementations.

**Acceptance tests.**

- The step-2 fault matrix, equal on the old and new stage, then on the new stage alone.
- The existing delivery and atomic-writer sentries pass with smaller baselines.

**Prevention (choke point and guard).** Rule: a run output is published by the engine. Guard: a CLI sentry that allows `os.rename`,
`os.replace`, `os.link` and directory `fsync` only in a short named module list, shrink-only.
Mutation that must turn it red: call `os.replace` from `cli/io/_delivery.py`.

**Size and placement.** Touches `C:_atomic.py`, `C:_atomic_batch.py`, `C:cli/io/_batch.py`, `C:cli/io/_delivery.py`
and `E:publication/_stage.py`. Expected: 1,500 to 2,000 CLI lines removed (estimate). Needs an engine
release and a CLI pin between steps 3 and 4.

**Open questions for the plan.**

- Can the engine's delivery stage take a root that is not a run folder? Not verified.
- Why does `_atomic.py` say it mirrors the engine instead of calling it? Its docstring cites a
  constraint that was not read for the record.
- `C:cli/library/_fs.py` (about 600 lines) is a third file layer. In scope or a follow-up?

**Still owed by the full plan.** The "Rules consulted" line, the established-solutions search, the
placement table against CODEMAP, line counts before and after for each file, and design notes.
