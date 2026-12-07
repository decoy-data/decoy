# CLI QA run: generate group (record)

Status: record

Checklists: CLI [docs/qa/cli-v1-checklist.md](../qa/cli-v1-checklist.md) group 9 (GEN-01 to GEN-16) at CLI `5e2469cc`; engine `docs/qa/` sections 12 (generation) and 13 (fit, fidelity, DP) at engine `origin/main` `89a6a74c0` (read for the check text only). Row QA-GENERATE, low priority pass, Mac only. No cell value or secret is in this record.

## Run

| Field | Value |
|---|---|
| Date (UTC) | 2026-12-07 |
| Tester | QA agent (Claude), row QA-GENERATE |
| CLI version (`decoy --version`) | decoy 0.1.0 |
| Engine version | 0.28.11 (the lock-pinned engine in the CLI `vm-run` venv; engine `origin/main` is 0.28.12) |
| Bundle and `SHA256SUMS` digest | none: no bundle was built or installed |
| Platforms | macos-arm64 (Mac mini, through `vm-run`); one small rerun (GATE-12 generate half) ran on the Dell (WSL2) when every Mac slot was busy |
| Native companion | absent |
| Fixture project | made in a scratch folder by driver scripts: `gen-basic` (two tables), a 40-row `t1.csv`, a 600-row `fidsrc.csv`, a 5,000-row `big.csv`, pair and fan-out files. Text cells are `qamark` plus a number |

### Deviations from the conventions

1. No signed bundle exists before REL-GATE. Every check ran from the `vm-run` venv (editable CLI at the lock-pinned engine), so every pass carries the "passes only from source" caveat.
2. The venv has no native companion, so every `decoy run` was given `--no-native`.
3. The engine checks ran through the CLI (`decoy run`, `decoy validate config --json`, `decoy report fidelity`) on the lock-pinned engine 0.28.11, not through the engine API on 0.28.12. The engine worktree was used to read the check text only and was not modified.
4. Reason codes for the plan refusals (engine FIT-04, FIT-05, FIT-09) are checked in `decoy validate config --json`, because the plain-text error drops the code (QA-GEN-1).
5. GEN-03: no file larger than the 1,000,000-row `fit.max_rows` default was built. A 5,000-row file with `--rows 1000` stands in for the cap. `settings.json` was not edited.
6. GEN-04 and FIT-12 were run on a default install, as written. GEN-05 and FIT-13 need the certified runtime and are blocked.
7. FIT-07: a 144-cell pair (12 by 12 plain words) stands in for the 10 and 60 cell joints. FIT-03 was measured twice: on a default fit (redacted numeric) and on `--include-values`.
8. Generated output was compared to the fixture markers by substring search and by `scripts.qa.sweep`; no value was printed. Determinism checks compare file hashes.
9. Driver scripts were deleted before the commit.

## Group readiness

The rows board (`~/.local/state/decoy-ci/rows.json`) is the authority. A row absent from the board is read as closed, as in the config, scan and mask passes.

| Row | State on the run date |
|---|---|
| 24e, 24f, 24s | closed |
| 24g, 24j, 24k, 24l, 24m, 24o, 24w, 24x, 24y | not on the board (closed) |
| 24zc CERT-PIN-CVES | open (plan in review, build not started) |

GEN-05 cites 24zc and is blocked. No check in group 9 is marked **Not built**, and no cited row is Later in ROADMAP section 4, so nothing is recorded as 1.x.

## Results: CLI group 9, fit and generation (macos-arm64)

| Id | Exit observed | Result | Notes (value-free) |
|---|---|---|---|
| GEN-01 | 0 | pass | `value_policy` is `flagged-redacted/v2` (the checklist says v1: checklist fix owed) and `redacted_columns` is set. All five `t1` columns are withheld, and their names are printed. Sweep over the snapshot is clean |
| GEN-02 | 0 | pass | numeric columns keep real min, max and quantiles; free-text columns keep length shape only, no text. The warning says the file holds real values |
| GEN-03 | 0, 0, 1 | pass | `--rows 1000` twice gives byte-equal snapshots; `--rows 0` is refused. See deviation 5 |
| GEN-04 | 3, 0 | pass | exit 3 with a plain message; `--help` marks DP as needing a certified install |
| GEN-05 | none | blocked: row 24zc open | |
| GEN-06 | 1, 0, 0 | pass | `id,amount` refused with `contingency_top_k_kind_unsupported`. A 144-cell pair at cap 100 warns on stderr and `--json` carries `warnings` (`fit_joint_cells_truncated`, 100 kept, 44 dropped). At the default cap the warning names the same fix |
| GEN-07 | 0 | pass | numeric columns numeric; `derived` `a * 2 + id` correct on all 200 rows |
| GEN-08 | 0 | pass | `round(a / 3)` gives numbers, 0 nulls, correct on all rows |
| GEN-09 | 0, 0 | pass | null rate 0.100 in the source and 0.105 in the output; numbers keep 2 decimals. Overall fidelity 0.65 (grade D), because the fit withheld the numeric columns (QA-GEN-4) |
| GEN-10 | 1, 0 | pass, checklist fix owed | too-small domain refused at validate, nothing written, with `generate_unique_domain_too_small` (the checklist says `uniqueness_impossible`); a 500-row `uuid4` column has 500 distinct values |
| GEN-11 | 0, 1, 1 | pass | `--rows 20` prints 40 lines and writes no file; the mask table and `--vault` runs are refused |
| GEN-12 | 1 | pass | refused, nothing written |
| GEN-13 | 0, 0 | pass | with `fidelity_warn_threshold: 1.0` the warning is on stdout and in `--json` `warnings` |
| GEN-14 | 0, 0, 0, 0, 0 | pass | all five lists non-empty; templates list names healthcare, banking, insurance, retail, telecom and hr |
| GEN-15 | 0, 0, 0, 0 | fail | with `DECOY_MASTER_KEY` and a label, output is byte-equal across two seeds, and the run warns that the seed is unused. Without a key, seeds 1 and 2 differ, but the summary says nothing about the seeded path. QA-GEN-3 |
| GEN-16 | 0, 0, 0, 0 | pass | `init --preset generate` writes `pipeline.decoy` by default; with `-o pipelines/<name>/pipeline.yaml` it writes YAML. The only `mode` text in the YAML is a comment saying there is no top-level `mode:`. Both forms validate |

Generate halves of other groups, run on the way: GATE-12 (generate-only relationship with `orphan_policy: fail` validates, compiles and runs, exit 0, pass), GATE-13 (`validate compile --explain` and `--json`, exit 0, pass), GATE-15 (bare `decoy validate <file>` exit 5 and `decoy run` exit 5, nothing written, pass; `decoy validate config` exits 0 because it does not run the capacity step), GATE-16 (refused at exit 1 with all four bad columns listed by their `tables[0].generate_columns[n]` path, pass; the message names the option, not the column), DOC-03 (`decoy explain generation` names the core types, pass). The mask and compile halves were not run here.

## Results: engine section 12, generation (through the CLI)

| Id | Result | Notes (value-free) |
|---|---|---|
| GEN-01 | pass | three-table-style run twice in two processes: both file hashes equal; a different seed changes them |
| GEN-02 | pass | two `first_name` columns, 10,000 rows: equal on 57 rows, not all |
| GEN-03 | pass | `start: 100`, `step: 5` gives 100 to 120 by 5; `step: 0` refused at validate |
| GEN-04 | pass | shares 0.6996, 0.2011, 0.0992 for 0.7, 0.2, 0.1 over 100,000 rows (inside 4 standard errors); all-zero and negative weights refused |
| GEN-05 | pass | 600 children over 200 parents, 0 orphans |
| GEN-06 | pass | 60 children over 30 parents with bounds 2 to 4: every parent has 2 children; 200 children refused |
| GEN-07 | pass | `uuid4` unique: 500 distinct; a 5-category unique column at 500 rows refused at validate |
| GEN-08 | pass | `generate_unique_unsupported`, `generate_unique_conflict`, `generate_option_type`, all exit 1 |
| GEN-09 | pass | 600 distinct pairs; 1,200 rows refused |
| GEN-10 | pass | distinct counts 656 (200,000 rows, default), 255 (500 rows), 690 (200,000 rows, `pooled: false`); each reproduces across runs |
| GEN-11 | pass | `price * q` correct on all 500 rows |
| GEN-12 | pass | null share 0.2484 (inside 0.55 points of 25%); `null_probability: 1.5` refused |
| GEN-13 | pass | misspelled option, unknown `faker_type`, duplicate column name: each exit 1 |
| GEN-14 | exploratory | the city, state and postcode columns ran; coherence not scored (open point, row 24p) |
| GEN-15 to GEN-64 | not run | route-decline codes (`GenerationResult.reason` and `declines`) are API-only and out of reach of the CLI in this low-priority pass |

## Results: engine section 13, fit, fidelity and DP (through the CLI)

| Id | Result | Notes (value-free) |
|---|---|---|
| FIT-01 | pass | two fits give equal bytes |
| FIT-02 | pass | no marker or code value in the default snapshot; withheld columns are recorded |
| FIT-03 | fail | a default fit withholds the numeric column, so the generated column is a flat draw over one range: fidelity 0.0 (grade F), KS complement 0.44 at 2,000 and 100,000 rows. With `--include-values` the same column scores 0.983 (grade A). The run itself logged no fidelity warning. QA-GEN-4 |
| FIT-04 | pass | `statistical_real_categories_not_allowed` in `--json`; with `allow_real_categories` the shares are 0.467, 0.341, 0.192 against source shares of about 0.47, 0.34, 0.19 (plain text drops the code: QA-GEN-1) |
| FIT-05 | pass | `statistical_column_not_in_snapshot`, `statistical_snapshot_schema_mismatch`, `statistical_snapshot_unreadable` in `--json` |
| FIT-06 | fail | for a withheld categorical column the refusal `statistical_snapshot_values_redacted` appears. For a withheld free-text column (`contact`) the run exits 0 and writes 200 rows of word-shaped synthetic text of about 26 characters, with 0 marker hits. QA-GEN-2 |
| FIT-07 | pass (partial) | a 144-cell joint at the default cap (25) and at cap 100 both run; fit warns on truncation (`fit_joint_cells_truncated`). The 10-cell and 60-cell joints were not built |
| FIT-08 | pass | child count per parent equals the source degree list exactly (19 parents, 43 children), 0 orphans |
| FIT-09 | pass | `reference_fanout_missing`, `reference_fanout_conflict`, `generate_unique_conflict` in `--json` |
| FIT-10 | pass | the quality report from `report fidelity --json` holds none of the source labels |
| FIT-11 | pass | `--mode fail --min-score 0.9999` exits 4; `--mode report` exits 0 |
| FIT-12 | pass | same command as CLI GEN-04, exit 3 |
| FIT-13 | blocked: row 24zc open | certified stack only |

## Failures

### GEN-15: the no-key summary does not say the seeded path was used

- Command, exactly as run: `decoy run gen-basic --mode generate --no-native`, then the same with `DECOY_MASTER_KEY` set and `--key-label qa`, each with `global_settings.seed` 1 and 2.
- Config: `gen-basic` (two generate tables); only the seed differs.
- Expected: with a key the seed does not change tables; without, the summary says the seeded path is used.
- Observed: the key runs are byte-equal across seeds and warn that the seed is unused. The no-key run exits 0 and prints no line about seed or key.
- Roadmap row filed: QA-GEN-3 (NOT V1).

### FIT-03: a default fit gives a flat numeric column

- Command, exactly as run: `decoy fit data/fidnn.csv -o s.json`, a `statistical` column on `s.json`, then `decoy report fidelity data/fidnn.csv <output> --generate --json`.
- Expected: overall score at or above 0.8, no fidelity warning.
- Observed: score 0.0 (grade F) at 2,000 and 100,000 rows; 0.983 with `--include-values`; the run printed no fidelity warning.
- Roadmap row filed: QA-GEN-4 (NOT V1).

### FIT-06: a withheld free-text column generates text instead of refusing

- Command, exactly as run: a generate table with one `statistical` column on `source_column: contact` of the default `t1` snapshot.
- Expected: `plan.statistical_snapshot_values_redacted`.
- Observed: exit 0 and 200 rows of synthetic text; no fixture marker appears in it.
- Roadmap row filed: QA-GEN-2 (NOT V1).

### Engine FIT-04, FIT-05, FIT-09: plain-text refusal drops the reason code

- Observed: `error: 1 error(s) found before the run; first: not allowed. Statistical real categories not allowed..` The code appears only in `decoy validate config --json`, and the text has a stray "not allowed." and a double period.
- Roadmap row filed: QA-GEN-1 (NOT V1).

## Blocked checks and checklist fixes owed

- GEN-05 and FIT-13: row 24zc open.
- GEN-01: `value_policy` is `flagged-redacted/v2`.
- GEN-10: the validate code is `generate_unique_domain_too_small`.
- GEN-03: needs a file above 1,000,000 rows, or a documented way to set `fit.max_rows` for QA.
- GEN-16: say that the default file is `pipeline.decoy` and that `-o x.yaml` gives YAML.
- GATE-15: say `decoy validate <file>` (not `validate config`) is the capacity-checking form.
- GATE-16: the message names the option by path, not the column name.
- Engine FIT-01 to FIT-06: say that a default fit withholds numeric columns named like money, so a numeric `statistical` check needs `--include-values`.

## Summary

| Section | Pass | Fail | Blocked | Not run | 1.x |
|---|---|---|---|---|---|
| CLI group 9, GEN-01 to 16 | 14 | 1 | 1 | 0 | 0 |
| Engine 12, GEN-01 to 14 | 13 | 0 | 0 | 0 (1 exploratory) | 0 |
| Engine 12, GEN-15 to 64 | 0 | 0 | 0 | 50 | 0 |
| Engine 13, FIT-01 to 13 | 10 | 2 | 1 | 0 | 0 |

- Group verdict: fail. QA-GEN-1 to QA-GEN-4 are all NOT V1.
- Marker sweep (`python -m scripts.qa.sweep --needles data/markers.txt` over every captured stdout, stderr, snapshot and report, plus a substring search of the same files and of every generated output built from a `t1` snapshot): clean, 267 files over the runs. The mask secret is in no captured file.
