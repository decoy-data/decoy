Status: plan

# Decoy 1.1 program: run in production pipelines

Rules consulted: dev-rules `README.md`, `00-universal.md`, `risk-and-exceptions.md`, `development-loop.md` (PLAN, Proportion), `testing.md` (Test depth), `architecture.md`, `cross-cutting-concerns.md`, `proportionality.md`, `reuse-first.md`, `scope-discipline.md`, `api-and-compatibility.md`, `release-and-rollback.md`; CLI `CODEMAP.md` ("Where Things Go").

Owner: Cam. Author: planner (Architect role). Date: 2026-12-10. Revision 2 (after Dennis round 1, NO-GO on `22ee538b`). Bases: CLI `origin/main` `c893f958`, engine `origin/main` `696a0b5c0` (0.28.14, the version the CLI pins in `pyproject.toml:164`).

Roadmap source: CLI branch `origin/docs/roadmap-1x-sections` (in review), files `docs/roadmap/releases-1x/section-1.md` and `docs/roadmap/groups/*.md`. Rows of 1.1: 64, 85, 41, BEHAVIOR-VERSION, SEAM-REASONS, 36, 29, 32c, LANG-SIDECAR. Fill: 82-E3b, INTL-IDS.1, TARGET-DUP-REFUSE. The list is confirmed from the branch.

Anchors: a path that starts with `src/decoy/` or `tests/` is in the CLI repo. `E:` is the engine repo, and an `E:` path with no folder prefix is under `src/decoy_engine/`. Line numbers are at the two bases above.

Risk: every slice is R1 or R2 (`risk-and-exceptions.md`). No slice is R3. Slices that touch delivery, cloud writes, the resume store or the evidence manifest are R2 with two reviewers in sequence.

This is a program plan. Six rows already have a passed row plan. This plan does not copy those plans. It re-anchors each one on main, sets the slices and the order, and adds the proof rules. Three items had no plan (BEHAVIOR-VERSION, SEAM-REASONS, TARGET-DUP-REFUSE). Their plan is here.

## 0. Proof style, and what revision 2 changed

The routing 1.x plan failed two review rounds on one defect: it said "no behavior change" about code, and main showed a different order or value (`E:docs/plans/2026-12-10-routing-1x.md` section 0, on `E:plan/routing-1x`). This plan uses the pattern that plan adopted.

1. **No sameness claim from reading code.** A slice that must keep output the same names a boundary test. The test runs real jobs on main first and records what a user sees. The slice must leave the record unchanged.
2. **Three kinds of statement per slice.** Invariants (each with a structure and a test), the corpus with a diff budget, and a "not promised" line.
3. **Each output change has a name.** Section 13 lists every changed output, with its slice and its changelog line.
4. **A fixture proves its path on main.** A scenario declares the route it must take (a reach witness). A tests-only slice asserts the witness on main before the behavior slice starts.

Text in this plan about what code does today is planning input. The corpus and the witnesses are the gate.

Dennis round 1 findings, each mapped:

| Finding | Closed by |
|---|---|
| B1: the narrowed-stream witnesses cannot run through the CLI entry | 5.1 and 5.3: both are CLI-internal tests of the C2b seam; an engine refusal counts as red; 5.1 states that C2b changes the `refuse_missing_targets` input |
| B2: a second release and repin were missing | REL-2 (14.1, 14.3); version tokens in P0 records (section 2); a P0 budget for both releases (14.4) |
| B3: BEHAVIOR-VERSION must carry versioned output | section 6 rewritten: plan dump, records, fit request, snapshot, mismatch refusal, `enabled` by position |
| H1: "no CLI code reads `scan_baseline`" was false | section 8 corrected; S3a uses the existing `baseline(...)` statement and writes no `on_drift` |
| H2: GCP | replaced by the owner rule of 2026-12-10: GCP is allowed for development, not for running tests. EC5 and CC5 stay in 1.1 with one recorded manual bucket check (section 3, OQ-10) |
| H3: the scratch sweep of CC4 is a visible change | N15 and the P0 scenario `scratch_dead_arena` |
| H4: no plain-run failure scenario; the chunked-only gate had no name | `plain_three_tables_one_fails`; invariant I-R4 in 5.2 |
| M1: S3a and S3b order | L2, BV-C1, S3a, S3b (8, 14.3) |
| V2-LOG items | folded in: sections 2, 4, 5, 7, 8, 11, 14, 17, 23 |
| Code health | section 16.1: what is reused and what is new |

## 1. Summary

1.1 lets a pipeline write to S3 and GCS, restart a failed long run without the finished tables, and pin its behavior across upgrades. It also lands the scan rows that moved out of 1.0.

Findings from main that change the roadmap text:

| Id | Finding | Effect |
|---|---|---|
| F1 | Row 41 is merged. CLI #216 wired the engine `ProgressSink` into `decoy run` (`src/decoy/cli/run/_progress.py:24`, `src/decoy/cli/run/_flow.py:216`) | row 41 has no build slice left; one small check slice (PG1) |
| F2 | Row 64: EC2b is merged (engine #554, `E:connectors/object_store.py:74`) and CC1 is merged (CLI #239, `src/decoy/cli/io/_cloud.py:26`) | 9 slices left: EC3, EC4, REL-C, CC2a, CC2b, CC3, CC4, EC5, CC5 |
| F3 | Row 85: the engine half (E1, E2) is in 0.28.14, which the CLI pins. No engine release is left | the CLI slices can start |
| F4 | Row 85: the F23 plan builds on a table loop in the CLI. That loop is gone. `decoy run` makes one `run_pipeline` call on every route, and `--chunked` is the strict stream (`src/decoy/cli/run/_execute.py:326`, `:362`) | the CLI slices C1 and C2b need a re-cut (section 5); the F23 plan needs revision 2 before C1 |
| F5 | TARGET-DUP-REFUSE: main already refuses two tables that write to one destination, at config validation, with `config.target_shared_destination` (`E:config/_pipeline.py:510-527`, `E:config/_targets.py:141`) | no data loss on main; the "warn" slice is not needed (OQ-4) |
| F6 | SEAM-REASONS: most of it shipped in 1.0 row ROUTE-LABEL-TRUTH. Admission returns a typed decline (`E:execution/_unified_slice_admission.py:241`) and `RouteSummary.declines` carries the first decline per table (`E:execution/pipeline/_route_summary.py:94`) | the row is a coverage guard plus a CLI display slice (section 7) |
| F7 | Row 29: `decoy init` already scans many sources and writes the starter pipeline (`src/decoy/cli/init.py:10`), and `decoy scan diff OLD NEW` exists (`src/decoy/cli/scan.py:556`). The owner made init the emitter on 2026-11-23 | `--emit-config` is not built; row 29 is re-cut to a baseline and `--compare` (OQ-7) |
| F8 | Row 32c: the engine plan was written for "md becomes the default". The row is now "md by name" | 2 slices, not 3; no hash or schema change |
| F9 | Cloud targets refuse `--chunked` (`src/decoy/cli/io/_cloud.py:97-110`). Resume works only on a `--chunked` run with a local run folder | a cloud run cannot resume in 1.1 (OQ-1) |

Size: 30 slices and one plan revision (section 14). The roadmap said about 25.

## 2. The proof for CLI slices: the run boundary corpus (slice P0)

P0 is a tests-only slice on CLI main. It is the first slice of the release.

**What it records.** Each scenario runs a command through the CLI entry on a small fixture and records only what a user sees:

- the exit code;
- the `--json` result document. Run id, times, absolute paths, `engine_version` and `cli_version` are replaced by fixed tokens (the manifest has the same two version fields, `src/decoy/cli/evidence.py:112-113`), so a repin does not move a record;
- the warning and error codes on stderr, in order;
- the tree under `out/` (or the fixed folder): each file's relative path and SHA-256, and the names of any other entry left there (a checkpoint store, a stage);
- the value of the `LATEST` pointer, as "this run" or "unchanged";
- with `--evidence-out`: the manifest keys and each recorded hash;
- field `progress_events`, for scenarios that name it: the ordered list of (event kind, phase, table), with no times.

Two scenarios are exempt, by name, from the "through the CLI entry" rule: `narrowed_stream_one_of_three` and `narrowed_stream_fk_child_only`. No CLI option can ask for a narrowed stream today, so they are CLI-internal tests (5.3).

**Hermetic runs.** Every scenario runs with the network closed and a clean environment: no `AWS_*` or `GOOGLE_*` variable, an empty home config folder, `AWS_EC2_METADATA_DISABLED=true`, and an isolated scratch root. A scenario that passes only with host credentials is not merged.

**Scenarios (names are fixed; the builder can add more).**

| Scenario | Witness on main |
|---|---|
| `plain_one_table`, `plain_three_tables` | route label not `chunked stream`; every table in `out/` |
| `plain_three_tables_one_fails` (a bad row in table 2) | exit `EXIT_RUNTIME`; no file delivered; no checkpoint store in the tree |
| `chunked_three_tables` | `route_summary` shows the stream route; three files |
| `chunked_fk_parent_child` | read from the public `route_summary` of the result: each table is its own routed unit. The private `fk_split` flag is not read |
| `chunked_one_table_fails` (a bad row in table 2 of 3) | exit `EXIT_RUNTIME`; no file delivered; `LATEST` unchanged |
| `fixed_out_dir` | `RootKind.fixed_folder` (`src/decoy/cli/io/_delivery.py:131`) |
| `evidence_yaml`, `evidence_decoy` | manifest written; `pipeline_fingerprint` present (`src/decoy/cli/evidence.py:114-115`) |
| `s3_target_refused`, `s3_source_refused`, `gcs_source_refused` | the run-time refusal of `check_cloud_endpoints_supported` (`src/decoy/cli/extras.py:141`); nothing written |
| `gcs_target_layout_refused` | a different refusal: the offline layout rule, code `CLOUD_TARGET_UNSUPPORTED` for field `type` (`src/decoy/cli/io/_cloud.py:26`, `:97-103`) |
| `two_tables_one_target_refused` | exit `EXIT_USAGE` with `config.target_shared_destination`; nothing written |
| `chunked_progress_events` | `progress_events` has one `mask` phase start and finish per table |
| `route_decline_shown` (one `shuffle` column) | a registered decline code for the table in `route_summary` |
| `scratch_dead_arena` | an isolated scratch root that holds one arena of a dead process; the record has the scratch tree after the run and the stderr code of the leftover note |
| `plan_output_no_key` | the bytes of the `decoy plan` output for a config with no `behavior_version` (version fields tokenized) |
| `narrowed_stream_one_of_three`, `narrowed_stream_fk_child_only` | section 5.3 |

**Rules.**

- A scenario is added on main, in a tests-only PR. A behavior slice never adds, edits or deletes a scenario.
- Each slice has a diff budget: the scenarios and fields it can change. The budgets are machine-readable, in `tests/e2e/run_boundary/budgets.toml`, one table per slice id. P0 lands the file with the values of 14.4. A PR that touches `src/` and also edits `budgets.toml` fails the checker, so a slice cannot edit its own budget. A budget changes only in a tests-only PR that cites a reviewed edit to this plan.
- `scripts/dev/check_run_boundary.py --base <merge base> --slice <id>` lists each scenario and field that differs. It fails on a diff outside the budget, on a budget entry with no diff, and on any "never allowed" case. The builder runs it. The gate runs it on the exact head.
- Never allowed, in any slice: a changed output file digest on a scenario outside the budget; a deleted scenario; a new scenario in a PR that touches `src/`.
- A scenario that cannot show its witness on main is not merged. The builder reports it, and the row section says what happens then.

**Engine slices** use the engine boundary baseline that exists (33 success scenarios and 21 failure traces, `E:tests/unit/execution/_r3_scenarios.py:537`, `:982`, as the routing plan records). Budget "none" for an engine slice means its PR does not change a baseline file. When the routing plan's C0 is merged, engine slices use its checker (`E:scripts/check_boundary_diff.py`).

**P0 tests.** P0-1: every scenario above has a record and a witness assertion that passes on main. P0-2: the checker fails on a seeded diff (mutation: change one digest by hand). P0-3: the checker fails when a scenario file is deleted. P0-4: two runs of the recorder on one Linux node give identical files. P0-5: the checker fails when a PR that touches `src/` edits `budgets.toml`. P0-6: a record made with a different pinned engine version string is identical (the version tokens).

## 3. Row 64 CLI-CLOUD: S3 and GCS in `decoy run`

**Goal.** A user writes masked tables to an S3 or GCS prefix and reads sources from S3 or GCS. A run either shows all its tables under the new `CURRENT` pointer or shows nothing new.

**Row plan.** `E:docs/plans/2026-11-12-cli-cloud.md` on `E:plan/cli-cloud`, revision 3.5 (`bfbcefd6`), plan gate green. It holds the behavior table, the acceptance tests AT-C01 to AT-C56 and the hostile cases. That plan stays the contract for this row.

**GCS and the GCP rule (owner 2026-12-10, OQ-10 decided).** GCP is allowed for development but not for running tests. So EC5 and CC5 stay in 1.1 and GCS targets ship. The proof has two parts. The test suites (T1, full suites, CI) use the pinned fake-gcs-server and never touch GCP. One recorded manual development check uses a real bucket: it covers the GCS source read of CC3 and the GCS target run of CC5. It uses the `decoy-test-ops` service account and a small bucket, and the bucket is deleted after the check.

**Today on main.**

- Engine: `ObjectStore` with `put_new`, `read_small`, `put_if`, `delete_created`, `check_region` (`E:connectors/object_store.py:42-49`), and `S3ObjectStore` (`:74`). `GCSObjectStore` has reads only (`:165-176`). `PointerStore` and `LocalPointerStore` exist (`E:publication/_current.py:55`, `:68`). `DeliveryStage` exists (`E:publication/_stage.py:198`). There is no `ObjectPointerStore` and no `CloudDeliveryStage`.
- CLI: the offline cloud root rule and the GCS refusal (`src/decoy/cli/io/_cloud.py`). A run with a cloud endpoint is refused before any read (`src/decoy/cli/run/_execute.py:214`). `RootKind` has two members, `run_folder` and `fixed_folder` (`src/decoy/cli/io/_delivery.py:131-135`).

**Slices.** The content of each slice is section 10 of the row plan. Re-anchor notes are in the last column.

| Slice | Repo | Risk | Src lines | Re-anchor on main |
|---|---|---|---|---|
| EC3 | engine | R2 | ~90 | new module beside `publication/_current.py`; implements `PointerStore.read` and `replace_if` (`:59-61`) |
| EC4 | engine | R2 | ~270 | `CloudDeliveryStage` beside `publication/_stage.py`; uses `StageDecision` (`:88`) |
| REL-C | engine, CLI | R1 | small | release 1 of 2 (14.3); CLI repin by the repin checklist |
| CC2a | CLI | R2 | ~190 | `RootKind.cloud_prefix`; the cloud placer goes in `src/decoy/cli/io/delivery/` beside `_placers.py:23`, since `_delivery.py` is at 750 lines |
| CC2b | CLI | R2 | ~210 | removes the run-time refusal for S3 targets; `run/_execute.py`, `run/_prepare.py`, `run/_context.py`, `run/_evidence.py`, `extras.py` |
| CC3 | CLI | R2 | ~125 | S3 and GCS sources through the spool; docs page; CHANGELOG. The GCS source read is part of the one manual bucket check |
| CC4 | CLI | R1 | ~10 | today the CLI only notes leftovers, with `sweep_scratch(apply=False)` (`src/decoy/cli/io/_scratch_leftovers.py:35-38`); CC4 removes dead arenas at run start. A visible change: N15 |
| EC5 | engine | R2 | ~120 | GCS write operations on `GCSObjectStore`; pinned fake-gcs-server CI job |
| CC5 | CLI | R1 | ~10 | drops `gcs` from `_UNSUPPORTED_TYPES` (`src/decoy/cli/io/_cloud.py:26`); after REL-2 and the manual bucket check |

**What each slice promises.**

- Invariant I-C1: a run that fails or is killed never moves `CURRENT`. Structure: the pointer changes only through `PointerStore.replace_if`. Tests AT-C08a, AT-C19a.
- Invariant I-C2: a run deletes only objects it created. Structure: `delete_created(key, version)`. Tests AT-C09a, AT-C38.
- Corpus: CC2a changes no P0 scenario. CC2b changes `s3_target_refused` (with no credentials it now refuses with a classified connector error). CC3 changes `s3_source_refused` and `gcs_source_refused`. CC4 changes `scratch_dead_arena` only. CC5 changes `gcs_target_layout_refused`, and no slice before CC5 changes it.
- Not promised: which of two cloud errors is reported when the store fails in two ways in one call; the order of object uploads inside a run.

**Tests.** The AT-C ids of the row plan, per slice as its section 10 lists them. This plan adds: 64-B1 (the P0 budgets above); 64-B2 (the engine R3 baseline files do not change in REL-C's or REL-2's range); 64-B3 (no test with a default marker opens a connection to a GCP host: the GCS tests take their endpoint from the fake server fixture, and the hermetic rule of section 2 holds for them).

**Failure modes.** The row plan's sections 3.2 and 6. The four this program watches: an unknown pointer result after a timeout (follow DELIV W6, owner Q-H); a crash between `MANIFEST` and `CURRENT`; credentials that can write and cannot delete; a second run on the same prefix at the same time.

**Depends on.** Nothing in this release. The real S3 run is recorded before CC2b merges. The manual GCS bucket check is recorded before CC5 merges (row plan Q-D, OQ-10).

## 4. Row 41 L5a-cli: progress in `decoy run`

**Goal.** A user sees which table and phase is running.

**Today on main.** Built. `ProgressFanout` is the one sink the engine gets (`src/decoy/cli/run/_progress.py:24`). The display, the result collector and the trace recorder are consumers (`src/decoy/cli/run/_flow.py:216-231`). `tests/e2e/run_progress/test_run_progress_events.py` exists. The engine reports a `mask` phase for each chunked table (`E:execution/chunked/_progress.py:16`).

One open point. The comment at `src/decoy/cli/run/_flow.py:226-228` says `--chunked` takes no sink. Since `--chunked` became the strict stream inside `run_pipeline`, that comment can be stale. The roadmap fill item "chunked progress events" names the same gap.

**Slice PG1 (CLI, R1, ~40 lines, mostly tests).** If the P0 witness `chunked_progress_events` passes on main: fix the comment, mark row 41 closed in the roadmap, no source change. If it fails on main: P0 records the scenario without the witness and PG1 binds the fan-out for the stream call, with budget "`chunked_progress_events`: field `progress_events` only".

**Tests.** PG-1: a `--chunked` run of three tables gives the display consumer three `mask` phase starts and three finishes, in table order (mutation: bind no sink for the stream call). PG-2: a consumer that raises does not change the exit code or the outputs (exists; rerun).

**Failure modes.** A consumer raises (counted in `faults`, skipped). A stream that ends early leaves its phase open; the run scope closes it as an error.

## 5. Row 85 F23 resume: `decoy run --resume RUN_DIR`

**Goal.** A long `--chunked` run that fails at table 18 continues from table 18. The 17 finished tables are kept byte for byte.

**Row plan.** `docs/plans/2026-11-13-f23-resume.md` on `plan/f23-resume` (`ea36ced`). Its guarantee (section 2), store layout (4.2), fingerprint (4.3), locks (4.6), reason codes (4.8) and acceptance tests (7) stay the contract. Its slice table (10) needs revision 2 for finding F4.

**Today on main.**

- Engine: `plan_resume` (`E:delivery/resume/_plan.py:90`), the fingerprint and the records, and the `decoy/resume_*` reason codes (`E:reasons/decoy/_resume.py:54-105`). Nothing calls `plan_resume`.
- CLI: no `--resume`, no checkpoint store. `--chunked` passes `execution_mode="stream"` and `stream_tables` to the one `run_pipeline` call (`src/decoy/cli/run/_execute.py:326-336`). `stream_tables` is always the full set, `targeted_tables(config)` (`:283-298`, `:334`). The engine writes each table through `TargetSink.write_batches` (`src/decoy/cli/io/delivery/_engine_sink.py:95`). After the call, `refuse_missing_targets` refuses a run in which a declared table was neither returned nor written (`src/decoy/cli/io/resident/_target_set.py:50`).

### 5.1 The re-cut

The row plan put the checkpoint and the keep set in a CLI loop over tables. Seams on main replace the loop:

| Need | Row plan | Re-cut on main |
|---|---|---|
| "this table is finished" | after each table of the CLI loop, through `on_table_staged` | the return of `TargetSink.write_batches` for that table. `TargetSink` is the one object every stream table passes through |
| "do not run kept tables again" | skip them in the CLI loop | C2b passes `stream_tables` = the rerun tables only. The engine defines this parameter as "the mask tables this run reads, masks and writes" (`E:execution/pipeline/_stream.py:56`) |
| "a kept table is not missing" | not needed | **C2b changes the input of `refuse_missing_targets`**: the adopted kept tables are passed in `written`, next to the tables the sink wrote. A table that is neither run nor adopted is still refused. This is the only change to that check |
| "put kept tables back" | `adopt_table` on the delivery sink | unchanged: link or copy the kept file into the new stage through the sink |

Two limits of the engine parameter, stated so revision 2 does not rediscover them:

- The out-of-core route masks every table, so the engine refuses a narrowed run that needs it (`E:execution/_pipeline.py:284-289`). Resume inherits that refusal as `resume_route_unsupported`.
- Admission still reads the full config on a narrowed run. So the config bytes and the key of a resumed run are the same as the first run's, which the fingerprint already requires.

### 5.2 What the slices promise

- Invariant I-R1: a resumed run delivers the bytes an uninterrupted run delivers, or delivers nothing. Tests AT-R2 to AT-R8 of the row plan, and 85-B1 below.
- Invariant I-R2: a checkpoint is written only after the table's file is complete and durable. Structure: one function in the store that `TargetSink` calls after the write returns. Sentry: `tests/sentry/run/test_one_checkpoint_store.py` (row plan C1). Mutation: write the record before the file is synced.
- Invariant I-R3: a resume never moves `LATEST` backwards and never mixes outputs of a different config, key, source or chunk size. Structure: `plan_resume` refuses by field. Tests AT-P1 to AT-P5 (engine, merged), AT-R1.
- Invariant I-R4, the chunked-only checkpoint gate: only a run that passed the resume eligibility check gets a checkpoint store. Structure: `TargetSink` gets its store from one function, `resume_eligibility`, which returns none for a plain run, a cloud target, `--out-dir` and a vault. Test: `plain_three_tables_one_fails` stays unchanged in every slice. Mutation: "checkpoint on a plain run" (hand the store to every `TargetSink`).
- Corpus: C0a, C0b, C2a, C2b and C3 change no P0 scenario. A run without `--resume` writes a store and removes it after delivery, so the delivered tree is the same. C1 changes `chunked_one_table_fails`: one hint line on stderr and the store entry in the tree.
- Not promised: resume of a plain run, a cloud target, `--out-dir`, a vault, Windows, or a job that needs the out-of-core route. Each refuses with a registered code.

A hazard for revision 2. `write_batches` runs inside `run_pipeline`. Some gates run after the call returns: the missing-target check and the `--native` evidence check (`src/decoy/cli/run/_execute.py:379-381`, `:412`). So a store can hold tables of a run that one of those gates then refuses. Revision 2 must state that a resume runs every one of those gates again before it adopts a kept table, and that the key check runs before the first checkpoint is written.

Disk cost, for the guide and the hint: a store holds a full masked copy of the finished tables until a resume delivers or the user deletes it. A resume links kept files into the new stage; on a mount with no hard links it copies them, so the run needs that space twice for a short time.

### 5.3 The narrowed-stream witnesses

The re-cut holds only if a narrowed stream run gives the same bytes per table as the full run. Both witnesses are CLI-internal tests in P0. They drive the same seam C2b will drive, on main:

- the same config bytes and the same key as the full run;
- `execution_mode="stream"` and `stream_tables` = the rerun set, passed to `run_pipeline` the way `_stream_kwargs` builds its other arguments;
- the real `TargetSink` over a real run folder;
- the kept tables excused from `refuse_missing_targets` the way C2b will excuse them: named in `written`.

The two cases:

- `narrowed_stream_one_of_three`: three independent tables. Run all three. Run again with the rerun set = table 2. The file of table 2 has the same digest in both runs.
- `narrowed_stream_fk_child_only`: a parent and a child with a hash key. Run both. Run with the rerun set = the child. The child file has the same digest.

Red means any of: a different digest; an engine refusal of the narrowed call; a missing-target refusal after the excuse. If the FK witness is red on main, FK jobs do not resume in 1.1: `--resume` refuses a config with relationships with `resume_route_unsupported`, and the witness becomes a recorded limit (OQ-2). If the first witness is red, row 85 stops and goes back to the owner.

### 5.4 Slices, tests and failure modes

| Slice | Repo | Risk | Src / test lines | Content |
|---|---|---|---|---|
| F23 plan revision 2 | CLI docs | plan gate | none | sections 1.1, 4.4, 4.5 and 10 of the row plan rewritten for 5.1 and the hazard of 5.2; no change to the guarantee or the store |
| C0a | CLI | R2 | ~160 / ~200 | `src/decoy/_atomic.py` helpers (`durable_link_or_copy`, `rename_aside`, public `folder_lock`); AT-L1 and the atomic unit tests |
| C0b | CLI | R2 | ~200 / ~240 | the store and its records in `src/decoy/cli/io/resume/`; `resume_eligibility` in `src/decoy/cli/run/_resume.py`; AT-S1 to AT-S5 |
| C1 | CLI | R2 | ~170 / ~360 | checkpoint after each table through `TargetSink`; source digest; the hint line; AT-K1, AT-K5 to AT-K8 |
| C2a | CLI | R2 | ~255 / ~360 | the `--resume` option, the strict read, the fingerprint, `plan_resume`, every refusal; AT-R1 |
| C2b | CLI | R2 | ~190 / ~420 | the keep set: narrowed `stream_tables`, adopt kept files, the `written` input of `refuse_missing_targets`; `--json` member; AT-R2 to AT-R8, AT-X1, AT-V1 |
| C3 | CLI | R2 | ~60 / ~320 | fault injection at each crash point (AT-K2a to AT-K2g), the guide, `decoy explain resume`, CHANGELOG |

The row plan's C0 was about 800 lines with tests, so it is split in two along a reason to change: shared file primitives, and the store. C0a and C0b merge before their callers. The pairs are recorded here as the proportionality rule asks: C0b is the first production caller of the C0a helpers, C1 of the store, C2a of the eligibility check. C0a and C0b do not depend on the re-cut, so they can start before revision 2 passes its gate. C1 waits for revision 2.

**Tests added by this plan.** 85-B1: for `chunked_three_tables`, kill the run after table 2, resume, and compare the delivered tree with the P0 record of the uninterrupted run. The digests are equal (mutation: adopt the kept file from a different run folder). 85-B2: the P0 budget of each slice. 85-B3: I-R4's mutation turns `plain_three_tables_one_fails` red.

**Failure modes.** The row plan's section 6. The ones the re-cut adds: the engine finishes `write_batches` for a table and the run then fails in a later table (the checkpoint stays; that is the design); a future lane writes two tables at once (the store lock keeps records safe; CHUNK-PARALLEL must rerun 85-B1); a kept table's source changed (`resume_source_changed`, refused before any table is judged).

**Depends on.** P0. Not on row 64.

## 6. BEHAVIOR-VERSION: one key that pins behavior

**Goal.** A config written for 1.0 gives the same output on every 1.x engine. A user opts in to changed generation, date, detection or profiling behavior with one line. A new project gets the newest behavior.

**Owner direction, 2026-12-10.** Generation and date levers that change output bytes land after 1.0 behind this key. So the contract below covers versioned output end to end: the plan, the records, fit, the snapshot and generate.

**Today on main.** No such key. The config has a schema `version: 2`, which is the file format and not behavior. An unset optional block stays out of dumps so legacy hashes do not move (`E:config/_pipeline.py:181-194`). The plan has `PLAN_VERSION = 5` (`E:plan/_types.py:38`) and one serializer, `plan_to_yaml` (`E:plan/_serialize.py:84`).

### 6.1 Behavior

| Case | Result |
|---|---|
| No key | 1.0 behavior, on every 1.x engine. The config hash, the plan bytes, the plan hash and the output bytes are what they are today |
| `global_settings.behavior_version: "1.0"` | 1.0 behavior and the same plan bytes. The key is part of the config hash, so this config hashes differently from one with no key |
| A version the engine lists | every behavior registered at or before that version, by position in the list, is on |
| A version the engine does not list (a newer engine is needed, or a typo) | refused at validate, before any read, with `config.behavior_version_unknown`. The message names the newest version this engine lists. It never echoes the submitted text |
| `decoy init` | writes the newest version the engine lists |
| `decoy scan` or `decoy fit` with no pipeline | 1.0 behavior, unless `--behavior-version X` is given (OQ-6) |
| `decoy fit` | the fit request carries the version. Fit-time handlers read it from the request. The snapshot records it when it is not `"1.0"` |
| Generate from a snapshot | the pipeline's version and the snapshot's version must be equal. A snapshot with no recorded version is `"1.0"`. A mismatch is refused before any row is made, with a registered code, `behavior_version_mismatch` in the family the registry rules give it |
| Any record (run result, evidence manifest, run metadata, scan record, snapshot) | carries `behavior_version` only when it is not `"1.0"`. A 1.0 record is byte-identical to today's (N16) |

Versions are release names. A version exists only for a release that changed behavior (OQ-5). 1.1 ships the list `("1.0",)` unless a gated lever lands in 1.1, in which case that lever's slice adds `"1.1"`.

### 6.2 Design notes

- One place for the fact: `E:behavior/_registry.py` holds the closed, ordered tuple of versions and one entry per gated behavior (`name`, `since`, one-line summary). No other module holds a version literal.
- One question function: `behavior.enabled(version, name)`. It compares positions in the tuple, never strings. `"1.10"` sorts before `"1.9"` as text, so a string comparison is a defect by construction.
- A sentry walks the syntax tree of `src/` and fails on any comparison or equality test of a behavior-version value outside the registry module. It normalizes the three ways to read the value: attribute access, `getattr(x, "behavior_version")` and `.get("behavior_version")`. Mutation: `if cfg.get("behavior_version") >= "1.6"` in a handler.
- When the function ships. The levers that need it are FIT-DATE-SHAPE, RUST-DATE-TEXT and GEN-POOL-WIDEN. If one of them has a passed plan when BV-E1 starts, BV-E1 ships `enabled` and the sentry, and this plan records the pair: that lever's first slice is the caller, and the BEHAVIOR-VERSION row closes only after it merges. If none has, BV-E1 ships the tuple and the contract above only, and the first lever builds the function and the sentry to this contract (proportionality: code with no production caller does not merge).
- The plan. `Plan.behavior_version` holds the resolved version. `plan_to_yaml` omits the field when it is `"1.0"`. `PLAN_VERSION` is not bumped: a plan with no field reads as `"1.0"`, and an old engine never sees the field in a 1.0 plan.
- A handler reads the version from the compiled plan, or from the fit request at fit time. It does not read the raw config.
- Pattern followed: Rust editions (section 12). Principle: open for a new behavior without edits to the readers.

### 6.3 Slices and tests

| Slice | Repo | Risk | Src lines | Content |
|---|---|---|---|---|
| BV-E1 | engine | R2 | ~260 | the tuple, the `GlobalSettings` field (`E:config/_global_settings.py:58`), the two refusal codes, omit-when-unset in the config, omit-when-`"1.0"` in the plan and in records, the fit request field, the snapshot field, the generate mismatch refusal, the frozen schema snapshot and the contract note; `enabled` and the sentry by the rule of 6.2 |
| BV-C1 | CLI | R2 | ~170 | `decoy init` writes the key in YAML and in `.decoy` text; `--behavior-version` on `scan` and `fit`; CLI records omit `"1.0"`; `decoy explain` text; docs; CHANGELOG. After REL-C |

If BV-E1 passes about 400 source lines, it is split at the snapshot: config and plan first, fit and generate second.

**What the slices promise.** Corpus: BV-E1 changes no engine baseline file and no existing hash-stability test. BV-C1 changes no P0 scenario; `plan_output_no_key` is the named proof for the plan bytes. Named changes: N6, N7, N16, N17. Not promised: that a pre-release build's version list equals the released list.

| Test | Asserts | Mutation |
|---|---|---|
| BV-1 | every config of the hash-stability tests with no key keeps its hash; the same config with `"1.0"` has a different hash and the same output bytes | dump the key always |
| BV-2 | an unlisted version, a non-string and an empty string are refused at validate with the code; the error text holds no part of the submitted value | echo the value |
| BV-3 | the frozen `pipeline-config.schema.json` snapshot gains exactly one optional property; `docs/compatibility-contract.md` has the note | regenerate without the note |
| BV-4 | golden: `plan_to_yaml` for every no-key config of the plan golden tests, and for the same configs with `"1.0"`, is byte-identical to the file recorded on main; `PLAN_VERSION` is 5 | write the field always |
| BV-5 | with a test tuple `("1.0", "1.9", "1.10")` and an entry `since="1.10"`: `enabled` is false for `"1.0"` and `"1.9"`, true for `"1.10"` | compare the strings |
| BV-6 | the sentry fails on a seeded comparison written each of the three ways | match attribute access only |
| BV-7 | a fit with a non-1.0 test version records it in the snapshot; a fit at `"1.0"` writes a snapshot byte-identical to main's; a snapshot with no field reads as `"1.0"` | read the version from a global |
| BV-8 | generate with a pipeline version that differs from the snapshot's is refused before a row is made, with the registered code and no value in the text | warn and continue |
| BV-9 | each record kind at `"1.0"` has no `behavior_version` key; at a test version it has it | write the key always |
| BV-10 (CLI) | `decoy init` output has the key with the engine's newest version, in YAML and in `.decoy`; `decoy validate` passes on it; the `.decoy` round trip keeps it | write a literal version in the CLI |
| BV-11 (CLI) | `decoy scan --behavior-version` with an unlisted value exits `EXIT_USAGE` before a read | skip the check |
| BV-12 (CLI) | `plan_output_no_key` is unchanged (P0 budget "none") | none: the checker is the test |

BV-5 to BV-9 use a test-only tuple injected into the registry, because 1.1 can ship with one version.

**Failure modes.** A config from a newer engine (refused, fail closed). A user removes the key to clear the refusal (gets 1.0 behavior; the docs say so). A snapshot fitted under one version and generated under another (refused). The key reaches the resume fingerprint through the config hash, so a resume across a changed key refuses with `resume_fingerprint_changed`.

**Depends on.** Nothing. Every later byte-changing lever depends on it.

## 7. SEAM-REASONS: every decline has a code the user can see

**Goal.** When a table does not run on native code, the run says why, with a registered code.

**Today on main.** Shipped in 1.0: `cheap_admission` returns a `RouteDeclineRecord` for each failed check (`E:execution/_unified_slice_admission.py:226-241`); `RouteDecline` (`E:execution/pipeline/_route_summary.py:59`) and `RouteSummary.declines` (`:94`) hold the first decline per routed table, read out by `route_summary` (`:336`); the CLI kept no copy of the engine's native rules after CLI #479. Open: `None` is still returned when the lane was not on offer, and no test proves that every table with no compiled kernel has a decline. The run card shows the route label (`src/decoy/cli/run/_render.py:238`) and `--json` has `native_route` with `applicable`, `state` and `label` (`:190-194`), with no decline code. The CLI gate still holds two fixed shape rules for `--native` (`src/decoy/_native_gate.py:156`).

**Guarantee.** For every mask table of a run: either a compiled kernel ran for it, or `route_summary` names a registered `route` decline code for it. The run card and `--json` show the first code per table.

Non-goals: SEAM-EXPLAIN (the full physical plan in evidence); a list of every decline, not only the first; a move of the two `--native` shape rules into the engine.

| Slice | Repo | Risk | Src lines | Content |
|---|---|---|---|---|
| SR-E1 | engine | R2 | ~120 | a coverage guard over the boundary scenarios, then the codes for the gaps it finds |
| SR-C1 | CLI | R1 | ~80 | the card line and the additive `native_route.declines` list in `--json`; after REL-2 |

SR-E1 starts with the guard as a list of red cells on main. If the list has more than 10 cells, the slice stops and reports, and the row is re-sized.

**What the slices promise.** Corpus: SR-E1 can change only the `declines` field and decline evidence blocks of engine scenarios; no table row, schema, warning or exception. SR-C1 can change `route_decline_shown` and the `native_route` object of other P0 scenarios, by one added key. Named changes N8 and N9.

**Tests.** SR-1: for each engine success scenario and each mask table, compiled evidence or a registered code (mutation: return `None` from one decline site). SR-2: every code in a `declines` entry is found by `reasons.find("route", code)`. SR-3: no decline entry carries a value, an expression or exception text (canary column). SR-4 (CLI): the card line and the `--json` key for `route_decline_shown`; a run with no decline has an empty list. SR-5 (CLI): the `--json` schema snapshot gains one optional key.

**Failure modes.** A new lane adds a decline site with no code (SR-1 goes red). A decline text built from a column value (SR-3).

**Depends on.** Nothing. If 1.1 does not fit, this row moves out first (OQ-9).

## 8. Rows 36 and 29: scan records, a baseline and `--compare`

**Goal.** A scan is saved as a record in the project library. A later scan can be compared with the baseline the pipeline names, so a pipeline can flag a column that became sensitive.

**Row plans.** Row 36: slice L2-cli of `docs/plans/2026-11-05-local-record-library.md` (`plan/local-record-library`). Row 29: slices S3a-cli and S3b-cli of `E:docs/plans/2026-11-05-scan-multi-fk-discovery.md` (`E:plan/scan-multi`). Both passed on 2026-11-06. Both name files that moved: `scan.py` was 1,442 lines and is now 761, with the internals in `src/decoy/cli/scanning/`.

**Today on main.**

- `load_scan_set` is the one reader of a saved scan (`src/decoy/cli/io/_scan_set.py:44`). `decoy scan diff OLD NEW` compares two saved scans (`src/decoy/cli/scan.py:556`, `src/decoy/cli/scanning/_diff.py`). The library store exists (`src/decoy/cli/library/`).
- The engine has the `scan_baseline` config field (`E:config/_pipeline.py:173`) and `starter_config` (`E:profiling/_starter_config.py:184`).
- The `.decoy` language already writes the block: `baseline("scans/base.json", on_drift: fail)` (`src/decoy/lang/_safety.py:7`, `:55-60`).
- `decoy run` already reads the block in one place: when `on_drift` is set, it warns `DRIFT_NOT_CHECKED`, because no run checks drift yet (`src/decoy/cli/run/_pre_scan.py:170-175`).
- No command compares a scan with the baseline. `decoy init` scans and writes the starter pipeline; `decoy scan` has no `--emit-config`.

| Slice | Row | Risk | Src lines | Content |
|---|---|---|---|---|
| L2 | 36 | R2 | ~250 | as LIB L2-cli, re-anchored: the record builder goes in `src/decoy/cli/scanning/`; the envelope branch in `load_scan_set`; `--save` (OQ-8), `--library`, `scan diff --latest`, `--output-detail` |
| S3a | 29 | R2 | ~150 | `decoy init --save-scan`: saves the scan record, sets the baseline ref, and writes the baseline into the pipeline: the existing `baseline("path")` statement in `.decoy`, the `scan_baseline` block in YAML. It writes the path only and no `on_drift`, so a run of the new pipeline does not warn `DRIFT_NOT_CHECKED`. Off by default (owner 2026-11-23: init writes only the pipeline file) |
| S3b | 29 | R2 | ~200 | `decoy scan --config PIPELINE --compare`: scans the pipeline's sources and compares with its `scan_baseline`; exit and `--json` as S3b-cli of the row plan. Its end-to-end tests start from a pipeline that S3a's `decoy init --save-scan` wrote |

Options stay out of `scan.py`. It has 25 options and only wires them. Each new option is declared in a module of `src/decoy/cli/scanning/`, as `--detectors` and `--ner-model` are (`src/decoy/cli/scanning/_detectors.py:25-38`). `scan.py` must not grow.

**What the slices promise.** Corpus: none of the three changes a P0 scenario of `decoy run`. S3a must leave the run warning rule as it is: a pipeline with `on_drift` still warns. A scan's own output is pinned by the existing scan tests, which the slices do not edit; L2 adds exactly one `--json` key, `library` (row plan test T2-parquet-compat). Named changes N10 and N11. Not promised: that a record id is the same on two machines.

**Tests.** L2: the LIB plan's L2-saved, L2-no-save, L2-save-failed, L2-value-free, L2-load-envelope, L2-detail-scratch, L2-detail-refused, L2-same-instant, with their mutations. With the OQ-8 answer (b), L2-saved runs with `--save` and L2-no-save is the default case. S3a: T4-baseline-ref and T4-same-library of the row plan, plus S3a-1: without `--save-scan`, `decoy init` writes nothing under `.decoy/library/` and no baseline (mutation: save always); S3a-2: the written pipeline has no `on_drift`, and `decoy run` on it gives no `DRIFT_NOT_CHECKED` warning (mutation: write `on_drift: warn`). S3b: T4-compare-both, T4-preflight-both, plus S3b-1: a pipeline with no `scan_baseline` and no `--baseline` refuses with exit `EXIT_USAGE` before a read.

**Failure modes.** A save fails on a read-only root (warn, keep the exit code). The baseline record was pruned (the ref keeps it; a missing object refuses with the library's code). A record written by a newer CLI (`RecordNeedsNewer`). A value in a saved record (the canary test L2-value-free).

**Depends on.** L2, then BV-C1, then S3a, then S3b. BV-C1 and S3a both edit `init.py`, and all four edit the scan package: one writer at a time.

## 9. Row 32c SCAN-ML-MD: the larger NER model by name

**Goal.** A user who wants better recall on notes columns names `en_core_web_md`. Every scan that names no model gives the result it gives today.

**Row plan.** `E:docs/plans/2026-11-17-scan-ml-md.md` on `E:plan/scan-ml-md`, written for "md becomes the default". M-1, M-2a1 and M-2a2 are merged: a threshold per model (`E:detection/_ner_rate.py:70`), the md wheel pin (`E:detection/ner.py:64`), one resolver, one not-installed message. The default is `en_core_web_sm` (`E:detection/ner.py:47`). The CLI has `--ner-model` (`src/decoy/cli/scanning/_detectors.py:34-38`).

**Re-cut for "by name".** The default does not move. So the row plan's test pinning (A-2), the default flip (A-7), the hash moves (A-8) and the schema change (A-9) are not built.

| Slice | Repo | Risk | Src lines | Content |
|---|---|---|---|---|
| M-A | engine | R1 | ~60, tests ~350 | exports from `E:detection/__init__.py`; the literal sentry (A-1); the md cost record (A-4); the value-free canaries per model (A-5); dismissals keyed by model (A-6); md by name end to end (A-10 with the model named); a guard that the default is still sm |
| M-3 | CLI | R1 | ~60 | install hints name the refused model and its pinned wheel (A-11); docs: when to pick md; CHANGELOG. After REL-C |

**What the slices promise.** Corpus: M-A changes no engine baseline file and edits no existing expected value (it adds tests and exports). M-3 changes no P0 scenario. Not promised: md results on text that is not English.

**Tests.** A-1, A-4, A-5, A-6, A-10 (model named) and A-11 of the row plan, with their mutations. New: MD-1: `DEFAULT_NER_MODEL == "en_core_web_sm"` and a scan that names no model records sm (mutation: flip the constant).

**Failure modes.** md named and not installed (refused before any row, one message). A resume across a model change (the fingerprint has the model since M-2a2). More location hits on organization names with md (measured in A-4, stated in the docs).

**Depends on.** Nothing.

## 10. LANG-SIDECAR: the compiled pipeline beside the manifest

**Goal.** A `.decoy` run with `--evidence-out` leaves the exact YAML that ran, so a reviewer can verify the run without the compiler.

**Row plan.** Slice S7 of `docs/plans/2026-11-19-decoy-language-commands.md` (acceptance at `:744`). One slice, R2, about 135 source lines and 140 test lines.

**Today on main.** The manifest names and hashes the `.decoy` file (`src/decoy/cli/evidence.py:114-115`, `src/decoy/cli/run/_evidence.py:62`). `evidence.py` is 771 lines, so S7 first moves the manifest card to the UI package, as the row plan says.

**What the slice promises.** Corpus: `evidence_yaml` does not change (budget "none"). `evidence_decoy` gains two manifest keys and one file. For the card move, the proof is the existing `report show` output tests: S7 must not edit them. Named change N12.

**Tests.** The seven S7 cells of the row plan: sidecar mode 0600 and equal to `compiled_yaml`; one field alone is `malformed`; paths resolve through `resolve_manifest_path` (`src/decoy/cli/evidence.py:635`); an edited or deleted sidecar is reported by `report verify` and `ci check`; a YAML run's manifest is unchanged; `no_raw_values` passes; `evidence.py` at most 800 lines.

**Failure modes.** The manifest write fails after the sidecar write (the sidecar is removed; exit `EXIT_RUNTIME`). An old manifest with neither field (verifies as before).

**Depends on.** Edits `run/_evidence.py` and `evidence.py`, which CC2b also edits. S7 merges before CC2b starts.

## 11. Fill

| Item | Today | Slice | Proof |
|---|---|---|---|
| 82-E3b: several rules per nested column | engine draft #684, reviewed; `E:feat/f07-e3b` is 351 commits behind main and conflicts in 13 files | 1 (port, R2), in REL-2 | the engine R3 baseline files do not change; the branch's own tests pass on the port; a config with one rule per nested column keeps its output (existing nested tests, not edited) |
| INTL-IDS.1: nine check-digit schemes in `checksums.validate` | engine draft #671; conflicts in 3 files | 1 (merge of main, R1), in REL-2 | additive names only; existing checksum tests not edited |
| TARGET-DUP-REFUSE | main refuses at config validation (finding F5) | 0 | P0 scenario `two_tables_one_target_refused`; OQ-4 |
| Job-outcome notifications | built on the CLI (`src/decoy/cli/run/_notify.py`, `--notify` and `--notify-on`) | 0 | none; the roadmap line is stale |
| Chunked progress events | section 4 | in PG1 | PG-1 |
| `RouteSummary` and cap contract exports; a public subset guard; the subset signal in `decoy.mask()` and `decoy tokenize` (corrective backlog, "1.1 fill") | not placed by this plan | 0 here | they stay in the fill pool. The orchestrator gives one to a free builder with a one-page plan. None is on a path of sections 3 to 10 |

## 12. Established solutions

Searches run on 2026-12-10 for the one item with no earlier plan that needs a design (BEHAVIOR-VERSION): "dbt behavior change flags", "Rust editions guide edition key Cargo.toml", "Stripe API versioning pinned version".

| Source | What it does | What this plan takes |
|---|---|---|
| Rust editions (doc.rust-lang.org/edition-guide/editions) | each crate names its edition in `Cargo.toml`; a missing key means 2015; `cargo new` writes the newest edition; crates of different editions link together | the model for 6.1: one key, a missing key means the first version, the scaffold writes the newest |
| dbt behavior change flags (docs.getdbt.com/reference/global-configs/behavior-changes) | one flag per change, opt-in in the project file; the default flips later | not taken: the owner asked for one key, not one per change. Kept as the fallback if one version proves too coarse |
| Stripe API versions (docs.stripe.com/api/versioning) | an account is pinned to the version of its first call; a newer version is opt-in | confirms "pin at creation, opt in to change" |

Rows with a row plan carry their own section: conditional writes and a pointer object for cloud delivery (cloud plan section 2), dbt `retry` and checkpoint stores for resume (F23 plan section 3), spaCy model packages (scan-ml-md plan section 3). The re-cut of resume adds no new mechanism: it uses the engine's own `stream_tables`.

## 13. Named output changes and changelog lines

Every change a user can see. Anything not in this table must not change, and the P0 budget enforces that for `decoy run`.

| Id | Change | Slice | Changelog line |
|---|---|---|---|
| N1 | a run with an S3 target runs; before, it was refused | CC2b | Added: `decoy run` writes S3 targets under a run prefix with a `CURRENT` pointer |
| N2 | a run with an S3 or GCS source runs | CC3 | Added: `decoy run` reads S3 and GCS sources |
| N3 | a run with a GCS target runs | CC5 | Added: GCS targets |
| N4 | a failed `--chunked` run prints one hint line that names `--resume`, and leaves a checkpoint store in `out/<name>/` | C1 | Added: a failed chunked run keeps its finished tables for `--resume` |
| N5 | new option `--resume`; new `--json` member for a resumed run | C2a, C2b | Added: `decoy run --resume RUN_DIR` |
| N6 | `decoy init` writes `behavior_version` | BV-C1 | Changed: `decoy init` writes `behavior_version`; a config without the key keeps 1.0 behavior |
| N7 | new config key and new refusal code `config.behavior_version_unknown` | BV-E1 | Added: `global_settings.behavior_version` |
| N8 | the run card shows the first decline code per table; `--json` `native_route` gains `declines` | SR-C1 | Added: the run card names why a table did not run on native code |
| N9 | more runs carry a decline entry in `route_summary` | SR-E1 | Added: a decline code for each lane that was not taken |
| N10 | `decoy scan --save` writes a record and prints its id; `--json` gains `library` | L2 | Added: `decoy scan --save` keeps the scan in the project library |
| N11 | new `decoy init --save-scan`, new `decoy scan --compare` | S3a, S3b | Added |
| N12 | a `.decoy` run with `--evidence-out` writes a second file and two manifest fields | S7 | Added: the compiled pipeline sidecar |
| N13 | NER install hints name the model that was refused | M-3 | Changed: NER install hints name the model |
| N14 | several rules per nested column are accepted | 82-E3b | Added |
| N15 | at run start, `decoy run` removes scratch arenas left by dead processes; before, it only printed a note | CC4 | Changed: `decoy run` removes dead scratch arenas at start |
| N16 | a record made at a behavior version other than `"1.0"` carries `behavior_version`; a 1.0 record is unchanged | BV-E1, BV-C1 | Added: records name a non-default behavior version |
| N17 | generate refuses a snapshot fitted at a different behavior version | BV-E1 | Added: refusal `behavior_version_mismatch` |

N4 and N15 change what a run leaves on disk. N4: a store with a full masked copy of the finished tables; the hint, the guide and `decoy explain resume` say so (F23 plan OQ-4). N6 changes a file that `decoy init` writes. All three are in the release notes under "Changed".

## 14. Slices: size, order and shared files

### 14.1 Size per row

| Row | Slices | Ids |
|---|---|---|
| Shared proof | 1 | P0 |
| 64 CLI-CLOUD | 9 | EC3, EC4, REL-C, CC2a, CC2b, CC3, CC4, EC5, CC5 |
| 85 F23 resume | 6 and one plan revision | C0a, C0b, C1, C2a, C2b, C3 |
| 41 L5a-cli | 1 | PG1 |
| BEHAVIOR-VERSION | 2 | BV-E1, BV-C1 |
| SEAM-REASONS | 2 | SR-E1, SR-C1 |
| 36 L2-cli | 1 | L2 |
| 29 SCAN-MULTI S3-cli | 2 | S3a, S3b |
| 32c SCAN-ML-MD | 2 | M-A, M-3 |
| LANG-SIDECAR | 1 | S7 |
| Fill | 2 | 82-E3b, INTL-IDS.1 |
| Second release | 1 | REL-2 |
| **Total** | **30** | 8 engine, 20 CLI, 2 releases with repin |

About 3,430 source lines: cloud about 1,025, resume about 1,035, the rest about 1,370. Public names added: one config key, two refusal codes, CLI options `--resume`, `--behavior-version`, `--save`, `--save-scan` and `--compare`, `RootKind.cloud_prefix`, two manifest fields, two `--json` keys, one optional plan field. A build well past a slice's stated size stops and explains.

### 14.2 Lanes and shared files

Three lanes. One writer per lane at a time. A file in the table below has one writer at a time across lanes too.

| File | Writers, in order |
|---|---|
| `src/decoy/cli/run/_execute.py` | PG1 (if it changes source), C1, C2a (the eligibility gate), C2b, CC2b, CC3, CC4 |
| `src/decoy/cli/io/delivery/_engine_sink.py` | C1, C2b |
| `src/decoy/cli/io/resident/_target_set.py` | C2b only |
| `src/decoy/cli/io/_delivery.py` (750 lines) | C2b, CC2a; new code goes in `io/delivery/` |
| `src/decoy/cli/io/_cloud.py` | CC5 only |
| `src/decoy/cli/run/_resume.py` | C0b, C1, C2a, C2b |
| `src/decoy/cli/run/_prepare.py`, `run/_context.py` | C2a, CC2b |
| `src/decoy/cli/run/__init__.py` (501 lines) | C2a |
| `src/decoy/cli/run/_evidence.py`, `src/decoy/cli/evidence.py` | S7, BV-C1 (the omit rule), CC2b |
| `src/decoy/cli/run/_render.py` | C2b, then SR-C1 |
| `src/decoy/cli/extras.py` | M-3, then CC2b, then CC3 |
| `src/decoy/cli/scan.py`, `src/decoy/cli/scanning/` | L2, BV-C1, S3b |
| `src/decoy/cli/init.py`, `src/decoy/cli/project/_scan_scaffold.py` | BV-C1, then S3a |
| `src/decoy/_atomic.py`, `src/decoy/cli/io/__init__.py` | C0a, C0b, C2a |
| `tests/e2e/run_boundary/budgets.toml` | P0; later only tests-only PRs |
| `CHANGELOG.md`, sentry registries | every slice; keep both sides on a merge |
| `E:publication/` | EC3, EC4 |
| `E:connectors/object_store.py`, `E:pyproject.toml` | EC5 |
| `E:config/_global_settings.py`, `E:config/_pipeline.py`, `E:plan/_serialize.py`, `E:plan/_types.py` | BV-E1 |
| `E:execution/_unified_slice*.py`, `E:execution/pipeline/_route_summary.py` | SR-E1 (the routing 1.x program also writes here: SR-E1 takes its turn in that program's writer order) |
| `E:detection/` | M-A |

### 14.3 Order for three builders

| Step | Builder 1: run lane (CLI) | Builder 2: engine lane | Builder 3: scan lane and small slices |
|---|---|---|---|
| 1 | P0 | EC3 | BV-E1 (engine) |
| 2 | C0a | EC4 | M-A (engine) |
| 3 | C0b | **REL-C** | L2 |
| 4 | PG1, then S7 | SR-E1 | M-3, then BV-C1 |
| 5 | C1 (after F23 revision 2) | EC5 | S3a |
| 6 | C2a | INTL-IDS.1 | S3b |
| 7 | C2b | 82-E3b | free: helps the gates |
| 8 | C3 | **REL-2** | SR-C1 (after C2b and REL-2) |
| 9 | CC2a | free | free |
| 10 | CC2b (after the real S3 run) | | |
| 11 | CC3, then CC4 | | |
| 12 | CC5 (after REL-2 and the manual GCS bucket check) | | |

The two releases:

| Release | Carries | Needed by | Owner |
|---|---|---|---|
| REL-C | EC3, EC4, BV-E1, M-A | CC2a, BV-C1, M-3 | the orchestrator cuts the engine release; builder 2 makes the CLI repin PR by the repin checklist |
| REL-2 | SR-E1, EC5, 82-E3b, INTL-IDS.1, and any other engine slice merged since REL-C | SR-C1, CC5; the 1.1 release itself | the same |

Both ride the daily train. One release and one repin are open at a time (ROADMAP rule 3). If REL-2 slips, only SR-C1 and CC5 wait.

The run lane is the longest: 14 slices in a row (P0, C0a, C0b, PG1, S7, C1, C2a, C2b, C3, CC2a, CC2b, CC3, CC4, CC5). Resume goes first there because it does not wait for an engine release. Cloud goes second because CC2a waits for REL-C. If builder 2 or 3 is free at step 9, that builder takes CC2a while builder 1 finishes C3. C3 writes tests and docs, so the two share no source file.

The planner writes F23 revision 2 during steps 1 to 3. The row is R2, so the revision gets Dennis and then Codex.

### 14.4 Budgets and test depth

These are the values P0 writes to `budgets.toml`.

| Slice | P0 budget | Full suite trigger |
|---|---|---|
| P0 | adds the corpus and the budget file | shared fixtures |
| PG1 | none, or field `progress_events` of `chunked_progress_events` | no |
| C0a, C0b, C2a | none | C0a: shared atomic writer. C2a: new public option |
| C1 | `chunked_one_table_fails`: stderr lines and the store entry in the tree | no |
| C2b, C3 | none | no |
| CC2a | none | no |
| CC2b | `s3_target_refused` | CLI dev dependency |
| CC3 | `s3_source_refused`, `gcs_source_refused` | no |
| CC5 | `gcs_target_layout_refused` | no |
| CC4 | `scratch_dead_arena` | no |
| S7 | `evidence_decoy`: two keys and one file | frozen manifest contract |
| SR-C1 | `route_decline_shown`; one added key in `native_route` elsewhere | `--json` schema |
| BV-C1, L2, S3a, S3b, M-3 | none | no |
| REL-C | none. Its slices have no named change that reaches a P0 record (EC3 and EC4 are not wired; BV-E1 changes nothing for a no-key config; M-A adds names) | version pin |
| REL-2 | none except the named changes of the slices it carries: N9 on `route_decline_shown` (decline fields only). N14 and EC5 reach no P0 scenario | version pin |
| engine slices | no engine baseline file changes, except SR-E1 (`declines` and decline evidence only) | BV-E1 (frozen schema), EC5 (dependency floor, CI job) |

A release range can also hold engine work of other programs, such as routing 1.x. A named change of another program rides into a repin budget only when a tests-only PR lists it by name in `budgets.toml`, with the plan and the change id that own it. Without that line, a diff it causes fails the repin.

Test depth for every slice: T0 per edit, T1 impact-selected per commit, T2 at the gate on the exact head with the named mutations. Builders do not run the full suite; the gate runs it when a trigger applies. Every builder brief points at the test runbook (`~/obsidian-vault/10_Projects/decoy/TEST-RUNBOOK.md`) and at the row plan section of its slice. Commit messages: Conventional Commits subject, no body unless it says why, last line `cam`.

## 15. Acceptance tests, red first: index

Each test is written before its slice's source change and fails on the merge base, except the cells this plan marks as characterization on main (every P0 scenario, MD-1, BV-1's no-key half, BV-4). Those pass on main by design and are proven by their mutation.

| Row | Where the tests are defined | Added by this plan |
|---|---|---|
| Shared | section 2: the scenario list | P0-1 to P0-6 |
| 64 | cloud plan section 7 (AT-C01 to AT-C56); section 3 here | 64-B1 to 64-B3 |
| 41 | section 4 | PG-1, PG-2 |
| 85 | F23 plan section 7 (AT-S, AT-L, AT-K, AT-R, AT-X, AT-V); section 5.4 here | 85-B1 to 85-B3 |
| BEHAVIOR-VERSION | section 6.3 | BV-1 to BV-12 |
| SEAM-REASONS | section 7 | SR-1 to SR-5 |
| 36, 29 | LIB plan L2 table; scan-multi plan T4 cells; section 8 here | S3a-1, S3a-2, S3b-1 |
| 32c | scan-ml-md plan section 4; section 9 here | MD-1 |
| LANG-SIDECAR | language-commands plan `:744` | none |

No later contributor weakens one of these. A builder can add unit tests.

## 16. Reuse inventory

| Need | Reused | Where |
|---|---|---|
| Per-table "finished" signal | `TargetSink.write_batches` | `src/decoy/cli/io/delivery/_engine_sink.py:95` |
| Run only some tables | `stream_tables` | `E:execution/pipeline/_stream.py:56` |
| "Every declared table arrived" | `refuse_missing_targets`, with a wider `written` | `src/decoy/cli/io/resident/_target_set.py:50` |
| Keep or rerun decision | `plan_resume` | `E:delivery/resume/_plan.py:90` |
| Resume refusal codes | `decoy/resume_*` | `E:reasons/decoy/_resume.py:54-105` |
| Atomic and durable file writes | `src/decoy/_atomic.py` | CODEMAP "Private shared filesystem" row |
| Pointer compare-and-swap | `PointerStore.replace_if` | `E:publication/_current.py:61` |
| Object create-only and conditional put | `ObjectStore.put_new`, `put_if` | `E:connectors/object_store.py:43-45` |
| Scratch sweep | `sweep_scratch` | `E:fileaccess/_reclaim.py:106` |
| Same-destination rule | `duplicate_target_groups` | `E:config/_targets.py:161` |
| Omit an unset key from dumps | the wrap serializer | `E:config/_pipeline.py:181-194` |
| Route and decline read-out | `route_summary` | `E:execution/pipeline/_route_summary.py:336` |
| Baseline statement in `.decoy` | `baseline("path", ...)` | `src/decoy/lang/_safety.py:55-60` |
| Saved-scan reader | `load_scan_set` | `src/decoy/cli/io/_scan_set.py:44` |
| Scan comparison rules | `diff_scan_sets` | `src/decoy/cli/scanning/_diff.py` |
| Manifest path rule | `resolve_manifest_path` | `src/decoy/cli/evidence.py:635` |
| Progress fan-out | `ProgressFanout` | `src/decoy/cli/run/_progress.py:24` |
| Engine boundary baseline | the R3 scenarios | `E:tests/unit/execution/_r3_scenarios.py:537` |

### 16.1 What is reused and what is new

The owner asked for code health. Most of 1.1 is wiring of machinery that exists. Per row:

| Row | Reuses | New mechanism |
|---|---|---|
| 64 | the pointer protocol, the delivery stage, the object store, the layout gate, the delivery sink | one cloud stage and one object pointer behind the two existing protocols. No second delivery path |
| 85 | `stream_tables`, `TargetSink`, `plan_resume`, the missing-target check, the atomic helpers | the checkpoint store. That is the only new stateful thing in 1.1 |
| 41 | all of it | none |
| BEHAVIOR-VERSION | the omit-when-unset serializer, the reason registry, the plan serializer | one registry module (a tuple, and one function when a lever needs it) |
| SEAM-REASONS | decline records, `route_summary`, the card renderer | none; a guard test and one `--json` key |
| 36, 29 | the library store and refs, `load_scan_set`, `diff_scan_sets`, the `baseline` statement, the init scaffold | none; a record builder and two options |
| 32c | the model resolver, the per-model threshold, the wheel pins | none |
| LANG-SIDECAR | the manifest checker and its path rule, `compiled_yaml` | none |

**The P0 checker shares the routing plan's design and adds no second one.** The routing plan defines the pattern in its sections 4.3 and 4.4: a per-slice budget, an allowlist that must stay inside it, a closed list of "never allowed" cases, a script with `--base` and `--slice` that fails on a diff with no entry and on an entry with no diff, and one comparator with `must_differ` and `may_differ`. P0 uses the same interface, the same exit rules and the same names.

The code cannot be shared, for two reasons of the repo boundary. First, the engine script is test tooling in the engine repo (`E:scripts/check_boundary_diff.py`, in work on the local branch `feat/routing-c0`, not on origin yet). It is not part of the `decoy-engine` wheel, and CLI tooling must not import a private engine module. Second, the projection differs: the engine compares result objects of `run_pipeline`; the CLI compares exit codes, stderr codes and file trees. So the CLI gets its own script of about 150 lines. If routing C0 lands a part that is generic over "two baseline files and an allowlist", the P0 builder copies that part unchanged and cites its engine commit in the file header. If routing C0 changes its interface before it merges, P0 follows it.

Other new code: the P0 recorder, and the version tuple.

## 17. Placement and choke points

| New file | Directory | CODEMAP row that puts it there | Sits beside |
|---|---|---|---|
| `tests/e2e/run_boundary/` (scenarios, records, `budgets.toml`, test) | `tests/e2e/` sub-folder | new e2e tests go in a named sub-folder | `tests/e2e/run_result/` |
| `scripts/dev/check_run_boundary.py` | `scripts/dev/` | "Developer environment scripts" | `scripts/dev/lock.sh` |
| `src/decoy/cli/io/resume/` (store, records, verify; C0b; first caller C1) | a new sub-package of `src/decoy/cli/io/` | "Project layout services". `io/` holds 23 modules and the fan-out limit is 25, so the store is a sub-package, as `io/delivery/` and `io/resident/` are | `src/decoy/cli/io/delivery/` |
| `src/decoy/cli/run/_resume.py` (C0b; first caller C2a) | `src/decoy/cli/run/` | "`decoy run` internals" | `src/decoy/cli/run/_deliver.py` |
| the cloud placer and `CloudOutput` | `src/decoy/cli/io/delivery/` | "Source readers and target writers" | `src/decoy/cli/io/delivery/_placers.py` |
| the scan record builder and the new scan option modules | `src/decoy/cli/scanning/` | "`decoy scan` internals" | `src/decoy/cli/scanning/_detectors.py` |
| `E:behavior/__init__.py`, `_registry.py` | engine `src/decoy_engine/` | a map change, stated here: BV-E1 adds one "Behavior versions" row to the engine CODEMAP | `E:reasons/` |
| `E:publication/` cloud pointer and cloud stage modules (EC3, EC4; first caller CC2a) | `E:publication/` | cloud plan section 9 | `E:publication/_current.py` |
| `docs/guides/resume/README.md`, `docs/guides/cloud/README.md` | `docs/guides/<topic>/` | "Task-oriented user guides" | `docs/guides/telemetry/` |

Choke points (a rule that more than one site must follow):

| Rule | Enforced by construction at | Guard test | Mutation that must turn it red |
|---|---|---|---|
| A checkpoint is written only through the store, and only for an eligible run | the store, handed to `TargetSink` only by `resume_eligibility` | `tests/sentry/run/test_one_checkpoint_store.py`; `plain_three_tables_one_fails` | write a record file from `run/_execute.py`; checkpoint on a plain run |
| The cloud pointer moves only by compare-and-swap | `PointerStore.replace_if` | the outbound sentry `E:tests/sentry/test_outbound_clients.py` (cloud plan) | call `put_object` on the pointer key directly |
| A behavior version is compared only in the registry | `E:behavior/_registry.py` | the sentry of 6.2 (BV-6) | compare the value in a handler, through `.get` |
| A version literal exists only in the registry | `E:behavior/_registry.py` | BV-10 (the CLI reads the engine's list) | write `"1.0"` in `init.py` |
| A saved scan is read only by `load_scan_set` | `src/decoy/cli/io/_scan_set.py` | G-ONE-SCAN-READER (exists) | `json.load` a record in `scanning/` |
| A slice cannot edit its own budget | `budgets.toml` and the checker | P0-5 | edit the budget in a PR that touches `src/` |

## 18. Failure modes: class table

Classes are the recurring-defect catalog. Each row names where 1.1 meets the class, the structure that closes it, the test and the mutation.

| # | Class | Where in 1.1 | Closing structure | Sentry or test | Mutation |
|---|---|---|---|---|---|
| 1 | Value-bearing output | checkpoint records, cloud error text, decline entries, scan records, the sidecar path, the two version refusals | records hold digests and indexes only; `ConnectorError.kind` with fixed text; `RouteDecline` has no value field | AT-C10a, SR-3, L2-value-free, BV-2, BV-8 | put a key name, a cell or `str(exc)` in the text |
| 2 | Cleanup missing on an exit path | cloud stage on failure, checkpoint store after delivery, sidecar when the manifest write fails, dead scratch arenas | `delete_created` for created objects; the store is removed only after delivery; sidecar first, manifest second; `sweep_scratch` | AT-C07, AT-K2a to AT-K2g, the S7 exit-path cell, AT-C13b | skip the delete or the sidecar removal |
| 3 | State that outlives its owner | a store never resumed; a stale `CURRENT`; a snapshot fitted at another behavior version | the hint and the guide name the store; the pointer changes by CAS; the snapshot records its version and generate refuses a mismatch | row plan AT-R6, AT-C19a, BV-7, BV-8 | leave the store after a delivered resume; ignore the snapshot's version |
| 4 | Route parity and silent fallback | narrowed stream against full stream; md against sm; a lane with no decline code; a checkpoint on a plain run | the witnesses of 5.3; one model resolver; the SR-1 coverage guard; invariant I-R4 | 85-B1, 85-B3, MD-1, SR-1 | adopt a kept file from another run; return `None` from a decline site |
| 5 | Referential integrity | a resumed FK child whose parent was kept | `narrowed_stream_fk_child_only` on main, or the refusal `resume_route_unsupported` | 85-B1 on the FK fixture | resume an FK job when the witness is red |
| 6 | Untrusted input | a checkpoint record, a library record, a `MANIFEST` object, the sidecar path in a manifest, a snapshot's version field | strict readers with size bounds; `read_small(key, limit)`; `resolve_manifest_path` containment; the version is checked against the closed tuple | row plan AT-C1, AT-C2; AT-C12b; the S7 path cell; BV-2 | accept a record with an extra field or a `..` path |
| 7 | TOCTOU, check then use | the pointer read and swap; the store lock; the baseline ref; gates that run after a checkpoint | `replace_if(expected, new)`; the store lock held across read, verify and write; the library lock; a resume runs the post-call gates again | AT-C16, AT-L1, T4-baseline-ref, AT-R1 | read the pointer, then write with no precondition |
| 8 | Weak test or fixture | a fixture that never reaches the cloud stage, the FK split or the md model; a scenario that passes on host credentials | reach witnesses on main in P0; hermetic runs; `needs_model` on every md test; the real S3 run and the manual GCS bucket check | P0-1; the `-rs` rule: a skipped scenario means not verified | delete the witness assertion |
| 9 | Refactor drift | the card move in S7; the re-cut of resume; delivery edits in CC2a; a repin | no sameness claim from reading; the P0 budget per slice and per release | `check_run_boundary.py` on the exact head | change a local output digest in a cloud slice |
| 10 | Frozen contract | the config schema, the plan dump, the manifest, `--json`, reason codes, `RootKind` | every change is additive and listed in section 20; old manifests, old plans and old configs keep their bytes | BV-3, BV-4, SR-5, the S7 old-manifest cell, the frozen-surface sentry | rename a field or dump a default |

## 19. Enumerations

### Exit paths

- Success: exit `EXIT_OK` (`src/decoy/cli/exit_codes.py:45`). New successes: a cloud run; a resumed run; a resume of a run already delivered (a no-op, exit 0, row plan OQ-5).
- Usage refusal before any read: exit `EXIT_USAGE` (`src/decoy/cli/exit_codes.py:49`). New: `--resume` on a plain run, a cloud target, a vault or Windows; a changed fingerprint; an unlisted behavior version; a snapshot version mismatch; `--compare` with no baseline.
- Runtime failure: exit `EXIT_RUNTIME` (`src/decoy/cli/exit_codes.py:66`). New: a cloud store error after the run started; a manifest write failure after the sidecar.
- Every new exception class maps through `exit_code_for` (`src/decoy/cli/exit_codes.py:208`). No slice adds an exit code.
- Ctrl-C and SIGKILL: the checkpoint store stays; the next run on a cloud prefix deletes or reports the objects the killed run created; the next local run removes the dead scratch arena (N15).

### Routes

- Plain run: one `run_pipeline` call (`src/decoy/cli/run/_execute.py:362`). No checkpoint, no resume (I-R4).
- `--chunked`: the strict stream, `execution_mode="stream"` (`src/decoy/cli/run/_execute.py:326-336`). The only route that resumes.
- A narrowed stream that needs the out-of-core route: refused by the engine (`E:execution/_pipeline.py:284-289`), so resume refuses it.
- Cloud delivery: kind `cloud_prefix`; refuses `--chunked` and quarantine (`src/decoy/cli/io/_cloud.py:97-110`).
- Fixed folder (`--out-dir`): no run id; no resume.
- `run --rows` preview: writes nothing; none of the rows apply.
- Engine lanes behind the stream (chunked, chunked FK split, mixed): 1.1 changes none. SR-E1 changes only their decline evidence.

### FK shapes

- Parent and child, both chunk-safe, hash keys: the witness `narrowed_stream_fk_child_only` decides whether resume admits it (5.3).
- A table that is both parent and child: same witness rule; the builder adds a second fixture if the first one passes.
- Self-reference and cycles: the stream route does not admit them today; resume inherits the refusal.
- Cloud delivery: no FK-specific path; tables are objects under one run prefix.

### Fields

- New config field: `global_settings.behavior_version` (optional string).
- New optional plan field: `behavior_version`, absent at `"1.0"`.
- New optional record field: `behavior_version` in the run result, the manifest, run metadata, the scan record and the snapshot, absent at `"1.0"`.
- Config field with a new reader: `scan_baseline` (`E:config/_pipeline.py:173`), read by `scan --compare`. The run's reader of `on_drift` does not change.
- New manifest fields: `compiled_pipeline_path`, `compiled_pipeline_fingerprint` (both or neither).
- New `--json` keys: `native_route.declines`, the resume member, `library` on `decoy scan`.
- Checkpoint record fields: as the F23 plan 4.2 (`decoy-resume-run/v1`, `decoy-resume-table/v1`); no change.

### Output surfaces

- The run card and `--json`: N4, N5, N8.
- stderr: the resume hint line; cloud warnings by code; the scratch note of N15.
- The run folder: the checkpoint store beside the stage; removed after delivery.
- The scratch root: dead arenas are removed at run start.
- The bucket: objects under `<dir>/<pipeline>/runs/<run_id>/`, `MANIFEST`, and `CURRENT`.
- The evidence manifest and the sidecar file.
- The library: one `scan-set` record per saved scan; scratch for `--output-detail`.
- Notifications and telemetry: no new field. A slice that adds one stops and reports.

## 20. Frozen contracts touched

All additive. None changes a name, a default, an output byte, an exit code or a reason string for a config or run that is valid today, with the "Changed" lines of section 13 stated there.

| Contract | Change | Slice | Proof |
|---|---|---|---|
| `pipeline-config.schema.json` | one optional property | BV-E1 | BV-3 |
| The plan dump (`plan_to_yaml`) | one optional field, absent at `"1.0"`; `PLAN_VERSION` stays 5 | BV-E1 | BV-4, `plan_output_no_key` |
| The profile snapshot | one optional field, absent at `"1.0"` | BV-E1 | BV-7 |
| Reason registry | `config.behavior_version_unknown`, `behavior_version_mismatch`; `route` codes for the SR-E1 gaps | BV-E1, SR-E1 | registry snapshot tests |
| `cli-local-1` manifest | two optional sidecar fields; `behavior_version` when not `"1.0"` | S7, BV-C1 | old manifests verify unchanged; BV-9 |
| `decoy run --json` | `native_route.declines`; the resume member | SR-C1, C2b | SR-5; the `--json` schema snapshot |
| `decoy scan --json` | `library` | L2 | T2-parquet-compat |
| CLI options | `--resume`, `--behavior-version`, `--save-scan`, `--compare`, `--save`, `--library` on scan, `--output-detail` | several | the command-tree snapshot |
| `RootKind` | member `cloud_prefix` | CC2a | AT-C47 |
| `scan-set/v1` record | none; the envelope is the library's | L2 | L2-load-envelope |
| Engine public names | `ObjectPointerStore`, `CloudDeliveryStage`, `behavior`, the four NER exports | EC3, EC4, BV-E1, M-A | the public-API snapshot; experimental tier until the release that wires them |

## 21. Owner questions

Nothing is locked until the release is called. The plan is written for the recommended answers.

- **OQ-1. A cloud run cannot resume in 1.1.** Cloud delivery refuses `--chunked`, and resume needs `--chunked` and a local run folder. Options: (a) accept, say it in the release notes and the two guides, and add row RESUME-CLOUD to the 1.x pool; (b) hold 1.1 until both combine, about 4 more slices in the cloud stage. **Recommended: (a).**
- **OQ-2. Resume re-cut.** Approve section 5.1 as the basis of F23 revision 2. If the FK witness is red on main, FK jobs refuse `--resume` in 1.1. **Recommended: yes to both.**
- **OQ-3. Close row 41.** The wiring is merged (CLI #216). **Recommended: close it after PG1.**
- **OQ-4. TARGET-DUP-REFUSE.** Main refuses already, and did before 1.0, so no config that is valid today breaks and no data is lost. **Recommended: close the item with the P0 scenario; no warn slice, no move to 1.0.**
- **OQ-5. The behavior key.** Name `global_settings.behavior_version`; values are release names; a version exists only for a release that changed behavior. So 1.1 lists `"1.0"` alone unless a gated lever lands in 1.1. **Recommended: as written.** Then every listed version means a real change.
- **OQ-6. `decoy scan` and `decoy fit` with no pipeline.** Options: (a) 1.0 behavior unless `--behavior-version` is given; (b) always the newest. **Recommended: (a).** A CI job that compares scans must not change its result on an engine upgrade.
- **OQ-7. Row 29 after the init decision of 2026-11-23.** `decoy init` is the emitter, so `--emit-config` on scan duplicates it. **Recommended: do not build `--emit-config`; build `decoy init --save-scan` (off by default) and `decoy scan --compare`.**
- **OQ-8. Does `decoy scan` save a record by default (row 36)?** The passed plan says yes, with `--no-save`. That writes under `.decoy/library/` on every scan, which a 1.0 scan does not do. Options: (a) save by default; (b) opt in with `--save`. **Recommended: (b).** A minor must not change what a valid command writes. This plan is written for (b).
- **OQ-9. If 1.1 does not fit.** **Recommended cut order:** SEAM-REASONS (2), then row 29 (2), then the GCS tail EC5 and CC5 (2), then 82-E3b (1). Row 64 up to CC4, row 85, BEHAVIOR-VERSION and LANG-SIDECAR stay.
- **OQ-10. GCS and GCP. Decided, owner 2026-12-10.** "GCP is allowed for development but not for running tests." The one real GCS bucket run is allowed. EC5 and CC5 stay in 1.1, GCS targets ship, and the GCS source read of CC3 can use the same bucket check. The test suites themselves (T1, full suites, CI) never run on GCP; only the one recorded manual development check uses the bucket. It uses the `decoy-test-ops` service account, keeps the bucket small, and deletes the bucket after.
- **OQ-11. Resume on Windows.** 1.0.1 adds Windows. The F23 plan refuses resume on a platform without `fcntl`, with `resume_platform_unsupported`. **Recommended: keep the refusal in 1.1** and list Windows resume in the 1.x pool.

## 22. Pre-mortem

It is March 2027 and 1.1 went wrong. The likely stories, and what this plan does about each:

1. **A resumed run delivered a table that an uninterrupted run does not deliver.** The kept file came from a narrowed run that differs from the full run. Guard: the 5.3 witnesses on main before C2b, and 85-B1 at every gate from C2b on.
2. **A cloud slice changed local output.** CC2a edits the delivery code every local run uses. Guard: budget "none" on P0 for CC2a, checked by script on the exact head.
3. **A repin moved output and nobody owned the diff.** The release range held another program's change. Guard: the release budgets of 14.4 and the explicit-listing rule.
4. **The run lane took twice as long.** Fourteen slices in a row. Guard: the cut order of OQ-9; CC2a can move to a free builder; resume and cloud do not block each other's first slices.
5. **A byte-changing lever shipped with its own flag, or changed a 1.0 plan.** Guard: section 6.2 fixes the contract; BV-4 and `plan_output_no_key` hold the plan bytes; the sentry catches a version comparison outside the registry.
6. **A snapshot fitted at one version was generated at another, and the output matched neither.** Guard: BV-7 and BV-8.
7. **The F23 revision reopened the store design.** Guard: revision 2 is limited to four sections and the hazard of 5.2; the guarantee and the store are fixed by the passed plan.
8. **A reviewer found a job whose output a slice changes.** That job joins P0 on main in a tests-only PR. Then the slice leaves it unchanged, or the budget is edited by a reviewed change to this plan, or the slice stops.

## 23. Not verified

- No test, build or CI run was made for this plan. Every "today on main" line comes from `git show` and `git grep` at the two bases.
- Whether `TargetSink` is the sink on every `--chunked` run (`open_target_sink` can return `None`, `src/decoy/cli/run/_sink_policy.py:92`). F23 revision 2 confirms it or names the other path.
- Whether a narrowed `stream_tables` run gives the same bytes per table, and whether the engine admits it for the two fixtures. That is what the 5.3 witnesses test.
- Whether `chunked_progress_events` passes on main today (section 4).
- Which fields of the public `route_summary` show that each table of an FK stream job is its own unit. The P0 builder picks them and names them in the scenario.
- Which plan-bearing levers (FIT-DATE-SHAPE, RUST-DATE-TEXT, GEN-POOL-WIDEN) have a passed plan when BV-E1 starts. That decides whether BV-E1 ships `enabled`.
- The reason family of `behavior_version_mismatch`, and the snapshot's field name. BV-E1 fixes both by the registry and snapshot rules.
- The number of SR-E1 gap cells. The slice measures it first.
- The routing plan's checker is not on origin. Its design was read from the routing plan, not from code.
- The conflict counts of #684 and #671 are from `git merge-tree` on 2026-12-10 and grow as main moves.
- The row plans were read for their slice tables, guarantees and test ids, not line by line. Each slice brief points at its row plan section and at this plan's re-anchor note.
- The test runbook and the recurring-defect catalog were not re-read for this plan. The class table uses the ten classes that `plan-lint` checks.
- The roadmap branch `docs/roadmap-1x-sections` is in review. Findings F1, F2, F3, F5 and the fill table correct it; the orchestrator applies them there.
