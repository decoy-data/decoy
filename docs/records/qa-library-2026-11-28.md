# QA run: local record library and job logs (CLI group 12)

Status: record

Checklist: [docs/qa/cli-v1-checklist.md](../qa/cli-v1-checklist.md), group 12 (LIB-01 to LIB-10), at commit `4ec3646e`.

## Run

| Field | Value |
|---|---|
| Date (UTC) | 2026-11-28 |
| Tester | Claude QA agent (orchestrator-launched, low priority) |
| CLI version (`decoy --version`) | 0.1.0 (source head `4ec3646e`, run as `python -m decoy` from the lock-faithful node venv, not a release bundle) |
| Engine version (the runtime's `decoy_engine.__version__`) | 0.28.5 |
| Bundle and `SHA256SUMS` digest | none. No signed bundle exists before REL-GATE G3 |
| Platforms | macos-arm64 (Mac mini), linux-x86_64 (GCP spillover VM `decoy-test-6` for the full pass; Dell WSL2 for the SIGINT timing probe). linux-aarch64 and windows-x86_64 not run |
| Native companion | absent on every node (each run prints the "No compiled kernel ran" warning) |
| Fixture project | `decoy project new qa-proj` with `mask-basic` (200 rows: `id` hash, `code` fpe digits, `contact` and `note` redact, `amount` passthrough) and `mask-big` (the same shape over 200,000 generated rows). All values are made up: `qaid0001`, `qamark0001@example.invalid`, 9-digit numbers. `QA_SECRET` was 48 random bytes, passed as `--mask-secret env:QA_SECRET`. The harness (shell and Python) was untracked and is not committed |

## Group readiness

The group has no open 1.0 row (`docs/roadmap/groups/library.md`: "None. Row 36 moved to 1.1"). Rows 34, 35 and 37 are closed. Rows 39 and 40 shipped on 2026-11-20 (CLI #215, #219).

| Row | State on the run date |
|---|---|
| 30 | 1.x (SCAN-LIB, scan snapshots) |
| 34 | closed (L1b store) |
| 35 | closed (L1c fsck) |
| 36 | NOT STARTED, 1.1 |
| 37 | merged (evidence CLI #309, run-result CLI #367) |
| 38 | 1.x (sample-run records, scratch lifecycle) |
| 39 | merged (CLI #215, `list`, `show`, `diff`, `ref`) |
| 40 | merged (CLI #219, `prune`, `clean`, `export`) |
| 41 | 1.x (progress sink wiring) |
| 42 | 1.x (job logs) |

## Results

Exit observed is the code the command gave. A check with several commands lists one code per command, in order. `Platform` names the lanes that ran. Commands are shortened: `decoy` is `python -m decoy`, `LIB` is the library root, `QA` is `--mask-secret env:QA_SECRET`.

| Id | Command (as run) | Exit observed | Platform | Result | Notes (value-free) |
|---|---|---|---|---|---|
| LIB-01 | a Python writer storing evidence records in a loop through the library API, SIGKILLed after 0.35 to 1.6 s, 30 rounds; then `decoy library fsck --library KL`, `decoy library list --library KL --json`, `decoy library fsck --library KL --repair`, `decoy library fsck --library KL` | none, 4, 0, 0, 0 | macos-arm64, linux-x86_64 | pass | no torn record: fsck reports no `object_corrupt` over 10,799 records (Mac) and 210 records (Linux). The store opens and lists. Leftover temp files: 5 (Mac), 1 (Linux), none reported by fsck. Before repair fsck exits 4 on the index only (`index_stale` on Mac, `index_corrupt` on Linux). `--repair` rebuilds it in one pass. A SIGKILL leaving `index_corrupt` is odd for SQLite (see observation O-LIB-1) |
| LIB-02 | `decoy run mask-basic QA` (success), `decoy run bad QA` (missing source), `decoy run mask-basic QA --no-such-flag`, `decoy run mask-big QA` with SIGINT at 2 s, the same with SIGKILL at 2 s; `find .decoy/scratch` after each | 0, 1, 2, 130 (Mac) or 3 (Linux, see O-LIB-2), -9 (killed) | macos-arm64, linux-x86_64 | pass | no `.decoy/scratch` folder exists after any of the five exit paths, and no run folder is left half written after SIGINT (`out/mask-big` holds only `PIPELINE`). The sample-run scratch path is not built (row 38, see LIB-06), so the scratch lifecycle for `--sample` is not exercised. Windows lane blocked (rows 6, 89) |
| LIB-03 | flip one byte in one stored record file; `decoy library fsck`; `decoy library list`; `decoy library show <corrupt id>`; `decoy library show evidence/latest`; `decoy library fsck --repair`; `decoy library fsck` | 4, 0, 3, 0, 0 (Mac) or 4 (Linux), 0 (Mac) or 4 (Linux) | macos-arm64, linux-x86_64 | pass | the check names the record: `finding object_corrupt library/objects/xx/yyyy.json`, exit 4. `list` still lists every row, including the corrupt one, from the index with exit 0. `show` of the corrupt record exits 3 with `record_corrupt`; `show` of any other record exits 0. `--repair` quarantines the record and rebuilds the index. The checklist says "degraded mode": no degraded notice appears, because degraded mode in the docs means a lock or network-filesystem fault, not a corrupt record. On Linux the corrupt record was one a ref named, and one repair pass left `ref_dangling` and exit 4: see QA-LIB-1. The check text is now implemented, so "Not built." is stale |
| LIB-04 | none | none | all | 1.x | row 36 (scan snapshots on the library) is NOT STARTED and 1.x. No command to run |
| LIB-05 | `decoy run mask-basic QA --evidence-out ev1.json --json`; `decoy run mask-basic QA --json`; `decoy library list --kind evidence --json`; `decoy library list --kind run-result`; `decoy library show <evidence id> --json`; `decoy library show <result id> --json`; `decoy library fsck` | 0, 0, 0, 0, 0, 0, 0 | macos-arm64, linux-x86_64 | pass | each run's `--json` carries `library: {status: stored, evidence: <id>, result: <id>}`. One `evidence` and one `run-result` record per run, listed and shown. The stored evidence payload equals the `--evidence-out` file (compared as parsed JSON). fsck is clean (6 records). Files are mode 0600 and folders 0700 on both platforms. The check text is stale ("Not built.") |
| LIB-06 | `decoy run mask-basic QA --sample 5 --json`; `decoy library list --kind sample-run` | 1, 0 | macos-arm64, linux-x86_64 | 1.x | row 38 is 1.x. The hidden flag answers `--sample is not available yet` with exit 1 and `status: error`. No `sample-run` record exists. The refused call leaves an empty `.decoy/scratch` folder (0700) behind |
| LIB-07 | `decoy library list` (also `--kind`, `--pipeline mask-basic`, `--since 2020-01-01`); `show evidence/latest`; `show evidence/latest~1 --json`; `diff evidence/latest~1 evidence/latest`; `diff run-result/latest~1 run-result/latest --json`; `diff evidence/latest run-result/latest`; `ref evidence/qa-keep <id>`; `ref evidence/qa-keep`; `ref evidence/BAD_NAME <id>`; `export -o export.jsonl`; marker sweep | 0 for every list, show and the first two diffs; 1 (diff across kinds); 0, 0; 1 (ref name invalid); 0 (export); sweep 1 | macos-arm64, linux-x86_64 | pass | all commands work on the evidence and run-result records from LIB-05. Records of LIB-04 and LIB-06 do not exist yet, so only those two kinds were covered. The diff across kinds is refused with a clear error. `ref` sets, reads back and refuses an invalid name with `ref_name_invalid`. The export is mode 0600 and holds 7 or 8 lines (header plus records). Sweep over the export, the list JSON, the show and diff output, both run JSON documents, the run card and stderr, and the rdiff JSON: exit 1 (no match). Sweep sanity: a file with a planted marker gives exit 0 |
| LIB-08 | `decoy library prune --keep-last 1` and `--yes` on fresh records; then 4 evidence records aged 5 h through the record API (one named by a ref, one linked from an aged run-result, two unreferenced): `decoy library prune --kind evidence --older-than 1h` and `--yes`; `decoy library clean` and `--yes` with a scratch file and a file outside the library | 0 for every call | macos-arm64, linux-x86_64 | pass | fresh records are all "younger than an hour": 0 deleted, as documented. For the aged set the preview says "2 to delete, 2 kept by a ref or a link"; `--yes` deletes exactly the two unreferenced ones. The ref'd record and the record another record links to are kept. fsck is clean afterwards. `clean` previews, then `--yes` removes the scratch folder; the outside file and all records stay |
| LIB-09 | `decoy run mask-big QA` in a pty (`script`); `decoy run mask-big QA`; `decoy run mask-big QA --json` | 0, 0, 0 | macos-arm64, linux-x86_64 | 1.x | row 41 is 1.x. Observed anyway: in a pty the run shows a spinner with phase names and a rows-per-second figure; with no tty stderr holds only the one native-kernel warning; under `--json` stdout is one JSON document. The surface appears to be built (`src/decoy/cli/run/_progress.py`), so the check text is stale. Not counted as a pass because the row is 1.x |
| LIB-10 | `ls .decoy/logs` after runs; `decoy library fsck`; `decoy library path` | 2 or 1 (ls), 0 or 4 (see note), 0 | macos-arm64, linux-x86_64 | 1.x | row 42 is 1.x. No `.decoy/logs` folder exists after any run. No job log to read or sweep. On Linux the last fsck exited 4 because of the dangling ref from LIB-03 (QA-LIB-1), not because of logs |
| LIB-all | any | none | windows-x86_64 | blocked | Windows cells wait on rows 6 and 89 |
| LIB-all | any | none | linux-aarch64 | blocked | no linux-aarch64 node is available to `vm-run` |

Counts (per check, a check passes only if it passed on every lane that ran): 10 checks. 6 pass (LIB-01, 02, 03, 05, 07, 08), 0 fail, 0 blocked as a whole check, 4 on 1.x (LIB-04, 06, 09, 10). Two platform cells (windows-x86_64, linux-aarch64) are blocked. QA-LIB-1 is a confirmed defect found by LIB-03 whose check still passes, because the check wording (name the record, keep listing the rest) holds.

## Findings

### QA-LIB-1: one `decoy library fsck --repair` leaves a ref to a record it just quarantined, so fsck still exits 4

- What fails: `decoy library fsck --repair` on a library where a ref (`decoy library ref evidence/keep <id>`) names a record whose file is corrupt. Expected (docs/library.md, "Commands"): `--repair` quarantines the corrupt record and "removes refs to missing records", leaving a clean library. Actual: the first `--repair` reports `object_quarantined` and `index_rebuilt`, then `finding ref_dangling` and exit 4. A plain `fsck` after it still exits 4. A second `--repair` prints `ref_removed` and the library is then clean (exit 0, one `link_dangling` warning).
- Repro: `decoy project new p`, run `mask-basic` once, `decoy library ref evidence/keep <evidence id>`, flip one byte in that record's file under `.decoy/library/objects/`, then `decoy library fsck --repair` and `decoy library fsck`. Seen on macos-arm64 (twice, in the full pass and the targeted probe) and on linux-x86_64.
- V1 bar: NOT V1, because no record is lost and nothing leaks. The library works and the second repair finishes the job. It is a repair that needs two runs, only when a ref names the corrupt record.
- Root cause: `src/decoy/cli/library/_fsck.py`, function `repair`. The set of "missing" records that decides which refs to remove appears to be read before the corrupt record is moved to quarantine, so the ref to it is still valid at that point. The next step to confirm: read the order of the quarantine, ref and index steps in `repair`.
- Remediation: build the missing-record set after the quarantine step (or run the ref pass again after it) so one `--repair` leaves a clean library. Regression test: a library with a ref to a corrupt record; after one `repair`, `check` reports 0 findings. Size S (under 50 lines).
- Slot: 1.x row
- Status: open

## Observations (not confirmed failures)

- O-LIB-1: after 30 SIGKILLed writers the Linux library had `index_corrupt` in `index.sqlite` (the Mac had `index_stale`). Records were intact and `--repair` fixed it. SQLite with default settings should survive a killed process, so a corrupt index after a plain SIGKILL deserves a look at how the index file is opened and whether fsck reads it while a hot journal exists. It did not break the check, because the index is a rebuildable cache. Seen once on Linux. Next step: repeat the kill loop 5 times on Linux and count `index_corrupt` against `index_stale`.
- O-LIB-2: in the full pass on the GCP VM, SIGINT at 2.0 s ended `decoy run mask-big` with `error: run failed (ParserError)` and exit 3 instead of exit 130 and a `cancelled` record. The same probe on the Mac (8 delays, 7 give 130; the 0.15 s delay is killed by Python before `decoy` loads), and on the Dell (8 delays, 6 give 130, two killed during Python start) never reproduced it, and every run that was cancelled stored a `cancelled` run-result. The likely cause is a SIGINT landing inside the pandas CSV tokenizer on a loaded VM. Not confirmed, so it is not a finding. Next step: loop SIGINT over a fine delay grid (0.4 to 2.5 s in 0.1 s steps) on the GCP VM.

## Blocked checks

- Windows cells (all of LIB-01, 02, 05, 07, 08): wait on rows 6 and 89, per the checklist rule.
- linux-aarch64 cells: no node.

Checklist corrections for the owner of the checklist (not edited here):

- LIB-03, LIB-05, LIB-07, LIB-08: drop "Not built." The commands exist and passed. LIB-03's "degraded mode" wording does not match the behaviour (a corrupt record does not put the library in degraded mode; `list` reads the index).
- LIB-09: the progress display exists. Row 41 is still in the 1.x table, so the check stays 1.x.
- LIB-04, LIB-06, LIB-09 and LIB-10: add the **1.x.** marker to LIB-06, LIB-09 and LIB-10 and mark them with their rows (38, 41, 42), as LIB-04 is today.
