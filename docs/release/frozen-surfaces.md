# Frozen surfaces

Status: current

What freezes at 1.0 and which test or snapshot pins it. Before 1.0 a release may change a surface, and the
changelog names the break (decided 2026-12-26). The tests hold each surface from now on, so a change is
always deliberate. `tests/sentry/release/test_frozen_surface_map.py`
reads this table: every path in the last two columns must exist, every item of the "Public surface" list in
[versioning.md](versioning.md) must have a row, and so must each name in `exit_codes.__all__` and each file in
`docs/schemas/`. The names of the Python API are experimental, so they sit in the second table, which
`tests/sentry/release/test_public_census.py` and `tests/sentry/release/test_experimental_marker.py` hold equal to
the registry in `src/decoy/_stability.py`. A row with no test says
`accepted-known-limit: <V2-LOG id>` instead, and the readiness record lists it.

The "Hidden and internal commands and options" row lists each hidden command and option as `name: tier`, with tier `internal` (a `_` command, outside the contract, except the default commands behind `decoy scan` and `decoy validate`, which are `frozen-hidden`) or `frozen-hidden` (frozen like a visible name). The sentry for that row walks the live command tree and fails on a hidden name with no span or a span with no hidden name. The row also lists the visible `run --no-native` as `internal`: it works and shows in help, but the stability promise does not cover it. No other visible option may appear in the row.

The "Environment variables" row lists each `DECOY_*` name the CLI or its installer reads, as `name: tier`. From 1.0 on, a `public` name keeps its spelling and meaning until the next MAJOR version. An `internal` name is for tests and release staging and may change in any release. The engine's names are in the engine map. `tests/sentry/release/test_env_names.py` reads the code and fails on a name with no span or a span with no name.

The engine's own map is `docs/frozen-surfaces.md` in the engine repo.

The Decoy language (the grammar text, the `lang.*` codes and the supported versions) is frozen by `tests/unit/lang/test_language_freeze.py` against `tests/fixtures/release_freeze/lang-surface.json`; it is not a table row because no census can tell a dropped row from a kept one. COLUMN-SHAPE-RULE C2 added the `as <shape>` clause on a mask rule and the codes `lang.shape_unknown`, `lang.shape_not_read` and `lang.shape_wrong_family`. A new construct may only take a place where the grammar gave a syntax error before.

## Frozen surfaces table

| Surface | Completeness source | Owning code | Pinning test or snapshot |
|---|---|---|---|
| Command and flag set | versioning.md item 1 | `src/decoy/__main__.py` | `tests/unit/test_cli_surface.py` (against `docs/cli-reference.md`) |
| Exit-code integers 0 to 7 and 130, `RUN_EXIT_MAP`, `PRECEDENCE`, the `EXIT_*` constants | versioning.md item 2, `exit_codes.__all__` | `src/decoy/cli/exit_codes.py` | `tests/unit/test_exit_codes.py`, `tests/unit/test_exit_code_registries.py`, `tests/e2e/test_run_exit_map.py`, `tests/sentry/cli_text/test_exit_code_docs.py` |
| YAML pipeline schema (engine-owned) | versioning.md item 3 | engine `PipelineConfig` | the engine snapshot (engine map); in the CLI `tests/e2e/test_schema_command.py` |
| `--json` success shapes, per command | versioning.md item 4, the `--json` leaf commands | `src/decoy/cli/` | `tests/e2e/release_freeze/test_json_shapes.py`, `tests/fixtures/release_freeze/json-shapes.json` |
| `--json` error object | versioning.md item 4, `docs/schemas/decoy-error-v1.schema.json` | `src/decoy/ui/output.py` | `tests/unit/test_ui_emit_error.py`, `tests/e2e/first_user/test_items_error_envelope.py`; gate and warning reason codes (`GATE_CODES`, `WARNING_CODES`, `_CLI_GATE_CODES`, owned by `src/decoy/cli/io/_layout_errors.py` and `src/decoy/ci/rule_codes.py`): `tests/sentry/io_policy/test_layout_errors.py`, every other reason code, including `CLI_WARNING_CODES`, is not pinned (a known limit) |
| Bundled template set | versioning.md item 5 | `src/decoy/templates/` | `tests/e2e/test_release_smoke.py`, `tests/unit/test_bundled_templates.py` |
| CI manifest | `docs/schemas/decoy-ci-v1.schema.json` | `src/decoy/ci/` | `tests/unit/test_ci_manifest.py` |
| Version document and installer contract (tags `cli-version-document/v1`, `cli-bundle-manifest/v1`) | `src/decoy/distribution/` | `src/decoy/distribution/` | `tests/unit/test_distribution.py`, `tests/unit/test_distribution_acceptance.py`, `tests/unit/test_version_document_schema.py` |
| `cli-key-rotation/v1` rotation statement tag, carried in the version document's `key_rotation` field (an opaque base64 string); the `trust_state.json` fields `serial`, `latest`, `key_epoch`, `main_key` and `revoked_keys`; the D12 rules for later versions (a new field per statement version, no nested `serial`) | tag census | `src/decoy/distribution/key_rotation.py`, `src/decoy/distribution/trust_state.py` | `tests/unit/distribution/test_key_rotation.py`, `tests/sentry/release/test_key_rotation_docs.py` |
| The evidence payload tag, owned by the engine's `evidence` record kind (writers stamp its payload schema, readers also accept the pre-rename alias) | `cli-evidence/v1`, read alias `cli-local-1` | `src/decoy/cli/evidence.py` | `tests/unit/test_evidence.py` |
| CLI version literal | `src/decoy/_version.py` | `src/decoy/_version.py` | `tests/unit/release/test_version_agreement.py` |
| `decoy-ci/v1` CI manifest tag | tag census | `src/decoy/ci/contracts.py` | `tests/unit/test_ci_manifest.py` |
| `decoy-ci-report/v1` CI report tag | tag census | `src/decoy/ci/__init__.py` | `tests/unit/test_ci_reporting.py` |
| `primary/v1` SARIF fingerprint key | tag census | `src/decoy/ci/reporting.py` | `tests/e2e/test_ci_sarif.py` |
| `decoy-project/v1` project marker kind | tag census | `src/decoy/cli/io/_project.py` | `tests/unit/project_layout/test_layout.py` |
| Project member file names `pipeline.yaml` and `pipeline.decoy`, and `layout.pipeline_file_ambiguous` for a folder holding both | `src/decoy/cli/io/_member_file.py` | `src/decoy/cli/io/_member_file.py` | `tests/sentry/io_policy/project_layout/test_member_file_names.py`, `tests/e2e/project_layout/test_member_decoy.py` |
| `scan-set/v1` saved scan tag | tag census | `src/decoy/cli/io/_scan_set.py` | `tests/e2e/test_scan_command.py` |
| Tag literals built with f-strings or concatenation | tag census | `tests/sentry/release/_tags.py` | accepted-known-limit: S7B-KL-1 |
| F06 parse format ids `integer/ascii/v1` and `decimal/plain/v1`, written into a config by `as integer` and `as decimal(...)`, and with `date/iso8601/v1`, `date/strptime/v1` and `string/exact/v1` the casts of the `decoy fit` column declarations (engine-owned) | tag census | `src/decoy/lang/_shapes.py`, `src/decoy/cli/gen/_declared.py` | `tests/unit/lang/test_shapes.py`, `tests/unit/test_fit_declared.py` |
| Hidden and internal commands and options | `run --no-native: internal`; `scan _scan: frozen-hidden`; `validate _gate: frozen-hidden`; `upgrade --url: frozen-hidden`; `ci check --unsafe-debug-log: frozen-hidden` | `src/decoy/cli/scan.py`, `src/decoy/cli/validate.py`, `src/decoy/cli/upgrade.py`, `src/decoy/cli/ci.py`, `src/decoy/cli/run/__init__.py` | `tests/sentry/release/test_hidden_names.py` |
| Environment variables | versioning.md item 6; `DECOY_HOME: public`; `DECOY_BIN_DIR: public`; `DECOY_NO_MODIFY_PATH: public`; `DECOY_LOCAL_BUNDLE: public`; `DECOY_DEBUG: public`; `DECOY_NO_UPDATE_CHECK: public`; `DECOY_PROJECT: public`; `DECOY_LIBRARY: public`; `DECOY_MASTER_KEY: public`; `DECOY_MAX_MEMORY: public`; `DECOY_THREADS: public`; `DECOY_NOTIFY_WEBHOOK_SECRET: public`; `DECOY_NOTIFY_SMTP_HOST: public`; `DECOY_NOTIFY_SMTP_PORT: public`; `DECOY_NOTIFY_SMTP_USER: public`; `DECOY_NOTIFY_SMTP_PASS: public`; `DECOY_NOTIFY_SMTP_FROM: public`; `DECOY_OTEL_ENDPOINT: public`; `DECOY_OTEL_HEADERS: public`; `DECOY_VERSION_URL: internal`; `DECOY_BUNDLE_BASE: internal`; `DECOY_OPENSSL: internal`; `DECOY_RELEASE_PUBKEY_FILE: internal`; `DECOY_RELEASE_BACKUP_PUBKEY_FILE: internal`; `DECOY_TEST_STRICT_PLAIN_TEXT: internal`; `DECOY_RUN_ALL_QUIET: internal` | `src/decoy/_env_flags.py`, `packaging_tools/install/install.sh` | `tests/sentry/release/test_env_names.py` |
| Public renames before 0.1.0 (pointer to the engine contract) | the engine taxonomy rename | `docs/release/public-renames.md` | `tests/sentry/release/test_retired_name_residual.py` |

## Experimental surfaces

These ship and work, and their names and shape may change in a MINOR release, and before 1.0 in any release (see "Stability tiers" in
[versioning.md](versioning.md)). Each is an experimental object in `src/decoy/_stability.py`; its docstring starts with
`Experimental:`.

| Surface | Completeness source | Owning code | Pinning test or snapshot |
|---|---|---|---|
| Python API: `mask` | `SURFACE_MODULES` in `src/decoy/_stability.py` | `src/decoy/api.py` | `tests/unit/test_api.py` (the signature tests pin `mask`), `tests/sentry/release/test_public_census.py` |
| Python API: `scan` | `SURFACE_MODULES` in `src/decoy/_stability.py` | `src/decoy/api.py` | `tests/unit/api_scan/` (`scan` returns the same document as `decoy scan --output`), `tests/sentry/release/test_public_census.py` |
| Python API: `MaskSecretConfigError` | `SURFACE_MODULES` in `src/decoy/_stability.py` | `src/decoy/api.py` | `tests/unit/test_api.py`, `tests/sentry/release/test_experimental_marker.py` |
| Python API: `ConfigValidationError` | `SURFACE_MODULES` in `src/decoy/_stability.py` | `src/decoy/api.py` | `tests/unit/test_api.py`, `tests/sentry/release/test_experimental_marker.py` |
| Python API: `UnsupportedCloudEndpointError` | `SURFACE_MODULES` in `src/decoy/_stability.py` | `src/decoy/cli/extras.py` | `tests/unit/test_api.py`, `tests/sentry/release/test_experimental_marker.py` |
| Python API: `PreScanWarning` | `SURFACE_MODULES` in `src/decoy/_stability.py` | engine `decoy_engine.profiling` (re-exported by `src/decoy/api.py`) | `tests/e2e/pre_scan_run/test_mask_api.py`, `tests/sentry/release/test_public_census.py` |
| Python API: `PreScanBlockedError` | `SURFACE_MODULES` in `src/decoy/_stability.py` | engine `decoy_engine.profiling` (re-exported by `src/decoy/api.py`) | `tests/e2e/pre_scan_run/test_mask_api.py`, `tests/sentry/release/test_public_census.py` |
| Python API: `PreScanFailedError` | `SURFACE_MODULES` in `src/decoy/_stability.py` | engine `decoy_engine.profiling` (re-exported by `src/decoy/api.py`) | `tests/e2e/pre_scan_run/test_mask_api.py`, `tests/sentry/release/test_public_census.py` |
| Engine experimental surfaces in the bundle: the connector SDK (`decoy_engine.sdk`) and the provider registration functions | engine contract 3.6, engine `decoy_engine.contracts.stability` | engine `decoy_engine.sdk` | `tests/sentry/release/test_public_census.py` (no frozen CLI name is an engine experimental object, decided by the engine seam) |

## Table identity admission (F31, breaking, pre-release, 2026-12-20)

A table identity is admitted once, where it enters the CLI, by `decoy_engine.reasons.approve_name`.
A name with `/ \ ; = @` or `://`, a control character (a trailing newline too), no characters or
more than 128 is refused with `config.table_name_refused` and fixed text that names the place
(`tables.0.name`, `validators.0.columns`, `data`, `out`), never the name. Dots, spaces, Unicode and
up to 128 characters stay legal. The rule covers `tables[*].name`, the keys of `sources` and
`targets`, validator `columns` keys, relationship `parent.table` and `children[*].table`,
generated-column `reference_table`, `subset.seeds[*].table` and `post_scan.dismissed[*].table`, in a
YAML or `.decoy` pipeline (every command that loads one), and the `config` dict, `data` and `out`
keys of `decoy.mask()` (`ConfigValidationError`) and the `source_label` of `decoy.scan()`
(`ScanUsageError`). A positional source file whose name fails the rule is refused the same way by
`decoy scan`, `decoy init` (including `--preset generate`), `decoy report fidelity` and a configless
or configured `decoy report integrity`; the generated-column `from_table` option is admitted like
`reference_table`; no character is replaced. Readers of evidence and library records written earlier are unchanged.

## `decoy fit` column declarations (NO-INFER-FIT, breaking, pre-release, 2026-12-24)

Exact-mode `decoy fit` takes no column type from a cell. Every column of the CSV header is named
by exactly one of `--integer`, `--decimal`, `--date`, `--text` or `--parse-dates`, and the header
is checked before a data row is read. A fit is refused with `fit_header_invalid` (a header name is
empty, blank or repeated; members `invalid_names`, `column_count`), with
`fit_parse_dates_column_missing` (a `--parse-dates` column is not in the header), with
`fit_columns_undeclared` (a header column has no declaration; members `undeclared_count`,
`column_count`) or with `fit_parse_dates_not_dates` (a `--parse-dates` column with a filled cell
was not read as dates; members `flag`, `position`, `column`). Each refusal exits 1, writes no
snapshot and holds counts, flags and positions only, except `column`: the header name of the
declared column when it is a short bare word, else `<withheld>`. `fit_declared_cell_invalid`
carries the same `column` member.

No flag or exit code is added or removed, and the `--json` success shape and the snapshot format do
not change. `decoy init <csv> --preset generate` and `--epsilon` are not affected. After 1.0,
undoing this rule would be additive; adding it after 1.0 would need a new MAJOR version.

## Lookups in a failed or findings `run` (F31)

A `run` that fails, or that completes with findings (exit 4), prints no text derived from an
operand. Where it used to print the path of a file, it prints a lookup you resolve from the
command you ran. Existing scalar fields stay; only sibling fields are added.

- `post_scan.report` stays a nullable string. On such a run it is the absolute path only when no
  part of it came from your command line (a strict side report under a project found from the
  working folder and a pipeline name the config declares). Otherwise it is `null`, and
  `post_scan.report_location` is set when a report was published. `kind` is one of:
  `default_report` (`table`, plus `index` when the table key is withheld, and `root`): `<parent of that table's target>/<config stem>.post-scan.json`,
  where `root` is where that table's target was placed: `out_dir` (the `--out-dir` you passed),
  `run_folder`, `config_dir` (a relative target of a fixed layout) or `declared_target` (the
  absolute path in the config); `integrity_out`: the whole file you passed to `--integrity-out`,
  which also wins over the strict side report; `strict_report` (`run_id`, `project`, `pipeline`):
  `out/<pipeline>/<run_id>.post-scan.json` under the project root and pipeline folder the next
  bullets name. A successful run keeps the path and adds no lookup.
- `outputs[].path` stays a string, relative to the output folder. A relative target keeps its
  whole nested path, braces included: a name is data, never a template. `output_dir` stays a
  string and is set only when every part of the folder is the run's own; otherwise
  `output_location` names the folder: `out_dir` (the `--out-dir` you passed), `run_folder` or
  `config_dir`. An output at an absolute target shows its file name and a `location` of `kind`
  `target` (`table`, `root` `declared_target`): resolve it by that table to `targets[table].path`
  in your config. When the table key is withheld by the display rule (a name that is not a bare
  word, such as `Sales Data`), the entry shows `table` as `<withheld>` and the `location` shows
  `table` as `<withheld>` too, with `index` (the key's position in `targets`, from 0, as a decimal
  string): resolve it to the nth target of your config. A `default_report` lookup does the same, so
  `index` `"0"` is the first target.
- A `run_folder` lookup (`run_id`, `project`, `pipeline`) resolves to
  `<project root>/out/<pipeline folder>/<run_id>`, where `run_id` is the allocated id, suffix
  included. `project` says how the root was chosen: `flag` (the `--project` you passed), `env`
  (`DECOY_PROJECT`), or `cwd_marker`, `cwd_fallback`, `config_dir_marker`, `config_dir_fallback`:
  walk up from the working folder (`cwd`) or from the folder of the config path you passed
  (`config_dir`) to the first folder with a `decoy.yaml` (`marker`), else the folder you started in
  (`fallback`). `pipeline` says which rule named the folder under `out/`: `member_name` (the
  member name you typed, `pipelines/<name>/`), `member_path` (the member folder of the config path
  you passed), `member_only` (the project's only member, picked because `decoy run` named none; the
  lookup then always carries `member`, its folder name under `pipelines/`, even when a flag
  you passed has the same name), `declared` (the config's
  `name:`), `stem` (the config file stem, unchanged), or
  `hash` (the file stem slug plus six hex digits of the SHA-256 of the config's path relative to
  the project root in POSIX form, the same function the run used; never repeat the collision
  check).
- A `default_report` lookup under a run folder (`root` `run_folder`) also carries `run_id`,
  `project` and `pipeline`, so a report written before any target was delivered is found at
  `<run folder>/<first target's parent>/<config stem>.post-scan.json`. A published report is named
  by `post_scan` on every failure that follows its write, such as a failed evidence write.
- A restricted output whose file name spells an invocation operand shows `path` as `<withheld>`
  (always a string) with a `location` of `kind` `target`; resolve it by that table. The run's
  stored library record carries no `pipeline` label, and `library` holds no `root`, on a run that
  ends in findings.
- `result_status.file` is `written` once the `--result` file was written, `failed` when it was
  refused or the document could not be built (with `code`), and `not_requested` without the flag.
- `config` is `null` and `result.config.name` is `null` on a run that ends in findings; the config
  hashes stay. The notification event carries no config path and no target host.
- On the terminal the post-scan line reads `Report: written`, and a result file is announced as
  `written to the --result file`.

## Limits of the `--json` snapshot

The snapshot holds key paths and JSON types, never a cell value. Object keys that carry data (a map keyed by
table or column name) are declared per command and collapse to `*`. Two lists keep "content varies by host"
apart from "key may be absent". An opaque key (`run` `/warnings`, `info` `/native_companion`) is always present
and only its content varies, so the snapshot pins its declared type (`array`, `null|object`) and a run that loses
the key changes the snapshot. An optional key (`run` `/native_route`, `/notify`, `/report`, `/subset`) may be
absent, depending on the flags used, and is left out, so the snapshot covers the listed paths only. The fixture run also pins `run` `outputs` and `output_dir` (set in `run/_context.py`) and the nullable `project` and `pipeline` (set in `_layout.py`) as present, which is stricter than the CLI's contract. Commands with no good input
in a test environment (`doctor`, `schema`, `setup`, `upgrade`) carry a stated exemption. Regenerate with
`python -m tests.e2e.release_freeze.write_shapes`, review the diff, and add a `CHANGELOG.md` entry: the
`shape-changelog` CI job refuses a pull request that changes the snapshot without one.
