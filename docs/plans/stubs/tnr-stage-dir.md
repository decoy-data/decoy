Status: proposal

# TNR-STAGE-DIR stub: one stage folder in file access

This is a stub, not a plan. It is not ready for review or for a builder. It holds the FRAME for row
TNR-STAGE-DIR ([health group](../../roadmap/groups/health.md)) and an outline for the plan author, who turns it into a full plan in
`docs/plans/` and has that plan reviewed alone. Counts are from engine `2e1a8bd` and CLI `22d343a`
and must be measured again on fresh `main`. Source: the [structure review record](../../records/2026-12-23-structure-review-pass-2.md). Repo:
engine. Paths: `E:` is `decoy-engine/src/decoy_engine/`, `C:` is `decoy/src/decoy/`.

## FRAME

**Problem.** `E:fileaccess/` has three stage-folder classes with the same methods (`create_file`,
`open_file`, `create_dir`, `remove`, `rename`, `local_stage_path` and a name check): `_LocalStageDir`
(`_local.py`, by path), `_StageDir` (`_output.py`, by file descriptor) and `ScratchArena`
(`_scratch.py`, by file descriptor). `_durable.py` adds a read-only fourth. Three holders that close a
descriptor at most once are the same class: `_Fd` (`_scratch.py`), `_FdBox` (`_durable.py`) and
`HeldStage` (`_local_chain.py`). `_scratch.py` imports the private `_call` from `_output.py`.
`_local.py` (606) and `_scratch.py` (605) sit on census ceilings.

**Done when.** One descriptor-relative stage folder holds the file operations. The output stage and the
scratch arena are that class with a small policy. One holder closes a descriptor once. `_local.py` and
`_scratch.py` are under 600 lines.

**Boundaries.** No change to what a stage refuses, to file modes, to link handling, to cleanup order or to
the file-access registry's roles. The Windows arm keeps its own implementation unless the plan proves
it can share. Scratch lifecycle and reclaim are the corrective theme, not this row.

**Risk.** R2: this is the security boundary for every file the engine writes.

**Rules to read.** dev-rules `00-universal.md`, `risk-and-exceptions.md`, `development-loop.md`, `refactoring.md`, `proportionality.md`, `reuse-first.md`, `testing.md`, `security.md`, `architecture.md`, `observability-and-resilience.md`.

**Reuse checked.** `_fdtree.py` (588 lines) already holds descriptor-relative primitives and is the natural home
of the one holder. The corrective theme "Scratch arena lifecycle and reclaim" changes the same
classes; this row comes after it.

## PLAN outline

**Approach.**

1. Write the difference table: for each method, what each class does about symbolic links, name
   checks, file mode, marker files, child registration and failure cleanup, per platform. A record.
2. Tests only: one test per row of the table, on each class, including the hostile cases (a link in
   the path, a name with a separator, a pre-existing file).
3. One holder in `_fdtree.py`; the three copies are deleted.
4. One stage-folder core with a policy object. `ScratchArena` moves onto it first, then `_StageDir`.
5. Only if step 1 shows it is safe: the POSIX path-based class opens its folder descriptor once and
   uses the core.

**Must not change.** Every refusal and every file mode in the step-2 tests. No file is left behind on any failure
path that cleans up today.

**Failure modes.**

- A merged method follows a link that one class refused to follow. Step 2 has a hostile test per
  class before any code moves.
- A descriptor is closed twice or leaked when the shared holder is owned by two objects.
- The path-based class exists because a platform lacks the descriptor calls. Then step 5 is dropped,
  not forced.

**Acceptance tests.**

- The step-2 tests pass unchanged after each slice.
- The existing file-access sentries and the fault-matrix tests pass with no baseline growth.
- A descriptor-leak test over create, fail and reclaim for both stage kinds.

**Prevention (choke point and guard).** Rule: stage file operations exist in one class. Guard: extend the file-access module
registry so that the low-level calls (`os.open` with a `dir_fd`, `os.rename`, `os.unlink`) are allowed
in the core module only. Mutation that must turn it red: call `os.rename` from `_scratch.py`.

**Size and placement.** Touches `_local.py`, `_output.py`, `_scratch.py`, `_durable.py`, `_local_chain.py` and
`_fdtree.py`. Adds one module at most. Expected: about 150 lines removed (estimate); the gain is one
place to review, not the line count.

**Open questions for the plan.**

- Which differences between the three classes are deliberate security choices? The record that
  proposed this row did not verify each one.
- Does `fileaccess/` have room under its fan-out cap for one more module?

**Still owed by the full plan.** The "Rules consulted" line, the established-solutions search, the
placement table against CODEMAP, line counts before and after for each file, and design notes.
