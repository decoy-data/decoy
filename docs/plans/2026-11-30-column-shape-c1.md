# COLUMN-SHAPE-RULE C1a: the CLI compiles with real source facts

Status: plan (revision 2, 2026-11-30: Codex round 1 NO-GO and Dennis round 1 GO-with-notes remediated; see section 12)

Row: COLUMN-SHAPE-RULE (`docs/roadmap/groups/mask.md:19`), CLI half. Engine rule: `E:docs/plans/2026-11-21-column-shape-rule.md`, sections 3.1 to 3.5, as released in engine v0.28.5 (the pinned version, `pyproject.toml:157`).
Base: `origin/main` at `cd358639`. CLI line numbers are from that commit. Engine line numbers are from tag v0.28.5 (`c786122f`) unless marked "engine main" (`18016e804`).
Risk: R2 (compatibility: a refusal is removed on public commands, and the static gate starts to open Parquet footers). Gate: Codex, then Dennis.
Rules consulted: `README.md` (routing), `00-universal.md`, `risk-and-exceptions.md`, `development-loop.md` (PLAN), `cross-cutting-concerns.md` (choke point and guard), `testing.md` (Test depth), `architecture.md` (layout), `proportionality.md`, `workspace-and-vcs.md` (commit messages), TEST-RUNBOOK (`obsidian-vault/10_Projects/decoy/TEST-RUNBOOK.md`).

## 0. Name of this slice

The engine plan defines the row's C1 as "repin to the release with E0 to E5; CLI docs and templates (section 11); error table; the engine-checking docs test" (engine plan, slice table row C1 and test section "C1"). The repin to v0.28.5 has already merged. That C1 does not wire source facts into CLI compiles. This plan splits C1:

| Slice | Content |
|---|---|
| C1a (this plan) | One CLI builder of source facts. Every CLI compile uses it. A sentry. |
| C1b | The rest of the row's C1: docs, templates, error table, `tests/unit/lang/test_docs_engine.py`. Unchanged from the engine plan. |
| C1c | DuckDB `--duckdb-source` tables get typed facts at the pre-acquire probe (section 9). |
| E6 (engine) | `run_mask_chunked` accepts the caller's `sources=`: the other tables of the config, and the masked table's own schema when the input has no chunk (section 8). |
| C1d | Repin to the engine release with E6. The chunked factory passes the same facts. Turns AT-9 and the chunked half of AT-12 green. |

C2 and C3 keep their meaning from the engine plan.

## 1. The break (confirmed)

`decoy run` and `decoy validate` refuse `bucketize` on a float64 Parquet column with `column_shape_required` ("bucketize reads numbers from text"). Under the engine rule (section 3.2) a float column needs no declaration. The cause: every CLI compile passes `sources=NO_SOURCES`. With no profile and no schema, `build_column_shapes` gives `unknown` (`E:src/decoy_engine/plan/checks/_column_shapes.py:102-110`). At compile, `unknown` gets the same rule as `text` (engine plan 3.1, last paragraph).

The path for `decoy run`: `prepare` calls `check_before_run` (`src/decoy/cli/run/_prepare.py:428`). That calls `run_gate_on_config`, then `run_static_gate` (`src/decoy/cli/gate/_layers.py:527-540`), then `_run_compile_layer` (`src/decoy/cli/gate/_layers.py:326`), which calls `compile_plan(..., sources=NO_SOURCES)` (`src/decoy/cli/gate/_layers.py:373-381`). `decoy validate` uses the same gate. The engine run would accept the pipeline, because its profile reads the Parquet schema. The CLI gate refuses it before the engine starts.

The CLI sites that pass `NO_SOURCES` on this base:

| Site | Command |
|---|---|
| `src/decoy/cli/gate/_layers.py:380` (import `:339`) | `decoy run` (plain, `--chunked`, `--rows`, the DuckDB probe), `decoy validate` |
| `src/decoy/cli/compile_explain.py:254` (import `:196`) | `decoy validate compile` |
| `src/decoy/cli/demo.py:252` (import `:227`) | `decoy demo` (V2 mask) |

The row text (`mask.md:19`) and the brief name `validate.py:529`. That reference is stale: `validate.py` has no `NO_SOURCES` on this base, because `validate` now goes through the gate (`_layers.py`).

Reproduced on the devbox on 2026-11-30 with engine v0.28.5 and this base. Only CLI commands were run, no test suite. The "probe" column wraps `compile_plan` so that the CLI's own calls get `build_source_facts(caller=<Parquet footer schemas>)` and the engine's internal calls are left alone.

| Case | Today | Probe (CLI compiles with Parquet facts) |
|---|---|---|
| `bucketize` on float64 Parquet, plain run | exit 1, `column_shape_required` | exit 0 |
| same, `--chunked` | exit 1, `column_shape_required` | exit 0 |
| `date_shift` on date32 Parquet, no `date_format` | exit 1, `date_shift` needs `date_format` | exit 0, output stays `date32[day]` |
| `bucketize` on CSV, no declaration | exit 1, `column_shape_required` | exit 1, `column_shape_required` (unchanged) |
| `validate` on each case above | same verdict as `run` | same verdict as `run` |
| two Parquet tables, `bucketize` on each, plain | exit 1 | exit 0 |
| same, `--chunked` | exit 1 | exit 1, `column_shape_required` from the engine's chunked compile (section 8) |
| `--duckdb-source` table, `bucketize` on DOUBLE | exit 1 at the pre-acquire probe | the naive probe crashed on the placeholder path (`compile failed (FileNotFoundError)`); section 3.1 rule 6 and `staged` prevent this |

## 2. Guarantee and behavior

After C1a:

1. The CLI has one function that builds `SourceFacts` for a pipeline: `pipeline_source_facts(config, base_dir, *, staged=())` in a new `src/decoy/cli/io/_source_facts.py`. It calls the engine's one builder, `build_source_facts(caller=...)` (`E:src/decoy_engine/contracts/column_shape.py:81-92`), with the Parquet footer schema of each local Parquet source.
2. `decoy run`, `decoy validate`, `decoy validate compile` and `decoy demo` all compile with that value. The four commands give the same verdict on the same config.
3. A local file source with `format: parquet` gets its schema from `parquet_schema` (`src/decoy/cli/_sources.py:566-570`), which reads the footer only (`schema_arrow`). No row group is read. C1a changes `parquet_schema` to open the file through a context manager (`with pq.ParquetFile(path) as pf: return pf.schema_arrow`), so the handle is closed on every path. Its other caller, `source_schema_and_chunks` (`src/decoy/cli/_sources.py:534-553`), gets the same fix at no extra cost.
4. CSV and fixed-width sources never get facts. They stay `text` through the config's format (`E:.../_column_shapes.py:100`, rule (c)). This is required, not a choice: `build_source_facts` marks every caller table resident, and a resident table's format becomes `table` (`E:.../column_shape.py:55-65`). A CSV table in the facts would lose its text rule and be classified by an inferred Arrow type.
5. Cloud sources (`s3`, `gcs`) get no facts. The offline gate never opens a remote source (`remote_source_names`, `src/decoy/cli/_sources.py:78`). They stay `unknown` and need a declaration, as today.
6. A Parquet source that is missing, is not a regular file, or has a footer that does not parse gets no facts. It stays `unknown`. The compile layer gives the same `column_shape_required` finding as today, and the preflight layer reports the same source-file failure as today. The builder never raises and never puts exception text in a finding. It catches `OSError`, `ValueError`, `RuntimeError` and `pyarrow.ArrowException`. pyarrow raises `ArrowInvalid` (a `ValueError`) for a bad magic number, `OSError` for I/O and some footer errors, and `RuntimeError` from a few metadata paths. Any other exception is a defect and propagates.
7. Tables named in `staged` get no facts. The DuckDB pre-acquire probe passes its flagged tables. `duckdb_probe_raw` (`src/decoy/cli/_sources.py:295-323`) writes the placeholder path `staged.parquet` for them. This keeps the r13 rule: no database or placeholder is opened before the static gate passes. After staging, `check_before_run` runs again on the staged Parquet files and gets their facts.
8. The static gate's contract changes from "opens no source file" to "reads no source row; it reads the footer of each local Parquet source". The docstrings of `run_static_gate` (`src/decoy/cli/gate/_layers.py:530-534`) and `check_static_before_acquire` (`src/decoy/cli/gate/_run.py:171-178`) change to match.

Unchanged: the config-only layer (`run_config_only_checks`) still runs with no facts. It defers `unknown`, so a CSV refusal still comes from the config layer before any file is opened. `decoy validate compile --profile` still loads the stored profile. A resident table's own schema outranks the profile (`E:.../_column_shapes.py:103-108`), so a stale stored profile cannot override the file's schema.

Non-goals (recorded follow-ups, not blockers): multi-table `--chunked` (E6, C1d); DuckDB typed facts (C1c); docs and templates (C1b); any change to the engine rule.

### 2.1 What DuckDB and database sources do

- DuckDB (`--duckdb-source TABLE=DB`, the only database input of the CLI, `src/decoy/cli/run/__init__.py:362-376`). Today the probe compiles the placeholder with no facts, so `bucketize` on a DOUBLE relation is refused before staging (confirmed on 2026-11-30). C1a keeps this: the placeholder is skipped and the probe refuses with the same code. The CLI can read a typed schema without rows: `SELECT * FROM rel LIMIT 0` through the read-only connection that `describe_relation` already opens (`src/decoy/cli/_duckdb_source.py:76-80`). On 2026-11-30 that gave `id: int64, balance: double, d: date32[day]` for a test relation. That read opens the database during the static gate, so C1c must settle the order against r13 (section 9).
- Database connectors (Postgres and similar). The CLI config has no database source kind. Preflight treats any non-file source as "not checked" (`src/decoy/cli/preflight.py:371-385`). Nothing to wire.

## 3. Design

### 3.1 The function

```python
def pipeline_source_facts(
    config: Mapping[str, Any], base_dir: Path, *, staged: Collection[str] = ()
) -> SourceFacts:
    """The value every CLI compile passes as `sources=`: the footer schema of each local
    Parquet source. CSV and fixed width stay text through their format; cloud, staged,
    missing and unreadable sources stay unknown. Reads no row."""
```

1. It reads `config.get("sources")`. When that is not a mapping it returns `build_source_facts(caller={})`, which equals `NO_SOURCES` (frozen dataclass equality).
2. An entry counts when it is a mapping, `(type or "file") == "file"`, `format == "parquet"`, `path` is a non-empty `str`, and the table is not in `staged`.
3. The path is resolved with `resolve_path(path, base_dir)` (`src/decoy/cli/_sources.py:31`), the resolver the run uses.
4. It imports `build_source_facts` and `SourceFacts` from `decoy_engine.contracts.column_shape`, the module the CLI already imports `NO_SOURCES` from.

### 3.2 Callers

| Caller | Change |
|---|---|
| `_run_compile_layer` (`_layers.py:326`) | gains `staged: Collection[str] = ()`; computes `run_config = split_subset_config(validated).run_config` once and passes `sources=pipeline_source_facts(run_config, config_dir, staged=staged)`, so the facts and the compile read the same `sources` block |
| `run_static_gate` (`_layers.py:527`), `check_static_before_acquire` (`gate/_run.py:171`) | pass `staged` through; default `()` |
| DuckDB probe in `prepare` (`run/_prepare.py:401`) | passes `staged=frozenset(f.table for f in _flags)` |
| `compile_explain.compile` (`compile_explain.py:248-255`) | `sources=pipeline_source_facts(run_config, config_path.parent)` |
| `demo._run_v2_mask` (`demo.py:248-253`) | `sources=pipeline_source_facts(config_dict, pipeline_yaml.parent)` |

### 3.3 Choke point and sentry

The rule "every CLI compile passes the pipeline's source facts" has three sites today and one choke point after C1a: `pipeline_source_facts`. `compile_plan` requires `sources=`, so a compile site cannot forget the keyword. It can only pass the wrong value. The guard bans every other way to make that value.

Sentry `tests/sentry/io_policy/test_source_facts_single_builder.py`: an AST scan of `src/decoy` (all of it, not only `src/decoy/cli`, so `api.py` is covered too). Outside `src/decoy/cli/io/_source_facts.py` it fails on:

- the name `NO_SOURCES` (import alias, `Name` or `Attribute`);
- a call to `SourceFacts(...)`, `build_source_facts`, `source_facts_of` or `table_source_facts`.

The allowlist is the shrink-only baseline `tests/sentry/baselines/source-facts-allow.json` (key `<file>::<name>`, each entry with a `reason`), registered in `scripts/dev/sentry_registry.toml` and read with `load_allowlist`. It starts empty. The file carries self-tests with seeded snippets (one per banned form, one clean file), as other sentries in `tests/sentry/` do. The mutation that must turn it red: M4 (restore `sources=NO_SOURCES` in `_run_compile_layer`).

### 3.4 Design notes

- Principles: one place per fact. The CLI rule "which sources give facts" is in one function. The engine's rule "how facts become shapes" stays in the engine. Change pain addressed: three call sites drifted to the same wrong constant.
- Pattern followed: the engine's own choke point, `build_source_facts` as the one builder of `SourceFacts` (engine plan 3.1, and its use in `E:src/decoy_engine/execution/physical/_snapshot.py:174`).
- No flag argument switches behavior. `staged` is data (a set of table names), not a mode.

### 3.5 Established solutions

Search run: the engine codebase (`build_source_facts`, `source_facts_of`, `table_source_facts`, `ParquetFileSource.schema` at `E:src/decoy_engine/profile/_readers.py:405`) and the CLI codebase (`parquet_schema`, `describe_relation`, `remote_source_names`). No external search was run. This slice adds no algorithm: it reads a Parquet footer through pyarrow's metadata API, the standard way to get a schema without data pages, and hands it to the engine's existing builder. No custom code replaces a library.

### 3.6 Class table

| Class | Risk here | Closing structure | Sentry or test | Mutation that must turn it red |
|---|---|---|---|---|
| 1 | Value-bearing output: a footer read error text reaching a finding | the builder drops the exception; findings come only from the engine's coded refusal | AT-7: no exception text in stdout or stderr for a corrupt footer | re-raise the `ArrowException` with its message |
| 2 | Cleanup on an exit path | `parquet_schema` opens the file in a `with` block, so the handle closes on success and on every exception; a refusal happens before any output is opened | AT-6 checks the gate leaves no open handle on the fixture files, including the corrupt-footer case of AT-7 | drop the `with` and keep the `ParquetFile` open |
| 3 | State and concurrency | N/A: one pure function per compile, no cache, no shared state; each gate call reads the footer again | N/A: nothing shared to test | N/A: no state to mutate |
| 4 | Route parity and silent fallback | one builder for all four commands; plain and chunked share the gate | AT-4 verdict table over validate, validate compile, run, run --chunked | M7: `compile_explain` keeps `NO_SOURCES` |
| 5 | Referential integrity | N/A: no key or FK value is read; facts are column types only | N/A: FK checks do not read `sources` | N/A: nothing to mutate |
| 6 | Untrusted producer: a corrupt or hostile Parquet footer | a footer that does not parse gives `unknown`, which fails closed (declaration required) | AT-7 corrupt footer keeps today's codes | M5: let the exception escape |
| 7 | Check then use (TOCTOU): the file changes between gate and run | the engine run profiles the file again and compiles with its own facts, so a changed type gets the engine's own coded refusal | AT-8 swaps the file after the gate and asserts the swap happened | make the run trust the gate's verdict without the engine compile (not reachable from the CLI; recorded) |
| 8 | Weak tests | ATs run the real CLI on real Parquet files with exact codes; no mock of `compile_plan`; AT-6 spies the pyarrow read API | AT-6 spies `ParquetFile.read`, `read_row_group`, `read_row_groups`, `iter_batches`, `pq.read_table` | M3: take the schema from a full table read |
| 9 | Refactor drift | three sites move to one call; the sentry stops a new `NO_SOURCES` | sentry self-tests | M4: restore `NO_SOURCES` in `_layers.py` |
| 10 | Frozen contract drift | `--json` envelope and exit codes unchanged; the removed refusal gets a CHANGELOG entry (pre-GA, no migration) | `tests/e2e/test_validate_gate.py` stays green; AT-4 checks exit codes | change the exit code of a compile refusal |

## 4. Failure modes

| Failure | Result |
|---|---|
| Parquet missing, a directory, or unreadable | no facts; today's compile and preflight findings, same codes, exit 1 |
| Parquet footer corrupt | no facts; today's findings; the run's reader then fails with its existing coded error |
| Column named in config but not in the file | `unknown` for that column (`E:.../_column_shapes.py:76-78`); same refusal as today |
| CSV with numbers | `text` by format; refused without a declaration, as today |
| Parquet string or dictionary-of-string column | `text` (`E:.../column_shape.py:182-186`); refused without a declaration, as today |
| Parquet decimal with more than 15 digits under `bucketize` | `decimal_wide`, refused `column_shape_mismatch`. Today: `column_shape_required`. The code changes; the user must still act, and the new code says why |
| Parquet integer column under `date_shift` | `column_shape_mismatch`. Today: `date_shift` asks for `date_format`. Same note |
| Multi-table `--chunked`, a shape-reading strategy on Parquet | still refused by the engine's chunked compile (section 8), exit 1, `column_shape_required`. AT-9 pins it until C1d |
| Zero-row Parquet under `--chunked` | still refused, exit 1, `column_shape_required` (section 8). AT-12 pins it until C1d. A plain run passes |
| DuckDB-flagged table | still refused at the probe, as today, until C1c |

## 5. Acceptance tests (red first)

New e2e tests go in `tests/e2e/config_explicit/test_column_shape_source_facts.py` (CODEMAP: declared-source checks go in `tests/e2e/config_explicit/`). Unit tests for the builder go in `tests/unit/cli_fmt/test_source_facts.py`. Each test writes its Parquet and CSV fixtures with pyarrow into `tmp_path`.

| ID | Test | Red on main? |
|---|---|---|
| AT-1 | `test_bucketize_on_float_parquet_runs`: `bucketize(width: 100, format: lower)` on a float64 Parquet column, no declaration. `decoy run --json` exits 0 and the output column holds the expected lower bounds | red (exit 1, `column_shape_required`) |
| AT-2 | `test_bucketize_on_float_parquet_runs_chunked`: AT-1 with `--chunked` and a chunk size smaller than the row count. This covers inputs with at least one row only; AT-12 covers zero rows | red |
| AT-3 | `test_date_shift_on_date32_parquet_needs_no_declaration`: `date_shift` with a namespace, no `logical_type`, no `date_format`; exit 0; output field type `date32[day]`; every shift inside the range. Plain and `--chunked` | red |
| AT-4 | `test_validate_and_run_agree`: one table of configs (float64 `bucketize`; date32 `date_shift`; int64 `bucketize`; string Parquet `bucketize`; decimal(20,2) `bucketize`; CSV `bucketize`; missing Parquet; float64 `bucketize` on a child table under a `subset:` block). For each, the exit code and first error code of `validate --json`, `validate compile --json`, `run --json` and `run --chunked --json` equal one expected row: pass, pass, pass, `column_shape_required`, `column_shape_mismatch`, `column_shape_required`, today's missing-source code, pass. The subset row runs `run --chunked` only if the CLI admits `subset:` with `--chunked`; today it refuses that pair (`_refuse_chunked_subset`, `src/decoy/cli/run/_prepare.py:347`), and the row expects that refusal code. The subset row proves the facts are built from the split `run_config` that the compile reads | red (first three rows, the decimal row and the subset row) |
| AT-5 | `test_csv_bucketize_without_declaration_is_refused`: CSV `bucketize`, no declaration, on all four commands: exit 1, `column_shape_required`. Unit `test_csv_and_fixed_width_get_no_facts`: no CSV or fixed-width table in `schemas` or `resident` | e2e green on main (guard); unit test new |
| AT-6 | `test_validate_reads_no_rows`: spies on `pyarrow.parquet.ParquetFile.read`, `.read_row_group`, `.read_row_groups`, `.iter_batches` and `pyarrow.parquet.read_table`; runs `decoy validate compile` and `run_static_gate` on a two-Parquet config. Zero row reads; `ParquetFile` opened once per Parquet source per gate call | red (no footer is opened on main) |
| AT-7 | `test_missing_or_corrupt_parquet_keeps_todays_codes`: missing path, a directory, a file of random bytes. `validate --json` gives the same `messages` codes and exit code as a golden recorded on main; no exception text in stdout or stderr | green on main (guard) |
| AT-8 | `test_file_changed_after_gate_is_refused_by_engine`: a monkeypatch wrapper around `check_before_run` calls the real function, sets `gate_returned = True` when it returns, rewrites the Parquet file with the same column as a string, and sets `swapped = True`. The test asserts `gate_returned` and `swapped` are both true, and then that the run exits 1 with the engine's coded refusal. On main the real gate raises `PreRunCheckError` on the float file, so `gate_returned` stays false and the test is red | red (gate refuses before the swap) |
| AT-9 | `test_multi_table_chunked_still_refused_until_c1d`: two Parquet tables with `bucketize`. Without `--chunked`: exit 0. With `--chunked`: exit 1, `column_shape_required` (pin; C1d flips it) | plain half red |
| AT-10 | `test_duckdb_probe_skips_the_placeholder`: a typed `staged.parquet` sits in the config folder; a `--duckdb-source` run of a `bucketize` table refuses at the probe with `column_shape_required` and opens no database (spy pattern from `tests/e2e/test_duckdb_source.py`) | green on main (guard) |
| AT-11 | the sentry and its self-tests | red (three sites on main) |
| AT-12 | `test_bucketize_on_zero_row_float_parquet`: a valid Parquet file with a float64 column and zero rows, `bucketize` with no declaration. Plain `run`: exit 0, an empty output with the delivered schema. `run --chunked`: in C1a it is pinned at exit 1, `column_shape_required` (the engine has no first batch, so its chunked compile has no type for the column; Codex reproduced this on v0.28.5). C1d flips the chunked half to exit 0 | plain half red on main, green in C1a; chunked half green in C1d |
| Unit | `test_source_facts.py`: relative path resolved against `base_dir`; `s3` and `gcs` skipped; `staged` skipped; non-mapping `sources` gives a value equal to `NO_SOURCES`; a Parquet table maps to its footer schema; a footer that raises each of `OSError`, `ValueError`, `RuntimeError`, `ArrowInvalid` (monkeypatched `parquet_schema`) gives no facts and no exception | new |
| Unit (demo) | `tests/unit/test_demo_source_facts.py::test_demo_compiles_with_source_facts`: spy on `compile_plan` inside `_run_v2_mask` on a Parquet demo pipeline; the `sources` argument equals `pipeline_source_facts(config_dict, pipeline_yaml.parent)` and holds the Parquet schema. `decoy demo` has no e2e case with a typed Parquet column, so AT-4 does not cover it | red (`NO_SOURCES` on main) |

### 5.1 Named mutations

| ID | Mutation | Must turn red |
|---|---|---|
| M1 | `pipeline_source_facts` always returns `build_source_facts(caller={})` | AT-1, AT-2, AT-3, AT-4 |
| M2 | add CSV tables with `pyarrow.csv.read_csv(path).schema` | AT-5, AT-4 (CSV row) |
| M3 | take the schema with `pq.read_table(path).schema` | AT-6 |
| M4 | restore `sources=NO_SOURCES` in `_run_compile_layer` | AT-1, AT-11 |
| M5 | narrow the catch to `OSError` only | AT-7 (random-bytes file raises `ArrowInvalid`), the unit test |
| M8 | `demo._run_v2_mask` keeps `NO_SOURCES` | the demo unit check, AT-11 |
| M9 | `run_mask_chunked` call in C1d omits `sources=` | AT-9, AT-12 chunked half (C1d only) |
| M6 | drop the `staged` skip | AT-10 |
| M7 | `compile_explain` keeps `NO_SOURCES` | AT-4 (validate compile column), AT-11 |

### 5.2 Test tier

T0 per edit on the files above through `vm-run cli <worktree>` (TEST-RUNBOOK section 2), never on the devbox. T1 is the orchestrator's on the exact head; builders do not run it. Escalation: the removed refusal is a behavior change on a frozen CLI surface (`testing.md` trigger "a frozen contract"), so the orchestrator decides whether this merge needs a full suite. Recommended targeted set: the new files plus `tests/e2e/test_validate_gate.py`, `tests/e2e/test_compile_explain_command.py`, `tests/e2e/test_demo_command.py`, `tests/e2e/test_duckdb_source.py`, `tests/e2e/chunked_route/`, `tests/unit/bench/` and `tests/sentry/`.

## 6. Placement and size

| File | Change | Lines |
|---|---|---|
| `src/decoy/cli/io/_source_facts.py` | new: the builder | about 55 |
| `src/decoy/cli/io/__init__.py` | re-export beside `parquet_schema` (`:28`, `:312`) | +2 |
| `src/decoy/cli/gate/_layers.py` (625 lines) | facts in `_run_compile_layer`; `staged` through `run_static_gate`; docstring | +10, -3 |
| `src/decoy/cli/gate/_run.py` | `staged` in `check_static_before_acquire`; docstring | +5, -2 |
| `src/decoy/cli/run/_prepare.py` (594 lines) | DuckDB probe passes `staged` | +2, -1 |
| `src/decoy/cli/compile_explain.py` | one call | +2, -2 |
| `src/decoy/cli/demo.py` | one call | +2, -2 |
| `tests/sentry/io_policy/test_source_facts_single_builder.py` | new sentry and self-tests | about 110 |
| `tests/sentry/baselines/source-facts-allow.json` | new baseline | about 6 |
| `scripts/dev/sentry_registry.toml` | one row | +4 |
| `tests/e2e/config_explicit/test_column_shape_source_facts.py` | AT-1 to AT-10 | about 260 |
| `tests/unit/cli_fmt/test_source_facts.py` | unit tests | about 100 |
| `tests/unit/test_demo_source_facts.py` | demo unit check | about 40 |
| `CHANGELOG.md` | typed Parquet columns need no declaration in `run`, `validate`, `validate compile`, `demo` | +3 |
| `docs/roadmap/groups/mask.md` | row status; stale `validate.py:529` reference removed | +1, -1 |
| `CODEMAP.md` | the new module in the `cli/io/` row | +1 |
| `tests/unit/bench/test_scenarios.py`, `scripts/bench/scenarios.py` | only if PERF-GUIDE S1b merged first (section 10) | about -12 |

Source total about 80 lines, tests about 470. One public name is added inside the CLI (`pipeline_source_facts`). No file passes the 800-line cap.

Placement: the new module goes in `src/decoy/cli/io/`. CODEMAP's "Where things go" row for "Source readers and target writers" sends new reader code there, and `src/decoy/cli` is at its fan-out cap (`tests/sentry/baselines/package-fanout.json`, `max: 27`, shrink only). `cli/io/` has 22 modules, under the cap of 25. It sits beside `cli/io/_lazy.py`. The sentry goes in `tests/sentry/io_policy/`, which CODEMAP's source-reader row names for read choke points (beside `test_declared_read_choke_point.py`).

### 6.1 Enumerations

#### Exit paths

- Pass: the gate returns the validated config (`src/decoy/cli/gate/_run.py:155-168`) and the run goes on.
- Compile-layer refusal: `PreRunCheckError`, exit 1 (`src/decoy/cli/gate/_run.py:155-156`); unchanged.
- DuckDB probe refusal: `PreRunCheckError` before any database is opened (`src/decoy/cli/run/_prepare.py:401-404`); unchanged.
- Engine refusal at run time (AT-8, AT-9): the existing value-free failure path (`src/decoy/cli/run/_execute.py:224-241`).
- The builder has no exit path of its own: it never raises.

#### Routes

- Plain run: gate, then `run_pipeline` with the engine's own profile.
- `--chunked`: gate, then `run_mask_chunked` (`src/decoy/cli/run/_execute.py:205-234`). The engine's chunked compile shapes its own table by the first chunk (`E:src/decoy_engine/execution/_chunked_oracle.py:237`) and the other tables by `NO_SOURCES` (`E:src/decoy_engine/execution/native/_chunked_entry.py:684`).
- `--duckdb-source`: probe on placeholders, staging, then the plain or chunked route on staged Parquet.
- `--rows` preview (`src/decoy/cli/run/_prepare.py:320`): generate only, same gate; no Parquet sources, so the facts are empty.
- `decoy validate compile` and `decoy demo`: direct compiles, now with facts.
- `decoy gen` scaffold check: `run_gate_on_config(raw, candidate, GateRoute.PLAIN)` (`src/decoy/cli/gen/_scaffold.py:143-149`). It goes through `_run_compile_layer`, so it gets facts with no change. Its candidate config's relative paths resolve against the candidate's folder, as the gate does today.
- CI adapters: `run_gate(path)` and `run_config_gate(path)` (`src/decoy/ci/adapters.py:92-99`). The full mode gets facts through the gate with no change; the config mode runs no compile and is unchanged.

#### FK shapes

N/A: the facts carry column types only. `build_column_shapes` reads no relationship, and the FK checks in `compile_plan` do not read `sources`.

#### Fields

- `SourceFacts.schemas`: footer schemas of local Parquet tables.
- `SourceFacts.resident`: the same table names, set by the engine's one builder. Harmless for Parquet, which is not a text format.
- Config fields read: `sources.<table>.type`, `.format`, `.path`. No other field.

#### Output surfaces

- `decoy validate` human and `--json` output: fewer `column_shape_required` findings; no new fields.
- `decoy run` stderr, `--json` and `--result`: same envelope; a refusal becomes a pass.
- `decoy validate compile --output`: the plan artifact records typed shapes in `column_shapes` for Parquet columns.
- No new log line. No path, value or exception text is added to any output.

### 6.2 Reuse inventory

- `build_source_facts` (`E:src/decoy_engine/contracts/column_shape.py:81`): the engine's one builder; reused, not copied.
- `parquet_schema` (`src/decoy/cli/_sources.py:566`): footer-only read; reused.
- `resolve_path` (`src/decoy/cli/_sources.py:31`) and `remote_source_names` (`:78`): path and cloud rules; reused.
- Ratchet machinery (`tests/sentry/_ratchet.py`, `scripts/dev/sentry_registry.toml`): the sentry uses `load_allowlist`.
- Rejected: a CLI copy of `classify_column`. The engine owns the classifier, and its sentry names its callers.

### 6.3 Frozen contracts

- `decoy_engine.plan.NO_SOURCES` is FROZEN (`E:src/decoy_engine/contracts/stability.py:47`). The CLI stops using it and does not change it.
- `SourceFacts` is experimental (`stability.py:61`). The CLI builds it only through `build_source_facts`, so an engine change to its fields is absorbed in one module.
- CLI exit codes and the `--json` envelope do not change. The removed refusal is a pre-GA behavior change: a CHANGELOG entry, no migration.
- The language and YAML surfaces do not change.

### 6.4 Slices

| Slice | Repo | Depends on | Risk | Size (src, tests) | Merge order |
|---|---|---|---|---|---|
| C1a | CLI | v0.28.5 (pinned). Engine main has the same `compile_plan(..., sources=)` keyword, so the next repin does not touch it | R2 | about 80, 470 | 1 |
| E6 | engine | none | R2 (additive keyword on a frozen entry point) | about 20, 120 | 2, can start in parallel with C1a |
| C1d | CLI | E6 in an engine release; C1a | R1 | about 10, 40 | 3, after that release |
| C1c | CLI | C1a; Cam's call on r13 (section 9) | R2 | about 60, 150 | after C1a |
| C1b | CLI | C1a, so Parquet doc examples stay valid without declarations | R1 | about 120, docs | after C1a |

### 6.5 Pre-mortem

- "CSV numbers became typed." Cause: a CSV table put into the facts became resident with format `table`. Guard: section 2 item 4, the AT-5 unit test, M2.
- "Validate started reading data." Cause: a schema helper that reads a row group. Guard: AT-6, M3.
- "The DuckDB run broke with FileNotFoundError." Cause: the probe placeholder read as a real file. Seen in the 2026-11-30 probe. Guard: `staged`, rule 6 (missing gives `unknown`), AT-10, M6.
- "Chunked still fails for users." Cause: the engine's chunked compile gets no caller facts, so other tables, and a table with zero rows, are `unknown`. Guard: AT-9 and AT-12 pin it; E6 and C1d fix it; the row stays open until C1d.
- "A bench test went red on main." Cause: the PERF-GUIDE S1b pin. Guard: the merge order in section 10.

## 7. Difference from the engine plan's C1

The engine plan assumed each CLI compile would get its facts from the engine run path. The CLI gate compiles before the run, with its own `compile_plan` call, so it needs its own facts. This is new work, not part of the repin.

## 8. The chunked path and engine follow-up E6

Finding (probe on 2026-11-30, v0.28.5): after C1a, a single-table `--chunked` run passes without an engine change when the source has at least one row. `_oracle_preflight_admitted` builds facts with `table_source_facts(table, first.schema, sources)` (`E:src/decoy_engine/execution/_chunked_oracle.py:237`), so the masked table is shaped by its first chunk. The other tables come from `sources`, which `run_mask_chunked` sets to `NO_SOURCES` (`E:src/decoy_engine/execution/native/_chunked_entry.py:684` at v0.28.5; `:617` on engine main). `check_required_strategy_settings` walks every table of the config (`E:src/decoy_engine/plan/checks/_required_settings.py:226-260`), so a second Parquet table with `bucketize` is `unknown` and refused. The probe showed exit 1, `column_shape_required`, raised from `decoy_engine.execution._chunked_oracle`.

Zero-row input (Codex round 1, reproduced on v0.28.5): the CLI reads the footer schema in `source_schema_and_chunks` (`src/decoy/cli/run/_execute.py:217`) but passes only the chunk iterator to `run_mask_chunked`. The CLI's iterator is not the engine's `_FixedSchemaChunks`, so `captured_schema` is `None` (`E:.../native/_chunked_entry.py:373` on engine main). With no first batch, `table_source_facts(table, None, sources)` gives the table no schema, and the column is `unknown`. So a valid zero-row float64 Parquet file is refused under `--chunked` even when it has one table. This is the same gap as the multi-table case: the engine has no way to receive the caller's facts. The CLI cannot close it alone. Wrapping the chunks in `_FixedSchemaChunks` would use an engine private name, which `tests/sentry/test_engine_internal_boundary.py` bans.

E6 (engine): `run_mask_chunked` gains the keyword `sources: SourceFacts | None = None`. `None` means `NO_SOURCES`, as today. It passes the value to `_core.mask_chunked(..., sources=...)`, which already takes it. `table_source_facts` merges `{**siblings.schemas, **own.schemas}` (`E:.../column_shape.py:95-102`), and with no first chunk `own.schemas` is empty, so the caller's schema for the masked table is kept. That closes the zero-row case with the same keyword. E6 tests: (a) a two-table config with a schema for the other table compiles and runs; (b) a zero-chunk iterable with the caller's schema for the masked table compiles and yields no chunk; (c) a first chunk whose schema differs from the caller's schema is shaped by the chunk, as today; (d) with `None` every case is refused as today. Mutations: ignore the keyword (a and b red); let the caller's schema outrank the first chunk (c red). `run_mask_chunked` is a root export, so this is an additive change to a frozen entry point and needs a compatibility note.

Alternative considered: the chunked compile checks only its own table. Rejected for this row: it changes what the plan records for other tables and moves more engine code.

Order: C1a merges first. It fixes plain runs, single-table chunked runs and every `validate` verdict, and it needs no engine change. E6 merges in the engine. C1d repins to the release with E6, passes `pipeline_source_facts(config_dict, base_dir)` to `run_mask_chunked` in the chunked factory (`src/decoy/cli/run/_execute.py:226-234`), and flips AT-9 and the chunked half of AT-12. Until C1d, a zero-row or multi-table `--chunked` run keeps today's refusal, which fails closed and names the column.

## 9. DuckDB follow-up C1c

The probe compiles before any database is opened (r13: "an invalid config keeps the gate's own error, and no database is opened"; `src/decoy/cli/run/_prepare.py:399-404`). Typed facts for a flagged relation need a catalog read (`LIMIT 0`). Recommended order for C1c: the config layer on the probe (no database), then the typed schemas through the read-only connection that `check_declared_before_acquire` already opens (`src/decoy/cli/_sources.py:345-360`), then the compile layer with those facts. An invalid config still opens no database. C1c must prove that the `LIMIT 0` Arrow schema equals the staged Parquet footer schema for each DuckDB type in a corpus (DOUBLE, DECIMAL(p,s), DATE, TIMESTAMP, TIMESTAMPTZ, HUGEINT, VARCHAR, ENUM). Where they differ, C1c uses the type that staging writes. This needs Cam's call on r13 before it is built.

## 10. PERF-GUIDE S1b

Branch `feat/perf-guide-s1b` (`3bfeff98`, pushed, no PR found on 2026-11-30) pins today's refusal. `tests/unit/bench/test_scenarios.py:243`, `test_bucketize_on_float_parquet_is_refused_today`, asserts exit 1 with `BUCKETIZE_REFUSAL_CODE = "column_shape_required"` (`scripts/bench/scenarios.py:303`). Its docstring says a product fix turns it red and reopens S1b. C1a is that fix, so the test turns red when C1a lands.

Order:

1. If S1b merges first (recommended: it is built and waits only on review), the C1a PR deletes that pin test, `BUCKETIZE_REFUSAL_CODE` and its comment (`scripts/bench/scenarios.py:298-303`). It keeps `_keep_buckets` and `_expected_schema`, so the other S1b tests stay green. Main stays green at the C1a merge. A short S1b follow-up then puts the `bucketize` columns back into the MASK scenarios and checks the frozen delivered schema (binding B7).
2. If C1a merges first, S1b rebases on it, drops the pin, and puts the bucket columns back in the same PR.

In both orders, no merge leaves the pin red on main.

## 11. Open questions (recommended answer first)

- Q1: Scan all of `src/decoy` in the sentry, or only `src/decoy/cli`? Recommended: all of `src/decoy` (covers `api.py`, no cost).
- Q2 (Cam): C1c and r13: allow a read-only catalog read after the config layer passes? Recommended: yes, as in section 9.
- Q3: Keep the row open until C1d? Recommended: yes. Multi-table chunked is still a V1 function break until then.

## 12. Revision 2 changes

Codex round 1 (NO-GO), remediated:

- Zero-row Parquet under `--chunked` is still refused after C1a. Section 8 now explains why (no first batch and no caller facts) and places the fix in E6 and C1d. New AT-12 pins it in C1a and flips in C1d. E6 gained tests (b) and (c).
- AT-8 could pass on main without reaching the swap. It now asserts that `check_before_run` returned and that the swap ran, so it is red on main.

Dennis round 1 (GO, five LOW notes), folded in:

- The builder also catches `ValueError` and `RuntimeError` (section 2, item 6; M5; unit test).
- The sentry moves to `tests/sentry/io_policy/`.
- A demo unit check (M8) and a subset row in AT-4.
- `parquet_schema` reads through a context manager (section 2, item 3; class 2).
- The routes list names the `decoy gen` scaffold check and the CI adapters.
