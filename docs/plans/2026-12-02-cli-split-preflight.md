# CLI-SPLIT S2: split `cli/preflight.py` into a package

Status: plan

Row: CLI-SPLIT (`docs/roadmap/groups/health.md`), slice S2, the last open split. S1 (`cli/report/`, CLI #411) and S3 (`cli/fit/`, CLI #413) are merged.

Base: `origin/main` at `a3c1fc31` (`a3c1fc319c42d2a2b0cef462d04ae2a82d00e970`). `src/decoy/cli/preflight.py` is 810 lines there (CLI #479 removed the CLI copy of the native rules). All line numbers below are from that commit.

Known base state: CLI #479 lowered `module-size.json` to 810 but left `tests/sentry/allowlist-before.json:137` at 839, so `test_baseline_registry.py` `test_loaded_allowlist_equals_the_snapshot_taken_before_the_move[module-size]` is probably red on main (inferred from the code, not run). If main is red there, that is a red-main fix first; this slice also clears it, because both sides become `{}` (AT-6).

Supersedes: CLI #412 (`refactor/cli-split-preflight`, open since 2026-11-25). It was built on the 839-line file, still carries the native-eligibility code #479 deleted, and edits `gate/_layers.py`. Close #412 unmerged when this slice's PR opens. Its golden-harness idea is reused (AT-1); its code is not.

Risk: R1. A move of private code, the public import path kept, no tool change. Test tier is still one full suite (T3) before merge, because moved code, moved sentry baselines and edited sentry tests are escalation triggers (`testing.md`, Test depth).

Rules consulted: `00-universal.md`, `risk-and-exceptions.md`, `development-loop.md` (PLAN), `refactoring.md`, `architecture.md` (layout), `proportionality.md`, `testing.md` (Test depth), `workspace-and-vcs.md` (commit messages); memory `plan-defines-acceptance-tests.md`; repo `CODEMAP.md` "Where Things Go"; precedent plan `docs/plans/2026-11-25-cli-split-fit.md` (S3).

V1 scope only. No behavior change, no new feature.

## Guarantee

The change moves code and nothing else. After it:

1. `decoy validate preflight` prints the same bytes to stdout and stderr, writes the same files, and exits with the same code as on base, for every input and flag (`--local`, `--json`, `--quiet`, `--verbose`, `--fail-on-warning`).
2. The gate's preflight layer (`decoy validate`, `decoy run` through the gate) gives the same findings in the same order with the same exit codes. `src/decoy/cli/gate/_layers.py` is not edited.
3. `decoy validate --help`, `decoy validate preflight --help` and `decoy --help` are byte-identical.
4. Every non-underscore name the old module bound is still importable from `decoy.cli.preflight`, by name and by wildcard (no `__all__`, as on base). The five private names the repo imports by name (`_PreflightAccumulator`, `_check_source_files`, `_check_target_overwrite`, `_check_capacity`, `_check_native`) are still bound on the package.
5. A patch of one of the four checks on `decoy.cli.preflight` is seen by both routes (the command and the gate), as on base.
6. `src/decoy/cli/preflight.py` leaves the module-size allowlist (`entries` becomes `{}`). Every new file is under 600 lines. No sentry count or ceiling goes up.

Non-goals (recorded follow-ups, not blockers):

- No function body changes: no Extract Function on `preflight` (144 lines) or `_emit_preflight_result` (103 lines), no lint-debt fixes, no renames, no dedupe.
- The command keeps its own copy of steps 1 to 3 (the `gate-single-entry-allow` entries say CONFIG-EXPLICIT C2 folds it onto the gate). That item stays open, same keys.
- The `capacity_source_unprofilable` string copy stays; its engine-reason-code entry moves unchanged.
- No public check API for the gate. The gate keeps importing the private checks from the package.

## Module map

`src/decoy/cli/preflight.py` becomes the package `src/decoy/cli/preflight/`. Steps (Fowler): Move Module (`git mv src/decoy/cli/preflight.py src/decoy/cli/preflight/__init__.py`, so `git log --follow` and `git blame -C` keep history), then Move Function / Move Field out of `__init__` into four private modules. Every function, class, constant, decorator, docstring and comment moves byte-for-byte. Only import lines are new. Section banner comments (`# ---- Capacity check ...`) may move with their section or be dropped; no other text changes.

| File | Holds (lines at `a3c1fc31`) | Reason to change | Est. lines |
|---|---|---|---|
| `__init__.py` | Module docstring (L1-48), imports, `_PREFLIGHT_EPILOG` (L68-102), `preflight` command (L559-702), `PREFLIGHT_EPILOG = _PREFLIGHT_EPILOG` (L810), the re-bind block for old public names | the step order of `validate preflight` and the public surface | about 290 |
| `_result.py` | `CAPACITY_CHECK`, `PLAN_UNCOMPILABLE_CHECK` with their comments (L109-113), `_CheckResult` (L116-137), `_PreflightAccumulator` (L140-179) | the fields of one check result | about 85 |
| `_checks.py` | `_check_source_files` (L187-261), `_check_target_overwrite` (L264-297), `_check_native` (L520-551) | how a source, a target or the native companion is judged ready | about 170 |
| `_capacity.py` | `_file_sources_missing_on_disk` (L305-347), `_check_capacity` (L350-512) | the out-of-core FK capacity verdict; the only module that asks the engine to price a job | about 230 |
| `_render.py` | `_emit_preflight_result` (L705-807) | how the result is printed (card, `--json`) | about 120 |

Largest file about 290 lines, all under the 600 goal. Total grows by about 75 lines of imports and short module docstrings.

Module-level names each module needs (from an AST walk of base): `_result`: `dataclass`, `field`, `Any`. `_checks`: `Any`, `Path`, `_PreflightAccumulator`. `_capacity`: `Any`, `Path`, `CAPACITY_CHECK`, `PLAN_UNCOMPILABLE_CHECK`, `_PreflightAccumulator`, `capacity_codes`, `_format_gib`, `_insufficient_text` (not the theme `hint`: `_check_capacity` assigns a local `hint` at L454). Every new module starts with `from __future__ import annotations`, like the base file. `_render`: `Any`, `CAPACITY_CHECK`, `_PreflightAccumulator`, `OutputMode`, `Text`, `emit_json`, `code`, `error`, `hint`, `success`, `warn`. `__init__` (command): `typer`, `ConfigFileError`, `config_refusal`, `load_config_mapping`, `EXIT_CAPACITY`, `EXIT_USAGE`, `EXIT_WARNINGS`, `exit_code_for`, `pipeline_argument`, `resolve_pipeline`, `setup_output`, `_PreflightAccumulator`, the four checks, `_emit_preflight_result`.

Imports run one way. `_result` is a leaf. `_checks`, `_capacity`, `_render` import `_result` by its full path (`from decoy.cli.preflight._result import ...`; relative imports are banned by `TID252`). `__init__` imports from all four. No submodule imports the package itself (`from decoy.cli.preflight import X` or `import decoy.cli.preflight`), which would be a cycle.

Function-local imports stay function-local, verbatim: `decoy.cli.io` inside `_check_target_overwrite` (L271) and the command (L670), `decoy_engine` and `decoy._native_gate` inside `_check_native` (L522-525), the engine imports inside `_check_capacity` (L406-452) and the command (L616-623), `decoy.cli.extras` (L662). Tests patch `decoy_engine.run_config_only_checks`, `decoy_engine.native_companion_status`, `estimate_job_capacity` and others on the engine side, which works only because these names resolve at call time.

### `__init__` bindings

- Used by the command and so bound naturally: `typer`, `ConfigFileError`, `config_refusal`, `load_config_mapping`, `EXIT_CAPACITY`, `EXIT_USAGE`, `EXIT_WARNINGS`, `exit_code_for`, `pipeline_argument`, `resolve_pipeline`, `setup_output`, `_PreflightAccumulator`, `_check_source_files`, `_check_target_overwrite`, `_check_capacity`, `_check_native`, `_emit_preflight_result`, `annotations`, `preflight`, `PREFLIGHT_EPILOG`, `_PREFLIGHT_EPILOG`.
- Re-bound with the redundant alias (`from x import Y as Y`, the S3 pattern) only so old imports keep working: `dataclass`, `field`, `Path`, `Any`, `Text`, `capacity_codes`, `OutputMode`, `emit_json`, `code`, `error`, `hint`, `success`, `warn`, `CAPACITY_CHECK`, `PLAN_UNCOMPILABLE_CHECK`.
- `__init__` carries a one-line comment: patches of the four checks belong on `decoy.cli.preflight` (the package), which both the command and the gate read. This is the opposite of the S3 note in `fit/__init__.py`, so a reader does not copy that rule here.
- Not bound any more (private, no importer in `src/` or `tests/` at base, checked with `git grep`): `_CheckResult`, `_file_sources_missing_on_disk`, `_format_gib`, `_insufficient_text`.

## Design notes

Structure added: one package of five modules, no new abstraction.

Why the command stays in `__init__` (not in a `_command.py` as in S3). The command and the gate must look the four checks up in one place, so a test patch sees both routes. On base that place is the module `decoy.cli.preflight`: the command reads its own globals, and `gate/_layers.py` does `from decoy.cli.preflight import ...` inside the layer functions at call time (L327, L479). Keeping the command in `__init__` keeps that one place without edits. `_layers.py`, the two patch sites in tests (`tests/e2e/project_layout/test_layout_gate.py:80`, `tests/unit/project_layout/test_layout.py:92`), and the two `gate-single-entry-allow` keys (`decoy.cli.preflight::preflight::*`) all stay as they are. The `cli/run/` package has the same shape: its `__init__` keeps the command options and the epilog (CODEMAP L53).

Alternative rejected: `_command.py` plus a `readiness.py` lookup module (CLI #412). It edits `gate/_layers.py` L479-486, which the 63a RUN-STREAM S2 slices also edit (`63a--RUN-STREAM.md`, Placement and capacity), moves two test patch targets, re-keys two gate allowlist entries, and adds two modules.

Principles: Divergent Change (each module has one reason to change, column 3 of the map); one place per fact (the check name constants live only in `_result`, the checks only in `_checks`/`_capacity`). Pattern source: S1 and S3 of this row, and the `cli/run/` split (CLI #179).

## Acceptance tests (written first, before the move)

No later contributor may weaken these. Each red proof is run on a scratch copy and recorded in the PR body.

AT-1 Golden bytes (outside the tree, scratch harness, not committed). A `CliRunner` driver runs each case in a fresh interpreter per tree (`python -I`, `sys.path` set to the base `src/` (twice) or the head `src/`, no editable-install finder on the path). Each run asserts `decoy.cli.preflight.__file__` is under its tree: base shows `preflight.py`, head shows `preflight/__init__.py`, so the head run cannot reuse base modules. It records stdout, stderr, exit code and every written file, with tmp paths masked. The two base runs must agree (else the cell is nondeterministic and is fixed in the harness, not dropped). Head must equal base on every cell. Each case has its own fixture, and the harness asserts the case's expected finding name or code and exit code on the base run before it compares bytes, so a case that falls into a neighboring branch is red, not silently equal. Where the name, code and exit code do not tell branches apart, the harness also asserts the base message that does: native healthy `present and healthy`, native absent `not installed`, capacity fit `OK --`, capacity not applicable `not applicable --` (L528, L547, L488, L511). Red proof: put the absent-companion fixture in the healthy cell; that cell fails on base although its name and exit code still match. Cases, each for `validate preflight` and, where it applies, `validate` and `validate --json`:
- clean config: plain, `--json`, `--quiet`, `--verbose`, `--local`, `--fail-on-warning`;
- config errors: unparseable YAML, unreadable config, `.decoy` parse error, schema field problems, `PipelineValidationError`, plan-compile error, the missing `[ner]` extra rewrite;
- layout refusal (step 3b);
- sources: missing file, unreadable file, declared columns missing, remote source (gate warning);
- targets: existing output (advisory), unwritable parent;
- capacity: ok, build-floor warning with and without `--fail-on-warning`, fan-in impossibility (exit `EXIT_CAPACITY`), generated output over memory, missing source file (capacity not checked, L398 branch), readable but corrupt source (`capacity.source_unreadable` fail with code `capacity_source_unprofilable`, exit `EXIT_USAGE`, L435 branch; reuse the corrupt-Parquet fixture at `tests/e2e/test_preflight_capacity.py:483`), plan uncompilable, not applicable (inject budget and estimator as the existing e2e tests do);
- native companion: not installed, healthy, and the three broken states of `tests/e2e/test_preflight_native.py`;
- `decoy run` on the capacity-fail and layout-fail configs (gate refusal before any read);
- `--help` of `decoy`, `decoy validate`, `decoy validate preflight`.
Red proof: change one message string in the head copy of `_capacity.py`; the matching cell is red.

AT-2 Existing tests unchanged and green, no assertion edited: `tests/e2e/test_preflight_command.py`, `test_preflight_capacity.py`, `test_preflight_native.py`, `test_run_preflight_capacity_parity.py`, `test_validate_gate.py`, `test_run_validate_always.py`, `test_s4b_consolidation.py`, `test_config_loader_commands.py`, `test_ner_missing_extra.py`, `tests/e2e/first_user/test_items_*.py` that name preflight, `tests/e2e/project_layout/test_layout_gate.py`, `test_shared_destination_parity.py`, `test_pipeline_arg.py`, `tests/unit/test_gate_layers.py`, `tests/unit/project_layout/test_layout.py`, `tests/e2e/release_freeze/` (JSON shapes). The only test edits allowed are the path strings and walks listed in AT-6 and AT-7.

AT-3 Import surface. New `tests/unit/cli_split/test_preflight_imports.py`, the S3 pattern (`test_fit_imports.py`):
- `_PREFLIGHT_BASE_NAMES`: the 29 non-underscore names the base module bound (`annotations`, `dataclass`, `field`, `Path`, `Any`, `typer`, `Text`, `ConfigFileError`, `config_refusal`, `load_config_mapping`, `EXIT_CAPACITY`, `EXIT_USAGE`, `EXIT_WARNINGS`, `exit_code_for`, `capacity_codes`, `pipeline_argument`, `resolve_pipeline`, `OutputMode`, `emit_json`, `setup_output`, `code`, `error`, `hint`, `success`, `warn`, `CAPACITY_CHECK`, `PLAN_UNCOMPILABLE_CHECK`, `preflight`, `PREFLIGHT_EPILOG`; the builder confirms the list with an AST walk of base and records the sha). The wildcard import yields exactly this set; each name is an attribute of the package; the package has no `__all__`.
- The five private names in Guarantee 4 are attributes of the package, and each is the same object as in its owning module (`_result`, `_checks`, `_capacity`).
- `decoy.cli.validate`'s `PREFLIGHT_EPILOG` and `_preflight_command` are the package's objects.
Red proofs: drop `warn as warn` from `__init__` (wildcard test red); bind `_check_native` in `__init__` to a copy (identity test red).

AT-4 Patch reach (same new file). Monkeypatch each of the four checks on `decoy.cli.preflight` with a recording wrapper that calls through. Run `decoy validate preflight <clean cfg>` and `decoy validate <clean cfg>` (CliRunner, a clean CSV config from the existing e2e helpers). Each wrapper records once per route. Red proof: in `__init__`, call `_checks._check_source_files(...)` through the submodule instead of the bound name; the `validate preflight` case is red. This guards the vacuous `read_spy == []` assertions in `test_layout_gate.py`.

AT-5 No cycle (same new file). An AST check over `src/decoy/cli/preflight/*.py` except `__init__.py` resolves every import to the full module it binds, aliases included: `import decoy.cli.preflight`, `from decoy.cli.preflight import X` (X not a `_<module>` submodule), and `from decoy.cli import preflight` (with or without `as`) all count as importing the package and fail. Only `from decoy.cli.preflight._<module> import ...` is allowed. Plus a subprocess `python -c "import decoy.cli.preflight._render"` in a fresh interpreter exits 0. Red proofs (seeded source strings in the test, plus one scratch mutation): `from decoy.cli.preflight import CAPACITY_CHECK`, `from decoy.cli import preflight as pf` and `import decoy.cli.preflight` in a child module are each red.

AT-6 Sizes. `tests/sentry/baselines/module-size.json` `entries` is `{}`, and in `tests/sentry/allowlist-before.json` the section becomes `"module-size": {}` (keep the key, so the snapshot test `test_loaded_allowlist_equals_the_snapshot_taken_before_the_move[module-size]` keeps checking that the baseline is empty). `tests/sentry/layout/test_module_size.py` meta-tests keep their assertions but plant a synthetic legacy file with its own allowlist dict (for example `{"src/decoy/legacy_big.py": 811}`), since `LEGACY` no longer exists in the tree. `wc -l` of each package file is under 600 (recorded in the PR body). Red proof: keep the planted fixture exactly one line over its recorded size; in a scratch copy, mutate the growth verdict (`tests/sentry/layout/_layout.py:167`) to accept one extra line; `pytest -q tests/sentry/layout/test_module_size.py::test_a_legacy_module_grown_by_one_line_is_red` fails with the mutation and passes after restoring it.

AT-7 Sentries re-homed, each still non-vacuous. `tests/sentry/` shows no failing id beyond the saved main baseline, and:
- `scripts/dev/ratchet_check.py` exits 0. Lint-debt total stays 7 hits: `C901` (3) via `split_from` to `preflight/__init__.py` (the command), `preflight/_capacity.py`, `preflight/_render.py`; `PLR0912` (2) via `split_from` to `_capacity.py`, `_render.py`; `ANN401` (1) via `moved_from` to `_render.py`; `PLR0915` (1) via `moved_from` to `__init__.py`. The builder takes the keys from a fresh ruff run, not from this list, if they differ.
- `one-error-emitter.json`: the two `cli/preflight.py::_emit_preflight_result::<fp>` keys move to `cli/preflight/_render.py::...` with the same fingerprints, via `moved_from`.
- `engine-reason-code-copies.json`: `cli/preflight.py::capacity_source_unprofilable` moves to `cli/preflight/_capacity.py::capacity_source_unprofilable`, count 1, same reason, with `"moved_from": {"cli/preflight/_capacity.py::capacity_source_unprofilable": "cli/preflight.py::capacity_source_unprofilable"}`; its `allowlist-before.json` row is re-keyed the same way.
- `package-fanout.json`: `src/decoy/cli` direct modules go 26 to 25, which is at the cap, so `test_allowlist_entries_exist_and_are_still_over_the_limit` requires the entry be deleted; delete it, and set `"package-fanout": {}` in `allowlist-before.json` (keep the key, as for module-size). That empties `FANOUT_ALLOWLIST`, which would make `test_every_subpackage_of_a_frozen_package_is_in_the_map` vacuous for `src/decoy/cli` and turn `test_a_real_subpackage_dropped_from_the_map_is_reported` red. Fix in `test_package_fanout.py`: one string constant `CLI_PACKAGE = "src/decoy/cli"` and both map tests read `{*FANOUT_ALLOWLIST, CLI_PACKAGE}`, so the CODEMAP map check keeps covering every `src/decoy/cli` sub-package. Red proof: drop `src/decoy/cli/preflight/` from the CODEMAP row; the map test is red. `test_baseline_registry.py` stays green (a single string is not an allowlist-shaped constant; if it flags it, add a `NOT_A_LIST_CONSTS` row with a reason).
- `gate-single-entry-allow.json`: unchanged; `test_no_pre_run_check_outside_the_gate` green means the command still calls the checks from `decoy.cli.preflight::preflight`.
- `tests/sentry/io_policy/test_output_placement.py`: `PREFLIGHT = "cli/preflight/_checks.py"` (the test returns None and fails when the function is missing, so a wrong path is red).
- `tests/sentry/io_policy/test_engine_base_dir.py`: the known-sites set names `cli/preflight/__init__.py` (`run_config_only_checks`) and `cli/preflight/_capacity.py` (`estimate_job_capacity`) in place of `cli/preflight.py`.
- `tests/unit/test_ci_rule_codes.py`: the gate-check scan walks every module file of the package (`Path(cli_preflight.__file__).parent.glob("*.py")`) and asserts all four check `FunctionDef`s were found, so a future move cannot empty the template set silently. Red proof: scan only `__init__.py`; the new found-all-four assert is red.

AT-8 Lint and types on the head: `ruff check` and `ruff format --check` clean on `src/decoy/cli/preflight/`, no new `mypy` error versus base (CI has no mypy gate); no new lint-debt key beyond the re-keys in AT-7.

## Failure modes

| # | Failure | Guard |
|---|---|---|
| F1 | A test patches a check on the package but the command calls a submodule attribute, so `read_spy == []` passes without watching | AT-4 |
| F2 | Import cycle: a submodule imports the package while `__init__` is still importing it | AT-5 |
| F3 | A function-local import hoisted to module level: engine patches miss, import order changes, a `decoy.cli.io` cycle appears | AT-2 (`test_validate_gate.py:264` spy, native and capacity tests), review with `git diff --color-moved=dimmed-zebra -M` |
| F4 | A public name dropped, breaking `validate.py` or an outside import | AT-3 |
| F5 | Help text drift from a moved epilog or docstring | AT-1 help cells |
| F6 | A path-keyed sentry loses coverage silently after the move (rule-code scan finds no checks; CODEMAP map test empties) | AT-7 non-vacuity asserts |
| F7 | Baseline re-home grows a count or double-spends a key | AT-7 `ratchet_check.py` |
| F8 | History lost by delete-and-add | `git mv` first, checked with `git log --follow src/decoy/cli/preflight/__init__.py` |
| F9 | Another row edits `preflight.py` while this slice is open | One writer per file (row rule): rows touching preflight wait; none open at base except #412 |

## Placement

| New file | Directory | CODEMAP "Where Things Go" row | Beside |
|---|---|---|---|
| `__init__.py`, `_result.py`, `_checks.py`, `_capacity.py`, `_render.py` | `src/decoy/cli/preflight/` | "Command-private helpers" (L52): add "`src/decoy/cli/preflight/` is the `decoy validate preflight` command package (the command and its epilog in `__init__`, the result fields, the checks, the capacity check and the renderer in one module each)" | `src/decoy/cli/report/`, `src/decoy/cli/fit/` |
| `test_preflight_imports.py` | `tests/unit/cli_split/` | same row, tests column | `test_fit_imports.py` |

CODEMAP text that goes stale in the same commit: the "Command module" row and L113 say the flat `src/decoy/cli/` folder is frozen; after this slice it has no frozen entry and sits at the 25-module cap. Reword both. In `test_package_fanout.py`, the docstring and the two map-test names say "frozen package"; reword them to cover `CLI_PACKAGE` too.

## Size and commits

Files: 1 source file becomes 5. Tests: 1 new (`tests/unit/cli_split/test_preflight_imports.py`, about 140 lines), 5 edited (`test_ci_rule_codes.py`, `test_output_placement.py`, `test_engine_base_dir.py`, `test_module_size.py`, `test_package_fanout.py`). Baselines: `module-size.json`, `package-fanout.json`, `lint-debt.json`, `one-error-emitter.json`, `engine-reason-code-copies.json`, `allowlist-before.json`. Docs: `CODEMAP.md` (one row), this plan copied to `docs/plans/2026-12-02-cli-split-preflight.md`. Public names added: none. A build well past this stops and explains.

Commits (Conventional Commits, short, final line `cam`, no body unless it explains why):
1. `docs(plan): add CLI-SPLIT S2 preflight package plan`
2. `test(cli): pin the preflight import surface and patch reach` (the AT-3 name tests and AT-4, run against the base file; they pass on base, which proves they test the guarantee, not the new layout)
3. `refactor(preflight): move preflight.py into a preflight package` (`git mv` only)
4. `refactor(preflight): move the checks, capacity and renderer into modules` (adds the AT-3 identity test and AT-5, which need the new modules)
5. `test(sentry): re-home preflight baselines to the new modules` (AT-6, AT-7)
6. `docs(codemap): place the preflight package`

## Tests

Per the vault `10_Projects/decoy/TEST-RUNBOOK.md`. Builder: T0 per edit, T1 per commit and on the final head (impact selection: every test importing `decoy.cli.preflight` or `decoy.cli.validate` or `decoy.cli.gate`, the AT-2 list, `tests/sentry/`, `tests/unit/cli_split/`), lint, format, mypy, `ratchet_check.py`. AT-1 golden run on the final head. Orchestrator: one full suite (T3) on the merge head, diffed against the saved main baseline. Gate: Codex review of the PR diff.

## Conflicts with in-flight work

| Work | Its files | Overlap | Handling |
|---|---|---|---|
| 63a RUN-STREAM S1a | `cli/io/delivery/`, `cli/run/_sink_policy.py`, `cli/io/_delivery.py`, `cli/io/_targets.py`, `cli/io/_layout.py` | No shared file. `_check_target_overwrite` imports `LayoutError`, `RunLayout`, `is_absolute_local`, `target_parent_writable` from `decoy.cli.io` inside its body; the move keeps that line verbatim | If S1a renames one of those exports, whichever lands second fixes the import line in `_checks.py` (or `preflight.py`). Text merge is clean either way |
| 63a RUN-STREAM S2 slices (later) | `gate/_layers.py` L473-483, `gate/_run.py` | None: this slice does not edit `_layers.py`, and the names `_layers.py` imports from `decoy.cli.preflight` stay bound | No action |
| PERF-GUIDE S3b | `scripts/bench/*`, `tests/unit/bench/*`, `CODEMAP.md` "Benchmark tooling" row | `CODEMAP.md` only, a different row | Keep both rows on rebase |
| PRE-SCAN-RUN C1m (`feat/prescan-c1m`) | `src/decoy/api.py`, `src/decoy/__init__.py`, `cli/run/__init__.py`, `docs/release/*`, `config-field-readers.json`, release sentries | None (checked with `git diff --name-only origin/main...origin/feat/prescan-c1m`) | No action |
| CLI #412 (stale S2) | the same files | Full overlap | Close unmerged as superseded when this PR opens |
| Any row adding a flat module to `src/decoy/cli/` | `src/decoy/cli/*.py` | After this slice the folder is at the 25-module cap with no frozen entry | Already red on base (frozen at 26); new modules go in a sub-package per CODEMAP |
| Parallel ledgers | `lint-debt.json`, `allowlist-before.json`, `CODEMAP.md` | Shared append files | Keep both sides, then re-run `ratchet_check.py` |

## Open items

None blocking. Follow-ups (not this slice): Extract Function on `preflight` and `_emit_preflight_result` to clear their lint debt; CONFIG-EXPLICIT C2 folding steps 1 to 3 onto the gate.
