Status: plan

# NO-INFER-FIT: `decoy fit` reads declared column types

Rules consulted: dev-rules `README.md`, `00-universal.md`, `development-loop.md`, `profiles/local-operations.md`, `risk-and-exceptions.md`, `feature-dev.md`, `api-and-compatibility.md`, `testing.md` (Test depth), `cross-cutting-concerns.md`, `architecture.md`, `reuse-first.md`, `proportionality.md`, `security.md`, `documentation.md`, `catalogs/recurring-defects.md`; engine `docs/compatibility-contract.md` sections 3.4 and 3.6; CLI `docs/roadmap/working-rules.md` 4.2

Author: planner. Date: 2026-12-23. Row: NO-INFER-FIT, order 12 of the 1.x no-guessing program ([no-guessing.md](../roadmap/no-guessing.md)). Risk: R2 (a CLI flag surface, data handling, and an engine stability tier). Bases: CLI `origin/main` `22d343a`, engine pin `decoy-engine==0.28.19` as installed by `scripts/dev/bootstrap.sh`.

Anchors: a path that starts with `src/decoy/` or `tests/` is in the CLI repo. `E:` is the pinned engine under `decoy_engine/`. "F06" is the engine's declared-casting contract (`E:declared_casting/`, `E:contracts/declared_casting.py`).

This is 1.x work built ahead. Nothing in it merges before 1.0.0 ships. Open product decisions for this row are tracked outside this repo; S1 does not depend on them.

## 1. Goal and the pinned guarantee

**Goal.** A user can tell `decoy fit` the type of a CSV column. A declared column is never typed from its cells.

**What slice S1 promises.**

1. Four new flags declare a column: `--integer`, `--decimal`, `--date`, `--text`.
2. A declared column is read as text and converted by the engine's F06 parser for its declared type. No pandas type inference touches it.
3. A cell that was read and does not fit the declared type stops the fit. Exit code 1. The message gives the flag and the position of the declaration. The count of failing cells, the row number and the engine's reason go in separate fields of the error object, not in the sentence. No output holds a cell, a column name the user typed, or parser text. Under `--rows` only the sampled records are read, so a bad cell outside the sample is not seen (as for every fit check today).
4. Parity with today's read, for a file where every cell of the declared column is inside the F06 grammar and today's inferred type equals the declared type:
   - integer and text columns, and date columns inside the pandas date range: the snapshot equals today's snapshot, byte for byte;
   - decimal columns whose cells each hold at most 15 digit characters (every digit in the cell counts, leading and trailing zeros included; the sign and the point do not): the same;
   - decimal cells with more than 15 digit characters: the declared read gives the correctly rounded double. Today's read uses the pandas fast parser, which keeps only the first 17 digit characters of a cell and drops the rest, so the two reads can differ by whole digits, not only the last bit, and the snapshot can differ with them. Measured on the pin: `956.0342718892493` reads today as `956.0342718892492`; `6129548024747903.49` reads today as `6129548024747904.0` and declared as `6129548024747903.0`; `0.00933874216477439` reads today as `0.0093387421647743`; `0.000000000827561123566` reads today as `8.275611e-10` and declared as `8.27561123566e-10`. S1 does not change today's read.
   Cells that today's read accepts and F06 refuses (` 7`, `1e3`, `+1.0`, `.5`) are outside parity: declared, they stop the fit (6.1).
5. A run with none of the four flags behaves exactly as today: same snapshot bytes, same messages, same exit codes.

**What S1 does not promise.** Anything about a column the user did not declare. Undeclared columns keep today's inference in S1.

## 2. Non-goals

- No change to undeclared columns, and no removal of `--parse-dates`.
- No change to `decoy init --preset generate`. It calls the same fit with no declarations. `init` writes a reviewed setup suggestion, which the program allows to sniff.
- No declared timestamp type. F06 has calendar dates only (`%Y %m %d`). A timestamp column keeps `--parse-dates` until S3.
- No declarations in DP mode. `--epsilon` has its own carrier flags and refuses the new ones.
- No new snapshot field and no schema change. The `decoy-error-v1` object gains no fixed member; the failure details are per-command context members, which that schema already allows.
- No boolean declaration. F06 has `boolean/text/v1`, but no fit learner needs a column as a boolean today. It can be added later as a fifth flag.
- No declared missing-value tokens (see Open points).
- No move of the fit reader off pandas. That waits for IO-ARROW-CSV (program row 4).
- `--preserve-date` on a `--date` column (S2).

## 3. Established solutions

Search run on 2026-12-23 (WebSearch, five queries): pyarrow `ConvertOptions(column_types=)`, DuckDB `read_csv` `columns`, `types` and `all_varchar`, csvkit `--no-inference`, Polars `schema_overrides` and `infer_schema=False`, Frictionless Table Schema.

| Tool | How a type is declared | What we take from it |
|---|---|---|
| pyarrow.csv | `ConvertOptions(column_types={name: type})`. "Passing this argument disables type inference on the defined columns." The docs use `pa.string()` to keep `001`. ([docs](https://arrow.apache.org/docs/python/generated/pyarrow.csv.ConvertOptions.html), [guide](https://arrow.apache.org/docs/python/csv.html)) | A per-column declaration turns inference off for that column only. Text is the way to keep leading zeros |
| DuckDB | `types={'col': 'INTEGER'}` overrides single columns. `columns=` gives the whole schema. `all_varchar` reads everything as text. ([docs](https://duckdb.org/docs/1.5/data/csv/overview.html)) | Partial override first, full schema later |
| Polars | `schema_overrides` for named columns. `infer_schema=False` reads every column as String. ([docs](https://docs.pola.rs/api/python/stable/reference/api/polars.scan_csv.html)) | Text is the default when inference is off |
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
- Parity probe: a 200-row file read today, and read with every typed column as text then parsed by F06 and cast (`int64`, or `float64` when the column has a missing cell; `float64` for decimals; `datetime64[ns]` for dates). The two snapshots were equal for every column, with and without missing cells. The probe's decimals had two fraction digits. It does not hold for long decimals: past 15 digit characters in a cell, today's parser drops digits and `float(Decimal)` does not (promise 4). Cells of 13, 14 and 15 digit characters gave no mismatch in 60,000 each; 16 gave mismatches. A date column held as `datetime.date` cells gives the same stats and differs only in the `dtype` label.
- Command-line operands are recorded, and a name slot withholds any text that equals one (`src/decoy/operands/__init__.py:128-158`, `src/decoy/_safe_slots.py:37-51`). The fit already follows this: "The rejected names came from the command line and are not echoed" (`_fit.py:112-113`).
- Flag pairs live in one table, `FLAG_RULES` (`src/decoy/cli/usage/_flag_rules.py:172-193` for `fit`), with one generated test per row. A flag-rule refusal is a usage error: exit code 2 (`tests/e2e/flag_rules/test_flag_rules.py:148-160`).
- pandas 2.3.3 ignores a `dtype` key for a column the file lacks. The existing missing-column branch for `--parse-dates` (`_fit.py:367`) is not reached, because pandas raises first and the user sees "could not read".
- `emit_error` takes `context=error_context(...)` and writes each member beside the five fixed ones (`src/decoy/ui/output.py:417`, `:515`). The schema says of `error`: "A reason code is never folded into it" (`docs/schemas/decoy-error-v1.schema.json:20`). `FitSourceError` carries a message and a code only (`_fit.py:56`), and the fit command's `_emit_error` passes only a code and a hint (`_command.py:291`).
- Engine tiers (engine `main`): `decoy_engine.declared_casting` is a public package that contract section 3.4 does not name, so every name in it is internal by the package rule (`E:contracts/stability.py`, contract 3.6). `docs/frozen-surfaces.md` freezes only the `decoy-quarantine/v1` record from that package. The CLI imports nothing from it today.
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

Operand rules:

- `--integer` and `--text` take the whole operand as the column name. Nothing is split.
- `--decimal` splits at the last `=`. `PRECISION` and `SCALE` are one or two ASCII digits each (`[0-9]{1,2}`), matched as text. Python's `int()` is not the test, so `1_0`, `+10`, ` 10` and non-ASCII digits are refused.
- `--date` with no `=` is the column, read as ISO `YYYY-MM-DD`. With an `=`, the text after the last `=` is always the format. A column whose name holds an `=` is declared with an explicit format: `--date "a=b=%Y-%m-%d"`.
- A format must hold `%Y`, `%m` and `%d`, each once, with a separator between them. `%Y%m%d`, `%m/%d/%y` and `%Y-%m` are refused, as the engine refuses them.

The words are the YAML `logical_type` names and the language's `as` shapes, so a user learns one vocabulary.

**Why flags and not a file.** A pipeline that could supply the contract is not at hand: `fit` takes a bare CSV, and the generate pipeline that later reads the snapshot has no source columns. A new types file would be a second format to version and document. Flags add no format, show in `--help`, and DP mode already declares columns this way.

**Wide tables.** One flag per column is long for a wide file: a 60-column table with 40 typed columns is a 40-flag command, which in practice lives in a script. S1 offers nothing shorter. A file form (`--types FILE`) could be added beside the flags later; the operand parser and `apply_declared` take a list of declarations and would serve both.

**The line to add.** In a refusal, the line to add is the flag, for example `add --decimal COLUMN=PRECISION,SCALE`. S1 has no "declare this" refusal, because S1 refuses nothing about an undeclared column.

### 5.2 Read path

`fit_exact_snapshot` gains one keyword, `declared`, a tuple of `DeclaredColumn`. With an empty tuple the function runs exactly today's statements.

1. The count and sample pass is unchanged. It already reads text.
2. The code scan skips declared `--integer`, `--decimal` and `--date` columns, as it skips `--parse-dates` columns. A `--text` column is still scanned: "all digits with a leading zero" is a fact the withholding rule uses (`padded_code_columns`), not a type.
3. The typed parse is the same single `read_fit_csv` call. Its `dtype` map now also maps every declared column to `str`. No call is added, so no sentry count moves.
4. A declared column that the CSV lacks is refused (`fit_declared_column_missing`) before any conversion. The check is new code in `fit_exact_snapshot`: it compares the declared names with the columns of the frame the typed parse returned. It does not use the `--parse-dates` branch at `_fit.py:367`, which is not reached today.
5. `apply_declared(frame, declared)` converts each declared column in place:
   - missing cells stay missing (see 6.3);
   - every other cell goes through the compiled F06 parser;
   - integer: `int64`, or `float64` when the column has a missing cell (today's dtype, so the label and the stats match);
   - decimal: each `Decimal` to `float`, column `float64`;
   - date: every cell is parsed to a `datetime.date` first. Then the bounds are checked on the parsed dates, before any `astype`: if every date is from 1677-09-22 to 2262-04-11, the column becomes `datetime64[ns]`; if any date is outside, the whole column stays as `datetime.date` cells (the form `_read_far_dates_as_calendar` already hands the engine). No pandas out-of-bounds error is raised or caught, so no exception that holds a cell exists;
   - text: left as read.
6. `apply_declared` returns `None`, or one `DeclaredFailure` (flag, position, engine reason code, count of failing cells, first failing row). It raises nothing for data. `fit_exact_snapshot` turns a failure into `FitSourceError` after the call returns, so no exception context exists (recurring defect 3).
7. A sampled fit (`--rows`) runs the same steps on the sampled records. The first failing row is mapped back to the file's record number through the sample positions.

The new module imports no pandas, not under `TYPE_CHECKING` either: the frame parameter is typed `Any`. It calls methods on the frame it is given (`map`, `astype`), so `pandas-imports.json` gains no entry.

### 5.3 Messages

The sentence (`error`) is fixed words plus the flag (`token_text`) and the position of the declaration (`count_slot`). Numbers that describe the data and the engine's reason go in context members, built with `error_context` and typed values. The code is the CLI code; the engine reason code is a context member and is never part of the sentence. No column name is printed, because the name is a command-line operand and the name slot would print `<withheld>`. The column is identified by flag and position: "--decimal column 2" is the second `--decimal` on the command line, written with a digit.

| Case | Code | Exit | `error` | Context members |
|---|---|---|---|---|
| Malformed operand | `fit_declared_spec_invalid` | 1 | `--decimal expects COLUMN=PRECISION,SCALE (whole numbers, scale no larger than precision, precision at most 38).` One fixed line per flag | `flag`, `position` |
| Format the engine refuses | `fit_declared_spec_invalid` | 1 | `--date expects COLUMN or COLUMN=FORMAT. The format needs %Y, %m and %d, each once, with a separator between them.` | `flag`, `position` |
| Column declared twice, or also in `--parse-dates` | `fit_declared_duplicate_column` | 1 | `--decimal column 2 is already declared by --integer column 1.` Both are flag and position | `flag`, `position`, `first_flag`, `first_position` |
| Declared column not in the CSV | `fit_declared_column_missing` | 1 | `--integer column 1 is not in the CSV.` The first missing one is named | `flag`, `position`, `missing_count` |
| Cell does not fit | `fit_declared_cell_invalid` | 1 | `--decimal column 2 has cells that do not fit its declared type.` Hint: `fix the cells, or declare the column with --text.` | `flag`, `position`, `invalid_cells`, `first_row`, `reason` (the engine reason code, for example `declared_decimal_precision_loss`) |
| With `--epsilon` | `dp_mode_declared_types_unsupported` | 2 | the table's own `exclusive` text | none |

`first_row` is the data record number in the file, counting from 1 after the header, also under `--rows`. In human mode the context members are not printed; the sentence, the code and the hint are. `--json` carries all of them.

The `--epsilon` rows are usage errors (exit 2), like every `FLAG_RULES` row. The flag-rule text has no hint, so the guide's DP page and the new `dp_mode_declared_types_unsupported` entry in `docs/guides/shape-and-privacy/06-troubleshooting.md` point at the DP carrier flags (`--dp-number`, `--dp-flag`, `--dp-text`), which are how a DP fit declares a column.

**Plumbing this needs.** `FitSourceError` gains two optional keywords, `hint` and `context`, and the fit command passes them through `_emit_error` to `emit_error`. `_FitUsageError` gains `context` the same way. Existing raises pass neither, so their output does not change.

## 6. Behavior

### 6.1 What changes for a declared column

| Cell | Today (inferred) | Declared |
|---|---|---|
| `042` in a column of whole numbers with no other leading zero rule hit | 42 | `--integer`: 42. `--text`: `042` |
| `00501` in an all-digit column | text (the code guess) | `--integer`: 501. `--text`: text. The declaration wins |
| `1.0` among whole numbers | column becomes float | `--integer`: refused |
| `1e3`, `.5`, ` 7`, `+1.0` under `--integer` | parsed as numbers | refused |
| A decimal with more than 15 digit characters, inside the declared scale (a small rate such as `0.00933874216477439` counts its leading zeros) | the fast parser's double, with digits past the 17th character dropped | the correctly rounded double (promise 4) |
| `12.345` with `--decimal c=10,2` | 12.345 | refused (more digits than the declared scale) |
| One word among numbers | column silently becomes text | refused |
| `2026-02-30` | column silently becomes text | `--date`: refused |
| `9999-12-31` | column becomes text unless `--preserve-date` | `--date`: a date |
| `03/04/2026` | layout guessed by pandas | `--date c=%m/%d/%Y`: 4 March. No guess |

### 6.2 Flag interplay

- `--epsilon` with any of the four flags: refused by `FLAG_RULES` (four `exclusive` rows, one code), exit code 2.
- `--parse-dates` stays and behaves as today. A column in both `--parse-dates` and a new flag is a duplicate declaration.
- `--preserve-date` still needs its column in `--parse-dates` (the existing `covered` rule, unchanged in S1). A `--date` column cannot take `--preserve-date` until S2. The guide says so.
- A `--date` column whose dates fall outside the pandas range is held as `datetime.date` cells. The engine treats it as a date column (`holds_dates`); its stored `dtype` label is `object`, as for a far-date column read with `--preserve-date` today.
- `--joint`, `--fanout`, `--numeric-bins`, `--include-values`, `--rows`: work on a declared column as on any column of that kind. `--rows` keeps its fixed seed, so a sampled declared fit is deterministic.

### 6.3 Missing cells

A declared column keeps today's missing-cell rule: a blank cell and the pandas default tokens (`NA`, `NULL`, `N/A`, `nan` and the rest) are missing. This is the rule the typed parse applies to every column today, and parity (promise 4) depends on it. It is not a type guess, but it is an undeclared reading of a value, so it is listed under Open points.

A cell that pandas reads as missing is not parsed, so `NA` in a `--integer` column is a missing cell, not a refusal.

## 7. Failure modes

| Failure | What happens |
|---|---|
| A bad cell in a declared column | The fit stops with `fit_declared_cell_invalid`. No snapshot file is written or replaced |
| A parser failure carries a cell into a message or traceback | Cannot: `CastOutcome` holds a reason code only, the date bounds are checked before any cast, and S1 raises after the call returns. Test FD-7 plants a marker cell and searches stdout, stderr and `--json` for it, and checks the raised error has no cause and no context |
| A declared column is still inferred | Would show as a silent float or text column. Tests FD-4 and FD-6, and the mutation in section 11 |
| A file changes between the reads | Existing `fit_source_changed` path, unchanged |
| Integers past 2^53 with a missing cell lose exactness in `float64` | Same as today. Open point |
| A header that is really a data row (headerless file) | Messages print no column name, so nothing from the header is shown |
| A date format with a time directive, or without all of `%Y`, `%m`, `%d` | Refused at the flag, before the file is read |
| The engine changes or removes `compile_parser` in a later release | Slice E0 gives the three names a tier, so a change needs a changelog line that starts with "Experimental:". FD-10 fails at the CLI repin |
| A bad cell outside the `--rows` sample | Not seen. The snapshot is of the sample, as today |

## 8. Design notes

- **Principles.** Information hiding: the flag grammar, the F06 specs and the conversion are behind two functions. Callers pass one typed object (`declared`), not four lists. Single responsibility: flag parsing stays in `fit/_args.py` with the other fit flags; conversion sits beside the fit in `gen/`, because `gen/_fit.py` owns the frame and `fit/` already imports `gen/` (the reverse import is not allowed).
- **Pattern followed.** Declared column types on a CSV read (pyarrow `column_types`, DuckDB `types`), with the cast done by the engine's F06 parser.
- **Where each fact lives.** The format ids and their rules: the engine catalog. The flag-to-contract mapping: one table in `gen/_declared.py`, checked through `validate_format_spec` at parse time. Flag pairs: `FLAG_RULES`. The one CSV read: `read_fit_csv`.
- **No new structure beyond that.** No registry, no base class, no types file.
- **Engine seam.** The CLI uses three engine names: `compile_parser`, `validate_format_spec` and `CastOutcome` (fields `ok`, `value`, `reason`). It imports them in `gen/_declared.py` only.
- **Known duplicate.** `src/decoy/lang/_shapes.py` also spells `integer/ascii/v1` and `decimal/plain/v1`. The language package is self-contained and the fit may not import it. Both spellings are validated by the engine, so a wrong id fails a test in either place.

## 9. Slices

| Slice | What | Repo | Risk | Contract bucket | Depends on | Tests | Docs | Baselines |
|---|---|---|---|---|---|---|---|---|
| E0 | Give `declared_casting.compile_parser`, `validate_format_spec` and `CastOutcome` a stability tier (9.1) | engine | R2 | 1.x minor (additive: three internal names become experimental) | nothing | `tests/sentry/release/test_public_census.py` and the marker sentry | engine `docs/compatibility-contract.md` 3.4 and 3.6, `changelog.d/` fragment | engine: the experimental-names list in contract 3.6 gains three lines |
| S1 | The four flags, the declared read path, the `--epsilon` rows | CLI | R2 | 1.x minor (additive) | E0 released and in the CLI pin, for merge only | section 10 | `docs/cli-reference.md` (regenerated), `CHANGELOG.md`, `docs/guides/shape-and-privacy/03-fit-and-generate.md`, `06-troubleshooting.md` (one entry), the fit epilog; roadmap: add row NO-INFER-FIT to `docs/roadmap/groups/generate.md` and fix the Later count in `docs/ROADMAP.md` | none changes: `runtime-inference.json`, `pandas-imports.json`, `csv-read-allow.json` stay as they are |
| S2 | `--preserve-date` accepts a `--date` column (the `covered` rule reads both flags) | CLI | R1 | 1.x minor (a refusal becomes a success) | S1 | flag-rule cases, one e2e | guide, changelog | none |
| S3 | A declared timestamp parse format in F06, then a release and the CLI repin; `--date` or a new `--timestamp` flag takes it | engine, then CLI | R2 | 1.x minor (additive format) | S1 | engine F06 battery, CLI e2e | engine `docs/declared-casting.md`, CLI reference | none |
| S4 | Undeclared columns stop being inferred. Timing and form are a product decision. The `init` scaffold moves to its own setup-time read | CLI | R2 | set by that decision | S1, S3 for timestamps, the product decision | new refusal tests, journey updates | guide, journey, changelog | `runtime-inference.json`: delete `read_fit_csv::read_csv:no-dtype` and the fit `via:` entries it frees; `pandas-imports.json` shrinks only with row 4 |

E0 and S1 are the slices this plan sends to build. S2 to S4 each get a short plan section or their own plan before they start.

### 9.1 Slice E0: an engine tier for the three names

The package rule makes every `declared_casting` name internal, and an internal name may change in any release. The CLI may not depend on that across releases.

- **Tier: experimental.** The names get rows in `EXPERIMENTAL_OBJECTS` (`E:contracts/stability.py`) by defining module: `compile_parser` and `validate_format_spec` in `declared_casting._catalog`, `CastOutcome` in `declared_casting._types`. Each docstring starts with `Experimental:`. Contract 3.4 names the three under `decoy_engine.declared_casting`, and the list in 3.6 gains them.
- **Why experimental and not frozen.** A frozen name can never go back inside a major (contract 3.6), and these functions have had no outside caller yet. The fit is their first. Experimental still gives the CLI what it needs: a change must carry an "Experimental:" changelog line, and the CLI pins one exact engine version, so a change arrives only at a repin, where FD-10 and FD-1 run. The names move to frozen in a later minor by moving the registry rows, once S1 to S3 have used them.
- **What does not change.** No signature, no behavior, no export list, no census floor. The reason codes a `CastOutcome` carries are registered engine codes already. Output bytes made through the parser follow contract 3.3 whatever the tier.
- **Playbook.** Contract change, additive. Fragment: `### Changed (declared-casting parser entry points are experimental, NO-INFER-FIT-E0, <date>)`.
- **Order.** S1 is built and tested against the current pin, where the three names exist with the same behavior. S1 does not merge until E0 is in an engine release and the CLI pin includes that release.

### 9.2 Tickets

| Ticket | Repo | Risk | Playbook | Blocked by |
|---|---|---|---|---|
| E0 | engine | R2 | contract | nothing |
| S1 | cli | R2 | feature | for merge: E0's release and the CLI repin |
| S2 | cli | R1 | feature | S1 |
| S3 | engine, then cli | R2 | feature | S1 |
| S4 | cli | R2 | feature | S1, S3, the product decision |

## 10. Acceptance tests for S1

Written first and run red. New files: `tests/e2e/first_user/test_fit_declared_types.py` (CliRunner, real files) and `tests/unit/test_fit_declared.py`.

| Id | Test | Proves |
|---|---|---|
| FD-1 | `test_declared_columns_match_todays_snapshot` (e2e) | A clean file with integer, decimal (two fraction digits), ISO date and text columns. The snapshot from the fully declared run equals the snapshot from today's run of the same file (`--parse-dates` for the date), as parsed JSON, whole document. Repeated with missing cells in each column. A second case, `test_long_decimal_reads_the_correctly_rounded_value`, run with `--include-values`: a `--decimal d=38,2` column holding `6129548024747903.49` and a `--decimal r=38,18` column of small rates that includes `0.00933874216477439` (a leading-zero cell). It asserts on members that carry the full double, never on the widened or rounded minimum and maximum: the declared snapshot's `quantile_grid.values` for each column equal the grid computed from `float(Decimal(cell))`, and for `d` the value is 6129548024747903.0. The builder first confirms on the pin which stats member holds the unrounded double for each column and names it in the test. The test does not assert equality with today's read. A third case, `test_fifteen_digit_decimals_match_todays_snapshot`: cells of exactly 15 digit characters, some with leading zeros after the point and some negative; the declared snapshot equals today's |
| FD-2 | `test_declared_fit_is_deterministic_under_rows` (e2e) | `--rows 50` on a 500-row declared file twice: equal bytes. Equal to today's sampled snapshot of the same file |
| FD-3 | `test_text_declaration_keeps_leading_zeros` (e2e) | A ZIP column declared `--text` is not numeric and keeps its code handling; the same column declared `--integer` is `numeric` |
| FD-4 | `test_bad_cell_is_refused_not_widened` (e2e, parametrized) | `1.0` under `--integer`, a word under `--decimal`, `12.345` under `--decimal c=10,2`, `2026-02-30` under `--date`: exit 1, code `fit_declared_cell_invalid`, `invalid_cells`, `first_row` and `reason` are right in `--json`, the sentence holds none of them, no snapshot file exists afterwards, an existing snapshot file is unchanged. Sampled case: `--rows 50` on a 500-row file with a bad cell in a sampled record; `first_row` is that record's number in the file, not its place in the sample. And a bad cell only outside the sample: the fit succeeds |
| FD-5 | `test_declared_column_missing_from_csv` (e2e) | exit 1, `fit_declared_column_missing`, `missing_count` right, not the "could not read" text. Run for each of the four flags |
| FD-6 | `test_declared_column_is_not_inferred` (e2e) | A `--text` column of plain numbers has kind `categorical` or `freetext` and dtype `object`. A `--date c=%m/%d/%Y` column with `03/04/2026` lands in March |
| FD-7 | `test_no_cell_or_name_in_any_output` (e2e, parametrized over default, `--json`, `--verbose`) | A marker string as the bad cell and a marker column name: neither appears in stdout or stderr. The `--json` object validates against `decoy-error-v1` and its `error` holds no reason code and no digit other than the position. Unit half: the `FitSourceError` raised for a bad cell, and for a far date mixed with a bad cell, has `__cause__ is None and __context__ is None` |
| FD-8 | `test_far_date_is_a_date` (e2e, parametrized) | `--date end` on a column holding `9999-12-31`, and one holding `1600-01-01`: kind `datetime`, exit 0. The edge dates `1677-09-22` and `2262-04-11` stay `datetime64[ns]`; one day outside each edge takes the `datetime.date` path |
| FD-9 | `test_declaration_grammar` (unit, parametrized) | Good and bad operands for each flag; a duplicate across flags; a duplicate with `--parse-dates`; `--decimal c=5,7`; precision or scale written `1_0`, `+10`, ` 10`, `10 `, a full-width digit, `039`-style three digits: refused; `--date c=%H:%M`, `c=%Y%m%d`, `c=%m/%d/%y`, `c=%Y-%m`: refused; `--date "a=b=%Y-%m-%d"` is column `a=b`; `--integer a=b` is column `a=b`; each bad operand plus `"\n"` is refused (recurring defect 1) |
| FD-10 | `test_every_flag_builds_a_valid_engine_spec` (unit) | Each row of the flag table passes `validate_format_spec` |
| FD-11 | generated `tests/e2e/flag_rules/` cases | `--epsilon` with each new flag is refused with `dp_mode_declared_types_unsupported`, exit 2 |
| FD-12 | `test_no_declaration_is_todays_path` (unit) | With an empty `declared`, `fit_exact_snapshot` makes the same `read_fit_csv` calls with the same keywords as on the base (spy, as `tests/unit/test_fit_code_scan_chunked.py` does) |
| existing | `tests/e2e/test_fit_command.py`, `tests/e2e/test_fit_preserve_date.py`, `tests/e2e/first_user/test_fit_*.py`, `tests/e2e/first_user/test_items_generate_init.py` | Promise 5: unchanged and green |
| guards | `tests/unit/test_cli_surface.py`, `tests/sentry/` | The reference is regenerated; no baseline moves |

No existing test is edited. E0's tests are the engine census and marker sentries, which fail until the three rows and markers agree.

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

`src/decoy/cli/gen/` holds 5 modules plus `__init__.py`, so the 25-module limit is far. No map change is needed.

## 13. Size

S1, CLI:

| File | Before | After (about) | Public names added |
|---|---|---|---|
| `src/decoy/cli/gen/_declared.py` | 0 | 190 | `DeclaredColumn`, `DeclaredFailure`, `declared_column`, `apply_declared`, `declared_failure_text` |
| `src/decoy/cli/gen/_fit.py` | 407 | 445 | keyword `declared` on `fit_exact_snapshot`; keywords `hint` and `context` on `FitSourceError` |
| `src/decoy/cli/gen/__init__.py` | 51 | 58 | re-exports of the names the fit command uses |
| `src/decoy/cli/fit/_args.py` | 184 | 255 | `_parse_declared`; keyword `context` on `_FitUsageError` |
| `src/decoy/cli/fit/_command.py` | 647 | 705 | options `--integer`, `--decimal`, `--date`, `--text`; `_emit_error` passes a context |
| `src/decoy/cli/usage/_flag_rules.py` | 423 | 430 | code `dp_mode_declared_types_unsupported`, four rows |
| tests (two new files) | 0 | 480 | |
| docs (reference, changelog, guide, troubleshooting, roadmap rows) | | 90 | |

About 370 lines of source and 480 of tests: about 850 hand-written lines, a little over the about-800 slice size of working-rules 4.2. The excess is the parametrized test cases, which are the point of the slice. Five new error codes, four flags. A build past about 1,000 hand-written lines stops and explains.

E0, engine: about 6 lines in `contracts/stability.py`, 3 docstring first lines, about 15 lines in the contract, one fragment. About 40 lines.

## 14. Open points

- Missing-value tokens are not declared (6.3). F06 has `sentinel_to_null`. Deciding the tokens belongs with the slice that ends inference for undeclared columns.
- An integer column with a missing cell is stored as `float64`, as today. A nullable integer dtype would generate whole numbers but changes the snapshot. Left for a behavior-version change.
- `no-guessing.md` asks for the row in `docs/roadmap/groups/generate.md`. S1's docs step adds it.

## 15. Test depth for S1

```text
Test scope
Tiers:        T0, T1, T3 once at the gate on the gated head because the fit flag set is a frozen contract surface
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
              7. fold the reason or the count into the sentence      -> FD-7 red
              8. skip the date bounds check (astype directly)        -> FD-8 red
Full suite:   once, at the gate, on the gated head (the head the reviews read); failing ids diffed against the stored main baseline
```

If `gates.sh` has no `--steps tests` form for a path list, run the two files with `.venv/bin/pytest -x` for T0. Each call stays in the foreground and under 10 minutes.

E0 test scope: T0 is `tests/sentry/release/` in the engine; T1 the engine's standard gate; no mutation beyond removing one registry row (the marker sentry turns red).

## 16. Slice S2: `--preserve-date` accepts a `--date` column

Rules consulted: dev-rules `README.md`, `00-universal.md`, `development-loop.md` (PLAN), `risk-and-exceptions.md`, `testing.md` (Test depth), `api-and-compatibility.md`, `cross-cutting-concerns.md`, `reuse-first.md`, `catalogs/recurring-defects.md`; CLI `docs/roadmap/post-1.0-plan.md` ("The rule").

Risk: R1 (one flag-rule row and three fixed texts; no read-path change). Bucket: 1.x minor (a refusal becomes a success). Base: the S1 head. Engine pin unchanged (`decoy-engine==0.28.19`). Depends on S1 only.

### 16.1 Goal and pinned guarantee

**Goal.** A column declared with `--date` can take `--preserve-date`, so a placeholder date such as `9999-12-31` no longer forces the column back to `--parse-dates`. **What S2 promises:**
1. `--preserve-date COLUMN=YYYY-MM-DD` is accepted when COLUMN is named by `--parse-dates` or declared by `--date` (with or without a format).
2. Parity: for a file whose date cells are all `YYYY-MM-DD`, `--date c --preserve-date c=D` writes the same snapshot bytes and the same stdout as `--parse-dates c --preserve-date c=D`, for a whole-file fit and under `--rows`.
3. A `--preserve-date` column that neither flag names is still refused before any file is read: exit 2, code `fit_preserve_date_needs_parse_dates` (the code keeps its name; it now fires for a subset of the cases it fired for).
4. A run without `--date` behaves exactly as on the S1 head: same bytes, messages and exit codes.

**Non-goals.** No change to what `--preserve-date` does to a column (the engine owns that). No `--preserve-date` for `--text`, `--integer` or `--decimal` columns. No preserved date in a non-ISO spelling: the operand stays `YYYY-MM-DD` whatever format `--date` declares. No timestamp columns (S3). No new reason code and no renamed one.

### 16.2 Current state (verified on the S1 head)
- The rule is one table row: `FlagRule("fit", "covered", ("--preserve-date", "--parse-dates"), FIT_PRESERVE_PARSE_DATES)` (`src/decoy/cli/usage/_flag_rules.py:187`). `covered` is binary: `_uncovered` compares the `--preserve-date` columns with the values of one other flag (`:354-360`, applied at `:404-406`); the text is `{first} needs each column named in {second}.` (`:260-264`). `preserve_date_column` splits the operand at the last `=` (`:347-351`).
- Today `decoy fit f.csv --date end --include-values --preserve-date end=9999-12-31 --json` exits 2 with `fit_preserve_date_needs_parse_dates` (run on the S1 head).
- The read path needs nothing. `fit_exact_snapshot` passes `preserve_values_by_column` to the engine untouched (`src/decoy/cli/gen/_fit.py:461-469`). The only `--parse-dates` filter is `_read_far_dates_as_calendar` (`:451-454`), which turns a text column into `datetime.date` cells; a `--date` column already arrives as `datetime64[ns]` or `datetime.date` cells (`src/decoy/cli/gen/_declared.py:121-126`).
- Probe (CLI run in-process with the `covered` row removed, files of 2,000 rows): `--date` and `--parse-dates` gave equal snapshot bytes and equal stdout, whole file and `--rows 500`, for: a `9999-12-31` placeholder in a quarter of the rows; the same with blank cells; an in-range placeholder `1900-01-01` (dtype `datetime64[ns]`); a column that also holds an undeclared far date `1600-01-01`. A second probe through `fit_exact_snapshot` gave equal snapshots for two placeholders on one column, `0001-01-01`, a declared date absent from the data (count 0), a column of only the placeholder, and the range edges `2262-04-11` and `2262-04-12`.
- Three fixed texts name `--parse-dates` as the only way: the refusal `_preserve_date_text` (`_fit.py:134-143`), the option help (`src/decoy/cli/fit/_command.py:288-294`), and the guide (`docs/guides/shape-and-privacy/03-fit-and-generate.md:40` and `:76`, the latter saying a `--date` column cannot take `--preserve-date` yet).
- `tests/e2e/test_fit_preserve_date.py` always passes `--parse-dates end` through its `_fit` helper (`:44-57`), so every existing case stays on the old path. No test asserts the wording of the `covered` text or of `_preserve_date_text` (searched `tests/`); the generated flag-rule case gives only `flags[0]` for a `covered` row (`tests/e2e/flag_rules/test_flag_rules.py:104`).

### 16.3 Design

No new structure: one row kind widens from two operands to "two or more".
- `covered` becomes n-ary on the right, as `requires_any` already is: every column of `flags[0]` is a column of at least one of `flags[1:]`. The row becomes `("--preserve-date", "--parse-dates", "--date")`. Its text is built like `_any_text`: `--preserve-date needs each column named in --parse-dates or --date.`
- The column of a flag value comes from one small table beside `preserve_date_column`: `--preserve-date` uses `preserve_date_column`; `--date` uses a new `date_flag_column(operand)` (the text before the last `=`, or the whole operand when it has no `=`); any other flag uses the value itself. `declared_column` in `gen/_declared.py` calls `date_flag_column` for its own split, so the rule and the parser cannot disagree about which column a `--date` operand names (one place per fact; `cli` packages already import `decoy.cli.usage`).
- `_preserve_date_text` and the option help say "name it in --parse-dates or --date". `docs/cli-reference.md` is regenerated.
- Order is unchanged: the flag table runs first (exit 2), then `_parse_declared` (exit 1), then the read.

**Choke point.** The rule stays a `FLAG_RULES` row; guard `tests/sentry/cli_text/test_flag_rules_choke_point.py`. S2 adds no handler check.

### 16.4 Behavior
| Command line (with `--include-values`) | S1 head | After S2 |
|---|---|---|
| `--parse-dates end --preserve-date end=9999-12-31` | exit 0 | unchanged, same bytes |
| `--date end --preserve-date end=9999-12-31`, cells `YYYY-MM-DD` | exit 2 | exit 0; snapshot bytes equal the row above: the placeholder is counted in `sentinels` and is out of `min`, `max` and the year bins |
| `--date end` with far dates and no `--preserve-date` | exit 0; kind `datetime`, `max` 9999-12-31, a 9999 year bin | unchanged (S1 behavior) |
| `--date end` holding `9999-12-31` and `1600-01-01`, only `9999-12-31` preserved | exit 2 | exit 0; the column is held as `datetime.date` cells (dtype label `object`), `1600-01-01` stays in the range. Same bytes as `--parse-dates` |
| `--date end=%m/%d/%Y`, cells `12/31/9999`, `--preserve-date end=9999-12-31` | exit 2 | exit 0; same snapshot as the ISO file. `--parse-dates` refuses this file today (`fit_preserve_date_invalid`), so this row has no parity partner |
| `--date end` with one bad cell, plus `--preserve-date` | exit 2 | exit 1, `fit_declared_cell_invalid` (the cell check runs before the engine sees the declaration) |
| `--preserve-date` on a column named by neither flag, or declared `--text`, `--integer` or `--decimal` | exit 2 | exit 2, same code, new text |
| `--date end --parse-dates end --preserve-date end=...` | exit 1, `fit_declared_duplicate_column` | unchanged |
| `--date end=%H --preserve-date end=...` (a format the engine refuses) | exit 2 | exit 1, `fit_declared_spec_invalid`: the rule sees column `end`, the parser refuses the format |
| `--date end --preserve-date end=2024-13-45` | exit 2 | exit 1, `fit_preserve_date_invalid`, as for `--parse-dates` |
| without `--include-values`, or with `--epsilon` | exit 2 | unchanged: those rows come first in the table |

### 16.5 Failure modes
- The rule and the parser split a `--date` operand differently: cannot, both call `date_flag_column`. PD-5 checks it for every operand in the S1 grammar list.
- The widened row lets an undeclared column through: the engine refuses a declaration on a column that is not a date column, and the CLI maps it to `fit_preserve_date_invalid` (exit 1). PD-3 keeps the exit-2 path covered.
- A cell or a column name reaches the output: no new text takes a slot; all three texts are constants. PD-4 searches the output for the operand.
- The `--parse-dates` path moves: PD-1 compares against it, and `tests/e2e/test_fit_preserve_date.py` is untouched.

### 16.6 Acceptance tests

Written first and run red. New cases go in a new file, `tests/e2e/first_user/test_fit_preserve_declared_date.py`, and in `tests/unit/test_fit_declared.py`. No existing test is edited.
| Id | Test | Asserts | Mutation that turns it red |
|---|---|---|---|
| PD-1 | `test_preserve_date_accepts_a_declared_date_column` (parametrized: far placeholder, in-range placeholder, blank cells, two placeholders, an undeclared far date beside the placeholder; each whole file and `--rows 500`) | exit 0; snapshot file bytes and stdout equal the `--parse-dates` run of the same file | restore the binary row `("--preserve-date", "--parse-dates")` |
| PD-2 | `test_declared_format_column_takes_an_iso_placeholder` | `--date end=%m/%d/%Y` with `12/31/9999` cells: `sentinels` holds `9999-12-31` with the right count, `max` is the last ordinary day | make `date_flag_column` return the whole operand |
| PD-3 | `test_uncovered_column_is_still_a_usage_error` (parametrized: no flag, `--text`, `--integer`, `--decimal`, a different `--date` column) | exit 2, code `fit_preserve_date_needs_parse_dates`, text names both flags, no file is read (the source path does not exist) | treat any declared flag as covering (read `--text` values too) |
| PD-4 | `test_refusals_stay_value_free` | a marker column name and a marker date appear in no output, default and `--json`, for the exit-2 and the exit-1 refusals | put the operand in the text |
| PD-5 | `test_rule_and_parser_name_the_same_column` (unit) | for each valid `--date` operand of the S1 grammar list, `date_flag_column(op) == declared_column("--date", 1, op).column`; `a=b=%Y-%m-%d` is `a=b`; each operand plus `"\n"` names a different column or is refused (recurring defect 1) | split at the first `=` in one of the two |
| generated | `tests/e2e/flag_rules/` | the widened row still exits 2 with its code when only `--preserve-date` is given | drop the row |

### 16.7 Size, docs, test scope

**Size.** `usage/_flag_rules.py` 428 to about 450 (n-ary `covered`, `date_flag_column`); `usage/__init__.py` +2; `gen/_declared.py` 144, about the same; `gen/_fit.py` and `fit/_command.py` one changed line each. Public names added: `date_flag_column`. About 30 source lines and 130 test lines. A build past 250 hand-written lines stops and explains. **Docs.** `CHANGELOG.md` (one line under the S1 entry), the guide table row and the sentence at `03-fit-and-generate.md:76` (replaced by an example), `docs/cli-reference.md` (regenerated). **Recurring defect classes touched:** 1 (anchored validation: PD-5), 3 (no exception context: no new raise), 9 (mutations on the final head).

```text
Test scope
Tiers:        T0, T1 (R1: S2 may collect on the row's integration branch and take REVIEW and GATE there)
Named tests:  tests/e2e/first_user/test_fit_preserve_declared_date.py, tests/unit/test_fit_declared.py
Plus:         tests/e2e/test_fit_preserve_date.py tests/e2e/flag_rules tests/e2e/first_user/test_fit_declared_types.py tests/unit/test_cli_surface.py
Guards:       tests/sentry (all); tests/sentry/cli_text/test_flag_rules_choke_point.py by name
Triggers:     frozen contract surface (regenerated docs/cli-reference.md): full suite once at the gate
Mutations:    the five in 16.6, rerun on the final head
```

## 17. Slice S3: a declared timestamp format

Rules consulted: dev-rules `README.md`, `00-universal.md`, `development-loop.md` (PLAN), `risk-and-exceptions.md`, `testing.md` (Test depth), `api-and-compatibility.md`, `cross-cutting-concerns.md`, `reuse-first.md`, `catalogs/recurring-defects.md`; engine `CLAUDE.md`, `docs/declared-casting.md`, `docs/compatibility-contract.md` (3.3 derivation labels and format ids, 3.4 and 3.6 on the three experimental names); CLI `docs/roadmap/post-1.0-plan.md` ("The rule"), `docs/roadmap/no-guessing.md`.

Risk: R2 (a parser in the engine, a new CLI flag, data handling). Bucket: 1.x minor, additive in both repos. Bases: the engine tree at version `0.28.19` with slice E0, and the CLI S1 head. `E:` is `src/decoy_engine/` in the engine repo. The product choices are decided: naive, `Z` and numeric offsets; one to six fraction digits of any length within a column; a new `--timestamp` flag with the ISO `T` default; catalog-only engine scope; far timestamps refused by the fit. A rare layout is a stated limit in the documentation, not a feature (17.2).

### 17.1 Goal and pinned guarantee
**Goal.** A user can tell `decoy fit` that a column holds timestamps and how they are written. The engine's declared-casting package parses them by one strict rule, with no layout, zone or unit taken from the cells.

**What the engine part promises (E).**
1. Three new format ids: `timestamp/iso8601/v1` (parse and output, exactly `YYYY-MM-DDTHH:MM:SS`, no zone), `timestamp/strptime/v1` (parse, a declared `format`) and `timestamp/strftime/v1` (output, its inverse).
2. A cell is accepted only if formatting its parsed value by the same format gives the same text back, with one exception: the fraction of a second. Under `%.f` a cell has no fraction, or a `.` and one to six digits, and digits that are not written count as zeros. So `10:00:00`, `10:00:00.0` and `10:00:00.000000` are one value, as are `.5`, `.50` and `.500000`; cells of different lengths may share a column. Every other field has one spelling.
3. The value is a `datetime.datetime` at microsecond resolution. With no zone token in the format it is naive (a clock reading). With `Z`, `%z`, `%:z` or `%#z` it is aware, with the fixed offset the cell states. Nothing is shifted, rounded or truncated: a seventh fraction digit is a refusal.
4. A cell outside the format fails with the registered reason `declared_timestamp_invalid` and no value, message or exception.
5. The result does not depend on the locale, the `TZ` variable, the host's time-zone database or the platform.
6. Nothing existing moves: no current format id, reason, capability manifest byte, route matrix row, `CATALOG_VERSION`, `PLAN_VERSION` or `LogicalType` member changes. No mask or generate config accepts the new ids in this slice.

**What the CLI part promises (C).**
1. `--timestamp COLUMN[=FORMAT]` declares a column. It is read as text and cast by the engine parser, never inferred.
2. A cell that does not fit stops the fit exactly as in S1 (`fit_declared_cell_invalid`, same members, no cell in any output).
3. Parity with today's `--parse-dates` read, for a file whose cells are all inside the declared format and all have the same fraction length: naive columns, `Z` columns and columns with one offset give the same snapshot bytes. A column that mixes fraction lengths has no parity partner: today it silently becomes text, declared it is a datetime column. A column with no filled cell is stored as `datetime64[ns]` whatever its format, as today.
4. `--preserve-date` accepts a `--timestamp` column, as it accepts a `--parse-dates` timestamp column today.
5. A run without `--timestamp` behaves exactly as before.

### 17.2 Non-goals
- No `logical_type: timestamp` for mask pipelines, no `.decoy` language shape, no generate `output_type`. The formats are registered the way `boolean/text/v1` is, in the catalog and outside the declared column contract: the models set `logical = "timestamp"` and `LogicalType` is not widened, so `build_contract` refuses the ids. Timestamps as a mask column type are a separate row.
- No named zones (`Europe/Berlin`), no abbreviations (`EST`), no `%Z`. No conversion of a naive value to an instant. No 12-hour clock, no month or day names, no two-digit year, no unpadded field, no compact layout without separators (`%Y%m%d%H%M%S`), no epoch numbers, no week or ordinal dates.
- Limits the guide states, each with its remedy, instead of code: seven or more fraction digits (SQL Server `datetime2` writes seven by default; nanosecond exports write nine): cast to six digits in the export query, for example `datetime2(6)`, or declare `--text`. A `,` before the fraction. An offset with seconds (PostgreSQL writes one for dates before standard time), `infinity`, `-infinity` and a `BC` suffix: export in UTC or declare `--text`. The fit's range is whole days, slightly narrower than pandas' own (17.5). A space before the offset is refused. `%#z` is narrower than chrono's directive of that name. The stored `dtype` label is `UTC+02:00` when every cell shares that offset and `UTC` when offsets differ, so `--rows` or one daylight-saving row can change the label. In a `cmd.exe` batch file each `%` is doubled.
- In the fit, no timestamp outside the pandas nanosecond range (17.6), and no change to `--date`, `--parse-dates` or undeclared columns.

### 17.3 Established solutions
Read on 2026-12-23 (WebFetch of each page; nothing here is from memory alone):

| Source | What it does | What S3 takes |
|---|---|---|
| pyarrow `csv.ConvertOptions` ([page](https://arrow.apache.org/docs/python/generated/pyarrow.csv.ConvertOptions.html)) and Arrow C++ CSV ([page](https://arrow.apache.org/docs/cpp/csv.html)) | `timestamp_parsers` is a list of strptime formats "tried in order", with a built-in ISO-8601 parser as the default. If every row has an offset the column is a UTC timestamp, "even when the offsets are inconsistent"; if none has, it is a timestamp without zone; a mix stays text. With an explicit type "the reader will error on values without/with zone offsets" | One declared format, never a list to try. Zone-or-no-zone is a property of the column, fixed by the declaration. Mixed offsets normalize to UTC |
| Arrow `Schema.fbs`, Timestamp ([file](https://raw.githubusercontent.com/apache/arrow/main/format/Schema.fbs)) | "Timestamp values do not include any leap seconds". Without a zone a value is "calendar / clock indications" only and cannot be read as UTC; DST "may make some values ambiguous or nonexistent". For an offset date-time, store UTC-relative values | Naive stays naive. No leap second. Arrow type `timestamp[us]`, or `timestamp[us, UTC]` for a zoned format |
| Polars `str.to_datetime` ([page](https://docs.polars.io/api/python/stable/reference/expressions/api/polars.Expr.str.to_datetime.html)) | chrono format; `time_unit` defaults to `us`; offset-aware input with no `time_zone` becomes UTC; `ambiguous` (`earliest`, `latest`, `raise`, `null`) exists because a named zone makes local times ambiguous; `exact=True` requires a whole-string match | Microseconds. Whole-string match. The `ambiguous` question does not arise without named zones |
| chrono `strftime` ([page](https://docs.rs/chrono/latest/chrono/format/strftime/index.html)) and DuckDB format specifiers ([page](https://duckdb.org/docs/2.0/sql/functions/dateformat.html)) | chrono: `%f` is nanoseconds; `%.f` is a "decimal fraction of a second" that "consumes the leading dot"; `%3f` and `%6f` are fixed lengths; `%z` is `+0930`, `%:z` is `+09:30`, `%#z` "allows minutes to be missing or present" (parsing only); `%Z` is ignored when parsing. DuckDB: `%f` is six-digit microseconds, `%g` three-digit milliseconds, `%n` nanoseconds; `%z` takes `±HH:MM`, `±HHMM` or `±HH`; `%p` is the "locale's AM or PM marker" | The dialects disagree on bare `%f`, so it is refused. The one fraction directive is chrono's `%.f`, which carries its own dot and so can be absent. `%z` and `%:z` each mean one spelling; `%#z` is the name for an offset whose minutes may be missing |
| PostgreSQL date/time output ([page](https://www.postgresql.org/docs/current/datatype-datetime.html)) | ISO style "uses a space rather than `T`"; example `1997-12-17 07:37:16-08`; the offset is "hh (hours only) if it is an integral number of hours, else as hh:mm ..., else as hh:mm:ss"; fraction precision 0 to 6; `infinity` and `-infinity` are "displayed unchanged". The page does not say that trailing fraction zeros are dropped | The target layout of 17.5: optional fraction of one to six digits, and `%#z` defined as exactly PostgreSQL's hours-or-hours-and-minutes rule. Whether zeros are dropped does not matter: both spellings are accepted |
| RFC 3339 ([text](https://www.rfc-editor.org/rfc/rfc3339.html)) | `date-time = full-date "T" full-time`; `Z` or a numeric offset; hours 00 to 23 only; second 60 allowed for leap seconds; `-00:00` means "offset unknown"; a space for `T` is an application choice | The `T` default and the offset shape. `-00:00`, second 60 and hour 24 are refused |
| BigQuery `PARSE_TIMESTAMP` ([page](https://docs.cloud.google.com/bigquery/docs/reference/standard-sql/timestamp_functions)), DuckDB `read_csv` ([page](https://duckdb.org/docs/2.0/data/csv/overview.html)) | BigQuery fills "any unspecified field" from `1970-01-01 00:00:00.0` and defaults the zone to UTC. DuckDB takes one `timestampformat` per read | Not followed: a missing field is a refusal, and a missing zone is not UTC. One format per column |
| Python `datetime` ([page](https://docs.python.org/3/library/datetime.html), first 100,000 characters; the format-code table was not reached) | Years 1 to 9999, resolution one microsecond, `second` in `range(60)`, an offset strictly inside one day | The value type and its range |
| In the codebase | `E:declared_casting/_date.py`: a compiled ASCII pattern checks the shape and only the calendar check goes to `datetime.date`; `E:contracts/_declared_formats.py:77-114` validates the format when the spec is built | The same two-step kernel and the same grammar style |

**Design followed.** The engine's own date kernel, widened by time fields; Arrow's rule that a column is zoned or not; chrono's `%.f` and offset directive names; PostgreSQL's offset rule. **Custom code that remains:** the format grammar (about 60 lines) and the kernel (about 130). `datetime.strptime` and `fromisoformat` are not used: both accept more spellings than the grammar admits (promise E2).

### 17.4 Current state (verified)
- A format is a pydantic model in `E:contracts/_declared_formats.py` (`DateIso` `:121`, `DateStrptime` `:134`, `DateStrftime` `:323`), listed in `PARSE_MODELS` and `OUTPUT_MODELS` (`:349`, `:365`), and a row in `_PARSE` and `_FORMAT` of `E:declared_casting/_catalog.py:97-249` with its kernel, inverse id, width rule and vectors. An unknown id is `declared_cast_format_unknown`; a time directive in a date format is `declared_cast_directive_unsupported` (both run on the pin).
- `LogicalType` is closed: `string`, `integer`, `decimal`, `date`, `currency` (`E:contracts/_declared_base.py:23`). A descriptor whose `logical` is outside it is not `declarable` (`_catalog.py:45-49`) and is left out of the capability manifest (`:523`) and the route matrix (`tests/sentry/test_f06_route_matrix.py:68`). `boolean/text/v1` is the one such format today.
- `arrow_type_for_spec` ends in a bare `return pa.date32()` (`E:declared_casting/_boundary.py:74`), so any new logical type would silently map to a date.
- Guards: the tag census takes format ids from the two model tables (`tests/sentry/release/_tags.py:97-100`) and has a floor of 14; the contract says "The 14 declared-casting ids" (3.3). `tests/sentry/test_f06_declared_casting.py` scans the package for `float`, `round`, locale and `dateutil` use (`:198-208`), finds stray format ids by a pattern that lists families by name and has no `timestamp` (`:306-308`), pins the manifest fixture (`:347`), and runs one mutant per `# guard:` line against a vector battery per kernel module (`:490-498`). The property battery is `tests/property/test_f06_declared_casting.py` (round trip, and "a one-edit neighbour is valid only if it is the canonical text of its value").
- `tests/unit/declared_casting/test_gen_types_e2_catalog.py:151` asserts that `boolean/text/v1` is the only non-declarable descriptor.
- Today's fit, `--parse-dates` on the pin (probe, 200 to 300 rows): naive cells give dtype `datetime64[ns]`; `Z` gives `datetime64[ns, UTC]`; one offset gives `datetime64[ns, UTC+02:00]`, with `min` and `max` in UTC. Mixed offsets, a mix of naive and `Z`, a leap second `23:59:60`, `24:00:00`, a `9999` timestamp and a named zone each turn the whole column into text (`freetext`) with no message. Seven or nine fraction digits are read and stored at `microsecond` resolution. A PostgreSQL-style column whose cells mix no fraction, `.5`, `.123` and `.123456` becomes text, naive or with `+00` or `+05:30`; with one fraction length it is a datetime. `--preserve-date` works on a timestamp column (it counts the calendar day).
- Parity probe: a frame column built from Python `datetime` values and cast to the dtype above gave a snapshot equal to today's for naive seconds (`T` or space), one, three and six fraction digits, blank cells, `Z`, `+00` and one offset (labels `UTC+02:00`, `UTC+05:30`). For the mixed-length columns the same frame gave kind `datetime`, resolution `microsecond`. Cast to `UTC` instead, the one-offset case differs in the `dtype` label only.

### 17.5 Design
| Id | Direction | Fields | Shape |
|---|---|---|---|
| `timestamp/iso8601/v1` | parse, output | none | `YYYY-MM-DDTHH:MM:SS`, naive |
| `timestamp/strptime/v1` | parse | `format` | the grammar below |
| `timestamp/strftime/v1` | output | `format`, and the padding fields every output format has | the same grammar |

Format grammar, checked when the spec is validated (`declared_cast_directive_unsupported` otherwise):
- Directives: `%Y %m %d %H %M` each exactly once; `%S` at most once; `%.f` at most once; one of `%z` (`±HHMM`), `%:z` (`±HH:MM`) or `%#z` at most once. Anything else is refused, including `%f`, `%3f`, `%6f`, `%9f`, `%I`, `%p`, `%y`, `%b`, `%j`, `%Z`, `%s`.
- Order: the three date directives in any order, then `%H`, `%M`, `%S`, `%.f`, the zone. `%.f` comes directly after `%S` and the zone token comes last, each with no literal before it.
- Literals: the date separators `- / . space : _ ,`, plus one `T`, plus a final `Z` (which means UTC and excludes an offset directive). A literal stands between any two other directives.
- `%.f` matches nothing, or `.` and one to six digits. `%#z` matches `±HH` when the offset is whole hours and `±HH:MM` when it is not: `+00`, `-08`, `+05:30` are accepted, `+05:00`, `+0530` and `+05:30:00` are refused. Every other field is fixed-width ASCII digits. The pattern is anchored with `fullmatch` and `re.ASCII`. The width rule is `exact` for the ISO id and `bounded` for the two format ids.

| Topic | Decision | Why |
|---|---|---|
| Fractional seconds | Optional; one to six digits; lengths may differ within a column; missing digits are zeros. Seven or more digits are refused | PostgreSQL and many exports drop trailing zeros, so one column holds several lengths. Six digits is the value type's resolution; a seventh would need rounding |
| Zone handling | Naive; `Z`; numeric offset from `-23:59` to `+23:59` in the one spelling its directive names. A zero offset is written with `+`: `-00:00`, `-0000` and `-00` are refused | Fixed offsets need no database. A negative zero would format back with `+` |
| Named zones | Refused at spec validation | They need the time-zone database, whose rules change between releases: the same cell could give a different instant on another host |
| DST gaps and folds | Cannot occur | A naive value is never tied to a zone, and a fixed offset has no transitions |
| Leap seconds, hour 24 | `:60` and `24:00:00` are refused | Arrow and `datetime` have no leap second; RFC 3339 allows hours 00 to 23 only |
| Range | Years 0001 to 9999. For a zoned format the UTC instant must also lie in that range | The `datetime` range; the check is a comparison before any arithmetic, so nothing overflows or raises |
| Arrow type and unit | `timestamp[us]`; `timestamp[us, tz=UTC]` for a zoned format (`arrow_type_for_spec` gains the branch and loses the bare fall-through) | Microseconds cover years 0001 to 9999; nanoseconds stop at 1677 and 2262. A column carries one zone, so instants are stored in UTC |
| Locale, input length | No `strptime`, `strftime`, `fromisoformat`, names or `%p`. A format is at most 64 characters. A cell longer than the longest text its format can write is refused before matching | Promise E5. The cap comes from the format, so a format with many literals cannot refuse its own cells |
| Formatter | Writes the shortest fraction: none for whole seconds, else trailing zeros dropped. Refuses a naive value under a zoned format and the reverse, microseconds under a format without `%.f`, seconds under a format without `%S`, an offset that is not whole minutes, and a `datetime` subclass | No silent loss; the parser re-reads what was written, and the kernel also compares `utcoffset()`, because two aware values are equal across offsets |

**CLI flag: a new `--timestamp COLUMN[=FORMAT]`, not a wider `--date`.** `--date` promised calendar dates in S1, and each S1 flag stands for one logical type. A time-bearing format under `--date` would make the stored type depend on the operand text, and a typo that drops `%H:%M` would quietly give a date column. A flag is frozen once shipped, so a separate flag also leaves `--date` exactly as shipped. With no `=`, the column is `timestamp/iso8601/v1`; with one, the text after the last `=` is the `timestamp/strptime/v1` format, as for `--date`. A PostgreSQL `timestamp` column is `--timestamp "created=%Y-%m-%d %H:%M:%S%.f"`; a `timestamptz` column is `--timestamp "created=%Y-%m-%d %H:%M:%S%.f%#z"`.

**CLI read path.** As S1: the column joins the `dtype` map as text and `apply_declared` runs the compiled parser. Storage, chosen for parity (17.4): naive to `datetime64[ns]`; `Z` to `datetime64[ns, UTC]`; a zoned column whose cells share one offset to that fixed-offset dtype; mixed offsets to `datetime64[ns, UTC]` (today: text). A column with no filled cell is `datetime64[ns]`. **Fit range, one rule per cell:** a cell is refused with `fit_declared_timestamp_out_of_range` unless the day of its wall-clock reading and the day of its UTC instant (the same day for a naive cell) both lie strictly between S1's `_NS_FIRST` and `_NS_LAST`, that is from 1677-09-23 to 2262-04-10. The rule reads one cell, never the other rows, and compares Python values before any `astype`. Both readings are checked because a single-offset column is stored by instant and read by wall clock, and a mixed-offset column is stored in UTC; with both inside whole days, no admitted offset (up to 23:59 either way) can push a stored value past the nanosecond range. Probe through the real snapshot call, with and without `--include-values`: 51 accepted edge cells (naive, offsets `+00:00`, `+02:00`, `-08:00`, `+05:30`, `+14:00`, `-12:00`, `+23:59`, `-23:59`, as a single-offset and as a mixed-offset column) and 240 random accepted cells within two days of either edge all gave kind `datetime`; nothing raised. `1677-09-21T00:12:43.145225`, `2262-04-12T01:00:00+02:00` and `2262-04-11T20:00:00-08:00`, which a check against pandas' own bounds lets through to an `OverflowError` or `OutOfBoundsDatetime`, are refused.

### 17.6 Behavior
| Input | Today (`--parse-dates`) | Declared |
|---|---|---|
| `2024-01-05T13:45:00` with `--timestamp t`; `...Z` or one offset `+02:00` with a format | datetime | datetime, same bytes |
| PostgreSQL `timestamp`: `2024-01-05 13:45:00`, `...00.5`, `...00.123`, `...00.123456` in one column, `--timestamp "t=%Y-%m-%d %H:%M:%S%.f"` | column silently becomes text | datetime, resolution microsecond. With one fraction length throughout: same bytes as today |
| PostgreSQL `timestamptz`: the same with `+00`, `-08` or `+05:30`, format ending `%.f%#z` | the same | zoned datetime; `+05:00`, `+0530` or `-07:52:58` in a cell is refused |
| `2024-01-05 13:45:00.1234567` (SQL Server `datetime2`), or nine digits | read; the snapshot keeps microseconds | refused, `fit_declared_cell_invalid`, reason `declared_timestamp_invalid`. A documented limit (17.2) |
| `03/04/2026 10:00`, `--timestamp "t=%d/%m/%Y %H:%M"` | layout guessed | 3 April. No guess |
| offsets that differ between rows | column silently becomes text | datetime in UTC |
| naive and zoned cells in one column, `23:59:60`, `24:00:00`, a named zone, a fraction under a format without `%.f` | column silently becomes text (the last: read) | refused, `fit_declared_cell_invalid`, reason `declared_timestamp_invalid` |
| a cell whose wall-clock day or UTC day is before 1677-09-23 or after 2262-04-10 | column silently becomes text | refused, `fit_declared_timestamp_out_of_range` (exit 1, `invalid_cells`, `first_row`); the engine parser accepts it, the fit cannot hold it |
| `--timestamp t --preserve-date t=1900-01-01` | counted | counted, same bytes |
| `--timestamp` with `--epsilon`; a column also in `--date` or `--parse-dates` | | refused: the S1 `exclusive` row and duplicate check gain the flag |

### 17.7 Failure modes
| Failure | What happens |
|---|---|
| A cell rides out in a message or traceback, or a far timestamp overflows in a cast or in the snapshot | The kernel returns a reason only and never raises for data; the fit-range rule runs on Python values before any cast, per cell, on both readings. TS-C4, and TS-C6 plants markers |
| Two texts parse to one value | Only where the fraction is written with more or fewer zeros (promise E2); every other field is fixed-width with one zone spelling and no negative zero. TS-E3 pins both halves |
| A host setting changes a result | No locale or zone lookup exists in the kernel. TS-E5 and the widened package scanner |
| The new ids leak into mask configs, or a new logical type maps to `date32` | `build_contract` refuses the ids; the manifest pin and the route matrix sentries are untouched and green; the fall-through in `arrow_type_for_spec` is removed. TS-E7 |
| The engine changes a kernel after the CLI ships | The CLI pins one engine version; TS-C1 and TS-C5 run at each repin |

### 17.8 Acceptance tests
Written first and run red. Engine: new `tests/unit/declared_casting/test_timestamp_kernels.py`; new tests appended to `tests/property/test_f06_declared_casting.py`. CLI: new `tests/e2e/first_user/test_fit_declared_timestamp.py`, cases added to `tests/unit/test_fit_declared.py`.

| Id | Test | Asserts | Mutation that turns it red |
|---|---|---|---|
| TS-E1 | `test_timestamp_vectors` | accept and refuse tables for both parse ids: unpadded fields, a trailing space, `"\n"` after a valid cell, a full-width digit, `2026-02-30T00:00:00`, a date-only cell, a cell one character longer than the format can write. A PostgreSQL table: the four fraction lengths and `+00`, `-08`, `+05:30` accepted and equal to the expected `datetime`; `.5` equals `.500000`; seven digits, a bare `.`, `,5`, `+05:00`, `+0530`, `-00`, `-07:52:58`, `infinity` and a `BC` suffix refused | compile the pattern without `re.ASCII`, or match with `match` in place of `fullmatch`; widen the fraction to `{1,7}` and cut to six; make the minutes of `%#z` always optional |
| TS-E2 | `test_timestamp_format_grammar` (parametrized) | every admitted shape validates; each refused directive and each order, repeat and literal rule fails with `declared_cast_directive_unsupported`; each valid format plus `"\n"` fails | admit `%Z` or `%f` in the directive table; allow a literal between `%S` and `%.f` |
| TS-E3 | `test_timestamp_round_trip`, `test_one_edit_timestamp_is_valid_only_if_canonical` (property; naive, `%.f`, `%:z`, `%#z`) | `parse(format(v)) == v` with equal `utcoffset()`; `format` writes the shortest fraction; a one-character edit of a valid text parses only if it formats back to the edited text once trailing fraction zeros (and a fraction of only zeros) are removed from it | pad the written fraction to six digits; let `%:z` take `+0200`; accept `-00:00` |
| TS-E4 | `test_timestamp_zone_and_range` | offsets kept, hour-only ones too; `+24:00`, `+24`, `-00:00`, `:60`, `24:00:00` refused; `0001-01-01T00:00:00+00:01` and `9999-12-31T23:59:59-00:01` refused without an exception | the guard-mutant sentry sets each `# guard:` line to `False` |
| TS-E5 | `test_timestamp_ignores_locale_and_tz` | results equal under a patched locale table and a changed `TZ` | seeded scanner cases, one per spelling: `datetime.strptime(raw, fmt)`, `time.strptime(...)`, `value.strftime(...)`, `from time import strptime` with a bare call, `from datetime import datetime as d` with `d.strptime`; and `datetime.fromisoformat(...)` in `_timestamp.py` or `_date.py` |
| TS-E6 | sentry rows | `GUARDS` gains `_timestamp.py` with `timestamp_shape`, `timestamp_utc_range`, `timestamp_zero_offset_sign`, `timestamp_whole_hour_offset` and a battery; the stray-id pattern gains the `timestamp` family; the scanner forbids `strptime` and `strftime` in the whole package and `fromisoformat` in the two date kernels only (`_quarantine_codec.py:53-57` uses it for its own records) | a `"timestamp/iso8601/v1"` literal in a module outside the catalog homes |
| TS-E7 | `test_timestamp_formats_stay_outside_declared_contracts` | not `declarable`; `build_contract` with `logical_type: timestamp` is refused, and a contract that names a timestamp id under `logical_type: date` is refused as `declared_cast_contract_invalid` (the id is known, so not `declared_cast_format_unknown`); the manifest equals its pinned fixture; `arrow_type_for_spec` gives `timestamp[us]` and `timestamp[us, UTC]` and raises for an unknown logical | add `timestamp` to `LogicalType` |
| TS-C1 | `test_declared_timestamp_matches_todays_snapshot` (parametrized: naive with `T` and with a space, one, three and six digits throughout, `Z`, `+00`, one offset; blanks; `--rows`) | snapshot bytes equal the `--parse-dates` run | store every zoned column as `UTC` |
| TS-C1b | `test_postgres_export_columns_are_timestamps` (a `timestamp` and a `timestamptz` column that mix no fraction, `.5`, `.123`, `.123456`, with the two operands of 17.5) | exit 0; kind `datetime`; with `--include-values`, `min` and `max` are the exact expected instants to the microsecond; the same file under `--parse-dates` is not a datetime column (the reason the test exists) | pad a short fraction on the left (`.5` read as 5 microseconds) |
| TS-C2 | `test_timestamp_bad_cell_is_refused` (parametrized over the refused rows of 17.6, a seven-digit cell among them) | exit 1, code, `reason`, counts; no snapshot written | treat a failed outcome as a missing cell |
| TS-C3 | `test_timestamp_is_not_inferred` | `03/04/2026 10:00` under `%d/%m/%Y %H:%M` lands in April; a mixed-offset column is `datetime` | also pass the column to `parse_dates` (pandas then types the cells itself, so the declared parser no longer sees the text and the April assertion fails) |
| TS-C4 | `test_timestamp_outside_fit_range_is_refused` (parametrized, each cell run through the whole fit as a naive, a single-offset and a mixed-offset column) | accepted, kind `datetime`: `1677-09-23T00:00:00`, `2262-04-10T23:59:59.999999`, the same two with `+23:59` and `-23:59` where both days stay inside. Refused with the new code, no traceback: `1677-09-22T23:59:59.999999`, `2262-04-11T00:00:00`, `1677-09-21T00:12:43.145225`, `2262-04-12T01:00:00+02:00` (UTC day inside, wall day outside), `2262-04-11T20:00:00-08:00` (wall day inside, UTC day outside), and their mirror cells at the lower edge | check only the UTC instant; check only the wall clock; compare with `<=` |
| TS-C5 | `test_timestamp_flag_grammar` (unit) | operands, `a=b=FORMAT`, duplicates across the three date-like flags, `--epsilon`, each bad operand plus `"\n"`; every flag row passes `validate_format_spec` | split at the first `=` |
| TS-C6 | `test_no_cell_or_name_in_any_output`, `test_preserve_date_accepts_a_timestamp_column` | markers appear nowhere; `--preserve-date` bytes equal the `--parse-dates` run | put the cell in the text; drop `--timestamp` from the `covered` row |

Existing engine test files that change, all by additions: `tests/sentry/test_f06_declared_casting.py` (`GUARDS`, `FORMAT_ID`, the forbidden-call lists and seeded cases), `tests/sentry/_f06_mutation_battery.py` (a `timestamp` battery), `tests/sentry/release/test_tag_census.py` (the floor of 14 becomes 17), the reason-registry fixtures under `tests/fixtures/f29/`, and one line of `test_gen_types_e2_catalog.py:151`, which names `boolean/text/v1` as the only non-declarable format. No existing CLI test is edited.

### 17.9 Slices, tickets, size
| Ticket | What | Repo | Risk | Playbook | Blocked by |
|---|---|---|---|---|---|
| S3-E | The three formats, the kernel `_timestamp.py`, reason `declared_timestamp_invalid`, the `arrow_type_for_spec` branch, tests TS-E1 to TS-E7, docs | engine | R2 | feature | nothing |
| S3-R | Engine release that carries S3-E; CLI repin and lock refresh; the reason manifest of that release | engine, then cli | R2 | release | S3-E |
| S3-C | `--timestamp`, storage, `fit_declared_timestamp_out_of_range`, the `covered` and `exclusive` rows, tests TS-C1 to TS-C6, docs | cli | R2 | feature | S3-R, S1, S2 (the n-ary `covered` row) |

- Design notes: Principles and placement are those of sections 8 and 12: the grammar and kernels stay behind `validate_format_spec` and `compile_parser`, and the CLI adds a row to the S1 flag table, no new structure. Choke points are unchanged (section 11): a format exists only as a catalog row (guard: the stray-id sentry, mutation in TS-E6), the fit reads through `read_fit_csv`, flag pairs are `FLAG_RULES` rows. The fit-range rule has one site, in `gen/_declared.py` beside the S1 date bounds.
- Placement: `E:declared_casting/_timestamp.py` sits beside `_date.py` (CODEMAP row "F06 casting boundary ... kernels in `_numeric.py`, `_date.py`, `_cobol.py`"; the row gains the name). The models go in `E:contracts/_declared_formats.py`. No new CLI file.
- Size, engine: `_timestamp.py` new, about 140; `_declared_formats.py` 435 to about 505; `_catalog.py` 549 to about 590 (it must stay at or under 600: if it would not, the spec constants of the vectors move to `contracts/_declared_formats.py`, which is already a catalog home); `_boundary.py` 564 to 568; `reasons/runtime/_f06.py` +4. About 260 source lines, 360 test lines, 50 of docs. Size, CLI: `gen/_declared.py` 144 to about 195; `gen/_fit.py` 487 to about 495 (`_declared_cell_error`, `:173-200`, hard-codes `fit_declared_cell_invalid` and gains the range code); `fit/_args.py` +15; `fit/_command.py` 696 to about 712 (cap 800); `usage/_flag_rules.py` +3; about 90 source lines, 310 test lines, 60 of docs. Public names added: three format ids, one engine reason, one CLI flag, one CLI code. A slice past one and a half times its estimate stops and explains.
- Docs: engine `docs/declared-casting.md` (three catalog rows, the two PostgreSQL formats as examples, the limits of 17.2; the "Not in V1" line keeps zone names and drops "time"), `docs/compatibility-contract.md` 3.3 (14 ids become 17; the new three are not accepted in config), `docs/reasons.md`, a `changelog.d/` fragment. CLI: `CHANGELOG.md`, `docs/cli-reference.md` (regenerated), the guide's declared-types table with the PostgreSQL operands and a "Limits" list (17.2, each with its remedy), one troubleshooting entry.
- Recurring defect classes touched: 1 (anchored validation: TS-E1, TS-E2, TS-C5), 3 (no exception context: the range refusal is raised after the call returns), 5 (guard scanners: the family pattern and the forbidden-call list each get a seeded case), 9 (mutations on the final head), 11 (no raised caps: `_catalog.py` stays under its limit).

```text
Test scope    S3-E (engine)                                              | S3-C (cli)
Tiers:        T0, T1, T3 at the gate: reason registry and format registry | T0, T1, T3 at the gate: frozen flag set, engine pin moves
Named, plus:  tests/unit/declared_casting (new test_timestamp_kernels.py), tests/property/test_f06_declared_casting.py, tests/acceptance/test_f06_declared_casting.py, tests/unit/test_coded_refusal_core.py | tests/e2e/first_user (new test_fit_declared_timestamp.py), tests/unit/test_fit_declared.py, tests/e2e/test_fit_preserve_date.py, tests/e2e/flag_rules, tests/unit/test_cli_surface.py
Guards:       tests/sentry/test_f06_declared_casting.py, test_f06_route_matrix.py, release/, test_reason_registry.py, test_module_size.py | tests/sentry (all)
Mutations:    the TS-E rows of 17.8, rerun on the final head              | the TS-C rows of 17.8, rerun on the final head
```
