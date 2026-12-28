Status: plan
Tracks: NO-INFER-FIT (docs/roadmap/groups/generate.md)

# NO-INFER-FIT: `decoy fit` reads declared column types

Rules consulted: dev-rules `README.md`, `00-universal.md`, `development-loop.md`, `profiles/local-operations.md`, `risk-and-exceptions.md`, `feature-dev.md`, `api-and-compatibility.md`, `testing.md` (Test depth), `cross-cutting-concerns.md`, `architecture.md`, `reuse-first.md`, `proportionality.md`, `security.md`, `documentation.md`, `catalogs/recurring-defects.md`; engine `docs/compatibility-contract.md` sections 3.4 and 3.6; CLI `docs/roadmap/working-rules.md` 4.2

Author: planner. Date: 2026-12-23. Row: NO-INFER-FIT, order 12 of the 1.x no-guessing program ([no-guessing.md](../roadmap/no-guessing.md)). Risk: R2 (a CLI flag surface, data handling, and an engine stability tier). Bases: CLI `origin/main` `22d343a`, engine pin `decoy-engine==0.28.19` as installed by `scripts/dev/bootstrap.sh`.

Anchors: a path that starts with `src/decoy/` or `tests/` is in the CLI repo. `E:` is the pinned engine under `decoy_engine/`. "F06" is the engine's declared-casting contract (`E:declared_casting/`, `E:contracts/declared_casting.py`).

**Release (decided 2026-12-26; governs every other statement of release or order in this plan).** All of this row ships in 0.1.1, after 0.1.0. Merge order: E0, the engine release that holds it, the CLI repin, S1, S2, S4-P, S4-M, S4-R; S3 and S4-N follow. The refusal is a breaking change, which a 0.1.x release may make. Where an earlier section says "1.x minor", or section 18 says "before 1.0 freeze" or "1.0 work", read 0.1.1.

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

Rules consulted: dev-rules `README.md`, `00-universal.md`, `development-loop.md` (PLAN), `risk-and-exceptions.md`, `testing.md` (Test depth), `api-and-compatibility.md`, `cross-cutting-concerns.md`, `reuse-first.md`, `catalogs/recurring-defects.md`; engine repository rules, `docs/declared-casting.md`, `docs/compatibility-contract.md` (3.3 derivation labels and format ids, 3.4 and 3.6 on the three experimental names); CLI `docs/roadmap/post-1.0-plan.md` ("The rule"), `docs/roadmap/no-guessing.md`.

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

## 18. Slice S4: undeclared columns stop being inferred

Rules consulted: dev-rules `README.md`, `00-universal.md`, `development-loop.md` (PLAN), `risk-and-exceptions.md`, `proportionality.md`, `refactoring.md`, `testing.md` (Test depth), `api-and-compatibility.md`, `documentation.md`, `security.md`, `cross-cutting-concerns.md`, `catalogs/recurring-defects.md`; CLI `docs/roadmap/no-guessing.md` ("The rule", row 12, end-state check 2), `docs/roadmap/post-1.0-plan.md` ("The rule", bucket "Before 1.0 freeze"), `docs/roadmap/releases-1x.md`, `docs/release/frozen-surfaces.md`, `docs/release/versioning.md`, `docs/roadmap/working-rules.md` 4.2.

Risk: R2 (data handling, a refusal of commands that work today, a sentry baseline). Bucket: **before 1.0 freeze** (a new refusal of something that works today is a contract change, so it lands as 1.0 work). Bases: this branch at `45f59e54` (the S2 work merged with main, so it holds the narrowed inference scanner of 18.3), engine pin `decoy-engine==0.28.19`. "The S2 head" below means this commit.

Decided, and not reopened here: `decoy fit` stops inferring before the freeze, in its smallest form (a count and the flags to add, as DP mode refuses today); a column name may be printed only after an exact check against the CSV header; `--parse-dates` stays as the path for date-and-time columns until `--timestamp` ships (S3); the four flags stay the way to declare, and a types file is not part of S4.

**Merge order, all before the 1.0 freeze:** the engine release that holds E0, the CLI repin to it, S1, S2, then S4-M and S4-P (either order), then S4-R. S3 and S4-N stay 1.x and S4 does not wait for S3.

**Lines of this plan and the roadmap that change in the commit that adds this section:**
- the line under the title ("Nothing in it merges before 1.0.0 ships"): it now holds for S3 and S4-N only;
- section 9 and 9.2: the contract class of E0, S1 and S2 changes from "1.x minor" to "before 1.0 freeze" (still additive); the S4 row points here; the sentence that S4 depends on S3 is struck (`--parse-dates` is the date-and-time path until S3);
- `docs/roadmap/groups/generate.md:33`: "merges after 1.0.0" is replaced by the order above, and the row splits (18.10);
- `docs/roadmap/no-guessing.md` row 12: "refused with the column name and the line to add" becomes "every undeclared column is refused with a count and the flags to add; the column name follows in S4-N".

### 18.1 Goal and pinned guarantee

**Goal.** In exact mode, `decoy fit` takes no column type from a cell. A column the user did not declare stops the fit before a data row is read.

**The rule.** Every column of the CSV header is named by exactly one of `--integer`, `--decimal`, `--date`, `--text` or `--parse-dates`. The roadmap row says "an undeclared column that a learner needs as a number or date is refused". A CSV carries no types, so the fit cannot know which columns those are without reading cells, and reading cells to decide is the guess the program forbids. So every undeclared column is refused, and `--text` is how a user says "not a number, not a date". Naming a column in `--fanout`, `--joint` or `--preserve-date` does not declare it.

**What ticket S4-R promises.**
1. A header with one or more undeclared columns is refused: exit 1, code `fit_columns_undeclared`. The message gives the count and the flags to add. Only the header record is read. No snapshot is written or replaced.
2. A header with an empty, whitespace-only or repeated name is refused: exit 1, `fit_header_invalid`, with a count. Such a column cannot be declared by name. Blank and whitespace-only lines above the header are not part of it: every read skips them, as today.
3. A column named in `--parse-dates` is a declared date-and-time column. It is never stored as text: if it holds a filled cell and was not read as dates, the fit stops with `fit_parse_dates_not_dates` (exit 1, flag and position). The layout of the cells is still read from the cells (18.8).
4. A command line that declares every column, whose header passes promise 2 and whose `--parse-dates` columns are read as dates (promise 3), writes the same snapshot bytes, stdout and exit code as on the S2 head.
5. No refusal of this slice holds a cell, a command-line operand or a column name. Counts, flags and positions only.
6. `decoy init <csv> --preset generate` writes the same snapshot and config bytes as before. It reads the CSV through its own setup-time read.
7. DP mode (`--epsilon`) is unchanged: same reads, same codes, same exit codes.
8. The typed read of the fit passes a type for every column it reads; UD-9 is the guard. The entry `decoy/cli/gen/_fit.py::read_fit_csv::read_csv:no-dtype` leaves `tests/sentry/baselines/runtime-inference.json`, and one entry for the scaffold's setup read replaces it. The sentry records where guessing is allowed; it does not prove the fit's map is complete (18.4).

**What ticket S4-N promises** (names, 18.9). N1: a column part of a compound operand is recorded as an operand, so `--integer amount` and `--decimal amount=10,2` withhold the same word. N2: a fit refusal may show a column name only when the name equals a header cell exactly, is marked source-owned, and passes the display rule (a bare word of at most 64 characters). N3: the undeclared refusal lists the undeclared names under that rule, beside the count.

### 18.2 Non-goals

- No new flag. No `--types FILE`, no `--boolean`, no "all others are text" switch. A true or false column is declared `--text` (18.8).
- No change to `--parse-dates` beyond promise 3, and no removal of it. No `--timestamp` (S3-C).
- No change to the missing-cell rule (6.3): a blank cell and the pandas default tokens stay missing, in `--text` columns too.
- No change to the zero-padded code check on `--text` columns (5.2 step 2). It sets no type.
- No type flags on `decoy init`, and no printed suggestion of flags by `init`.
- No change to `decoy report fidelity` or `decoy report integrity` (program row 13), to `decoy run`, or to the snapshot format.
- No move of the fit reader off pandas (program row 4).
- No support for a file without a header row. The first record is the header, as today.

### 18.3 Current state (verified on the bases above)

- **Where the fit infers.** One call: the typed parse in `fit_exact_snapshot` (`src/decoy/cli/gen/_fit.py:431-436`) passes `dtype` only for zero-padded code columns and declared columns, `or None`, so pandas types every other column. `read_fit_csv` forwards its keywords to `pandas.read_csv` (`:211-215`). The two text passes before it (`:384`, `:423`) and both DP reads (`src/decoy/cli/fit/_command.py:468`, `:569`, with the keywords set at `:451`) pass `dtype=str`.
- **Who shares the reader.** `decoy fit` (`_command.py:537`) and the `init` scaffold, which calls `fit_exact_snapshot(csv, row_limit=read_fit_max_rows())` with no declaration (`src/decoy/cli/gen/_scaffold.py:226`). `decoy run` reads snapshot JSON only. The report verbs read through `cli/_sources.py::read_report_source`, a separate baseline entry. `scripts/qa/`, `examples/`, the journey (`tests/cli_journey.py`, `docs/qa/cli-v1-journey.md`) hold no `decoy fit` step.
- **How DP mode refuses today** (`_command.py:479-493`; run on the S2 head): the header is read with `nrows=0`, the undeclared names are counted, and `decoy fit a.csv --epsilon 1 --delta 1e-6 --dp-number amount:0:500 --json` prints `{"command": "fit", "status": "error", "error": "4 source column(s) not declared for the DP release.", "code": "dp_columns_omitted", "hint": "declare each with --dp-number/--dp-flag/--dp-text, or pass --dp-allow-omit to release only the declared columns."}` and exits 1. Human mode prints `error: [dp_columns_omitted] ...` and a `hint:` line. The comment at `:481` gives the reason for a count: a header read from a headerless file is data.
- **Today's bare fit.** `decoy fit a.csv` on a five-column file exits 0 and types all five columns from their cells. A header-only file exits 0 with every column `empty`. A zero-byte file exits 1 ("could not read"). A header `a,a,,b` exits 0 with the columns `a`, `a.1`, `Unnamed: 2`, `b`: pandas renames them. A header `a,b,` (a trailing comma) exits 0 with a third column `Unnamed: 2`. A raw header read (`header=None, nrows=1, dtype=str, na_filter=False`) returns the cells as written (`a`, `a`, the empty string, `b`) and strips a byte-order mark. Both it and the full read skip blank and whitespace-only lines above the header: a file that starts with a line of three spaces fits today with its real column names, and the raw read returns those names.
- **`--parse-dates` today.** A column pandas cannot read as one layout stays text with no message: a 300-row probe gave `freetext` for an integer and a decimal column, `categorical` for a word column and for a column mixing `2026-01-02` with `03.04.2026`, and `datetime` for `MM/DD/YYYY` cells and timestamps. A column with no filled cell is `datetime64[ns]`, kind `empty`. A far date without `--preserve-date` leaves the column `categorical`. Measured on this head with 40-row columns: time-only cells (`10:05`) and four-digit years (`2004`) come out as `datetime`; ISO date-times where only some rows carry a fraction of a second come out `freetext`; ISO dates mixed with ISO date-times come out `categorical`.
- **True or false columns.** Inferred: dtype `bool`, labels `True` and `False`, and both labels are stored whatever their counts. Declared `--text`: dtype `object`, labels as written (`true`, `false`), kind `categorical` in both, and the 10-row floor of text columns applies. Measured, one `True` in 31 rows: the guessed fit stores `False: 30, True: 1` with `other_count` 0; the `--text` fit stores `False: 30` with `other_count` 1, so the rare label is never generated. With both labels at 10 rows or more the counts are equal.
- **Operands.** `_record_operands` records each option value whole (`src/decoy/__main__.py:215-235`). Probe: after `--integer amount`, a name slot for `amount` prints `<withheld>`; after `--decimal amount=10,2`, `--date placed=...`, `--preserve-date end=...`, `--dp-number amount:0:500` or `--joint state,tier`, the column part prints. A word wrapped by `operands.owned` skips the comparison (`src/decoy/operands/__init__.py:112-121`, `:152`) but still has to pass the display rule (`src/decoy/_safe_slots.py:49`, `src/decoy/_display.py:24`).
- **Sentries.** On this head the inference scanner counts only the guessing site, not its callers, and the baseline holds 7 entries; the one for the fit is `read_fit_csv::read_csv:no-dtype`. An explicit `dtype=None` in a call is a counted site ("the caller chose to infer"); `cli/_sources.py::read_report_source::dtype=None` is the existing example. Any other `dtype=` value satisfies the scanner, a computed `x or None` and a partial map included. `tests/sentry/test_csv_read_choke_point.py` pins one pandas CSV site for the fit (`:90-93`) and its callers by file and function (`:124-126`). A new baseline key needs an `approved_growth` row in `scripts/dev/sentry_registry.toml`.
- **Scratch build of the rule** (a copy of `src/`, with this head's scanner files): making `dtype` a required keyword of `read_fit_csv` and giving the scaffold a read with a literal `dtype=None` changed the scan by exactly two lines: the fit entry is stale, and `decoy/cli/gen/_scaffold.py::_sniffed_fit::dtype=None` is new. The baseline stays at 7 entries. With the header check added, the same copy gave the fit outputs of 18.5, and a fully declared run of a five-column file wrote the same bytes as the S2 head. The scaffold side of the copy is a stub: `decoy init` was not run on it.
- **Sizes.** The CLI cap is 800 lines per file (`tests/sentry/layout/test_module_size.py:19`; the 600 and 700 figures are the engine's). `fit/_command.py` is 698, `gen/_fit.py` 489, `gen/_scaffold.py` 360, `fit/_args.py` 257.
- **Measured cost of the rule** (a recording hook on `fit_exact_snapshot` that reads the header with the pandas read of 18.4 step 1, run over the 106 test files that mention fit, snapshots or presets: 3,154 passed): 309 calls reach the exact fit from `decoy fit` or directly. 263 of them would be refused as undeclared, 36 declare every column today, and 10 are unreadable files that fail today and keep failing the same way. No test header has an empty or repeated name. The 263 come from 55 call sites in 19 test files, 103 test functions (179 test ids) and 37 different fixture headers of one to five columns (calls by column count: 16, 88, 137, 14, 8). The files are 15 e2e files (`first_user/test_fit_rows.py` 137 calls through one helper at 3 sites, `first_user/test_items_privacy.py` 23, `first_user/test_fit_preserve_declared_date.py` 21, `first_user/test_items_generate.py` 13, `first_user/test_items_fit_joint_cap.py` 12, `test_fit_command.py` 9, `first_user/test_fit_declared_types.py` 9, `first_user/test_fit_fanout.py` 8, and seven more), the frozen `--json` shape run (`tests/e2e/release_freeze/write_shapes.py`, 2 calls) and 3 unit files (9 direct calls). 21 more calls come from the `init` scaffold (4 files) and need no declaration; 6 lines in 3 of those files name `decoy.cli.gen._scaffold.fit_exact_snapshot`. Documentation: 5 commands in the guide, 8 examples in the command epilog, 4 places that send a user to a bare fit (the DP refusal hint at `src/decoy/cli/fit/_command.py:67` with its copies in guide `04` line 50 and `06` line 13, and `src/decoy/cli/topics/_catalog.py:405`), the `fit/__init__.py:8` docstring, 6 commands in 4 rows of `docs/qa/cli-v1-checklist.md` (GEN-01, 02, 03, 06), 3 one-line synopses (`README.md:134`, `src/decoy/__main__.py:95` and `:615`) and one sentence in `src/decoy/cli/gen/_topic.py:21`. Dated records under `docs/records/` and `docs/archive/` are history and stay as written.

### 18.4 Established solutions and design

Read on 2026-12-24 (WebFetch of each page), in addition to section 3:

| Source | What it does with a column nobody typed | What S4 takes |
|---|---|---|
| Polars `read_csv` ([page](https://docs.polars.io/api/python/stable/reference/api/polars.read_csv.html)) | `infer_schema`: "When `False`, the schema is not inferred and will be `pl.String` if not specified in `schema` or `schema_overrides`." | Not followed: text by default would turn a forgotten number column into categories with no message |
| DuckDB `read_csv` ([page](https://duckdb.org/docs/2.0/data/csv/overview.html)) | `columns` gives names and types for the whole file: "Using this option disables auto detection of the schema." `all_varchar`: "Skip type detection and assume all columns are of type `VARCHAR`." | The whole-schema form: every column has a declared type |
| PostgreSQL `COPY` ([page](https://www.postgresql.org/docs/current/sql-copy.html)) | Values must be "acceptable to the input function, of each attribute's data type", and "`COPY FROM` will raise an error if any line of the input file contains more or fewer columns than are expected." | Followed: the types come from a declaration made before the load, and a mismatch between file and declaration is an error, not a repair |
| BigQuery CSV load ([page](https://docs.cloud.google.com/bigquery/docs/loading-data-cloud-storage-csv)) | "Supply the schema inline, in a schema definition file, or use schema auto-detect." Detection is an explicit switch | Detection is opt-in and separate; here it lives in `init`, a setup command |
| In the codebase | DP mode: header first, count the undeclared columns, refuse before a data row (18.3). `read_csv_frame(dtype=...)` in `cli/_sources.py`: one reader, and a caller that keeps inference passes a literal `dtype=None` that the sentry counts | The refusal and its place in the flow; the reader shape |

**Design followed.** A declared schema is required before the load (PostgreSQL, DuckDB `columns`); the check is DP mode's own. **Custom code:** the header check (about 45 lines). No parser, no registry.

**Flow in `fit_exact_snapshot`** (the DP branch of the command is not touched):
1. Read the header record as text (`header=None, nrows=1, dtype=str, na_filter=False`), inside `strict_csv()`. It is the first record the full read would use: blank and whitespace-only lines above it are skipped by both. An unreadable or empty file gives the existing "could not read".
2. Check, in this order, and stop at the first failure: names empty or repeated (`fit_header_invalid`; `invalid_names` is the number of header cells that are empty or whitespace-only, plus the number of filled cells equal to an earlier cell, so `,,` counts 3, `a,a,,b` counts 2 and `a,b,` counts 1); a declared column not in the header (the existing `fit_declared_column_missing`, now before any data row); a `--parse-dates` column not in the header (the existing fixed text, now reachable, with the new code `fit_parse_dates_column_missing`); undeclared columns (`fit_columns_undeclared`). A typed name that is misspelled produces both a missing and an undeclared column, and the missing one is the useful message.
3. Count and sample passes, as today.
4. The code scan runs on the `--text` columns (every other column is skipped, as today).
5. The typed parse passes `dtype` as a full map: every declared column as text. The map is passed as built, never `or None`: when every column is in `--parse-dates` it is an empty map. `--parse-dates` columns go to `parse_dates=`. The frame's column list must equal the header of step 1, else `fit_source_changed` (a file replaced between reads).
6. `apply_declared`, then the snapshot, as today.
7. For each `--parse-dates` column the snapshot's `kind` must be `datetime` or `empty`; otherwise `fit_parse_dates_not_dates`. The engine's own verdict is read, so the CLI adds no date test of its own. The command writes the file only after the function returns, so a refusal here writes nothing.

**What moves for `init`** (ticket S4-P, then two lines in S4-R). `fit_exact_snapshot` is cut into three private steps that both callers use: the sample (count and select passes), the code scan, and the snapshot call with its error mapping (Extract Function; no statement changes). `gen/_scaffold.py` gains `_sniffed_fit(csv, row_limit)`: sample, code scan over all columns, the typed parse, snapshot. `scaffold_generate` calls `_sniffed_fit` in place of `fit_exact_snapshot`. In S4-P the reader and the baseline are untouched: `read_fit_csv` still forwards its keywords and its entry still stands for both callers.

In S4-R `read_fit_csv` gains a required `dtype` keyword and passes it on, and the parse in `_sniffed_fit` takes this pinned shape, an `if` with two calls:

```python
if codes:
    frame = read_fit_csv(target, dtype={c: str for c in codes}, index_col=False)
else:
    frame = read_fit_csv(target, dtype=None, index_col=False)
```

Both calls let pandas type the columns that are not codes. The scanner counts the second (the literal `None`), once, under the key of the function; that key is the record that `_sniffed_fit` guesses. The first call is not seen by the scanner. Folding the two into `dtype=codes or None` leaves no literal, the entry goes stale and the sentry fails, so the shape cannot drift silently.

**What the sentry does and does not guard.** It fails on a new untyped `read_csv`, on a literal `dtype=None` in a function without an entry, and on a stale entry. It accepts any other `dtype=` value. So it does not prove that the fit's map covers every column; UD-9's read spy does that. And it does not see the scaffold's first call; the caller pin of the reader and UD-8 hold the scaffold in place.

**Choke points.** (a) One CSV read on the fit path: `read_fit_csv`; guard `tests/sentry/test_csv_read_choke_point.py`, whose caller pin is rewritten to the new exact set of functions (the pandas site count stays 1). Mutation: a direct `pd.read_csv` in `_scaffold.py`. (b) No untyped read in `decoy fit`: enforced by the required `dtype` keyword and the full map; the guard is UD-9 (the sentry catches only a literal `None` or a missing keyword). Mutation: leave one declared column out of the map. (c) Every refusal of the header is built in one function, `_header_error`; guard UD-1 to UD-4. Mutation: return `None` from it.

**Design notes.** No new module in S4-R; S4-P adds one for the help text (below). Principles: the header rule is one function with one caller; the two ways to type a sample (declared, sniffed) are two functions with one purpose each, not a switch argument. Where each fact lives: which columns are declared, `_header_error`; which calls may infer, the sentry baseline; the flags a user adds, the hint constant and the guide.

**Ticket S4-P: two refactor commits, behavior-preserving, each green before the next.** They are their own R1 ticket so that the breaking diff of S4-R holds only the rule. No reason was found to keep them inside S4-R: neither needs the rule, and neither moves a baseline.
- P1, Move Field: the epilog and the two DP refusal texts (about 95 lines) go from `fit/_command.py` to a new `fit/_help.py`; `_command.py` binds `FIT_EPILOG` from it. The 800 cap does not force this (698 lines today). The reason to change is the text: every flag slice edits it and S4 rewrites all eight exact-mode examples. Characterization: `decoy fit --help` is byte-equal before and after, `docs/cli-reference.md` is unchanged, `tests/unit/test_cli_surface.py` and `tests/unit/cli_split/test_fit_imports.py` pass unedited.
- P2, Extract Function: the three steps above and `_sniffed_fit`. Characterization: UD-8's recorded `init` bytes (recorded before P2); every existing fit and init test passes unedited except the 6 lines that name the scaffold's call, and FD-12's read spy sees the same calls and keywords for an undeclared fit. Inference is still on for `decoy fit` after P2, and the sentry baseline and the reader's caller pin are as before except that the pin gains `_sniffed_fit`.

Placement: `src/decoy/cli/fit/_help.py` sits in `src/decoy/cli/fit/` beside `_args.py` (CODEMAP row for the fit command package; 3 modules there, far from the 25 limit). New tests sit beside `tests/e2e/first_user/test_fit_declared_types.py` and in `tests/unit/test_fit_declared.py`.

### 18.5 Behavior

Outputs in the first five rows are from the scratch build; the `init` row is the design target, not a measurement. Every refusal exits before a snapshot file is created or replaced.

| Command line | S2 head | After S4-R |
|---|---|---|
| `decoy fit a.csv` (5 columns, none declared) | exit 0, types guessed | exit 1. `error: [fit_columns_undeclared] 5 source column(s) not declared.` and `hint: declare each with --integer, --decimal, --date or --text; name a date-and-time column in --parse-dates.` |
| the same with `--integer id --text zip --json` | exit 0 | exit 1. `{"command": "fit", "status": "error", "error": "3 source column(s) not declared.", "code": "fit_columns_undeclared", "hint": "...", "undeclared_count": 3, "column_count": 5}` |
| every column declared | exit 0 | exit 0, same bytes (promise 4) |
| header `a,a,,b` | exit 0, columns `a`, `a.1`, `Unnamed: 2`, `b` | exit 1. `the CSV header has 2 empty or repeated column name(s).` code `fit_header_invalid`, hint `give every column its own name in the header row.`, members `invalid_names`, `column_count` |
| header `a,b,` (trailing comma) | exit 0, third column `Unnamed: 2`, kind `empty` | exit 1, `fit_header_invalid`, `invalid_names` 1 |
| a blank or whitespace-only line above the header | skipped; the next record is the header | unchanged: skipped by the header read too |
| header-only file | exit 0, kinds `empty` | undeclared: exit 1 as row 1. Declared: exit 0, kinds `empty` |
| zero-byte file | exit 1, "could not read" | unchanged |
| a declared column the CSV lacks | exit 1, `fit_declared_column_missing`, after the file was read | the same output, before any data row |
| `--parse-dates nope` | exit 1, "could not read" | exit 1. `--parse-dates column(s) not in the CSV.` code `fit_parse_dates_column_missing` |
| `--parse-dates end`, cells ISO dates with one `9999-12-31`, no `--preserve-date` | exit 0, `end` is `categorical` | exit 1. `--parse-dates column 1 was not read as dates.` code `fit_parse_dates_not_dates`, hint `declare calendar dates with --date COLUMN[=FORMAT], or the column with --text.`, members `flag`, `position` |
| the same with `--include-values --preserve-date end=9999-12-31` | exit 0, `datetime` | unchanged |
| `--parse-dates` on a column of words, long whole numbers, mixed layouts, mixed offsets, ISO date-times with and without a fraction, or ISO dates mixed with date-times | exit 0, text | exit 1, `fit_parse_dates_not_dates` |
| `--parse-dates` on time-only cells (`10:05`) or four-digit years | exit 0, `datetime` | unchanged (18.8) |
| `--parse-dates` on a column with no filled cell | exit 0, `empty` | unchanged |
| a column named only in `--fanout` or `--joint` | exit 0 | exit 1, `fit_columns_undeclared` (it counts as undeclared) |
| `--rows N` | sample, then guess | the header checks run before the count pass; a declared sampled fit is unchanged |
| `--epsilon ...` | DP mode | unchanged, including `dp_columns_omitted` |
| `decoy init a.csv --preset generate` | snapshot and config | same bytes |
| a true or false column | kind `categorical`, dtype `bool`, labels `True`, `False`, both stored whatever their counts | declared `--text`: kind `categorical`, dtype `object`, labels as written; a label held by fewer than 10 rows is folded into `other_count` and never generated |
| an all-digit column with a leading zero | text, by the code guess | `--text`: text, codes kept. `--integer`: numbers, zeros dropped. The user chooses |

All new refusals are exit 1 (`EXIT_INPUT`), as `dp_columns_omitted` is. Human mode prints the sentence, the code and the hint; `--json` adds the members. No sentence holds a digit other than its count or position.

### 18.6 Failure modes

| Failure | What happens |
|---|---|
| A header cell reaches a message (a file with no header row makes its first record the header) | Cannot in S4-R: the refusals are constants plus a count. UD-3 plants marker names and cells and searches every stream |
| The refusal fires after rows were read, or after an old snapshot was replaced | The check runs on the header record only, before the count pass; the command writes only after the fit returns. UD-1 and UD-2 |
| A column is still typed from cells | The typed parse has no column without a `dtype` or a `parse_dates` entry. UD-9 spies every read and is the guard; the sentry adds only that a read without the keyword, or with a literal `None`, fails |
| The header read and the full read disagree on which record is the header | Same reader, same options that pick the record; step 5 compares the two lists and UD-4 includes files with blank and whitespace-only lines above the header |
| The file changes between the header read and the parse | `fit_source_changed`, by comparing the two column lists. UD-11 |
| pandas renames a column, so a declared name no longer matches | Cannot: repeated and empty names are refused in step 2, and the lists are compared in step 5 |
| `init` output moves with the refactor | UD-8 compares both files with bytes recorded before P2; it lands in S4-P |
| A declared fit moves with the refactor or the rule | UD-12 compares snapshot, stdout and exit code with a recording made on the S2 head |
| A user's existing script stops with exit 1 | Intended, and the stated break (18.10). The message carries the count and the flags |
| The `--parse-dates` check refuses a fit that pandas read as dates | It reads the engine's `kind`, which is `datetime` for every dtype the date parse produces, and `empty` for a column with no filled cell. UD-6 covers zoned, naive, date-only and empty columns |

### 18.7 Acceptance tests (S4-R)

Written first and run red (UD-8 and UD-12 are recorded and green before S4-P, and must stay green). New file `tests/e2e/first_user/test_fit_undeclared.py`; unit cases in `tests/unit/test_fit_declared.py`.

| Id | Test | Asserts | Mutation that turns it red |
|---|---|---|---|
| UD-1 | `test_undeclared_columns_are_refused_with_a_count` (parametrized: none declared; some declared; a column named only in `--fanout`; a header-only file; with `--rows 50`; default, `--json`, `--verbose`) | exit 1, code, `undeclared_count`, `column_count`, the hint names the four flags and `--parse-dates`; no snapshot file; an existing snapshot file is byte-unchanged | make `_header_error` return `None` |
| UD-2 | `test_refusal_reads_only_the_header` (unit, read spy) | parametrized over the three header-time refusals (undeclared; a declared column the CSV lacks; a `--parse-dates` column the CSV lacks): one `read_fit_csv` call, with `nrows=1`; a file whose second record is over-wide is still refused with the header code, not as unreadable | run the check after the typed parse; leave `_declared_missing_error` after the parse |
| UD-3 | `test_no_name_or_cell_in_the_refusals` (parametrized over the four new codes and the three output modes) | marker header names, marker cells and the typed column operands appear in no stream; `error` holds no digit but its count or position; the raised `FitSourceError` has `__cause__ is None and __context__ is None` | format a header name into the sentence |
| UD-4 | `test_header_names_must_be_filled_and_distinct` (`a,a,,b` counts 2; `,,` counts 3; `a,b,` counts 1; a whitespace-only name between commas counts 1; accepted with exit 0: `A` beside `a`, and a declared file with blank or whitespace-only lines above its header) | exit 1, `fit_header_invalid`, `invalid_names` as stated, `column_count` right; the accepted cases keep their real column names | count only the empty names; count a repeated empty cell twice |
| UD-5 | `test_declared_fit_equals_the_setup_read` (integer, two-digit decimal, text and ISO date columns, with and without missing cells, whole file and sampled) | the declared snapshot equals the one `_sniffed_fit` gives for the same file (with the date column compared against a `--parse-dates` run); this takes over the "today's run" side of FD-1 and FD-2 | give the scaffold's sample a different seed |
| UD-6 | `test_parse_dates_column_is_dates_or_refused` (refused: a far date without `--preserve-date`, mixed offsets, words, whole numbers; accepted: ISO dates, naive and zoned timestamps, a column with no filled cell, a header-only file, a far date with `--preserve-date`) | exit 1 with `fit_parse_dates_not_dates` and the right `position`, or exit 0 with kind `datetime` or `empty`; no snapshot on refusal | accept kind `categorical` |
| UD-7 | `test_missing_parse_dates_column_is_named_by_flag` | exit 1, `fit_parse_dates_column_missing`, not the "could not read" text | drop the check |
| UD-8 | `test_generate_scaffold_bytes_are_unchanged` (a file with whole numbers, decimals, a zero-padded code, a true or false column, ISO dates and blanks; a second file over the row limit) | snapshot and config bytes equal two fixtures recorded on the S2 head under `tests/fixtures/fit_setup_read/` | read every column as text in `_sniffed_fit` |
| UD-9 | `test_declared_fit_never_reads_untyped` (unit, read spy over a full `decoy fit`; two fixtures: mixed flags, and every column in `--parse-dates`) | every call has `dtype=str` or a `dict` that, with `parse_dates`, covers the header; `dtype` is never `None` (the second fixture passes an empty map) | leave one declared column out of the map (first fixture); `dtype=... or None` (second fixture) |
| UD-10 | existing `tests/e2e/test_fit_command.py::TestFitDp*`, `tests/e2e/flag_rules/` | DP mode and the flag table are unchanged, with no edit to those tests | route DP through the header check |
| UD-12 | `test_declared_fit_bytes_are_unchanged` (one fixture file: integer, two-digit decimal, text, a zero-padded `--text` code, a `--date` column with a far date under `--preserve-date` and `--include-values`, a `--parse-dates` timestamp column, blanks; run whole and with `--rows 200`; default and `--json`) | snapshot bytes, stdout, stderr and exit code equal the files recorded on the S2 head under `tests/fixtures/fit_declared_bytes/`; recorded and green before S4-P | skip `apply_declared` for the `--decimal` column; drop `index_col=False` from the typed parse |
| UD-13 | `test_the_setup_read_keeps_its_counted_shape` (unit, AST of `_sniffed_fit`) and `test_runtime_inference_matches_the_baseline` | `_sniffed_fit` holds exactly two `read_fit_csv` calls, one with a literal `dtype=None`; the baseline holds the scaffold key and not the fit key | fold the two calls into `dtype=codes or None` |
| UD-11 | `test_header_changed_before_the_parse` (unit, the reader swapped after the first call) | exit 1, `fit_source_changed` | drop the list comparison |

**Existing tests that change outside S4-M**, each for a stated reason.
- In S4-P: the 6 lines that name the scaffold's call (3 files).
- In S4-R:
  - `test_no_declaration_is_todays_path` (FD-12) is replaced by UD-9: an undeclared fit no longer has a path.
  - The "today's run" side of FD-1 and FD-2 becomes UD-5 and UD-12.
  - `tests/unit/test_fit_code_scan_chunked.py::test_the_text_read_is_chunked` counts the text reads without `usecols` and expects one; the header read is a second, so its filter also excludes calls with `nrows`.
  - `test_default_fit_has_no_sentinel_block`: its far-date column moves from `--parse-dates` to `--date`.
  - The zero-padded code cases that rely on the guess declare `--text`, and the guess is asserted on the `init` scaffold instead.
  - `test_plain_fit_keeps_both_values_of_a_true_false_column`: its guarantee is withdrawn, not relabelled. With `--text`, one `True` in 31 rows is folded, so `{"False": 30, "True": 1}` cannot hold. The test is rewritten to state the new behavior (the rare label is in `other_count`; with `--include-values` both are kept), and the guarantee moves to the limits and the release note.
- Every other affected test changes in S4-M and only by gaining declarations. That includes the files with blank or whitespace-only lines above the header (`test_blank_lines_do_not_shift_the_sampled_records`): they are ordinary three-column fits.

### 18.8 Limits (stated in the guide, each with its remedy)

- **A `--parse-dates` column.** Declared means: the user states the column holds dates or dates with times, and the fit refuses to store it as anything else. Still read from the cells: the layout (field order such as month-first or day-first, separators, fraction length, zone spelling). Remedy today for calendar dates: `--date COLUMN=FORMAT`. For date-and-time columns the limit stands until `--timestamp` (S3-C); `--parse-dates` then gets a note on stderr and is retired by its own decision. What the layout guess does on common shapes, each stated in the guide:
  - Accepted though not a full date: time-only cells (`10:30`) are read as that time on the day the fit runs, so the snapshot differs from day to day; year-like cells (`2026`, `Jan 2026`, `2026Q1`, a four-digit whole number) are read as dates. Declare such a column `--text` or `--integer` unless that reading is wanted.
  - Refused, with `--text` the only path until `--timestamp`: ISO date-times where some rows carry a fraction of a second and some do not; ISO dates mixed with date-times; offsets that differ between rows, as across a clock change; a far date without `--preserve-date`.
- **Missing cells.** A blank and the tokens `NA`, `N/A`, `NULL`, `nan` and the rest of the pandas default list are missing in every column, `--text` included. A column whose real values include such a token (a country code `NA`) loses them. No remedy in S4; a declared token list would be an added flag.
- **True or false columns** are text. The earlier guarantee that both values are always kept is withdrawn: a value held by fewer than 10 rows is folded into the other count and is never generated. Remedy: `--include-values`, which stores real values and marks the file as holding them. The owner accepted this consequence; no flag is added.
- **Wide files.** One flag per column. A 60-column file is a 60-flag command and belongs in a script.
- **Header.** The first record is the header; blank and whitespace-only lines above it are skipped. Names are matched exactly: no trimming, no case folding. Empty and repeated names are refused, which includes a header that ends in a comma (`a,b,`): remove the trailing comma or name the column.
- **`init`.** `decoy init <csv> --preset generate` still takes types from the cells. It is a setup command and its files are the user's to review before a run.
- **A column that mixes numbers and text** is `--text`, and its cells are kept as written (`1.50`), where the guess could store a number's cell as `1.5` in a large file.
- **Sampling.** Under `--rows`, a bad cell or a non-date outside the sample is not seen, as for every fit check.

### 18.9 Ticket S4-N: column names in fit messages

N3 not built: the undeclared refusal stays count-only (decided 2026-12-24).

Kept out of S4-R for three reasons: it changes the operand record in `src/decoy/__main__.py`, which guards a different failure (an echoed operand); it is additive (context members, and message text is not a frozen surface), so it is not tied to the freeze; and the refusal must not wait for it.

- **N1, operand parts.** One table in `decoy.cli.usage`, beside `date_flag_column` and `preserve_date_column`, keyed by command and option, maps each repeatable `fit` option to the function that returns the column parts of its operand (`--decimal`, `--date`, `--preserve-date`: text before the last `=`; `--dp-number`: text before the first `:`; `--joint`: both names; the rest: the operand). `_record_operands` records the parts with the whole operand. The table holds `fit` rows only: `--joint` on `decoy report fidelity` and every other command keep today's whole-operand record. Blast radius today: none found. No fit message passes a column through a name slot, and the success and warning lines print header names without the operand comparison, so no current output changes; the effect is on the messages N2 and N3 add. Guard `test_every_repeatable_fit_option_records_its_column`: walks the live command for every repeatable text option and fails on one without a row or whose sample column is not matched. Mutation: delete the `--decimal` row.
- **N2, verified names.** One function, `header_name(header, name)`, returns `operands.owned(cell)` for the header cell equal to `name`, else nothing. It is the only `owned` call under `src/decoy/cli/fit/` and `src/decoy/cli/gen/` for a column (guard: an AST count in the unit file; mutation: wrap a declared operand directly). `fit_declared_cell_invalid` and `fit_parse_dates_not_dates` gain a `column` member and the sentence reads `--decimal column 2 (amount) has cells ...`. `fit_declared_column_missing` and `fit_declared_duplicate_column` never show a name: the first is not in the header, the second is decided before the file is read.
- **N3, the undeclared refusal** gains `undeclared`, the list of undeclared header names, and the hint names the first five. A name that is not a bare word shows as `<withheld>`; the count is always right.
- **Limit, stated in the guide.** The names of undeclared columns come from the header record alone. For a file with no header row, the bare words of its first record are shown as names in the refusal and in its `--json` object. The success line and the snapshot keys show them today; a refusal does not, and DP mode counts for this reason. The display rule stops control characters, line breaks, flag-like and long cells, but a first-record cell that is itself a bare word (a short key or code) is shown. The owner has to accept this before S4-N is built; the fallback is to keep the undeclared refusal count-only and name only declared columns.
- **Tests.** `tests/e2e/first_user/test_fit_message_names.py`: NM-1 a verified name is shown and equals the header cell (mutation: show the operand); NM-2 `--integer amount` and `--decimal amount=10,2` give the same output for a missing column, and neither shows the word (mutation: delete a table row); NM-3 a name with a space, a URL or 65 characters is `<withheld>` while the count stays (mutation: bypass the display rule); NM-4 marker cells of data rows appear in no stream (mutation: read names from the frame's first row); NM-5 each operand plus `"\n"` (recurring defect 1); NM-6 `test_first_record_of_a_headerless_file`: a file with no header row whose first record holds a bare word, a number, an email address, a word with a space and a 65-character word: only the bare word appears in any stream, the others are `<withheld>`, the count is 5, and no cell of a later row appears (mutation: mark every header cell owned and skip the display rule); NM-7 `decoy report fidelity --joint a,b` records and prints as before (mutation: key the table by option only).

### 18.10 Slices, tickets, size, docs

| Ticket | What | Repo | Risk | Playbook | Contract class | Blocked by |
|---|---|---|---|---|---|---|
| S4-M | Every test and documented command that reaches the exact fit declares every column. No `src/` change. Inference still runs, so the suite is green before and after | cli | R1 | refactor (tests and docs) | none: nothing user-visible moves | S1 and S2 merged |
| S4-P | P1 and P2 of 18.4, with UD-8 and UD-12 recorded first. No behavior change, no baseline change | cli | R1 | refactor | none | S1 and S2 merged |
| S4-R | The rule and its four refusals, the reader's `dtype` keyword, the baseline, the changed tests of 18.7, docs and changelog | cli | R2 | feature | before 1.0 freeze (breaking) | S4-M and S4-P |
| S4-N | Operand parts and verified names (18.9) | cli | R2 | feature | 1.x minor (additive) | S4-R |

**Why this cut.** The cost of the rule is the migration (55 call sites), not the rule (about 45 lines). Migrating first, while declared and guessed fits both work, keeps S4-M mechanical and provable by an unchanged green suite, and keeps S4-R a small diff in which every changed test has a reason listed above. One step that both adds the refusal and edits 19 test files would hide the few real expectation changes among the mechanical ones. The same holds for the refactor: with S4-P apart, the R2 diff is the header check, the full map, two scaffold lines, one baseline key and the tests of 18.7.

**How S4-M stays reviewable.** One constant per fixture, beside its builder, holding that fixture's flags (37 headers, at most five columns each); the file's existing `_fit` helper appends it. No shared helper that derives types from the cells: it would rebuild the guess inside the tests and hide what a user now has to type. A site whose assertions do not hold with declarations on the S2 head is left for S4-R and listed in the hand-back; the known ones are in 18.7, and one more is expected: a fixture of 16-digit floats in `first_user/test_items_fit_joint_cap.py`, where a declared decimal gives a different quantile grid and joint, so its fixture or its expectation changes with a stated reason. A green suite shows nothing broke, not that every call is declared: S4-M ends by rerunning the recording hook, and its hand-back gives the count of calls still undeclared, each with its reason.

**Size.** S4-M: about 200 changed test lines in 19 files, about 20 doc lines (guide commands, 4 checklist rows, `write_shapes.py`); stop and explain past 350. S4-P: `fit/_help.py` new, about 100 (moved); `fit/_command.py` 698 to about 605; `gen/_fit.py` 489 to about 500; `gen/_scaffold.py` 360 to about 385; UD-8 and UD-12 with their recorded files, about 120 test lines; stop and explain past 300 hand-written lines. S4-R: `gen/_fit.py` to about 550; about 70 new source lines, 300 test lines, 110 doc lines. Public names added: codes `fit_columns_undeclared`, `fit_header_invalid`, `fit_parse_dates_not_dates`, `fit_parse_dates_column_missing`; error members `undeclared_count`, `column_count`, `invalid_names`. No flag. Stop and explain past 800 hand-written lines. S4-N: about 90 source lines and 170 test lines; stop past 400.

**Baselines and pins that move.** In S4-P: `FIT_READER_CALLERS` in `tests/sentry/test_csv_read_choke_point.py` gains `("cli/gen/_scaffold.py", "_sniffed_fit")` and the names of the extracted steps. In S4-R, at the rule commit: `runtime-inference.json` loses the fit entry and gains `decoy/cli/gen/_scaffold.py::_sniffed_fit::dtype=None`, 7 entries before and after. The added key takes an `approved_growth` row that cites the owner's decision that `decoy init --preset generate` keeps its setup-time read at 1.0, with that decision's date. The 2026-12-22 program rule is not the basis: it allows a suggestion that is marked for review, and the scaffold's snapshot carries no such mark. `csv-read-allow.json`, `pandas-imports.json`, `module-size.json`: unchanged.

**Docs (S4-R).** `CHANGELOG.md`, under Changed, marked **Breaking**. `docs/guides/shape-and-privacy/03-fit-and-generate.md`: the "Declare column types" part becomes the rule, with a table for choosing a flag and the limits of 18.8. `06-troubleshooting.md`: one entry per new code; the `fit_header_invalid` entry names the trailing-comma header (`a,b,`) and its fix; the `fit_parse_dates_not_dates` entry lists the refused shapes of 18.8. The true or false statements that stop being true: `03-fit-and-generate.md:179` and `:422`, and `docs/guides/shape-and-privacy/README.md:68` ("a true/false column is kept as it is") are rewritten to the limit of 18.8. Text that sends a user to a bare fit gains "with a type flag for each column": the DP refusal hint (`src/decoy/cli/fit/_command.py:67`) and its copies in guide `04` line 50 and `06` line 13, and `src/decoy/cli/topics/_catalog.py:405`. The `src/decoy/cli/fit/__init__.py:8` docstring shows a declared command. `CODEMAP.md`: the fit package row names `_help.py` (in S4-P). `docs/cli-reference.md`, regenerated (help text only). `docs/release/frozen-surfaces.md`: a short section in the form of "Table identity admission". `docs/qa/cli-v1-checklist.md`: a GEN row for the bare-fit refusal. `README.md:134`, the root help synopsis and the `_topic.py` sentence say "with a type flag for each column". Roadmap: NO-INFER-FIT gets a 1.0 row in `docs/roadmap/groups/generate.md` for E0, S1, S2, S4-M, S4-P and S4-R, the Later row keeps S3 and S4-N, `docs/roadmap/no-guessing.md` row 12 takes the wording given at the top of this section, and the counts in `docs/ROADMAP.md` follow; the shipped log entry; this plan's status line.

**Frozen surfaces.** Command and flag set: no flag added or removed; help text changes. `--json` success shape: unchanged; its fixture run in `write_shapes.py` gains declarations, and the regenerated `json-shapes.json` must show no difference. `--json` error object: three per-command members, which `decoy-error-v1` allows. Exit codes: no new integer. Snapshot format, YAML schema, engine reason registry: untouched. After 1.0, undoing the rule would be additive (a refusal becomes a success); adding it after 1.0 would be 2.0. That is why it lands now.

**Release notes and migration line.** The notes must say, in these terms: "`decoy fit` no longer guesses column types. A command that ran before now stops with exit 1 and `fit_columns_undeclared` until every column of the CSV has one flag: `--integer COL` for whole numbers, `--decimal COL=PRECISION,SCALE` for decimals, `--date COL[=FORMAT]` for calendar dates, `--parse-dates COL` for dates with times, `--text COL` for everything else (codes, categories, true or false, free text). Snapshots written by earlier versions still load. A declared fit can differ from the earlier guessed one: a declared number refuses `1e3`, `.5`, a space or a word where the guess silently changed the column's type; a zero-padded column is what you declare it to be; a true or false column is text: it keeps its labels as written, and a value held by fewer than 10 rows is no longer kept or generated (before, both values were always kept); a column that mixes numbers and text keeps its cells as written under `--text` (`1.50`), where the guess could store `1.5`; a `--parse-dates` column that is not read as dates is refused instead of becoming text, which includes date-times with mixed fraction lengths or mixed offsets; a header with empty or repeated names, or one that ends in a comma, is refused. `decoy init <csv> --preset generate` is unchanged."

**Recurring defect classes touched.** 3 (every new error is raised after the `except` block closes; UD-3); 5 (no scanner change; the plan relies on the literal `dtype=None` shape the scanner already counts); 9 (mutations rerun on the final head); 10 (the reader's caller pin lists exact file and function pairs); 10 again for the setup read (UD-13 pins the two-call shape); 11 (no count rises: one baseline key replaces another, with its approval row, and each moved pin is listed in the hand-back). Class 1 applies to S4-N (NM-5).

```text
Test scope S4-M
  Tiers:      T0, T1
  Named:      the 19 files of 18.3; tests/e2e/release_freeze
  Guards:     tests/sentry (all)
  Mutations:  none (no source change); the recording hook rerun at the end
Test scope S4-P
  Tiers:      T0, T1
  Named:      UD-8, UD-12 (recorded before P1); decoy fit --help bytes; tests/unit/test_cli_surface.py tests/unit/cli_split
  Plus:       tests/e2e/test_fit_command.py tests/e2e/first_user tests/e2e/init_scan tests/e2e/project_layout tests/unit/test_fit_declared.py
  Guards:     tests/sentry (all)
  Mutations:  the two of UD-8 and UD-12, on the final head
Test scope S4-R
  Tiers:      T0, T1, T3 at the gate: frozen surface, sentry baseline
  Named:      tests/e2e/first_user/test_fit_undeclared.py, tests/unit/test_fit_declared.py, tests/unit/test_fit_code_scan_chunked.py
  Plus:       tests/e2e/test_fit_command.py tests/e2e/first_user tests/e2e/flag_rules tests/e2e/init_scan tests/e2e/project_layout tests/e2e/f31_sinks tests/e2e/release_freeze tests/unit/test_cli_surface.py
  Guards:     tests/sentry (all); scripts/dev/ratchet_check.py
  Mutations:  every one in the table of 18.7, on the final head
Test scope S4-N
  Tiers:      T0, T1, T3 at the gate
  Named:      tests/e2e/first_user/test_fit_message_names.py
  Plus:       tests/e2e/f31_sinks tests/unit/safe_messages tests/e2e/first_user
  Guards:     tests/sentry (all)
  Mutations:  the seven of 18.9, on the final head
```

### 18.11 Not verified

- The whole suite was not run under the recording hook (17,844 tests). The counts come from the 106 files a text search selected; a partial run of the full suite (about 5 percent) found no caller outside them.
- The fixtures were not re-run with declarations for this section. That each of the 37 headers has a declaration under which its test's assertions hold is S4-M's work to show; the exceptions known so far are listed in 18.7 and 18.10.
- The ratchet check was not run on the changed baseline. That an `approved_growth` row admits the new key, and that the row's wording is accepted, is checked by the builder first.
- The scaffold side was not built: `decoy init` byte parity after P2, the claim that P2 alone moves no baseline entry, and the pinned two-call shape giving exactly one key with count 1 rest on the scanner's rules and a stub. UD-8 and UD-13 decide.
- UD-12's fixture was not recorded. That `--rows` and `--preserve-date` on a `--date` column give stable bytes across two runs on the S2 head is assumed from the existing sampled-fit tests.
- The `--parse-dates` shapes of 18.8 were measured on 40-row columns for time-only cells, four-digit years, mixed fractions and mixed date and date-time. `Jan 2026`, `2026Q1` and mixed offsets are taken from the plan review and from 17.4, not re-run here.
- The mixed number-and-text difference (`1.50` against `1.5` in a large file) is taken from the plan review, not re-run here.
- That no fit message uses a name slot today (the S4-N blast radius) was checked by search, not by a test.
- Whether E0's engine release and the CLI repin can land before the freeze is a scheduling fact outside this plan.
