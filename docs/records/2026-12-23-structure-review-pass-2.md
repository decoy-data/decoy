# Structure review, pass 2 (2026-12-23)

Status: record

A read-only maintainability review of the engine and the CLI, run early for row STRUCTURE-REVIEW.
It is the second engine pass (the first is the engine record of 2026-11-25, findings TNR-01 to
TNR-11) and the first CLI pass. No code changed. Line counts are from engine `2e1a8bd` and CLI
`22d343a`. Savings are estimates. No test was run, and no proposed merge was checked for behavior
differences between the two copies it would join.

This record lists each finding, the roadmap row that already plans it, and the rows added for the
findings that had none. Paths: `E:` is `decoy-engine/src/decoy_engine/`, `C:` is `decoy/src/decoy/`.

## 1. Findings already planned

| Finding | Evidence | Planned in |
|---|---|---|
| One masking strategy is described in about ten places | `E:execution/native/_operator_params.py` (14-branch resolver), `_operator_step.py` (20 `isinstance` checks), two config-rejection chains, `E:execution/_sequential_native_ops.py` | TNR-DESCRIPTORS, ENGINE-ARCH finding 2 |
| One generated column kind is built up to three times | `E:generators/columns.py`, `E:generation/synthesize.py` (`_generate_column`), `E:generation/_column_streams.py` (`make_column_stream`) | GEN-ONE-DRAW, GEN-PER-COLUMN-REST, GEN-LEGACY-RETIRE |
| A 45-keyword run signature forwarded with `**locals()`; the route is a pair of strings | `E:execution/_pipeline.py`, `E:execution/pipeline/_plan_run.py`, `E:execution/_pipeline_routing.py` | TNR-PLAN, ROUTE-RULES, ROUTE-SET, PRE-FREEZE (E2c), KILL-SWITCH-RETIRE |
| The full-frame run and the sequential run are one algorithm written twice; the sequential native seam is spliced into ten pandas handlers | `E:execution/_pandas_adapter.py` (`run`), `E:execution/_sequential.py` (`run_sequential`), `E:execution/_sequential_native.py` | SEQ-RETIRE, FF-NATIVE-SEAM, FF-ARROW, TNR-LIFECYCLE |
| `execution/` files split to hold the size cap, with re-export shims and lazy imports | 89 engine modules say so in their docstring | TNR-ROUTES, row 54 H-1 E7, maintenance candidate Package H |
| The legacy chunked entry keeps a mode flag alive | `run_native_or_oracle_chunked`, `enforce_schema_rule` in `E:execution/native/_chunked_entry.py` | STRUCTURE-REVIEW (end-state gap G19) |
| The native companion loader is written four times | `E:execution/native/_crypto_ext.py`, `_index_ext.py`, `_group_key_ext.py`, `_fpe_ext.py`, `_companion_status.py` | corrective theme "Companion presence and silent fallback" (engine native) |
| The memory limit is derived four ways | `E:execution/out_of_core/_budget.py`, `_memory_estimate.py`, `_reorder_budget.py` | ROUTE-SET (G32, one memory budget), BOUNDED-PRICE |
| Shadow coordinator branches, drivers and operator Protocols that only tests reach | `E:execution/physical/` | SEAM-EXPLAIN, maintenance candidates C4 and C5 |
| Detector functions are a table written as code | `E:detection/detectors.py` (920 lines, 25 `detect_*` functions) | TNR-REDACT-CATALOG |
| Two custom-provider tables; `register_faker_provider_v2` has no caller | `E:internal/faker_setup.py`, `E:providers_v2/_faker_adapter.py` | maintenance candidate D13; inbox item of 2026-11-22 (freeze-surface audit) |
| Eleven packages in one import cycle, `profile` and `profiling` among them | function-local imports in `E:profile/` and `E:profiling/` | ENGINE-ARCH finding 3, PROFILE-NATIVE |
| `train_and_evaluate` is one 307-line function | `E:profiling/model_pack/trainer.py` | TNR-LIFECYCLE |
| Task and review history in comments and docstrings | both repos | row 24zl PROP-GUARDS (comment-history guard), maintenance candidate Package F |
| `anonymize/` has no caller | `E:anonymize/` | not a finding: row ANON, built and held until after 1.0 |
| CLI files sit at the 800-line cap | 13 files at 750 to 798 lines | rows 46, 47 and 53 (H-1), corrective theme "File size and structure" (CLI) |
| The CLI reverses tokens with a per-value Python loop | `C:cli/tokenize.py` | DETOKENIZE-ARROW |

## 2. Findings with no row before this record

Each has a new row in [the health group](../roadmap/groups/health.md).

| Finding | Evidence | New row |
|---|---|---|
| The per-table rewrite pass of the out-of-core route exists twice. The two modules import each other so that test patches reach both. `StreamFkJoiner.iter_join_rows` and two reorder-ledger functions have no production caller | `E:execution/out_of_core/_stream_driver.py` (`stream_table`, 457 lines, 26 parameters), `_rewrite_pass.py` (`_stream_table`, 258 lines, 23 parameters), `_runner.py`, `_stream_join.py`, `_reorder_budget.py` | TNR-OOC-PASS |
| `compile_plan` writes its check sequence twice and the check-name list three times. `check_nested_columns` runs but is in no list, so `checks_passed` does not name it | `E:plan/_compile.py` (673 lines) | TNR-CHECK-TABLE |
| Three post-mask check stacks. "A child key resolves to a parent" is written in all three, and the source-to-output leak check in two | `E:validation/post/`, `E:validators/`, `E:verification/postmask/` | TNR-POSTCHECK-ONE |
| The reason catalog declares each of about 1,600 codes three times. About half the summaries repeat the code. Several files are alphabetical cuts (`_part1.py` to `_part3.py`) | `E:reasons/` (73 files, about 10,600 lines) | TNR-REASON-CATALOG |
| Three stage-folder classes with the same methods, and three identical close-once file-descriptor holders | `E:fileaccess/_local.py`, `_output.py`, `_scratch.py`, `_durable.py`, `_local_chain.py` | TNR-STAGE-DIR |
| Private engine code with no production caller, hand-written check digits beside the checksum registry, and modules filed in the wrong package | section 3 | TNR-DEAD-PRIVATE |
| The CLI holds a second publication mechanism that mirrors the engine's file-access recipe. The delivery sink branches on the stage kind after open | `C:_atomic.py`, `C:_atomic_batch.py`, `C:_private_file.py`, `C:cli/io/_batch.py` (about 2,400 lines); `C:cli/io/_delivery.py` | TNR-CLI-PUBLISH |
| `RunContext` is one mutable object of about 105 fields, set from 8 modules. `decoy.mask` repeats the run sequence by hand. The validated config is dumped to a dict and probed again | `C:cli/run/_context.py`, `C:cli/run/_flow.py`, `C:api.py` (`mask`, about 260 lines) | TNR-CLI-RUN-STATE |
| Command bodies of 200 to 500 lines, 223 `raise typer.Exit` sites, five local `_emit_error` copies, and a 760-line `__main__.py` that patches copied Click commands | `C:cli/fit/_command.py`, `C:cli/tokenize.py`, `C:cli/unmask.py`, `C:__main__.py` | TNR-CLI-COMMANDS |

## 3. Scope of TNR-DEAD-PRIVATE

Private names only. Each was checked with a search of the engine, the CLI and the platform source.

- `load_pack` and `predict_column` in `E:profiling/model_pack/trainer.py`: test-only. `load_pack`
  loads a model file without the signature check that `loader.py` enforces.
- `run_pii_detection` on `walk_dataframe`, with `E:profile/_pii.py`: no caller passes it.
- `PandasExecutionAdapter.run_sequential` and the marker class `NativeOffPandasAdapter`.
- Delegate modules: `E:kernel/_canonicalize.py`, `E:signed_evidence/_canonical.py`,
  `E:generation/pool/_capacity.py`.
- Check digits written by hand beside `E:checksums.py`: `_luhn_check_digit` in
  `E:transforms/fpe.py` and `E:providers_v2/identifiers/_cusip.py`, and the copies in
  `E:detection/_validators.py`.
- Misfiled modules: `E:_capacity/adapter_tables.py` (the reason adapter's exception table) and
  `E:_safe_text/_resource.py` (the out-of-memory and disk-full classifier).

## 4. Left for triage

Three findings need a decision from the owner and are in the [inbox](../roadmap/inbox.md), not in a row:
public engine names with no caller (a removal after 1.0 is a 2.0 break), which repo owns the CSV
target writer, and the two quarantine sinks.

## 5. Not covered

`E:publication/`, `E:delivery/`, `E:safe_output/`, `E:records/`, `E:subset/` beyond its preflight,
`E:verification/canary/`, `C:lang/` and `C:cli/library/` were skimmed only.
