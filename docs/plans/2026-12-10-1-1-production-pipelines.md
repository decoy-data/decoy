Status: plan

# Decoy 1.1a: run in production pipelines, the core lanes

Rules consulted: dev-rules `README.md`, `00-universal.md`, `risk-and-exceptions.md`, `development-loop.md` (PLAN, Proportion, REMEDIATE round cap), `testing.md` (Test depth), `architecture.md`, `cross-cutting-concerns.md`, `proportionality.md`, `reuse-first.md`, `scope-discipline.md`, `api-and-compatibility.md`, `release-and-rollback.md`; CLI `CODEMAP.md` ("Where Things Go").

Owner: Cam. Author: planner (Architect role). Date: 2026-12-10. Revision 5 (at the review cap: Codex round 2 on this sub-plan, NO-GO on `a3cd02b00`). Bases: CLI `origin/main` `c893f958`, engine `origin/main` `696a0b5c0` (0.28.14, the version the CLI pins in `pyproject.toml:164`).

Roadmap source: CLI branch `origin/docs/roadmap-1x-sections` (in review), `docs/roadmap/releases-1x/section-1.md` and `docs/roadmap/groups/*.md`.

Anchors: a path that starts with `src/decoy/` or `tests/` is in the CLI repo. `E:` is the engine repo, and an `E:` path with no folder prefix is under `src/decoy_engine/`. Line numbers are at the two bases above.

Risk: every slice is R1 or R2. No slice is R3.

## 0. The program, and what revision 5 changed

The 1.1 program is six documents. Each plan is reviewed alone.

| Plan | File | Rows | Slices |
|---|---|---|---|
| 1.1a (this file) | `docs/plans/2026-12-10-1-1-production-pipelines.md` | shared proof P0; 41 L5a-cli; SEAM-REASONS; 36 scan records; 32c; fill; one release | 10 |
| 1.1b | `docs/plans/2026-12-10-1-1b-resume.md` | 85 F23 resume | 6 |
| 1.1c | `docs/plans/2026-12-10-1-1c-evidence-sidecar.md` | LANG-SIDECAR | 2 |
| 1.1d | `docs/plans/2026-12-10-1-1d-behavior-version.md` | BEHAVIOR-VERSION | 2 |
| stub 1.1e | `docs/plans/stubs/1-1e-cloud-pipelines.md` | 64 CLI-CLOUD | not planned |
| stub 1.1f | `docs/plans/stubs/1-1f-scan-baselines.md` | 29 SCAN-MULTI S3-cli | not planned |

**The cloud lane left 1.1a.** Three review rounds each found new blocking defects in it. The rule applied: a cloud-specific slice stays only if a `## 1.0` roadmap row needs it to close. None does: row 64 is in the "Later (1.x)" table of `docs/roadmap/groups/connect.md`. So EC3, EC4, REL-C, CC2a, CC2b, CC3, CC4, EC5 and CC5, their invariants, tests, named changes and the owner's GCP decision are in the stub, with the findings a full cloud plan must answer.

**The saved baseline left 1.1a too (route b).** Two rounds on this sub-plan each found new blocking defects in it. The rule applied: it stays only if a `## 1.0` roadmap row needs `--save` or `--compare`. None does: rows 29 and 36 are in the "Later (1.x)" tables of `docs/roadmap/groups/scan.md` and `library.md`. So S3a, SB-E1 and S3b, with `--save-scan`, `--compare` and the preflight check, are in stub 1.1f. The stub records the design direction for the full plan: one baseline file per pipeline in the project, pinned by `sha256`, with no refs and no prune path.

What stays is row 36, `decoy scan --save`: a scan record in the library, with no baseline, no ref and no pipeline that depends on it. One finding of round 2 touches it, and section 8 closes that class by construction.

Codex round 2 findings on this file, each mapped:

| Finding | Closed by |
|---|---|
| V1: a headerless local CSV can still expose its first row; the engine's header check has a documented miss | 8.2: `--save` never stores names read from a header row. It refuses a delimited source unless its column names are declared. Test SV-1 uses the engine's own missed fixture |
| V1: every baseline ref name is invalid | moved to stub 1.1f, finding 2; the direction there has no refs |
| V1: the cleanup cannot retire an old baseline | moved to stub 1.1f, finding 3 |
| V1: two projects on one library share a retention identity | moved to stub 1.1f, finding 4 |
| V1: preflight accepts an envelope under the wrong object id | moved to stub 1.1f, finding 5 |
| V2-LOG: P0's witness rule against PG1's fallback | section 4 and section 22: one rule |

Proof style, as in the routing 1.x plan (`E:docs/plans/2026-12-10-routing-1x.md` section 0):

1. No sameness claim from reading code. A slice that must keep output the same names a boundary test that runs on main first.
2. Three kinds of statement per slice: invariants (each with a structure and a test), the corpus with a diff budget, and a "not promised" line.
3. Each output change has a name (section 13).
4. A fixture proves its path on main (a reach witness) before the behavior slice starts.

Text in this plan about what code does today is planning input. The corpus and the witnesses are the gate.

## 1. Summary

1.1a shows why a table did not run on native code, saves a scan as a library record, adds the larger NER model by name, and lands two built engine branches. It also builds the shared boundary corpus that the other plans use.

Findings from main that change the roadmap text:

| Id | Finding | Effect |
|---|---|---|
| F1 | Row 41 is merged. CLI #216 wired the engine `ProgressSink` into `decoy run` (`src/decoy/cli/run/_progress.py:24`, `src/decoy/cli/run/_flow.py:216`) | one small check slice (PG1) |
| F5 | TARGET-DUP-REFUSE: main already refuses two tables that write to one destination, at config validation, with `config.target_shared_destination` (`E:config/_pipeline.py:510-527`, `E:config/_targets.py:141`) | no data loss on main; no slice (OQ-4) |
| F6 | SEAM-REASONS: most of it shipped in 1.0 row ROUTE-LABEL-TRUTH. Admission returns a typed decline (`E:execution/_unified_slice_admission.py:241`) and `RouteSummary.declines` carries the first decline per table (`E:execution/pipeline/_route_summary.py:94`) | a coverage guard plus a CLI display slice |
| F8 | Row 32c: the engine plan was written for "md becomes the default". The row is now "md by name" | 2 slices; no hash or schema change |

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

**Slice PG1 (CLI, R1, ~40 lines, mostly tests).** If the P0 witness `chunked_progress_events` passes on main: fix the comment, mark row 41 closed in the roadmap, no source change. If it fails on main, the P0 rule holds: P0 does not merge that scenario. PG1 then writes PG-1 as a red-first test in its own PR and binds the fan-out for the stream call. A tests-only PR adds the scenario to the corpus after PG1 merges.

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

## 8. Row 36: `decoy scan --save`, a scan record in the library

**Goal.** A user keeps a scan as a value-free record in the project library, lists it, and compares two saved scans with the existing `decoy scan diff`.

**Row plan.** Slice L2-cli of `docs/plans/2026-11-05-local-record-library.md` (`plan/local-record-library`), passed on 2026-11-06. It names files that moved: `scan.py` was 1,442 lines and is now 761, with the internals in `src/decoy/cli/scanning/`. Where this section and the row plan differ, this section wins. Row 29 (a pinned baseline and `--compare`) is stub 1.1f.

### 8.1 Today on main

- `load_scan_set` is the one CLI reader of a saved scan (`src/decoy/cli/io/_scan_set.py:44`). The library store exists (`src/decoy/cli/library/`). `decoy scan diff OLD NEW` compares two saved scans (`src/decoy/cli/scan.py:556`).
- `decoy scan` asks, for every CSV, whether row 1 holds the column names (`--has-header/--no-header`, `src/decoy/cli/scan.py:256-258`), and takes declared names with `--column-names` (`:264-266`).
- The engine's check for a header row that looks like data runs only for a source of `type: file` (`E:profiling/scan_set.py:358`), and it has a documented miss: `Jane Doe,42,NY` read as a header gives no warning (`E:tests/unit/profiling/test_scan_set.py:167`). The saved core copies field names as they are (`E:profiling/scan_set.py:488`).

### 8.2 A saved record never holds names read from a header row

The class: a first data row taken as a header puts cell values into field names, and a saved record keeps field names. A check that guesses whether a header "looks like data" can miss. So the rule does not guess.

`decoy scan --save` accepts a source only when its column names do not come from a row of the file:

| Source | Accepted for `--save` when |
|---|---|
| Delimited (CSV and the like) | it is given as `--no-header --column-names ...`. Any other form is refused, `--has-header` included. Main accepts declared names only with `--no-header` (`src/decoy/cli/scanning/_multi.py:267`), and so does the engine |
| Parquet | always: the names are the file's schema |
| Fixed-width | always: the names are in the declared layout |
| Any source that is not a local file | never in 1.1 |

A refusal comes before any read, with exit `EXIT_USAGE` and a fixed message that names the option to add. A plain `decoy scan` with no `--save` is unchanged, and so is `--output`.

One predicate in `src/decoy/cli/scanning/` decides this from the resolved source descriptors. `--save` calls it before the scan starts. Under `--no-header`, row 1 is a data row like any other: it is profiled and counted, and its text is in no field name. A user whose file has a header row cannot save it in 1.1 without first removing that row; the refusal message says so.

### 8.3 Slice

| Slice | Repo | Risk | Src lines | Content |
|---|---|---|---|---|
| L2 | CLI | R2 | ~250 | as LIB L2-cli, re-anchored: the record builder goes in `src/decoy/cli/scanning/`; the envelope branch in `load_scan_set`; `--save` (OQ-8), `--library`, `scan diff --latest`, `--output-detail`; the rule of 8.2 |

Options stay out of `scan.py`. It has 25 options and only wires them. Each new option is declared in a module of `src/decoy/cli/scanning/`, as `--detectors` and `--ner-model` are (`src/decoy/cli/scanning/_detectors.py:25-38`). `scan.py` must not grow.

**What the slice promises.** Corpus: L2 changes no P0 scenario. A scan's own output is pinned by the existing scan tests, which the slice does not edit; L2 adds exactly one `--json` key, `library` (row plan test T2-parquet-compat). Not promised: that a record id is the same on two machines; a saved record of a delimited file with no declared names; a saved record of a source that is not a local file.

### 8.4 Tests

The LIB plan's L2-saved, L2-no-save, L2-save-failed, L2-value-free, L2-load-envelope, L2-detail-scratch, L2-detail-refused, L2-same-instant, with their mutations. With the OQ-8 answer (b), L2-saved runs with `--save` and L2-no-save is the default case. Their CSV fixtures declare column names. Added here:

| Test | Asserts | Mutation |
|---|---|---|
| SV-1 | the engine's missed fixture, a CSV whose first row is `Jane Doe,42,NY`, with `--has-header --save` and no declared names: refused with `EXIT_USAGE` before any read; nothing is written under `.decoy/library/`; no cell text is in stdout, stderr or `--json` | accept when the engine's header check gives no warning |
| SV-2 | the same file with `--no-header --column-names a,b,c --save`: one record; its field names are `a`, `b`, `c`; row 1 counts as data, so the row count includes it; no cell text of row 1 is in the record | take names from row 1; drop row 1 from the count |
| SV-3 | a Parquet file and a fixed-width file are accepted; a source that is not a local file is refused before any read | check only the first source |
| SV-4 | a plain `decoy scan` and `decoy scan --output` of the SV-1 file behave as on main (existing tests, not edited) | apply the rule with no `--save` |

**Failure modes.** A save fails on a read-only root (warn, keep the exit code). A record written by a newer CLI (`RecordNeedsNewer`). A value in a saved record (L2-value-free, SV-1, SV-2).

**Depends on.** Nothing.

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
| Row 29: a pinned baseline and `--compare` | stub 1.1f | 0 here | not planned |
| TARGET-DUP-REFUSE | main refuses at config validation (finding F5) | 0 | P0 scenario `two_tables_one_target_refused`; OQ-4 |
| Job-outcome notifications | built on the CLI (`src/decoy/cli/run/_notify.py`, `--notify` and `--notify-on`) | 0 | none; the roadmap line is stale |
| Chunked progress events | section 4 | in PG1 | PG-1 |
| `RouteSummary` and cap contract exports; a public subset guard; the subset signal in `decoy.mask()` and `decoy tokenize` | not placed by this plan | 0 here | they stay in the fill pool |

## 12. Established solutions

1.1a adds no mechanism that needs a new design. Each row follows the source its row plan cites: spaCy model packages (scan-ml-md plan section 3) and the library record store (LIB plan). The rule of 8.2 is the usual answer to a guess that can miss: require the fact to be declared. The P0 checker follows the routing plan (16.1).

## 13. Named output changes and changelog lines

Every change of 1.1a that a user can see. Ids are shared by the program; an id not listed here is in the document named in the last rows.

| Id | Change | Slice | Changelog line |
|---|---|---|---|
| N8 | the run card shows the first decline code per table; `--json` `native_route` gains `declines` | SR-C1 | Added: the run card names why a table did not run on native code |
| N9 | more runs carry a decline entry in `route_summary` | SR-E1 | Added: a decline code for each lane that was not taken |
| N10 | `decoy scan --save` writes a record and prints its id; `--json` gains `library`. Local file sources only; a delimited source needs `--no-header --column-names` | L2 | Added: `decoy scan --save` keeps the scan in the project library |
| N13 | NER install hints name the model that was refused | M-3 | Changed: NER install hints name the model |
| N14 | several rules per nested column are accepted | 82-E3b | Added |
| N19 | `checksums.validate` accepts nine more scheme names | INTL-IDS.1 | Added: nine national check-digit schemes |
| N1, N2, N3, N15 | cloud | stub 1.1e | there |
| N11, N18, N20 | the pinned baseline and `--compare` | stub 1.1f | there |
| N4, N5 | resume | plan 1.1b | there |
| N12 | the compiled pipeline fingerprint | plan 1.1c | there |
| N6, N7 | the behavior version | plan 1.1d | there |

No change of 1.1a alters what an existing command does for input that is valid today. N13 changes hint text only.

## 14. Slices: size, order and shared files

### 14.1 Size

| Row | Slices | Ids |
|---|---|---|
| Shared proof | 1 | P0 |
| 41 L5a-cli | 1 | PG1 |
| SEAM-REASONS | 2 | SR-E1, SR-C1 |
| 36 L2-cli | 1 | L2 |
| 32c SCAN-ML-MD | 2 | M-A, M-3 |
| Fill | 2 | 82-E3b, INTL-IDS.1 |
| Release | 1 | REL-A |
| **1.1a total** | **10** | 4 engine, 5 CLI, 1 release with repin |
| Plans 1.1b, 1.1c, 1.1d | 6, 2, 2 | in those plans |
| Stubs 1.1e (cloud) and 1.1f (scan baseline) | 9 and 3, not planned | not counted |
| **1.1 total, planned** | **20** | |

1.1a is about 650 source lines. Public names added by 1.1a: CLI options `--save`, `--library` on scan and `--output-detail`; two `--json` keys. A build well past a slice's stated size stops and explains.

### 14.2 Lanes and shared files

One writer per file at a time, across the four plans.

| File | Writers of 1.1a, in order | Writers of the other plans |
|---|---|---|
| `src/decoy/cli/run/_execute.py` | PG1 (if it changes source) | 1.1b: R3, R4 |
| `src/decoy/cli/run/_render.py` | SR-C1 | 1.1b: R4 |
| `src/decoy/cli/extras.py` | M-3 | none |
| `src/decoy/cli/scan.py`, `src/decoy/cli/scanning/` | L2 | none |
| `src/decoy/cli/init.py`, `src/decoy/cli/project/_scan_scaffold.py` | none | 1.1d: BV-C1 |
| `src/decoy/cli/library/` | L2 | none |
| `src/decoy/cli/evidence.py`, `src/decoy/cli/run/_evidence.py` | none | 1.1c: FP-C1 |
| `tests/e2e/run_boundary/budgets.toml` | P0; later only tests-only PRs | the same |
| `CHANGELOG.md`, sentry registries | every slice; keep both sides on a merge | the same |
| `E:execution/_unified_slice*.py`, `E:execution/pipeline/_route_summary.py` | SR-E1 (the routing 1.x program also writes here: SR-E1 takes its turn in that program's writer order) | none |
| `E:detection/` | M-A | none |

The rule between plans: when a slice of another plan and a slice of 1.1a share a file, the one whose plan passed its gate first goes first, and the other starts from its merged head.

### 14.3 Order for three builders (1.1a alone)

| Step | Builder 1: CLI run and small slices | Builder 2: engine lane | Builder 3: scan lane |
|---|---|---|---|
| 1 | P0 | M-A | L2 |
| 2 | PG1 | SR-E1 | free: a slice of 1.1b, 1.1c or 1.1d whose plan has passed |
| 3 | free: a slice of another plan | INTL-IDS.1, then 82-E3b | free |
| 4 | wait | **REL-A** | wait |
| 5 | SR-C1 | free | M-3 |

**REL-A** is the one engine release of 1.1a. It carries M-A, SR-E1, INTL-IDS.1, 82-E3b, and the engine slices of plans 1.1b, 1.1c and 1.1d when those plans have passed and the slices have merged. The orchestrator cuts the release; builder 2 makes the CLI repin PR by the repin checklist. Every CLI slice of step 5 starts from the merged repin: SR-C1 and M-3 here, FP-C1 of plan 1.1c, BV-C1 of plan 1.1d. If 82-E3b or INTL-IDS.1 is late, REL-A goes without it and that slice rides the next daily train.

The free steps are where the slices of the other plans go, as each plan passes its gate. Of the resume slices (plan 1.1b), the engine slice RE1 and the CLI slice R1 can start at step 2; R2 and the slices after it start from the repin of REL-A.

### 14.4 Budgets and test depth

These are the values P0 writes to `budgets.toml`.

| Slice | P0 budget | Full suite trigger |
|---|---|---|
| P0 | adds the corpus and the budget file | shared fixtures |
| PG1 | none, or field `progress_events` of `chunked_progress_events` | no |
| SR-C1 | `route_decline_shown`; one added key in `native_route` elsewhere | `--json` schema |
| L2, M-3 | none | no |
| REL-A | none. SR-E1's new declines do not reach a P0 record until SR-C1 shows them; the other slices add names or reach no P0 scenario | version pin |
| engine slices | no engine baseline file changes, except SR-E1 (`declines` and decline evidence only) | no |

The version tokens of section 2 keep a repin from moving a record by itself. A release range can also hold engine work of other programs, such as routing 1.x. A named change of another program rides into the repin budget only when a tests-only PR lists it by name in `budgets.toml`, with the plan and the change id that own it. Without that line, a diff it causes fails the repin.

Test depth for every slice: T0 per edit, T1 impact-selected per commit, T2 at the gate on the exact head with the named mutations. Builders do not run the full suite; the gate runs it when a trigger applies. Every builder brief points at the test runbook (`~/obsidian-vault/10_Projects/decoy/TEST-RUNBOOK.md`) and at the row plan section of its slice. Commit messages: Conventional Commits subject, no body unless it says why, last line `cam`.

## 15. Acceptance tests, red first: index

Each test is written before its slice's source change and fails on the merge base, except the cells this plan marks as characterization on main (every P0 scenario, MD-1). Those pass on main by design and are proven by their mutation.

| Row | Where the tests are defined | Added by this plan |
|---|---|---|
| Shared | section 2: the scenario list | P0-1 to P0-7 |
| 41 | section 4 | PG-1, PG-2 |
| SEAM-REASONS | section 7 | SR-1 to SR-5 |
| 36 | LIB plan L2 table; section 8.4 here | SV-1 to SV-4 |
| 32c | scan-ml-md plan section 4; section 9 here | MD-1 |

No later contributor weakens one of these. A builder can add unit tests.

## 16. Reuse inventory

| Need | Reused | Where |
|---|---|---|
| Saved-scan reader | `load_scan_set` | `src/decoy/cli/io/_scan_set.py:44` |
| Declared column names for a delimited source | `--column-names` and the source descriptor | `src/decoy/cli/scan.py:264-266` |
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
| 36 | the library store, `load_scan_set`, `decoy scan diff`, the `--column-names` option | none; a record builder, one predicate and options |
| 32c | the model resolver, the per-model threshold, the wheel pins | none |

**The P0 checker shares the routing plan's design and adds no second one.** The routing plan defines the pattern in its sections 4.3 and 4.4: a per-slice budget, an allowlist that must stay inside it, a closed list of "never allowed" cases, a script with `--base` and `--slice` that fails on a diff with no entry and on an entry with no diff, and one comparator with `must_differ` and `may_differ`. P0 uses the same interface, the same exit rules and the same names.

The code cannot be shared, for two reasons of the repo boundary. First, the engine script is test tooling in the engine repo (`E:scripts/check_boundary_diff.py`, in work on the local branch `feat/routing-c0`, not on origin yet). It is not part of the `decoy-engine` wheel, and CLI tooling must not import a private engine module. Second, the projection differs: the engine compares result objects of `run_pipeline`; the CLI compares exit codes, stderr codes and file trees. So the CLI gets its own script of about 150 lines. If routing C0 lands a part that is generic over "two baseline files and an allowlist", the P0 builder copies that part unchanged and cites its engine commit in the file header.

## 17. Placement and choke points

| New file | Directory | CODEMAP row that puts it there | Sits beside |
|---|---|---|---|
| `tests/e2e/run_boundary/` (scenarios, records, `budgets.toml`, test) | `tests/e2e/` sub-folder | new e2e tests go in a named sub-folder | `tests/e2e/run_result/` |
| `scripts/dev/check_run_boundary.py` | `scripts/dev/` | "Developer environment scripts" | `scripts/dev/lock.sh` |
| the scan record builder, the `--save` predicate and the new scan option modules | `src/decoy/cli/scanning/` | "`decoy scan` internals" | `src/decoy/cli/scanning/_detectors.py` |

Choke points (a rule that more than one site must follow):

| Rule | Enforced by construction at | Guard test | Mutation that must turn it red |
|---|---|---|---|
| A record is saved only when no column name comes from a row of the file | one predicate in `scanning/`, called by `--save` before any read. A later command that saves a scan must call the same predicate | SV-1, SV-3; a sentry that the record builder is reached only through the predicate | call the record builder from a second command with no check |
| A slice cannot edit its own budget | `budgets.toml` and the checker | P0-5 | edit the budget in a PR that touches `src/` |

## 18. Failure modes: class table

| # | Class | Where in 1.1a | Closing structure | Sentry or test | Mutation |
|---|---|---|---|---|---|
| 1 | Value-bearing output | decline entries; scan records; field names from a first row | `RouteDecline` has no value field; records hold the value-free core; `--save` takes declared names only | SR-3, L2-value-free, SV-1, SV-2 | take field names from row 1 |
| 2 | Cleanup missing on an exit path | a failed record save | a failed save warns, keeps the exit code and leaves no partial record | L2-save-failed | leave a temporary file in the library |
| 3 | State that outlives its owner | scratch of `--output-detail` | the library's 24-hour scratch rule (LIB plan) | L2-detail-scratch | write the detail outside scratch |
| 4 | Route parity and silent fallback | md against sm; a lane with no decline code | one model resolver; the SR-1 coverage guard | MD-1, SR-1 | return `None` from a decline site |
| 5 | Referential integrity | N/A: no 1.1a slice changes how keys or relationships are masked or written | none needed | the engine baseline files stay unchanged | N/A: no key path is edited |
| 6 | Untrusted input | a library record read back; a header row | the strict record reader; names are declared, not read | L2-load-envelope, SV-1 | accept a record with an extra field |
| 7 | TOCTOU, check then use | N/A: `--save` decides from the options and descriptors before any read, and writes one new record; nothing is checked and then re-read | the predicate runs once, before the scan | SV-1 asserts no read | N/A: one decision, no re-read |
| 8 | Weak test or fixture | a header fixture the engine's check already catches; a witness no output carries; a fixture that never reaches the md model | SV-1 uses the engine's documented miss; CLI-internal witnesses in P0; `needs_model` on every md test | SV-1, P0-1, P0-7 | use an obvious data row as the fixture |
| 9 | Refactor drift | the re-anchor of L2 onto moved files; the repin | no sameness claim from reading; the P0 budget per slice and for the release; existing scan tests not edited | `check_run_boundary.py` on the exact head | change a `scan diff` exit code |
| 10 | Frozen contract | `--json`, reason codes, CLI options | every change is additive and named in section 13 | SR-5, T2-parquet-compat, the frozen-surface sentry | rename a field or dump a default |

## 19. Enumerations

### Exit paths

- Success: exit `EXIT_OK` (`src/decoy/cli/exit_codes.py:45`).
- Usage refusal before any read: exit `EXIT_USAGE` (`src/decoy/cli/exit_codes.py:49`). New: `--save` with a delimited source that has no declared column names, or with a source that is not a local file.
- Findings: exit `EXIT_FINDINGS` (`src/decoy/cli/exit_codes.py:74`). No new case.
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
- No new config field and no new manifest field in 1.1a.

### Output surfaces

- The run card and `--json`: N8.
- `decoy scan` stdout and `--json`: the record id (N10).
- The library: one `scan-set` record per saved scan; scratch for `--output-detail`.
- Notifications and telemetry: no new field. A slice that adds one stops and reports.

## 20. Frozen contracts touched

All additive.

| Contract | Change | Slice | Proof |
|---|---|---|---|
| Reason registry | `route` codes for the SR-E1 gaps | SR-E1 | registry snapshot tests |
| `decoy run --json` | `native_route.declines` | SR-C1 | SR-5; the `--json` schema snapshot |
| `decoy scan --json` | `library` | L2 | T2-parquet-compat |
| CLI options | `--save`, `--library` on scan, `--output-detail` | L2 | the command-tree snapshot |
| `checksums.validate` | nine more scheme names | INTL-IDS.1 | the branch's tests |
| `scan-set/v1` record | none | L2 | L2-load-envelope |
| Engine public names | the four NER exports | M-A | the public-API snapshot |

## 21. Owner questions

Nothing is locked until the release is called. The plan is written for the recommended answers.

**Answered 2026-12-10 (owner, 1-1-OQ-BATCH): accept every recommended answer below and in plans 1.1b, 1.1c and 1.1d.**

- **OQ-3. Close row 41.** The wiring is merged (CLI #216). **Recommended: close it after PG1.**
- **OQ-4. TARGET-DUP-REFUSE.** Main refuses already, and did before 1.0. **Recommended: close the item with the P0 scenario; no warn slice, no move to 1.0.**
- **OQ-8. Does `decoy scan` save a record by default (row 36)?** The passed plan says yes, with `--no-save`. Options: (a) save by default; (b) opt in with `--save`. **Recommended: (b).** A minor must not change what a valid command writes.
- **OQ-9. If 1.1 does not fit.** **Recommended cut order:** SEAM-REASONS (2), then 82-E3b (1). Plans 1.1b, 1.1c and 1.1d each ship when they pass; none holds 1.1a.
- **OQ-16. Row 64 leaves 1.1.** The cloud lane is a stub now, with five findings to answer. **Recommended: plan it as its own release item after 1.1a and 1.1b merge**, and move row 64 and the rows that wait on it (CLOUD-CHUNKED in 1.4, row 87 in 1.8) in the roadmap by the same step. The other option is to hold 1.1 for it.
- **OQ-17. `--save` takes local files only, and a delimited file only as `--no-header --column-names` (8.2).** **Recommended: accept**; it is the rule that cannot leak a first row.
- **OQ-21. Row 29 leaves 1.1.** The pinned baseline and `--compare` are stub 1.1f, with a simpler store as the direction. **Recommended: plan it after 1.1a merges.**

OQ-1 and OQ-10 are in stub 1.1e. OQ-7 and OQ-12 are in stub 1.1f. OQ-2, OQ-11 and OQ-13 are in plan 1.1b. OQ-14 is in plan 1.1c. OQ-5 and OQ-15 are in plan 1.1d.

## 22. V2-LOG

Notes from review that do not block. "Applied" means this revision changed the text.

| Note | State |
|---|---|
| P0 hashed the `LATEST` pointer file and recorded generated run folder names | applied: section 2 fixes the run identity and leaves the pointer file out of the hashed tree; P0-4 covers the tree |
| Release dependencies and the `extras.py` order in one step | applied: one release, and every CLI consumer starts from the merged repin (14.3); the cloud writers of `extras.py` left with the cloud lane |
| The section 8 example used `on_drift: fail` with no `sha256` | moved with the baseline to stub 1.1f |
| P0 forbade a scenario whose witness fails on main, while PG1 told P0 to record one without its witness | applied: the P0 rule holds; section 4 says what PG1 does |
| The named output table left out the scheme names of INTL-IDS.1 | applied: N19 |
| Dennis round 1 and Codex round 2 V2-LOG items that were about cloud | moved with the cloud lane to stub 1.1e |
| The fill items of the corrective backlog are not placed | logged: section 11, last row |
| A redacted or cloud-aware scan record | logged: stub 1.1e, finding 5 |
| Round 1 and round 2 notes about the baseline, refs and `--compare` | moved to stub 1.1f |

## 23. Pre-mortem

It is March 2027 and 1.1a went wrong. The likely stories, and what this plan does about each:

1. **A customer value from a headerless first row was in a saved scan.** Guard: 8.2 takes declared names only; SV-1 uses the fixture the engine's check misses.
2. **A later command saved scans without the rule.** Guard: the record builder is reached only through the predicate, with a sentry.
3. **Users found `--save` refused their CSV.** Guard: the message names `--no-header --column-names`; OQ-17.
4. **A repin moved output and nobody owned the diff.** Guard: the version tokens, the release budget and the explicit-listing rule.
5. **A reviewer found a job whose output a slice changes.** That job joins P0 on main in a tests-only PR. Then the slice leaves it unchanged, or the budget is edited by a reviewed change to this plan, or the slice stops.

## 24. Not verified

- No test, build or CI run was made for this plan. Every "today on main" line comes from `git show` and `git grep` at the two bases, or from the file and line a reviewer cited.
- Whether `chunked_progress_events` passes on main today (section 4).
- Which engine test seam shows the units of an FK split. The P0 builder names it in the scenario.
- How the P0 recorder fixes the run identity (the invocation id and the clock). The builder uses the seams the existing e2e tests use.
- The number of SR-E1 gap cells. The slice measures it first.
- The routing plan's checker is not on origin. Its design was read from the routing plan, not from code.
- The conflict counts of #684 and #671 are from `git merge-tree` on 2026-12-10 and grow as main moves.
- The row plans were read for their slice tables, guarantees and test ids, not line by line.
- The test runbook and the recurring-defect catalog were not re-read. The class table uses the ten classes that `plan-lint` checks.
- The roadmap branch `docs/roadmap-1x-sections` is in review. Findings F1, F5, the two moves to stubs and the fill table correct it; the orchestrator applies them there.
