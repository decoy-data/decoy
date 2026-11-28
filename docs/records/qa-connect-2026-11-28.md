# QA run: sources and targets (engine SRC-01 to SRC-12)

Status: record

Checklists:

- Engine: `docs/qa/02-sources-and-file-io.md` in decoy-engine, section 02, checks SRC-01 to SRC-12, at engine `origin/main` `ecb01f0468f9`.
- CLI: [docs/qa/cli-v1-checklist.md](../qa/cli-v1-checklist.md), group 6 (DLV-01 to DLV-12), at CLI `origin/main` `4ec3646e`. Not run, see "Group 6".

## Run

| Field | Value |
|---|---|
| Date (UTC) | 2026-11-28 |
| Tester | Claude QA agent (orchestrator-launched, low priority) |
| CLI version (`decoy --version`) | 0.1.0 (source head `4ec3646e`, run through the lock-faithful node venv, not a release bundle) |
| Engine version (`decoy_engine.__version__`) | 0.28.5 (source head `ecb01f0468f9`) |
| Bundle and `SHA256SUMS` digest | none. No signed bundle exists before REL-GATE G3. The checks ran through `python -m decoy` and the `decoy_engine` public API from the node venv |
| Platforms | linux-x86_64 (full pass, two nodes: Dell WSL2 and the GCP spillover VM `decoy-test-6`); macos-arm64 (SRC-01 to SRC-06 only, see "Platform coverage"); linux-aarch64 and windows-x86_64 not run |
| Native companion | absent (`native_companion_status().present` is False on every node) |
| Fixture project | made-up data only: short tokens such as `qamark1`, small integers. No project fixture was needed: each check builds its own config and file in a temp folder. The harness is not committed |

## Group readiness

The engine checklist has no "Waits on rows" line. The roadmap group file `docs/roadmap/groups/connect.md` lists no 1.0 row ("None. NESTED-FREEZE closed on 2026-11-23"), so the group has no open 1.0 row. Every connector row it holds is 1.x.

| Row | State on the run date |
|---|---|
| 64 CLI-CLOUD | IN PROGRESS, 1.x (S3 and GCS in the CLI) |
| 64b CLI-DB-SRC | NOT STARTED, 1.x (1.1) |
| 82 F07 path discovery | PARTLY MERGED, 1.x |
| 86 F01 PostgreSQL target | NOT STARTED, 1.x (1.11) |
| 87 F02 SFTP and cloud scan | PARTLY MERGED, 1.x |
| AVRO-ORC, WAREHOUSE, CSV-TARGET-DIALECT | 1.x |

## Method

- Each check ran through `decoy_engine` public names: `parse_pipeline_config`, `validate_config`, `run_pipeline`, `read_csv_source`, `resolve_csv_dialect`, `read_fixed_width`, `build_lazy_source`. This is the order the CLI uses on a plain `decoy run`: validate the config, read each file source, call `run_pipeline`.
- The transactional sink is `decoy_engine.execution.ParquetTransactionalSink`. It is exported from the `execution` package but not listed in `decoy_engine.__all__`. It is the only transactional sink the engine ships, so SRC-10 to SRC-12 use it.
- "Exit observed" is `none` for every engine check: they run in Python, not as a `decoy` command. The one CLI cross-check (SRC-05) gives its exit codes.
- A refusal counts as a pass when the run stops before output is published, the error names a registered reason code where the checklist names one, and the text holds no cell value. The harness plants `qamark` text in every file and searches each error text for it.
- Commands run through `~/bin/vm-run engine <worktree> '$PY _qa/src.py'` and `~/bin/vm-run cli <worktree> '...'`. The harness script was an untracked file in a throwaway worktree.

## Results

Nodes: linux-x86_64 unless the Notes column says otherwise.

| Id | Command (as run) | Exit observed | Platform | Result | Notes (value-free) |
|---|---|---|---|---|---|
| SRC-01 | `parse_pipeline_config(cfg)` then `run_pipeline`, CSV source with no `has_header` | none | linux-x86_64, macos-arm64 | pass | `PipelineConfigError`, code `source_file.has_header_required` (namespace `config`). No output written. Engine `validate_config(cfg)` also refuses (`PipelineValidationError`) |
| SRC-02 | same, (a) `has_header: false` with no names; (b) `column_names` and `column_names_file` together | none | linux-x86_64, macos-arm64 | pass | (a) refused, `source_file.no_header_columns`. (b) refused, `source_file.column_names_source_conflict` |
| SRC-03 | same, `has_header: true` with `column_names` | none | linux-x86_64, macos-arm64 | pass | refused, `source_file.column_names_with_header`; no output |
| SRC-04 | `run_pipeline(cfg)` with a file holding one column the config does not declare; row readers wrapped by a counter | none | linux-x86_64, macos-arm64 | pass | `PipelineValidationError`, `source_file.undeclared_column`. 0 calls to `CsvFileSource._read`, `to_frame`, `sample_frame` before the refusal. Error text holds no cell text. No output |
| SRC-05 | `run_pipeline(cfg)`; `validate_config(cfg)`; `decoy validate missingcol`; `decoy run missingcol --mask-secret env:QA_SECRET` | none, none, 1, 1 | linux-x86_64 (CLI also macos-arm64) | pass | engine run refused with `source_file.declared_column_missing` before any row read. Engine `validate_config(dict)` does not open files and returns without error. `decoy validate` reports the same code under `Preflight: fail` and exits 1; `decoy run` exits 1 with the same code and writes no run folder |
| SRC-06 | `run_pipeline` on a header CSV with (a) a record of 4 fields in a 2-column file, (b) a NUL byte inside a cell, (c) a lone CR between two records | none | linux-x86_64, macos-arm64 | fail | (a) refused by the pandas parser (`ParserError`, names line 3 and the counts 2 and 4, no cell text; not a registered code). (b) NOT refused: the file reads and runs. (c) NOT refused: the lone CR splits one record, giving 3 rows from 2 records. The same three shapes in a headerless file (`has_header: false` with `column_names`) are refused with `source_file.column_count_mismatch`, `source_file.nul_byte`, `source_file.lone_cr`, all value-free. See QA-CONNECT-1 |
| SRC-07 | `run_pipeline` on pipe-delimited and on tab-delimited CSV with `delimiter` set | none | linux-x86_64 | pass | both read; output columns `id`, `v`, `n` match the source; 2 rows each |
| SRC-08 | `run_pipeline` on a fixed-width source with a valid layout; then with one record too short | none | linux-x86_64 | pass | valid file reads and masks (2 rows). Short record refused with `FixedWidthParseError`: names the file path, line 2, the record length 8 and the required length 11. No cell text. It does not name a column (the record is short of the whole width), so the checklist wording "column" does not apply. No output |
| SRC-09 | `validate_config(cfg)` with `layout` on a CSV source; with a fixed-width source and no `layout` | none | linux-x86_64 | pass | both refused at validation: "`layout` is only valid when format='fixed_width'" and "format='fixed_width' requires a `layout` column-spec". The errors carry the generic `value_error` code, not a registered reason code |
| SRC-10 | `run_pipeline` on a 400-row Parquet source, nullable int64 passthrough column holding values above 2^53 (every 7th row null), `auto_chunk=True`, `auto_chunk_threshold_rows=50`, `chunk_size_rows=64`, through `ParquetTransactionalSink` | none | linux-x86_64 | pass | the route reported `chunk_count` 7, lane `dispatcher`, mode `chunked`, lazy input. The published column is exact (all values and nulls equal the source) and keeps type int64. A resident run and an `execution_mode="stream"` run are also exact. `execution_mode="out_of_core"` is refused (`no_relationships`), as designed for a job with no relationship |
| SRC-11 | `run_pipeline` on a parent and child CSV job with an FK relationship, `execution_mode="sequential"`, `ParquetTransactionalSink`; the child's last row holds a non-digit in an `fpe` digits column | none | linux-x86_64 | pass | real masking failure on the last table (`StrategyError`, `fpe_unencryptable_value`, value-free). The target folder does not exist afterwards. No stage folder or file is left beside it. A control run with clean data commits `parent.parquet`, `child.parquet`, `_decoy_publication.json` and the reserved `.decoy-publication-stage` marker |
| SRC-12 | the same job into a target folder that already holds one file | none | linux-x86_64 | pass | refused, `PublicationRefused`, `publication_target_occupied`. The existing file is byte-identical afterwards and the folder holds only it |

Counts: 12 checks. 11 pass, 1 fail (SRC-06), 0 blocked, 0 deferred to 1.x.

### Platform coverage

- linux-x86_64: two full runs of the harness, on the Dell (WSL2) and on the GCP spillover VM `decoy-test-6` (`vm-run` sends Linux work there when every Dell slot is busy). Both give the same results. The notes above come from the later run on the VM, which also holds the headerless and chunk-count detail.
- macos-arm64: one run reached SRC-06 and then stopped at SRC-07 on a bug in the harness's output lookup (fixed before the next run). SRC-01 to SRC-06 gave the same results as Linux, so those rows list macos-arm64. SRC-07 to SRC-12 were not repeated on the Mac.
- linux-aarch64 and windows-x86_64: not run (no node; Windows waits on rows 6 and 89).
- Native companion absent everywhere, so the route-sensitive check (SRC-10) ran on the Python route only.

## Group 6 (CLI delivery, run result, resume and connectors)

Not run. The group waits on row 61 (CLI delivery), which is IN PROGRESS and blocks CLI V1. Per the owner rule, no part of the group runs before every row it waits on is closed. The 12 checks are recorded as "waits on row 61".

| Id | Result | Reason |
|---|---|---|
| DLV-01 to DLV-12 | waits on row 61 | group 6 waits on rows 24t, 61, 62, 64, 64b, 66, 85, 86, 87; row 61 is open. Of the others, 64, 64b, 86 and 87 are 1.x |

## Findings

### QA-CONNECT-1: a header CSV with a NUL byte or a lone carriage return is read, not refused

- What fails: `run_pipeline` (and `read_csv_source`) on a CSV source with `has_header: true`. Input shapes: a file with a NUL byte inside one cell, and a file with a lone CR between two records. Expected (checklist SRC-06 and the reader's own docstring, "A NUL byte and a lone CR are refused outright"): refusal. Actual: both files read and run. The NUL cell goes through. The lone CR splits one record, so 2 data records read as 3 rows.
- Repro: build `run_pipeline(parse_pipeline_config(cfg).model_dump(), sources, ...)` with the source read by `read_csv_source(path, resolve_csv_dialect(src), table="t", dtype=str)`, where `src` is `{type: file, format: csv, path: <file>, has_header: true}` and the file bytes are `id,v\n1,a\n2,b\r3,c\n` (lone CR) or `id,v\n1,a\n2,b\x00c\n` (NUL). One step, no other option. The same bytes with `has_header: false` and `column_names: [id, v]` are refused (`source_file.lone_cr`, `source_file.nul_byte`).
- V1 bar: NOT V1, because no value is lost and none reaches the output unmasked: the bytes are read and masked like any other cell. The CR split matters only for a malformed file with an unquoted lone CR inside a field, and real CSV writers quote such fields (quoted CR is handled correctly by the parser). The risk is a row-count change or a column shift on a malformed file, not a leak plausible in real use.
- Root cause: `src/decoy_engine/profile/_csv_reader.py`, `_read_rows`. The scan that refuses NUL and lone CR (`_scan_record_widths` through `_record_reader`) runs only in the `else` branch for a headerless dialect. The `has_header` branch goes straight to pandas.
- Remediation: run the same NUL and lone-CR check on the header path, as a streaming pre-scan (or a check inside the line iterator both paths share), so that one reader enforces the promise for both dialects. Regression test: header CSV with a NUL cell and with a lone CR each refused with `source_file.nul_byte` and `source_file.lone_cr`, value-free, with zero row-reader calls; plus a CRLF file and a quoted-CR cell that still read. Size M (an extra pass over large files needs a bounded-memory scan and a cost check on the chunked route).
- Slot: 1.x row
- Status: open

## Blocked checks

None in the engine section. Group 6 is recorded above as "waits on row 61".

## Notes for the orchestrator

- SRC-05: the engine `validate_config` accepts a config whose declared column is missing from the file because it never opens the source. The CLI `decoy validate` does catch it, in its preflight layer. The checklist text "`decoy validate` reports the same problem" matches the CLI. No change needed there.
- SRC-08: the checklist says the refusal names "file, line, column and length". The engine message names file, line and lengths, not a column. Suggest rewording to "file, line and lengths".
- Open points in section 02 of the engine checklist (cloud I/O scope, DuckDB sources, connector checks) were not touched. Cloud and SFTP connector checks have no SRC ids yet and the rows are 1.x.
- SRC-09: the two refusals carry the generic `value_error` code, not a registered reason code. The checklist asks only for refusal at validation, so this is a pass, but the text is not machine-readable by code.
