# Handoff: tools and methods for the codebase review after the engine build

Status: plan. Written 2026-12-10. For the owner, the orchestrator and whoever runs the full
quality audit. It lists the tools, methods and references to use when the engine build ends and
the work moves to codebase review: what each one finds, why it fits these repos, how to run it
and where it stops being useful.

Path shorthand as in the roadmap: `E:` is the engine repo, `C:` is this repo.

Rules consulted: 00-universal, documentation, pre-release-audit, code-review, proportionality,
scope-discipline

## In one page

- This page adds no new audit. The audit is already planned: the full read-only quality audit at
  V1 alpha ([code-quality handoff](2026-11-22-code-quality-audit-and-pre-merge-checks.md),
  section 3), run by the phases of `~/dev-rules/pre-release-audit.md`, and row STRUCTURE-REVIEW at
  the end of 1.x ([health](../roadmap/groups/health.md)). This page is the tool list for the
  AUTOMATED PASS and MANUAL REVIEW phases of that audit.
- Both repos already run most of the standard checks (section 2). The useful additions are few.
  Most are one report-mode run at the audit, not a new gate.
- **Run first, because they are cheap and no check covers them today** (section 3): a secret scan
  over the full git history (gitleaks), a workflow security scan (zizmor), an advisory scan of the CLI lock files, unused and undeclared
  dependencies (deptry), dead code (vulture), Rust advisories and licences (cargo-deny), and a
  hotspot ranking from the git log to set the reading order.
- **Test strength** (section 4): widen the mutation runs that exist, add random test order, and
  add the Wycheproof AES-FF1 vectors to the FF1 tests.
- **AI review** (section 5) reads the code after the tools have run. Every finding gets a second
  pass that tries to disprove it. The public benchmarks show the best review tools still miss or
  wrongly flag a large share, so a clean AI review is not evidence that the code is correct.
- **Skip** (section 7): CodeQL (the licence does not cover FSL code without a paid plan),
  SonarQube, radon, xenon and wily (stale), a second type checker as a gate, and tach.
- Research limit: this session could open only GitHub, PyPI, crates.io and the Claude docs.
  Section 9 says which facts were read at the source and which were not.

## 1. Where this fits

| Phase of `pre-release-audit.md` | What this page gives |
|---|---|
| SCOPE | Nothing new. The frame is one page; the 11-22 handoff names the packages |
| AUTOMATED PASS | Sections 3 and 4: the commands, in order, with what to record |
| MANUAL REVIEW | Section 5 (AI review lanes) and section 6 (reading order, checklists, threat model) |
| RATE, REPORT, HANDOFF | Nothing new. Findings go to the inbox and are triaged with the QA findings |

Every tool result is triaged as confirmed, false positive or accepted with a reason before it
becomes a finding. Record the tool, its version, its rule set and the command in the audit record.
The audit is read-only: a tool's `--fix` mode is not used inside it.

A tool becomes a standing gate only if it meets the rule in
[working-rules.md](../roadmap/working-rules.md) section 4.1: it guards a class of mistake, it
walks the real artifact, and its known exceptions sit in a shrink-only baseline. One clean report
at the audit is not a reason to add a gate.

## 2. What the repos already run

Checked in both trees on 2026-12-10. Do not add a second tool for a row in this table.

| Concern | Engine | CLI |
|---|---|---|
| Lint | ruff `E F I B SIM UP N PT S RUF`, format check | ruff `E F I B RUF TID252`; the `lintdebt` step in `gates.sh` counts extra rules against `tests/sentry/baselines/lint-debt.json` |
| Types | mypy 2.3.0, strict flags per module | none in CI (the `gates.sh` mypy step reports SKIP) |
| Import layers | import-linter `layers` contract, exhaustive, shrink-only ignores | import-linter contract in `.importlinter` |
| Property tests | hypothesis, `E:tests/property/` (14 files: FPE, HKDF, FK keys, DP, masks) | hypothesis |
| Mutation tests | mutmut 3.x on FF1, secret providers and the key provider; `E:scripts/tq_mutate.py` re-checks the verdicts mutmut gets wrong | none |
| Coverage | pytest-cov with a diff-coverage ratchet (`E:scripts/tq_coverage.py`); no global floor | none |
| Dependency advisories | pip-audit 2.10.1 on the hashed lock; Dependabot for pip and Actions | none (no pip-audit job in the CLI) |
| SAST | ruff `S`; one custom Semgrep rule file (`E:.semgrep/f13-secret-providers.yml`) | none beyond ruff |
| Workflow lint | none | actionlint on the shipped CI template |
| Architecture guards | about 100 sentries in `E:tests/sentry/` (module size, file access, safe output, reason codes, public import boundary) | sentries in `C:tests/sentry/` |
| Rust | clippy `-D warnings`, rustfmt, proptest, cargo-fuzz (3 targets), ASan and TSan builds, cargo-llvm-cov and cargo-mutants in `E:scripts/native-testing/`, known-answer vectors | not applicable |
| Speed | CodSpeed | bench tooling in `C:scripts/bench/` |
| SBOM | CycloneDX | CycloneDX, in the release tools |

Not found in either repo: an advisory scan of the CLI's own lock files, a secret scan, a workflow security scan, a dead-code scan, a
dependency-declaration check in a gate (deptry is named in the 11-22 handoff only), random test
order, `cargo deny` or `cargo audit`, Miri, a duplication scan in a gate (jscpd ran once, for the
[duplication census](../records/2026-11-12-duplication-census/README.md)).

## 3. Automated pass: what to add

In run order. Each entry says what it finds, why it matters here, the command and its limits.
"Report only" means one run at the audit with the output triaged into the record.

### 3.1 Secret scan over the full history: gitleaks

- **Finds.** Keys, tokens and passwords in every commit, not only the current tree.
- **Why here.** Both repos are public and neither has a secret scan. The product handles masking
  keys and vault credentials, and test fixtures are the usual place for a real one to slip in. A
  secret in history stays public after the file is deleted.
- **Run.** `gitleaks git -v --log-opts="--all" --redact --report-format json --report-path gitleaks.json .`
  for history, then `gitleaks dir -v .` for the working tree. Accept known test fixtures with a
  baseline: `--baseline-path gitleaks.json`, or fingerprints in `.gitleaksignore`.
- **Limits.** Pattern matching, so planted test secrets show up as findings: expect noise from the
  F31 secret-injection corpus and triage it once. gitleaks 8.30.1 is feature complete and gets
  security fixes only; its author's successor, betterleaks, is still a release candidate.
- **Could become a gate.** Yes, with a baseline. This is the one addition with a clear case.
- **Reference.** <https://github.com/gitleaks/gitleaks> (MIT).

### 3.2 Workflow security: zizmor

- **Finds.** Unsafe GitHub Actions patterns: template injection from untrusted input, dangerous
  triggers, wide token permissions, actions not pinned to a commit, cache poisoning, secrets
  leaking to logs.
- **Why here.** The engine has 13 workflows, some on self-hosted runners, and the release
  workflows build and sign what users install. actionlint, which the CLI uses, checks that a
  workflow is correct; it has only two security checks.
- **Run.** `uvx zizmor --pedantic --offline .` in each repo. `--pedantic` is needed because the
  self-hosted-runner audit is off by default. Run once more with a token and without `--offline`
  for the four online audits, which include known-vulnerable actions.
- **Limits.** Static. It does not read the scripts a workflow calls.
- **Reference.** <https://github.com/zizmorcore/zizmor> (MIT). GitHub's own guidance, "Pin
  references to actions to a commit SHA":
  <https://docs.github.com/en/actions/reference/security/secure-use>.

### 3.3 Dependency declarations: deptry

- **Finds.** Imports with no declared dependency (DEP001), declared dependencies nothing imports
  (DEP002), imports that work only through a transitive dependency (DEP003), and dev dependencies
  used in shipped code (DEP004).
- **Why here.** Both packages have several optional extras (`cloud`, `perf`, `mutation`,
  `layers`). A module that imports an extra's package with no guard passes every test in the full
  dev environment and fails on a base install. The 11-22 handoff already names deptry as a check
  to run at the audit.
- **Run.** Inside the project environment: `uv run --with deptry deptry src`. Configure under
  `[tool.deptry]`; map import names that differ from package names with
  `[tool.deptry.package_module_name_map]`.
- **Limits.** It must run inside the project's virtual environment. It does not see imports under
  `TYPE_CHECKING`, and it sees `importlib.import_module` only with a literal argument.
- **Reference.** <https://github.com/fpgmaas/deptry> (MIT).

### 3.4 Dead code: vulture

- **Finds.** Functions, classes, attributes and imports that nothing references, and code after a
  `return` or `raise`.
- **Why here.** The proportionality audit (packages C and G) found dead modules and
  impossible-state code by reading. vulture finds the same class by machine. Rows 24zj
  PROP-SURFACE and RATCHET-BURNDOWN shrink the same surface.
- **Run.** `uvx vulture src tests --min-confidence 80`, then again at 60 for the long list.
  Passing `tests` as a path stops test-only use from hiding; drop it to see what only tests use.
  Record accepted false positives in a whitelist module: `vulture src --make-whitelist > whitelist.py`.
- **Limits.** It matches names, not scopes, so a use of the same name anywhere hides dead code.
  Anything reached by registry, entry point, `getattr` or a Typer decorator is reported as unused.
  Confidence is fixed per kind of code (100% for unreachable code and unused arguments, 60% for
  functions and attributes). Report only.
- **Reference.** <https://github.com/jendrikseipp/vulture> (MIT).

### 3.5 Rust supply chain: cargo-deny, with cargo-audit

- **Finds.** Crates in `Cargo.lock` with a RustSec advisory, unmaintained or yanked crates,
  licences outside an allow list, duplicate versions, and crates from an untrusted source.
- **Why here.** pip-audit covers the Python lock. Nothing covers `E:decoy-engine-native/Cargo.lock`,
  and the native companion ships inside the signed bundle. The licence check matters for the NOTICE
  file under FSL-1.1-ALv2.
- **Run.** `cargo install --locked cargo-deny`, `cargo deny init`, then `cargo deny check`. For
  advisories only, `cargo install cargo-audit --locked && cargo audit` is enough.
- **Limits.** Known advisories only. `cargo audit bin` on a built extension gives a partial list
  unless the build used `cargo auditable`.
- **Could become a gate.** Yes, beside the pip-audit job in `E:.github/workflows/security.yml`.
- **References.** <https://github.com/EmbarkStudios/cargo-deny> (MIT or Apache-2.0),
  <https://github.com/rustsec/rustsec/tree/main/cargo-audit>.

### 3.6 A second advisory source: OSV-Scanner

- **Finds.** Known vulnerabilities from the OSV database, in `uv.lock`, `requirements.txt` and
  `Cargo.lock` in one run. Optional licence summary.
- **Why here.** The CLI has no advisory job: `C:requirements-certified.txt` and
  `C:requirements-dev.lock` are not scanned, and the certified file is what the bundle ships. For
  the engine it is one tool for both lock formats and a second database beside the PyPA one that
  pip-audit reads. For the engine it is report only: if it finds nothing pip-audit and cargo-deny
  miss, drop it. For the CLI, this or a pip-audit job is a gate candidate.
- **Run.** `osv-scanner scan source -r .`; licences with `osv-scanner --licenses="MIT,Apache-2.0,BSD-3-Clause" .`.
- **Limits.** `requirements.txt` is best effort when it is not a full lock.
- **Reference.** <https://github.com/google/osv-scanner> (Apache-2.0).

### 3.7 Wider static analysis: Semgrep registry rules, and one Bandit diff

- **Finds.** Semgrep: injection, unsafe deserialization, weak crypto calls, subprocess and path
  handling mistakes, by pattern and by taint flow inside one file. Bandit: the original of ruff's
  `S` rules.
- **Why here.** The engine runs one custom Semgrep rule file today. The registry packs are a
  broader net for a one-time pass. The Bandit run answers one question: does ruff `S` miss
  anything Bandit reports.
- **Run.** `semgrep scan --config p/python --config p/security-audit --metrics=off --sarif --output semgrep.sarif src`.
  Then `uvx bandit -r src -f json -o bandit.json` and compare with `ruff check --select S`.
- **Limits.** The Community engine works inside one function or one file. Its README says it
  "will miss many true positives", and `p/security-audit` is noisy on purpose. The registry rules
  are under the Semgrep Rules License, which allows internal use and forbids redistribution: do
  not copy registry rules into the repo. `--metrics=off` stops telemetry, but `p/...` packs are
  still downloaded.
- **References.** <https://github.com/semgrep/semgrep> (engine LGPL-2.1),
  <https://semgrep.dev/legal/rules-license>, <https://github.com/PyCQA/bandit> (Apache-2.0).

### 3.8 Ruff in report mode, wider than the gate

- **Finds.** Broad excepts, untyped `Any`, string paths, `open()` with no encoding, commented-out
  code, complex functions, boolean-flag arguments, unused arguments, private-member access.
- **Why here.** The CLI `lintdebt` step already counts some of these. The audit wants the full
  count once for both repos, to size the debt named in the 11-22 handoff (457 broad excepts in the
  engine at that date).
- **Run.**
  `ruff check --select BLE,S,PGH,ANN401,PTH,PLW1514,ERA,C90,PL,TRY,FBT,ARG,SLF,PERF,FURB --preview --exit-zero --statistics src`.
  `--preview` is needed because `PLW1514` (encoding) and `PLR1702` (nesting depth) are preview rules.
- **Limits.** Counts, not findings. Use them to pick files for the manual pass and to extend the
  `lintdebt` baseline. Ruff has no cognitive-complexity rule.
- **Reference.** <https://docs.astral.sh/ruff/rules/>.

### 3.9 Complexity and duplication: complexipy and jscpd

- **Finds.** complexipy: cognitive complexity per function, which counts nesting, so it tracks
  how hard a function is to read better than branch count does. jscpd: copied blocks.
- **Why here.** Row TNR-LIFECYCLE names five high-branch functions. A full ranking shows whether
  those five are the worst and what comes next. The duplication census used jscpd 4; a rerun at
  the audit shows whether DUP-GUARDS held the line. Its item D1 (jscpd in `gates.sh`) is still open.
- **Run.** `uvx complexipy src --max-complexity-allowed 15 --output-format json`.
  `npx jscpd src --min-tokens 70 --reporters json,markdown`; gate only new clones with
  `--baseline`, never with a global threshold.
- **Limits.** jscpd compares tokens, so a copy with renamed variables needs `--ignore-identifiers`.
  jscpd 5 is a rewrite in Rust: check that its counts compare with the census before reading a trend.
- **References.** <https://github.com/rohaquinlop/complexipy> (MIT),
  <https://github.com/kucherenko/jscpd> (MIT). Method: G. Ann Campbell, "Cognitive Complexity"
  (SonarSource), <https://www.sonarsource.com/resources/cognitive-complexity/>; T. J. McCabe, "A
  Complexity Measure", IEEE TSE 1976, <https://doi.org/10.1109/TSE.1976.233837>.

### 3.10 Hotspots: where to read first

- **Finds.** Files that change often and are complex. A hotspot is where a defect is most likely
  and where a cleanup pays back most. Change coupling finds files that change together with no
  import between them, which is a hidden dependency.
- **Why here.** The engine is about 250,000 lines of Python. No audit reads all of it with the
  same care. The ranking sets the order for section 5 and gives STRUCTURE-REVIEW and TNR-ROUTES
  an evidence base that is not a reviewer's impression.
- **Run.**

  ```bash
  git log --all --numstat --date=short --pretty=format:'--%h--%ad--%aN' --no-renames --after=2026-06-01 > maat.log
  java -jar code-maat-1.0.4-standalone.jar -l maat.log -c git2 -a revisions > revisions.csv
  java -jar code-maat-1.0.4-standalone.jar -l maat.log -c git2 -a coupling > coupling.csv
  ```

  Join `revisions.csv` with a complexity number per file (the complexipy JSON from 3.9, or line
  count) and sort by the product. Without Java, `git log --format= --name-only --since=2026-06-01 | sort | uniq -c | sort -rn`
  gives the change count alone.
- **Limits.** code-maat is dormant (its analyses moved into the commercial CodeScene), but its
  input is a plain git log, so it still works. Squash merges make each PR one change, which is the
  right unit here. Large mechanical moves (H-1 splits, `check_pure_move`) inflate the count: pick
  the `--after` date with that in mind.
- **References.** Adam Tornhill, *Your Code as a Crime Scene*, 2nd edition, Pragmatic Bookshelf,
  2024. Tool: <https://github.com/adamtornhill/code-maat> (GPL-3.0; run as a tool, not linked in).

### 3.11 Rust: unsafe inventory and unused crates

- **Finds.** `clippy::undocumented_unsafe_blocks` flags an `unsafe` block with no `// SAFETY:`
  comment; `clippy::multiple_unsafe_ops_per_block` makes each unsafe operation carry its own
  reason. cargo-geiger counts `unsafe` in the crate and in every dependency. cargo-machete lists
  crates that are declared and not used.
- **Why here.** The native crate is about 8,000 lines with few `unsafe` sites, all at the Arrow and
  Python boundary. A comment per site is cheap now and is what a later reviewer needs.
- **Run.** `cargo clippy --all-targets -- -D warnings -W clippy::undocumented_unsafe_blocks -W clippy::multiple_unsafe_ops_per_block`;
  `cargo geiger`; `cargo machete`. One report-only pass with `-W clippy::pedantic`.
- **Limits.** `clippy::restriction` must not be enabled as a group. cargo-geiger gives numbers, not
  verdicts.
- **References.** <https://github.com/rust-lang/rust-clippy>,
  <https://github.com/geiger-rs/cargo-geiger>, <https://github.com/bnjbvr/cargo-machete>.
  Checklists for the manual pass on unsafe code: the Rustonomicon
  (<https://doc.rust-lang.org/nomicon/>) and the ANSSI Secure Rust Guidelines
  (<https://anssi-fr.github.io/rust-guide>).

## 4. Test strength: does a green suite mean anything

Coverage says which lines ran. These methods say whether a test would notice a wrong line. Use
what exists first.

### 4.1 Mutation testing: widen the scope that exists

- **Method.** Change one operator or constant, run the tests, and count the changes no test
  catches. Each survivor is a line the suite does not check.
- **Why here.** It is the direct test for the "weakened assertions" and "tests that assert the
  mock" items in the 11-22 handoff. `[tool.mutmut]` covers seven files today (FF1, secret
  providers, the key provider).
- **How.** Add files to `only_mutate` one package at a time and read verdicts through
  `E:scripts/tq_mutate.py`, never raw mutmut output: mutmut's "survived" and "timeout" verdicts
  are wrong on the heavy suites, for the reason that script's header records. Order by hotspot
  rank (3.10) and by trust boundary: `determinism/`, `fileaccess/`, `safe_output/`,
  `publication/`, `vault`. For Rust:
  `cargo mutants -f 'src/derive.rs' -f 'src/canonicalize.rs'`; outcomes are caught, missed,
  unviable and timeout, and only missed and timeout need action.
- **Limits.** mutmut 3 changes code inside functions only. A full-engine run is not practical:
  Google's practice is to mutate changed code only and to suppress mutants that are not worth a
  test. Scheduled per package, never pre-merge.
- **References.** <https://github.com/boxed/mutmut>, <https://mutants.rs/>. Petrović and
  Ivanković, "State of Mutation Testing at Google", ICSE-SEIP 2018,
  <https://research.google/pubs/state-of-mutation-testing-at-google/>; Petrović, Ivanković, Fraser
  and Just, "Practical Mutation Testing at Scale", IEEE TSE 2021, <https://arxiv.org/abs/2102.11378>.

### 4.2 Random test order: pytest-randomly

- **Finds.** Tests that pass only in file order because one test leaves state for the next:
  module caches, environment variables, a registered Faker provider, a seeded global RNG.
- **Why here.** The suites run on pytest-xdist, which already changes which tests share a process,
  so some order dependence is present and shows up as an occasional flaky failure. A fixed, printed
  seed turns that into a failure that can be replayed. The engine's own determinism claim makes a
  leaked RNG state more than a test problem.
- **Run.** `uv run --with pytest-randomly pytest -p randomly tests/unit`; replay with
  `-p randomly --randomly-seed=<printed seed>`. Start report only: the first runs will fail.
- **Limits.** It reseeds `random`, NumPy's legacy state and Faker before every test, which can hide
  a test that relied on a leaked seed; `--randomly-dont-reset-seed` shows those. Version 5.1 needs
  Python 3.11 or later and the engine supports 3.10: run on 3.11 or pin an older release.
- **Reference.** <https://github.com/pytest-dev/pytest-randomly> (MIT).

### 4.3 Property tests: stateful tests and frame strategies

- **Method.** State an invariant, and let the tool search for an input that breaks it and shrink it
  to the smallest case.
- **Why here.** `E:tests/property/` covers the primitives. Two gaps are worth one pass. Stateful
  tests (`RuleBasedStateMachine`) generate sequences of calls, which suits the vault, the scratch
  manager and the resume and publication lifecycles, where the bug is in the order of operations.
  `polars.testing.parametric.dataframes` and `hypothesis.extra.pandas` generate whole frames with
  nulls and mixed types, which suits the route-parity claim: the same config and seed must give
  the same bytes on the native route and the pandas route.
- **Limits.** The Polars strategies are marked unstable. Current Hypothesis needs Python 3.11.
  CrossHair, the symbolic backend for Hypothesis, cannot see into Polars or pyarrow kernels and
  helps on pure-Python logic only: try it on the reason-code and config-validation code, or skip it.
- **References.** <https://hypothesis.readthedocs.io/en/latest/stateful.html>,
  <https://docs.pola.rs/api/python/stable/reference/testing.html>. Claessen and Hughes,
  "QuickCheck: A Lightweight Tool for Random Testing of Haskell Programs", ICFP 2000.

### 4.4 Crypto vectors: Wycheproof

- **Finds.** Edge cases in a crypto primitive that known-answer tests from the standard do not
  include.
- **Why here.** Wycheproof now ships AES-FF1 vectors for many radixes, beside HKDF and HMAC
  vectors. `E:tests/vectors/` and the FF1 oracle already cite Wycheproof: check that the FF1 files
  (`aes_ff1_radix*_test.json`, `aes_ff1_base*_test.json`) are in use, in both the Python path and
  the Rust path.
- **Also check.** The NIST SP 800-38G Rev. 1 second public draft (2025-02-03), which
  `E:src/decoy_engine/transforms/_ff1.py` already cites, removes FF3, raises the minimum domain
  size and forbids floating-point arithmetic in FF1. Before release, read the CSRC page for a
  final version and compare its limits with the engine's.
- **References.** <https://github.com/C2SP/wycheproof> (Apache-2.0; moved from `google/wycheproof`),
  <https://csrc.nist.gov/pubs/sp/800/38/g/r1/2pd>.

### 4.5 Undefined behaviour in Rust: cargo-careful, then Miri

- **Finds.** Out-of-bounds access, use after free, uninitialised reads, alignment and aliasing
  violations.
- **Why here.** The crate has `unsafe` at the Arrow FFI boundary. ASan and TSan run today. Miri
  finds more kinds of undefined behaviour but cannot call foreign functions, so it cannot run any
  test that touches Python or pyarrow. cargo-careful builds the standard library with extra checks
  and does work across FFI.
- **Run.** `cargo +nightly careful test` on everything. `cargo +nightly miri test` only on the
  pure-Rust core (derive, canonicalize, the FF1 arithmetic), behind functions with no PyO3 types.
- **Limits.** Both need nightly. Each tests the executions the tests reach, not all of them.
- **References.** <https://github.com/RalfJung/cargo-careful>, <https://github.com/rust-lang/miri>.

### 4.6 Coverage on changed lines

The engine has a diff-coverage ratchet (`E:scripts/tq_coverage.py`). The CLI has none.
`diff-cover coverage.xml --compare-branch=origin/main --fail-under=80` is the standard tool if the
CLI wants the same; it needs Python 3.11. Low priority: the CLI is thin and its e2e tests do the work.

## 5. AI-assisted review

The tools above find what a rule can describe. An AI review reads for what a rule cannot: logic
that does not match its docstring, a fallback that hides an invariant, a check in the wrong layer.

### 5.1 What to run

| Scope | Command | Notes |
|---|---|---|
| One package, correctness | `/code-review high <path>` | Takes a path, a branch or a PR. Levels `low` to `max`. Follows `CLAUDE.md` and a root `REVIEW.md` |
| Whole audit, many packages | a dynamic workflow (ask Claude to "use a workflow") | Independent agents per package, then agents that try to disprove each finding. This is the "How" of section 3 of the 11-22 handoff |
| Security, whole codebase | the Claude Security plugin: `/plugin install claude-security@claude-plugins-official`, then `/claude-security`, "Scan codebase" | Multi-agent, with an independent check of every finding |
| Security, one branch | `/security-review` | Diff against the default branch only. Not a whole-repository scan |
| Cleanup lens | `/simplify <target>` | Applies fixes, so use it in remediation PRs, not inside the read-only audit |
| Scripted, self-hosted runner | `claude -p "/code-review high src/decoy_engine/plan"` | Works without a terminal. Do not pass `--bare`: it skips skills and `CLAUDE.md` |

`/code-review ultra` (cloud, every finding reproduced, billed per run) is the heavy option for the
release-blocking packages, on the owner's ask only, as the 11-22 handoff says for `max`.

### 5.2 How to make it worth trusting

- **Tools first.** Give each review agent the triaged tool output for its package, so it spends no
  effort on what a linter found.
- **Known findings in.** Give it the four existing reports (duplication census, proportionality
  audit, clean-architecture review, the TNR register) so each finding is matched to an id or
  marked new.
- **One lane per concern.** Correctness, security, test quality, and "documented claim against
  actual behavior" as separate passes, per `pre-release-audit.md`. A reviewer asked for everything
  reports the easy things.
- **Disprove every finding.** A second agent that did not write the finding tries to refute it
  from the code, with a reproduction for each BLOCKER or HIGH. A finding nobody could confirm is
  listed as unverified, not dropped and not reported as fact.
- **A different reviewer than the author.** The dev loop already gates with Codex and Dennis. The
  same rule holds at the audit: a session that wrote the code reviews it worse than a fresh one.

### 5.3 Limits to state in the report

- Anthropic's docs for its own review product say: "A review with no findings doesn't mean your
  code is error-free or secure." It reads code and does not build or run it.
- The one public cross-vendor benchmark found (Martian Code Review Bench: 50 pull requests, 173
  human-checked defects) reports top scores near 60 to 65 percent F1 in search summaries, and
  vendor-run benchmarks contradict each other. Treat every accuracy figure as a vendor claim.
- Studies of human review agree on the frame. Bacchelli and Bird (Microsoft, ICSE 2013) found
  that review finds fewer defects than people expect and that understanding the change is the hard
  part. The SmartBear study of Cisco data puts effective review at 200 to 400 lines at a time. Both
  point the same way as the hotspot ranking: review small scopes in priority order.

References: <https://code.claude.com/docs/en/code-review-local>,
<https://code.claude.com/docs/en/workflows>, <https://code.claude.com/docs/en/claude-security>,
<https://code.claude.com/docs/en/headless>, <https://code.claude.com/docs/en/ultrareview>,
<https://github.com/withmartian/code-review-benchmark>,
<https://www.microsoft.com/en-us/research/publication/expectations-outcomes-and-challenges-of-modern-code-review/>,
<https://google.github.io/eng-practices/review/reviewer/>.

## 6. Manual review: order and checklists

1. **Reading order.** Hotspots first (3.10), then trust boundaries whatever their rank: the key
   provider and secret providers, file access, safe output, publication and delivery, the
   installer and `decoy upgrade`, the native FFI layer.
2. **Threat model.** One STRIDE pass per trust boundary, using the four questions of the OWASP
   Threat Modeling Cheat Sheet. [release-gates.md](../roadmap/release-gates.md) lists a threat
   model for the installer and upgrade boundary and the local token vault as a review item that is
   not adopted. The audit is the natural place to do it.
3. **Checklist.** OWASP ASVS 5.0.0 is written for web applications. For a CLI and a library, use
   the chapters on cryptography, secrets and configuration, file handling, logging and error
   handling, and skip the session and browser chapters. Cite requirement ids with the version. The
   OWASP Code Review Guide is at v2.0 and its repository was archived in April 2025: use it as
   background only.
4. **Process checklist.** The OpenSSF Concise Guide is one page of release hygiene. `scorecard --local .`
   runs the file-based OpenSSF Scorecard checks; the checks that read GitHub settings will score
   low while hosted CI is off, and that is expected.
5. **What a reviewer does that a tool cannot.** Google's guide gives the standard: approve a
   change once it improves the health of the code, and look at design, function, complexity,
   tests and naming in that order.

References: <https://github.com/OWASP/ASVS>,
<https://cheatsheetseries.owasp.org/cheatsheets/Threat_Modeling_Cheat_Sheet.html>,
<https://learn.microsoft.com/azure/security/develop/threat-modeling-tool-threats>,
<https://best.openssf.org/Concise-Guide-for-Developing-More-Secure-Software>,
<https://github.com/ossf/scorecard>, <https://cwe.mitre.org/top25/> (labels for findings),
<https://csrc.nist.gov/pubs/sp/800/218/final> (NIST SSDF 1.1). Architecture rules as tests: Ford,
Parsons, Kua and Sadalage, *Building Evolutionary Architectures*, 2nd edition, O'Reilly, 2022. The
sentries and the import-linter contract are fitness functions in that book's sense.

## 7. Looked at and not recommended

| Tool | Why not |
|---|---|
| CodeQL CLI | Its licence allows analysis only of a codebase under an OSI-approved licence, or with paid GitHub Advanced Security. FSL-1.1-ALv2 is not OSI-approved. Ask GitHub before any use; Semgrep covers the one-time pass |
| SonarQube Community Build | A server to run for one audit. It analyses the main branch only, and its rules overlap ruff, mypy and the sentries |
| radon, xenon, wily | No release since 2023 to 2024. Ruff `C901` and the `PLR09` rules plus complexipy cover the same ground |
| pyright or ty as a second type checker | They disagree with mypy by design, so a second gate means two sets of ignores. ty reached 1.0 on 2026-12-01 and still adds new errors in minor releases. One report-only run of `uvx ty check` at the audit is cheap; a gate is not |
| tach | import-linter already enforces the layers, and import-linter has `forbidden`, `independence`, `protected` and `acyclic_siblings` contracts for what is left. tach has one maintainer |
| cosmic-ray | Runs the whole test command per mutant. mutmut with `tq_mutate.py` is already tuned for this suite |
| Opengrep | No maintained rule set of its own; its fork of the Semgrep rules is archived |
| TruffleHog | Its live-credential check sends candidate secrets to third-party services. Run it only if gitleaks finds something that needs that check |
| detect-secrets | Does not scan history; no release since 2024 |
| cargo-vet, cargo-crev | A standing review process for every dependency, not an audit step. Reconsider when an enterprise buyer asks for it |
| cargo-semver-checks | Checks a Rust library API. The native crate's contract is its Python surface, which it does not see |
| Kani | A model checker that could prove the FF1 index arithmetic for all inputs. Worth a spike only if a mutant or a fuzz finding lands there |
| Hosted review bots (CodeRabbit, Greptile, Copilot review and others) | Per-seat products for pull requests, not for a whole-codebase audit. The dev loop already has two independent gates per PR |

## 8. Order and cost

| Step | What | Effort |
|---|---|---|
| 1 | gitleaks, zizmor, cargo-deny, deptry, OSV-Scanner on both repos | Under an hour to run; triage depends on the noise |
| 2 | vulture, ruff report mode, complexipy, jscpd, hotspot ranking | An hour to run; the output is the reading order |
| 3 | Semgrep packs, the Bandit diff, the clippy unsafe lints, cargo-geiger, cargo-machete | Half a day with triage |
| 4 | pytest-randomly on the unit suites; mutation runs on the first three packages by rank; the Wycheproof FF1 check; cargo-careful | Days of machine time, little reading |
| 5 | AI review lanes per package with a verification pass; the STRIDE pass | The main budget of the audit |
| 6 | Decide which of gitleaks, zizmor, cargo-deny, deptry and a CLI advisory scan become gates | One owner decision after triage |

Steps 1 and 2 are read-only and do not depend on the alpha tag. They can run in spare capacity
before the build ends, the same way the QA fix rows do.

## 9. How this was researched, and what was not verified

Researched 2026-12-10. The session's network policy allowed GitHub, PyPI, crates.io, the npm
registry and the Claude documentation site, and blocked the other hosts.

- **Read at the source.** Versions, licences and release dates (registry APIs). Commands, options
  and stated limits for every tool in sections 3 and 4 (each project's README or docs source in
  its repository). The CodeQL licence text. The Claude Code commands in section 5. The import-linter
  contract types. The Bacchelli and Bird abstract. The Martian benchmark README.
- **From search summaries only, page not opened.** The Semgrep rules licence terms; the NIST SP
  800-38G draft details beyond what the engine already cites; the SmartBear review-rate numbers;
  the benchmark scores in 5.3; book publication details; the Google mutation-testing papers and
  the QuickCheck paper (titles and venues only); CodeScene pricing.
- **Links to blocked hosts.** The links to `docs.astral.sh`, `readthedocs.io`, `docs.pola.rs`,
  `semgrep.dev`, `owasp.org`, `csrc.nist.gov`, `learn.microsoft.com`, `docs.github.com`,
  `doc.rust-lang.org`, `mutants.rs`, `research.google` and `arxiv.org` are the addresses the
  projects themselves publish. They were not loaded in this session.
- **Versions seen.** gitleaks 8.30.1, zizmor 1.33.1, deptry 0.25.1, vulture 2.16, cargo-deny
  0.22.3, cargo-audit 0.23.0, OSV-Scanner 2.7.1, semgrep 1.189.0, bandit 1.9.4, ruff 0.17.7,
  complexipy 9.0.0, jscpd 5.4.3, mutmut 3.10.0, cargo-mutants 27.1.0, pytest-randomly 5.1.0,
  diff-cover 12.0.0, cargo-careful 0.4.10, cargo-geiger 0.14.0, cargo-machete 0.10.1, ty 1.4.0.
  Pin whatever the audit uses and record it.

Whoever runs the audit should open the unverified pages once from an open network before citing
them in the audit report.

## 10. Open questions for the owner

1. Run steps 1 and 2 of section 8 now, in spare capacity, or hold them for the alpha tag?
2. After triage, which of gitleaks, zizmor, cargo-deny, deptry and an advisory scan of the CLI
   locks become standing gates in `gates.sh` and `security.yml`?
3. Is the threat model for the installer and upgrade boundary and the local token vault (a review
   item in release-gates, not adopted) part of the alpha audit?
4. Mutation scope: which packages after the seven files covered today? Proposed: `determinism/`,
   `fileaccess/`, `safe_output/`.
