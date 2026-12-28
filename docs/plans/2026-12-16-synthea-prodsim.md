Status: plan

# SYNTHEA-PRODSIM: Synthea data in the CLI test suite, and a CLI prod-sim harness

Rules consulted: dev-rules `README.md`, `00-universal.md`, `risk-and-exceptions.md`, `development-loop.md` (PLAN), `testing.md` (Test depth), `reuse-first.md`, `proportionality.md`, `scope-discipline.md`, `config-secrets-and-supply-chain.md` (pinned inputs, licence provenance), `observability-and-resilience.md` (concurrency, safe signals), `performance.md` (timings are records, not targets), `documentation.md`, `workspace-and-vcs.md` (commit messages)

Row: SYNTHEA-PRODSIM, a new row added on 2026-12-16. Date: 2026-12-16. Base: CLI `origin/main` `4a3542c3`. Repos: `C:` is `decoy-data/decoy` (public), `E:` is `decoy-data/decoy-engine` (public), `P:` is `decoy-data/decoy-platform` (private, parked).

## 1. The row

The owner's words (2026-12-16): "the 'prod-sim' work for the decoy CLI might be good to test with synthea data. Like building a test CI/CD pipeline and seeing how it functions when given multiple jobs at a time with varying sizes. And then testing the app using synthea data in the test suite would make sense also, using realistic values (low amount of rows, no huge runs)."

The row has two parts.

- Part A. Synthea in the test suite. A small, realistic multi-table set (linked keys, dates, nulls, messy text) drives end-to-end tests of masking and generation through the real CLI (`decoy run`, and `decoy init` and `decoy scan` where they help).
- Part B. CLI prod-sim. A CI-style harness runs many `decoy run` jobs at once, with mixed sizes (about 1k, 10k and 100k rows), on the Linux test machine test node. It runs nightly or on demand, never per PR.

Update (2026-12-26): the dates in this plan no longer apply. The nightly prod-sim runs now, and QA runs through the first quarter of 2027.

When (decided 2026-12-16): the row is worked after the V1 build is done (build-done date 2027-01-01) and before full QA ends (QA pass 2027-01-02 to 2027-01-15). Both parts land in that window. Part A lands first, early in the QA window, so QA runs with it. B2 alone also waits on engine M3, CLI M5 and the CLI engine pin bump (5.4.1). After that, part B is a standing pre-release check for every 1.x release.
SYNTHEA-PRODSIM is 0.1.0-blocking. Under decision D-2, readiness G0 waits for B2 and the three-night AT-10 soak.

Risk: P0 is R2. It adds optional fields to the engine run result. P1 pins the released engine in the CLI. Parts A and B are R1 test work. Part A gets hot-lane review for masking and FK checks. Any further product change needs its own fix row.

## 2. Guarantee and non-goals

When the last slice is done:

- G1. The CLI suite holds e2e tests that run `decoy run` on a realistic Synthea subset of 10 to 11 linked tables and about 1,500 rows in all. Each test finishes in under 30 seconds on a CI runner, so the tests stay in T1 and in the normal parallel pass (testing rulebook budget).
- G2. After masking, every foreign key that joined in the input still joins in the output. A key that was null stays null.
- G3. Masked data files pass I1's cell rules for each strategy. Every non-null source SSN changes in its own row. The sweep finds no replaced source values in stdout, stderr, the `--json` result or the library run records.
- G4. Two mask runs with the same input and the same mask secret give byte-identical data files. A run with another secret changes every keyed column.
- G5. Generation from the subset's schema keeps the table set, the column names and types, and the FK shape: every generated child key exists in its generated parent. Two runs with the same master key give byte-identical files.
- G6. One prod-sim command runs a fixed job list on the Linux test machine, serial first and then N jobs at once. Per job it reports the exit code against the expected one, whether the concurrent output equals the serial output, the wall time and the peak RSS. It fails when any check fails.
- G7. In prod-sim, each memory cell is a linked job that `auto` routes to `sequential`, run in a `systemd-run` scope with a known `MemoryMax`. It exits 0. Its stderr carries the M5 notice line, and the line's host limit equals the scope's `memory.max`. This is the merged engine contract (`E:docs/plans/2026-12-14-memlimit-csv-once.md:26` and `:38`): a linked auto sequential job whose fit is unproven runs, and with a known host limit it sends one value-free notice before masking starts. Prod-sim has no refusal cell (section 5.4.1 says why).
- G8. In prod-sim, concurrent jobs do not share a run folder, a run id, a temp file or a library record. `decoy library fsck` passes after every burst, and no job leaves files in its temp folder.
- G9. Prod-sim runs nightly on the Linux test machine and on demand, and is a row of the release-readiness template for 1.x releases.

Non-goals:

- Huge runs. No job is over about 100k rows in all. The 1M to 100M characterization belongs to PERF-GUIDE and A-2.
- Platform prodsim. Release gate "B-11 prodsim rebuild" (`docs/roadmap/release-gates.md:43`, Platform V1, parked) is out of scope. Section 5.5 says how this differs.
- New product features. Parts A and B test existing features after P0 publishes the route evidence. A defect it finds becomes its own fix row, judged by the V1 bar.
- Timing targets. Timings are recorded and compared night to night. They do not fail a run: a target needs a defined workload and baseline first (performance rulebook). A later row may add one from the recorded nights.
- Generating Synthea data. There is no Java on the development machine and no need for it; the pinned public sample is enough.
- GCP and the development machine. No GCP VM and no development machine process runs a test or prod-sim job in this row (owner rules).

## 3. Established solutions

Searched 2026-12-16: the CLI repo, the engine repo and its local branches, the platform repo, `~/bin`, and the vault node directory. Section 12 lists what each source gives and what is left.

| Need | Established answer | Use here |
|---|---|---|
| Realistic linked health data with a free licence | Synthea sample CSV bundles (MITRE, Apache-2.0). The CSV data dictionary on the Synthea wiki gives each table's keys. | The pinned item `synthea-csv-apr2020` in `docs/qa/corpus/manifest.toml`. |
| A small subset that keeps every FK | A dependency-closed prefix: take a fixed set of root rows, then a child row only when each of its non-null parents is in. This is the usual subsetting method (Jailer, `pg_sample`, and Decoy's own `decoy subset`). | Port the closure from `P:scripts/prod-sim/prodsim_data/expand.py` (its "partial replica" path) and the table registry from `P:.../registry.py`. |
| Leak checks over every output | The QA invariant I1 (cell rules per strategy) and the needles sweep (`scripts/qa/sweep.py`, salted refusal set, whole-token match). | Reused as they are. |
| Join, repeat, row and schema checks | QA invariants I2 (`i2_foreign_keys.check_fk`), I3 (`i3_repeat.compare` with `PROMISES`), I4, I5, I6. | A2 extends I3 with the stable result projection in 5.3. |
| Running one `decoy` process under watch | `scripts/bench/_supervise.py`: own process group, monotonic timing, 100 ms RSS sampling of the whole tree, group kill on timeout, `classify` and `capacity_code`. | Every prod-sim job. B0 renames the module to the public `scripts/bench/supervise.py` (5.7). |
| A memory limit per job | cgroup v2 `memory.max`, set with `systemd-run --user --scope -p MemoryMax=<bytes>` (systemd.resource-control(5)). The engine reads the limit it is under through `kill_ceiling()`, which calls `detect_effective_memory_bytes` (`E:docs/plans/2026-12-14-memlimit-csv-once.md`, section 2.1). | B2 cells. B0 checks that the Linux test machine's WSL user manager can create such a scope. |
| Running on the Linux test machine without spilling | `~/bin/vm-run cli` with `VMRUN_LINUX=1` skips the Mac. `~/.config/decoy/gcp-off` exists (since 2026-12-01), so no GCP VM is in the pool. | Nightly placement (B3), plus the harness's own host check (5.4). |

Custom code that remains: one Synthea subset module (ported), the e2e tests, one prod-sim runner with a job table, and one cron wrapper. Nothing found runs many CLI jobs at once and compares each with its own serial run.

## 4. Facts today

### 4.1 Synthea in the repos

- `C:docs/qa/corpus/manifest.toml` pins `synthea-csv-apr2020`: a GitHub raw URL at commit `84f59805`, licence Apache-2.0, sha256 `4194b18c...6cd38a`, at most 20 MB, shapes `multi-table`, `fk-chain`, `real-world-mess`, `dates`, `heavy-nulls`. `scripts/qa/corpus/fetch.py` downloads it to `~/decoy-qa-corpus/<id>/`, checks the hash on the file on disk before the rename, and never unpacks it.
- `C:docs/qa/beta-program.md:125` to `:127`: nothing from the corpus is "redistributed, committed or quoted in a record". Option D-1 (a) changes this line for one derived subset.
- No corpus copy exists today on the development machine or the Linux test machine (`~/decoy-qa-corpus` is absent on both, checked 2026-12-16).
- `E:tests/unit/detection_verification/_ner_clinical_corpus.py` uses another bundle: the "latest" channel zip, sha256 `9ffed7cd...0250d`. Its distinct description terms (1,266 lines) are committed in `E:tests/fixtures/ner_clinical/clinical_terms.tsv`. The engine `NOTICE` does not name Synthea.
- `P:fixtures/prodsim/synthea-base/` commits that same "latest" zip (8.6 MB; sha256 `9ffed7cd...` checked 2026-12-16) with a manifest. Its row counts: patients 117, encounters 7,841, observations 96,930, procedures 20,804, claims 17,075, claims_transactions 129,916; 18 tables and about 297k rows in all. The "latest" URL moves, so those bytes cannot be fetched again by hash. The apr2020 item can.
- Synthea first and last names carry a numeric suffix (for example `Abram53`). A Faker output therefore cannot equal a source name by chance, which lets I1's marker rule treat Synthea name columns as markers. A0 confirms this on the apr2020 bundle.

### 4.2 Tests and tiers

- CLI e2e tests are in `tests/e2e/` (143 entries, counted 2026-12-16 with `ls tests/e2e | wc -l`). They run the CLI in a subprocess with `tests/child_env.py` and the test secret from `tests/keyed_secret.py`. `tests/run_outputs.py` finds a run's files through `out/<name>/<run-id>/` and `LATEST`.
- The F31 canary harness (`tests/e2e/f31_canary/_harness.py`) plants markers and searches every surface of one command, with home and config folders inside the observed root.
- Tests import the QA tooling by path: `tests/e2e/qa/conftest.py` adds the repo root to `sys.path`, and the `tests/unit/qa/` tests import `scripts.qa`.
- Pytest markers: `serial`, `companion_requirement`, `plain_sink_text` (`pyproject.toml:310`). Opt-in node suites use an environment switch: `DECOY_QA_NODE_E2E=1` (`tests/e2e/qa/_node.py`) and `DECOY_RUN_STREAM_PERF`. Hypothesis is a dev dependency.
- CI: `.github/workflows/ci.yml` runs `pytest tests -m "not serial" -n 4`, then the serial pass, on Python 3.10 to 3.12, on push, PR, a daily schedule (`0 7 * * *`, kept for `certified-profile`) and dispatch. `release-smoke.yml` runs weekly. The CLI has no self-hosted runner.
- Tiers (testing rulebook): T0 own tests per edit, T1 impact-selected per commit (tests over about 30 s leave T1), T2 gate re-run, T3 full suite per merge (`~/bin/decoy-vm-t3`, the Linux test machine first), T4 nightly and before a release.
- Engine CI-E2 (row 3, `docs/roadmap/groups/health.md:15`): engine nightly triggers and the `determinism` job are merged; AT-23-nightly is still open. The engine gate runners `dell-decoy-gate-1` and `-2` run on the Linux test machine for the engine repo only. `gate-vm-watch` may start a GCP runner when both are busy, so no prod-sim job rides on them.

### 4.3 Run surfaces that concurrency touches

- Run folder: `<project>/out/<name>/<run-id>/`. A run id is `<UTC start to microseconds>Z-<8 hex>`, plus 4 more hex per clash (`src/decoy/cli/io/_run_id.py`).
- `out/<name>/LATEST` is swapped under a lock with a 30 s wait (`src/decoy/cli/io/_pointer.py:38`).
- Library records are on by default. The library lock is SQLite `BEGIN IMMEDIATE` on `library/index.sqlite` (`src/decoy/cli/library/_index.py`). A store failure warns and never fails the run, so prod-sim must count records itself. `decoy library fsck` exists (`_fsck.py`).
- MEMLIMIT-REFUSE (`docs/roadmap/groups/run.md:29`; the row still says NOT STARTED). The engine plan is merged: `E:docs/plans/2026-12-14-memlimit-csv-once.md`. Slice state on 2026-12-16: M1 merged (engine #1093, 2026-12-15); M2 is engine #1105, open and in its gate; M3 is being built; M4 and the CLI slice M5 are not started. M5 needs M3 and an engine pin bump in the CLI (`:171`).
- The contract that prod-sim checks (engine plan `:26`, `:38`, `:255` to `:256`, `:288`, `:322`): a linked job that `auto` routes to `sequential` is refused only when a strict lower bound on its memory is over the host or cgroup limit. Otherwise it runs. When the host limit is known, it first sends the notice `fk_sequential_fit_unverified` with the counts `lower_bound_bytes`, `budget_bytes` and `host_limit_bytes`. M5 prints it on stderr as "Memory fit not proven: lower bound {n} bytes, budget {n} bytes, host limit {n} bytes. The run continues." It prints in non-TTY runs and `--quiet` hides it. A forced `execution_mode` gets no check and no notice. The audit job d1 (10M rows, 8 GB) is not refused: its floor is about 2.52 GB, so it gets the notice and the kernel may still kill it (`:38`, `:288`).

### 4.4 Nodes

- the Linux test machine WSL2 (the prod-sim host; the host check in `scripts/qa/prodsim/run.py` refuses any other machine): 26 threads, about 43 GB, vm-run slots 0 to 5, three T3 lanes. User systemd units run there (the gate runners), so `systemd-run --user` should work. B0 confirms it.
- `~/bin/vm-run`: usage `vm-run <repo> <worktree-dir> <command...>` (`~/bin/vm-run:4`). The second argument is a worktree path; vm-run makes the run label from it (`LABEL=w<md5 of path>-<pid>-<time>`). `VMRUN_TIMEOUT_MIN` default 90, stall guard 15 min, exit 124 on stall or timeout.
- Native companion on the Linux test machine: the vm-run and T3 venvs (`venv-engine*`, `venv-cli*`) have no native companion, so native tests skip there. `venv-native-lock` is lock-faithful with the companion (built 2026-11-23, node directory). It is an engine venv; P1 builds the CLI equivalent (5.4).
- The CLI passes the engine route summary to `build_run_result` (`C:src/decoy/cli/run/_result.py`). The engine serializer (`E:src/decoy_engine/run_result/_build.py`) publishes `execution_mode`, `route_reason`, `chunked`, `native` and `sink` under `result.route` in CLI stdout. P0 adds the three backend evidence fields that the summary already computes. Below, `route` paths are relative to the `result` document. `route.native.state`, when present, is informational. `decoy info --json` reports `native_companion`.

## 5. Design

### 5.1 One subset builder

A0 adds one launcher, `scripts/dev/qa-module.sh`. It changes to the checkout root resolved from its own file path and executes `"$PY" -m "$@"` there. Use the node venv interpreter. Both the subset builder and prod-sim load `scripts.qa` from that checkout. The wheel only ships `src/decoy`.

New module `C:scripts/qa/corpus/synthea.py`, standard library only, next to `fetch.py`:

```
fetch.py (sha256 checked)  ->  scripts/dev/qa-module.sh scripts.qa.corpus.synthea subset --tier T --out DIR
    registry: tables, primary keys, FKs with nullability (ported from P:registry.py, checked against apr2020 headers)
    roots: patients ordered by sha256(salt + Id); take the first K
    pass 1, down: keep the encounters of each kept patient (at most E per patient, latest first, per tier),
                  then every clinical row whose PATIENT and non-null ENCOUNTER are kept
    pass 2, up: for every kept row, add each non-null FK parent that is not kept yet
                (organizations, providers, payers); repeat until a pass adds nothing
    output: one CSV per table + subset.toml (tier, source sha256, rows and sha256 per file)
```

The closure is a downward pass from the roots, then an upward parent pass. A0 checks four properties on every tier it builds and in its Hypothesis tests:

- Every root is kept.
- Every capped child of a kept root is kept: each of the first E encounters of a kept patient, and each clinical row that hangs from a kept patient and a kept encounter.
- Every kept parent is referenced by a kept row, or is a root.
- Every non-null FK of every kept row points to a kept row.

The builder exits non-zero and writes nothing when a property fails.

Tables: `patients`, `encounters`, `conditions`, `medications`, `observations`, `procedures`, `immunizations`, `allergies`, `organizations`, `providers`, and `payers` if the apr2020 headers have it. A0 reads the headers and fails closed when a registry column is missing. Claims tables come in only if the apr2020 bundle has them; nothing depends on them.

Tiers:

| Tier | Use | Patients K | Encounter cap E | Total rows (target) |
|---|---|---|---|---|
| `t` | part A test fixture | 12 | 8 | about 1,500 |
| `s` | prod-sim small | 8 | 10 | about 1,000 |
| `m` | prod-sim medium | set in A0 | none | about 10,000 |
| `l` | prod-sim large | set in A0 | none | about 100,000 |

For `m` and `l`, A0 finds the smallest K whose closure reaches the target and writes K into the tier table as a constant. If the apr2020 bundle cannot reach 100k rows, the `l` tier is the whole bundle and the PR says so. No key remapping and no replicas: the platform's replica path is for scale-up, which this row does not need.

Same input and tier give the same bytes. The builder writes to a staging folder and renames it in one step, as `scripts/bench/fixtures.py` does. It reads the zip with the `zipfile` module and never extracts by archive path.

Messy values stay as Synthea gives them: empty `DEATHDATE`, empty `PREFIX` and `SUFFIX`, null `REASONCODE`, date and datetime columns side by side, numbers and text mixed in `observations.VALUE`. Nothing is cleaned.

Tier `t` is committed, so its clinical codes, terms, units and coded answers are replaced by numbered neutral ones (decided 2026-12-26): the sample takes them from licensed catalogues. The number is the place of the value in the order of first use, so equal values stay equal, a code keeps its description and a null stays null. A test on the committed files allows only the neutral forms. Tiers `s`, `m` and `l` are never committed and keep the source values.

### 5.2 Where part A's data comes from (D-1)

D-1 (a), decided 2026-12-16: commit tier `t` under `tests/fixtures/synthea_small/` with the Apache-2.0 licence text (`LICENSE`), a `NOTICE` (MITRE Synthea, the source URL, the bundle sha256, "derived subset, rows selected, clinical codes and terms replaced") and `subset.toml`. A test recomputes each file's sha256 against `subset.toml`, so a hand edit fails. `beta-program.md:125` gets one sentence: the derived test subset is the only corpus data in git. The CLI `NOTICE` gets one line that names the folder.

Why: tests stay offline and reproducible on CI, the Mac, the Linux test machine and the Windows lane. About 1,500 CSV rows is about 300 KB. Apache-2.0 allows redistribution with the licence and notices kept. The engine already commits Synthea-derived terms.

Option D-1 (b): a session fixture downloads the pinned zip through `fetch.py` into `~/.cache/decoy-test-corpus/`, checks the hash and derives tier `t` on first use. It adds network and a GitHub raw-URL dependency to CI, and a first-run cost on every fresh runner. A failed download must fail the tests, never skip them, or they go silent.

Part B needs tiers `s`, `m` and `l`, which are too big to commit. Part B always fetches and derives on the Linux test machine, cached under `~/decoy-qa-corpus/`. That is a node, not CI, so network there is fine.

### 5.3 Part A tests

One folder, `tests/e2e/synthea/`. Its `conftest.py` copies the tier `t` fixture into `tmp_path` (never edits it in place) and adds the repo root to `sys.path`, as `tests/e2e/qa/conftest.py` does.

Mask pipeline `tests/fixtures/synthea_small/mask.yaml`, with documented strategies only:

| Column | Strategy | Why it is here |
|---|---|---|
| `patients.Id` and every FK to it | keyed `hash` | the join must survive |
| `encounters.Id` and every FK to it | keyed `hash` | a second FK level |
| `patients.FIRST`, `LAST`, `MAIDEN` | `faker` | realistic names, with nulls |
| `patients.SSN`, `DRIVERS` | keyed `fpe` | formatted identifiers, with nulls |
| `patients.PASSPORT` | `redact` | the one strategy that does not use the secret |
| `patients.BIRTHDATE`, `DEATHDATE` | `date_shift` | a mostly-null date |
| `patients.ADDRESS`, `CITY`, `ZIP` | `faker` | address fields |
| `encounters.START`, `STOP` | `date_shift` | datetimes |
| description and `VALUE` columns | `passthrough` | not PII; passthrough must be exact |

Checks, each through an existing invariant:

1. I6: exit 0 and the result JSON reports success.
2. I2: `check_fk` for each registry FK, on input and output. Orphans after equal orphans before (zero for a closed subset). Null keys stay null.
3. I1: `check_cells` per column with its strategy's rule. Name columns use the marker rule (4.1).
4. Read every expected data file and row. Apply check 3 with the fixture's expected strategies from 5.3, even when AT-2 changes the run config. Use `i1_leaks.check_cells` with the expected `fpe` rule for `patients.SSN`. It compares each emitted SSN with its own source cell. An unchanged non-null SSN fails on `output-data-files`. Report only the table, column and row. I1 allows a kept cell to contain a replaced city name. It checks each shifted date against its own source date and the configured range. For stdout, stderr, the `--json` result and library record payloads, sweep for all distinct non-null source values from the fixed columns in check 6 plus `patients.PASSPORT`. Record the set size. An empty set fails. Sweep exit 1 passes. Exit 0 (a finding) and exit 2 (read nothing) fail. Part B and AT-9 use the same sweep rule.
5. Run again in a fresh project with the same secret. In `i3_repeat.py`, reuse `compare` for the complete named data-file sets and their SHA-256 digests. Compare only these required fields from each `--json` envelope's `result`: `status`, `exit_code` and `route.execution_mode`. Keep this allowlist in I3 for both A2 and the serial/burst check. Missing fields fail. Equal data and fields must pass with different `invocation_id` and timings, including `elapsed_s`. Change one byte in one data file and require I3 to name that file. This checks `rerun-same-mask-secret`.
6. A third run with another secret. The keyed columns are: `patients.Id` and every FK to it (`encounters.PATIENT` and the `PATIENT` column of `conditions`, `medications`, `observations`, `procedures`, `immunizations`, `allergies`); `encounters.Id` and every FK to it (the `ENCOUNTER` column of the same six tables); `patients.FIRST`, `LAST`, `MAIDEN`, `SSN`, `DRIVERS`, `BIRTHDATE`, `DEATHDATE`, `ADDRESS`, `CITY`, `ZIP`; `encounters.START`, `STOP`. Each must be deterministic (check 5 compares every data file) and must depend on the secret: under the other secret it differs in at least one non-null cell. `patients.PASSPORT` (`redact`) is the only replaced column left out. A test asserts that this list equals the set of replaced columns in `mask.yaml` minus `redact` ones, so a column added later cannot be missed. A strategy that is deterministic but ignores the secret is a product finding with its own row, not a test exception (masking is deterministic for every strategy, decided 2026-12-11).
7. I4 and I5: row counts equal; columns and types equal.

Generation (`-m generate` with `--master-key`): I5 schema equal to the subset's, I4 `check_generate` counts, FK shape (every generated child key is in its generated parent; a parent with no child is allowed) and I3 `generate-same-master-key` byte equality.

Init and scan (best effort, the 2026-12-10 rule): `decoy scan` over the fixture flags at least the name, SSN, address and birth date columns of `patients`. That is a floor, so a new detection is not a failure. `decoy init` writes a marked `.decoy`. Run `decoy validate config` on it and require a nonzero exit with `lang.unreviewed`. Check the proposed mappings against the fixture expectations before resolving each `?` in the test copy. Fail on an unexpected mapping. Validate the reviewed file, run it with the mask secret and apply check 4 to its outputs. Both commands must exit 0.

On CI and in the standard the Linux test machine vm-run venvs the companion is absent. Ordinary Part A `decoy run` subprocesses pass `--no-native`. With `DECOY_QA_NODE_E2E=1`, AT-11 runs the same mask and generate tests in the Linux test machine native CLI venv with the default native invocation. Compare `route.compiled_kernel_ran` to the expected boolean for each fixture's route and strategies in the engine table cited in 5.4. A2 adds the opt-in switch from `tests/e2e/qa/_node.py`.

Size: about 1,500 input rows and at most 3 runs per test. Every test is in the normal parallel pass; none is `serial`.

### 5.4 Part B harness

New package `C:scripts/qa/prodsim/`, not shipped in the wheel, under the CODEMAP "QA tooling" row:

```
scripts/dev/qa-module.sh scripts.qa.prodsim.run --jobs docs/qa/prodsim/jobs.toml --corpus-root ~/decoy-qa-corpus --work DIR --concurrency N --native-venv PATH
  0. host check: the hostname is the configured prod-sim host, cgroup v2,
     the native venv's `decoy info --json` reports a working native_companion; else exit 2
  1. build tiers s, m, l with synthea.py (cached by tier and source sha256)
  2. serial pass: each job once, alone, under scripts.bench.supervise -> reference digests
  3. burst pass: every job again, N at a time, order shuffled with a recorded seed
  4. judge each job: I6 exit, execution route and compiled kernel evidence, I3 compare with its serial run, wall time, peak RSS
  5. judge the burst: the isolation checks below
  6. write results.json (value-free); exit 0 only when every check passed
```

`docs/qa/prodsim/jobs.toml` holds about 18 jobs: mask and generate at `s`, `m` and `l`, CSV and Parquet output, most in their own project and four in one shared project with the same pipeline name. Each row names its expected exit, execution route and boolean `expect_kernel`. B2 rows also name their memory limit, as a multiple of the serial peak (`memory_limit_peaks`). Use the engine strategy-by-route table (`E:docs/plans/2026-12-10-routing-1x.md`, section 2) at the CLI engine pin. Set `expect_kernel = true` if any strategy should run a compiled kernel on that route. Otherwise set `expect_kernel = false` and cite the table entry or coverage limit for that job. At least one `m` or `l` job is marked `uses_scratch = true` (an out-of-core job, which spills to its temp folder; the chunked route writes none). `_judge.py` refuses a job table that has no such job, or a job whose arguments hold `--no-native`.

Native route (the 1.x gate must test what users run). Jobs run under a CLI venv on the Linux test machine that has the native companion, built in P1 the way `venv-native-lock` was (lock-faithful, plus the companion wheel). The harness runs `decoy` from that venv with the vm-run snapshot's `src/` first on `PYTHONPATH`, so the CLI code under test is the candidate's. The host check also confirms that the venv's engine version equals the CLI's engine pin. If P1 finds the `PYTHONPATH` method does not load the snapshot's CLI, P1 stops and reports. `_judge.py` checks each serial and burst result against its row. `route.execution_mode` must match the expected route. `route.compiled_kernel_ran` must be a boolean equal to `expect_kernel`. Record `executed_backends` and `backend_mix` from the same block. Record `native.state` for reference only.

Isolation checks after the burst:

- Every run id is distinct, and each run folder holds only its own job's files.
- In the shared project, `LATEST` names one of the clean runs, and that run's files are complete.
- `decoy library fsck` exits 0 in each project, and the library holds one evidence record and one run-result record per job.
- Each job has its own `TMPDIR` under the work folder, created with mode 0700, and the harness checks the mode before the job starts. After the burst each is empty. A file left behind names its job.
- A job marked `uses_scratch` must have written to its `TMPDIR`: the harness samples the folder while the job runs (with the RSS sample) and records the peak file count. A peak of zero fails the job, so the empty-after check cannot pass on a job that never used scratch.
- The needle sweep reads every job's stdout and stderr, with the refusal-set rule of 5.3 check 4 built per tier.

Results are value-free: job id, tier, mode, exit, expected exit, route, `compiled_kernel_ran`, `executed_backends`, `backend_mix`, native state, digest match, wall seconds, peak RSS bytes, peak scratch file count, reason code, and for B2 cells the notice host limit and the scope's `memory.max`. No cell value, data path or source text. The the Linux test machine keeps the last 30 nights under `~/decoy/prodsim/`.

#### 5.4.1 Memory cells (B2)

The contract comes from the merged engine plan `E:docs/plans/2026-12-14-memlimit-csv-once.md` (lines 26, 38, 255 to 256, 288, 322), not from the CLI roadmap row text.

- Use an acyclic, linked pure-mask job at tier `m` or `l` with `date_shift` on `patients.BIRTHDATE`. Leave fidelity reporting, post-validation and vault collection off. This shape is sequential-eligible and out-of-core declines `date_shift`. Under `auto` it should select `sequential` (`E:src/decoy_engine/execution/_pipeline_routing.py:420-500`). Verify `route.execution_mode` on the Linux test machine with the pinned engine. If no such job reaches `sequential`, stop B2 and report the observed routes.
- Its serial run has no limit. Its burst run is started as `systemd-run --user --scope -p MemoryMax=<bytes> -p MemorySwapMax=0 -- decoy run ...`, with `MemoryMax` at twice the job's serial peak RSS. Swap is off because a job under a limit that is too tight could otherwise swap and pass slowly, without the kill below. The limit read back must be the one asked for. The harness reads the scope's `memory.max` from its cgroup (`systemctl --user show -p ControlGroup` on the scope unit, then the `memory.max` file).
- Require exit 0 and exactly one stderr line starting with `Memory fit not proven:`. Read exactly three decimal integers from that line in order: lower bound, budget and host limit. Allow changes to the surrounding words. The third integer must equal the scope's `memory.max`. The output digest must equal the serial digest. No B2 job passes `--quiet` or forces an `execution_mode`, because either one removes the notice by contract. `_judge.py` refuses a job table that does: a B2 row takes no `args` at all (`--chunked` is the only forced route that the CLI offers), and must expect `sequential`.
- No refusal cell. A refusal needs a strict lower bound over the limit. The engine's M3 tests (engine AT-4, the 104-byte floor fixture in `test_resident_fit_decision.py`) and M4 tests cover it with exact byte counts. A prod-sim refusal cell would need a `MemoryMax` under a floor of a few MB for these tiers, and it would test only that same comparison.
- A SIGKILL or exit 137 is a contract failure only for a job that the contract says to refuse, and prod-sim has none. In a B2 cell a kill means the limit was set too tight: the run fails with the cause `setup: memory limit too tight`, which is never counted as a pass and never filed as a product defect.

### 5.5 How this differs from platform prodsim (B-11)

| | CLI prod-sim (this row) | Platform prodsim, B-11 (parked) |
|---|---|---|
| What runs | `decoy run` processes on one host | the platform service: API, job runner and Postgres in containers |
| Scale | at most about 100k rows per job | "large" and "heavy" tiers, and the A-2 100M characterization |
| Data | one clean subset per tier | clean tier, typed corruption, keyed sentinels |
| Where | the Linux test machine, nightly | GCP VMs (`P:docs/install/prodsim-gcp-run.md`) |
| Proves | CLI concurrency safety and determinism | service scheduling, quotas, container OOM |

B-11 stays with Platform V1. This row ports two modules from the platform toolkit and nothing else (section 12).

### 5.6 Nightly and release use

`~/bin/prodsim-nightly` runs from the development machine cron at 02:00 CST (08:00 UTC): `VMRUN_LINUX=1 VMRUN_TIMEOUT_MIN=120 vm-run cli <path of a clean main worktree> 'scripts/dev/qa-module.sh scripts.qa.prodsim.run ...'`. The second argument is a worktree path; vm-run makes the run label from it (4.4). Both cron and `--now` first require `~/.config/decoy/gcp-off` on the development machine. If it is missing, exit nonzero before any call to `vm-run`, including setup or rebuild calls. The harness's own host check refuses any node but the Linux test machine. Before starting jobs on the Linux test machine, `prodsim-nightly` compares the venv's engine version to the candidate CLI pin. On a mismatch it rebuilds the native CLI venv with the P1 recipe. The host check verifies the rebuilt venv. P1 records the venv path and rebuild command in `10_Projects/decoy/NODE-DIRECTORY.md`. On failure it posts one plain Slack line through `slack-notify.sh`. `node-watch` shows the slot as `prodsim`. `prodsim-nightly --now` is the on-demand form. The vault note `10_Projects/decoy/OWNER-COMMAND-cli-prodsim.md` holds both commands.

For 1.x, the release-readiness template gets one row in gate `G4` (QA on the frozen heads, `docs/release/gates.md:22`): prod-sim on the candidate SHA, exit 0, B2 cells included, evidence the `results.json` path.

### 5.7 Design notes

- New structure: one subset module and one harness package. Each fact has one home: the table registry and tier table in `synthea.py`, the job list in `jobs.toml`, the checks in the existing invariants. The harness adds no second leak, FK or repeat check.
- Pattern followed: dependency-closed prefix subsetting (platform `expand.py`, Jailer, `pg_sample`); supervised child runs (`scripts/bench/supervise.py`, renamed in B0); the opt-in node suite (`DECOY_QA_NODE_E2E`).
- Consumers: `synthea.py` is called by A1 (one derivation of tier `t`) and by B0 on every run. It merges in A0 before B0, which this plan names as its later consumer.
- Public seam: B0 renames `scripts/bench/_supervise.py` to `scripts/bench/supervise.py`, so `supervise`, `classify` and `capacity_code` have a public name. B0 updates every importer in the same PR (`scripts/bench/publish.py`, `scripts/bench/_attempt.py`, `tests/unit/bench/test_supervise.py`, `test_publish.py`, `test_attempt.py`, and the CODEMAP entry), with no alias module left behind (pre-GA hard delete). Prod-sim never imports a private `_` module.
- Imports: `scripts/qa/prodsim/` imports `scripts.bench.supervise` and `scripts.qa.invariants`, both test tooling. It imports no private product module (the rule of both CODEMAP rows). It runs `decoy` only as a subprocess.
- Rejected: a pytest marker for prod-sim inside `tests/`. A burst of 16 jobs is a node run of many minutes, not a test, and it would leave T1 anyway.
- Rejected: replicas with remapped keys to reach larger sizes. No huge runs; the sample is big enough.

## 6. Slices

Order: part A first (A0 to A4), then part B (B0 to B4), so that part B is a release gate before the first release after 0.1.0. Both are merged up to B3. The row closes after three scheduled nights in a row that pass. Each slice is one PR. Sizes are code lines with tests; fixture data is listed apart.

| Slice | Repo | Touches | Tests | Risk | After |
|---|---|---|---|---|---|
| P0 | Engine | Extend `RouteView`, the existing `_route` serializer and the `Route` model in `src/decoy_engine/run_result/`. Copy `compiled_kernel_ran`, `executed_backends` and `backend_mix` from the supplied summary. Use a strict boolean and checked backend tokens. Preserve the summary's empty list and null mix when it has no backend to report. Keep evidence absent for old records and runs without a summary. Update the frozen schema and compatibility fixtures. | Extend the existing run-result tests. Check the serialized fields against true and false summaries. Read an older v1 record without the fields. Dropping a field from a current result must fail the serializer test. | R2 | V1 build done |
| P1 | CLI | After the P0 engine release, bump the exact engine pin and refresh the lock. Build the native CLI venv on the Linux test machine from this lock and the matching companion wheel (5.4). | AT-13 on the pinned candidate. Save the command and the three fields for both runs. | R1 | P0 released |
| A0 | CLI | New `scripts/qa/corpus/synthea.py`: the registry (ported from `P:scripts/prod-sim/prodsim_data/registry.py`, trimmed to these tables and checked against the apr2020 headers), the seeded root order, the closure and caps (ported from the partial path of `P:.../expand.py`), the tier table of 5.1, the staged write, a `subset` subcommand. Cite Jailer and `pg_sample` in the `synthea.py` docstring for the closure method. Add the module to the CODEMAP "QA tooling" row. Add the checkout launcher from 5.1. About 300 lines. | New `tests/unit/qa/test_synthea_subset.py` on tiny hand-made bundles (the `P:tests/prodsim/test_datasets.py` pattern, no real data). Hypothesis properties for any small generated bundle: the four closure properties of 5.1, and the same input gives the same bytes. Cases: a null FK keeps its row; a missing registry column exits non-zero and writes nothing; a wrong source sha256 is refused. Mutations: skip the upward pass (the FK property goes red); drop one root (the root property goes red); keep a parent nothing references (the referenced property goes red). About 200 lines. | R1 | P1 |
| A1 | CLI | D-1 (a): `tests/fixtures/synthea_small/` with the tier `t` CSVs (about 1,500 rows, about 300 KB), `LICENSE`, `NOTICE`, `subset.toml`; one line in the CLI `NOTICE`; one sentence at `docs/qa/beta-program.md:125`. About 120 lines. | New `tests/e2e/synthea/test_fixture_digest.py`: each file's sha256 equals `subset.toml` (walks the toml, not a fixed list), and `LICENSE` and `NOTICE` exist. One re-derivation of tier `t` from the pinned zip on the Linux test machine, diffed with the committed files, recorded in the PR. | R1 | A0; D-1 |
| A2 | CLI | `tests/e2e/synthea/conftest.py`, `tests/fixtures/synthea_small/mask.yaml`, `tests/e2e/synthea/test_mask_synthea.py`: mask checks 1 to 7 of 5.3, the keyed-column list of check 6, the refusal-set rule of check 4, and the opt-in native assertion (`DECOY_QA_NODE_E2E`). About 450 lines. | The file. Fail-before, recorded in the PR: run both AT-2 mutations and both passing controls, the passing and failing repeat controls of check 5, and the empty refusal-set control. The last must fail check 4. One opt-in native run on the Linux test machine (AT-11). | R1 | A1 |
| A3 | CLI | `tests/e2e/synthea/test_generate_synthea.py` and `tests/fixtures/synthea_small/generate.yaml`: the generation checks of 5.3. About 250 lines. | The file. Fail-before: drop one FK from the generate config; the FK shape check goes red. | R1 | A1 |
| A4 | CLI | `tests/e2e/synthea/test_init_scan_synthea.py`: the scan floor and the init round trip of 5.3. About 200 lines. | The file. | R1 | A1 |
| B0 | CLI | Rename `scripts/bench/_supervise.py` to the public `supervise.py` and update its importers (5.7). New `scripts/qa/prodsim/run.py` and `_judge.py`: host check (including the native companion), tier build through `synthea.py`, serial pass, burst pass, per-job judging with `supervise` and the invariants, the route and compiled kernel check, `results.json`. Use the P1 native CLI venv on the Linux test machine and record `decoy info --json` from it in the PR. Add the package to the CODEMAP "QA tooling" row. Run `systemd-run --user --scope -p MemoryMax=1G true` on the Linux test machine and record the output in the PR. About 450 lines. | New `tests/unit/qa/prodsim/test_run.py` with a stub `decoy` script: a job whose burst output differs from its serial output fails; a wrong exit fails; a stub result with `route.compiled_kernel_ran = false` fails on a row with `expect_kernel = true`; a job table with `--no-native` is refused; a job past its timeout is killed with its children and reported; the host check refuses another hostname and a venv without the companion; `results.json` holds no value from the stub's input. Existing `tests/unit/bench/` tests pass after the rename. Run AT-14 from the candidate checkout. Mutation: compare the burst digest with itself; the differing-output test goes red. About 300 lines. | R1 | A2 |
| B1 | CLI | `docs/qa/prodsim/jobs.toml` (the job list of 5.4, with at least one `uses_scratch` job at `m` or `l`) and the isolation checks: distinct run ids, own files per run folder, `LATEST` valid, `library fsck`, one record pair per job, each `TMPDIR` mode 0700 and empty, the scratch peak, needle sweep on stdout and stderr. About 380 lines. | Extend `test_run.py`: two stub jobs that write one run folder fail; a stub that leaves a temp file fails and names its job; a `uses_scratch` stub that writes no temp file fails; a job table with no `uses_scratch` job is refused; a `TMPDIR` with mode 0755 fails; a stub library with a missing record fails. First real run on the Linux test machine with all tiers, recorded in the PR (`results.json` and the vm-run log). | R1 | B0 |
| B2 | CLI | Memory cells of 5.4.1: linked `auto` sequential jobs under `systemd-run --user --scope -p MemoryMax=`, the M5 notice check, the host limit equal to the scope's `memory.max`, and the job-table refusals (`--quiet`, a forced `execution_mode`). No refusal cell. About 200 lines. | Extend `test_run.py`: a stub with exit 0 and no notice line fails; a stub whose notice host limit differs from `memory.max` fails; a stub with two notice lines fails; a stub with exit 0, one notice and the matching limit passes; a stub killed by SIGKILL fails with the `setup: memory limit too tight` cause; a B2 row with `--quiet` is refused. | R1 | B1; engine M3 merged; CLI M5 merged; the CLI engine pin bump that brings M3 |
| B3 | `~/bin`, vault | New `~/bin/prodsim-nightly` (edit a copy, then move it in), the cron line, the `node-watch` label, Slack on failure, and the vault note `10_Projects/decoy/OWNER-COMMAND-cli-prodsim.md` with the nightly and on-demand commands. About 120 lines. | New `~/bin/tests/test_prodsim_nightly.py` with a stub `vm-run`: a missing local `gcp-off` marker exits nonzero with zero dispatcher calls and one failure notification. With the marker present, a changed engine pin triggers the native venv rebuild before the run; the command sets `VMRUN_LINUX=1`; a non-zero exit posts one Slack line; exit 0 posts none. These tests run on the Linux test machine or the Mac, never on the development machine: the builder copies the script and its test into an untracked, not ignored folder of a CLI worktree and runs `vm-run cli <worktree path> '$PY -m pytest <that folder>'`. One real nightly checked the next morning. | R1 | B1; D-3 |
| B4 | CLI | One row in `docs/release/release-readiness.md`, gate column `G4` (prod-sim on the candidate SHA with B2 cells, evidence `results.json`); update `scripts/release/readiness_check.py` and its tests if they pin the row set; roadmap row to CLOSED with its shipped entry. About 60 lines. | T0: the readiness checker's own tests. | R1 | B2, B3 |

Expected size: about 2,750 code lines for the 10 QA slices, plus the engine serializer and CLI pin PRs, plus about 300 KB of fixture CSV under D-1 (a). P0 adds three run-result fields. New repo paths: `scripts/dev/qa-module.sh`, `scripts/qa/corpus/synthea.py`, `scripts/qa/prodsim/`, `docs/qa/prodsim/jobs.toml`, `tests/e2e/synthea/`, `tests/unit/qa/prodsim/`, `tests/fixtures/synthea_small/` (D-1 a). Only P0 changes `src/`. A slice that needs more stops and reports.

Builder briefs carry the commit rule (Conventional Commits subject, no body unless it says why, last line `cam`), the test-scope block of `testing.md` and the test runbook. Builders run tests on the nodes through `vm-run`, never on the development machine. A slice that touches `tests/conftest.py` or another shared fixture escalates to a full suite (testing rulebook trigger); this plan adds none.

## 7. Acceptance tests

| Id | Check | Pass |
|---|---|---|
| AT-1 | Run A2, A3 and A4 on CI (3.10, 3.11, 3.12). After A4, run `VMRUN_LINUX=1 vm-run cli "$PWD" '$PY -m pytest -q tests/e2e/synthea'` in the standard the Linux test machine venv via vm-run. | CI passes. Each Synthea test takes under 30 s on CI. The the Linux test machine command exits 0. |
| AT-2 | Start from a passing A2 run. In a copy of its output, change one non-null `encounters.PATIENT` to a key absent from the emitted `patients.Id` set. Separately, require a non-null source SSN and rerun with `patients.SSN` set to passthrough. Apply check 4 directly to that run. Add two passing controls for check 4. In one, mask the city `Boston` and keep the organization name `Boston Medical Center`. In the other, shift a date within range so it equals another row's input date. | I2 reports an orphan at the edited row. Check 4 reports the unchanged SSN in `patients.SSN` on `output-data-files`. Both overlap controls pass check 4. |
| AT-3 | The A2 rerun check on the Mac and on the Linux test machine. | Data file digests equal within each node and across the two. |
| AT-4 | A3 generation with the same master key on the Mac and the Linux test machine. | Byte-equal files. Every generated child key is in its parent. |
| AT-5 | Change one byte of one committed fixture file and run the digest test. | Red. |
| AT-6 | B1 first real run on the Linux test machine, concurrency 8. | Every exit as expected, every burst digest equal to its serial digest, `library fsck` exits 0, every `TMPDIR` empty. |
| AT-7 | B2 after engine M3, CLI M5 and the CLI engine pin bump: an `l` linked mask job, `auto` routed to `sequential`, under a scope with `MemoryMax` at twice its serial peak. | Exit 0. Exactly one M5 line on stderr, and its host limit equals the scope's `memory.max`. Output digest equal to the serial digest. |
| AT-8 | `prodsim.run` started on the Mac (through `vm-run` without `VMRUN_LINUX`). | Exit 2 before any job starts. |
| AT-9 | The AT-6 `results.json` through the needle sweep with the tier `l` refusal set, built by the rule of 5.3 check 4. | The recorded set size is positive. The sweep exits 1 (nothing found). |
| AT-10 | After B2 and B3, check three consecutive scheduled nights on the Linux test machine. | Each nightly exits 0 and writes its own `results.json`. Every expected job passes. Require a nonempty set of expected B2 jobs. Match all B2 job IDs against the job table and require their route, kernel, notice, scope-limit and digest checks to pass. A failed, incomplete or missed night restarts the count. G0 waits for all three. B3 tests failure notifications with its stub. |
| AT-11 | The A2 and A3 tests with `DECOY_QA_NODE_E2E=1` on the Linux test machine in the native CLI venv with the default native invocation. | Mask and generate pass. Each result shows the compiled kernel ran where the engine table says it should (`route.compiled_kernel_ran` matches the fixture expectation). |
| AT-12 | AT-6 again, reading `results.json`. | The compiled kernel ran where the table says it should. Every job matches its row's route and `expect_kernel`. The `uses_scratch` job has a scratch peak above zero. |
| AT-13 | On the Linux test machine, run the P1 candidate in its native CLI venv. Stage `packaging_tools/smoke/native.yaml` and its smoke input in a fresh project. Run `decoy run native.yaml --json` with the test mask secret. In a second copy, use passthrough for every column and remove strategy-specific options. Run `decoy run passthrough.yaml --json` with the same secret. | Both exit 0. Parse real stdout. Require `result.route.compiled_kernel_ran` to be JSON `true` for the native smoke fixture and `false` for passthrough. Check `executed_backends` and `backend_mix` in the same block against the expected backend evidence for each fixture at the pin. Missing evidence fails. |
| AT-14 | After B0, with the development machine `gcp-off` marker present, run `VMRUN_LINUX=1 vm-run cli "$PWD" '$PY -m scripts.qa.prodsim.run --help'`. Also run the same help through `scripts/dev/qa-module.sh scripts.qa.prodsim.run --help` in that snapshot. | Both print harness help on the Linux test machine and exit 0. |

## 8. Decisions

D-2 is decided (2026-12-16): the row is worked after the V1 build is done (2027-01-01) and before full QA ends (2027-01-15), parts A and B both, with part A first. Part B then stays as a standing 1.x pre-release check. D-1 and D-3 were also settled on 2026-12-16.

| Key | Question | Recommended |
|---|---|---|
| D-1 | How part A's data gets into the tests. (a) Commit the derived tier `t` subset (about 1,500 rows, about 300 KB) under `tests/fixtures/synthea_small/` with the Apache-2.0 `LICENSE` and a `NOTICE`, and change the one line in `beta-program.md` that says nothing from the corpus is committed. (b) Download the pinned zip by sha256 on first use and cache it, which adds network to CI. | (a), decided 2026-12-16. Offline and reproducible on every runner, including the Windows lane. The licence allows it with the notices kept. The engine already commits Synthea-derived terms. A digest test stops drift. |
| D-3 | Where the nightly runs. (a) A development machine cron that calls `vm-run cli` held to the Linux test machine (`VMRUN_LINUX=1`, `gcp-off`), plus the harness's own host check. (b) A cron or systemd timer on the Linux test machine itself. (c) A GitHub scheduled workflow on a new self-hosted CLI runner on the Linux test machine. | (a), decided 2026-12-16. It uses vm-run's slot locks, stall guard and node-watch, so prod-sim never competes blind with T3 or builders. (b) skips the slot locks. (c) adds a runner to keep up, and the engine runner pool already spills to GCP when busy. |

Follow-up, outside this row: the engine `NOTICE` does not name Synthea, though `E:tests/fixtures/ner_clinical/clinical_terms.tsv` holds Synthea-derived terms (4.1). It is logged for the engine corrective list as its own small row; it is outside P0.

No census, baseline, allowlist or module-cap growth. The CODEMAP "QA tooling" row gains the new paths in A0 and B0 (`tests/sentry/layout/test_codemap_paths.py` checks them).

## 9. Placement

| New file | Directory | CODEMAP row | Sits beside |
|---|---|---|---|
| `qa-module.sh` | `C:scripts/dev/` | Developer environment scripts, CODEMAP line 78 | `bootstrap.sh` |
| `synthea.py` | `C:scripts/qa/corpus/` | QA tooling (not shipped), `scripts/qa/` | `fetch.py`, `generate.py` |
| `run.py`, `_judge.py` | `C:scripts/qa/prodsim/` | QA tooling (not shipped), `scripts/qa/` | `scripts/qa/matrix/` |
| `jobs.toml` | `C:docs/qa/prodsim/` | QA checklists and run templates, `docs/qa/` | `matrix.toml`, `corpus/manifest.toml` |
| tier `t` fixture, `mask.yaml`, `generate.yaml` (D-1 a) | `C:tests/fixtures/synthea_small/` | shared fixtures under `tests/fixtures/` (copied to `tmp_path`, as `qa_first_user/` is) | `tests/fixtures/qa_first_user/` |
| Synthea e2e tests | `C:tests/e2e/synthea/` | one folder per e2e theme, not the flat `tests/e2e/` | `tests/e2e/qa/` |
| `test_synthea_subset.py`, `prodsim/test_run.py` | `C:tests/unit/qa/` | QA tooling tests | `tests/unit/qa/test_sweep.py` |
| `prodsim-nightly`, `test_prodsim_nightly.py` | `~/bin/`, `~/bin/tests/` | not a repo; loop tools, backed up by agent-config | `vm-run`, `node-watch` |
| `OWNER-COMMAND-cli-prodsim.md` | vault `10_Projects/decoy/` | not a repo; owner commands go in a vault note | `OWNER-COMMANDS.md` |

## 10. Failure modes: class table

| # | Class | Where it can happen here | Closing structure | Guard test | Mutation that turns it red |
|---|---|---|---|---|---|
| 1 | value leak | A source value in output, stdout, stderr, the `--json` result, a library record, or `results.json`. | I1 with the expected fixture rules on data cells. The fixed refusal set on captures. The `results.json` fields are fixed in `_judge.py` | A2 check 4; AT-9; B0 stub-input test | write a source cell into `results.json`; the B0 test goes red |
| 2 | cleanup left behind | Temp files, run folders or cgroup scopes left by a killed job. | Per-job `TMPDIR` (mode 0700) checked empty, plus a `uses_scratch` job that must have written there; `supervise` kills the whole process group; a `--scope` unit ends with its process | B1 temp-file and no-scratch stubs; B0 timeout stub | skip the group kill; the timeout test goes red |
| 3 | state drift | The committed fixture is edited by hand, or a cached tier no longer matches its source. | `subset.toml` digests and the digest test; tier cache keyed by source sha256 and tier | AT-5 | have the digest test read a fixed file list; a file added to the toml goes unchecked, so the test walks the toml |
| 4 | route | Small inputs take one route; `m` and `l` may take another (chunked, sequential). A run on a venv without the companion silently tests the Python route. | Each job is compared with its own serial run; AT-3 compares two nodes; the host check requires the companion; `_judge.py` checks the route and `compiled_kernel_ran` against the row | AT-3, AT-6, AT-11, AT-12; B0 route stub | accept `compiled_kernel_ran = false` on a row expecting true; the B0 route stub goes red |
| 5 | referential break | Masking breaks a join; generation makes an orphan child. | I2 per registry FK; the A0 closure | A2 check 2; AT-2; A3 FK check | change one emitted child FK to a non-null key absent from its emitted parent (AT-2) |
| 6 | untrusted input | Downloaded zip bytes. | `fetch.py` checks sha256 before the rename; `synthea.py` reads members through `zipfile` by registry name, never extracts by archive path, and reads the zip only as data | A0 wrong-hash test | skip the hash check; the wrong-hash test goes red |
| 7 | toctou | Two jobs take the same run id, or race on `LATEST` or the library. | The product's run-id clash rule, `LATEST` lock and SQLite lock; the harness only observes | B1 isolation checks; AT-6 | none in the harness; a product regression turns AT-6 red |
| 8 | weak test | A leak check that read nothing; a repeat check that compares a file with itself. | Sweep exit 2 fails the test; serial and burst runs write to different folders | B0 mutation; A2 fail-before pair | compare the burst digest with itself; the B0 test goes red |
| 9 | refactor drift | A QA invariant changes its signature. | Part A and B call the invariants as the QA matrix runner does; `tests/unit/qa/` already pins them | existing QA unit tests | none new |
| 10 | frozen surface | P0 extends the run-result route. | Existing engine builder and derived reader | P0 compatibility tests and AT-13 | omit the serialized kernel flag |

## 11. Enumerations

### Exit paths

- `synthea.py subset`: 0 written; non-zero with nothing written on a hash mismatch, a missing registry column or an unreachable tier target.
- `prodsim.run`: 0 every check passed; 1 a check failed (including a B2 kill, reported with its setup cause); 2 the host check or setup failed before any job. A job's own end state comes from `classify` (`scripts/bench/_supervise.py:206` today; `supervise.py` after B0).
- The needles sweep keeps its meanings: 1 nothing found, 0 a finding, 2 read nothing (`scripts/qa/sweep.py:5`). Part A treats 0 and 2 as failures.
- `prodsim-nightly`: nonzero if the local marker is missing, otherwise the vm-run exit; 124 stall or timeout; 255 transport (`~/bin/vm-run:26`).

### Routes

- Part A runs whatever route the CLI picks for about 1,500 rows. The repeat promises it checks are listed in `scripts/qa/invariants/i3_repeat.py:15` and documented at `docs/cli-reference.md:107` and `:108`.
- Part B `m` and `l` may pick other routes. One prod-sim job asks for the chunked route with `--chunked`, because no table of tier `l` has the 100,000 rows from which a run is chunked by itself. The others force none; each job is compared with its own serial run. Every job must match its expected route and `expect_kernel` (5.4). B2 cells must report `sequential`.

### FK shapes

- Checked by `check_fk` (`scripts/qa/invariants/i2_foreign_keys.py:37`) for masking and `check_generate` (`scripts/qa/invariants/i4_rows.py:32`) for counts in generation.
- `encounters.PATIENT`, `ORGANIZATION`, `PROVIDER`, `PAYER` to their parents.
- `conditions`, `medications`, `observations`, `procedures`, `immunizations`, `allergies`: `PATIENT` and `ENCOUNTER`.
- `providers.ORGANIZATION` to `organizations`.
- Nullable FKs (for example `observations.ENCOUNTER`, `medications.PAYER`) keep their nulls. A0 confirms nullability from the apr2020 data.

### Fields

- `subset.toml`: tier, source id, source sha256, and per file the name, rows and sha256.
- Run id format: `src/decoy/cli/io/_run_id.py:14`. `LATEST` lock wait: `src/decoy/cli/io/_pointer.py:38`. The repeat check uses the stable field list in 5.3 check 5.
- `results.json`: run seed, concurrency, host, native venv engine version, and per job the id, tier, mode, expected exit, exit, route, `compiled_kernel_ran`, `executed_backends`, `backend_mix`, native state, digest match, wall seconds, peak RSS bytes, peak scratch file count, reason code, and for B2 cells the notice host limit and the scope's `memory.max`.

### Output surfaces

- Data files, stdout, stderr, the `--json` result, library records (part A reads them all).
- `results.json` and the Slack line (value-free).

## 12. Reuse inventory

Checked 2026-12-16 in each repo.

| Source | What exists | Take | Leave, and why |
|---|---|---|---|
| `P:scripts/prod-sim/prodsim_data/registry.py` (275 lines) | Versioned Synthea table registry: primary keys, FKs with nullability, composite keys. | The entries for this row's tables, checked against apr2020 headers (A0). | Claims tables unless A0 finds them in apr2020; the version-bump mechanism (one consumer). |
| `P:.../expand.py` (527 lines) | Tier builder: whole replicas plus one dependency-closed partial replica, and `validate_tier_config`. | The partial-replica closure and the "refuse an unreachable target" rule (A0). | Replicas and the HMAC key remap (`FormattedKeyRemapper`): scale-up only, and this row has no huge runs. |
| `P:.../bundle.py`, `identity.py`, `cache.py`, `csvio.py` | Bundle manifest trust root, layer identity hashes, content-addressed cache, streaming CSV with `surrogateescape`. | Nothing. | `fetch.py` already pins and checks the zip. One cache key (source sha256 and tier) is enough. Inputs here fit in memory. |
| `P:.../corrupt.py`, `sentinels.py`, `seed_sentinels.py`, `keystore.py` | Typed corruption and keyed sentinels. | Nothing. | Synthea's own mess is the point. The needles sweep covers markers. These serve platform-scale scenarios. |
| `P:tests/prodsim/test_datasets.py` (2,089 lines) | Acceptance tests on a tiny synthetic bundle, plus one real-bundle test. | The tiny-bundle test pattern (A0). | The tests themselves; they cover the parts left behind. |
| `P:fixtures/prodsim/synthea-base/` | The "latest" zip, committed in a private repo. | Its row counts as a sizing guide (4.1). | The bytes. Its URL moves, so it cannot be fetched again by hash; the CLI uses the pinned apr2020 item. |
| `E:` local refs `gate/rwa-scale-docfix` (`524785e2`) and the `clever-ptolemy-ssbt9t` ref under `archive/claude/...` (`e793da8a`), both 2026-10-25, not on the remote | `scripts/synthea-scale/`: a writer of "Synthea-shaped" Parquet with generated values (fan-out 1 : 5 : 14) for 1M to 100M rows, an order-independent FK parity check, and the 2026-10-25 characterization record. | Nothing to port. Its parity idea (the join survives, with no row-order assumption) is what I2 already checks. | The writer: its values are generated, not real Synthea values, and its sizes are the huge runs this row excludes. |
| `E:tests/unit/detection_verification/_ner_clinical_corpus.py` | Committed Synthea description terms. | Precedent for D-1 (a). | The terms; part A uses whole rows. |
| `~/vscode/decoy-synthea` | A decoy-web site draft (HTML pages), not a Synthea project. | Nothing. | Unrelated. No Java on the development machine, and no need to run Synthea. |
| `C:scripts/qa/invariants/`, `scripts/qa/sweep.py` | I1 to I7 and the needles sweep. | Every check in parts A and B. | Nothing. |
| `C:scripts/qa/corpus/fetch.py`, `manifest.toml` | Pinned download with a hash check. | The apr2020 source for both parts. | Nothing. |
| `C:scripts/bench/_supervise.py` | One supervised child with timing, tree RSS and group kill. | Every prod-sim job (B0), after B0 renames it to the public `supervise.py`. | `_limits.py`: benchmark class checks; prod-sim needs a known node, not a clean benchmark class. |
| `~/bin/vm-run`, `node-watch`, `slack-notify.sh` | Node slots, stall guard, status, Slack. | Nightly placement (B3). | `decoy-vm-t3`: full suites only. |

## 13. Frozen contracts

P0 extends the v1 run-result route with optional backend evidence. P1 pins that release. Old v1 documents still read and retain their wire form. The `_supervise` rename in B0 is inside unshipped bench tooling. Parts A and B read documented outputs only. B4 adds a row to the release-readiness template; if `readiness_check.py` pins the row set, B4 changes it and its tests in the same PR.

## 14. Pre-mortem

1. The Synthea tests are slow and get marked `serial`, so CI time grows. Guard: tier `t` is about 1,500 rows and each test has a 30 s budget (AT-1). A slow test is split, not marked serial.
2. The tests flake across nodes because a route or a number format differs. Guard: AT-3 and AT-4 compare two nodes before A2 and A3 merge. A real difference is a product finding with its own fix row.
3. The needle check fires on a short or common value (`M`, `F`, a ZIP), or passes because its set is empty. Guard: the refusal-set rule of 5.3 check 4. Check 4 uses the fixed column list and records the set size. An empty set fails. The sweep matches whole tokens in captures. I1 checks data cells.
4. Prod-sim spills to GCP or runs on the development machine. Guard: `gcp-off`, `VMRUN_LINUX=1` and the harness's own host check (AT-8).
5. B2 waits on engine M3, CLI M5 and the pin bump, and they slip. Guard: only B2 waits on them. B0, B1 and B3 run without memory cells, and B4's readiness row needs the B2 cells, so a 1.x release cannot pass `G4` without them.
6. A nightly holds the Linux test machine slots that T3 needs. Guard: it takes vm-run slot locks, starts at 02:00 CST and has a 120-minute cap.
7. The committed fixture breaks a licence term. Guard: `LICENSE` and `NOTICE` beside the data, the line in the CLI `NOTICE`, and the digest test (A1).
8. A1 needs the licensed fixture early in the QA window. D-1 (a) was decided on 2026-12-16. A1 commits the subset with its licence after A0.
9. Prod-sim passes on the Python route while users run native. Guard: the native venv, the companion host check, the route check in `_judge.py`, and AT-11 and AT-12.
