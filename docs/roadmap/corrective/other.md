# Other

Status: current

Part of the corrective backlog: [index](../corrective-backlog.md). Item format and how to add an item are in the index.

Themes (added 2026-12-11; the counts come from keyword matching, so read them as rough):

1. Observability spans and update check: about 6 items, imp L, size S. Small fixes; bound the update-check wait by total time, not per socket read.
2. Structure and maintainability program: about 8 items, imp M, size XL. Already planned as the TNR rows and STRUCTURE-REVIEW in releases-1x.md. Follow that placement.
3. Post-mask comparison edge cases: about 8 items, imp M, size S. One key-normalizing function for the post-mask comparison (bool, int and float keys). Order: see the [placement table](../releases-1x/section-5.md#corrective-themes-placed-elsewhere). Placed 2026-12-11: see the [placement table](../releases-1x/section-5.md#corrective-themes-placed-elsewhere).
4. Hand-built inputs skip checks: about 4 items, imp L, size S. Mostly outside the threat model. Validate at the public entry and stop there.
5. Pointers to other lists: about 4 items, imp M, size S. Fold the four unmerged finding notes (data-flow gaps, the two QA finding notes, the freeze audit) into this log, then delete the pointers. Placed 2026-12-11: see the [placement table](../releases-1x/section-5.md#corrective-themes-placed-elsewhere).
6. Single notes: about 20 items, imp L, size S each. Notes that fit no theme. Fix each one when its file is next touched, or close it as a record.

- [CLI Loc.parse, 2026-12-11] a declared key that starts with `.` or `[0]` loses that prefix before the declared-name match. Needs a constructed key, not an accidental paste.
- [cli5, 2026-11-02] run.py:1619 suppresses a secondary unlink failure; a 0600 temp could remain. [bucket: 1.x patch]
- [CODE-QUALITY-HANDOFF, 2026-12-11] code-quality handoff items: full audit at alpha, freeze-surface audit, pre-merge checks, lintdebt. (source: CLI inbox.md)
- [F36, 2026-11-02] RF-T: opt-in run near `timeout_s` can be killed with invariants on (named limit, A14d evidence only) [bucket: 1.x patch]
- [DuckDB plans 06+07, 2026-12-11] the memory-fraction constant is duplicated across repos (plan 06); `--duckdb-source` audit (plan 07).
- [Engine #459 RUN-STREAM E3, 2026-11-10] RouteSummary not root-exported (__init__.py at 600-line cap). [bucket: 1.x minor]
- [F13, 2026-10-30] `BaseException(secret)` retained in `.args`/frames after the boundary (note 2026-10-30) Why V2: Admin-only. [bucket: 1.x patch]
- [F2, 2026-11-03] under lazy annotations, moving a dataclass with ClassVar or InitVar fields to a module without that import reports PURE; rule 8 should require class-body annotation names of dataclasses. [bucket: 1.x patch]
- [F2, 2026-11-04] evidence record still describes the removed LIKE prefilter and lacks the two -fix commits. [bucket: 1.x patch]
- [F22 a1b #489, 2026-11-12] Open items are listed on PR #489. [bucket: 1.x patch]
- [F36/F22/F34/F21/B-10/sched, 2026-11-02] corrective backlog items are in the gate outputs under tmp/gates/. [bucket: n/a]
- [FP-E1, 2026-12-10] engine: `Hex64` accepts ASCII bytes or bytearray from a direct Python caller (Pydantic coerces). JSON has no bytes type, so no wire impact. Fix: strict str mode on Hex64.
- [CLI #255, 2026-11-14] `api.py` gates raw config before validation; malformed `relationships` child can raise AttributeError from engine `declared_columns`. [bucket: 1.x patch]
- [G8-S1, 2026-11-25] postmask runner keys a whole float as an integer (PR #784 deviation)
- [H-1 E0, 2026-11-04] A module that binds TYPE_CHECKING itself (or reads an arbitrary .TYPE_CHECKING) passes the TYPE_CHECKING exemption. [bucket: 1.x patch]
- [H-1 E0, 2026-11-04] An unchanged __all__ can export a moved inert name the old module no longer links. [bucket: 1.x patch]
- [H-1 E0, 2026-11-03] delta: module-object alias propagation (`alias = m; alias.moved`) is unchecked; getattr and importlib forms are out of reach for an AST check. [bucket: 1.x patch]
- [H-1 Wave B, undated] H-1 Wave B, F36, F34, derived visibility: Open plan items that are about completeness language, slice bounds or acceptance-register shape Why V2: Plan hygiene. Re-read each for a real V1 item before building. [bucket: 1.x patch]
- [HEALTH-MAINTENANCE-ROWS, 2026-12-11] maintenance rows and the 31 maintenance candidates in CLI groups/health.md (not read in detail; all Maintenance). (source: CLI groups/health.md)
- [L-3, 2026-12-11] `candidates.SAFE_NAME` is dead code. L-4: `findings.py` is at 800 lines.
- [L1, 2026-11-12] head membership carried twice. [bucket: 1.x patch]
- [L2, 2026-11-12] display rows hold whole source batches. [bucket: 1.x patch]
- [L3, 2026-11-12] zero-row head table shape differs by format. [bucket: check: fact needed: which format zero-row head shape is the contract]
- [L4, 2026-11-12] `allow_collisions` columns over-labeled approximate. [bucket: 1.x patch]
- [L7, 2026-11-13] `_column_suite` reads lazy sources without the footer check. [bucket: 1.x patch]
- [L8, 2026-11-13] physical/_compiler.py:449 catches every exception and returns None (fail open; pre-existing). [bucket: 1.x patch]
- [MAIN-RED, 2026-12-03] MAIN-RED 930: make `source_loader_schemas` a required keyword on the FK hazard predicate so a new call site cannot forget it (forgetting it fails safe: over-sequential routing).
- [NO-ROW, 2026-11-12] A deserialized or hand-built Plan skips the compile checks; only `when` is checked again at plan entry. [bucket: 1.x patch]
- [NO-ROW, 2026-11-12] CONFIG-EXPLICIT E2b: the `derive` created-target check is all or nothing, one unreadable op means no `derive` target is treated as created (`_column_access.py:164-166`). [bucket: 1.x patch]
- [NTD S2c, 2026-12-08] `_index_ext.py`: the reference and compiled wrappers check site and positions in a different order, so a doubly bad input raises a different error class on each path. Check in the same order.
- [NTD S2c, 2026-12-08] `_index_ext.py:31-32` imports the determinism module both ways.
- [PS-10, 2026-11-14] physical/_live_inputs.py:43 _NO_SINK_CLASS_LABEL copies config.NO_SINK_KIND; import it. [bucket: 1.x patch]
- [PS-10, 2026-11-14] Record gaps: plan 4.7 signature deviation and 10M demo timing with/without gate missing from the PS-10 build record. [bucket: 1.x patch]
- [PS-6 #567, 2026-11-13] postmask _key maps True and 1 differently in the text fallback (no dangerous downgrade found) [bucket: 1.x patch]
- [RGF1-KL-1, 2026-11-15] engine identifier and composite tags have no known-answer outputs. [bucket: 1.x patch]
- [PRODUCT-RENAME, 2026-11-02] section 7 order puts B-5 before E1 so E1 misses R-b (R-c fallback holds); lock_timeout exception translation point unnamed (server-admin startup output). [bucket: 1.x patch]
- [TNR, 2026-12-11] TNR-PLAN, TNR-ROUTES, TNR-DESCRIPTORS, TNR-REDACT-CATALOG, TNR-LIFECYCLE, TNR-TEST-SIZE, TNR-API-MANIFEST, TNR-REL-FALLBACK, RATCHET-BURNDOWN, STRUCTURE-REVIEW: structure and maintainability work. (source: CLI groups/health.md)
- [UF-S2, 2026-11-29] unread large_string over 2 GiB fix is tested with a patched 8-byte offset limit only; add a real 2 GiB case to the T4 nightly markers.
- [NO-ROW, 2026-11-03] default `ValidationError.errors` carries the whole env dict for the model validator; visible in-process only. [bucket: 1.x patch]
- [NO-ROW, 2026-11-03] test_engine_import_surface.py misreports the failing module on ImportError fallback (:71-83), catches only ImportError (:41-52), and runs import side effects in-process. [bucket: 1.x patch]
- [NO-ROW, 2026-11-15] the 1.5 s timeout is per socket read; a trickling server can hold startup longer. Read in pieces against a monotonic deadline. [bucket: 1.x patch]
- [NO-ROW, 2026-11-15] `checked_at` accepts bool. [bucket: 1.x patch]
- [NO-ROW, 2026-11-03] recorder pairs spans on the sanitized table name; two unapproved table names both become None, so concurrent same-phase spans lose one and mis-time the other (`_recorder.py:80`). Pair on a per-event identity. [bucket: 1.x patch]
- [NO-ROW, 2026-11-03] span finished just before `close` can be delivered after `close` returns (build under lock, deliver outside it). [bucket: 1.x patch]
- [NO-ROW, 2026-11-03] first `error_result` call runs `registered_families` (imports about 45 family modules) on the failure path; an import failure becomes `PhaseContractError` and loses the evidence. Build the table at a safe point or fall back to builtins plus `errors`. [bucket: 1.x patch]
- [Vault key floor, 2026-11-12] The key buffer is used without a private copy. Only matters against hostile in-process code, which is out of the V1 threat model. [bucket: 1.x patch]
- [X0a platform, undated] Registry row metadata (kind, name, fields) is mutable: retargeting to a smaller inventory while adding a key passes. [bucket: 1.x patch]
- [X0a platform, undated] Reason schema applies only to the new entries format, not the 650-key legacy inventory. [bucket: 1.x patch]

## Notes kept from closed plans

- [VALIDATE-ALWAYS follow-ups, 2026-11-06] `decoy run` runs the full validate gate. Not yet gated: `decoy demo`, `decoy tokenize` (layout check only) and `decoy.mask()` (FU-1, add a sentry walk over every command that calls `run_pipeline`); the `--duckdb-source` relations, which are read before the gate (FU-2); `validate preflight`, whose body should fold onto the gate (FU-5). Gate warnings should also go into the run result as a `checks[]` entry (FU-3). (decided 2026-11-06)
