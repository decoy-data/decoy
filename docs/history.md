# History index

Status: current

Old plans, records and ledgers are not in the main tree. They stay in git history.
The tag `docs-history-2026-12` points at the last commit that holds them. Until the tag exists, the
index stands in for it with commit `3a1e792b`.

Read an old file:

```
git show docs-history-2026-12:docs/plans/<name>.md
git ls-tree -r --name-only docs-history-2026-12 docs/plans docs/records docs/archive
git grep -n WORDS docs-history-2026-12 -- docs/plans docs/records docs/archive
```

Bring one back to read it next to the code: `git restore --source=TAG -- PATH`.
A link from a page goes to the tagged file: `blob/docs-history-2026-12/PATH` on GitHub.

A plain mention of an old path in code, tests or docs must be in this table, or exist.
A clickable link must resolve. Tests check both.
Do not edit the table by hand. `scripts/dev/docs_history.py` writes it. The last column
comes from `scripts/dev/docs_history_notes.toml`.

| Path | What it was | Where it stands now |
|---|---|---|
| `docs/archive/2026-11-18-roadmap-before-split.md` | Roadmap before the 2026-11-18 split (snapshot) | - |
| `docs/archive/README.md` | Docs archive | - |
| `docs/archive/shipped-2026-10-11-to-2026-10-24.md` | Shipped log archive: 2026-10-11 to 2026-10-24 | Measured numbers kept in `docs/benchmarks.md` in the engine repository. |
| `docs/archive/shipped-programs-history.md` | Shipped log archive: programs and older history | Measured numbers kept in `docs/benchmarks.md` in the engine repository. |
| `docs/archive/shipped-up-to-2026-10-11.md` | Shipped log archive: up to 2026-10-11 | - |
| `docs/plans/2026-06-26-cli-capability-adds.md` | Decoy CLI — Capability Adds (C1) Implementation Plan | - |
| `docs/plans/2026-07-24-dps-cli-fit-rewire.md` | DPS-CLI: rewire `decoy fit` to the typed-carrier DP API | The two fit modes and the --epsilon rule are in the docstring of src/decoy/cli/fit/__init__.py. |
| `docs/plans/2026-07-24-oom-checker-cli-v1.md` | Plan: OOM checker, CLI-first v1 | The limits of the capacity check are in the docstring of src/decoy/cli/preflight/__init__.py. The narrow error match is in src/decoy/cli/run/_errors.py. |
| `docs/plans/2026-09-24-cli-native-packaging-default-on.md` | Phase 3.1: CLI native packaging default-on-when-present | The native gate and its known gap are in the docstring of src/decoy/_native_gate.py. |
| `docs/plans/2026-09-30-cli-source-format-dispatch.md` | CLI source reading by declared format (Rust engine program A5a + A5b) | - |
| `docs/plans/2026-10-22-cli-distribution-and-packaging-spec.md` | Decoy CLI Distribution and Packaging Spec | - |
| `docs/plans/2026-10-23-cli-interface-redesign.md` | Decoy CLI interface redesign — pre-release capability audit & command-surface plan | - |
| `docs/plans/2026-10-23-cli-redesign-s1-foundations.md` | S1 build plan — Foundations: conventions, deletions, anti-drift | - |
| `docs/plans/2026-10-23-cli-redesign-s2-validate-gate.md` | S2 build plan — the `validate` pre-run gate | - |
| `docs/plans/2026-10-23-cli-redesign-s3-scan-list-show.md` | S3 build plan — `scan` + `list`/`show` | - |
| `docs/plans/2026-10-23-cli-redesign-s4-report-stateless.md` | S4 build plan — `report` consolidation + stateless CLI (D3) | - |
| `docs/plans/2026-10-23-cli-redesign-s5-run-flags.md` | S5 build plan — `run` capability flags (+ disguise-wiring escalation) | - |
| `docs/plans/2026-10-23-cli-redesign-s6-query.md` | S6 build plan — `decoy query` (+ privacy-metrics deferral) | - |
| `docs/plans/2026-10-23-cli-redesign-sprints.md` | Decoy CLI redesign — sprint plan | - |
| `docs/plans/2026-10-23-validate-consolidation-writeup.md` | CLI check consolidation: `decoy validate` as the single pre-run gate (writeup) | - |
| `docs/plans/2026-10-24-cli-duckdb-in-source.md` | Build plan, DuckDB-in CLI source (B-1 slice) | - |
| `docs/plans/2026-10-28-b1-cli-tokenize-completion-remote.md` | B-1 CLI tokenize/detokenize + local vault: completion plan for a remote worker | - |
| `docs/plans/2026-10-28-b2-cli-launch-completion-remote.md` | B-2 CLI-LAUNCH packaging: completion plan + remediation addendum | - |
| `docs/plans/2026-10-30-init-wizard-spec.md` | `decoy init` wizard: design spec | Kept in `docs/guides/decoy-language/05-checks-and-subsets.md` in the CLI repository. |
| `docs/plans/2026-11-06-validate-always.md` | VALIDATE-ALWAYS: `decoy run` runs the whole `decoy validate` gate first | The shared gate and its refusal text are in src/decoy/cli/gate/_layers.py. |
| `docs/plans/2026-11-07-init-wizard.md` | INIT-WIZARD: `decoy init` as a review wizard (CLI roadmap row 32b) | - |
| `docs/plans/2026-11-08-init-wizard-phase-1a.md` | INIT-WIZARD Phase 1a: the first `decoy init` wizard (CLI roadmap row 32b) | - |
| `docs/plans/2026-11-19-decoy-language-commands.md` | DECOY-LANG commands: `decoy` reads, formats, converts and writes `.decoy` | - |
| `docs/plans/2026-11-19-decoy-language-completion.md` | DECOY-LANG: plan to completion | - |
| `docs/plans/2026-11-19-decoy-language-syntax-trial.md` | DECOY-LANG step 0: syntax trial for groups A, B and D | - |
| `docs/plans/2026-11-19-decoy-language.md` | DECOY-LANG: a small language for writing Decoy pipelines | - |
| `docs/plans/2026-11-20-qa-beta-program.md` | QA-BETA: agent beta testing, a shared corpus and a mechanical oracle for the V1 QA pass | - |
| `docs/plans/2026-11-22-native-missing-warn-c1.md` | NATIVE-MISSING-WARN C1: the CLI prints the engine's native fallback notice | - |
| `docs/plans/2026-11-23-dup-freeze-cl4.md` | 24zf DUP-FREEZE CL4: one exit-code owner and one error emitter on the run, demo, fit and scan hot la | - |
| `docs/plans/2026-11-23-freeze-output-o2.md` | FREEZE-OUTPUT O2: compressed CSV targets stop storing the staging name and the write time | - |
| `docs/plans/2026-11-25-cli-split-fit.md` | CLI-SPLIT S3: split `cli/fit.py` into a package | - |
| `docs/plans/2026-11-25-prop-shims-d6-manifest.md` | 24zk PROP-SHIMS D6 manifest half: `report diff` refuses an evidence manifest entry with no `format` | - |
| `docs/plans/2026-11-28-d6-manifest-display-boundary.md` | D6-manifest redesign: one display boundary for report output (PR #416) | The URL display rules are in the docstring of src/decoy/safe_url.py. |
| `docs/plans/2026-12-02-cli-split-preflight.md` | CLI-SPLIT S2: split `cli/preflight.py` into a package | - |
| `docs/plans/2026-12-03-94-s0a2.md` | CLI-REL S0a2: build_bundle split and `_rel_inputs` (roadmap row 94) | - |
| `docs/plans/2026-12-10-1-1-production-pipelines.md` | Decoy 1.1a: run in production pipelines, the core lanes | - |
| `docs/plans/2026-12-10-1-1b-resume.md` | Decoy 1.1b: `decoy run --resume RUN_DIR`, first cut (roadmap row 85, F23 resume, CLI half) | - |
| `docs/plans/2026-12-10-1-1c-evidence-sidecar.md` | Decoy 1.1c: the compiled pipeline in run evidence, first cut (LANG-SIDECAR) | - |
| `docs/plans/2026-12-10-1-1d-behavior-version.md` | Decoy 1.1d: BEHAVIOR-VERSION, the key and the contract for its first use | - |
| `docs/plans/2026-12-10-1-2a-secret-stores-params.md` | Release 1.2a: secret stores and parameters (rows 83, PIPE-PARAMS with RUN-PARAMS, CLIENT-KEYS parts  | - |
| `docs/plans/2026-12-10-release-hygiene.md` | RELEASE-HYGIENE: a clean public main in both repos | - |
| `docs/plans/2026-12-16-repo-cleanup.md` | REPO-CLEANUP: branches, rows and docs cleaned before launch | - |
| `docs/plans/2026-12-16-synthea-prodsim.md` | SYNTHEA-PRODSIM: Synthea data in the CLI test suite, and a CLI prod-sim harness | - |
| `docs/plans/stubs/1-1e-cloud-pipelines.md` | Stub 1.1e: cloud pipelines (roadmap row 64 CLI-CLOUD) | - |
| `docs/plans/stubs/1-1f-scan-baselines.md` | Stub 1.1f: a pinned scan baseline and `decoy scan --compare` (roadmap row 29, SCAN-MULTI S3-cli) | - |
| `docs/plans/stubs/1-2b-token-vault-mac.md` | 1.2b stub: token vault MAC and optional encryption (row TOKEN-VAULT-MAC) | - |
| `docs/plans/stubs/1-2c-rotation-and-key-id.md` | 1.2c stub: rotation, remap and the evidence key identifier (row 79b, CLIENT-KEYS part 3) | - |
| `docs/plans/stubs/1-2d-evidence-and-signing.md` | 1.2d stub: evidence registry, signed evidence and the crypto inventory (EV-0, row 72) | - |
| `docs/plans/stubs/1-2e-scan-baseline-and-drift.md` | 1.2e stub: scan baseline in evidence, drift and the structure check (rows 30, 32, DRIFT-LIGHT) | - |
| `docs/plans/stubs/tnr-check-table.md` | TNR-CHECK-TABLE stub: one table of plan compile checks | - |
| `docs/plans/stubs/tnr-cli-commands.md` | TNR-CLI-COMMANDS stub: one refusal path and smaller command bodies | - |
| `docs/plans/stubs/tnr-cli-publish.md` | TNR-CLI-PUBLISH stub: one publication mechanism | - |
| `docs/plans/stubs/tnr-cli-run-state.md` | TNR-CLI-RUN-STATE stub: typed run state in place of `RunContext` | - |
| `docs/plans/stubs/tnr-dead-private.md` | TNR-DEAD-PRIVATE stub: private engine code with no production caller | - |
| `docs/plans/stubs/tnr-ooc-pass.md` | TNR-OOC-PASS stub: one per-table pass for the out-of-core route | - |
| `docs/plans/stubs/tnr-postcheck-one.md` | TNR-POSTCHECK-ONE stub: one post-mask check engine | - |
| `docs/plans/stubs/tnr-reason-catalog.md` | TNR-REASON-CATALOG stub: declare each reason code once | - |
| `docs/plans/stubs/tnr-stage-dir.md` | TNR-STAGE-DIR stub: one stage folder in file access | - |
| `docs/records/2026-10-31-main-health-cli.md` | Main health audit: decoy CLI (repo `decoy`), `origin/main` d28fae25 | - |
| `docs/records/2026-11-02-f13-cli-mask-secret.md` | F13 CLI slices 4a-0, 4a, 4b: evidence record | - |
| `docs/records/2026-11-02-f13-cli-v1-fixes-round-2.md` | F13 CLI 4a/4b: V1 fixes, second pass: evidence record | - |
| `docs/records/2026-11-02-f30-c1a-build.md` | F30 C1a build record (CLI OTLP exporter, `--otel-endpoint`, `[otel]` extra) | - |
| `docs/records/2026-11-04-x0a-cli-build.md` | X0a CLI build record (part 1a: ratchet framework and sentry manifest) | - |
| `docs/records/2026-11-04-x0a-cli-registry.md` | X0a CLI registry record (part 1b: register the CLI allowlists) | - |
| `docs/records/2026-11-06-ci-l1-build.md` | CI-L1a build record (make the CLI main CI green) | - |
| `docs/records/2026-11-07-atomic-output-build.md` | ATOMIC-OUTPUT build record (2026-11-07) | - |
| `docs/records/2026-11-07-cli-dialect-build.md` | CLI-DIALECT Part C build record (read CSV sources with their declared dialect) | - |
| `docs/records/2026-11-07-cli-fmt-a2-build.md` | CLI-FMT Part A2 build record | - |
| `docs/records/2026-11-07-cli-fmt-b-build.md` | CLI-FMT Part B build record | - |
| `docs/records/2026-11-07-cli-fmt-build.md` | CLI-FMT Part A build record | - |
| `docs/records/2026-11-07-validate-always-p2-build.md` | VALIDATE-ALWAYS Part 2 build record (`decoy run` runs the validate gate) | - |
| `docs/records/2026-11-08-cli-baseline-build.md` | CLI-BASELINE build record (roadmap row 5b) | - |
| `docs/records/2026-11-08-cli-mac-tests-s1-build.md` | CLI-MAC-TESTS S1 build record (DP refusal code and host-target distribution tests) | - |
| `docs/records/2026-11-08-cli-mac-tests-s2-build.md` | CLI-MAC-TESTS S2 build record | - |
| `docs/records/2026-11-08-cli-qa-distribution-integrity.md` | QA record: distribution integrity (masking + generation), first-user pass | - |
| `docs/records/2026-11-08-cli-qa-first-user.md` | Decoy CLI QA report | - |
| `docs/records/2026-11-08-cli-qa-generation.md` | QA record: synthetic generation (no masking), first-user pass | - |
| `docs/records/2026-11-08-generation-completeness-audit.md` | Audit: generation strategies, completeness and usability across industries | - |
| `docs/records/2026-11-08-merge-v2-log.md` | V2-LOG from the 2026-11-08 merges | - |
| `docs/records/2026-11-10-cli-qa-generation-distribution-models.md` | QA record: distribution models for data generation (ten-question pass) | - |
| `docs/records/2026-11-10-di-repro/README.md` | Repro scripts: distribution-model QA re-test | - |
| `docs/records/2026-11-10-di-repro/c1_ident.yaml` | data file (yaml) | - |
| `docs/records/2026-11-10-di-repro/c1_indep.yaml` | data file (yaml) | - |
| `docs/records/2026-11-10-di-repro/cond_gen.yaml` | data file (yaml) | - |
| `docs/records/2026-11-10-di-repro/engine_check.py` | data file (py) | - |
| `docs/records/2026-11-10-di-repro/leak_gen.yaml` | data file (yaml) | - |
| `docs/records/2026-11-10-di-repro/make_data.py` | data file (py) | - |
| `docs/records/2026-11-10-di-repro/measure.py` | data file (py) | - |
| `docs/records/2026-11-10-di-repro/run-output.txt` | data file (txt) | - |
| `docs/records/2026-11-10-di-repro/run.sh` | data file (sh) | - |
| `docs/records/2026-11-10-di-repro/types_gen.yaml` | data file (yaml) | - |
| `docs/records/2026-11-11-f13-5v1-closeout.md` | F13 slice 5-v1 closeout: the CLI mask-secret tests | - |
| `docs/records/2026-11-12-ci-l1b-build.md` | CI-L1b build: CLI lane registries and the lane sentry | - |
| `docs/records/2026-11-12-duplication-census/README.md` | Census: duplicated code and uncentralized cross-cutting concerns (engine and CLI) | - |
| `docs/records/2026-11-12-duplication-census/REMEDIATION.md` | Remediation report: duplicated code and uncentralized concerns (engine and CLI) | - |
| `docs/records/2026-11-12-duplication-census/census.py` | data file (py) | - |
| `docs/records/2026-11-12-duplication-census/cli.md` | CLI duplication and cross-cutting census: triage | - |
| `docs/records/2026-11-12-duplication-census/engine-clones.md` | Engine duplication census: triage | - |
| `docs/records/2026-11-12-duplication-census/engine-data-io-regex.md` | Engine primitive call census, slice b2: triage | - |
| `docs/records/2026-11-12-duplication-census/engine-hashing-rng-serialization.md` | Engine primitive call census, slice b1 (hashing/HMAC, JSON, RNG, encodings, caching) | - |
| `docs/records/2026-11-12-duplication-census/engine-names-cochange.md` | decoy-engine duplication census: same-name functions, co-change pairs, wide commits | - |
| `docs/records/2026-11-12-f30-c1b-build.md` | F30 C1b build record (2026-11-12) | - |
| `docs/records/2026-11-14-config-explicit-c1a-build.md` | CONFIG-EXPLICIT C1a build record (2026-11-14) | - |
| `docs/records/2026-11-14-qa-readiness-map.md` | V1 QA readiness map: engine QA sections against the roadmap | - |
| `docs/records/2026-11-15-proportionality-audit/REMEDIATION.md` | Remediation report: over-built code, tests and docs (engine and CLI) | - |
| `docs/records/2026-11-18-1.0-scope-triage.md` | 1.0 scope triage (2026-11-18): what blocks 1.0 and what moves to 1.x | - |
| `docs/records/2026-11-18-win-lane.md` | Windows proof lane on the Dell (WIN-RUN) | - |
| `docs/records/2026-11-19-decoy-language-agent-trial.md` | Decoy language agent trial (milestone 6) | - |
| `docs/records/2026-11-21-engine-clean-architecture-review.md` | Engine clean-architecture review (2026-11-21) | - |
| `docs/records/2026-11-26-cli-par-s1-build.md` | CLI-PAR S1 build record | - |
| `docs/records/2026-12-08-run-stream-m1.md` | RUN-STREAM M1: how far `decoy run` streams, and what it costs | Measured numbers kept in `docs/benchmarks.md` in the engine repository. |
| `docs/records/2026-12-09-run-stream-m1-native.md` | RUN-STREAM M1 native cells: Mac mini with a healthy companion | Measured numbers kept in `docs/benchmarks.md` in the engine repository. |
| `docs/records/2026-12-09-seed-and-mask-key.md` | The seed and the mask key: one thing to learn for masking (2026-12-09) | Kept in `docs/roadmap/decisions.md` (the 2026-12-09 seed and mask key entry) in the CLI repository. |
| `docs/records/2026-12-10-enterprise-readiness-reconciliation.md` | Enterprise readiness after 1.5: reconciliation with the roadmap (2026-12-10) | - |
| `docs/records/2026-12-11-standard-run-8c32g.json` | data file (json) | - |
| `docs/records/2026-12-11-standard-run-8c32g.md` | Standard run: 10M rows, 3 tables, 8 cores and 32 GiB | - |
| `docs/records/2026-12-22-later-row-triage.md` | Later row triage | - |
| `docs/records/2026-12-23-cli-qa-checklist-reconciliation.md` | CLI QA checklist reconciled with the roadmap (2026-12-23) | - |
| `docs/records/2026-12-23-structure-review-pass-2.md` | Structure review, pass 2 (2026-12-23) | - |
| `docs/records/2026-12-26-cli-qa-exit-codes.md` | CLI QA run: exit codes and the output contract | - |
| `docs/records/2026-12-26-cli-qa-health.md` | CLI QA run: health group, CI integration and release build (groups 13 and 16) | - |
| `docs/records/lib-l1b2-evidence.md` | LIB L1b.2 (store core): build evidence | - |
| `docs/records/lib-l1b3-evidence.md` | LIB L1b.3 (refs and the retention policy model): build evidence | - |
| `docs/records/lib-l1c1-evidence.md` | LIB L1c.1 (index, freshness, remote filesystems): build evidence | - |
| `docs/records/lib-l1c2-evidence.md` | LIB L1c.2 (fsck and the `library` command group): build evidence | - |
| `docs/records/lib-l1d-evidence.md` | LIB L1d (library scratch): build evidence | - |
| `docs/records/lib-l3a-evidence.md` | LIB L3a (evidence half): build evidence | - |
| `docs/records/lib-l4a-evidence.md` | LIB L4a (library read commands and refs): build evidence | - |
| `docs/records/lib-l4b-evidence.md` | LIB L4b (prune, export, clean): build evidence | - |
| `docs/records/lib-l5a-evidence.md` | LIB L5a (engine ProgressSink into `decoy run`): build evidence | - |
| `docs/records/lib-reframe-2026-11-11.md` | LIB re-FRAME against current main (2026-11-11) | - |
