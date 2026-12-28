# Sources and targets

Status: current

Part of the roadmap: [ROADMAP.md](../../ROADMAP.md). Path shorthand (`E:`, `C:`, `P:`, vault) is defined there.

Rows keep their number from the pre-split track. A row number or section number that is not in a group file is a closed row (see the [shipped log](../../RECENTLY-SHIPPED.md)) or an old section in the [snapshot](../../archive/2026-11-18-roadmap-before-split.md).

## 0.1.0

Blocks the 0.1.0 release.

None. NESTED-FREEZE closed on 2026-11-23 (engine #772).

## Later (1.x)

Additive. Not scheduled until a 1.x release picks it up.

| # | Item | Repo | State | Branch, plan or handoff | After |
|---|---|---|---|---|---|
| 64 | CLI-CLOUD: S3 and GCS in the CLI through the DELIV cloud run prefix and conditional pointer | CLI | IN PROGRESS; decided 2026-11-06: CLI V1 (UX map Q6 closed). Plan `E:plan/cli-cloud` (`2026-11-12-cli-cloud.md`), 12 slices (EC0 to EC5, REL-C, CC1 to CC5). EC0 MERGED (engine #540, `a6308f2b`, 2026-11-12): S3 and GCS target tables in the delivery plan. EC1 MERGED (engine #542, `c0961a17`, 2026-11-12): one S3 client and classified connector errors. EC2a MERGED (engine #549, `13778a0d`, 2026-11-12): one S3 put path and SDK floors. EC1 and EC2a are in engine 0.23.0, which the CLI now pins (CLI #233). Decided 2026-11-12: one real S3 and one real GCS bucket run approved. Plan revision 3.5 (`bfbcefd6`, 2026-11-13) aligns cloud vaults and evidence with B-6 and DELIV 3.5; the plan passed review. Q-H answered (a): after an unknown pointer result, follow DELIV W6 | `E:plan/cli-cloud` `bfbcefd6` | CLI delivery |
| 64b | CLI-DB-SRC: PostgreSQL as a pipeline source (`type: postgres` with a value-free connection reference, a table list and the CONFIG-EXPLICIT column rules) through the engine `postgres_snapshot` primitive; needs a Postgres CI lane (CI-P2 markers, unparked for the engine and CLI) | engine, CLI | NOT STARTED; decided 2026-11-06: CLI V1. 1.x (0.1.5, decided 2026-12-10; was 0.1.1, decided 2026-11-22) | CONFIG-EXPLICIT, CLI-IO | CLI delivery |
| 82 | 1.13 (was 1.11; E3b in 0.1.1). F07: bounded path-observation discovery, nested-path relations, JSONB coverage | engine | PARTLY MERGED. Plan `E:plan/f07-path-discovery` (revision 3). 82-E1a MERGED (engine #636, `2d01b91af`, 2026-11-17): the nested handler moved to `nested/_handler.py`, no handler line changed. 82-E1, 82-E2a (scan-set core models move to `profiling/_scan_core.py`) and 82-E3a (the nested child is read through one function, `_nested_json`) MERGED, all behavior-preserving and in engine 0.28.0. 82-E3b (several rules per nested column) MERGED (engine #1043, 2026-12-10, in engine 0.28.15); it replaces draft PR #684 (1.x id 82-E3b, [releases-1x.md](../releases-1x.md)). Left: E2b, E4a, E4b, E5 | `E:plan/f07-path-discovery` | NAME-REMOVAL |
| AVRO-ORC | 1.x (1.8; was 0.1.4). Avro and ORC file sources and targets: the engine half (AVRO-ORC.1) is built; the CLI half (AVRO-ORC.2) is not. Was V1P-4.1 and 4.2. Detail in [releases-1x.md](../releases-1x.md) | engine, CLI | BUILT, held until after 0.1.0. Left: port to the current default branch (15 conflict files), code check, a compatibility check on the new run-result field, then plan and build AVRO-ORC.2 | none | none |
| WAREHOUSE | 1.x (0.1.5, with one more database and Snowflake). DuckDB attach, catalog browser and DuckDB-file source (engine, WAREHOUSE.1; the multi-part Parquet export reader is SRC-PREFIX in 0.1.1, decided 2026-12-14); platform DuckDB sources (WAREHOUSE.2, parked with the platform); the 17 DuckDB plans (WAREHOUSE.3). Was the V2 warehouse branch. Detail in [releases-1x.md](../releases-1x.md) | engine, platform | NOT STARTED on main. Branch built 2026-10-23 and far behind (467 commits); its tokenize and vault halves are on main in another form. Left: merge the DuckDB plans as docs, then fresh plans that use the branch as reference | warehouse sources and tokenization vault (`2d8d7b21` engine, `40c435cf` platform); `P:plan/v2-duckdb-plans` | none |
| 86 | F01: PostgreSQL application-ready write target (staging, constraint, index and sequence restore, atomic publish) and the type-mapping report | engine, CLI | NOT STARTED; decided 2026-11-06: CLI V1 (now 1.x, Section 4, Later, decided 2026-12-10; it was 1.11, and 1.9 before the reorder of 2026-11-22). The E0 spike is built as engine #667 (1.x id 86-E0): cell e fails, so E1 waits on Q15 (decision 4 in [releases-1x.md](../releases-1x.md)) | none | Phase 2 rows; F22 |
| 87 | 1.8 (was 0.1.4). F02: SFTP, cloud scan, subset against cloud; retry executor; content digest on `WriteResult` | engine, CLI | PARTLY MERGED. Plan written 2026-11-17 (revision 3, review applied): `E:plan/f02-sftp-cloud`, six engine slices E1 to E6, then the release and four CLI slices C1 to C4. E1 MERGED (one retry executor and S3 body resume) and E6 MERGED (remote subset sources through local copies), both in engine 0.28.0. Left: E2 to E5, the release and C1 to C4 | `E:plan/f02-sftp-cloud` | CLI-CLOUD; F22 adapter |
| CSV-TARGET-DIALECT | 1.x (placed, see the [placement table](../releases-1x/section-5.md#corrective-themes-placed-elsewhere); one plan with CSV-SOURCE-ENCODING and SCAN-DELIMITER). CSV targets take `header` (write the header row or not) and `delimiter` (for example `\|` or tab), in YAML and in `.decoy` (`to csv("out.txt", header: false, delimiter: "\|")`). Today a CSV target is always comma-delimited with a header row: the engine `FileTarget` accepts only `type`, `format`, `path` and `layout` and refuses other keys. Covers local, S3 and GCS CSV targets and the language guide's target row. (decided 2026-11-23) | engine, CLI | NOT STARTED. No plan yet | none | none |
| CSV-SOURCE-ENCODING | 1.x (placed, see the [placement table](../releases-1x/section-5.md#corrective-themes-placed-elsewhere); one plan with SCAN-DELIMITER and CSV-TARGET-DIALECT). CSV sources that are not UTF-8. A source takes `encoding` (for example `latin-1`, `cp1252`, `utf-16`) in YAML and in `.decoy`, and `decoy scan` and `decoy init` take `--encoding`. Today the engine `FileSource` has no such key, and `decoy scan` on a Latin-1 file exits with `[chunked_passthrough_value_unrepresentable] scan failed: ExecutionError`, which does not name the cause. The first slice makes the refusal say that the file is not UTF-8 and how to fix it. `decoy run` on such a file was not tested in the audit. Found by the CLI feature-gap audit, decided 2026-12-09 | engine, CLI | NOT STARTED. No plan yet | none | none |
| SRC-PREFIX | 1.x (0.1.1, moved from 0.1.2, decided 2026-12-14; see the [placement table](../releases-1x/section-5.md#corrective-themes-placed-elsewhere)). A folder, glob or cloud prefix of part files as one table (decided 2026-12-09, multi-client database refresh scenario): `s3://bucket/acme/patients/` holding many Parquet parts reads as the table `patients`. Database exports (AWS DMS, Spark, `COPY`) write one table as many files, and CLI-CLOUD (row 64) reads one object per source and names prefix and glob sources out of scope. Local, S3 and GCS; schema agreement across the parts is checked before the first row is read; the evidence lists every part with its digest. This is candidate F03 (file unions) for the same-schema case, and it overlaps the multi-part Parquet reader of WAREHOUSE.1: plan the three as one reader. 1.x because it is a new source form | engine, CLI | NOT STARTED. No plan yet | plan not written | 64 CLI-CLOUD |
| CLOUD-CHUNKED | 1.x (0.1.4, decided 2026-12-10). Larger-than-memory runs that write to S3 or GCS (decided 2026-12-09, multi-client database refresh scenario). CLI-CLOUD (row 64) refuses `--chunked` with a cloud target and quarantine with a cloud target, so a table too large for memory cannot be delivered to a bucket. Stream the chunked, out-of-core and auto-chunk routes into the same staged cloud run prefix (multipart upload per table, then the one conditional pointer write). Turns a refusal into a success | engine, CLI | NOT STARTED. No plan yet | plan not written | 64 CLI-CLOUD; 63a RUN-STREAM |

See [dated files and filename matching](../pipeline-parameterization.md#dated-files-and-filename-matching) for the SRC-PREFIX follow-up on regex selectors and how scheduled jobs can pass an exact selected key through PIPE-PARAMS.

### Candidates with no plan yet

Non-breaking ideas, so 1.x by rule. A candidate becomes a row in the table above when a release picks it up.

| Item | Source | Why it does not break |
|---|---|---|
| F03 file unions (several files as one logical table) | Council features | New optional source key; single-file configs unchanged. |
| F05 fixed-width streaming | Council features | Turns a refusal on large fixed-width files into a success. |
| F42 Unix streams | Council features | New input and output form. |
| F49 clone-system handoff | Council features | New handoff after a valid published output. |
| X-01 Avro and ORC files | Expansion candidates X-01 to X-25 | New formats. The engine half is built: row AVRO-ORC. |
| X-02 JSON and JSONL with nested path masking | Expansion candidates X-01 to X-25 | New format and path syntax. |
| Masking fields inside native nested columns (Parquet and Arrow struct, list and map), e.g. `address.street` or `tags[*]` | Decided 2026-11-22, after CHUNKED-STRUCT (engine #754 made these columns pass through with their types kept) | New path syntax on a column rule. Today such a column can only pass through or be dropped; the `nested` strategy reads JSON text cells only. Same selector as X-02 and F07 (flatten mode). 1.x id NESTED-NATIVE, release 1.13 ([releases-1x.md](../releases-1x.md)). The refusal half (a native nested column with no rule fails closed) is 0.1.0 row NESTED-FREEZE (b). |
| X-03 Excel workbooks | Expansion candidates X-01 to X-25 | New format. |
| X-04 XML with path masking | Expansion candidates X-01 to X-25 | New format. |
| X-05 Delta Lake and Apache Iceberg tables | Expansion candidates X-01 to X-25 | New formats. |
| X-06 More databases (MySQL, SQL Server, Snowflake, BigQuery; MongoDB later) | Expansion candidates X-01 to X-25 | New connectors. DuckDB attach work exists on a branch: row WAREHOUSE. |
| X-20 Document redaction (PDF, DOCX, email) | Expansion candidates X-01 to X-25 | New formats and extras. |
| X-21 DICOM medical imaging de-identification | Expansion candidates X-01 to X-25 | New format and extra. |
| X-22 Text in images and scans (OCR redaction) | Expansion candidates X-01 to X-25 | New extra. Model based, so it states a weaker guarantee of its own. |
| X-23 Faces and licence plates in images and video | Expansion candidates X-01 to X-25 | Same. |
| X-24 Audio redaction | Expansion candidates X-01 to X-25 | Same. |
| 11 New input formats and databases (same as X-01, X-06) | DuckDB opportunities (vault `v2/duckdb/`, platform `plan/v2-duckdb-plans`) | See those. |
| 12 Writing masked output back into a database | DuckDB opportunities (vault `v2/duckdb/`, platform `plan/v2-duckdb-plans`) | New write target. |
| 13 SQL filters on sources | DuckDB opportunities (vault `v2/duckdb/`, platform `plan/v2-duckdb-plans`) | New optional source key. |
| SFTP host-key fingerprint pinning | findings-register, after V1 | New option. Pinning by default would refuse connections that work today. |

## Maintenance

No user-visible change. Merges at any time and never gates a release.

None.

## Notes kept from closed plans

- EBCDIC (CP1047) fixed-width files need their own decision: codec availability, record separators and block-record files. Adding an `encoding` field does not solve them (decided 2026-07-22).
