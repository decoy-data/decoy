# CLI QA run: exit codes and the output contract

Status: record

Checklist: [docs/qa/cli-v1-checklist.md](../qa/cli-v1-checklist.md), group 11, at commit `914370b7`.
Group 5 (mask run) was not run: its readiness line includes row 90, which is still open.

## Run

| Field | Value |
|---|---|
| Date (UTC) | 2026-12-26 |
| Tester | CLI QA pass |
| CLI version (`decoy --version`) | decoy 0.1.0 |
| Engine version (the runtime's `decoy_engine.__version__`) | 0.28.22 |
| Bundle and `SHA256SUMS` digest | none: no bundle was built or installed |
| Platforms | linux-x86_64 (all checks); macos-arm64 (EXIT-02, plus some extra leaf cells) |
| Native companion | absent on linux-x86_64; every masking run passed `--no-native` on both platforms |
| Fixture project commit or archive digest | none: made at run time by throwaway driver scripts |

### Deviations from the conventions

1. No signed bundle exists yet, so the installed `decoy` script of a source environment was used.
   Every pass carries the "passes only from source" caveat.
2. EXIT-02, code 5: the check asks for a `mask-big` run refused for capacity. `--max-memory` sets the
   out-of-core budget only, so it does not refuse that run (400,000 rows with `--max-memory 1MiB`
   exited 0). Code 5 was produced instead with a generate table of 2,000,000,000 rows and a
   `unique` faker column (`generation_budget_exceeded`).
3. EXIT-03 and EXIT-06: the forced exception came from an import hook on `PYTHONPATH` that raises
   when `decoy_engine.plan` is imported, in place of a separate scratch runtime.

## Group readiness

A row that has left its group file is closed.

| Row | State on the run date |
|---|---|
| 17 | closed (not in a group file) |
| 24a | closed ([shipped log at the history tag](https://github.com/decoy-data/decoy/blob/docs-history-2026-12/docs/RECENTLY-SHIPPED.md)) |
| 24zf | closed ([shipped log at the history tag](https://github.com/decoy-data/decoy/blob/docs-history-2026-12/docs/RECENTLY-SHIPPED.md)) |
| 61 | closed (shipped log) |
| 62 | closed ([shipped log at the history tag](https://github.com/decoy-data/decoy/blob/docs-history-2026-12/docs/RECENTLY-SHIPPED.md)) |
| PRE-FREEZE | closed (shipped log) |

## Results

| Id | Platform | Exit observed | Result | Notes (value-free) |
|---|---|---|---|---|
| EXIT-01 | all | none | blocked | RC check (row 93): needs the release head and the signed candidate |
| EXIT-02 | linux-x86_64 | 0, 1, 2, 7, 3, 4, 5, 130 | pass | 130 during a plain run, a `--chunked` run and at a prompt; no target or scratch left. Code 5 by deviation 2 |
| EXIT-02 | macos-arm64 | 0, 1, 2, 7, 3, 4, 5, 130 | pass | same results |
| EXIT-03 | linux-x86_64 | 3 | pass | `internal error (RuntimeError)`, the `--verbose` hint, no traceback; `--json` carries `internal_error` |
| EXIT-04 | linux-x86_64 | various | fail | six `library` commands have no `--json` |
| EXIT-05 | linux-x86_64 | various | fail | the `library` commands have no `--quiet`. Every command that takes `--quiet` wrote nothing to stdout (`ci check` to stdout is exempt) |
| EXIT-06 | linux-x86_64 | 3, 3 | pass | `DECOY_DEBUG=1`: raw traceback only. `--verbose`: summary line, row-data warning, traceback |
| EXIT-07 | linux-x86_64 | 0 | pass | no `WORKFLOW_*` code in `decoy explain`, in any topic it prints or in captured output. Printed reason codes are not `explain` topics |
| EXIT-08 | linux-x86_64 | none | pass | GATE-11, REV-11 and an engine refusal under `run --json`: no marker or secret; sweep of 14 captured files clean |
| EXIT-09 | all | none | blocked | RC check (row 93): needs the REL-GATE snapshots at the release head |

For EXIT-04, `upgrade` and `models install` were run only as refusals: a success needs a version
server or a download.

## Failures

No roadmap row is filed yet for either check.

### EXIT-04: some `library` commands have no `--json`

- Command, exactly as run: `decoy library path --json`, and the same flag on `library clean`,
  `library export`, `library fsck`, `library prune` and `library ref`
- Config: none
- Expected (from the checklist): every leaf command accepts `--json` and writes one JSON object.
  `decoy explain output` also says every command takes `--json`, `--quiet` and `--verbose`.
- Observed: exit 2, `[cli.usage] No such option`
- Roadmap row filed: to file

### EXIT-05: the `library` commands have no `--quiet`

- Command, exactly as run: `decoy library list --quiet`, and the same flag on every other
  `decoy library` command
- Config: none
- Expected (from the checklist): stdout empty and the exit code carries the result
- Observed: exit 2, `[cli.usage] No such option`
- Roadmap row filed: to file

## Other findings (outside the group's checks)

Found while trying failure cases a script would meet. Each was seen twice unless noted.

| Case | Exit | What is wrong |
|---|---|---|
| `demo --out-dir` naming a file, or a path under a file | 3 | `internal error`; a bad path is an input error (1) |
| `schema --output` into a missing folder or under a file | 3 | `internal error` with no path or reason |
| `run --evidence-out` under a file or in a read-only folder | 3 | `delivery_side_file_busy` says another run holds the file; no other run exists |
| `run --all --json` with one broken pipeline | 1 | the failed pipeline's record has no name or path |
| `library fsck` or `library list` with `--library` naming a missing folder or a file | 0 | reports an empty, clean library |
| any command with its stdout closed by the reader (`head -c0`) | 1 | exit 1 means input error; `run --json` had already published its output |
| any command with stdout on a full device | 3 | `internal error (OSError)`; `run` had already published its output |
| `run` or `validate` on a zero-byte CSV source | 1 | the message says `source not parsed (Exception)` and does not say the file is empty |

Behaved as documented: a missing or unreadable source (1), a YAML syntax error (1), an unset
secret (1), a full disk under `out/` (3, nothing published), a full disk under `.decoy/` (0 with
`library_write_failed`), a failed `--result` write (0 with a warning), and `run --all` exit codes
for one failing pipeline (1 and 3).

Seen once: under a cgroup memory cap of 450 MB or 380 MB, a 400,000-row run with two `shuffle`
columns was killed by the kernel (SIGKILL) and did not exit 5. SIGTERM during a run ends the
process by signal and leaves no target or scratch.

## Blocked checks

- EXIT-01 and EXIT-09: release candidate checks (row 93).

## Checklist corrections owed

- EXIT-02: name a trigger for code 5 that works, such as a generate table over the memory budget.
- EXIT-04 and GATE-11: `validate` and `validate config` refusals under `--json` are a findings
  object (`command`, `status`, `config`, `messages`, `checks_run`) with no top-level `error` key,
  by design (`src/decoy/cli/validate.py`). `validate preflight` uses `status: "fail"`.
- RUN and DLV: DLV-12 expects exit 1 for an engine refusal. `fpe_unencryptable_value` exits 3, as
  RUN-04 expects. DLV-12 should name the refusal it means.

## Summary

- Checks: 9. Passed: 5. Failed: 2. Blocked: 2. Not run: 0.
- Group verdict: fail.
- Marker sweep (`python -m scripts.qa.sweep`, fixture markers, over the EXIT-08 captures): clean.
