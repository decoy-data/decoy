Status: plan

# SYNTHEA-PRODSIM: Synthea data in the CLI test suite, and a CLI prod-sim harness

Rules consulted: dev-rules `README.md`, `00-universal.md`, `risk-and-exceptions.md`, `development-loop.md` (PLAN), `testing.md` (Test depth), `reuse-first.md`, `proportionality.md`, `scope-discipline.md`, `config-secrets-and-supply-chain.md` (pinned inputs, licence provenance), `observability-and-resilience.md` (concurrency, safe signals), `performance.md` (timings are records, not targets), `documentation.md`, `workspace-and-vcs.md` (commit messages)

Row: SYNTHEA-PRODSIM, a new row the owner asked for on 2026-12-16. Date: 2026-12-16. Base: CLI `origin/main` `4a3542c3`. Repos: `C:` is `decoy-data/decoy` (public), `E:` is `decoy-data/decoy-engine` (public), `P:` is `decoy-data/decoy-platform` (private, parked).

## 1. The row

The owner's words (2026-12-16): "the 'prod-sim' work for the decoy CLI might be good to test with synthea data. Like building a test CI/CD pipeline and seeing how it functions when given multiple jobs at a time with varying sizes. And then testing the app using synthea data in the test suite would make sense also, using realistic values (low amount of rows, no huge runs)."

The row has two parts.

- Part A. Synthea in the test suite. A small, realistic multi-table set (linked keys, dates, nulls, messy text) drives end-to-end tests of masking and generation through the real CLI (`decoy run`, and `decoy init` and `decoy scan` where they help).
- Part B. CLI prod-sim. A CI-style harness runs many `decoy run` jobs at once, with mixed sizes (about 1k, 10k and 100k rows), on the Dell test node. It runs nightly or on demand, never per PR.

When (decided 2026-12-16): the row is worked after the V1 build is done (build-done date 2027-01-01) and before full QA ends (QA pass 2027-01-02 to 2027-01-15). Both parts land in that window. Part A lands first, early in the QA window, so QA runs with it. After that, part B is a standing pre-release check for every 1.x release.

Risk: R1 for every slice. The row adds tests and test tooling and changes no product code. Part A checks leaks and joins, so each part A slice gets the hot-lane `/code-review` level (masking and FK). A slice that finds it needs a `src/` change stops; the fix is its own row.

## 2. Guarantee and non-goals

When the last slice is done:

- G1. The CLI suite holds e2e tests that run `decoy run` on a realistic Synthea subset of 10 to 11 linked tables and about 1,500 rows in all. Each test finishes in under 30 seconds on a CI runner, so the tests stay in T1 and in the normal parallel pass (testing rulebook budget).
- G2. After masking, every foreign key that joined in the input still joins in the output. A key that was null stays null.
- G3. No original value of a column that masking replaces appears in any output surface: the data files, stdout, stderr, the `--json` result and the library run records.
- G4. Two mask runs with the same input and the same mask secret give byte-identical data files. A run with another secret changes every keyed column.
- G5. Generation from the subset's schema keeps the table set, the column names and types, and the FK shape: every generated child key exists in its generated parent. Two runs with the same master key give byte-identical files.
- G6. One prod-sim command runs a fixed job list on the Dell, serial first and then N jobs at once. Per job it reports the exit code against the expected one, whether the concurrent output equals the serial output, the wall time and the peak RSS. It fails when any check fails.
- G7. In prod-sim, a job that does not fit its memory limit ends with a coded refusal that names the estimate, the budget and the limit (MEMLIMIT-REFUSE), never a kernel kill. Until MEMLIMIT-REFUSE merges, that cell is reported as a known gap with the row id, not as a pass.
- G8. In prod-sim, concurrent jobs do not share a run folder, a run id, a temp file or a library record. `decoy library fsck` passes after every burst, and no job leaves files in its temp folder.
- G9. Prod-sim runs nightly on the Dell and on demand, and is a row of the release-readiness template for 1.x releases.

Non-goals:

- Huge runs. No job is over about 100k rows in all. The 1M to 100M characterization belongs to PERF-GUIDE and A-2.
- Platform prodsim. Release gate "B-11 prodsim rebuild" (`docs/roadmap/release-gates.md:43`, Platform V1, parked) is out of scope. Section 5.5 says how this differs.
- New product features. The row tests features that exist. A defect it finds becomes its own fix row, judged by the V1 bar.
- Timing targets. Timings are recorded and compared night to night. They do not fail a run: a target needs a defined workload and baseline first (performance rulebook). A later row may add one from the recorded nights.
- Generating Synthea data. There is no Java on the devbox and no need for it; the pinned public sample is enough.
- GCP and the devbox. No GCP VM and no devbox process runs a test or prod-sim job in this row (owner rules).

## 3. Established solutions

Searched 2026-12-16: the CLI repo, the engine repo and its local branches, the platform repo, `~/bin`, and the vault node directory. Section 12 lists what each source gives and what is left.

| Need | Established answer | Use here |
|---|---|---|
| Realistic linked health data with a free licence | Synthea sample CSV bundles (MITRE, Apache-2.0). The CSV data dictionary on the Synthea wiki gives each table's keys. | The pinned item `synthea-csv-apr2020` in `docs/qa/corpus/manifest.toml`. |
| A small subset that keeps every FK | A dependency-closed prefix: take a fixed set of root rows, then a child row only when each of its non-null parents is in. This is the usual subsetting method (Jailer, `pg_sample`, and Decoy's own `decoy subset`). | Port the closure from `P:scripts/prod-sim/prodsim_data/expand.py` (its "partial replica" path) and the table registry from `P:.../registry.py`. |
| Leak checks over every output | The QA invariant I1 (cell rules per strategy) and the needles sweep (`scripts/qa/sweep.py`, salted refusal set, whole-token match). | Reused as they are. |
| Join, repeat, row and schema checks | QA invariants I2 (`i2_foreign_keys.check_fk`), I3 (`i3_repeat.compare` with `PROMISES`), I4, I5, I6. | Reused as they are. |
| Running one `decoy` process under watch | `scripts/bench/_supervise.py`: own process group, monotonic timing, 100 ms RSS sampling of the whole tree, group kill on timeout, `classify` and `capacity_code`. | Every prod-sim job. |
| A memory limit per job | cgroup v2 `memory.max`, set with `systemd-run --user --scope -p MemoryMax=<bytes>` (systemd.resource-control(5)). | B2 cells. B0 checks that the Dell's WSL user manager can create such a scope. |
| Running on the Dell without spilling | `~/bin/vm-run cli` with `VMRUN_LINUX=1` skips the Mac. `~/.config/decoy/gcp-off` exists (since 2026-12-01), so no GCP VM is in the pool. | Nightly placement (B3), plus the harness's own host check (5.4). |

Custom code that remains: one Synthea subset module (ported), the e2e tests, one prod-sim runner with a job table, and one cron wrapper. Nothing found runs many CLI jobs at once and compares each with its own serial run.

## 4. Facts today

### 4.1 Synthea in the repos

- `C:docs/qa/corpus/manifest.toml` pins `synthea-csv-apr2020`: a GitHub raw URL at commit `84f59805`, licence Apache-2.0, sha256 `4194b18c...6cd38a`, at most 20 MB, shapes `multi-table`, `fk-chain`, `real-world-mess`, `dates`, `heavy-nulls`. `scripts/qa/corpus/fetch.py` downloads it to `~/decoy-qa-corpus/<id>/`, checks the hash on the file on disk before the rename, and never unpacks it.
- `C:docs/qa/beta-program.md:125` to `:127`: nothing from the corpus is "redistributed, committed or quoted in a record". Option D-1 (a) changes this line for one derived subset.
- No corpus copy exists today on the devbox or the Dell (`~/decoy-qa-corpus` is absent on both, checked 2026-12-16).
- `E:tests/unit/detection_verification/_ner_clinical_corpus.py` uses another bundle: the "latest" channel zip, sha256 `9ffed7cd...0250d`. Its distinct description terms (1,266 lines) are committed in `E:tests/fixtures/ner_clinical/clinical_terms.tsv`. The engine `NOTICE` does not name Synthea.
- `P:fixtures/prodsim/synthea-base/` commits that same "latest" zip (8.6 MB; sha256 `9ffed7cd...` checked 2026-12-16) with a manifest. Its row counts: patients 117, encounters 7,841, observations 96,930, procedures 20,804, claims 17,075, claims_transactions 129,916; 18 tables and about 297k rows in all. The "latest" URL moves, so those bytes cannot be fetched again by hash. The apr2020 item can.
- Synthea first and last names carry a numeric suffix (for example `Abram53`). A Faker output therefore cannot equal a source name by chance, which lets I1's marker rule treat Synthea name columns as markers. A0 confirms this on the apr2020 bundle.

### 4.2 Tests and tiers

- CLI e2e tests are in `tests/e2e/` (about 160 entries). They run the CLI in a subprocess with `tests/child_env.py` and the test secret from `tests/keyed_secret.py`. `tests/run_outputs.py` finds a run's files through `out/<name>/<run-id>/` and `LATEST`.
- The F31 canary harness (`tests/e2e/f31_canary/_harness.py`) plants markers and searches every surface of one command, with home and config folders inside the observed root.
- Tests import the QA tooling by path: `tests/e2e/qa/conftest.py` adds the repo root to `sys.path`, and the `tests/unit/qa/` tests import `scripts.qa`.
- Pytest markers: `serial`, `companion_requirement`, `plain_sink_text` (`pyproject.toml:310`). Opt-in node suites use an environment switch: `DECOY_QA_NODE_E2E=1` (`tests/e2e/qa/_node.py`) and `DECOY_RUN_STREAM_PERF`. Hypothesis is a dev dependency.
- CI: `.github/workflows/ci.yml` runs `pytest tests -m "not serial" -n 4`, then the serial pass, on Python 3.10 to 3.12, on push, PR, a daily schedule (`0 7 * * *`, kept for `certified-profile`) and dispatch. `release-smoke.yml` runs weekly. The CLI has no self-hosted runner.
- Tiers (testing rulebook): T0 own tests per edit, T1 impact-selected per commit (tests over about 30 s leave T1), T2 gate re-run, T3 full suite per merge (`~/bin/decoy-vm-t3`, Dell first), T4 nightly and before a release.
- Engine CI-E2 (row 3, `docs/roadmap/groups/health.md:15`): engine nightly triggers and the `determinism` job are merged; AT-23-nightly is still open. The engine gate runners `dell-decoy-gate-1` and `-2` run on the Dell for the engine repo only. `gate-vm-watch` may start a GCP runner when both are busy, so no prod-sim job rides on them.

### 4.3 Run surfaces that concurrency touches

- Run folder: `<project>/out/<name>/<run-id>/`. A run id is `<UTC start to microseconds>Z-<8 hex>`, plus 4 more hex per clash (`src/decoy/cli/io/_run_id.py`).
- `out/<name>/LATEST` is swapped under a lock with a 30 s wait (`src/decoy/cli/io/_pointer.py:38`).
- Library records are on by default. The library lock is SQLite `BEGIN IMMEDIATE` on `library/index.sqlite` (`src/decoy/cli/library/_index.py`). A store failure warns and never fails the run, so prod-sim must count records itself. `decoy library fsck` exists (`_fsck.py`).
- MEMLIMIT-REFUSE (`docs/roadmap/groups/run.md:29`) is NOT STARTED. Today the 10M standard job under an 8 GB limit is killed by the kernel with no message.

### 4.4 Nodes

- Dell 5820 WSL2 (`dell-wsl`, hostname `dell-5820-dev`): 26 threads, about 43 GB, vm-run slots 0 to 5, three T3 lanes. User systemd units run there (the gate runners), so `systemd-run --user` should work. B0 confirms it.
- `~/bin/vm-run`: `VMRUN_TIMEOUT_MIN` default 90, stall guard 15 min, exit 124 on stall or timeout.

## 5. Design

### 5.1 One subset builder

New module `C:scripts/qa/corpus/synthea.py`, standard library only, next to `fetch.py`:

```
fetch.py (sha256 checked)  ->  python -I -m scripts.qa.corpus.synthea subset --tier T --out DIR
    registry: tables, primary keys, FKs with nullability (ported from P:registry.py, checked against apr2020 headers)
    roots: patients ordered by sha256(salt + Id); take the first K
    closure: a child row is kept only when every non-null FK parent is kept
    caps: per tier, at most E encounters per patient (latest first); encounter children follow
    side tables (organizations, providers, payers): kept only when referenced
    output: one CSV per table + subset.toml (tier, source sha256, rows and sha256 per file)
```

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

### 5.2 Where part A's data comes from (D-1)

Recommended, D-1 (a): commit tier `t` under `tests/fixtures/synthea_small/` with the Apache-2.0 licence text (`LICENSE`), a `NOTICE` (MITRE Synthea, the source URL, the bundle sha256, "derived subset, rows selected, values unchanged") and `subset.toml`. A test recomputes each file's sha256 against `subset.toml`, so a hand edit fails. `beta-program.md:125` gets one sentence: the derived test subset is the only corpus data in git. The CLI `NOTICE` gets one line that names the folder.

Why: tests stay offline and reproducible on CI, the Mac, the Dell and the Windows lane. About 1,500 CSV rows is about 300 KB. Apache-2.0 allows redistribution with the licence and notices kept. The engine already commits Synthea-derived terms.

Option D-1 (b): a session fixture downloads the pinned zip through `fetch.py` into `~/.cache/decoy-test-corpus/`, checks the hash and derives tier `t` on first use. It adds network and a GitHub raw-URL dependency to CI, and a first-run cost on every fresh runner. A failed download must fail the tests, never skip them, or they go silent.

Part B needs tiers `s`, `m` and `l`, which are too big to commit. Part B always fetches and derives on the Dell, cached under `~/decoy-qa-corpus/`. That is a node, not CI, so network there is fine.

### 5.3 Part A tests

One folder, `tests/e2e/synthea/`. Its `conftest.py` copies the tier `t` fixture into `tmp_path` (never edits it in place) and adds the repo root to `sys.path`, as `tests/e2e/qa/conftest.py` does.

Mask pipeline `tests/fixtures/synthea_small/mask.yaml`, with documented strategies only:

| Column | Strategy | Why it is here |
|---|---|---|
| `patients.Id` and every FK to it | keyed `hash` | the join must survive |
| `encounters.Id` and every FK to it | keyed `hash` | a second FK level |
| `patients.FIRST`, `LAST`, `MAIDEN` | `faker` | realistic names, with nulls |
| `patients.SSN`, `DRIVERS`, `PASSPORT` | `fpe` or `redact` | formatted identifiers, with nulls |
| `patients.BIRTHDATE`, `DEATHDATE` | `date_shift` | a mostly-null date |
| `patients.ADDRESS`, `CITY`, `ZIP` | `faker` | address fields |
| `encounters.START`, `STOP` | `date_shift` | datetimes |
| description and `VALUE` columns | `passthrough` | not PII; passthrough must be exact |

Checks, each through an existing invariant:

1. I6: exit 0 and the result JSON reports success.
2. I2: `check_fk` for each registry FK, on input and output. Orphans after equal orphans before (zero for a closed subset). Null keys stay null.
3. I1: `check_cells` per column with its strategy's rule. Name columns use the marker rule (4.1).
4. Needles: the refusal set holds every source cell of every replaced column. The sweep reads the data files, stdout, stderr, the `--json` result and the library record payloads. Exit 1 (nothing found) passes. Exit 2 (read nothing) fails.
5. I3: a second run in a fresh project with the same secret. Data files compared by sha256; the result JSON with the `VOLATILE` members removed. Promise `rerun-same-mask-secret` (`docs/cli-reference.md:108`).
6. A third run with another secret: each keyed column differs in at least one non-null cell, which proves the secret is used.
7. I4 and I5: row counts equal; columns and types equal.

Generation (`-m generate` with `--master-key`): I5 schema equal to the subset's, I4 `check_generate` counts, FK shape (every generated child key is in its generated parent; a parent with no child is allowed) and I3 `generate-same-master-key` byte equality.

Init and scan (best effort, the 2026-12-10 rule): `decoy scan` over the fixture flags at least the name, SSN, address and birth date columns of `patients`. That is a floor, so a new detection is not a failure. `decoy init` over the fixture writes a `.decoy` that compiles, and its `decoy run` exits 0 and passes the needle check.

Size: about 1,500 input rows and at most 3 runs per test. Every test is in the normal parallel pass; none is `serial`.

### 5.4 Part B harness

New package `C:scripts/qa/prodsim/`, not shipped in the wheel, under the CODEMAP "QA tooling" row:

```
python -I -m scripts.qa.prodsim.run --jobs docs/qa/prodsim/jobs.toml --corpus-root ~/decoy-qa-corpus --work DIR --concurrency N
  0. host check: hostname dell-5820-dev, cgroup v2, ~/.config/decoy/gcp-off present; else exit 2
  1. build tiers s, m, l with synthea.py (cached by tier and source sha256)
  2. serial pass: each job once, alone, under _supervise.supervise -> reference digests
  3. burst pass: every job again, N at a time, order shuffled with a recorded seed
  4. judge each job: I6 exit, I3 compare with its serial run, wall time, peak RSS
  5. judge the burst: the isolation checks below
  6. write results.json (value-free); exit 0 only when every check passed
```

`docs/qa/prodsim/jobs.toml` holds about 16 jobs: mask and generate at `s`, `m` and `l`, CSV and Parquet output, most in their own project and four in one shared project with the same pipeline name. Each job names its expected exit and, for B2 cells, its memory limit.

Isolation checks after the burst:

- Every run id is distinct, and each run folder holds only its own job's files.
- In the shared project, `LATEST` names one of the clean runs, and that run's files are complete.
- `decoy library fsck` exits 0 in each project, and the library holds one evidence record and one run-result record per job.
- Each job has its own `TMPDIR` under the work folder. After the burst each is empty. A file left behind names its job.
- The needle sweep reads every job's stdout and stderr.

Results are value-free: job id, tier, mode, exit, expected exit, digest match, wall seconds, peak RSS bytes, reason code, known gap. No cell value, data path or source text. The Dell keeps the last 30 nights under `~/decoy/prodsim/`.

### 5.5 How this differs from platform prodsim (B-11)

| | CLI prod-sim (this row) | Platform prodsim, B-11 (parked) |
|---|---|---|
| What runs | `decoy run` processes on one host | the platform service: API, job runner and Postgres in containers |
| Scale | at most about 100k rows per job | "large" and "heavy" tiers, and the A-2 100M characterization |
| Data | one clean subset per tier | clean tier, typed corruption, keyed sentinels |
| Where | the Dell, nightly | GCP VMs (`P:docs/install/prodsim-gcp-run.md`) |
| Proves | CLI concurrency safety and determinism | service scheduling, quotas, container OOM |

B-11 stays with Platform V1. This row ports two modules from the platform toolkit and nothing else (section 12).

### 5.6 Nightly and release use

`~/bin/prodsim-nightly` runs from the devbox cron at 02:00 CST (08:00 UTC): `VMRUN_LINUX=1 VMRUN_TIMEOUT_MIN=120 vm-run cli <main worktree> '$PY -I -m scripts.qa.prodsim.run ...'`. The harness's own host check refuses any node but the Dell. On failure it posts one plain Slack line through `slack-notify.sh`. `node-watch` shows the slot as `prodsim`. `prodsim-nightly --now` is the on-demand form. A vault runbook holds both commands.

For 1.x, the release-readiness template gets one row: prod-sim on the candidate SHA, exit 0, evidence the `results.json` path.

### 5.7 Design notes

- New structure: one subset module and one harness package. Each fact has one home: the table registry and tier table in `synthea.py`, the job list in `jobs.toml`, the checks in the existing invariants. The harness adds no second leak, FK or repeat check.
- Pattern followed: dependency-closed prefix subsetting (platform `expand.py`, Jailer, `pg_sample`); supervised child runs (`scripts/bench/_supervise.py`); the opt-in node suite (`DECOY_QA_NODE_E2E`).
- Consumers: `synthea.py` is called by A1 (one derivation of tier `t`) and by B0 on every run. It merges in A0 before B0, which this plan names as its later consumer.
- Imports: `scripts/qa/prodsim/` imports `scripts.bench._supervise` and `scripts.qa.invariants`, both test tooling. It imports no private product module (the rule of both CODEMAP rows). It runs `decoy` only as a subprocess.
- Rejected: a pytest marker for prod-sim inside `tests/`. A burst of 16 jobs is a node run of many minutes, not a test, and it would leave T1 anyway.
- Rejected: replicas with remapped keys to reach larger sizes. No huge runs; the sample is big enough.

## 6. Slices

Order: part A first (A0 to A4), early in the QA window (2027-01-02 on). Part B next (B0 to B4), so it is a release gate before the first 1.x release. Each slice is one PR. Sizes are code lines with tests; fixture data is listed apart.

| Slice | Repo | Touches | Tests | Risk | After |
|---|---|---|---|---|---|
| A0 | CLI | New `scripts/qa/corpus/synthea.py`: the registry (ported from `P:scripts/prod-sim/prodsim_data/registry.py`, trimmed to these tables and checked against the apr2020 headers), the seeded root order, the closure and caps (ported from the partial path of `P:.../expand.py`), the tier table of 5.1, the staged write, a `subset` subcommand. Add the module to the CODEMAP "QA tooling" row. About 300 lines. | New `tests/unit/qa/test_synthea_subset.py` on tiny hand-made bundles (the `P:tests/prodsim/test_datasets.py` pattern, no real data). Hypothesis property: for any small generated bundle, every kept child's non-null parents are kept, and the same input gives the same bytes. Cases: a null FK keeps its row; a missing registry column exits non-zero and writes nothing; a wrong source sha256 is refused. Mutation: keep children without the parent check; the property goes red. About 200 lines. | R1 | V1 build done (decided 2026-12-16) |
| A1 | CLI | D-1 (a): `tests/fixtures/synthea_small/` with the tier `t` CSVs (about 1,500 rows, about 300 KB), `LICENSE`, `NOTICE`, `subset.toml`; one line in the CLI `NOTICE`; one sentence at `docs/qa/beta-program.md:125`. D-1 (b) instead: a session fixture in `tests/e2e/synthea/conftest.py` that fetches and derives, and no data files. About 120 lines either way. | New `tests/e2e/synthea/test_fixture_digest.py`: each file's sha256 equals `subset.toml` (walks the toml, not a fixed list), and `LICENSE` and `NOTICE` exist. One re-derivation of tier `t` from the pinned zip on the Dell, diffed with the committed files, recorded in the PR. | R1 | A0; D-1 |
| A2 | CLI | `tests/e2e/synthea/conftest.py`, `tests/fixtures/synthea_small/mask.yaml`, `tests/e2e/synthea/test_mask_synthea.py`: mask checks 1 to 7 of 5.3. About 400 lines. | The file. Fail-before, recorded in the PR: `patients.Id` on `faker` instead of keyed `hash` turns the I2 check red; `SSN` on passthrough turns the needle check red. | R1 | A1 |
| A3 | CLI | `tests/e2e/synthea/test_generate_synthea.py` and `tests/fixtures/synthea_small/generate.yaml`: the generation checks of 5.3. About 250 lines. | The file. Fail-before: drop one FK from the generate config; the FK shape check goes red. | R1 | A1 |
| A4 | CLI | `tests/e2e/synthea/test_init_scan_synthea.py`: the scan floor and the init round trip of 5.3. About 200 lines. | The file. | R1 | A1 |
| B0 | CLI | New `scripts/qa/prodsim/run.py` and `_judge.py`: host check, tier build through `synthea.py`, serial pass, burst pass, per-job judging with `_supervise` and the invariants, `results.json`. Add the package to the CODEMAP "QA tooling" row. Run `systemd-run --user --scope -p MemoryMax=1G true` on the Dell and record the output in the PR. About 400 lines. | New `tests/unit/qa/prodsim/test_run.py` with a stub `decoy` script: a job whose burst output differs from its serial output fails; a wrong exit fails; a job past its timeout is killed with its children and reported; the host check refuses another hostname; `results.json` holds no value from the stub's input. Mutation: compare the burst digest with itself; the differing-output test goes red. About 250 lines. | R1 | A0 |
| B1 | CLI | `docs/qa/prodsim/jobs.toml` (the job list of 5.4) and the isolation checks: distinct run ids, own files per run folder, `LATEST` valid, `library fsck`, one record pair per job, each `TMPDIR` empty, needle sweep on stdout and stderr. About 350 lines. | Extend `test_run.py`: two stub jobs that write one run folder fail; a stub that leaves a temp file fails and names its job; a stub library with a missing record fails. First real run on the Dell with all tiers, recorded in the PR (`results.json` and the vm-run log). | R1 | B0 |
| B2 | CLI | Memory cells: a job with `memory_max` runs under `systemd-run --user --scope -p MemoryMax=`. Pass is exit 0, or the MEMLIMIT-REFUSE reason with estimate, budget and limit in the JSON envelope. A signal kill or exit 137 fails. Until MEMLIMIT-REFUSE merges, these cells report `known-gap MEMLIMIT-REFUSE` and do not fail the run. About 200 lines. | Extend `test_run.py`: a stub killed by SIGKILL fails; a stub refusal without the three figures fails; a stub refusal with them passes. | R1 | B1. The real check needs MEMLIMIT-REFUSE merged |
| B3 | `~/bin`, vault | New `~/bin/prodsim-nightly` (edit a copy, then move it in), the cron line, the `node-watch` label, Slack on failure, and the vault runbook `10_Projects/decoy/runbooks/cli-prodsim.md` with the nightly and on-demand commands. About 120 lines. | New `~/bin/tests/test_prodsim_nightly.py` with a stub `vm-run`: the command sets `VMRUN_LINUX=1`; a non-zero exit posts one Slack line; exit 0 posts none. One real nightly checked the next morning. | R1 | B1; D-3 |
| B4 | CLI | One row in `docs/release/release-readiness.md` (prod-sim on the candidate SHA, evidence `results.json`); update `scripts/release/readiness_check.py` and its tests if they pin the row set; roadmap row to CLOSED with its shipped entry. About 60 lines. | T0: the readiness checker's own tests. | R1 | B2, B3 |

Expected size: about 2,750 code lines over 10 PRs, plus about 300 KB of fixture CSV under D-1 (a). New product names: none. New repo paths: `scripts/qa/corpus/synthea.py`, `scripts/qa/prodsim/`, `docs/qa/prodsim/jobs.toml`, `tests/e2e/synthea/`, `tests/unit/qa/prodsim/`, `tests/fixtures/synthea_small/` (D-1 a). No file under `src/` changes. A slice that needs more stops and reports.

Builder briefs carry the commit rule (Conventional Commits subject, no body unless it says why, last line `cam`), the test-scope block of `testing.md` and the test runbook. Builders run tests on the nodes through `vm-run`, never on the devbox. A slice that touches `tests/conftest.py` or another shared fixture escalates to a full suite (testing rulebook trigger); this plan adds none.

## 7. Acceptance tests

| Id | Check | Pass |
|---|---|---|
| AT-1 | A2, A3, A4 on CI (3.10, 3.11, 3.12) and on the Dell. | Green. Each Synthea test under 30 s on CI. |
| AT-2 | The A2 fail-before pair: `faker` on `patients.Id`, and passthrough on `SSN`. | The I2 check and the needle check go red. |
| AT-3 | The A2 rerun check on the Mac and on the Dell. | Data file digests equal within each node and across the two. |
| AT-4 | A3 generation with the same master key on the Mac and the Dell. | Byte-equal files. Every generated child key is in its parent. |
| AT-5 | Change one byte of one committed fixture file and run the digest test. | Red. |
| AT-6 | B1 first real run on the Dell, concurrency 8. | Every exit as expected, every burst digest equal to its serial digest, `library fsck` exits 0, every `TMPDIR` empty. |
| AT-7 | B2 after MEMLIMIT-REFUSE merges: an `l` mask job with `memory_max` far under its need. | A coded refusal with estimate, budget and limit. No signal kill. |
| AT-8 | `prodsim.run` started on the Mac (through `vm-run` without `VMRUN_LINUX`). | Exit 2 before any job starts. |
| AT-9 | The AT-6 `results.json` through the needle sweep with the tier `l` refusal set. | Exit 1 (nothing found). |
| AT-10 | B3 over three nights. | Three `results.json` files, one Slack line per failed night, none on a pass. |

## 8. Open decisions

D-2 is decided (2026-12-16): the row is worked after the V1 build is done (2027-01-01) and before full QA ends (2027-01-15), parts A and B both, with part A first. Part B then stays as a standing 1.x pre-release check. D-1 blocks A1. D-3 blocks B3. Neither blocks A0, B0 or B1.

| Key | Question | Recommended |
|---|---|---|
| D-1 | How part A's data gets into the tests. (a) Commit the derived tier `t` subset (about 1,500 rows, about 300 KB) under `tests/fixtures/synthea_small/` with the Apache-2.0 `LICENSE` and a `NOTICE`, and change the one line in `beta-program.md` that says nothing from the corpus is committed. (b) Download the pinned zip by sha256 on first use and cache it, which adds network to CI. | (a). Offline and reproducible on every runner, including the Windows lane. The licence allows it with the notices kept. The engine already commits Synthea-derived terms. A digest test stops drift. |
| D-3 | Where the nightly runs. (a) A devbox cron that calls `vm-run cli` held to the Dell (`VMRUN_LINUX=1`, `gcp-off`), plus the harness's own host check. (b) A cron or systemd timer on the Dell itself. (c) A GitHub scheduled workflow on a new self-hosted CLI runner on the Dell. | (a). It uses vm-run's slot locks, stall guard and node-watch, so prod-sim never competes blind with T3 or builders. (b) skips the slot locks. (c) adds a runner to keep up, and the engine runner pool already spills to GCP when busy. |

No census, baseline, allowlist or module-cap growth. The CODEMAP "QA tooling" row gains the new paths in A0 and B0 (`tests/sentry/layout/test_codemap_paths.py` checks them).

## 9. Placement

| New file | Directory | CODEMAP row | Sits beside |
|---|---|---|---|
| `synthea.py` | `C:scripts/qa/corpus/` | QA tooling (not shipped), `scripts/qa/` | `fetch.py`, `generate.py` |
| `run.py`, `_judge.py` | `C:scripts/qa/prodsim/` | QA tooling (not shipped), `scripts/qa/` | `scripts/qa/matrix/` |
| `jobs.toml` | `C:docs/qa/prodsim/` | QA checklists and run templates, `docs/qa/` | `matrix.toml`, `corpus/manifest.toml` |
| tier `t` fixture, `mask.yaml`, `generate.yaml` (D-1 a) | `C:tests/fixtures/synthea_small/` | shared fixtures under `tests/fixtures/` (copied to `tmp_path`, as `qa_first_user/` is) | `tests/fixtures/qa_first_user/` |
| Synthea e2e tests | `C:tests/e2e/synthea/` | one folder per e2e theme, not the flat `tests/e2e/` | `tests/e2e/qa/` |
| `test_synthea_subset.py`, `prodsim/test_run.py` | `C:tests/unit/qa/` | QA tooling tests | `tests/unit/qa/test_sweep.py` |
| `prodsim-nightly`, `test_prodsim_nightly.py` | `~/bin/`, `~/bin/tests/` | not a repo; loop tools, backed up by agent-config | `vm-run`, `node-watch` |
| `cli-prodsim.md` | vault `10_Projects/decoy/runbooks/` | not a repo; owner commands go in a vault note | the node directory |

## 10. Failure modes: class table

| # | Class | Where it can happen here | Closing structure | Guard test | Mutation that turns it red |
|---|---|---|---|---|---|
| 1 | value leak | A source value in output, stdout, stderr, the `--json` result, a library record, or `results.json`. | The one needles sweep and I1 over every surface; `results.json` fields fixed in `_judge.py` | A2 check 4; AT-9; B0 stub-input test | write a source cell into `results.json`; the B0 test goes red |
| 2 | cleanup left behind | Temp files, run folders or cgroup scopes left by a killed job. | Per-job `TMPDIR` checked empty; `_supervise` kills the whole process group; a `--scope` unit ends with its process | B1 temp-file stub; B0 timeout stub | skip the group kill; the timeout test goes red |
| 3 | state drift | The committed fixture is edited by hand, or a cached tier no longer matches its source. | `subset.toml` digests and the digest test; tier cache keyed by source sha256 and tier | AT-5 | have the digest test read a fixed file list; a file added to the toml goes unchecked, so the test walks the toml |
| 4 | route | Small inputs take one route; `m` and `l` may take another (chunked, native). | Each job is compared with its own serial run; AT-3 compares two nodes | AT-3, AT-6 | none beyond the digest comparison |
| 5 | referential break | Masking breaks a join; generation makes an orphan child. | I2 per registry FK; the A0 closure | A2 check 2; AT-2; A3 FK check | keyed `hash` swapped for `faker` on a key (AT-2) |
| 6 | untrusted input | Downloaded zip bytes. | `fetch.py` checks sha256 before the rename; `synthea.py` reads members through `zipfile` by registry name, never extracts by archive path, runs under `python -I` | A0 wrong-hash test | skip the hash check; the wrong-hash test goes red |
| 7 | toctou | Two jobs take the same run id, or race on `LATEST` or the library. | The product's run-id clash rule, `LATEST` lock and SQLite lock; the harness only observes | B1 isolation checks; AT-6 | none in the harness; a product regression turns AT-6 red |
| 8 | weak test | A leak check that read nothing; a repeat check that compares a file with itself. | Sweep exit 2 fails the test; serial and burst runs write to different folders | B0 mutation; A2 fail-before pair | compare the burst digest with itself; the B0 test goes red |
| 9 | refactor drift | A QA invariant changes its signature. | Part A and B call the invariants as the QA matrix runner does; `tests/unit/qa/` already pins them | existing QA unit tests | none new |
| 10 | frozen surface | N/A. No product surface changes. | none needed | none | none |

## 11. Enumerations

### Exit paths

- `synthea.py subset`: 0 written; non-zero with nothing written on a hash mismatch, a missing registry column or an unreachable tier target.
- `prodsim.run`: 0 every check passed; 1 a check failed; 2 the host check or setup failed before any job. A job's own end state comes from `classify` (`scripts/bench/_supervise.py:206`).
- The needles sweep keeps its meanings: 1 nothing found, 0 a finding, 2 read nothing (`scripts/qa/sweep.py:5`). Part A treats 0 and 2 as failures.
- `prodsim-nightly`: the vm-run exit; 124 stall or timeout; 255 transport (`~/bin/vm-run:26`).

### Routes

- Part A runs whatever route the CLI picks for about 1,500 rows. The repeat promises it checks are listed in `scripts/qa/invariants/i3_repeat.py:15` and documented at `docs/cli-reference.md:107` and `:108`.
- Part B `m` and `l` may pick other routes. The plan forces none; each job is compared with its own serial run.

### FK shapes

- Checked by `check_fk` (`scripts/qa/invariants/i2_foreign_keys.py:37`) for masking and `check_generate` (`scripts/qa/invariants/i4_rows.py:32`) for counts in generation.
- `encounters.PATIENT`, `ORGANIZATION`, `PROVIDER`, `PAYER` to their parents.
- `conditions`, `medications`, `observations`, `procedures`, `immunizations`, `allergies`: `PATIENT` and `ENCOUNTER`.
- `providers.ORGANIZATION` to `organizations`.
- Nullable FKs (for example `observations.ENCOUNTER`, `medications.PAYER`) keep their nulls. A0 confirms nullability from the apr2020 data.

### Fields

- `subset.toml`: tier, source id, source sha256, and per file the name, rows and sha256.
- Run id format: `src/decoy/cli/io/_run_id.py:14`. `LATEST` lock wait: `src/decoy/cli/io/_pointer.py:38`. Volatile result members removed before a repeat compare: `scripts/qa/invariants/i3_repeat.py:21`.
- `results.json`: run seed, concurrency, host, and per job the id, tier, mode, expected exit, exit, digest match, wall seconds, peak RSS bytes, reason code and known gap.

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
| `E:` local refs `gate/rwa-scale-docfix` (`524785e2`) and `archive/claude/clever-ptolemy-ssbt9t` (`e793da8a`), both 2026-10-25, not on the remote | `scripts/synthea-scale/`: a writer of "Synthea-shaped" Parquet with generated values (fan-out 1 : 5 : 14) for 1M to 100M rows, an order-independent FK parity check, and the 2026-10-25 characterization record. | Nothing to port. Its parity idea (the join survives, with no row-order assumption) is what I2 already checks. | The writer: its values are generated, not real Synthea values, and its sizes are the huge runs this row excludes. |
| `E:tests/unit/detection_verification/_ner_clinical_corpus.py` | Committed Synthea description terms. | Precedent for D-1 (a). | The terms; part A uses whole rows. |
| `~/vscode/decoy-synthea` | A decoy-web site draft (HTML pages), not a Synthea project. | Nothing. | Unrelated. No Java on the devbox, and no need to run Synthea. |
| `C:scripts/qa/invariants/`, `scripts/qa/sweep.py` | I1 to I7 and the needles sweep. | Every check in parts A and B. | Nothing. |
| `C:scripts/qa/corpus/fetch.py`, `manifest.toml` | Pinned download with a hash check. | The apr2020 source for both parts. | Nothing. |
| `C:scripts/bench/_supervise.py` | One supervised child with timing, tree RSS and group kill. | Every prod-sim job (B0). | `_limits.py`: benchmark class checks; prod-sim needs a known node, not a clean benchmark class. |
| `~/bin/vm-run`, `node-watch`, `slack-notify.sh` | Node slots, stall guard, status, Slack. | Nightly placement (B3). | `decoy-vm-t3`: full suites only. |

## 13. Frozen contracts

None touched. No CLI or engine name, default, output, exit code, reason or stored format changes. Parts A and B read documented outputs only. B4 adds a row to the release-readiness template; if `readiness_check.py` pins the row set, B4 changes it and its tests in the same PR.

## 14. Pre-mortem

1. The Synthea tests are slow and get marked `serial`, so CI time grows. Guard: tier `t` is about 1,500 rows and each test has a 30 s budget (AT-1). A slow test is split, not marked serial.
2. The tests flake across nodes because a route or a number format differs. Guard: AT-3 and AT-4 compare two nodes before A2 and A3 merge. A real difference is a product finding with its own fix row.
3. The needle check fires on a short or common value (`M`, `F`, a ZIP). Guard: the sweep matches whole tokens only, and the refusal set holds only replaced columns, never categorical or passthrough ones.
4. Prod-sim spills to GCP or runs on the devbox. Guard: `gcp-off`, `VMRUN_LINUX=1` and the harness's own host check (AT-8).
5. Prod-sim stays red for weeks because MEMLIMIT-REFUSE has not merged. Guard: B2 reports that cell as a named known gap, which does not fail the run, and it becomes a real check when the row merges.
6. A nightly holds Dell slots that T3 needs. Guard: it takes vm-run slot locks, starts at 02:00 CST and has a 120-minute cap.
7. The committed fixture breaks a licence term. Guard: `LICENSE` and `NOTICE` beside the data, the line in the CLI `NOTICE`, and the digest test (A1).
8. Part A slips past the QA window start because D-1 is not answered. Guard: A0 needs no decision and can start on 2027-01-01; A1 under (b) needs no licence work if the owner picks it.
