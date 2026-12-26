# CLI QA run: health group, CI integration and release build (groups 13 and 16)

Status: record

Checklist: [docs/qa/cli-v1-checklist.md](../qa/cli-v1-checklist.md), groups 13 and 16, at commit `914370b7`.

## Run

| Field | Value |
|---|---|
| Date (UTC) | 2026-12-26 |
| Tester | QA pass |
| CLI version (`decoy --version`) | decoy 0.1.0 |
| Engine version | 0.28.22 (lock commit `f778a2d1`) |
| Bundle and `SHA256SUMS` digest | none: no bundle was built or installed |
| Platforms | macos-arm64 and linux-x86_64 |
| Native companion | absent |
| Fixture project | made by a driver script in temporary folders, one folder and one `DECOY_HOME` per experiment |

### Deviations from the conventions

1. Group 13 ran through the `decoy` script of the node's lock-pinned venv (editable install), not a
   signed bundle. Each pass carries the "passes only from source" caveat.
2. Group 13 ran on macos-arm64 only.
3. BLD-01 on the Mac named the test folders (`tests/e2e`, `tests/sentry`, `tests/unit/*`) in place of
   `--full`, because the test router sends `--full` to Linux. The selection is the whole tree.

## Group readiness

A finished row leaves its group file, so a row with no table entry there is closed.

| Row | State on the run date |
|---|---|
| 20b, 24e, 62 (group 13) | closed (no open row in the group files) |
| 5, 5b, 5c, 7, 18, 76 (group 16) | closed (no open row in the group files) |
| 24ze, 46, 53 | Maintenance, do not hold the group |

## Results

| Id | Platform | Exit observed | Result | Notes (value-free) |
|---|---|---|---|---|
| CI-01 | macos-arm64 | 1 | fail | report says `ci.manifest_unreadable`; the message does not name `.decoy-ci.yaml` |
| CI-02 | macos-arm64 | 1, 7 | pass | `findings` for an unknown strategy; then an existing absolute target gives the warnings exit |
| CI-03 | macos-arm64 | 0, 0, 0 | pass | SARIF 2.1.0 validates against the vendored schema; Markdown on stdout; `decoy-ci-report/v1`; report files 0600; sweep clean |
| CI-04 | macos-arm64 | 4 | pass | repo-relative path, line, column and pattern id in JSON, Markdown and SARIF; neither the literal nor its line appears |
| CI-05 | macos-arm64 | 5 | pass | one manifest with a capacity refusal, a broken git index, an invalid pipeline, blocking drift and a warning: 5. Removing the higher one each time gives 3, 1, 4 |
| CI-06 | macos-arm64 | 1 | pass | `target_format_suffix_mismatch`, in the default and pre-commit contexts |
| BLD-01 | linux-x86_64 | none | fail | `gates.sh --full`: every step passed except one test (below); 18995 passed, 1 failed, 111 skipped |
| BLD-01 | macos-arm64 | none | pass | every step passed; 18954 passed, 0 failed, 153 skipped; 2 test workers |
| BLD-02 | CI | none | pass | run 51887750835 on `914370b7`: ruff, pytest, layers-gate, fresh-install-smoke, ci-template-lint and shape-changelog succeeded |
| BLD-03 | linux-x86_64 | none | pass | sentry step 3281 passed, 0 failed, 4 skipped; layers 24 passed |
| BLD-04 | linux-x86_64 | none | pass | the guard sentries are part of the same sentry step |
| BLD-05 | all | none | blocked | RC: needs the D-4 engine tag |
| BLD-06 | all | none | blocked | RC: needs the recorded G3 commit and the signed candidate |
| BLD-07 | all | none | blocked | RC: needs a filled release-readiness instance |
| BLD-08 | windows-x86_64 | none | blocked | Windows: rows 89 and 6 are 1.0.1 |

## Failures

### CI-01: the missing-manifest message does not name the expected file

- Command, exactly as run: `decoy ci check`
- Config: none (no `.decoy-ci.yaml` in the folder)
- Expected (from the checklist): a message naming the expected file
- Observed: exit 1; stderr says the manifest could not be read and shows `(a location, not shown)`
- Roadmap row filed: to file

### BLD-01: one timing test failed in the full Linux run

- Command, exactly as run: `scripts/dev/gates.sh --full --keep-going`
- Config: none
- Expected (from the checklist): no new failing test
- Observed: `tests/e2e/test_run_otel.py::test_dead_collector_keeps_exit_code_and_bounds_exit[black_hole]`
  exceeded its 2.5 s wall-clock allowance. It passed 5 of 5 times alone on the same node, and CI on the
  same head passed, so it is a flake.
- Roadmap row filed: to file

## Other observations from common use

- An invalid manifest (misspelled key, upper-case id, or a pipeline file passed as the manifest) exits 1
  with `ci.manifest_invalid`, prints nothing on stderr and names no field. To file.
- A staged scan outside a git work tree exits 3 with `ci.git_failure`, as `docs/ci-contracts.md` says.

## Blocked checks

BLD-05, BLD-06, BLD-07 are marked RC and BLD-08 is a Windows cell. The checklist already says so; no
correction was made.

## Summary

- Checks run: 10. Passed: 8. Failed: 2. Blocked: 4. Not run: 0.
- Group verdict: fail (rows to file above).
- Marker sweep over the captured output of CI-02 to CI-05: clean.
