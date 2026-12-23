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
