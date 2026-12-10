Status: plan

# Decoy 1.1a: run in production pipelines, the core lanes

Rules consulted: dev-rules `README.md`, `00-universal.md`, `risk-and-exceptions.md`, `development-loop.md` (PLAN, Proportion, REMEDIATE round cap), `testing.md` (Test depth), `architecture.md`, `cross-cutting-concerns.md`, `proportionality.md`, `reuse-first.md`, `scope-discipline.md`, `api-and-compatibility.md`, `release-and-rollback.md`; CLI `CODEMAP.md` ("Where Things Go").

Owner: Cam. Author: planner (Architect role). Date: 2026-12-10. Revision 4 (after Codex round 1 on this sub-plan, NO-GO on `9b156f5d3`). Bases: CLI `origin/main` `c893f958`, engine `origin/main` `696a0b5c0` (0.28.14, the version the CLI pins in `pyproject.toml:164`).

Roadmap source: CLI branch `origin/docs/roadmap-1x-sections` (in review), `docs/roadmap/releases-1x/section-1.md` and `docs/roadmap/groups/*.md`.

Anchors: a path that starts with `src/decoy/` or `tests/` is in the CLI repo. `E:` is the engine repo, and an `E:` path with no folder prefix is under `src/decoy_engine/`. Line numbers are at the two bases above.

Risk: every slice is R1 or R2. No slice is R3.

## 0. The program, and what revision 4 changed

The 1.1 program is five documents. Each plan is reviewed alone.

| Plan | File | Rows | Slices |
|---|---|---|---|
| 1.1a (this file) | `docs/plans/2026-12-10-1-1-production-pipelines.md` | shared proof P0; 41 L5a-cli; SEAM-REASONS; 36 and 29 scan rows; 32c; fill; one release | 13 |
| 1.1b | `docs/plans/2026-12-10-1-1b-resume.md` | 85 F23 resume | 5 |
| 1.1c | `docs/plans/2026-12-10-1-1c-evidence-sidecar.md` | LANG-SIDECAR | 2 |
| 1.1d | `docs/plans/2026-12-10-1-1d-behavior-version.md` | BEHAVIOR-VERSION | 2 |
| stub 1.1e | `docs/plans/stubs/1-1e-cloud-pipelines.md` | 64 CLI-CLOUD | not planned |

**The cloud lane left 1.1a.** Three review rounds each found new blocking defects in it. The rule applied: a cloud-specific slice stays only if a `## 1.0` roadmap row needs it to close. None does: row 64 is in the "Later (1.x)" table of `docs/roadmap/groups/connect.md`. So EC3, EC4, REL-C, CC2a, CC2b, CC3, CC4, EC5 and CC5, their invariants, tests, named changes and the owner's GCP decision are in the stub, with the findings a full cloud plan must answer.

Codex round 1 findings on this file, each mapped:

| Finding | Closed by |
|---|---|
| V1: cloud recovery has two outcomes | moved to stub 1.1e, finding 1 |
| V1: cloud evidence against `build_manifest` | moved to stub 1.1e, finding 2 |
| V1: CC3 refuses a valid chunked cloud CSV | moved to stub 1.1e, finding 3 |
| V1: the cloud `MANIFEST` table-name format | moved to stub 1.1e, finding 4 |
| V1: S3b can put first-row values in the compare report | 8.2: `--save` and `--compare` take local file sources only, where the engine's header check runs. Tests SC-1, SC-2 |
| V1, DESIGN: S3b reports clean drift against a replaced baseline | 8.3: S3a writes `sha256`; S3b and preflight read the baseline only through the engine's `bind_baseline`, extended for a library envelope (engine slice SB-E1). Test SC-3 |
| V1: S3a can lose a live pipeline's baseline at prune | 8.4: one ref per destination and record, added before publication and never replaced; the old one is removed only after the new pipeline file is published. Tests SA-3, SA-4 |
| V1: the strict-drift exit code | 8.5: clean 0, drift under `--strict` 4, unusable invocation 1, as `scan diff --strict` returns today. Test SC-4 |
| V2-LOG items | section 22 |

Proof style, as in the routing 1.x plan (`E:docs/plans/2026-12-10-routing-1x.md` section 0):

1. No sameness claim from reading code. A slice that must keep output the same names a boundary test that runs on main first.
2. Three kinds of statement per slice: invariants (each with a structure and a test), the corpus with a diff budget, and a "not promised" line.
3. Each output change has a name (section 13).
4. A fixture proves its path on main (a reach witness) before the behavior slice starts.

Text in this plan about what code does today is planning input. The corpus and the witnesses are the gate.

## 1. Summary

1.1a shows why a table did not run on native code, saves scans and compares a scan with a pinned baseline, adds the larger NER model by name, and lands two built engine branches. It also builds the shared boundary corpus that the other plans use.

Findings from main that change the roadmap text:

| Id | Finding | Effect |
|---|---|---|
| F1 | Row 41 is merged. CLI #216 wired the engine `ProgressSink` into `decoy run` (`src/decoy/cli/run/_progress.py:24`, `src/decoy/cli/run/_flow.py:216`) | one small check slice (PG1) |
| F5 | TARGET-DUP-REFUSE: main already refuses two tables that write to one destination, at config validation, with `config.target_shared_destination` (`E:config/_pipeline.py:510-527`, `E:config/_targets.py:141`) | no data loss on main; no slice (OQ-4) |
| F6 | SEAM-REASONS: most of it shipped in 1.0 row ROUTE-LABEL-TRUTH. Admission returns a typed decline (`E:execution/_unified_slice_admission.py:241`) and `RouteSummary.declines` carries the first decline per table (`E:execution/pipeline/_route_summary.py:94`) | a coverage guard plus a CLI display slice |
| F7 | Row 29: `decoy init` already scans many sources and writes the starter pipeline (`src/decoy/cli/init.py:10`), and `decoy scan diff OLD NEW` exists (`src/decoy/cli/scan.py:556`) | `--emit-config` is not built; row 29 is a baseline and `--compare` (OQ-7) |
| F8 | Row 32c: the engine plan was written for "md becomes the default". The row is now "md by name" | 2 slices; no hash or schema change |
| F10 | The engine already binds a baseline by digest: `bind_baseline` hashes the exact bytes and checks `scan_baseline.sha256` before any parse (`E:profiling/bound_baseline.py:92`) | S3b reuses it; no CLI-side check |

## 2. The shared proof: the run boundary corpus (slice P0)

P0 is a tests-only slice on CLI main. It is the first slice of the release. The other plans use it too.

**What it records.** Each scenario runs a command through the CLI entry on a small fixture, with a fixed run identity (a fixed invocation id and clock, so the run folder name is the same on every recording). It records only what a user sees:

- the exit code;
- the `--json` result document. Times, absolute paths, `engine_version`, `cli_version` and `result.producer.registry_version` are replaced by fixed tokens, so a repin or a new reason code does not move a record (`E:run_result/_build.py:262`);
- the warning and error codes on stderr, in order, and for scenarios that name it the human-mode stderr text;
- the tree under `out/` (or the fixed folder): each data file's relative path and SHA-256. The `LATEST` pointer file is left out of the hashed tree and recorded apart, as "this run" or "unchanged";
- with `--evidence-out`: first the manifest's own `manifest_hash` is verified as written. Then a normalized projection is recorded: the keys, the input and output digests, and every hash that does not cover a run id, a time or a producer version (`src/decoy/cli/evidence.py:389`);
- field `progress_events`, for scenarios that name it: the ordered list of (event kind, phase, table), with no times.

Scenarios that are CLI-internal tests, exempt by name from the "through the CLI entry" rule because no CLI output carries the fact today: `narrowed_stream_one_of_three`, `narrowed_stream_fk_child_only` (plan 1.1b), and the witnesses of `chunked_fk_parent_child` and `route_decline_shown`.

**Hermetic runs.** Every scenario runs with the network closed and a clean environment: no `AWS_*` or `GOOGLE_*` variable, an empty home config folder, and an isolated scratch root.

**Scenarios (names are fixed; the builder can add more).**

| Scenario | Witness on main |
|---|---|
| `plain_one_table`, `plain_three_tables` | route label not `chunked stream`; every table in `out/` |
| `plain_three_tables_one_fails` (a bad row in table 2) | exit `EXIT_RUNTIME`; no file delivered; no extra entry in the tree |
| `chunked_three_tables` | the stream route in `route_summary`; three files |
| `chunked_fk_parent_child` | the record is made through the CLI entry. The witness (each table is its own unit of an FK split) is asserted in a CLI-internal test through the engine's existing test seam, because the public `RouteSummary` has no per-table unit list (`E:execution/pipeline/_route_summary.py:72-104`) |
| `chunked_one_table_fails` (a bad row in table 2 of 3) | exit `EXIT_RUNTIME`; no file delivered; `LATEST` unchanged |
| `chunked_explain_plan` | `--chunked --explain-plan` runs and prints the route report (for plan 1.1b) |
| `fixed_out_dir` | `RootKind.fixed_folder` (`src/decoy/cli/io/_delivery.py:131`) |
| `evidence_yaml`, `evidence_decoy` | manifest written; `pipeline_fingerprint` present (`src/decoy/cli/evidence.py:114-115`) |
| `s3_target_refused`, `s3_source_refused` | the run-time refusal of `check_cloud_endpoints_supported` (`src/decoy/cli/extras.py:141`); nothing written. No slice of the four plans changes them |
| `two_tables_one_target_refused` | exit `EXIT_USAGE` with `config.target_shared_destination`; nothing written |
| `chunked_progress_events` | `progress_events` has one `mask` phase start and finish per table |
| `route_decline_shown` (one `shuffle` column) | the record is the card and `--json` as they are on main, with no decline code: the CLI result drops per-table declines today (`E:run_result/_build.py:91`). The witness, that the engine's `route_summary` has a registered decline for the table, is a CLI-internal assertion |
| `compile_output_no_key` | the bytes of `decoy validate compile ... --output` for a mask config and for a generate config with no `behavior_version`, version fields tokenized (for plan 1.1d) |
| `preflight_with_baseline` | `decoy validate preflight` on a pipeline whose `scan_baseline` names a missing file: the exit code and codes as they are on main |
| `scan_diff_strict_drift` | `decoy scan diff OLD NEW --strict` with a new high-PII column: exit `EXIT_FINDINGS` (4) |
| `narrowed_stream_one_of_three`, `narrowed_stream_fk_child_only` | plan 1.1b, section 3 |

**Rules.**

- A scenario is added on main, in a tests-only PR. A behavior slice never adds, edits or deletes a scenario.
- Each slice has a diff budget: the scenarios and fields it can change. The budgets are machine-readable, in `tests/e2e/run_boundary/budgets.toml`, one table per slice id. P0 lands the file with the values of 14.4. The budget of a slice of another plan is added by a tests-only PR when that plan passes its gate. A PR that touches `src/` and also edits `budgets.toml` fails the checker, so a slice cannot edit its own budget.
- `scripts/dev/check_run_boundary.py --base <merge base> --slice <id>` lists each scenario and field that differs. It fails on a diff outside the budget, on a budget entry with no diff, and on any "never allowed" case. The builder runs it. The gate runs it on the exact head.
- Never allowed, in any slice: a changed output file digest on a scenario outside the budget; a deleted scenario; a new scenario in a PR that touches `src/`.
- A scenario that cannot show its witness on main is not merged. The builder reports it.

**Engine slices** use the engine boundary baseline that exists (33 success scenarios and 21 failure traces, `E:tests/unit/execution/_r3_scenarios.py:537`, `:982`, as the routing plan records). Budget "none" for an engine slice means its PR does not change a baseline file. When the routing plan's C0 is merged, engine slices use its checker.

**P0 tests.** P0-1: every scenario above has a record and a witness assertion that passes on main. P0-2: the checker fails on a seeded diff (mutation: change one digest by hand). P0-3: the checker fails when a scenario file is deleted. P0-4: two runs of the recorder on one Linux node give identical files, including the tree entries. P0-5: the checker fails when a PR that touches `src/` edits `budgets.toml`. P0-6: a record made with a different engine version string and a different registry version is identical. P0-7: a manifest whose `manifest_hash` does not verify fails the recorder.

## 3. Row 64 CLI-CLOUD: moved to stub 1.1e

`docs/plans/stubs/1-1e-cloud-pipelines.md`. 1.1a changes no cloud behavior. The P0 scenarios `s3_target_refused` and `s3_source_refused` hold that.

## 4. Row 41 L5a-cli: progress in `decoy run`

**Goal.** A user sees which table and phase is running.

**Today on main.** Built. `ProgressFanout` is the one sink the engine gets (`src/decoy/cli/run/_progress.py:24`). The display, the result collector and the trace recorder are consumers (`src/decoy/cli/run/_flow.py:216-231`). `tests/e2e/run_progress/test_run_progress_events.py` exists. The engine reports a `mask` phase for each chunked table (`E:execution/chunked/_progress.py:16`).

One open point. The comment at `src/decoy/cli/run/_flow.py:226-228` says `--chunked` takes no sink. Since `--chunked` became the strict stream inside `run_pipeline`, that comment can be stale.

**Slice PG1 (CLI, R1, ~40 lines, mostly tests).** If the P0 witness `chunked_progress_events` passes on main: fix the comment, mark row 41 closed in the roadmap, no source change. If it fails on main: P0 records the scenario without the witness and PG1 binds the fan-out for the stream call, with budget "`chunked_progress_events`: field `progress_events` only".

**Tests.** PG-1: a `--chunked` run of three tables gives the display consumer three `mask` phase starts and three finishes, in table order (mutation: bind no sink for the stream call). PG-2: a consumer that raises does not change the exit code or the outputs (exists; rerun).

**Failure modes.** A consumer raises (counted in `faults`, skipped). A stream that ends early leaves its phase open; the run scope closes it as an error.

## 5. Row 85 F23 resume: plan 1.1b

`docs/plans/2026-12-10-1-1b-resume.md`. What 1.1a keeps for it: the P0 scenarios `plain_three_tables_one_fails`, `chunked_one_table_fails`, `chunked_explain_plan` and the two narrowed-stream witnesses, and the writer order of 14.2.

## 6. BEHAVIOR-VERSION: plan 1.1d

`docs/plans/2026-12-10-1-1d-behavior-version.md`. What 1.1a keeps for it: the P0 scenario `compile_output_no_key`, and a place in the release.

## 7. SEAM-REASONS: every decline has a code the user can see

**Goal.** When a table does not run on native code, the run says why, with a registered code.

**Today on main.** Shipped in 1.0: `cheap_admission` returns a `RouteDeclineRecord` for each failed check (`E:execution/_unified_slice_admission.py:226-241`); `RouteDecline` (`E:execution/pipeline/_route_summary.py:59`) and `RouteSummary.declines` (`:94`) hold the first decline per routed table, read out by `route_summary` (`:336`). Open: `None` is still returned when the lane was not on offer, and no test proves that every table with no compiled kernel has a decline. The CLI result drops per-table declines (`E:run_result/_build.py:91`). The run card shows the route label (`src/decoy/cli/run/_render.py:238`) and `--json` has `native_route` with `applicable`, `state` and `label` (`:190-194`), with no decline code.

**Guarantee.** For every mask table of a run: either a compiled kernel ran for it, or `route_summary` names a registered `route` decline code for it. The run card and `--json` show the first code per table.

Non-goals: SEAM-EXPLAIN; a list of every decline; a move of the two `--native` shape rules (`src/decoy/_native_gate.py:156`) into the engine.

| Slice | Repo | Risk | Src lines | Content |
|---|---|---|---|---|
| SR-E1 | engine | R2 | ~120 | a coverage guard over the boundary scenarios, then the codes for the gaps it finds |
| SR-C1 | CLI | R1 | ~80 | the card line and the additive `native_route.declines` list in `--json`, read from the engine's `route_summary`; after REL-A |

SR-E1 starts with the guard as a list of red cells on main. If the list has more than 10 cells, the slice stops and reports, and the row is re-sized.

**What the slices promise.** Corpus: SR-E1 can change only the `declines` field and decline evidence blocks of engine scenarios; no table row, schema, warning or exception. SR-C1 can change `route_decline_shown` (the card line and one `--json` key) and the `native_route` object of other P0 scenarios, by one added key. Named changes N8 and N9.

**Tests.** SR-1: for each engine success scenario and each mask table, compiled evidence or a registered code (mutation: return `None` from one decline site). SR-2: every code in a `declines` entry is found by `reasons.find("route", code)`. SR-3: no decline entry carries a value, an expression or exception text (canary column). SR-4 (CLI): the card line and the `--json` key for `route_decline_shown`; a run with no decline has an empty list. SR-5 (CLI): the `--json` schema snapshot gains one optional key.

**Failure modes.** A new lane adds a decline site with no code (SR-1 goes red). A decline text built from a column value (SR-3).

**Depends on.** Nothing. If 1.1 does not fit, this row moves out first (OQ-9).

## 8. Rows 36 and 29: scan records, a pinned baseline and `--compare`

**Goal.** A scan is saved as a record in the project library. A later scan can be compared with the baseline the pipeline pins, so a pipeline can flag a column that became sensitive.

**Row plans.** Row 36: slice L2-cli of `docs/plans/2026-11-05-local-record-library.md` (`plan/local-record-library`). Row 29: slices S3a-cli and S3b-cli of `E:docs/plans/2026-11-05-scan-multi-fk-discovery.md` (`E:plan/scan-multi`). Both passed on 2026-11-06. Both name files that moved: `scan.py` was 1,442 lines and is now 761, with the internals in `src/decoy/cli/scanning/`. Where this section and a row plan differ, this section wins.

### 8.1 Today on main

- `load_scan_set` is the one CLI reader of a saved scan (`src/decoy/cli/io/_scan_set.py:44`). The library store, its refs and prune exist (`src/decoy/cli/library/_refs.py:82`, `:190`).
- Comparison: the engine's public `diff_scan_documents` matches tables and owns set-level drift (`E:profiling/scan_diff.py:248`). The CLI has a single-table `diff_scan_sets` behind `decoy scan diff` (`src/decoy/cli/scanning/_diff.py:55`), and the library has a per-table loop (`src/decoy/cli/library/_diff.py:39`). `decoy scan diff --strict` exits `EXIT_FINDINGS`, 4, on drift (`src/decoy/cli/scan.py:646`, `src/decoy/cli/exit_codes.py:74`).
- The `scan_baseline` block has `path`, `schema`, `on_drift` and `sha256`; `on_drift: fail` needs `sha256` (`E:config/_scan_baseline.py:30-55`). The `.decoy` language writes the block with `baseline("path", ...)` (`src/decoy/lang/_safety.py:55-60`).
- `bind_baseline(raw, block)` hashes the bytes, checks them against `block.sha256`, then parses a bare `scan-set/v1` core (`E:profiling/bound_baseline.py:92`). It does not read a library envelope.
- `decoy run` reads the block in one place: when `on_drift` is set, it warns `DRIFT_NOT_CHECKED` (`src/decoy/cli/run/_pre_scan.py:170-175`).
- The engine's check for a header row that looks like data runs only for a source of `type: file` (`E:profiling/scan_set.py:358`); the saved core copies field names as they are (`:488`).

### 8.2 Local file sources only, for `--save` and `--compare`

`decoy scan --save`, `decoy init --save-scan` and `decoy scan --compare` accept a scan only when every source is a local file. With any other source they refuse before a read, with exit `EXIT_USAGE` and a fixed message. A plain `decoy scan` with no `--save` is unchanged.

Why: only for a local file does the engine check that a header row looks like data. Without that check, a headerless first row becomes field names, and the names go into the record and the compare report. The refusal is lifted by the cloud plan (stub 1.1e, finding 5), not here.

### 8.3 The baseline is pinned by digest, and read by one function

- S3a writes `path` and `sha256` into the pipeline, where `sha256` is the digest of the exact bytes of the saved record file. It writes no `on_drift`.
- Engine slice SB-E1 extends `bind_baseline`: after the digest check on the exact bytes, when the document is a library envelope it decodes the envelope with the engine's record codec, checks the record kind and that the record id equals the id the envelope declares, and returns the verified payload. A bare `scan-set/v1` file works as today. The caller passes the bytes once; nothing opens the file again.
- S3b and preflight read the baseline only through `bind_baseline`. They do not call `load_scan_set` for it. A baseline block with no `sha256` is refused by `--compare` with exit `EXIT_USAGE`: a compare against a file anyone can replace proves nothing.
- The comparison is the engine's `diff_scan_documents` on the verified payload. The CLI adds no comparison loop; it keeps only the display projection.

### 8.4 Baseline refs: additive, one per destination and record

The row plan's ref name drops the extension, lowercases and folds punctuation, so `Claims.yaml` and `Claims.decoy` share one ref, and a second save can free the first pipeline's record for prune. The rule here:

- Ref name: `<slug>-<8 hex>/<record id>`. The 8 hex digits are from the SHA-256 of the pipeline file's exact project-relative path: case kept, extension kept. The slug is for people; the digest and the record id make the name unique.
- Order in `decoy init --save-scan`: save the record; add the new ref (`set_ref` on a name that does not exist); publish the pipeline file by atomic replace; only then remove the refs of the same destination that name an earlier record (`remove_refs`).
- A failure before publication leaves the old pipeline file and its ref as they were. The new ref then points at a record no pipeline names; prune removes that ref's record when the user removes the ref, and `decoy library` lists it.
- A ref is never replaced in place.

### 8.5 Exit codes of `decoy scan --compare`

| Outcome | Exit |
|---|---|
| The scan ran; no drift, or drift without `--strict` | `EXIT_OK` (0) |
| The scan ran; drift, with `--strict` | `EXIT_FINDINGS` (4), as `decoy scan diff --strict` returns today |
| The invocation cannot run: no baseline, no `sha256`, a source that is not a local file, a baseline that does not bind | `EXIT_USAGE` (1) |

### 8.6 Slices

| Slice | Row | Repo | Risk | Src lines | Content |
|---|---|---|---|---|---|
| L2 | 36 | CLI | R2 | ~250 | as LIB L2-cli, re-anchored: the record builder goes in `src/decoy/cli/scanning/`; the envelope branch in `load_scan_set`; `--save` (OQ-8), `--library`, `scan diff --latest`, `--output-detail`; the rule of 8.2 |
| S3a | 29 | CLI | R2 | ~170 | `decoy init --save-scan`: 8.3 first bullet and 8.4. Off by default |
| SB-E1 | 29 | engine | R2 | ~80 | `bind_baseline` reads a library envelope (8.3); in REL-A |
| S3b | 29 | CLI | R2 | ~180 | `decoy scan --config PIPELINE --compare` (8.3, 8.5) and the preflight check (N18); after REL-A. Its end-to-end tests start from a pipeline that S3a wrote |

Options stay out of `scan.py`. It has 25 options and only wires them. Each new option is declared in a module of `src/decoy/cli/scanning/`, as `--detectors` and `--ner-model` are (`src/decoy/cli/scanning/_detectors.py:25-38`). `scan.py` must not grow.

**What the slices promise.** Corpus: L2 and S3a change no P0 scenario. S3b changes `preflight_with_baseline` only (N18) and leaves `scan_diff_strict_drift` unchanged. S3a leaves the run warning rule as it is. A scan's own output is pinned by the existing scan tests, which the slices do not edit; L2 adds exactly one `--json` key, `library`. Not promised: that a record id is the same on two machines; comparison of a scan that has a source other than a local file.

### 8.7 Tests

L2: the LIB plan's L2-saved, L2-no-save, L2-save-failed, L2-value-free, L2-load-envelope, L2-detail-scratch, L2-detail-refused, L2-same-instant, with their mutations. With the OQ-8 answer (b), L2-saved runs with `--save` and L2-no-save is the default case. S3b: the row plan's T4-compare-both and T4-preflight-both, with the exits of 8.5. Added here:

| Test | Asserts | Mutation |
|---|---|---|
| SC-1 | a headerless local CSV whose first row holds canary values, scanned with `--save` and compared with `--compare`: no canary in stdout, `--json`, stderr, the saved record or the compare report | take field names from the first row with no check |
| SC-2 | `--save`, `--save-scan` and `--compare` with one source that is not a local file refuse with `EXIT_USAGE` before any read; a plain `decoy scan` of the same sources is unchanged | check only the first source |
| SC-3 | replace the baseline file with a valid scan of today's data, as a bare file and as an envelope: `--compare` and preflight refuse, with the engine's binding error; neither reports "no drift" | load with `load_scan_set` and compare |
| SC-4 | the three outcomes of 8.5, with a drift fixture that adds a high-PII column: 0 without `--strict`, 4 with it, 1 for each unusable invocation | return 1 on drift |
| SC-5 | a table added since the baseline, and a scan with no table in common, are reported as `diff_scan_documents` reports them; a sentry finds no field-by-field comparison of two scan documents under `src/decoy/cli/scanning/` outside `_diff.py` | loop over common tables in the CLI |
| SA-1 | without `--save-scan`, `decoy init` writes nothing under `.decoy/library/` and no baseline | save always |
| SA-2 | the written pipeline has `path` and `sha256` and no `on_drift`; `decoy run` on it gives no `DRIFT_NOT_CHECKED` warning; the `.decoy` form round-trips | write `on_drift: warn` |
| SA-3 | `Claims.yaml` and `Claims.decoy` in one folder, each with `--save-scan`: two refs; after prune past the grace period both records exist and both pipelines pass preflight | fold the name as the row plan does |
| SA-4 | a second `--save-scan` to an existing pipeline whose file replace fails: the old pipeline file is unchanged, its ref exists, and after prune it passes preflight | move the ref before publishing |
| SB-1 (engine) | `bind_baseline` on an envelope: a good one returns the payload; changed bytes, a wrong kind and an id that does not match are each refused before the payload is used; a bare file behaves as on main (existing tests, not edited) | decode before the digest check |

**Failure modes.** A save fails on a read-only root (warn, keep the exit code). A record written by a newer CLI (`RecordNeedsNewer`). A value in a saved record (L2-value-free, SC-1). A baseline replaced on disk (SC-3). Two pipelines with names that fold alike (SA-3).

**Depends on.** L2, then S3a; SB-E1 in the engine at any time; S3b after REL-A and S3a. If plan 1.1d is approved, its CLI slice BV-C1 also needs REL-A and edits `init.py`; it goes after S3a.

## 9. Row 32c SCAN-ML-MD: the larger NER model by name

**Goal.** A user who wants better recall on notes columns names `en_core_web_md`. Every scan that names no model gives the result it gives today.

**Row plan.** `E:docs/plans/2026-11-17-scan-ml-md.md` on `E:plan/scan-ml-md`, written for "md becomes the default". M-1, M-2a1 and M-2a2 are merged: a threshold per model (`E:detection/_ner_rate.py:70`), the md wheel pin (`E:detection/ner.py:64`), one resolver, one not-installed message. The default is `en_core_web_sm` (`E:detection/ner.py:47`). The CLI has `--ner-model` (`src/decoy/cli/scanning/_detectors.py:34-38`).

**Re-cut for "by name".** The default does not move. So the row plan's test pinning (A-2), the default flip (A-7), the hash moves (A-8) and the schema change (A-9) are not built.

| Slice | Repo | Risk | Src lines | Content |
|---|---|---|---|---|
| M-A | engine | R1 | ~60, tests ~350 | exports from `E:detection/__init__.py`; the literal sentry (A-1); the md cost record (A-4); the value-free canaries per model (A-5); dismissals keyed by model (A-6); md by name end to end (A-10 with the model named); a guard that the default is still sm |
| M-3 | CLI | R1 | ~60 | install hints name the refused model and its pinned wheel (A-11); docs: when to pick md; CHANGELOG. After REL-A |

**What the slices promise.** Corpus: M-A changes no engine baseline file and edits no existing expected value. M-3 changes no P0 scenario. Not promised: md results on text that is not English.

**Tests.** A-1, A-4, A-5, A-6, A-10 (model named) and A-11 of the row plan, with their mutations. New: MD-1: `DEFAULT_NER_MODEL == "en_core_web_sm"` and a scan that names no model records sm (mutation: flip the constant).

**Failure modes.** md named and not installed (refused before any row, one message). More location hits on organization names with md (measured in A-4, stated in the docs).

## 10. LANG-SIDECAR: plan 1.1c

`docs/plans/2026-12-10-1-1c-evidence-sidecar.md`. What 1.1a keeps for it: the P0 scenarios `evidence_yaml` and `evidence_decoy`, and a place in the release.

## 11. Fill

| Item | Today | Slice | Proof |
|---|---|---|---|
| 82-E3b: several rules per nested column | engine draft #684, reviewed; `E:feat/f07-e3b` is 351 commits behind main and conflicts in 13 files | 1 (port, R2), in REL-A | the engine R3 baseline files do not change; the branch's own tests pass on the port; existing nested tests are not edited |
| INTL-IDS.1: nine check-digit schemes in `checksums.validate` | engine draft #671; conflicts in 3 files | 1 (merge of main, R1), in REL-A | additive scheme names only (N19); existing checksum tests not edited |
| TARGET-DUP-REFUSE | main refuses at config validation (finding F5) | 0 | P0 scenario `two_tables_one_target_refused`; OQ-4 |
| Job-outcome notifications | built on the CLI (`src/decoy/cli/run/_notify.py`, `--notify` and `--notify-on`) | 0 | none; the roadmap line is stale |
| Chunked progress events | section 4 | in PG1 | PG-1 |
| `RouteSummary` and cap contract exports; a public subset guard; the subset signal in `decoy.mask()` and `decoy tokenize` | not placed by this plan | 0 here | they stay in the fill pool |

## 12. Established solutions

1.1a adds no mechanism that needs a new design. Each row follows the source its row plan cites: spaCy model packages (scan-ml-md plan section 3) and the library record store (LIB plan). The baseline check is the engine's own digest binding, the pattern of a lock file that pins a dependency by hash: the reader checks the bytes before it trusts the content. The scan comparison is the engine's own comparator. The P0 checker follows the routing plan (16.1).

## 13. Named output changes and changelog lines

Every change of 1.1a that a user can see. Ids are shared by the program; an id not listed here is in the document named in the last rows.

| Id | Change | Slice | Changelog line |
|---|---|---|---|
| N8 | the run card shows the first decline code per table; `--json` `native_route` gains `declines` | SR-C1 | Added: the run card names why a table did not run on native code |
| N9 | more runs carry a decline entry in `route_summary` | SR-E1 | Added: a decline code for each lane that was not taken |
| N10 | `decoy scan --save` writes a record and prints its id; `--json` gains `library`. Local file sources only | L2 | Added: `decoy scan --save` keeps the scan in the project library |
| N11 | new `decoy init --save-scan` (writes a baseline pinned by `sha256`); new `decoy scan --compare`, with exits 0, 4 under `--strict`, and 1 | S3a, S3b | Added |
| N13 | NER install hints name the model that was refused | M-3 | Changed: NER install hints name the model |
| N14 | several rules per nested column are accepted | 82-E3b | Added |
| N18 | `decoy validate preflight` fails on a pipeline whose `scan_baseline` is missing, corrupt, of an unsupported format, or does not match its `sha256`; before, it passed | S3b | Changed: preflight checks the scan baseline |
| N19 | `checksums.validate` accepts nine more scheme names | INTL-IDS.1 | Added: nine national check-digit schemes |
| N20 | `bind_baseline` accepts a library envelope | SB-E1 | Added |
| N1, N2, N3, N15 | cloud | stub 1.1e | there |
| N4, N5 | resume | plan 1.1b | there |
| N12 | the compiled pipeline fingerprint | plan 1.1c | there |
| N6, N7 | the behavior version | plan 1.1d | there |

N18 changes what an existing command does for input that is valid today. It is in the release notes under "Changed", and it is characterized on main by `preflight_with_baseline` before S3b starts.

## 14. Slices: size, order and shared files

### 14.1 Size

| Row | Slices | Ids |
|---|---|---|
| Shared proof | 1 | P0 |
| 41 L5a-cli | 1 | PG1 |
| SEAM-REASONS | 2 | SR-E1, SR-C1 |
| 36 L2-cli | 1 | L2 |
| 29 SCAN-MULTI S3-cli | 3 | S3a, SB-E1, S3b |
| 32c SCAN-ML-MD | 2 | M-A, M-3 |
| Fill | 2 | 82-E3b, INTL-IDS.1 |
| Release | 1 | REL-A |
| **1.1a total** | **13** | 5 engine, 7 CLI, 1 release with repin |
| Plans 1.1b, 1.1c, 1.1d | 5, 2, 2 | in those plans |
| Stub 1.1e (cloud) | 9, not planned | not counted |
| **1.1 total, planned** | **22** | |

1.1a is about 1,050 source lines. Public names added by 1.1a: CLI options `--save`, `--save-scan`, `--compare`, `--library` on scan and `--output-detail`; two `--json` keys. A build well past a slice's stated size stops and explains.

### 14.2 Lanes and shared files

One writer per file at a time, across the four plans.

| File | Writers of 1.1a, in order | Writers of the other plans |
|---|---|---|
| `src/decoy/cli/run/_execute.py` | PG1 (if it changes source) | 1.1b: R3, R4 |
| `src/decoy/cli/run/_render.py` | SR-C1 | 1.1b: R4 |
| `src/decoy/cli/extras.py` | M-3 | none |
| `src/decoy/cli/scan.py`, `src/decoy/cli/scanning/` | L2, S3b | none |
| `src/decoy/cli/init.py`, `src/decoy/cli/project/_scan_scaffold.py` | S3a | 1.1d: BV-C1, after S3a |
| `src/decoy/cli/library/` | L2, S3a | none |
| `src/decoy/cli/gate/` (preflight) | S3b | none |
| `src/decoy/cli/evidence.py`, `src/decoy/cli/run/_evidence.py` | none | 1.1c: FP-C1 |
| `tests/e2e/run_boundary/budgets.toml` | P0; later only tests-only PRs | the same |
| `CHANGELOG.md`, sentry registries | every slice; keep both sides on a merge | the same |
| `E:profiling/bound_baseline.py` | SB-E1 | none |
| `E:execution/_unified_slice*.py`, `E:execution/pipeline/_route_summary.py` | SR-E1 (the routing 1.x program also writes here: SR-E1 takes its turn in that program's writer order) | none |
| `E:detection/` | M-A | none |

The rule between plans: when a slice of another plan and a slice of 1.1a share a file, the one whose plan passed its gate first goes first, and the other starts from its merged head.

### 14.3 Order for three builders (1.1a alone)

| Step | Builder 1: CLI run and small slices | Builder 2: engine lane | Builder 3: scan lane |
|---|---|---|---|
| 1 | P0 | SB-E1 | L2 |
| 2 | PG1 | M-A | S3a |
| 3 | free: a slice of 1.1b, 1.1c or 1.1d whose plan has passed | SR-E1 | free |
| 4 | free | INTL-IDS.1, then 82-E3b | free |
| 5 | wait | **REL-A** | wait |
| 6 | SR-C1 | free | S3b |
| 7 | M-3 | free | free |

**REL-A** is the one engine release of 1.1a. It carries SB-E1, M-A, SR-E1, INTL-IDS.1, 82-E3b, and the engine slices of plans 1.1c and 1.1d when those plans have passed and the slices have merged. The orchestrator cuts the release; builder 2 makes the CLI repin PR by the repin checklist. Every CLI slice of step 6 and 7 starts from the merged repin: SR-C1, S3b and M-3 here, FP-C1 of plan 1.1c, BV-C1 of plan 1.1d. If 82-E3b or INTL-IDS.1 is late, REL-A goes without it and that slice rides the next daily train.

The free steps are where the slices of the other plans go, as each plan passes its gate. The resume slices (plan 1.1b) need no engine release and can start at step 3.

### 14.4 Budgets and test depth

These are the values P0 writes to `budgets.toml`.

| Slice | P0 budget | Full suite trigger |
|---|---|---|
| P0 | adds the corpus and the budget file | shared fixtures |
| PG1 | none, or field `progress_events` of `chunked_progress_events` | no |
| SR-C1 | `route_decline_shown`; one added key in `native_route` elsewhere | `--json` schema |
| L2, S3a, M-3 | none | no |
| S3b | `preflight_with_baseline` | no |
| REL-A | none. SR-E1's new declines do not reach a P0 record until SR-C1 shows them; the other slices add names or reach no P0 scenario | version pin |
| engine slices | no engine baseline file changes, except SR-E1 (`declines` and decline evidence only) | SB-E1: no |

The version tokens of section 2 keep a repin from moving a record by itself. A release range can also hold engine work of other programs, such as routing 1.x. A named change of another program rides into the repin budget only when a tests-only PR lists it by name in `budgets.toml`, with the plan and the change id that own it. Without that line, a diff it causes fails the repin.

Test depth for every slice: T0 per edit, T1 impact-selected per commit, T2 at the gate on the exact head with the named mutations. Builders do not run the full suite; the gate runs it when a trigger applies. Every builder brief points at the test runbook (`~/obsidian-vault/10_Projects/decoy/TEST-RUNBOOK.md`) and at the row plan section of its slice. Commit messages: Conventional Commits subject, no body unless it says why, last line `cam`.

## 15. Acceptance tests, red first: index

Each test is written before its slice's source change and fails on the merge base, except the cells this plan marks as characterization on main (every P0 scenario, MD-1). Those pass on main by design and are proven by their mutation.

| Row | Where the tests are defined | Added by this plan |
|---|---|---|
| Shared | section 2: the scenario list | P0-1 to P0-7 |
| 41 | section 4 | PG-1, PG-2 |
| SEAM-REASONS | section 7 | SR-1 to SR-5 |
| 36, 29 | LIB plan L2 table; scan-multi plan T4 cells; section 8.7 here | SC-1 to SC-5, SA-1 to SA-4, SB-1 |
| 32c | scan-ml-md plan section 4; section 9 here | MD-1 |

No later contributor weakens one of these. A builder can add unit tests.

## 16. Reuse inventory

| Need | Reused | Where |
|---|---|---|
| Baseline digest check before parse | `bind_baseline` | `E:profiling/bound_baseline.py:92` |
| Multi-table scan comparison | `diff_scan_documents` | `E:profiling/scan_diff.py:248` |
| Baseline block and its rules | `ScanBaselineConfig` | `E:config/_scan_baseline.py:30` |
| Baseline statement in `.decoy` | `baseline("path", ...)` | `src/decoy/lang/_safety.py:55-60` |
| Saved-scan reader | `load_scan_set` | `src/decoy/cli/io/_scan_set.py:44` |
| Refs: add and remove | `set_ref`, `remove_refs` | `src/decoy/cli/library/_refs.py:82`, `:190` |
| Strict-drift exit | `EXIT_FINDINGS` | `src/decoy/cli/exit_codes.py:74` |
| Header-looks-like-data check | the engine scan's file check | `E:profiling/scan_set.py:358` |
| Route and decline read-out | `route_summary` | `E:execution/pipeline/_route_summary.py:336` |
| Same-destination rule | `duplicate_target_groups` | `E:config/_targets.py:161` |
| Progress fan-out | `ProgressFanout` | `src/decoy/cli/run/_progress.py:24` |
| Engine boundary baseline | the R3 scenarios | `E:tests/unit/execution/_r3_scenarios.py:537` |

### 16.1 What is reused and what is new

1.1a is wiring of machinery that exists. Per row:

| Row | Reuses | New mechanism |
|---|---|---|
| 41 | all of it | none |
| SEAM-REASONS | decline records, `route_summary`, the card renderer | none; a guard test and one `--json` key |
| 36, 29 | the library store and refs, `load_scan_set`, `bind_baseline`, `diff_scan_documents`, the `baseline` statement, the init scaffold, `EXIT_FINDINGS` | none; one more input form for `bind_baseline`, a record builder, and options |
| 32c | the model resolver, the per-model threshold, the wheel pins | none |

**The P0 checker shares the routing plan's design and adds no second one.** The routing plan defines the pattern in its sections 4.3 and 4.4: a per-slice budget, an allowlist that must stay inside it, a closed list of "never allowed" cases, a script with `--base` and `--slice` that fails on a diff with no entry and on an entry with no diff, and one comparator with `must_differ` and `may_differ`. P0 uses the same interface, the same exit rules and the same names.

The code cannot be shared, for two reasons of the repo boundary. First, the engine script is test tooling in the engine repo (`E:scripts/check_boundary_diff.py`, in work on the local branch `feat/routing-c0`, not on origin yet). It is not part of the `decoy-engine` wheel, and CLI tooling must not import a private engine module. Second, the projection differs: the engine compares result objects of `run_pipeline`; the CLI compares exit codes, stderr codes and file trees. So the CLI gets its own script of about 150 lines. If routing C0 lands a part that is generic over "two baseline files and an allowlist", the P0 builder copies that part unchanged and cites its engine commit in the file header.

## 17. Placement and choke points

| New file | Directory | CODEMAP row that puts it there | Sits beside |
|---|---|---|---|
| `tests/e2e/run_boundary/` (scenarios, records, `budgets.toml`, test) | `tests/e2e/` sub-folder | new e2e tests go in a named sub-folder | `tests/e2e/run_result/` |
| `scripts/dev/check_run_boundary.py` | `scripts/dev/` | "Developer environment scripts" | `scripts/dev/lock.sh` |
| the scan record builder, the compare command body and the new scan option modules | `src/decoy/cli/scanning/` | "`decoy scan` internals" | `src/decoy/cli/scanning/_detectors.py` |

Choke points (a rule that more than one site must follow):

| Rule | Enforced by construction at | Guard test | Mutation that must turn it red |
|---|---|---|---|
| A pinned baseline is read only through `bind_baseline` | the engine function; S3b and preflight hold a `BoundBaseline`, which only that function can build (`E:profiling/bound_baseline.py:85-90`) | SC-3; a sentry that no module under `src/decoy/cli/` parses a `scan_baseline` path by another reader | `load_scan_set` on the baseline path |
| Two scan documents are compared only by the engine comparator | `diff_scan_documents` | SC-5 | a table loop in `scanning/` |
| A record is saved or compared only for local file sources | one predicate in `scanning/`, called by `--save`, `--save-scan` and `--compare` before any read | SC-2 | check in one command only |
| A baseline ref is added, never replaced | one function in `scanning/` over `set_ref` and `remove_refs` | SA-3, SA-4 | `set_ref` on an existing name |
| A slice cannot edit its own budget | `budgets.toml` and the checker | P0-5 | edit the budget in a PR that touches `src/` |

## 18. Failure modes: class table

| # | Class | Where in 1.1a | Closing structure | Sentry or test | Mutation |
|---|---|---|---|---|---|
| 1 | Value-bearing output | decline entries; scan records; the compare report; field names from a first row | `RouteDecline` has no value field; records hold the value-free core; local file sources only, where the header check runs | SR-3, L2-value-free, SC-1, SC-2 | take field names from the first row with no check |
| 2 | Cleanup missing on an exit path | a failed `--save-scan`; a failed record save | the old pipeline file and ref are untouched until publication; a failed save warns | SA-4, L2-save-failed | remove the old ref first |
| 3 | State that outlives its owner | a baseline record after its pipeline is replaced; a baseline file replaced on disk | additive refs removed only after publication; the digest pin | SA-3, SA-4, SC-3 | fold ref names |
| 4 | Route parity and silent fallback | md against sm; a lane with no decline code; `--compare` against `scan diff` | one model resolver; the SR-1 coverage guard; one comparator | MD-1, SR-1, SC-5 | return `None` from a decline site |
| 5 | Referential integrity | N/A: no 1.1a slice changes how keys or relationships are masked or written | none needed | the engine baseline files stay unchanged | N/A: no key path is edited |
| 6 | Untrusted input | a baseline file; a library envelope; a library record | digest before parse; the engine record codec; the strict record reader | SC-3, SB-1, L2-load-envelope | decode before the digest check |
| 7 | TOCTOU, check then use | the baseline bytes between check and use; the ref between save and publish | `bind_baseline` takes the bytes once and nothing reopens the file; the library lock | SB-1, SA-4 | hash the file, then open it again to parse |
| 8 | Weak test or fixture | a drift fixture with no finding; a witness no output carries; a fixture that never reaches the md model | a high-PII drift column; CLI-internal witnesses in P0; `needs_model` on every md test | SC-4, P0-1, P0-7 | delete the witness assertion |
| 9 | Refactor drift | the re-anchor of L2 and S3 onto moved files; the repin | no sameness claim from reading; the P0 budget per slice and for the release; existing scan tests not edited | `check_run_boundary.py` on the exact head | change a `scan diff` exit code |
| 10 | Frozen contract | `--json`, reason codes, CLI options, preflight's exit, the `scan_baseline` block | every change is additive or named in section 13; the block's schema is unchanged | SR-5, `preflight_with_baseline`, `scan_diff_strict_drift`, the frozen-surface sentry | rename a field or dump a default |

## 19. Enumerations

### Exit paths

- Success: exit `EXIT_OK` (`src/decoy/cli/exit_codes.py:45`).
- Usage refusal before any read: exit `EXIT_USAGE` (`src/decoy/cli/exit_codes.py:49`). New: `--compare` with no baseline or no `sha256`; a source that is not a local file with `--save`, `--save-scan` or `--compare`; a baseline that does not bind; preflight on a bad baseline (N18).
- Findings: exit `EXIT_FINDINGS` (`src/decoy/cli/exit_codes.py:74`). New: drift under `--compare --strict`.
- Runtime failure: exit `EXIT_RUNTIME` (`src/decoy/cli/exit_codes.py:66`). No new case.
- No slice adds an exit code.

### Routes

N/A for run routes: no 1.1a slice changes how `decoy run` routes or writes. Two facts hold that.

- SR-E1 changes only decline evidence, on every lane.
- The P0 scenarios of the plain, chunked, fixed-folder and refused-cloud runs are in no 1.1a budget, except the decline key of SR-C1.

### FK shapes

N/A: no 1.1a slice changes FK masking, key maps or relationship checks. The P0 scenario `chunked_fk_parent_child` stays unchanged in every 1.1a slice, and the scan rows do not guess or write relationships.

### Fields

- New `--json` keys: `native_route.declines`; `library` on `decoy scan`.
- `scan_baseline`: no new field. S3a writes `path` and `sha256`. New readers: `scan --compare` and preflight (`E:config/_pipeline.py:173`).
- No new config field and no new manifest field in 1.1a.

### Output surfaces

- The run card and `--json`: N8.
- `decoy scan` stdout and `--json`: the record id (N10); the compare report (N11).
- The library: one `scan-set` record per saved scan; baseline refs; scratch for `--output-detail`.
- The pipeline file `decoy init --save-scan` writes: the baseline block.
- Notifications and telemetry: no new field. A slice that adds one stops and reports.

## 20. Frozen contracts touched

All additive, except N18.

| Contract | Change | Slice | Proof |
|---|---|---|---|
| Reason registry | `route` codes for the SR-E1 gaps | SR-E1 | registry snapshot tests |
| `decoy run --json` | `native_route.declines` | SR-C1 | SR-5; the `--json` schema snapshot |
| `decoy scan --json` | `library` | L2 | T2-parquet-compat |
| CLI options | `--save-scan`, `--compare`, `--save`, `--library` on scan, `--output-detail` | L2, S3a, S3b | the command-tree snapshot |
| `decoy validate preflight` exit | fails on a bad baseline | S3b | `preflight_with_baseline`, T4-preflight-both |
| `bind_baseline` | one more accepted input form | SB-E1 | SB-1; existing tests not edited |
| `checksums.validate` | nine more scheme names | INTL-IDS.1 | the branch's tests |
| `scan-set/v1` record and `scan_baseline` block | none | L2, S3a | L2-load-envelope, SA-2 |
| Engine public names | the four NER exports | M-A | the public-API snapshot |

## 21. Owner questions

Nothing is locked until the release is called. The plan is written for the recommended answers.

- **OQ-3. Close row 41.** The wiring is merged (CLI #216). **Recommended: close it after PG1.**
- **OQ-4. TARGET-DUP-REFUSE.** Main refuses already, and did before 1.0. **Recommended: close the item with the P0 scenario; no warn slice, no move to 1.0.**
- **OQ-7. Row 29 after the init decision of 2026-11-23.** **Recommended: do not build `--emit-config`; build `decoy init --save-scan` (off by default) and `decoy scan --compare`.**
- **OQ-8. Does `decoy scan` save a record by default (row 36)?** The passed plan says yes, with `--no-save`. Options: (a) save by default; (b) opt in with `--save`. **Recommended: (b).** A minor must not change what a valid command writes.
- **OQ-9. If 1.1 does not fit.** **Recommended cut order:** SEAM-REASONS (2), then row 29 (3), then 82-E3b (1). Plans 1.1b, 1.1c and 1.1d each ship when they pass; none holds 1.1a.
- **OQ-12. N18.** Preflight starts to fail on a bad baseline. **Recommended: accept the change, named in the release notes.** The other option is a warning in 1.1 and a failure later.
- **OQ-16. Row 64 leaves 1.1.** The cloud lane is a stub now, with five findings to answer. **Recommended: plan it as its own release item after 1.1a and 1.1b merge**, and move row 64 and the rows that wait on it (CLOUD-CHUNKED in 1.4, row 87 in 1.8) in the roadmap by the same step. The other option is to hold 1.1 for it.
- **OQ-17. `--save` and `--compare` take local files only (8.2).** A scan of a cloud or database source cannot be saved or compared in 1.1. **Recommended: accept**; the cloud plan lifts it.

OQ-1 and OQ-10 are in stub 1.1e. OQ-2, OQ-11 and OQ-13 are in plan 1.1b. OQ-14 is in plan 1.1c. OQ-5 and OQ-15 are in plan 1.1d.

## 22. V2-LOG

Notes from review that do not block. "Applied" means this revision changed the text.

| Note | State |
|---|---|
| P0 hashed the `LATEST` pointer file and recorded generated run folder names | applied: section 2 fixes the run identity and leaves the pointer file out of the hashed tree; P0-4 covers the tree |
| Release dependencies and the `extras.py` order in one step | applied: one release, and every CLI consumer starts from the merged repin (14.3); the cloud writers of `extras.py` left with the cloud lane |
| The section 8 example used `on_drift: fail` with no `sha256` | applied: 8.1 states the rule; S3a writes `sha256` and no `on_drift` |
| The named output table left out the scheme names of INTL-IDS.1 | applied: N19 |
| Dennis round 1 and Codex round 2 V2-LOG items that were about cloud | moved with the cloud lane to stub 1.1e |
| The fill items of the corrective backlog are not placed | logged: section 11, last row |
| A redacted or cloud-aware scan record | logged: stub 1.1e, finding 5 |

## 23. Pre-mortem

It is March 2027 and 1.1a went wrong. The likely stories, and what this plan does about each:

1. **Someone replaced a baseline file and `--compare` said "no drift".** Guard: the digest pin, one reader, SC-3.
2. **A customer value from a headerless first row was in a saved scan.** Guard: 8.2, SC-1, SC-2.
3. **A prune deleted a baseline that a pipeline still named.** Guard: 8.4, SA-3, SA-4.
4. **A CI job treated drift as a usage error, or the reverse.** Guard: 8.5, SC-4, and `scan_diff_strict_drift` on main.
5. **`scan --compare` and `scan diff` disagreed on the same two scans.** Guard: one comparator, SC-5.
6. **A repin moved output and nobody owned the diff.** Guard: the version tokens, the release budget and the explicit-listing rule.
7. **Preflight broke a pipeline in CI after the upgrade.** Guard: N18 is named, characterized on main, and an owner question.
8. **A reviewer found a job whose output a slice changes.** That job joins P0 on main in a tests-only PR. Then the slice leaves it unchanged, or the budget is edited by a reviewed change to this plan, or the slice stops.

## 24. Not verified

- No test, build or CI run was made for this plan. Every "today on main" line comes from `git show` and `git grep` at the two bases, or from the file and line a reviewer cited.
- Whether `chunked_progress_events` passes on main today (section 4).
- Which engine test seam shows the units of an FK split. The P0 builder names it in the scenario.
- That `set_ref` refuses or replaces an existing name, and that `remove_refs` can remove one named ref. S3a's brief reads `src/decoy/cli/library/_refs.py` first; if a ref name with a `/` is not allowed, the record id joins the name with `-`.
- Which engine module holds the record codec that SB-E1 calls, and whether `profiling` can import it under the engine's layer contracts. If not, SB-E1 stops and reports.
- How the P0 recorder fixes the run identity (the invocation id and the clock). The builder uses the seams the existing e2e tests use.
- The number of SR-E1 gap cells. The slice measures it first.
- The routing plan's checker is not on origin. Its design was read from the routing plan, not from code.
- The conflict counts of #684 and #671 are from `git merge-tree` on 2026-12-10 and grow as main moves.
- The row plans were read for their slice tables, guarantees and test ids, not line by line.
- The test runbook and the recurring-defect catalog were not re-read. The class table uses the ten classes that `plan-lint` checks.
- The roadmap branch `docs/roadmap-1x-sections` is in review. Findings F1, F5, the cloud move and the fill table correct it; the orchestrator applies them there.
