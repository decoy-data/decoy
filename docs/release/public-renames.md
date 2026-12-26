# Public renames before 0.1.0

Status: current

The engine split its prototype package into `decoy_engine.detection`, `decoy_engine.profiling` and
`decoy_engine.verification`, and renamed public symbols, config keys, schema strings, events and
reason codes with it. The old-to-new table lives in the engine compatibility contract, section 1,
"Public renames", from the engine release that carries engine PR #730. Until then, see the engine
`CHANGELOG.md`, releases 0.11.0 and 0.17.0.

There is no alias for an old name. The CLI uses only the new names, and
`tests/sentry/release/test_retired_name_residual.py` fails if a CLI source file uses an old one.

## CLI

The CLI renamed these names before 0.1.0. There is no alias for an old name.

| Old | New | What it is |
|---|---|---|
| `--post-validate` | `--check-output` | `decoy run` flag. The old spelling exits 2 as an unknown option. |
| `--post-validate-enforce` | `--check-output-enforce` | `decoy run` flag. The old spelling exits 2 as an unknown option. |
| `post_validation_enforce` | `check_output_enforce` | Key in the `report` object of `decoy run --json`. |
| `decoy.cli.exit_codes.EXIT_USAGE` (value 1) | `decoy.cli.exit_codes.EXIT_INPUT` (value 1) | Python constant for an input failure. The name `EXIT_USAGE` now means 2, a wrong command line. |

The engine keywords `post_validation` and `post_validation_enforce` on `run_pipeline` keep their names.
