# Scan and detection

Status: current

Part of the roadmap: [ROADMAP.md](../../ROADMAP.md). Path shorthand (`E:`, `C:`, `P:`, vault) is defined there.

Rows keep their number from the pre-split track. A row number or section number that is not in a group file is a closed row (see the [shipped log](../../RECENTLY-SHIPPED.md) for the last 30 days, or the [log at the history tag](https://github.com/decoy-data/decoy/blob/docs-history-2026-12/docs/RECENTLY-SHIPPED.md) for older ones) or an old section in the roadmap snapshot of 2026-11-18 (behind the history tag).

## 0.1.0

Blocks the 0.1.0 release.

| # | Item | Repo | State | Branch, plan or handoff | After |
|---|---|---|---|---|---|
| SCAN-SOURCE-TEXT | The detectors read a number column as it stands in the file (added 2026-12-27 for 0.1.0): `decoy scan`, `init`, `fit` and `report integrity` name what a column holds also when it has empty cells or leading zeros | engine, CLI | OPEN | plans on the private tracker | |

Closed rows are in the [shipped log](../../RECENTLY-SHIPPED.md) for the last 30 days, and older ones in the [log at the history tag](https://github.com/decoy-data/decoy/blob/docs-history-2026-12/docs/RECENTLY-SHIPPED.md).

QA pass 2026-12-07 (record the `qa-scan-2026-12-07` record on CLI branch `qa/scan-2026-12-07`): CLI 9 of 17 pass, 8 are 1.x or not built. Engine 14 of 15 pass, 1 is 1.x. No finding filed. Mac only.

## Later (1.x)

Additive. Not scheduled until a 1.x release picks it up.

| # | Item | Repo | State | Branch, plan or handoff | After |
|---|---|---|---|---|---|
| 30 | 0.1.2 (decided 2026-12-10, with DRIFT-LIGHT; was 1.8). SCAN-LIB: scan snapshot library (`scan-set/v1` under `.decoy/`); the YAML references a snapshot as its baseline and the run hashes it into evidence | engine, CLI | mostly delivered by S1a (`scan-set/v1`), LIB L2 (snapshots in the library) and S3 (`scan_baseline`); the run-evidence hash is the remainder; confirm when their plans are made | none | S1a, L2, S3-engine |
| CELL-SCAN | 0.1.1 (decided 2026-12-27). The scan finds sensitive values in only some rows of a text column and reports "N of M cells". Exact patterns only. Report only | engine, CLI | NOT STARTED | plan not written | |
| 31 | 1.12 (was 1.8). DIST-INTEGRITY: opt-in pre-scan distribution capture plus a post-scan check within n%; a breach blocks in strict mode | engine, CLI | PARTLY MERGED. DI-1b MERGED (plan `plan/drift`): the `post_scan.distribution` config block (`warn` only), the gate glue and a `distribution` section in the v3 report (in engine 0.28.0). Left: DI-2 (the `on_breach` decision and a blocking mode) and the CLI half | none | SCAN-LIB, POSTSCAN-STREAM |
| 32 | 0.1.2 (decided 2026-12-10, with DRIFT-LIGHT; was 1.8). DRIFT: opt-in pre-scan drift check at run start against a SCAN-LIB baseline (`on_drift: warn` or `fail`) | engine, CLI | NOT STARTED | none | SCAN-LIB |
| 80 | 1.12 (was 1.8). F15: bound-baseline object, strict-drift publication block; scan-diff moves into an engine `scan-diff/v1` | engine, CLI | PARTLY MERGED. Plan `plan/f15-bound-baseline`. E1 and E2 MERGED: `scan_baseline.sha256` pins the baseline bytes, `on_drift: fail` needs the digest, and the drift verdict reads a bound baseline (in engine 0.28.0). Left: the slices after E2 and the CLI half | none | NAME-REMOVAL; SCAN-LIB |
| 29 | 0.1.1. SCAN-MULTI S3-cli: `--emit-config` and `--compare` (~720 lines including moved code) | CLI | Moved from 0.1.0 (decided 2026-11-22). NOT STARTED. LIB L2 is merged (CLI #595) and the S3 engine work is in the engine the CLI pins. `--emit-config` is planned in the SCAN-MULTI plan (slice S3a.2-cli); `--compare` needs a full plan, and the stub holds its design direction. SCAN-MULTI S1c.1 is CLI PR #166 | `E:docs/plans/2026-11-05-scan-multi-fk-discovery.md`; stub `C:docs/plans/stubs/1-1f-scan-baselines.md` | none open |
| 32c | 0.1.1. SCAN-ML-MD: `en_core_web_md` as an opt-in larger NER model; the small model stays the default, so existing scans keep their results (moved from 0.1.0, decided 2026-11-22; it was "make md the default"). The md model has its own `NER_MIN_RATE` (measured 0.087 against the small model's 0.211, decided 2026-11-07). On the frozen corpus and the Synthea healthcare sample, md flags notes columns whose names appear in 1 cell in 4 or 1 in 5, which the small model misses, and drops the small model's 3 false flags on clinical description columns (drug and vaccine names, lab terms). Costs a larger pinned wheel (`NER_MODEL_WHEELS` hash) and more location hits on organization names. The slice re-measures on the frozen corpora plus a clinical-vocabulary negative set before setting the constant | engine | PARTLY MERGED. M-1 MERGED (engine #616, `d57c41222`, 2026-11-17): a NER hit threshold per model (md 0.122, sm 0.211) and the md wheel pin. M-2a1 MERGED (engine #630, `612cdfd4b`, 2026-11-17): one model resolver for every NER surface. M-2a2 MERGED (engine #639, `e701c2826`, 2026-11-17): one not-installed message on every surface, and the resolved NER model in the resume fingerprint. Left: M-2a3, M-2b re-cut from "md becomes the default" to "md is selected by name", and M-3 (CLI install hints) | none | SCAN-ML M1 merged |
| SCAN-DELIMITER | 1.x (placed, see the [placement table](../releases-1x/section-5.md#corrective-themes-placed-elsewhere)). `decoy scan` and `decoy init` take `--delimiter`. The pipeline source already accepts `delimiter`, but the two commands read only comma files and `.tsv`. Today a semicolon file scans with exit 0 as one column named `customer_id;first_name;...`. Also warn when a delimited file reads as one column whose header holds `;`, a tab or a vertical bar. `decoy init` writes the delimiter into the scaffolded source. Found by the CLI feature-gap audit, decided 2026-12-09 | CLI | NOT STARTED. No plan yet | none | none |
| DRIFT-LIGHT | 1.x (0.1.2, decided 2026-12-10; cloud inputs wait for row 87). A cheap structure check before every run (decided 2026-12-09, multi-client database refresh scenario): compare a source's tables, columns and types with a scan baseline without reading the data, from the Parquet footer or the file header, local or cloud. A difference blocks the run in strict mode with a coded reason that names the table and column and no value. Optional row sampling for detector drift, with the sample size recorded. The full scan (rows 30, 32, 80) stays the reference check; this is the per-run gate for a pipeline that runs for many clients. The baseline may be a file path or a cloud object, so a short-lived container needs no local library. 1.x because it is a new opt-in mode | engine, CLI | NOT STARTED. No plan yet | plan not written | 32 DRIFT; 87 F02 for cloud sources |

### Candidates with no plan yet

Non-breaking ideas, so 1.x by rule. A candidate becomes a row in the table above when a release picks it up.

| Item | Source | Why it does not break |
|---|---|---|
| DETECT-PROFILES: Detection settings profiles: named sets of detection settings (detectors, overrides, thresholds, ML on or off) that a pipeline picks by name. | decided 2026-11-05 | New optional config key; pipelines without it are unchanged. |
| Value-based FK discovery (SCAN-MULTI plan section 7; DuckDB #14 is the same idea) | Post-V1 on demand (old list) | New scan option; declared relationships keep priority. |
| X-09 Secrets detection | Expansion candidates X-01 to X-25 | New detector. |
| 14 Relationship (PK and FK) discovery (same idea as value-based FK discovery) | DuckDB opportunities (vault `v2/duckdb/`, platform `plan/v2-duckdb-plans`) | See above. |
| 18 Trend and drift analytics across scans and reports | DuckDB opportunities (vault `v2/duckdb/`, platform `plan/v2-duckdb-plans`) | New report. |
| DUP-DEFECTS A6: `fromisoformat` with `Z` on Python 3.10 | ROADMAP row 24zd, `E:plan/dup-defects` section 13 | A hand-made profile that is refused with exit 1 today is accepted. |
| Record the detector set version a scan ran with | compatibility contract read, 2026-11-18 | New field. It lets a better default detector arrive later as a named set a config selects. |

## Maintenance

No user-visible change. Merges at any time and never gates a release.

None.

## Notes carried from the track

SCAN-MULTI plan: `E:docs/plans/2026-11-05-scan-multi-fk-discovery.md` on engine branch
`plan/scan-multi` `9b7cd9ab`; review fixes were in progress. No FK inference in V1 (users
declare relationships; value-based FK discovery is parked for 1.x, as a minor release; [post-1.0-plan.md](../post-1.0-plan.md)). Columns with no PII default to
`redact` in the starter YAML.
