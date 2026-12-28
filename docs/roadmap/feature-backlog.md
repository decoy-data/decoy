# Feature backlog: unscheduled additive work beyond 0.1.0

Status: current

Part of the roadmap: [ROADMAP.md](../ROADMAP.md). Added to the repo on 2026-12-11 (decided 2026-12-11: the feature backlog must live in the repo as retained future work). The order to build in is in [future-work.md](future-work.md). The corrective list is indexed in [corrective-backlog.md](corrective-backlog.md), with one file per area in [corrective/](corrective/).

This is the one list of new capability that has no release slot: new features, formats, strategies, sources, UX and platform work. Items that already have a roadmap row link to that row instead of repeating it. Not in this list: bugs, gaps in existing behavior, test and doc fixes (those are in [corrective-backlog.md](corrective-backlog.md)), anything already shipped, and anything that is already a 0.1.0 row.

Each item ends with a rank tag, a planner's first pass (2026-12-11):

`{imp: H|M|L, size: S|M|L|XL, wave: 1|2|3|2.0, needs: <ids>}`

| Field | Meaning |
|---|---|
| `imp` | Importance. How many common users the item helps and how much, judged against the V1 goal: the fastest engine for the most common scenarios. H helps most users or removes a blocker. M helps a clear group. L helps few users or is a nice extra. |
| `size` | Rough build effort. S is under 2 days. M is up to a week. L is up to 3 weeks. XL is larger. |
| `wave` | Build priority, independent of release. 1 is built first, 2 next, 3 later. 2.0 needs a compatibility break under [post-1.0-plan.md](post-1.0-plan.md). An item can be wave 1 and still have a later release, or none. Ship order comes from the release tables in [releases-1x.md](releases-1x.md) and `releases-1x/section-*.md`. |
| `needs` | Items that must ship first. |

Items with a release slot say "(placed)" and link to the placement table in section 5. Items with no slot are grouped for release in [releases-1x/section-5.md](releases-1x/section-5.md). The slot is information, not a ranking. The `FB-nnn` ids are stable ids that only this file uses; other ids are 1.x ids or roadmap row ids. Items where `needs` is blank have no prerequisite in this file. The prerequisites of placed items are in the placement table.

Items on this page: 213 (94 of them point at an existing roadmap row).

Counts per area:

- Sources and formats: 20
- Integrations and delivery: 22
- Masking strategies: 16
- Keys, vault and policy: 10
- Generation and fit: 15
- Privacy and evaluation: 10
- CLI and .decoy language: 16
- Init and scan: 16
- Local library and reports: 5
- Run behavior and reliability: 12
- Performance and scale: 57
- Platform and UI: 9
- Release and distribution: 5

How to add: append one line under the right area, in the form `- [ID] <name>: <one sentence of what the user gets> (sources: <file>#<row id>)`. Use the existing id (a 1.x id or a roadmap row id). Use the next free `FB-nnn` only when no id exists. If the idea is already listed, add your source to that line instead of a second line. End the line with a rank tag. Update the counts above in the same edit. When an item gets a roadmap row, replace its text with a link to the row. New items go in through a docs PR.

Source paths: bare names such as `groups/connect.md` and `releases-1x.md` are under `docs/roadmap/`. `engine repo docs/backlog/` and `platform repo docs/backlog/` name files in the other two repositories.

## Sources and formats

- [AVRO-ORC] Avro and ORC files: see the row in [groups/connect.md](groups/connect.md) {imp: M, size: M, wave: 3}
- [X-02] JSON and JSONL files with path masking: use JSON documents and JSON Lines files as sources and targets and mask by path such as `$.items[*].card_number` (sources: groups/connect.md#candidates) {imp: H, size: L, wave: 2, needs: 82}
- [82] F07 nested path discovery: see the row in [groups/connect.md](groups/connect.md) {imp: M, size: L, wave: 3}
- [82-E3b] Several rules per nested column: put more than one masking rule on one nested JSON column (sources: groups/connect.md#82; releases-1x.md#82-E3b) {imp: M, size: S, wave: 1}
- [NESTED-NATIVE] Mask inside native nested columns: mask fields such as `address.street` or `tags[*]` inside Parquet and Arrow struct, list and map columns (sources: releases-1x.md#NESTED-NATIVE; groups/connect.md#candidates) {imp: M, size: L, wave: 3, needs: 82}
- [X-03] Excel workbooks: read sheets from `.xlsx` as tables and write a masked workbook (sources: groups/connect.md#candidates) {imp: M, size: M, wave: 3}
- [X-04] XML with path masking: mask XML files by path, including attributes, with safe parsing of untrusted input (sources: groups/connect.md#candidates) {imp: L, size: L, wave: 3}
- [X-05] Delta Lake and Apache Iceberg tables: read a table version and write a masked table as a new commit (sources: groups/connect.md#candidates) {imp: M, size: L, wave: 3}
- [SRC-PREFIX] Part files as one table: see the row in [groups/connect.md](groups/connect.md) ([placed](releases-1x/section-5.md#corrective-themes-placed-elsewhere)) {imp: H, size: M, wave: 1, needs: 64}
- [F05] Fixed-width streaming: process large fixed-width files without loading them whole (sources: groups/connect.md#F05) {imp: L, size: M, wave: 3}
- [CSV-SOURCE-ENCODING] Non-UTF-8 CSV sources: see the row in [groups/connect.md](groups/connect.md) ([placed](releases-1x/section-5.md#corrective-themes-placed-elsewhere)) {imp: H, size: S, wave: 1}
- [CSV-TARGET-DIALECT] CSV target options: see the row in [groups/connect.md](groups/connect.md) ([placed](releases-1x/section-5.md#corrective-themes-placed-elsewhere)) {imp: M, size: S, wave: 1}
- [FB-001] COBOL copybook import: build a fixed-width layout from a COBOL copybook file (sources: inbox.md#2026-11-19 layout_file note) {imp: L, size: M, wave: 3}
- [F38] Dataset metadata preserve: keep or redact file and column comments, units and sidecars, opt-in only (sources: 2.0-holding.md#F38) {imp: L, size: M, wave: 3}
- [X-19] File metadata scrubbing: remove or rewrite hidden metadata such as image EXIF and PDF author fields (sources: groups/mask.md#candidates) {imp: L, size: M, wave: 3}
- [X-20] Document redaction: find PII in PDF, DOCX and email files and write a redacted file that keeps the layout (sources: groups/connect.md#candidates) {imp: L, size: XL, wave: 3}
- [X-21] DICOM de-identification: clean header tags and burned-in text of medical images (sources: groups/connect.md#candidates) {imp: L, size: XL, wave: 3}
- [X-22] OCR redaction: find and cover text in images and scans (sources: groups/connect.md#candidates) {imp: L, size: XL, wave: 3}
- [X-23] Faces and licence plates: blur or replace faces and plates in images and video (sources: groups/connect.md#candidates) {imp: L, size: XL, wave: 3}
- [X-24] Audio redaction: bleep or silence spoken names, numbers and addresses in recordings (sources: groups/connect.md#candidates) {imp: L, size: XL, wave: 3}

## Integrations and delivery

- [64] CLI-CLOUD: see the row in [groups/connect.md](groups/connect.md) (planned for 0.1.1) {imp: H, size: L, wave: 1}
- [87] F02 SFTP and cloud scan: see the row in [groups/connect.md](groups/connect.md) (planned for 1.8) {imp: M, size: L, wave: 3, needs: 64}
- [FB-002] SFTP host-key pinning: pin the server host-key fingerprint, opt-in (sources: groups/connect.md#candidates; findings-register.md) {imp: L, size: S, wave: 3, needs: 87}
- [FB-003] Azure Blob storage: use Azure Blob as a source and a target like S3 and GCS (sources: releases-1x/section-2.md#0.1.4) {imp: M, size: M, wave: 2, needs: 64}
- [CLOUD-CHUNKED] Larger-than-memory cloud delivery: see the row in [groups/connect.md](groups/connect.md) (planned for 0.1.4) {imp: H, size: L, wave: 2, needs: 64}
- [64b] CLI-DB-SRC: see the row in [groups/connect.md](groups/connect.md) (planned for 0.1.5) {imp: H, size: L, wave: 2}
- [DB-NEXT] One more database source: MySQL or SQL Server as a source, chosen at plan time (planned for 0.1.5) (sources: releases-1x/section-2.md#0.1.5) {imp: M, size: L, wave: 2, needs: 64b}
- [SNOWFLAKE] Snowflake source: read from Snowflake (planned for 0.1.5) (sources: releases-1x/section-2.md#0.1.5) {imp: M, size: L, wave: 2, needs: 64b}
- [WAREHOUSE] DuckDB attach and warehouse sources: see the row in [groups/connect.md](groups/connect.md) {imp: M, size: L, wave: 2}
- [X-06] Other databases: BigQuery, MariaDB and the other of MySQL or SQL Server, with MongoDB later (sources: groups/connect.md#candidates) {imp: L, size: XL, wave: 3, needs: DB-NEXT}
- [FB-004] Write masked output back into a database: deliver a masked table to a database target (sources: groups/connect.md#candidates) {imp: M, size: L, wave: 3, needs: 64b}
- [FB-005] SQL filters on sources: filter a source with an optional SQL clause (sources: groups/connect.md#candidates) {imp: M, size: S, wave: 2, needs: 64b}
- [86] F01 PostgreSQL write target: see the row in [groups/connect.md](groups/connect.md) {imp: M, size: XL, wave: 3, needs: 64b}
- [GREENMASK-PARITY] Postgres refresh workflow parity: deliver and evaluate a masked Postgres test-data refresh against a current Greenmask release (sources: groups/connect.md#GREENMASK-PARITY) {imp: M, size: M, wave: 3, needs: 86}
- [X-07] Streaming and CDC masking: mask Kafka topics and Debezium change events with the same keys as batch (sources: groups/run.md#candidates) {imp: L, size: XL, wave: 3}
- [F42] Unix streams: read from stdin and write to stdout in a shell pipeline (sources: groups/connect.md#F42) {imp: M, size: M, wave: 3}
- [F49] Clone-system handoff: hand a published masked output to a database clone system (sources: groups/connect.md#F49) {imp: L, size: M, wave: 3, needs: 86}
- [F50] Native masking-policy export: export Decoy policy as a database vendor's native masking policy, with drift checks (sources: groups/mask.md#F50) {imp: L, size: L, wave: 3}
- [F39] OpenLineage export: write run evidence as OpenLineage events for data catalogs (sources: groups/trust.md#F39) {imp: L, size: M, wave: 3}
- [F40] Plugin SDK: add strategies, providers, detectors, readers and writers from separate packages through a stable contract (sources: groups/mask.md#F40) {imp: M, size: XL, wave: 3}
- [FB-006] Job-outcome notifications: notify on success as well as failure, and a CLI `--notify` flag (sources: groups/run.md#candidates; platform repo docs/backlog/v2-candidate-plan.md#7) {imp: L, size: S, wave: 3}
- [FB-054] Readable-sink protocol for wrapper sinks: a foreign or wrapper sink declares that it can be read back, so a job with relationships can use it without staying resident ([placed](releases-1x/section-5.md#corrective-themes-placed-elsewhere)) {imp: L, size: M, wave: 3}

## Masking strategies

- [INTL-IDS] International identifiers: see the row in [groups/mask.md](groups/mask.md) (INTL-IDS.1 planned for 0.1.1, .2 and .3 for 1.6) {imp: M, size: M, wave: 1}
- [X-08] Region disguises and detectors: disguises for UK GDPR, PIPEDA, LGPD, APPI and DPDP, and detectors for the non-US identifiers (sources: groups/mask.md#candidates) {imp: M, size: L, wave: 3, needs: INTL-IDS}
- [MASK-KEEP] Masks that keep part of a value: see the row in [groups/mask.md](groups/mask.md) (planned for 0.1.1) {imp: H, size: M, wave: 1}
- [OUTPUT-CASE] Letter case of output text: see the row in [groups/mask.md](groups/mask.md) (planned for 0.1.1) {imp: M, size: M, wave: 1}
- [DATE-ENTITY] Per-entity date shift: see the row in [groups/mask.md](groups/mask.md) (planned for 1.9) {imp: M, size: M, wave: 2, needs: 79b}
- [X-13] Time-series and event masking: noise for numeric series and masks that keep event order and gaps (sources: groups/mask.md#candidates) {imp: L, size: L, wave: 3}
- [F08] Coherent free-text identities: a name in a note masks to the same value as the structured column, opt-in (sources: 2.0-holding.md#F08; post-1.0-plan.md) {imp: M, size: L, wave: 3}
- [F47] Healthcare packs: ready-made journeys, datasets and message packs for healthcare (sources: groups/mask.md#F47) {imp: L, size: L, wave: 3}
- [F17] Portable disguise bundles: export and import compliance preset bundles between projects (sources: groups/mask.md#F17) {imp: L, size: M, wave: 3}
- [HC1-CORPORA] Full code-set corpora: ICD-10-CM, HCPCS, NDC and MCC corpora with a dated update path, chosen by config (sources: 2.0-holding.md#HC1-CORPORA; engine repo docs/backlog/hc-1-codeset-slice2-and-hardening-tail.md) {imp: L, size: M, wave: 3}
- [FB-007] Temporal and decimal Faker sources: deterministic Faker output for date, time and decimal columns ([placed](releases-1x/section-5.md#corrective-themes-placed-elsewhere)) (sources: groups/mask.md#candidates; the platform V2 candidate plan) {imp: M, size: S, wave: 2}
- [FB-008] NDC therapeutic-chapter derivation: derive a therapeutic chapter from an NDC code through an ATC mapping (sources: groups/mask.md#candidates; platform repo docs/backlog/v2-candidate-plan.md#secondary) {imp: L, size: S, wave: 3}
- [FB-009] Wider `windowed_date` range: accept anchors and results outside 1700 to 2200 (sources: groups/mask.md#candidates; platform repo docs/backlog/v2-candidate-plan.md#phase-F) {imp: L, size: S, wave: 3}
- [FB-010] Conditional hashing of number columns: `when:` hashing on a number column, with a string output for the hashed rows (sources: groups/mask.md#candidates; platform repo docs/backlog/v2-candidate-plan.md#11) {imp: L, size: S, wave: 3}
- [FB-011] Faker pool snapshot: ship Decoy's own copy of the Faker pools so the Faker dependency can be upgraded in 1.x (sources: groups/mask.md#candidates; 2.0-holding.md#Faker data) {imp: M, size: L, wave: 3}
- [FB-012] Sibling reads of the resolved FK key: an explicit `when:` form that sees the masked parent key (sources: 2.0-holding.md#F2 follow-up) {imp: L, size: S, wave: 3}

## Keys, vault and policy

- [79b] F09 rotation and remap: see the row in [groups/mask.md](groups/mask.md) (planned for 0.1.2) {imp: M, size: L, wave: 2}
- [83] F13 external key stores: see the row in [groups/mask.md](groups/mask.md) (planned for 0.1.2) {imp: H, size: L, wave: 2}
- [81] F16 policy selectors: see the row in [groups/mask.md](groups/mask.md) (planned for 1.9) {imp: M, size: L, wave: 3}
- [TOKEN-VAULT-MAC] Token vault integrity and encryption: see the row in [groups/mask.md](groups/mask.md) (planned for 0.1.2) {imp: M, size: M, wave: 2}
- [CLIENT-KEYS] One mask key per client: see the row in [groups/mask.md](groups/mask.md) (planned for 0.1.2) {imp: M, size: M, wave: 2, needs: PIPE-PARAMS, 83, 79b}
- [VAULT-STREAM] Reversible vault on large runs: `--vault` on chunked, out-of-core and sink runs through a staged two-step publish (planned for 0.1.4) (sources: groups/mask.md#candidates; releases-1x/section-2.md#0.1.4) {imp: M, size: L, wave: 2}
- [TOKENIZE-CHUNKED] Tokenize on chunked routes: run `decoy tokenize` on tables too large for memory (planned for 0.1.4) (sources: groups/mask.md#candidates; releases-1x/section-2.md#0.1.4) {imp: M, size: M, wave: 2, needs: VAULT-STREAM}
- [FB-013] De-tokenize: let permitted users map a token back to the original, after an auth-model decision (sources: groups/mask.md#candidates; platform repo docs/backlog/v2-candidate-plan.md#1) {imp: M, size: L, wave: 3}
- [FB-014] Cross-job joinable masking: an explicit join-group option so separate jobs mask the same value the same way (sources: groups/mask.md#candidates; platform repo docs/backlog/v2-candidate-plan.md#3) {imp: M, size: M, wave: 3}
- [FB-015] Digest pins for custom providers: a run refuses a provider file whose SHA-256 does not match the pipeline (sources: releases-1x/section-2.md#0.1.5) {imp: L, size: S, wave: 2}

## Generation and fit

- [24qb] GEN-TYPES distribution families: see the row in [groups/generate.md](groups/generate.md) (planned for 1.6) {imp: M, size: M, wave: 2}
- [EDGE-CASES] Edge-case test data: see the row in [groups/generate.md](groups/generate.md) (planned for 1.6) {imp: M, size: S, wave: 2}
- [COPULA] Joint-distribution synthesis: see the row in [groups/generate.md](groups/generate.md) (planned for 1.7) {imp: M, size: XL, wave: 3}
- [F48] Statistical synthesis backend: an optional model-based synthesis backend with its own evaluation (sources: groups/generate.md#F48) {imp: L, size: XL, wave: 3, needs: COPULA}
- [X-15] Multi-table synthesis: synthesize a whole relational schema with realistic row counts per parent (sources: groups/generate.md#candidates) {imp: M, size: XL, wave: 3, needs: COPULA}
- [X-16] Generate from a schema: build a starter generate config from SQL DDL, a dbt manifest, JSON Schema or OpenAPI (sources: groups/generate.md#candidates) {imp: H, size: M, wave: 3}
  The SQL part was roadmap row INIT-DDL (engine and CLI, not started, after INIT-FK-KEYS): `decoy init` reads a file of `CREATE TABLE` statements with keys, with no database and no data access, parses it with sqlglot, and writes the column types and foreign keys as a generate scaffold for review (decided 2026-12-16, from the outside review of the EqualExperts `decoy` tool; moved here 2026-12-25).
- [PATTERN-GEN] Values from a pattern (engine and CLI, not started): a generation provider that builds strings from a regular expression, for phone numbers, IDs and similar formats, with an established library (exrex, rstr or a Hypothesis `from_regex` style generator), a length cap and a seeded, deterministic draw (decided 2026-12-16, from the outside review of the EqualExperts `decoy` tool; moved here from the roadmap 2026-12-25) {imp: M, size: S, wave: 3}
- [X-18] Sequential and event synthesis: synthetic event streams per entity such as transactions, logs and claims (sources: groups/generate.md#candidates) {imp: L, size: XL, wave: 3}
- [F46] Reusable QA scenarios: a scenario compiler and case library for test data (sources: groups/generate.md#F46) {imp: L, size: L, wave: 3}
- [FB-016] Certified DP stack for normal users: a differential-privacy fit works on a default install and on a supported Python, not only CPython 3.10 (sources: groups/generate.md#candidates; releases-1x/section-2.md#0.1.3) {imp: L, size: M, wave: 2}
- [FB-017] Per-provider options and `unique`: options and a uniqueness switch on `type: provider` columns (sources: groups/generate.md#candidates) {imp: M, size: S, wave: 2}
- [HC5-FIT-CLI] High-cardinality fit in the CLI: `decoy fit` takes `high_cardinality_columns` (engine half merged) (sources: groups/generate.md#candidates; engine repo docs/backlog/hc-5-cli-fit-wiring.md) {imp: M, size: S, wave: 2}
- [FB-018] Generate columns on a masked table: add generated columns beside masked ones in one table ([placed](releases-1x/section-5.md#corrective-themes-placed-elsewhere)) (sources: groups/generate.md#candidates) {imp: M, size: M, wave: 2}
- [FB-019] Streamed bounded generation: generate 100M-row tables with bounded memory under a new generation version (sources: 2.0-holding.md#Phase F; platform repo docs/backlog/v2-candidate-plan.md#phase-F) {imp: M, size: L, wave: 3, needs: BEHAVIOR-VERSION}
- [FB-053] Number-type inference for computed columns: infer the number type of a computed column such as `lid * 2`, so a per-parent aggregate does not need `output_type` {imp: L, size: S, wave: 2}

## Privacy and evaluation

- [ANON] Formal anonymity: see the row in [groups/trust.md](groups/trust.md) (planned for 1.10) {imp: M, size: XL, wave: 3, needs: 69}
- [69] F35 quality contracts: see the row in [groups/trust.md](groups/trust.md) (planned for 1.10) {imp: M, size: L, wave: 3}
- [68] F36 cross-column invariants: see the row in [groups/trust.md](groups/trust.md) (planned for 1.10) {imp: L, size: L, wave: 3}
- [70] F32 support bundles: see the row in [groups/trust.md](groups/trust.md) (planned for 1.11) {imp: L, size: M, wave: 3, needs: 69}
- [72] F33 signed evidence: see the row in [groups/trust.md](groups/trust.md) (planned for 0.1.2) {imp: M, size: M, wave: 2}
- [78] F10 lock envelope: see the row in [groups/trust.md](groups/trust.md) (planned for 1.11) {imp: L, size: L, wave: 3}
- [31] DIST-INTEGRITY: see the row in [groups/scan.md](groups/scan.md) (planned for 1.12) {imp: M, size: M, wave: 3}
- [F12] Customer regression suites: a golden registry and rehearsal run a customer can keep (sources: groups/trust.md#F12) {imp: L, size: L, wave: 3}
- [FB-020] Source-versus-output compare and leak check: a command that compares a source and its masked output (now the row [SRC-OUT-COMPARE](groups/trust.md), [placed](releases-1x/section-5.md#corrective-themes-placed-elsewhere)) {imp: H, size: M, wave: 1, needs: see the placement table}
- [FB-021] Support bundle as Parquet: write support bundle data as Parquet, old format stays default (sources: groups/trust.md#candidates) {imp: L, size: S, wave: 3, needs: 70}

## CLI and .decoy language

- [LANG-SIDECAR] Compiled-YAML sidecar: see the row in [groups/config.md](groups/config.md) (planned for 0.1.1) {imp: L, size: S, wave: 1}
- [PIPE-PARAMS] Pipeline parameters: see the row in [groups/config.md](groups/config.md) (planned for 0.1.1) {imp: H, size: M, wave: 1}
- [OPTIONAL-TABLES] Optional tables and columns: see the row in [groups/config.md](groups/config.md) ([placed](releases-1x/section-5.md#corrective-themes-placed-elsewhere)) {imp: M, size: M, wave: 2, needs: PIPE-PARAMS}
- [INIT-RULES] User rule files for init: see the row in [groups/config.md](groups/config.md) (planned for 0.1.1) {imp: M, size: M, wave: 1}
- [PROJECT-LAYOUT] Project folder layout: see the row in [groups/config.md](groups/config.md) (planned for 0.1.2) {imp: M, size: M, wave: 2, needs: PIPE-PARAMS}
- [BEHAVIOR-VERSION] Behavior version key: one key for generation, detection and profiling; no key means 0.1.0 behavior (planned for 0.1.1) (sources: releases-1x/section-1.md#0.1.1) {imp: H, size: M, wave: 1}
- [F18] Config composition: includes and inheritance for pipeline configs (sources: groups/config.md#F18) {imp: M, size: M, wave: 3}
- [F19] Semantic diff and repair: compare two pipelines by meaning and apply reviewed repair patches (sources: groups/config.md#F19) {imp: L, size: L, wave: 3}
- [F41] Expression evaluator preview: a command that previews a rule or expression on sample values (sources: groups/config.md#F41) {imp: L, size: S, wave: 3}
- [F20] Config migration: a `migrate` command that writes a new config schema version (sources: 2.0-holding.md#F20) {imp: L, size: M, wave: 2.0}
- [F11] Output ordering and byte reproducibility: opt-in stable row order and identical bytes between runs (sources: 2.0-holding.md#F11) {imp: M, size: M, wave: 3}
- [WIDE-SIGNATURES] Config objects for the engine API: config objects beside the wide `run_pipeline` and `stream_table` signatures (sources: 2.0-holding.md#WIDE-SIGNATURES) {imp: L, size: M, wave: 2.0}
- [FB-022] `decoy convert` suggestions: write the column classifier's type guesses as suggested rules in a `.decoy` file (sources: groups/config.md#candidates) {imp: L, size: S, wave: 3}
- [FB-023] New helper commands: `secret generate`, `ci init`, `subset init`, `report summary` and help panels ([placed](releases-1x/section-5.md#corrective-themes-placed-elsewhere)) (sources: inbox.md#first-user QA) {imp: M, size: S, wave: 2}
- [FB-024] Sample preview and dry run: `decoy run --dry-run` and a deterministic sample preview ([placed](releases-1x/section-5.md#corrective-themes-placed-elsewhere)) (sources: groups/run.md#candidates; inbox.md#first-user QA) {imp: H, size: M, wave: 1}
- [FB-055] Hard-link-aware layout identity: two hard-linked target names count as separate destinations where the writer can keep them apart; today the layout gate refuses them ([placed](releases-1x/section-5.md#corrective-themes-placed-elsewhere)) {imp: L, size: M, wave: 3}

## Init and scan

- [29] SCAN-MULTI S3-cli: see the row in [groups/scan.md](groups/scan.md) (planned for 0.1.1) {imp: M, size: M, wave: 1, needs: 36}
- [32c] SCAN-ML-MD: see the row in [groups/scan.md](groups/scan.md) (planned for 0.1.1) {imp: L, size: S, wave: 1}
- [30] SCAN-LIB: see the row in [groups/scan.md](groups/scan.md) (planned for 0.1.2) {imp: M, size: M, wave: 2, needs: 36}
- [32] DRIFT: see the row in [groups/scan.md](groups/scan.md) (planned for 0.1.2) {imp: H, size: M, wave: 2, needs: 30}
- [DRIFT-LIGHT] Structure drift check: see the row in [groups/scan.md](groups/scan.md) (planned for 0.1.2) {imp: H, size: S, wave: 2, needs: 32}
- [80] F15 bound baseline: see the row in [groups/scan.md](groups/scan.md) (planned for 1.12) {imp: L, size: M, wave: 3, needs: 32}
- [SCAN-DELIMITER] Delimiter option for scan and init: see the row in [groups/scan.md](groups/scan.md) ([placed](releases-1x/section-5.md#corrective-themes-placed-elsewhere)) {imp: M, size: S, wave: 1}
- [DETECT-PROFILES] Detection profiles: named sets of detectors, thresholds and ML settings that a pipeline picks by name (sources: groups/scan.md#candidates) {imp: L, size: M, wave: 3}
- [X-09] Secrets detection: detect API keys, JWTs, private keys and connection-string passwords in columns and text (sources: groups/scan.md#candidates) {imp: M, size: M, wave: 3, needs: FB-028}
- [X-11] Better free-text detection: more detectors, context scoring and an optional zero-shot model, as a new opt-in detector set (sources: 2.0-holding.md#X-11; engine repo docs/backlog/tx-freetext-ner-implementation.md) {imp: M, size: L, wave: 3, needs: FB-028}
- [FB-025] Whole-file profiling aggregates: exact whole-file profile numbers, behind a profile version (sources: 2.0-holding.md#DuckDB 9) {imp: L, size: M, wave: 3}
- [FB-026] Trend and drift analytics: trends across scans and reports (sources: groups/scan.md#candidates) {imp: L, size: M, wave: 3, needs: 30}
- [FB-027] Relationship discovery from values: find PK and FK relationships by value overlap and add a `relationships detect` command (sources: groups/scan.md#candidates; inbox.md#first-user QA) {imp: H, size: M, wave: 3}
- [FB-028] Detector set version: record which detector set a scan ran with, so a better default can arrive as a named set (sources: groups/scan.md#candidates) {imp: M, size: S, wave: 2, needs: BEHAVIOR-VERSION}
- [FB-051] Multi-table drift baseline in CI: the CI drift check accepts a multi-table baseline through a `table:` key in the drift manifest ([placed](releases-1x/section-5.md#corrective-themes-placed-elsewhere)) {imp: M, size: S, wave: 2, needs: 29, 32}
- [INIT-EXPLAIN] Help for init notes (CLI, not started, started from and after INIT-REVIEW-QUIET): a `decoy explain init` topic that explains each kind of note that `decoy init` prints, rendered from the engine legend (decided 2026-12-21; moved here from the roadmap 2026-12-25) {imp: L, size: S, wave: 3}

## Local library and reports

- [36] L2-cli: see the row in [groups/library.md](groups/library.md) (planned for 0.1.1) {imp: M, size: M, wave: 1}
- [38] L3b-cli: see the row in [groups/library.md](groups/library.md) (planned for 0.1.3) {imp: L, size: M, wave: 2, needs: 36}
- [42] L5b-cli: see the row in [groups/library.md](groups/library.md) (planned for 0.1.3) {imp: L, size: M, wave: 2, needs: 36}
- [FB-029] User-level library store: a library in the user's home that all projects share (sources: groups/library.md#candidates) {imp: L, size: M, wave: 3}
- [FB-030] Local catalog: a searchable catalog of scans, runs and evidence (sources: groups/library.md#candidates) {imp: L, size: M, wave: 3, needs: 36}

## Run behavior and reliability

- [58b] F25 quotas: see the row in [groups/run.md](groups/run.md) (planned for 0.1.3) {imp: L, size: M, wave: 2}
- [61b] DELIV best-effort: see the row in [groups/run.md](groups/run.md) (planned for 0.1.3) {imp: M, size: M, wave: 2}
- [74b] F26 `decoy cleanup`: see the row in [groups/run.md](groups/run.md) (planned for 0.1.3) {imp: M, size: S, wave: 2}
- [85] F23 resume: see the row in [groups/run.md](groups/run.md) (planned for 0.1.1) {imp: H, size: M, wave: 1}
- [DELTA-RUNS] Delta runs: see the row in [groups/run.md](groups/run.md) {imp: H, size: XL, wave: 3}
- [SEAM-REASONS] Decline reasons for the unified-slice lane: say why a job left the fast lane, in the result and the CLI (sources: groups/run.md#candidates; releases-1x/section-1.md#0.1.1) {imp: M, size: S, wave: 1}
- [SEAM-EXPLAIN] Physical plan explainer: record the driver, column operators and rejected alternatives of every job in evidence (sources: groups/run.md#candidates) {imp: L, size: M, wave: 2, needs: SEAM-REASONS}
- [F28] Local execution node: an optional local daemon beside the CLI and platform workers (sources: groups/run.md#F28) {imp: L, size: L, wave: 3}
- [FB-031] Enforced capacity admission: an opt-in mode where F24 refuses a run that would not fit (sources: 2.0-holding.md#F24 enforced admission) {imp: L, size: S, wave: 3}
- [FB-032] Chunk-level resume: resume inside a table, not only at table level (sources: groups/run.md#candidates) {imp: L, size: L, wave: 3, needs: 85}
- [FB-033] Subset from non-Parquet sources: subset CSV and other sources, not only Parquet ([placed](releases-1x/section-5.md#corrective-themes-placed-elsewhere)) (sources: groups/run.md#candidates) {imp: H, size: M, wave: 2}
- [FB-052] Progress events on the chunked mask route: `decoy run --chunked` emits mask phase events, so a trace and the progress display show the mask phases {imp: M, size: S, wave: 1}

## Performance and scale

Until 1.0 the output may change, and the changelog names the change (decided 2026-12-26).

- [RUST-DATE-TEXT] Rust date and text paths: see the row in [groups/mask.md](groups/mask.md) (planned for 0.1.1) {imp: H, size: L, wave: 1}
- [CHUNK-PARALLEL] Parallel chunks: see the row in [groups/run.md](groups/run.md) (planned for 0.1.1) {imp: H, size: L, wave: 1}
- [WHOLE-COLUMN-PREPASS] Two-pass chunked lane: see the row in [groups/run.md](groups/run.md) (planned for a fix release) {imp: M, size: M, wave: 1}
- [FK-CHUNKED-HASH-CHILD] Native hash child on the chunked FK lane: see the row in [groups/run.md](groups/run.md) {imp: H, size: M, wave: 1}
- [FK-CHUNKED-NATIVE] Native non-key columns on the chunked FK lane: see the row in [groups/run.md](groups/run.md) {imp: H, size: L, wave: 1, needs: FK-CHUNKED-HASH-CHILD}
- [FF-NATIVE-SEAM] Native seam on the full-frame route: see the row in [groups/run.md](groups/run.md) {imp: M, size: M, wave: 1}
- [UNIFIED-MULTI-TABLE] Unified native slice per table in a multi-table job with no FK: see the row in [groups/run.md](groups/run.md) {imp: H, size: M, wave: 1}
- [PER-COLUMN-ROUTING-S2] Shared full-frame pass: see the row in [groups/run.md](groups/run.md) {imp: H, size: M, wave: 1}
- [OOC-NATIVE-GAPS] Three native gaps on the out-of-core route: see the row in [groups/run.md](groups/run.md) {imp: M, size: M, wave: 2}
- [OOC-QUARANTINE] Quarantine on the out-of-core route: see the row in [groups/run.md](groups/run.md) {imp: M, size: M, wave: 2}
- [OOC-DATE-BUCKET] Out-of-core `date_shift` and bucketize, so large FK jobs with dates stay on the out-of-core route: see the row in [groups/run.md](groups/run.md) {imp: M, size: M, wave: 2, needs: OOC-QUARANTINE}
- [MIXED-ARROW-ECHO] Mixed route accepts generated nulls: see the row in [groups/run.md](groups/run.md) {imp: L, size: S, wave: 2}
- [ROUTING-END-STATE] One written routing target: one decider, one value-free decision record: see the row in [groups/run.md](groups/run.md) {imp: M, size: L, wave: 1}
- [RUN-EVENTS] Value-free run events, one vocabulary on every route: see the row in [groups/run.md](groups/run.md) {imp: M, size: M, wave: 1, needs: ROUTING-END-STATE}
- [POSTMASK-KEYCHECK] Key counts during masking, not a second DuckDB read: see the row in [groups/run.md](groups/run.md) {imp: H, size: M, wave: 1}
- [OOC-FROM-PARENT] `from_parent` on the out-of-core route: see the row in [groups/run.md](groups/run.md) {imp: H, size: L, wave: 1, needs: OOC-QUARANTINE}
- [FK-LINK-NO-LOOKUP] Child key from the source value with no parent lookup: see the row in [groups/run.md](groups/run.md) {imp: H, size: M, wave: 1, needs: FK-FINAL-PARENT-READ}
- [SEQ-RETIRE] Retire the sequential route: see the row in [groups/run.md](groups/run.md) {imp: M, size: M, wave: 2, needs: OOC-FROM-PARENT, OOC-DATE-BUCKET}
- [DATE-SHIFT-GLUE] Remove the Python glue around the `date_shift` kernel: see the row in [groups/run.md](groups/run.md) {imp: M, size: S, wave: 1, needs: RUST-DATE-TEXT}
- [PARQUET-WRITE-TUNE] Parquet write tuning: see the row in [groups/run.md](groups/run.md) {imp: L, size: S, wave: 2}
- [EVIDENCE-HASH-NATIVE] Evidence hashing in Rust: see the row in [groups/run.md](groups/run.md) {imp: L, size: S, wave: 2}
- [ROUTE-PROBE-WORKER] Confirm and remove or reuse the separate probe worker: see the row in [groups/run.md](groups/run.md) {imp: L, size: S, wave: 2}
- [ROUTE-RECORD] One value-free decision record every output reads: see the row in [groups/run.md](groups/run.md) {imp: H, size: L, wave: 1, needs: ROUTING-END-STATE}
- [OOC-COLUMN-FALLBACK] A Python column on the out-of-core route without moving the table: see the row in [groups/run.md](groups/run.md) {imp: H, size: M, wave: 1, needs: OOC-QUARANTINE}
- [OOC-TRANSFORMS] Table transforms on the out-of-core route: see the row in [groups/run.md](groups/run.md) {imp: M, size: M, wave: 2, needs: OOC-COLUMN-FALLBACK}
- [LINKED-CHECKS-BOUNDED] Fidelity report and output check on linked jobs without full_frame: see the row in [groups/run.md](groups/run.md) {imp: M, size: L, wave: 2, needs: UNIFIED-MULTI-TABLE}
- [ROUTE-SET] Three routes per table group, `mixed` retired, one byte rule and one memory budget: see the row in [groups/run.md](groups/run.md) {imp: M, size: M, wave: 2, needs: ROUTE-RULES}
- [OOC-SELF-REF] Self-referencing keys on out-of-core: see the row in [groups/run.md](groups/run.md) {imp: M, size: M, wave: 2, needs: OOC-FROM-PARENT}
- [BOUNDED-PRICE] Price the unbounded parts of bounded routes: see the row in [groups/run.md](groups/run.md) {imp: M, size: M, wave: 2, needs: WHOLE-COLUMN-PREPASS}
- [GEN-FAKER-POOL] Default generated `faker` column draws from a pool; same-seed output may change, and the changelog names it: see the row in [groups/generate.md](groups/generate.md) {imp: H, size: M, wave: 1, needs: GEN-ONE-DRAW}
- [ARROW-MOVE] Arrow `shuffle` and `bucketize`: see the row in [groups/mask.md](groups/mask.md) {imp: M, size: M, wave: 2}
- [EXPR-ENGINE] Expression engine: see the row in [groups/mask.md](groups/mask.md) {imp: M, size: L, wave: 2}
- [KEYED-ID-NATIVE] Native keyed identifiers: see the row in [groups/mask.md](groups/mask.md) {imp: H, size: M, wave: 1}
- [WHOLE-COLUMN-KERNELS] Batch kernels for `geo_generalize` and `joint_mask`: see the row in [groups/mask.md](groups/mask.md) {imp: L, size: M, wave: 3}
- [TOKENIZE-BATCH] Batched tokenize: see the row in [groups/mask.md](groups/mask.md) {imp: M, size: S, wave: 2}
- [NESTED-JSON-NATIVE] Native `nested` strategy: see the row in [groups/mask.md](groups/mask.md) {imp: M, size: L, wave: 3}
- [LARGE-STRING-DISPATCH] Dispatcher speed-up for large string columns: see the row in [groups/mask.md](groups/mask.md) {imp: L, size: S, wave: 2}
- [GEN-VECTOR-DRAWS] Array draws for generation: see the row in [groups/generate.md](groups/generate.md) {imp: H, size: M, wave: 1, needs: GEN-ONE-DRAW, BEHAVIOR-VERSION}
- [GEN-EXPR-ENGINE] Expression engine for generation: see the row in [groups/generate.md](groups/generate.md) {imp: M, size: L, wave: 2, needs: EXPR-ENGINE}
- [GEN-PER-COLUMN-REST] Per-column generation routing: see the row in [groups/generate.md](groups/generate.md) {imp: M, size: L, wave: 1, needs: GEN-ONE-DRAW}
- [GEN-ONE-DRAW] One draw per kind: one shared draw path per generate kind, so speed-ups are built once (sources: ../ROADMAP.md#generation speed program) {imp: H, size: M, wave: 1}
- [GEN-ARROW-HANDOFF] Arrow handoff in generation: key readers and provider streams hand over Arrow arrays directly (sources: ../ROADMAP.md#generation speed program) {imp: M, size: M, wave: 1, needs: GEN-ONE-DRAW}
- [GEN-ROW-PARALLEL] Worker processes for per-row Faker, built only if a spike shows at least 3x on eight workers (sources: ../ROADMAP.md#generation speed program) {imp: M, size: L, wave: 2, needs: GEN-ONE-DRAW}
- [GEN-UNIQUE-STREAM] Unique columns on the core generation route (sources: ../ROADMAP.md#generation speed program) {imp: M, size: M, wave: 2, needs: GEN-ONE-DRAW}
- [GEN-COMPOSITE-STREAM] Composite provider groups on the core generation route (sources: ../ROADMAP.md#generation speed program) {imp: M, size: M, wave: 2, needs: GEN-ONE-DRAW}
- [GEN-POOL-WIDEN] Wider Faker pools and pooled `address_full`, only for configs that set the behavior version (sources: ../ROADMAP.md#generation speed program) {imp: L, size: S, wave: 2, needs: BEHAVIOR-VERSION}
- [GEN-POOL-CACHE] Faker pool cache: cache the pool build, only if a bench shows the build matters (sources: ../ROADMAP.md#generation speed program) {imp: L, size: S, wave: 3}
- [FB-034] Multi-hop FK chains: composite multi-hop foreign-key chains run instead of a coded decline (sources: groups/run.md#candidates; platform repo docs/backlog/v2-candidate-plan.md#6) {imp: M, size: L, wave: 2}
- [FB-035] Cross-table FK cycles use `full_frame` when they fit. Otherwise G28 calls for the R7 refusal. It gives the estimate, budget and host limit in bytes when priced, or only a registered reason code when unpriced. (sources: groups/run.md#candidates; platform repo docs/backlog/v2-candidate-plan.md#8) {imp: L, size: L, wave: 3}
- [FB-036] Bounded reorder for large parents: a partitioned join so very large parent tables stay bounded and fast (sources: groups/run.md#candidates; platform repo docs/backlog/v2-candidate-plan.md#9) {imp: M, size: L, wave: 2}
- [FB-037] Nested and arbitrary-N relationships out of core (sources: groups/run.md#candidates; platform repo docs/backlog/v2-candidate-plan.md#secondary) {imp: L, size: L, wave: 3}
- [FB-038] Mixed-job composite FK keys: composite keys in a generate-plus-mask job (sources: groups/run.md#candidates; platform repo docs/backlog/v2-candidate-plan.md#phase-F) {imp: L, size: M, wave: 3}
- [FB-039] Mixed-job out-of-core mask driver (sources: groups/run.md#candidates; platform repo docs/backlog/v2-candidate-plan.md#phase-F) {imp: L, size: L, wave: 3}
- [FB-040] Out-of-core address faker (sources: groups/run.md#candidates) {imp: L, size: M, wave: 3}
- [FB-041] FPE foreign-key key on the out-of-core route (sources: groups/run.md#candidates) {imp: L, size: M, wave: 3}
- [FB-042] Resident escape hatch: a new option to force a resident run when the router would pick out of core (sources: groups/run.md#candidates) {imp: L, size: S, wave: 2}
- [FB-050] Native `text_mask` for partial-overlap cells: a per-span token in Rust keeps cells with partly overlapping spans on the native path {imp: L, size: M, wave: 3}

## Platform and UI

Platform V1 is parked and its rows are in [platform-parked.md](platform-parked.md); they are not repeated here. These are the additive platform ideas.

- [F27] Governed schedules: a platform trigger path for a pinned pipeline (sources: platform-parked.md#F27) {imp: M, size: L, wave: 3}
- [FB-043] MCP server in the platform: a `/mcp` endpoint (sources: platform-parked.md#4; platform repo docs/backlog/v2-candidate-plan.md#4) {imp: M, size: M, wave: 3}
- [FB-044] Data viewer SQL tab: turn the SQL tab back on, run through the engine's locked sandbox with budgets {imp: L, size: M, wave: 3}
- [FB-045] `decoy-admin` log query: query logs with SQL from the admin command (sources: platform-parked.md#16) {imp: L, size: S, wave: 3}
- [FB-046] Archive old logs and audit rows to Parquet (sources: platform-parked.md#17) {imp: L, size: M, wave: 3}
- [FB-047] DuckDB-Wasm in-browser preview (sources: platform-parked.md#21) {imp: L, size: L, wave: 3}
- [FB-048] Login rate limit, lockout and password policy (sources: platform-parked.md#F45) {imp: M, size: M, wave: 3}
- [FB-049] Multi-process API support (sources: platform-parked.md#findings-register) {imp: M, size: L, wave: 3}
- [WAREHOUSE.2] Platform DuckDB sources: the platform half of the warehouse work, after the platform restart (sources: groups/connect.md#WAREHOUSE; releases-1x/section-4.md) {imp: L, size: L, wave: 3, needs: WAREHOUSE}

## Release and distribution

- [89] WIN-FEAS: see the row in [groups/release.md](groups/release.md) (planned for a later 0.1.x release) {imp: H, size: M, wave: 1}
- [6] WIN-RUNNER: see the row in [groups/release.md](groups/release.md) (planned for a later 0.1.x release) {imp: M, size: M, wave: 1, needs: 89}
- [90a] REL-IMAGE: see the row in [groups/release.md](groups/release.md) (planned for 0.1.3) {imp: H, size: M, wave: 2}
- [PIP-NATIVE-EXTRA] Install from PyPI: see the row in [groups/release.md](groups/release.md) (on request, decided 2026-12-22; not scheduled) {imp: H, size: L, wave: 2}
- [PY-VERSIONS] Python 3.13 support: the CLI supports Python 3.13 (planned for 0.1.3) (sources: groups/release.md#PY-VERSIONS) {imp: M, size: S, wave: 2}

## Where other work went

- Corrective items (bugs, gaps in existing behavior, test, doc and structure fixes) are in the area files of [corrective-backlog.md](corrective-backlog.md) (folder [corrective/](corrective/)).
- Six additive items came the other way, out of the corrective list: FB-050 to FB-055.
- Platform V1 rows (parked until CLI V1 ships) are in [platform-parked.md](platform-parked.md).

## Notes kept from closed plans

- Frozen-plan replay: `decoy run --plan <frozen-plan.yaml>` would run a precompiled plan for byte-reproducibility and audit, skipping profile and compile (deferred 2026-06-26). Its blocker, no public plan loader, is gone: the engine now has `plan_from_yaml`. Not built; `decoy plan -o` already writes the artifact.

- Disguise wiring is unbuilt (decided 2026-10-23). `init --preset` exists for hipaa, pci and gdpr only; the other engine disguises (ccpa, cpni, ferpa, glba, sox and the rest) need compliance-reviewed templates, each carrying an `x-derived-from-disguise` marker. `scan --suggest` needs an engine `recommend_disguises(profile)` that evaluates `TriggerSpec`; the CLI must not copy trigger logic. `run --pin` needs the engine to export pinned generation.

- `decoy query "SELECT ..." --table NAME=PATH.parquet` (read-only SQL over masked Parquet via engine `run_discovery_sql`) was built (commit d1f138d0) and held out of the first release (revert f5dfae60) because the engine validator had a stacked-write bypass and a file-read hole. The engine is now locked down. Design kept: `--table NAME=PATH` primary (supports JOIN), query `row_limit+1` to set `truncated`, map `DiscoverySqlError` and raw `duckdb.Error` to EXIT_USAGE.

- `report fidelity --privacy` (distance-to-closest-record and membership-inference metrics) is unbuilt (decided 2026-10-23). It needs the engine quality metrics (`compute_dcr`, `compute_attack_metrics`) exported at the top level, then a one-flag CLI slice.

- Generation: the number of child rows per parent follows a chosen distribution (Poisson, zipf, "80% have one"). Today only `min_per_parent` and `max_per_parent` exist (found 2026-11-08).
Generation: date columns take a weekday, hour-of-day or season pattern. There is no calendar model; dates are uniform or decay windows (found 2026-11-08).

- Design notes from the 2026-06 out-of-core plan. Unique draws at scale: use a keyed bijection over the pool index (cycle-walking FF1), not derive_index, which can collide. DP at scale: the epsilon budget is global, so use two passes (statistics, then the calibrated mechanism); spending epsilon per chunk is a privacy bug. Children can derive parent keys from the index with no resident parent map when keys are index-derivable. (decided 2026-06-30)
