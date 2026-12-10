Status: plan

# Decoy 1.1a: run in production pipelines, the core lanes

Rules consulted: dev-rules `README.md`, `00-universal.md`, `risk-and-exceptions.md`, `development-loop.md` (PLAN, Proportion, REMEDIATE round cap), `testing.md` (Test depth), `architecture.md`, `cross-cutting-concerns.md`, `proportionality.md`, `reuse-first.md`, `scope-discipline.md`, `api-and-compatibility.md`, `release-and-rollback.md`; CLI `CODEMAP.md` ("Where Things Go").

Owner: Cam. Author: planner (Architect role). Date: 2026-12-10. Revision 3: a redesign at the review cap (Dennis NO-GO on `22ee538b`, Codex NO-GO on `9c36ddf62`). Bases: CLI `origin/main` `c893f958`, engine `origin/main` `696a0b5c0` (0.28.14, the version the CLI pins in `pyproject.toml:164`).

Roadmap source: CLI branch `origin/docs/roadmap-1x-sections` (in review), `docs/roadmap/releases-1x/section-1.md` and `docs/roadmap/groups/*.md`. Rows of 1.1: 64, 85, 41, BEHAVIOR-VERSION, SEAM-REASONS, 36, 29, 32c, LANG-SIDECAR. Fill: 82-E3b, INTL-IDS.1, TARGET-DUP-REFUSE.

Anchors: a path that starts with `src/decoy/` or `tests/` is in the CLI repo. `E:` is the engine repo, and an `E:` path with no folder prefix is under `src/decoy_engine/`. Line numbers are at the two bases above.

Risk: every slice is R1 or R2. No slice is R3. Slices that touch delivery or cloud writes are R2 with two reviewers in sequence.

## 0. The redesign: four plans, each reviewed alone

Two review rounds found blocking defects in three rows: resume, the evidence sidecar and the behavior version. The other lanes had one blocking finding (the cloud pointer after a lost response) and one half of another (the spool of a cloud source). The loop rule at the cap is the simplest redesign. So the 1.1 program is now four plans.

| Plan | File | Rows | Slices | Review state |
|---|---|---|---|---|
| 1.1a (this file) | `docs/plans/2026-12-10-1-1-production-pipelines.md` | shared proof P0; 64 CLI-CLOUD; 41 L5a-cli; SEAM-REASONS; 36 and 29 scan rows; 32c; fill; the two releases | 21 | for review, alone |
| 1.1b | `docs/plans/2026-12-10-1-1b-resume.md` | 85 F23 resume | 6 | for review, alone |
| 1.1c | `docs/plans/2026-12-10-1-1c-evidence-sidecar.md` | LANG-SIDECAR (S7) | 1 | for review, alone |
| 1.1d | `docs/plans/2026-12-10-1-1d-behavior-version.md` | BEHAVIOR-VERSION | 2 | for review, alone |

1.1a ships without the other three. No 1.1a slice waits for a slice of 1.1b, 1.1c or 1.1d. Where a file is shared, section 14.2 gives the writer order.

Codex round 2 findings, each mapped:

| R2 finding | Plan | Closed by |
|---|---|---|
| V1-1: an all-kept resume cannot finish | 1.1b | its 2.1: an all-kept resume only delivers and does not call the engine |
| V1-2: a partial resume reports wrong totals; a returned write with no staged file | 1.1b | its 2.2 and 2.3: adopted tables go through the sink's one row accounting; no file means no checkpoint |
| V1-3: a cloud source with a local target | 1.1a and 1.1b | here, section 3: the spool is held by the run's exit stack until the reader closes (CC3, test 64-B4). In 1.1b, 2.4: resume refuses any cloud source or target, judged on the original bindings |
| V1-4: S7 destroys an earlier bundle | 1.1c | its 2.1: a content-named sidecar that is never overwritten, published with the manifest, with cleanup of this attempt's files only |
| V1-5: the exact-YAML sidecar leaks a literal | 1.1c | its 2.2: no sidecar when the compiled config holds a value literal in an expression |
| V1-6: BEHAVIOR-VERSION bytes and downgrade | 1.1d | its 2.1 and 2.2: exact bytes only for the absent key; a non-default plan and snapshot carry a format number that old readers refuse |
| V1-7: I-C1 and `CURRENT` after a lost response | 1.1a | section 3: I-C1 and I-C2 rewritten for the uncertain commit |
| DESIGN: S3b adds another multi-table comparison | 1.1a | section 8: S3b calls the engine's public `diff_scan_documents` |
| V2-LOG: three P0 witnesses cannot observe their result | 1.1a | section 2: the compile command for plan bytes, the engine test seam for FK units, a CLI-internal decline witness, the scratch sentence and tree captured apart |
| V2-LOG: repin budgets give false failures | 1.1a | section 2 (the manifest projection, `registry_version`) and 14.4 (64-B2 reconciled with SR-E1) |
| V2-LOG: the preflight exit change was not named | 1.1a | N18 and scenario `preflight_with_baseline` |

Proof style, unchanged from revision 2 and from the routing 1.x plan (`E:docs/plans/2026-12-10-routing-1x.md` section 0):

1. No sameness claim from reading code. A slice that must keep output the same names a boundary test that runs on main first.
2. Three kinds of statement per slice: invariants (each with a structure and a test), the corpus with a diff budget, and a "not promised" line.
3. Each output change has a name (section 13).
4. A fixture proves its path on main (a reach witness) before the behavior slice starts.

Text in this plan about what code does today is planning input. The corpus and the witnesses are the gate.

## 1. Summary

1.1a lets a pipeline write to S3 and GCS and read from them, shows why a table did not run on native code, and lands the scan rows that moved out of 1.0.

Findings from main that change the roadmap text:

| Id | Finding | Effect |
|---|---|---|
| F1 | Row 41 is merged. CLI #216 wired the engine `ProgressSink` into `decoy run` (`src/decoy/cli/run/_progress.py:24`, `src/decoy/cli/run/_flow.py:216`) | one small check slice (PG1) |
| F2 | Row 64: EC2b is merged (engine #554, `E:connectors/object_store.py:74`) and CC1 is merged (CLI #239, `src/decoy/cli/io/_cloud.py:26`) | 9 slices left: EC3, EC4, REL-C, CC2a, CC2b, CC3, CC4, EC5, CC5 |
| F5 | TARGET-DUP-REFUSE: main already refuses two tables that write to one destination, at config validation, with `config.target_shared_destination` (`E:config/_pipeline.py:510-527`, `E:config/_targets.py:141`) | no data loss on main; no slice (OQ-4) |
| F6 | SEAM-REASONS: most of it shipped in 1.0 row ROUTE-LABEL-TRUTH. Admission returns a typed decline (`E:execution/_unified_slice_admission.py:241`) and `RouteSummary.declines` carries the first decline per table (`E:execution/pipeline/_route_summary.py:94`) | a coverage guard plus a CLI display slice |
| F7 | Row 29: `decoy init` already scans many sources and writes the starter pipeline (`src/decoy/cli/init.py:10`), and `decoy scan diff OLD NEW` exists (`src/decoy/cli/scan.py:556`) | `--emit-config` is not built; row 29 is a baseline and `--compare` (OQ-7) |
| F8 | Row 32c: the engine plan was written for "md becomes the default". The row is now "md by name" | 2 slices; no hash or schema change |
| F9 | Cloud targets refuse `--chunked` (`src/decoy/cli/io/_cloud.py:97-110`) | a cloud run cannot resume in 1.1 (OQ-1, and plan 1.1b) |

Findings F3 and F4 (resume) moved to plan 1.1b. Size of 1.1a: 21 slices. The four plans together: 30.

## 2. The shared proof: the run boundary corpus (slice P0)

P0 is a tests-only slice on CLI main. It is the first slice of the release. The three other plans use it too.

**What it records.** Each scenario runs a command through the CLI entry on a small fixture and records only what a user sees:

- the exit code;
- the `--json` result document. Run id, times, absolute paths, `engine_version`, `cli_version` and `result.producer.registry_version` are replaced by fixed tokens, so a repin or a new reason code does not move a record (`E:run_result/_build.py:262`);
- the warning and error codes on stderr, in order, and for scenarios that name it the human-mode stderr text;
- the tree under `out/` (or the fixed folder): each file's relative path and SHA-256, and the names of any other entry left there;
- the value of the `LATEST` pointer, as "this run" or "unchanged";
- with `--evidence-out`: first the manifest's own `manifest_hash` is verified as written. Then a normalized projection is recorded: the keys, the input and output digests, and every hash that does not cover a run id, a time or a producer version. `manifest_hash` itself covers those (`src/decoy/cli/evidence.py:389`), so it is checked and not recorded;
- field `progress_events`, for scenarios that name it: the ordered list of (event kind, phase, table), with no times.

Scenarios that are CLI-internal tests, exempt by name from the "through the CLI entry" rule, because no CLI output carries the fact today: `narrowed_stream_one_of_three`, `narrowed_stream_fk_child_only` (plan 1.1b), `chunked_fk_parent_child` (its witness) and `route_decline_shown` (its witness).

**Hermetic runs.** Every scenario runs with the network closed and a clean environment: no `AWS_*` or `GOOGLE_*` variable, an empty home config folder, `AWS_EC2_METADATA_DISABLED=true`, and an isolated scratch root. A scenario that passes only with host credentials is not merged.

**Scenarios (names are fixed; the builder can add more).**

| Scenario | Witness on main |
|---|---|
| `plain_one_table`, `plain_three_tables` | route label not `chunked stream`; every table in `out/` |
| `plain_three_tables_one_fails` (a bad row in table 2) | exit `EXIT_RUNTIME`; no file delivered; no extra entry in the tree |
| `chunked_three_tables` | the stream route in `route_summary`; three files |
| `chunked_fk_parent_child` | the record is made through the CLI entry. The witness (each table is its own unit of an FK split) is asserted in a CLI-internal test through the engine's existing test seam, because the public `RouteSummary` has no per-table unit list (`E:execution/pipeline/_route_summary.py:72-104`) |
| `chunked_one_table_fails` (a bad row in table 2 of 3) | exit `EXIT_RUNTIME`; no file delivered; `LATEST` unchanged |
| `fixed_out_dir` | `RootKind.fixed_folder` (`src/decoy/cli/io/_delivery.py:131`) |
| `evidence_yaml`, `evidence_decoy` | manifest written; `pipeline_fingerprint` present (`src/decoy/cli/evidence.py:114-115`) |
| `evidence_rerun_same_path` | two runs to one `--evidence-out` path; the second manifest verifies (for plan 1.1c) |
| `s3_target_refused`, `s3_source_refused`, `gcs_source_refused` | the run-time refusal of `check_cloud_endpoints_supported` (`src/decoy/cli/extras.py:141`); nothing written |
| `gcs_target_layout_refused` | the offline layout rule, code `CLOUD_TARGET_UNSUPPORTED` for field `type` (`src/decoy/cli/io/_cloud.py:26`, `:97-103`) |
| `two_tables_one_target_refused` | exit `EXIT_USAGE` with `config.target_shared_destination`; nothing written |
| `chunked_progress_events` | `progress_events` has one `mask` phase start and finish per table |
| `route_decline_shown` (one `shuffle` column) | the record is the card and `--json` as they are on main, with no decline code: the CLI result drops per-table declines today (`E:run_result/_build.py:91`). The witness, that the engine's `route_summary` has a registered decline for the table, is a CLI-internal assertion. SR-C1 then has a visible diff |
| `scratch_dead_arena` | an isolated scratch root with one arena of a dead process, run in human mode. Two fields, recorded apart: the scratch tree after the run, and the stderr sentence of the leftover note. The note has no code, and `--json` mode prints no sentence (`src/decoy/cli/run/_flow.py:166`) |
| `compile_output_no_key` | the bytes of `decoy validate compile ... --output` for a config with no `behavior_version`, version fields tokenized (for plan 1.1d). The top-level `decoy plan` command no longer exists (`src/decoy/cli/plan.py:3`) |
| `preflight_with_baseline` | `decoy validate preflight` on a pipeline whose `scan_baseline` names a missing file: the exit code and codes as they are on main |
| `narrowed_stream_one_of_three`, `narrowed_stream_fk_child_only` | plan 1.1b, section 3 |

**Rules.**

- A scenario is added on main, in a tests-only PR. A behavior slice never adds, edits or deletes a scenario.
- Each slice has a diff budget: the scenarios and fields it can change. The budgets are machine-readable, in `tests/e2e/run_boundary/budgets.toml`, one table per slice id. P0 lands the file with the values of 14.4. The budget of a slice of plan 1.1b, 1.1c or 1.1d is added by a tests-only PR when that plan passes its gate. A PR that touches `src/` and also edits `budgets.toml` fails the checker, so a slice cannot edit its own budget.
- `scripts/dev/check_run_boundary.py --base <merge base> --slice <id>` lists each scenario and field that differs. It fails on a diff outside the budget, on a budget entry with no diff, and on any "never allowed" case. The builder runs it. The gate runs it on the exact head.
- Never allowed, in any slice: a changed output file digest on a scenario outside the budget; a deleted scenario; a new scenario in a PR that touches `src/`.
- A scenario that cannot show its witness on main is not merged. The builder reports it.

**Engine slices** use the engine boundary baseline that exists (33 success scenarios and 21 failure traces, `E:tests/unit/execution/_r3_scenarios.py:537`, `:982`, as the routing plan records). Budget "none" for an engine slice means its PR does not change a baseline file. When the routing plan's C0 is merged, engine slices use its checker.

**P0 tests.** P0-1: every scenario above has a record and a witness assertion that passes on main. P0-2: the checker fails on a seeded diff (mutation: change one digest by hand). P0-3: the checker fails when a scenario file is deleted. P0-4: two runs of the recorder on one Linux node give identical files. P0-5: the checker fails when a PR that touches `src/` edits `budgets.toml`. P0-6: a record made with a different engine version string and a different registry version is identical. P0-7: a manifest whose `manifest_hash` does not verify fails the recorder.

## 3. Row 64 CLI-CLOUD: S3 and GCS in `decoy run`

**Goal.** A user writes masked tables to an S3 or GCS prefix and reads sources from S3 or GCS. Readers of the prefix see a complete run or the run before it.

**Row plan.** `E:docs/plans/2026-11-12-cli-cloud.md` on `E:plan/cli-cloud`, revision 3.5 (`bfbcefd6`), plan gate green. It holds the behavior table, the acceptance tests AT-C01 to AT-C56 and the hostile cases. That plan stays the contract for this row. Where this section and the row plan differ, the row plan wins, except for the spool lifetime below.

**GCS and the GCP rule (owner 2026-12-10, OQ-10 decided).** GCP is allowed for development but not for running tests. So EC5 and CC5 stay in 1.1 and GCS targets ship. The test suites (T1, full suites, CI) use the pinned fake-gcs-server and never touch GCP. One recorded manual development check uses a real bucket: it covers the GCS source read of CC3 and the GCS target run of CC5. It uses the `decoy-test-ops` service account and a small bucket, and the bucket is deleted after the check.

**Today on main.**

- Engine: `ObjectStore` with `put_new`, `read_small`, `put_if`, `delete_created`, `check_region` (`E:connectors/object_store.py:42-49`), and `S3ObjectStore` (`:74`). `GCSObjectStore` has reads only (`:165-176`). `PointerStore` and `LocalPointerStore` exist (`E:publication/_current.py:55`, `:68`). `DeliveryStage` exists (`E:publication/_stage.py:198`). There is no `ObjectPointerStore` and no `CloudDeliveryStage`.
- CLI: the offline cloud root rule and the GCS refusal (`src/decoy/cli/io/_cloud.py`). A run with a cloud endpoint is refused before any read (`src/decoy/cli/run/_execute.py:214`). `RootKind` has two members (`src/decoy/cli/io/_delivery.py:131-135`).
- CLI: lazy source readers are built during prepare (`src/decoy/cli/run/_prepare.py:550`) and read later, inside the one `run_pipeline` call (`src/decoy/cli/run/_execute.py:362`). The row plan gave the spool's lifetime to a CLI chunk loop. That loop is gone.

**Slices.** The content of each slice is section 10 of the row plan. Re-anchor notes are in the last column.

| Slice | Repo | Risk | Src lines | Re-anchor on main |
|---|---|---|---|---|
| EC3 | engine | R2 | ~90 | new module beside `publication/_current.py`; implements `PointerStore.read` and `replace_if` (`:59-61`); returns `unknown` for a lost response, with no re-read |
| EC4 | engine | R2 | ~270 | `CloudDeliveryStage` beside `publication/_stage.py`; uses `StageDecision` (`:88`) |
| REL-C | engine, CLI | R1 | small | release 1 of 2 (14.3); CLI repin by the repin checklist |
| CC2a | CLI | R2 | ~190 | `RootKind.cloud_prefix`; the cloud placer goes in `src/decoy/cli/io/delivery/` beside `_placers.py:23`, since `_delivery.py` is at 750 lines |
| CC2b | CLI | R2 | ~210 | removes the run-time refusal for S3 targets; `run/_execute.py`, `run/_prepare.py`, `run/_context.py`, `run/_evidence.py`, `extras.py` |
| CC3 | CLI | R2 | ~125 | S3 and GCS sources through the spool. The spool arena is entered on the run's exit stack, the one `prepare` already receives (`src/decoy/cli/run/_flow.py:220`, `:244`), and lives until the readers close at the end of the run. Docs page; CHANGELOG |
| CC4 | CLI | R1 | ~10 | today the CLI only notes leftovers, with `sweep_scratch(apply=False)` (`src/decoy/cli/io/_scratch_leftovers.py:35-38`); CC4 removes dead arenas at run start (N15) |
| EC5 | engine | R2 | ~120 | GCS write operations on `GCSObjectStore`; pinned fake-gcs-server CI job |
| CC5 | CLI | R1 | ~10 | drops `gcs` from `_UNSUPPORTED_TYPES` (`src/decoy/cli/io/_cloud.py:26`); after REL-2 and the manual bucket check |

**What each slice promises.**

- Invariant I-C1, the pointer, in two cases. (a) Confirmed failure before the commit: the conditional write was not sent, or the store answered that it did not apply. Then `CURRENT` is unchanged. (b) Uncertain commit: the conditional write was sent, and the process lost the answer or died before it recorded success. Then the plan promises nothing about `CURRENT`. It promises that the run's `MANIFEST`, every object of the run and the vault are kept, and that the outcome is the existing reconciliation result of the pointer (DELIV W6, owner Q-H; row plan AT-C26, AT-C27a, AT-C27b). Structure: the pointer changes only through `PointerStore.replace_if`, whose result has three values: applied, not applied, unknown.
- Invariant I-C2, cleanup. A run deletes only objects it created, and only in case (a). In case (b) it deletes nothing. Structure: `delete_created(key, version)` is called only from the branch that holds a "not applied" or "not sent" result. Tests AT-C09a, AT-C38, 64-B5. Mutation: delete the run's objects on `unknown`.
- Invariant I-C3, the spool. The spooled copy of a cloud source exists for as long as any reader of it is open. Structure: one arena on the run's exit stack; no reader outlives the stack. Test 64-B4.
- Corpus: CC2a changes no P0 scenario. CC2b changes `s3_target_refused`. CC3 changes `s3_source_refused` and `gcs_source_refused`. CC4 changes `scratch_dead_arena` only. CC5 changes `gcs_target_layout_refused`, and no slice before CC5 changes it.
- Not promised: which of two cloud errors is reported when the store fails in two ways in one call; the order of object uploads inside a run; resume of any run with a cloud source or target (plan 1.1b refuses it).

**Tests.** The AT-C ids of the row plan, per slice as its section 10 lists them. This plan adds:

| Test | Asserts | Mutation |
|---|---|---|
| 64-B1 | the P0 budgets of the cloud slices | none: the checker is the test |
| 64-B2 | the engine R3 baseline files do not change in REL-C's range. In REL-2's range only the decline fields that SR-E1's budget allows change | edit a table row of a baseline |
| 64-B3 | no test with a default marker opens a connection to a GCP host; the GCS tests take their endpoint from the fake server fixture | point a test at the real endpoint |
| 64-B4 | a `--chunked` run with an S3 source (moto) and a local target delivers every table, with digests equal to the same run from a local copy of the source (row plan AT-C44, AT-C45). The spool directory exists while `run_pipeline` runs and is gone after the run | close the arena at the end of `prepare` |
| 64-B5 | with a fake store that applies the conditional write and then drops the answer: the run exits with the reconciliation outcome, every object of the run is still in the store, `MANIFEST` is complete, and a second run reconciles the pointer | treat `unknown` as "not applied" |

**Failure modes.** The row plan's sections 3.2 and 6. The four this plan watches: an unknown pointer result (I-C1 b); a crash between `MANIFEST` and `CURRENT`; credentials that can write and cannot delete; a second run on the same prefix at the same time.

**Depends on.** Nothing in the other plans. The real S3 run is recorded before CC2b merges. The manual GCS bucket check is recorded before CC5 merges (row plan Q-D, OQ-10).

## 4. Row 41 L5a-cli: progress in `decoy run`

**Goal.** A user sees which table and phase is running.

**Today on main.** Built. `ProgressFanout` is the one sink the engine gets (`src/decoy/cli/run/_progress.py:24`). The display, the result collector and the trace recorder are consumers (`src/decoy/cli/run/_flow.py:216-231`). `tests/e2e/run_progress/test_run_progress_events.py` exists. The engine reports a `mask` phase for each chunked table (`E:execution/chunked/_progress.py:16`).

One open point. The comment at `src/decoy/cli/run/_flow.py:226-228` says `--chunked` takes no sink. Since `--chunked` became the strict stream inside `run_pipeline`, that comment can be stale.

**Slice PG1 (CLI, R1, ~40 lines, mostly tests).** If the P0 witness `chunked_progress_events` passes on main: fix the comment, mark row 41 closed in the roadmap, no source change. If it fails on main: P0 records the scenario without the witness and PG1 binds the fan-out for the stream call, with budget "`chunked_progress_events`: field `progress_events` only".

**Tests.** PG-1: a `--chunked` run of three tables gives the display consumer three `mask` phase starts and three finishes, in table order (mutation: bind no sink for the stream call). PG-2: a consumer that raises does not change the exit code or the outputs (exists; rerun).

**Failure modes.** A consumer raises (counted in `faults`, skipped). A stream that ends early leaves its phase open; the run scope closes it as an error.

## 5. Row 85 F23 resume: moved to plan 1.1b

`docs/plans/2026-12-10-1-1b-resume.md`. 1.1a ships no checkpoint and no `--resume`. What 1.1a keeps for it: the P0 scenarios `plain_three_tables_one_fails`, `chunked_one_table_fails` and the two narrowed-stream witnesses, and the writer order of 14.2.

## 6. BEHAVIOR-VERSION: moved to plan 1.1d

`docs/plans/2026-12-10-1-1d-behavior-version.md`. What 1.1a keeps for it: the P0 scenario `compile_output_no_key`.

## 7. SEAM-REASONS: every decline has a code the user can see

**Goal.** When a table does not run on native code, the run says why, with a registered code.

**Today on main.** Shipped in 1.0: `cheap_admission` returns a `RouteDeclineRecord` for each failed check (`E:execution/_unified_slice_admission.py:226-241`); `RouteDecline` (`E:execution/pipeline/_route_summary.py:59`) and `RouteSummary.declines` (`:94`) hold the first decline per routed table, read out by `route_summary` (`:336`). Open: `None` is still returned when the lane was not on offer, and no test proves that every table with no compiled kernel has a decline. The CLI result drops per-table declines (`E:run_result/_build.py:91`). The run card shows the route label (`src/decoy/cli/run/_render.py:238`) and `--json` has `native_route` with `applicable`, `state` and `label` (`:190-194`), with no decline code.

**Guarantee.** For every mask table of a run: either a compiled kernel ran for it, or `route_summary` names a registered `route` decline code for it. The run card and `--json` show the first code per table.

Non-goals: SEAM-EXPLAIN; a list of every decline; a move of the two `--native` shape rules (`src/decoy/_native_gate.py:156`) into the engine.

| Slice | Repo | Risk | Src lines | Content |
|---|---|---|---|---|
| SR-E1 | engine | R2 | ~120 | a coverage guard over the boundary scenarios, then the codes for the gaps it finds |
| SR-C1 | CLI | R1 | ~80 | the card line and the additive `native_route.declines` list in `--json`, read from the engine's `route_summary`; after REL-2 |

SR-E1 starts with the guard as a list of red cells on main. If the list has more than 10 cells, the slice stops and reports, and the row is re-sized.

**What the slices promise.** Corpus: SR-E1 can change only the `declines` field and decline evidence blocks of engine scenarios; no table row, schema, warning or exception. SR-C1 can change `route_decline_shown` (the card line and one `--json` key) and the `native_route` object of other P0 scenarios, by one added key. Named changes N8 and N9.

**Tests.** SR-1: for each engine success scenario and each mask table, compiled evidence or a registered code (mutation: return `None` from one decline site). SR-2: every code in a `declines` entry is found by `reasons.find("route", code)`. SR-3: no decline entry carries a value, an expression or exception text (canary column). SR-4 (CLI): the card line and the `--json` key for `route_decline_shown`; a run with no decline has an empty list. SR-5 (CLI): the `--json` schema snapshot gains one optional key.

**Failure modes.** A new lane adds a decline site with no code (SR-1 goes red). A decline text built from a column value (SR-3).

**Depends on.** Nothing. If 1.1 does not fit, this row moves out first (OQ-9).

## 8. Rows 36 and 29: scan records, a baseline and `--compare`

**Goal.** A scan is saved as a record in the project library. A later scan can be compared with the baseline the pipeline names, so a pipeline can flag a column that became sensitive.

**Row plans.** Row 36: slice L2-cli of `docs/plans/2026-11-05-local-record-library.md` (`plan/local-record-library`). Row 29: slices S3a-cli and S3b-cli of `E:docs/plans/2026-11-05-scan-multi-fk-discovery.md` (`E:plan/scan-multi`). Both passed on 2026-11-06. Both name files that moved: `scan.py` was 1,442 lines and is now 761, with the internals in `src/decoy/cli/scanning/`.

**Today on main.**

- `load_scan_set` is the one reader of a saved scan (`src/decoy/cli/io/_scan_set.py:44`). The library store exists (`src/decoy/cli/library/`).
- Three comparison paths exist. The engine's public `diff_scan_documents` matches tables and owns set-level drift: added tables, and scans with no common table (`E:profiling/scan_diff.py:248`). The CLI has a single-table `diff_scan_sets` behind `decoy scan diff` (`src/decoy/cli/scanning/_diff.py:55`), and the library has a per-table loop (`src/decoy/cli/library/_diff.py:39`).
- The engine has the `scan_baseline` config field (`E:config/_pipeline.py:173`). The `.decoy` language writes the block: `baseline("scans/base.json", on_drift: fail)` (`src/decoy/lang/_safety.py:7`, `:55-60`).
- `decoy run` reads the block in one place: when `on_drift` is set, it warns `DRIFT_NOT_CHECKED` (`src/decoy/cli/run/_pre_scan.py:170-175`).
- No command compares a scan with the baseline. `decoy scan` has no `--emit-config`.

| Slice | Row | Risk | Src lines | Content |
|---|---|---|---|---|
| L2 | 36 | R2 | ~250 | as LIB L2-cli, re-anchored: the record builder goes in `src/decoy/cli/scanning/`; the envelope branch in `load_scan_set`; `--save` (OQ-8), `--library`, `scan diff --latest`, `--output-detail` |
| S3a | 29 | R2 | ~150 | `decoy init --save-scan`: saves the scan record, sets the baseline ref, and writes the baseline into the pipeline: the existing `baseline("path")` statement in `.decoy`, the `scan_baseline` block in YAML. It writes the path only and no `on_drift`. Off by default |
| S3b | 29 | R2 | ~180 | `decoy scan --config PIPELINE --compare`: loads the baseline with `load_scan_set`, scans the pipeline's sources, and calls the engine's `diff_scan_documents`. It adds no comparison loop. The CLI keeps only the display projection. Preflight checks the baseline (N18). Its end-to-end tests start from a pipeline that S3a wrote |

Options stay out of `scan.py`. It has 25 options and only wires them. Each new option is declared in a module of `src/decoy/cli/scanning/`, as `--detectors` and `--ner-model` are (`src/decoy/cli/scanning/_detectors.py:25-38`). `scan.py` must not grow.

**What the slices promise.** Corpus: L2 and S3a change no P0 scenario. S3b changes `preflight_with_baseline` only (N18). S3a leaves the run warning rule as it is: a pipeline with `on_drift` still warns. A scan's own output is pinned by the existing scan tests, which the slices do not edit; L2 adds exactly one `--json` key, `library` (row plan test T2-parquet-compat). Not promised: that a record id is the same on two machines.

**Tests.** L2: the LIB plan's L2-saved, L2-no-save, L2-save-failed, L2-value-free, L2-load-envelope, L2-detail-scratch, L2-detail-refused, L2-same-instant, with their mutations. With the OQ-8 answer (b), L2-saved runs with `--save` and L2-no-save is the default case. S3a: T4-baseline-ref and T4-same-library of the row plan, plus S3a-1: without `--save-scan`, `decoy init` writes nothing under `.decoy/library/` and no baseline (mutation: save always); S3a-2: the written pipeline has no `on_drift`, and `decoy run` on it gives no `DRIFT_NOT_CHECKED` warning (mutation: write `on_drift: warn`). S3b: T4-compare-both, T4-preflight-both, plus S3b-1: a pipeline with no `scan_baseline` and no `--baseline` refuses with exit `EXIT_USAGE` before a read; S3b-2: a table added since the baseline, and a scan with no table in common with the baseline, are each reported as the engine comparator reports them (mutation: loop over common tables in the CLI); S3b-3: a sentry that no module under `src/decoy/cli/scanning/` other than `_diff.py` compares two scan documents field by field.

**Failure modes.** A save fails on a read-only root (warn, keep the exit code). The baseline record was pruned (the ref keeps it; a missing object refuses with the library's code). A record written by a newer CLI (`RecordNeedsNewer`). A value in a saved record (the canary test L2-value-free).

**Depends on.** L2, then S3a, then S3b. If plan 1.1d is approved, its CLI slice BV-C1 goes between L2 and S3a, because both edit `init.py`.

## 9. Row 32c SCAN-ML-MD: the larger NER model by name

**Goal.** A user who wants better recall on notes columns names `en_core_web_md`. Every scan that names no model gives the result it gives today.

**Row plan.** `E:docs/plans/2026-11-17-scan-ml-md.md` on `E:plan/scan-ml-md`, written for "md becomes the default". M-1, M-2a1 and M-2a2 are merged: a threshold per model (`E:detection/_ner_rate.py:70`), the md wheel pin (`E:detection/ner.py:64`), one resolver, one not-installed message. The default is `en_core_web_sm` (`E:detection/ner.py:47`). The CLI has `--ner-model` (`src/decoy/cli/scanning/_detectors.py:34-38`).

**Re-cut for "by name".** The default does not move. So the row plan's test pinning (A-2), the default flip (A-7), the hash moves (A-8) and the schema change (A-9) are not built.

| Slice | Repo | Risk | Src lines | Content |
|---|---|---|---|---|
| M-A | engine | R1 | ~60, tests ~350 | exports from `E:detection/__init__.py`; the literal sentry (A-1); the md cost record (A-4); the value-free canaries per model (A-5); dismissals keyed by model (A-6); md by name end to end (A-10 with the model named); a guard that the default is still sm |
| M-3 | CLI | R1 | ~60 | install hints name the refused model and its pinned wheel (A-11); docs: when to pick md; CHANGELOG. After REL-C |

**What the slices promise.** Corpus: M-A changes no engine baseline file and edits no existing expected value. M-3 changes no P0 scenario. Not promised: md results on text that is not English.

**Tests.** A-1, A-4, A-5, A-6, A-10 (model named) and A-11 of the row plan, with their mutations. New: MD-1: `DEFAULT_NER_MODEL == "en_core_web_sm"` and a scan that names no model records sm (mutation: flip the constant).

**Failure modes.** md named and not installed (refused before any row, one message). More location hits on organization names with md (measured in A-4, stated in the docs).

## 10. LANG-SIDECAR: moved to plan 1.1c

`docs/plans/2026-12-10-1-1c-evidence-sidecar.md`. What 1.1a keeps for it: the P0 scenarios `evidence_yaml`, `evidence_decoy` and `evidence_rerun_same_path`, and the writer order of 14.2 (S7 before CC2b, or after it; never together).

## 11. Fill

| Item | Today | Slice | Proof |
|---|---|---|---|
| 82-E3b: several rules per nested column | engine draft #684, reviewed; `E:feat/f07-e3b` is 351 commits behind main and conflicts in 13 files | 1 (port, R2), in REL-2 | the engine R3 baseline files do not change; the branch's own tests pass on the port; existing nested tests are not edited |
| INTL-IDS.1: nine check-digit schemes in `checksums.validate` | engine draft #671; conflicts in 3 files | 1 (merge of main, R1), in REL-2 | additive names only; existing checksum tests not edited |
| TARGET-DUP-REFUSE | main refuses at config validation (finding F5) | 0 | P0 scenario `two_tables_one_target_refused`; OQ-4 |
| Job-outcome notifications | built on the CLI (`src/decoy/cli/run/_notify.py`, `--notify` and `--notify-on`) | 0 | none; the roadmap line is stale |
| Chunked progress events | section 4 | in PG1 | PG-1 |
| `RouteSummary` and cap contract exports; a public subset guard; the subset signal in `decoy.mask()` and `decoy tokenize` | not placed by this plan | 0 here | they stay in the fill pool. The orchestrator gives one to a free builder with a one-page plan |

## 12. Established solutions

1.1a adds no mechanism that needs a new design. Each row follows the source its row plan cites: conditional writes and a pointer object for cloud delivery (cloud plan section 2; the three-valued result of a conditional write is the standard treatment of a lost response in an at-least-once store call), spaCy model packages (scan-ml-md plan section 3), the library record store (LIB plan). The scan comparison uses the engine's own comparator. The P0 checker follows the routing plan (16.1). The searches for the behavior version are in plan 1.1d.

## 13. Named output changes and changelog lines

Every change of 1.1a that a user can see. Ids are shared by the four plans; an id not listed here is in the plan named in the last row.

| Id | Change | Slice | Changelog line |
|---|---|---|---|
| N1 | a run with an S3 target runs; before, it was refused | CC2b | Added: `decoy run` writes S3 targets under a run prefix with a `CURRENT` pointer |
| N2 | a run with an S3 or GCS source runs | CC3 | Added: `decoy run` reads S3 and GCS sources |
| N3 | a run with a GCS target runs | CC5 | Added: GCS targets |
| N8 | the run card shows the first decline code per table; `--json` `native_route` gains `declines` | SR-C1 | Added: the run card names why a table did not run on native code |
| N9 | more runs carry a decline entry in `route_summary` | SR-E1 | Added: a decline code for each lane that was not taken |
| N10 | `decoy scan --save` writes a record and prints its id; `--json` gains `library` | L2 | Added: `decoy scan --save` keeps the scan in the project library |
| N11 | new `decoy init --save-scan`, new `decoy scan --compare` | S3a, S3b | Added |
| N13 | NER install hints name the model that was refused | M-3 | Changed: NER install hints name the model |
| N14 | several rules per nested column are accepted | 82-E3b | Added |
| N15 | at run start, `decoy run` removes scratch arenas left by dead processes; before, it only printed a note | CC4 | Changed: `decoy run` removes dead scratch arenas at start |
| N18 | `decoy validate preflight` fails on a pipeline whose `scan_baseline` is missing, corrupt or of an unsupported format; before, it passed | S3b | Changed: preflight checks the scan baseline |
| N4, N5 | resume | plan 1.1b | there |
| N12 | the sidecar | plan 1.1c | there |
| N6, N7, N16, N17 | the behavior version | plan 1.1d | there |

N15 and N18 change what an existing command does for input that is valid today. Both are in the release notes under "Changed". N18 is characterized on main by `preflight_with_baseline` before S3b starts.

## 14. Slices: size, order and shared files

### 14.1 Size

| Row | Slices | Ids |
|---|---|---|
| Shared proof | 1 | P0 |
| 64 CLI-CLOUD | 9 | EC3, EC4, REL-C, CC2a, CC2b, CC3, CC4, EC5, CC5 |
| 41 L5a-cli | 1 | PG1 |
| SEAM-REASONS | 2 | SR-E1, SR-C1 |
| 36 L2-cli | 1 | L2 |
| 29 SCAN-MULTI S3-cli | 2 | S3a, S3b |
| 32c SCAN-ML-MD | 2 | M-A, M-3 |
| Fill | 2 | 82-E3b, INTL-IDS.1 |
| Second release | 1 | REL-2 |
| **1.1a total** | **21** | 7 engine, 12 CLI, 2 releases with repin |
| Plans 1.1b, 1.1c, 1.1d | 6, 1, 2 | in those plans |
| **1.1 total** | **30** | |

1.1a is about 2,000 source lines: cloud about 1,025, the rest about 975. Public names added by 1.1a: CLI options `--save`, `--save-scan`, `--compare`, `--library` on scan and `--output-detail`; `RootKind.cloud_prefix`; two `--json` keys. A build well past a slice's stated size stops and explains.

### 14.2 Lanes and shared files

Three lanes. One writer per lane at a time. A file in the table below has one writer at a time across lanes and across the four plans.

| File | Writers of 1.1a, in order | Writers of the other plans |
|---|---|---|
| `src/decoy/cli/run/_execute.py` | PG1 (if it changes source), CC2b, CC3, CC4 | 1.1b: C1, C2a, C2b |
| `src/decoy/cli/run/_prepare.py`, `run/_context.py` | CC2b, CC3 | 1.1b: C2a |
| `src/decoy/cli/io/_delivery.py` (750 lines) | CC2a; new code goes in `io/delivery/` | 1.1b: C2b |
| `src/decoy/cli/io/_cloud.py` | CC5 only | none |
| `src/decoy/cli/run/_evidence.py`, `src/decoy/cli/evidence.py` | CC2b | 1.1c: S7. 1.1d: BV-C1 |
| `src/decoy/cli/run/_render.py` | SR-C1 | 1.1b: C2b |
| `src/decoy/cli/extras.py` | M-3, then CC2b, then CC3 | none |
| `src/decoy/cli/scan.py`, `src/decoy/cli/scanning/` | L2, S3b | 1.1d: BV-C1 |
| `src/decoy/cli/init.py`, `src/decoy/cli/project/_scan_scaffold.py` | S3a | 1.1d: BV-C1, before S3a |
| `tests/e2e/run_boundary/budgets.toml` | P0; later only tests-only PRs | the same |
| `CHANGELOG.md`, sentry registries | every slice; keep both sides on a merge | the same |
| `E:publication/` | EC3, EC4 | none |
| `E:connectors/object_store.py`, `E:pyproject.toml` | EC5 | none |
| `E:execution/_unified_slice*.py`, `E:execution/pipeline/_route_summary.py` | SR-E1 (the routing 1.x program also writes here: SR-E1 takes its turn in that program's writer order) | none |
| `E:detection/` | M-A | none |

The rule between plans: when a slice of another plan and a slice of 1.1a share a file, the one whose plan passed its gate first goes first, and the other starts from its merged head.

### 14.3 Order for three builders (1.1a alone)

| Step | Builder 1: run lane (CLI) | Builder 2: engine lane | Builder 3: scan lane and small slices |
|---|---|---|---|
| 1 | P0 | EC3 | M-A (engine) |
| 2 | PG1 | EC4 | L2 |
| 3 | free: a slice of 1.1b, 1.1c or 1.1d whose plan has passed | **REL-C** | S3a |
| 4 | CC2a | SR-E1 | S3b |
| 5 | CC2b (after the real S3 run) | EC5 | M-3 |
| 6 | CC3 | INTL-IDS.1 | free |
| 7 | CC4 | 82-E3b | free |
| 8 | free | **REL-2** | SR-C1 (after REL-2) |
| 9 | CC5 (after REL-2 and the manual GCS bucket check) | free | free |

The two releases:

| Release | Carries | Needed by | Owner |
|---|---|---|---|
| REL-C | EC3, EC4, M-A, and the engine slice of 1.1d if it has merged | CC2a, M-3 | the orchestrator cuts the engine release; builder 2 makes the CLI repin PR by the repin checklist |
| REL-2 | SR-E1, EC5, 82-E3b, INTL-IDS.1, and any other engine slice merged since REL-C | SR-C1, CC5; the 1.1 release itself | the same |

Both ride the daily train. One release and one repin are open at a time (ROADMAP rule 3). If REL-2 slips, only SR-C1 and CC5 wait.

The run lane of 1.1a is 7 slices (P0, PG1, CC2a, CC2b, CC3, CC4, CC5). The free steps are where the slices of the other three plans go, as each plan passes its gate. The resume slices need the run lane for 6 slices in a row; they go before CC2a or after CC4, not between cloud slices.

### 14.4 Budgets and test depth

These are the values P0 writes to `budgets.toml`.

| Slice | P0 budget | Full suite trigger |
|---|---|---|
| P0 | adds the corpus and the budget file | shared fixtures |
| PG1 | none, or field `progress_events` of `chunked_progress_events` | no |
| CC2a | none | no |
| CC2b | `s3_target_refused` | CLI dev dependency |
| CC3 | `s3_source_refused`, `gcs_source_refused` | no |
| CC4 | `scratch_dead_arena`: both fields | no |
| CC5 | `gcs_target_layout_refused` | no |
| SR-C1 | `route_decline_shown`; one added key in `native_route` elsewhere | `--json` schema |
| L2, S3a, M-3 | none | no |
| S3b | `preflight_with_baseline` | no |
| REL-C | none. Its slices have no named change that reaches a P0 record | version pin |
| REL-2 | none. SR-E1's new declines do not reach a P0 record until SR-C1 shows them; N14 and EC5 reach no P0 scenario | version pin |
| engine slices | no engine baseline file changes, except SR-E1 (`declines` and decline evidence only) | EC5 (dependency floor, CI job) |

The version tokens of section 2 keep a repin from moving a record by itself. A release range can also hold engine work of other programs, such as routing 1.x. A named change of another program rides into a repin budget only when a tests-only PR lists it by name in `budgets.toml`, with the plan and the change id that own it. Without that line, a diff it causes fails the repin.

Test depth for every slice: T0 per edit, T1 impact-selected per commit, T2 at the gate on the exact head with the named mutations. Builders do not run the full suite; the gate runs it when a trigger applies. Every builder brief points at the test runbook (`~/obsidian-vault/10_Projects/decoy/TEST-RUNBOOK.md`) and at the row plan section of its slice. Commit messages: Conventional Commits subject, no body unless it says why, last line `cam`.

## 15. Acceptance tests, red first: index

Each test is written before its slice's source change and fails on the merge base, except the cells this plan marks as characterization on main (every P0 scenario, MD-1). Those pass on main by design and are proven by their mutation.

| Row | Where the tests are defined | Added by this plan |
|---|---|---|
| Shared | section 2: the scenario list | P0-1 to P0-7 |
| 64 | cloud plan section 7 (AT-C01 to AT-C56); section 3 here | 64-B1 to 64-B5 |
| 41 | section 4 | PG-1, PG-2 |
| SEAM-REASONS | section 7 | SR-1 to SR-5 |
| 36, 29 | LIB plan L2 table; scan-multi plan T4 cells; section 8 here | S3a-1, S3a-2, S3b-1 to S3b-3 |
| 32c | scan-ml-md plan section 4; section 9 here | MD-1 |

No later contributor weakens one of these. A builder can add unit tests.

## 16. Reuse inventory

| Need | Reused | Where |
|---|---|---|
| Pointer compare-and-swap | `PointerStore.replace_if` | `E:publication/_current.py:61` |
| Object create-only and conditional put | `ObjectStore.put_new`, `put_if` | `E:connectors/object_store.py:43-45` |
| Delivery stage and decision | `DeliveryStage`, `StageDecision` | `E:publication/_stage.py:198`, `:88` |
| A scope that outlives `prepare` | the run's exit stack | `src/decoy/cli/run/_flow.py:220`, `:244` |
| Scratch sweep | `sweep_scratch` | `E:fileaccess/_reclaim.py:106` |
| Same-destination rule | `duplicate_target_groups` | `E:config/_targets.py:161` |
| Route and decline read-out | `route_summary` | `E:execution/pipeline/_route_summary.py:336` |
| Multi-table scan comparison | `diff_scan_documents` | `E:profiling/scan_diff.py:248` |
| Baseline statement in `.decoy` | `baseline("path", ...)` | `src/decoy/lang/_safety.py:55-60` |
| Saved-scan reader | `load_scan_set` | `src/decoy/cli/io/_scan_set.py:44` |
| Progress fan-out | `ProgressFanout` | `src/decoy/cli/run/_progress.py:24` |
| Engine boundary baseline | the R3 scenarios | `E:tests/unit/execution/_r3_scenarios.py:537` |

### 16.1 What is reused and what is new

The owner asked for code health. 1.1a is wiring of machinery that exists. Per row:

| Row | Reuses | New mechanism |
|---|---|---|
| 64 | the pointer protocol, the delivery stage, the object store, the layout gate, the delivery sink, the run's exit stack | one cloud stage and one object pointer behind the two existing protocols. No second delivery path |
| 41 | all of it | none |
| SEAM-REASONS | decline records, `route_summary`, the card renderer | none; a guard test and one `--json` key |
| 36, 29 | the library store and refs, `load_scan_set`, the engine comparator, the `baseline` statement, the init scaffold | none; a record builder and options |
| 32c | the model resolver, the per-model threshold, the wheel pins | none |

**The P0 checker shares the routing plan's design and adds no second one.** The routing plan defines the pattern in its sections 4.3 and 4.4: a per-slice budget, an allowlist that must stay inside it, a closed list of "never allowed" cases, a script with `--base` and `--slice` that fails on a diff with no entry and on an entry with no diff, and one comparator with `must_differ` and `may_differ`. P0 uses the same interface, the same exit rules and the same names.

The code cannot be shared, for two reasons of the repo boundary. First, the engine script is test tooling in the engine repo (`E:scripts/check_boundary_diff.py`, in work on the local branch `feat/routing-c0`, not on origin yet). It is not part of the `decoy-engine` wheel, and CLI tooling must not import a private engine module. Second, the projection differs: the engine compares result objects of `run_pipeline`; the CLI compares exit codes, stderr codes and file trees. So the CLI gets its own script of about 150 lines. If routing C0 lands a part that is generic over "two baseline files and an allowlist", the P0 builder copies that part unchanged and cites its engine commit in the file header.

## 17. Placement and choke points

| New file | Directory | CODEMAP row that puts it there | Sits beside |
|---|---|---|---|
| `tests/e2e/run_boundary/` (scenarios, records, `budgets.toml`, test) | `tests/e2e/` sub-folder | new e2e tests go in a named sub-folder | `tests/e2e/run_result/` |
| `scripts/dev/check_run_boundary.py` | `scripts/dev/` | "Developer environment scripts" | `scripts/dev/lock.sh` |
| the cloud placer and `CloudOutput` | `src/decoy/cli/io/delivery/` | "Source readers and target writers" | `src/decoy/cli/io/delivery/_placers.py` |
| the scan record builder and the new scan option modules | `src/decoy/cli/scanning/` | "`decoy scan` internals" | `src/decoy/cli/scanning/_detectors.py` |
| `E:publication/` cloud pointer and cloud stage modules (EC3, EC4; first caller CC2a, in this plan) | `E:publication/` | cloud plan section 9 | `E:publication/_current.py` |
| `docs/guides/cloud/README.md` | `docs/guides/<topic>/` | "Task-oriented user guides" | `docs/guides/telemetry/` |

Choke points (a rule that more than one site must follow):

| Rule | Enforced by construction at | Guard test | Mutation that must turn it red |
|---|---|---|---|
| The cloud pointer moves only by compare-and-swap, and its result has three values | `PointerStore.replace_if` | the outbound sentry `E:tests/sentry/test_outbound_clients.py` (cloud plan); 64-B5 | call `put_object` on the pointer key; treat `unknown` as "not applied" |
| Created objects are deleted only on a confirmed failure | one cleanup branch in `CloudDeliveryStage` | 64-B5, AT-C38 | delete on `unknown` |
| Two scan documents are compared only by the engine comparator | `diff_scan_documents` | S3b-3 | a table loop in `scanning/` |
| A saved scan is read only by `load_scan_set` | `src/decoy/cli/io/_scan_set.py` | G-ONE-SCAN-READER (exists) | `json.load` a record in `scanning/` |
| A slice cannot edit its own budget | `budgets.toml` and the checker | P0-5 | edit the budget in a PR that touches `src/` |

## 18. Failure modes: class table

Classes are the recurring-defect catalog. Each row names where 1.1a meets the class, the structure that closes it, the test and the mutation.

| # | Class | Where in 1.1a | Closing structure | Sentry or test | Mutation |
|---|---|---|---|---|---|
| 1 | Value-bearing output | cloud error text, decline entries, scan records | `ConnectorError.kind` with fixed text; `RouteDecline` has no value field; records hold the value-free core | AT-C10a, SR-3, L2-value-free | put a key name, a cell or `str(exc)` in the text |
| 2 | Cleanup missing on an exit path | cloud stage on a confirmed failure; the spool of a cloud source; dead scratch arenas | `delete_created` on the confirmed branch only; the arena on the run's exit stack; `sweep_scratch` | AT-C07, 64-B4, AT-C13b | skip the delete; close the arena in `prepare` |
| 3 | State that outlives its owner | a `CURRENT` after an uncertain commit; a baseline ref after prune | the three-valued pointer result and reconciliation; the ref keeps the record | 64-B5, AT-C19a, T4-baseline-ref | delete the run's objects on `unknown` |
| 4 | Route parity and silent fallback | md against sm; a lane with no decline code; a cloud source against a local copy | one model resolver; the SR-1 coverage guard; 64-B4 compares digests | MD-1, SR-1, 64-B4 | return `None` from a decline site |
| 5 | Referential integrity | N/A: no 1.1a slice changes how keys or relationships are masked or written; cloud tables are objects under one run prefix | none needed | the engine baseline stays unchanged (64-B2) | N/A: no key path is edited |
| 6 | Untrusted input | a `MANIFEST` object, a library record, a scan baseline file | `read_small(key, limit)`; the strict record reader; `load_scan_set` | AT-C12b, L2-load-envelope, T4-preflight-both | accept a record with an extra field |
| 7 | TOCTOU, check then use | the pointer read and swap; the baseline ref | `replace_if(expected, new)`; the library lock | AT-C16, T4-baseline-ref | read the pointer, then write with no precondition |
| 8 | Weak test or fixture | a fixture that never reaches the cloud stage or the md model; a scenario that passes on host credentials; a witness no output carries | reach witnesses on main in P0, CLI-internal where needed; hermetic runs; `needs_model`; the real S3 run and the manual GCS check | P0-1, P0-7; the `-rs` rule: a skipped scenario means not verified | delete the witness assertion |
| 9 | Refactor drift | delivery edits in CC2a; the spool move in CC3; a repin | no sameness claim from reading; the P0 budget per slice and per release | `check_run_boundary.py` on the exact head | change a local output digest in a cloud slice |
| 10 | Frozen contract | `--json`, reason codes, `RootKind`, CLI options, preflight's exit | every change is additive or named in section 13 | SR-5, AT-C47, `preflight_with_baseline`, the frozen-surface sentry | rename a field or dump a default |

## 19. Enumerations

### Exit paths

- Success: exit `EXIT_OK` (`src/decoy/cli/exit_codes.py:45`). New success: a cloud run.
- Usage refusal before any read: exit `EXIT_USAGE` (`src/decoy/cli/exit_codes.py:49`). New: `--compare` with no baseline; preflight on a bad baseline (N18).
- Runtime failure: exit `EXIT_RUNTIME` (`src/decoy/cli/exit_codes.py:66`). New: a cloud store error after the run started; an uncertain pointer commit, reported with the reconciliation outcome.
- Every new exception class maps through `exit_code_for` (`src/decoy/cli/exit_codes.py:208`). No slice adds an exit code.
- Ctrl-C and SIGKILL: on a cloud prefix, the next run reconciles the pointer first, then deletes or reports the objects of a run that is confirmed not committed. The next local run removes the dead scratch arena (N15).

### Routes

- Plain run: one `run_pipeline` call (`src/decoy/cli/run/_execute.py:362`).
- `--chunked`: the strict stream (`src/decoy/cli/run/_execute.py:326-336`). With a cloud source and a local target it runs (64-B4). With a cloud target it is refused (`src/decoy/cli/io/_cloud.py:97-110`).
- Cloud delivery: kind `cloud_prefix`; refuses `--chunked` and quarantine.
- Fixed folder (`--out-dir`) and `run --rows`: no 1.1a slice changes them.
- Engine lanes: 1.1a changes none. SR-E1 changes only their decline evidence.

### FK shapes

N/A for new behavior: no 1.1a slice changes FK masking, key maps or relationship checks. Two facts are recorded so a reviewer can check that claim.

- Cloud delivery writes each table as an object under one run prefix; a parent and a child become visible together, at the pointer swap.
- The P0 scenario `chunked_fk_parent_child` stays unchanged in every 1.1a slice.

### Fields

- New `--json` keys: `native_route.declines`; `library` on `decoy scan`.
- Config field with a new reader: `scan_baseline` (`E:config/_pipeline.py:173`), read by `scan --compare` and by preflight. The run's reader of `on_drift` does not change.
- New `RootKind` member: `cloud_prefix`.
- No new config field and no new manifest field in 1.1a.

### Output surfaces

- The run card and `--json`: N8.
- stderr: cloud warnings by code; the scratch note of N15.
- The scratch root: dead arenas are removed at run start.
- The bucket: objects under `<dir>/<pipeline>/runs/<run_id>/`, `MANIFEST`, and `CURRENT`.
- The library: one `scan-set` record per saved scan; scratch for `--output-detail`.
- Notifications and telemetry: no new field. A slice that adds one stops and reports.

## 20. Frozen contracts touched

All additive, except the two "Changed" lines of section 13 (N15, N18).

| Contract | Change | Slice | Proof |
|---|---|---|---|
| Reason registry | `route` codes for the SR-E1 gaps | SR-E1 | registry snapshot tests |
| `decoy run --json` | `native_route.declines` | SR-C1 | SR-5; the `--json` schema snapshot |
| `decoy scan --json` | `library` | L2 | T2-parquet-compat |
| CLI options | `--save-scan`, `--compare`, `--save`, `--library` on scan, `--output-detail` | L2, S3a, S3b | the command-tree snapshot |
| `decoy validate preflight` exit | fails on a bad baseline | S3b | `preflight_with_baseline`, T4-preflight-both |
| `RootKind` | member `cloud_prefix` | CC2a | AT-C47 |
| `scan-set/v1` record | none; the envelope is the library's | L2 | L2-load-envelope |
| Engine public names | `ObjectPointerStore`, `CloudDeliveryStage`, the four NER exports | EC3, EC4, M-A | the public-API snapshot; experimental tier until the release that wires them |

## 21. Owner questions

Nothing is locked until the release is called. The plan is written for the recommended answers.

- **OQ-1. A cloud run cannot resume in 1.1.** Plan 1.1b refuses resume for any cloud source or target. Options: (a) accept, say it in the release notes and the two guides, and add row RESUME-CLOUD to the 1.x pool; (b) hold 1.1 until both combine. **Recommended: (a).**
- **OQ-3. Close row 41.** The wiring is merged (CLI #216). **Recommended: close it after PG1.**
- **OQ-4. TARGET-DUP-REFUSE.** Main refuses already, and did before 1.0. **Recommended: close the item with the P0 scenario; no warn slice, no move to 1.0.**
- **OQ-7. Row 29 after the init decision of 2026-11-23.** **Recommended: do not build `--emit-config`; build `decoy init --save-scan` (off by default) and `decoy scan --compare`.**
- **OQ-8. Does `decoy scan` save a record by default (row 36)?** The passed plan says yes, with `--no-save`. Options: (a) save by default; (b) opt in with `--save`. **Recommended: (b).** A minor must not change what a valid command writes. This plan is written for (b).
- **OQ-9. If 1.1 does not fit.** **Recommended cut order:** SEAM-REASONS (2), then row 29 (2), then the GCS tail EC5 and CC5 (2), then 82-E3b (1). Row 64 up to CC4 stays. Plans 1.1b, 1.1c and 1.1d each ship when they pass; none holds 1.1a.
- **OQ-10. GCS and GCP. Decided, owner 2026-12-10.** "GCP is allowed for development but not for running tests." The one real GCS bucket run is allowed. EC5 and CC5 stay in 1.1, GCS targets ship, and the GCS source read of CC3 can use the same bucket check. The test suites themselves (T1, full suites, CI) never run on GCP; only the one recorded manual development check uses the bucket. It uses the `decoy-test-ops` service account, keeps the bucket small, and deletes the bucket after.
- **OQ-12. N18.** Preflight starts to fail on a bad baseline. A pipeline that names a baseline it does not have passes preflight today. **Recommended: accept the change, named in the release notes.** The other option is a warning in 1.1 and a failure later.

OQ-2 and OQ-11 are in plan 1.1b. OQ-5 and OQ-6 are in plan 1.1d.

## 22. Pre-mortem

It is March 2027 and 1.1a went wrong. The likely stories, and what this plan does about each:

1. **A cloud run lost the answer of its pointer write, cleaned up, and readers of `CURRENT` found no objects.** Guard: I-C1 (b), I-C2, test 64-B5 and its mutation.
2. **A chunked run with a cloud source failed half way with "file not found".** The spool was closed before the engine read it. Guard: I-C3 and 64-B4.
3. **A cloud slice changed local output.** Guard: budget "none" on P0 for CC2a, checked by script on the exact head.
4. **A repin moved output and nobody owned the diff.** Guard: the version tokens, the release budgets of 14.4 and the explicit-listing rule.
5. **`scan --compare` and `scan diff` disagreed on the same two scans.** Guard: one comparator, S3b-2 and S3b-3.
6. **Preflight broke a pipeline in CI after the upgrade.** Guard: N18 is named, characterized on main, and an owner question.
7. **A reviewer found a job whose output a slice changes.** That job joins P0 on main in a tests-only PR. Then the slice leaves it unchanged, or the budget is edited by a reviewed change to this plan, or the slice stops.

## 23. Not verified

- No test, build or CI run was made for this plan. Every "today on main" line comes from `git show` and `git grep` at the two bases, or from the file and line a reviewer cited.
- Whether `chunked_progress_events` passes on main today (section 4).
- Which engine test seam shows the units of an FK split. The P0 builder names it in the scenario.
- The exact three-valued result type of `replace_if` on main. EC3's brief reads `E:publication/_current.py` and the cloud plan's AT-C26 first.
- That `_flow.py`'s exit stack is still open for the full `run_pipeline` call on the chunked path. 64-B4 tests it.
- The number of SR-E1 gap cells. The slice measures it first.
- The routing plan's checker is not on origin. Its design was read from the routing plan, not from code.
- The conflict counts of #684 and #671 are from `git merge-tree` on 2026-12-10 and grow as main moves.
- The row plans were read for their slice tables, guarantees and test ids, not line by line.
- The test runbook and the recurring-defect catalog were not re-read. The class table uses the ten classes that `plan-lint` checks.
- The roadmap branch `docs/roadmap-1x-sections` is in review. Findings F1, F2, F5 and the fill table correct it; the orchestrator applies them there.
