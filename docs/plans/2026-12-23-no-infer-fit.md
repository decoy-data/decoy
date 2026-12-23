Status: plan

# NO-INFER-FIT: `decoy fit` reads declared column types

Rules consulted: dev-rules `README.md`, `00-universal.md`, `development-loop.md`, `profiles/local-operations.md`, `risk-and-exceptions.md`, `feature-dev.md`, `api-and-compatibility.md`, `testing.md` (Test depth), `cross-cutting-concerns.md`, `architecture.md`, `reuse-first.md`, `proportionality.md`, `security.md`, `documentation.md`, `catalogs/recurring-defects.md`

Author: planner. Date: 2026-12-23. Row: NO-INFER-FIT, order 12 of the 1.x no-guessing program ([no-guessing.md](../roadmap/no-guessing.md)). Risk: R2 (a CLI flag surface and data handling). Bases: CLI `origin/main` `22d343a`, engine pin `decoy-engine==0.28.19` as installed by `scripts/dev/bootstrap.sh`.

Anchors: a path that starts with `src/decoy/` or `tests/` is in the CLI repo. `E:` is the pinned engine under `decoy_engine/`. "F06" is the engine's declared-casting contract (`E:declared_casting/`, `E:contracts/declared_casting.py`).

This is 1.x work built ahead. Nothing in it merges before 1.0.0 ships, except what the owner moves under decision OD-1.

## 1. Goal and the pinned guarantee

**Goal.** A user can tell `decoy fit` the type of a CSV column. A declared column is never typed from its cells.

**What slice S1 promises.**

1. Four new flags declare a column: `--integer`, `--decimal`, `--date`, `--text`.
2. A declared column is read as text and converted by the engine's F06 parser for its declared type. No pandas type inference touches it.
3. A cell that does not fit the declared type stops the fit. Exit code 1. The message gives the flag, the position of the declaration, a count and a row number. It never holds a cell, a column name the user typed, or parser text.
4. On a file where today's inferred type equals the declared type, the snapshot is equal to today's snapshot, byte for byte, for integer, decimal and text columns and for date columns inside the pandas date range.
5. A run with none of the four flags behaves exactly as today: same snapshot bytes, same messages, same exit codes.

**What S1 does not promise.** Anything about a column the user did not declare. Undeclared columns keep today's inference until slice S4.

## 2. Non-goals

- No change to undeclared columns, and no removal of `--parse-dates` (S4, decision OD-1).
- No change to `decoy init --preset generate`. It calls the same fit with no declarations. `init` writes a reviewed setup suggestion, which the program allows to sniff.
- No declared timestamp type. F06 has calendar dates only (`%Y %m %d`). A timestamp column keeps `--parse-dates` until S3.
- No declarations in DP mode. `--epsilon` has its own carrier flags and refuses the new ones.
- No new snapshot field, no `--json` field, no schema change.
- No declared missing-value tokens (see Open points).
- No move of the fit reader off pandas. That waits for IO-ARROW-CSV (program row 4).
- `--preserve-date` on a `--date` column (S2).

## 3. Established solutions

Search run on 2026-12-23 (WebSearch, five queries): pyarrow `ConvertOptions(column_types=)`, DuckDB `read_csv` `columns`, `types` and `all_varchar`, csvkit `--no-inference`, Polars `schema_overrides` and `infer_schema=False`, Frictionless Table Schema.

| Tool | How a type is declared | What we take from it |
|---|---|---|
| pyarrow.csv | `ConvertOptions(column_types={name: type})`. "Passing this argument disables type inference on the defined columns." The docs use `pa.string()` to keep `001`. ([docs](https://arrow.apache.org/docs/python/generated/pyarrow.csv.ConvertOptions.html), [guide](https://arrow.apache.org/docs/python/csv.html)) | A per-column declaration turns inference off for that column only. Text is the way to keep leading zeros |
| DuckDB | `types={'col': 'INTEGER'}` overrides single columns. `columns=` gives the whole schema. `all_varchar` reads everything as text. ([docs](https://duckdb.org/docs/1.5/data/csv/overview.html)) | Partial override first, full schema later: the S1 then S4 order |
| Polars | `schema_overrides` for named columns. `infer_schema=False` reads every column as String. ([docs](https://docs.pola.rs/api/python/stable/reference/api/polars.scan_csv.html)) | Text is the default when inference is off (the S4 design) |
| csvkit | `--no-inference` forces every column to text. ([docs](https://csvkit.readthedocs.io/en/latest/tricks.html)) | A command-line tool exposes this as flags |
| Frictionless Table Schema | A field has a `type` and a `format`. Missing-value markers are strings compared before the cast. The search returned implementation docs only, not the specification page. ([R package notes](https://docs.ropensci.org/frictionless/articles/table-schema.html)) | Type plus format per column is the F06 shape. Missing values are a separate declaration |
| In the codebase | F06: a column carries `logical_type` and `parse_format`. `E:declared_casting.compile_parser` returns a strict parser whose failure is a registered reason code with no value. The `.decoy` language writes it as `as integer`, `as decimal(precision: p, scale: s)`, `as date("<format>")` (`src/decoy/lang/_shapes.py:41-78`). The DP fit already declares every column by flag (`src/decoy/cli/fit/_args.py:101-134`) | The parser and the vocabulary. S1 writes no parser of its own |

**Design followed.** The pyarrow and DuckDB pattern: read the declared column as text, cast it by the declared type, fail on a cell that does not fit. The cast is the F06 parser, so `fit` and `run` read a declared integer, decimal or date by one rule.

**Custom code that remains.** The flag grammar (about 60 lines) and the loop that applies a parser to a column (about 60 lines). pyarrow's CSV reader is not used in S1. The fit reads through one pandas call that a sentry pins, and replacing that reader is row 4.

## 4. Current state (verified on the bases above)

- `read_fit_csv` is the one CSV read of the fit path (`src/decoy/cli/gen/_fit.py:140`). `tests/sentry/test_csv_read_choke_point.py:124` pins its two callers: `fit` and `fit_exact_snapshot`.
- `fit_exact_snapshot` (`_fit.py:239`) reads three times: a count and sample pass as text (`:311`), a code scan as text (`:350`), and the typed parse (`:356`). The typed parse passes `dtype` only for zero-padded code columns, so pandas infers every other column. This is the baseline entry `decoy/cli/gen/_fit.py::read_fit_csv::read_csv:no-dtype` in `tests/sentry/baselines/runtime-inference.json`.
- `_zero_padded_code_columns` (`_fit.py:166`) guesses that an all-digit column with a leading zero is a code. It skips `--parse-dates` columns (`:180`).
- `--parse-dates` (`src/decoy/cli/fit/_command.py:139`) hands the column to pandas, which picks the date layout from the cells.
- The engine picks a column's kind from the frame's physical dtype (`E:quality/snapshot.py:306-313`): bool, numeric, then `holds_dates` (datetime64 or `datetime.date` cells, `E:contracts/snapshot_columns.py:61`), else categorical or freetext. The generator reads the stored `dtype` label (`E:generation/statistical/_cell_format.py:242`, `is_integer_dtype`). So the dtype a declared column ends in is part of the result.
- `decoy init --preset generate` calls `fit_exact_snapshot(csv, row_limit=...)` (`src/decoy/cli/gen/_scaffold.py:226`).
- F06 probes on the pin (run in `.venv`):
  - `{"id": "integer/ascii/v1"}` validates to signed 64-bit. It takes `42`, `042`, `-7`, `+7`. It refuses a space, `1_000`, `1,000`, `1.0`, `1e3`, a blank and a full-width digit, with `declared_integer_invalid` or `declared_integer_overflow`.
  - `decimal/plain/v1` needs `precision` (at most 38) and `scale`. It refuses `1e3`, `.5`, `5.`, `nan`, `inf`, a group comma, and a cell with more fraction digits than `scale` (`declared_decimal_precision_loss`).
  - `date/iso8601/v1` takes `YYYY-MM-DD` only, including `9999-12-31`, and refuses `2026-02-30`. `date/strptime/v1` takes a format of `%Y`, `%m`, `%d` and literals. A time directive is refused at spec validation.
- Parity probe: a 200-row file read today, and read with every typed column as text then parsed by F06 and cast (`int64`, or `float64` when the column has a missing cell; `float64` for decimals; `datetime64[ns]` for dates). The two snapshots were equal for every column, with and without missing cells. A date column held as `datetime.date` cells gives the same stats and differs only in the `dtype` label.
- Command-line operands are recorded, and a name slot withholds any text that equals one (`src/decoy/operands/__init__.py:128-158`, `src/decoy/_safe_slots.py:37-51`). The fit already follows this: "The rejected names came from the command line and are not echoed" (`_fit.py:104-106`).
- Flag pairs live in one table, `FLAG_RULES` (`src/decoy/cli/usage/_flag_rules.py:172-193` for `fit`), with one generated test per row.
- The CLI size cap is 800 lines per file (`tests/sentry/layout/test_module_size.py`). `fit/_command.py` is 647, `gen/_fit.py` 407, `fit/_args.py` 184.

## 5. Design

### 5.1 Declaration surface

Four repeatable flags, in the style the command already has (`--parse-dates`, `--dp-number COL:LO:HI`, `--preserve-date COLUMN=DATE`). Each is one F06 column contract.

| Flag | Operand | Column contract it stands for |
|---|---|---|
| `--integer` | `COLUMN` | `logical_type: integer`, `parse_format: {id: integer/ascii/v1}` |
| `--decimal` | `COLUMN=PRECISION,SCALE` | `logical_type: decimal`, `parse_format: {id: decimal/plain/v1, precision, scale}` |
| `--date` | `COLUMN` or `COLUMN=FORMAT` | `logical_type: date`, `parse_format: {id: date/iso8601/v1}` or `{id: date/strptime/v1, format}` |
| `--text` | `COLUMN` | `logical_type: string`, `parse_format: {id: string/exact/v1}` |

`COLUMN=...` splits at the last `=`, the rule `--preserve-date` uses. The words are the YAML `logical_type` names and the language's `as` shapes, so a user learns one vocabulary.

**Why flags and not a file.** A pipeline that could supply the contract is not at hand: `fit` takes a bare CSV, and the generate pipeline that later reads the snapshot has no source columns. A new types file would be a second format to version and document for a handful of columns. Flags add no format, show in `--help`, and DP mode already declares columns this way. A file form can be added later beside the flags if long declarations become a real pain.

**The line to add.** In a refusal, the line to add is the flag, for example `add --decimal COLUMN=PRECISION,SCALE`. S1 has no "declare this" refusal, because S1 refuses nothing about an undeclared column. S4 adds it.

### 5.2 Read path

`fit_exact_snapshot` gains one keyword, `declared`, a tuple of `DeclaredColumn`. With an empty tuple the function runs exactly today's statements.

1. The count and sample pass is unchanged. It already reads text.
2. The code scan skips declared `--integer`, `--decimal` and `--date` columns, as it skips `--parse-dates` columns. A `--text` column is still scanned: "all digits with a leading zero" is a fact the withholding rule uses (`padded_code_columns`), not a type.
3. The typed parse is the same single `read_fit_csv` call. Its `dtype` map now also maps every declared column to `str`. No call is added, so no sentry count moves.
4. A declared column that the CSV lacks is refused (`fit_declared_column_missing`) before any conversion.
5. `apply_declared(frame, declared)` converts each declared column in place:
   - missing cells stay missing (see 6.3);
   - every other cell goes through the compiled F06 parser;
   - integer: `int64`, or `float64` when the column has a missing cell (today's dtype, so the label and the stats match);
   - decimal: each `Decimal` to `float`, column `float64`;
   - date: `datetime64[ns]`, or `datetime.date` cells when a date is outside the pandas range (the form `_read_far_dates_as_calendar` already hands the engine);
   - text: left as read.
6. `apply_declared` returns `None`, or one `DeclaredFailure` (flag, position, engine reason code, count of failing cells, first failing row). It raises nothing for data. `fit_exact_snapshot` turns a failure into `FitSourceError` after the call returns, so no exception context exists (recurring defect 3).
7. A sampled fit (`--rows`) runs the same steps on the sampled records. The first failing row is mapped back to the file's record number through the sample positions.

The new module imports no pandas. It calls methods on the frame it is given (`map`, `astype`), so `pandas-imports.json` gains no entry.

### 5.3 Messages

All text is `SafeText` built from fixed templates plus slots: the flag (`token_text`), counts (`count_slot`), and the engine reason code (`token_slot`). No column name is printed, because the name is a command-line operand and the name slot would print `<withheld>`. The column is identified by flag and position.

| Case | Code | Text |
|---|---|---|
| Malformed operand | `fit_declared_spec_invalid` | `--decimal expects COLUMN=PRECISION,SCALE (whole numbers, scale no larger than precision, precision at most 38).` One fixed line per flag |
| Format the engine refuses | `fit_declared_spec_invalid` | `--date expects COLUMN or COLUMN=FORMAT; the format may use %Y, %m and %d.` |
| Column declared twice, or also in `--parse-dates` | `fit_declared_duplicate_column` | `a column is declared more than once across --integer, --decimal, --date, --text and --parse-dates.` |
| Declared column not in the CSV | `fit_declared_column_missing` | `declared column(s) not in the CSV: {count} (the {nth} {flag} column is the first).` |
| Cell does not fit | `fit_declared_cell_invalid` | `the {nth} {flag} column has {count} cell(s) that do not fit its declared type ({reason}); the first is data row {row}.` Hint: `fix the cells, or declare the column with --text.` |
| With `--epsilon` | `dp_mode_declared_types_unsupported` | the table's own `exclusive` text |

Exit code 1 for all of them (`_FitUsageError` and `FitSourceError` both map to `EXIT_INPUT` today).

## 6. Behavior

### 6.1 What changes for a declared column

| Cell | Today (inferred) | Declared |
|---|---|---|
| `042` in a column of whole numbers with no other leading zero rule hit | 42 | `--integer`: 42. `--text`: `042` |
| `00501` in an all-digit column | text (the code guess) | `--integer`: 501. `--text`: text. The declaration wins |
| `1.0` among whole numbers | column becomes float | `--integer`: refused |
| `1e3`, `.5`, ` 7` | parsed as numbers | refused |
| `12.345` with `--decimal c=10,2` | 12.345 | refused (more digits than the declared scale) |
| One word among numbers | column silently becomes text | refused |
| `2026-02-30` | column silently becomes text | `--date`: refused |
| `9999-12-31` | column becomes text unless `--preserve-date` | `--date`: a date |
| `03/04/2026` | layout guessed by pandas | `--date c=%m/%d/%Y`: 4 March. No guess |

### 6.2 Flag interplay

- `--epsilon` with any of the four flags: refused by `FLAG_RULES` (four `exclusive` rows, one code).
- `--parse-dates` stays and behaves as today. A column in both `--parse-dates` and a new flag is a duplicate declaration.
- `--preserve-date` still needs its column in `--parse-dates` (the existing `covered` rule, unchanged in S1). A `--date` column cannot take `--preserve-date` until S2. The guide says so.
- `--joint`, `--fanout`, `--numeric-bins`, `--include-values`, `--rows`: work on a declared column as on any column of that kind. `--rows` keeps its fixed seed, so a sampled declared fit is deterministic.

### 6.3 Missing cells

A declared column keeps today's missing-cell rule: a blank cell and the pandas default tokens (`NA`, `NULL`, `N/A`, `nan` and the rest) are missing. This is the rule the typed parse applies to every column today, and parity (promise 4) depends on it. It is not a type guess, but it is an undeclared reading of a value, so it is listed under Open points.

## 7. Failure modes

| Failure | What happens |
|---|---|
| A bad cell in a declared column | The fit stops with `fit_declared_cell_invalid`. No snapshot file is written or replaced |
| A parser failure carries a cell into a message or traceback | Cannot: `CastOutcome` holds a reason code only, and S1 raises after the call returns. Test FD-7 plants a marker cell and searches stdout, stderr and `--json` for it |
| A declared column is still inferred | Would show as a silent float or text column. Tests FD-4 and FD-6, and the mutation in section 11 |
| A file changes between the reads | Existing `fit_source_changed` path, unchanged |
| Integers past 2^53 with a missing cell lose exactness in `float64` | Same as today. Open point |
| A header that is really a data row (headerless file) | Messages print no column name, so nothing from the header is shown |
| A date format with a time directive | Refused at the flag, before the file is read |

## 8. Design notes

- **Principles.** Information hiding: the flag grammar, the F06 specs and the conversion are behind two functions. Callers pass one typed object (`declared`), not four lists. Single responsibility: flag parsing stays in `fit/_args.py` with the other fit flags; conversion sits beside the fit in `gen/`, because `gen/_fit.py` owns the frame and `fit/` already imports `gen/` (the reverse import is not allowed).
- **Pattern followed.** Declared column types on a CSV read (pyarrow `column_types`, DuckDB `types`), with the cast done by the engine's F06 parser.
- **Where each fact lives.** The format ids and their rules: the engine catalog. The flag-to-contract mapping: one table in `gen/_declared.py`, checked through `validate_format_spec` at parse time. Flag pairs: `FLAG_RULES`. The one CSV read: `read_fit_csv`.
- **No new structure beyond that.** No registry, no base class, no types file.
- **Known duplicate.** `src/decoy/lang/_shapes.py` also spells `integer/ascii/v1` and `decimal/plain/v1`. The language package is self-contained and the fit may not import it. Both spellings are validated by the engine, so a wrong id fails a test in either place.

## 9. Slices

| Slice | What | Repo | Risk | Contract bucket | Depends on | Tests | Docs | Baselines |
|---|---|---|---|---|---|---|---|---|
| S1 | The four flags, the declared read path, the `--epsilon` rows | CLI | R2 | 1.x minor (additive) | nothing | section 10 | `docs/cli-reference.md` (regenerated), `CHANGELOG.md`, `docs/guides/shape-and-privacy/03-fit-and-generate.md`, the fit epilog; roadmap: add row NO-INFER-FIT to `docs/roadmap/groups/generate.md` and fix the Later count in `docs/ROADMAP.md` | none changes: `runtime-inference.json`, `pandas-imports.json`, `csv-read-allow.json` stay as they are |
| S2 | `--preserve-date` accepts a `--date` column (the `covered` rule reads both flags) | CLI | R1 | 1.x minor (a refusal becomes a success) | S1 | flag-rule cases, one e2e | guide, changelog | none |
| S3 | A declared timestamp parse format in F06, then a release and the CLI repin; `--date` or a new `--timestamp` flag takes it | engine, then CLI | R2 | 1.x minor (additive format) | S1 | engine F06 battery, CLI e2e | engine `docs/declared-casting.md`, CLI reference | none |
| S4 | Undeclared columns are no longer inferred, as OD-1 decides. `--parse-dates` handling as OD-3 decides. The `init` scaffold moves to its own setup-time read | CLI | R2 | per OD-1: 1.0 work before the freeze, or 2.0, or a 1.x opt-in | S1, S3 for timestamps, OD-1, OD-2 | new refusal tests, journey updates | guide, journey, changelog (Breaking) | `runtime-inference.json`: delete `read_fit_csv::read_csv:no-dtype` and the fit `via:` entries it frees; `pandas-imports.json` shrinks only with row 4 |

S1 is the slice this plan sends to build. S2 to S4 each get a short plan section or their own plan before they start.

## 10. Acceptance tests for S1

Written first and run red. New files: `tests/e2e/first_user/test_fit_declared_types.py` (CliRunner, real files) and `tests/unit/test_fit_declared.py`.

| Id | Test | Proves |
|---|---|---|
| FD-1 | `test_declared_columns_match_todays_snapshot` (e2e) | A clean file with integer, decimal, ISO date and text columns. The snapshot from the fully declared run equals the snapshot from today's run of the same file (`--parse-dates` for the date), as parsed JSON, whole document. Repeated with missing cells in each column |
| FD-2 | `test_declared_fit_is_deterministic_under_rows` (e2e) | `--rows 50` on a 500-row declared file twice: equal bytes. Equal to today's sampled snapshot of the same file |
| FD-3 | `test_text_declaration_keeps_leading_zeros` (e2e) | A ZIP column declared `--text` is not numeric and keeps its code handling; the same column declared `--integer` is `numeric` |
| FD-4 | `test_bad_cell_is_refused_not_widened` (e2e, parametrized) | `1.0` under `--integer`, a word under `--decimal`, `12.345` under `--decimal c=10,2`, `2026-02-30` under `--date`: exit 1, code `fit_declared_cell_invalid`, the count and row are right, no snapshot file exists afterwards, an existing snapshot file is unchanged |
| FD-5 | `test_declared_column_missing_from_csv` (e2e) | exit 1, `fit_declared_column_missing`, not the "could not read" text |
| FD-6 | `test_declared_column_is_not_inferred` (e2e) | A `--text` column of plain numbers has kind `categorical` or `freetext` and dtype `object`. A `--date c=%m/%d/%Y` column with `03/04/2026` lands in March |
| FD-7 | `test_no_cell_or_name_in_any_output` (e2e, parametrized over default, `--json`, `--verbose`) | A marker string as the bad cell and a marker column name: neither appears in stdout or stderr. The raised error has `__cause__ is None and __context__ is None` |
| FD-8 | `test_far_date_is_a_date` (e2e) | `--date end` on a column holding `9999-12-31`: kind `datetime` |
| FD-9 | `test_declaration_grammar` (unit, parametrized) | Good and bad operands for each flag; a duplicate across flags; a duplicate with `--parse-dates`; `--decimal c=5,7`; `--date c=%H:%M`; each bad operand plus `"\n"` is refused (recurring defect 1) |
| FD-10 | `test_every_flag_builds_a_valid_engine_spec` (unit) | Each row of the flag table passes `validate_format_spec` |
| FD-11 | generated `tests/e2e/flag_rules/` cases | `--epsilon` with each new flag is refused with `dp_mode_declared_types_unsupported` |
| FD-12 | `test_no_declaration_is_todays_path` (unit) | With an empty `declared`, `fit_exact_snapshot` makes the same `read_fit_csv` calls with the same keywords as on the base (spy, as `tests/unit/test_fit_code_scan_chunked.py` does) |
| existing | `tests/e2e/test_fit_command.py`, `tests/e2e/test_fit_preserve_date.py`, `tests/e2e/first_user/test_fit_*.py`, `tests/e2e/first_user/test_items_generate_init.py` | Promise 5: unchanged and green |
| guards | `tests/unit/test_cli_surface.py`, `tests/sentry/` | The reference is regenerated; no baseline moves |

No existing test is edited.

## 11. Choke point and guard mutation

- **Rule: one CSV read on the fit path.** Enforced by `read_fit_csv`. Guards: `tests/sentry/test_csv_read_choke_point.py::test_read_fit_csv_has_exactly_the_pinned_callers` and `::test_no_csv_read_outside_the_choke_point`, plus `tests/sentry/layout/test_no_runtime_inference.py::test_runtime_inference_matches_the_baseline`. S1 adds no caller and no call. Mutation that must turn them red: add `read_fit_csv(source, dtype=str)` (or a direct `pd.read_csv`) inside `gen/_declared.py`.
- **Rule: a declared column is never inferred.** Enforced in one place, the `dtype` map of the typed parse. Guards: FD-4 and FD-6. Mutation that must turn them red: leave the declared columns out of that `dtype` map.
- **Rule: flag pairs go through `FLAG_RULES`.** Existing guard `tests/sentry/cli_text/test_flag_rules_choke_point.py`. S1 adds rows, not a second mechanism.

## 12. Placement

| File | Directory | CODEMAP row | Sits beside |
|---|---|---|---|
| `src/decoy/cli/gen/_declared.py` (new) | `src/decoy/cli/gen/` | "Generation CLI helpers (the exact fit shared by `fit` and `init` ...)" | `_fit.py` |
| `tests/e2e/first_user/test_fit_declared_types.py` (new) | `tests/e2e/first_user/` | same row, Tests column | `test_fit_rows.py` |
| `tests/unit/test_fit_declared.py` (new) | `tests/unit/` | same row, Tests column | `test_fit_code_scan_chunked.py` |

`src/decoy/cli/gen/` holds 6 modules, so the 25-module limit is far. No map change is needed.

## 13. Size

| File | Before | After (about) | Public names added |
|---|---|---|---|
| `src/decoy/cli/gen/_declared.py` | 0 | 170 | `DeclaredColumn`, `DeclaredFailure`, `declared_column`, `apply_declared`, `declared_failure_text` |
| `src/decoy/cli/gen/_fit.py` | 407 | 435 | keyword `declared` on `fit_exact_snapshot` |
| `src/decoy/cli/gen/__init__.py` | 51 | 58 | re-exports of the names the fit command uses |
| `src/decoy/cli/fit/_args.py` | 184 | 250 | `_parse_declared` |
| `src/decoy/cli/fit/_command.py` | 647 | 695 | options `--integer`, `--decimal`, `--date`, `--text` |
| `src/decoy/cli/usage/_flag_rules.py` | 423 | 430 | code `dp_mode_declared_types_unsupported`, four rows |
| tests (two new files) | 0 | 380 | |
| docs (reference, changelog, guide, roadmap rows) | | 80 | |

About 780 lines with tests, inside the 800-line slice rule. Five new error codes, four flags. A build past about 1,000 lines stops and explains.

## 14. Owner decisions

**OD-1. When does `decoy fit` stop inferring undeclared columns?** The rule of 2026-12-22 says never guess at run time. The contract says a changed output or a new refusal for a run that is valid today is 2.0, unless it lands before the 1.0 freeze.

| Option | Meaning | Cost |
|---|---|---|
| (a) Before the freeze | S4 lands as 1.0 work. `decoy fit data.csv` then needs every column declared (the DP mode rule), or reads undeclared columns as text | Adds a slice and journey, guide and QA changes to the V1 path. Needs S1 first. Timestamps need S3 or stay on `--parse-dates` |
| (b) Warn through 1.x, flip in 2.0 | 1.x prints a stderr warning that counts inferred columns. Inference stays in the product for all of 1.x | The program's inference sentry cannot reach an empty baseline before 2.0 |
| (c) Opt-in strict flag in 1.x | `--declared-only` refuses an undeclared column. Default unchanged | Same as (b), plus one flag to keep forever |

Recommendation: (a), with S4 kept to the smallest form (refuse an undeclared column with the count and the flags to add, as DP mode does). It is the only option that meets both the rule and the contract. If the owner will not add 1.0 work, take (c) together with the warning of (b). S1 is the same under every option.

**OD-2. May a fit refusal print a column name?** The row says the refusal names the column. The F31 operand rule withholds any name the user typed, and a header of a headerless file is data. S1 names the column by flag and position. S4's "declare this" refusal concerns columns the user did not type. Options: print header names there (the success summary already prints them), or print a count and positions only. Recommendation: count and positions in the error line, as DP mode does today (`dp_columns_omitted`), until the owner says header names are safe to print in a refusal.

**OD-3. What happens to `--parse-dates`?** It guesses the layout. Options: keep it through 1.x as the timestamp path and retire it with S4 once S3 exists; or retire it at the same moment as OD-1. Recommendation: tie it to OD-1 and S3.

## 15. Open points

- Missing-value tokens are not declared (6.3). F06 has `sentinel_to_null`. Deciding the tokens belongs with S4.
- An integer column with a missing cell is stored as `float64`, as today. A nullable integer dtype would generate whole numbers but changes the snapshot. Left for a behavior-version change.
- Confirm that `E:declared_casting` (`compile_parser`, `validate_format_spec`) is on the engine's frozen public surface (`E:docs/frozen-surfaces.md` names the package). If it is not, S1 needs an engine export note before the CLI depends on it across releases.
- The builder confirms that pandas ignores a `dtype` key for a column the file lacks; if it raises, the missing-column check reads the header from the code-scan pass instead.
- `no-guessing.md` asks for the row in `docs/roadmap/groups/generate.md`. S1's docs step adds it.

## 16. Test depth for S1

```text
Test scope
Tiers:        T0, T1, T3 once on the merge head because the fit flag set is a frozen contract surface
Named tests:  tests/unit/test_fit_declared.py, tests/e2e/first_user/test_fit_declared_types.py
T0:           scripts/dev/gates.sh --steps tests tests/unit/test_fit_declared.py tests/e2e/first_user/test_fit_declared_types.py
T1:           scripts/dev/gates.sh   (env, ruff, tests/sentry, layers, tests touching files changed against origin/main)
Plus:         tests/e2e/test_fit_command.py tests/e2e/test_fit_preserve_date.py tests/e2e/first_user tests/e2e/flag_rules tests/unit/test_cli_surface.py tests/unit/test_fit_code_scan_chunked.py
Guards:       tests/sentry (all), named in section 11
Triggers:     frozen contract surface (new flags, regenerated docs/cli-reference.md)
Mutations:    on the declared-parse logic only, rerun on the final head:
              1. drop declared columns from the dtype map            -> FD-4, FD-6 red
              2. treat a failed CastOutcome as a missing cell        -> FD-4 red
              3. cast integer to float64 always                      -> FD-1 red
              4. swap %m and %d handling (pass ISO for a format)     -> FD-6 red
              5. put the cell into the failure text                  -> FD-7 red
              6. add a read_fit_csv call in gen/_declared.py         -> the csv choke point and inference sentries red
Full suite:   not at slice; once on the merge head, failing ids diffed against the stored main baseline
```

If `gates.sh` has no `--steps tests` form for a path list, run the two files with `.venv/bin/pytest -x` for T0. Each call stays in the foreground and under 10 minutes.
