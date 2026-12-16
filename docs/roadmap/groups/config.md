# Config, validation and the init wizard

Status: current

Part of the roadmap: [ROADMAP.md](../../ROADMAP.md). Path shorthand (`E:`, `C:`, `P:`, vault) is defined there.

Rows keep their number from the pre-split track. A row number or section number that is not in a group file is a closed row or old section in the [snapshot](../../archive/2026-11-18-roadmap-before-split.md).

## 1.0

Blocks the 1.0 release.

| # | Item | Repo | State | Branch, plan or handoff | After |
|---|---|---|---|---|---|
| DECOY-LANG | The Decoy language (decided 2026-11-19: V1). `.decoy` files define pipelines; the CLI stays the control surface and the wizard plus hand editing stays for basic jobs. Decisions: O1 `decoy fmt`; O2 the run record keeps the compiled YAML beside the `.decoy` hash; O3 a folder with both `pipeline.yaml` and `pipeline.decoy` is refused; O4 `decoy init` writes `.decoy` by default, `--yaml` for YAML; O5 narrow subset-guard exemption for `lang/_subset.py`. | CLI | CLOSED (2026-12-05). The compiler, converter, formatter and guide merged (CLI #333, 2026-11-20). Commands S1 to S6 merged: one loader for every command (CLI #359), source positions (CLI #419), both-kinds route cells (CLI #444), `decoy fmt` and `decoy convert` (CLI #445), the project layout that lets a member hold `pipeline.decoy` (CLI #446), and `decoy init` writing `.decoy` by default (CLI #467 to #471). The init scan and scaffold part of S8 shipped in row INIT-SCAN-SCAFFOLD. S7 is row LANG-SIDECAR (1.1). The `decoy convert` part of S8 is 1.x (candidate below). | the language commands plan (revision 3) | none |
| VALIDATE-SUBSET-EDGES | `decoy validate` runs the subset edge-direction check, so a wrong-way edge fails at validate and not at run. Owner 2026-11-22 (V1 fast path) | CLI | CLOSED (CLI #463, 2026-12-01, slice C1): `decoy validate` and `decoy run` refuse a subset `follow` that names a link the config does not declare, with `subset_unknown_edge`. The engine edge check is engine #785 (in 0.28.5) | `C:docs/plans/2026-11-24-validate-subset-edges.md` (on `C:plan/validate-subset-edges`) | none |
| INIT-FK-KEYS | `decoy init` with several files keeps their shared key columns joinable. Today `decoy init customers.csv orders.csv --has-header -o pipeline.yaml` suggests `truncate(length: 3)` for `customers.customer_id` (an ICD-10 match) and `redact` for `orders.customer_id`; after the run every customer key is `C00` and every order key is `REDACTED`, and neither `validate` nor `run` warns. The scaffold gives a column name shared across the scanned tables one key-preserving strategy (`hash` in one namespace) and a comment line that names the likely relationship, and never suggests `truncate` or `redact` for a likely-unique key. Value-based FK discovery stays a scan candidate ([scan](scan.md)). Found by the CLI feature-gap audit. 1.0 by the broken-today test (decided 2026-12-09): `decoy init` on several files silently breaks shared key columns on the documented path | CLI | NOT STARTED. No plan yet | none | none |
| INIT-REVIEW-QUIET | The `.decoy` file that `decoy init` writes says each column's scan reason in one short comment beside the line, not a paragraph above it. Today every column gets a `# REVIEW:` paragraph, and in a 20 to 30 column table most of them repeat the same generic text, so the specific notes (a detected type, a shared key) are hard to find. Each reason is explained once in the file header; the model names, versions, rates and the longer advice go to the init report (JSON) and `decoy explain`. The `?` marks and `decoy validate` do not change. 1.0 by owner decision (decided 2026-12-16): init output is the first thing a user reads | engine, CLI | NOT STARTED. No plan yet | none | INIT-FK-KEYS |

QA pass 2026-12-07 (record `docs/records/qa-config-2026-12-07.md` on CLI branch `qa/config-2026-12-07`): CFG 11 pass 1 fail, PLAN 11 pass, PROJ 13 pass 1 fail 4 blocked, GATE 13 pass 3 fail 3 blocked. Findings QA-CONFIG-1 to QA-CONFIG-5 are filed. Mac only.

## Later (1.x)

Additive. Not scheduled until a 1.x release picks it up.

| # | Item | Repo | State | Branch, plan or handoff | After |
|---|---|---|---|---|---|
| LANG-SIDECAR | 1.1. DECOY-LANG S7: a `.decoy` run with `--evidence-out` writes the compiled YAML to a private sidecar beside the manifest, and the manifest gains the optional `cli-local-1` fields `compiled_pipeline_path` and `compiled_pipeline_fingerprint`, rehashed by `report verify` and `decoy ci check`. Split from DECOY-LANG (decided 2026-11-22). In 1.0 the manifest names and hashes the `.decoy` file only. 1.x because both fields are optional and additive; old manifests verify unchanged | CLI | PLANNED. Plan slice S7 | the language commands plan | DECOY-LANG |
| RUN-PARAMS | 1.x (1.2, after PIPE-PARAMS in 1.1). Dated input and output paths for scheduled jobs. Use PIPE-PARAMS step 1 for repeatable `--param NAME=VALUE`, then step 2 for one `--param-file PATH` per invocation. Both bind declared values before compilation and record the effective values in results and evidence. Object discovery and filename matching are related to the part-file row in [connect.md](connect.md). | engine, CLI | PLANNED | [Parameterization plan](../pipeline-parameterization.md) | PIPE-PARAMS |
| VALIDATE-SECRET | 1.x. `decoy validate` reports a keyed pipeline that has no mask secret. Today `validate` has no `--mask-secret` flag, so a keyed pipeline with no `mask_secret_ref` passes config, compile and preflight, and `decoy run` then exits 1 with `keyed_strategy_requires_secret`. The scaffold `decoy init` writes leads into this. Add `--mask-secret` to `validate` and its three subcommands, and a preflight finding when a keyed pipeline has no effective secret. Found by the CLI feature-gap audit, decided 2026-12-09 | CLI | NOT STARTED. No plan yet | none | none |
| PIPE-PARAMS | 1.x (1.1, moved from 1.2, decided 2026-12-11; needed by CLIENT-KEYS). Declared runtime parameters in YAML and `.decoy`. Step 1 binds repeatable `--param NAME=VALUE` before compilation for `run`, `scan`, `validate`, and `plan`. Step 2 adds `--param-file PATH` for one `name=value` assignment per line using the same resolver. In `.decoy`, `param name` declares a required input and `param name = value` one with a default; `let` stays a fixed value set by the author. Resolve CLI over file over inline default. An undeclared name in a values file warns; on the CLI it is an error. Scope covers source and target locations and `mask_secret_ref` (CLIENT-KEYS). Record resolved values in results and evidence under existing secret-handling rules. Undeclared CLI names, missing, unused, duplicate within one input layer, or invalid bindings fail with coded diagnostics. Existing configurations keep their behavior and `${...}` stays refused. Done includes the user docs: CLI reference, `.decoy` language page and a decoy-web guide page built from the plan's User documentation section. Related candidate: F18 config composition. | engine, CLI | PLANNED | [Parameterization plan and retail example](../pipeline-parameterization.md) | none |
| OPTIONAL-TABLES | 1.x (placed, see the [placement table](../releases-1x/section-5.md#corrective-themes-placed-elsewhere)). A table or column a pipeline marks `optional` (decided 2026-12-09, multi-client database refresh scenario): when it is absent from one client's source, the run skips it and says so with a coded note in the result and evidence; a table that is not marked stays an error. Lets one pipeline serve clients whose structure differs by a few tables without a fork. First step: record what the default branch does today for a declared source that is missing, per route. 1.x only as an opt-in key | engine, CLI | NOT STARTED. No plan yet | plan not written | PIPE-PARAMS |
| INIT-RULES | 1.x (1.1). User rule files override the `decoy init` best-effort suggestions. A rule file is YAML in the engine F16 `PolicyRule` format. Global rules live in `DECOY_HOME/rules` and client rules in `<project>/rules`. The nearer source wins: the pipeline file, then client rules, then global rules, then the guess `decoy init` makes, then none. Inside the area that decides a column, the most specific matching rule wins. Two rules that match at that level and disagree are an error. New commands: `decoy rules list`, `decoy rules check` and `decoy rules explain`. Slices: E1, E2, engine release, C1, C2. (decided 2026-12-10) | engine, CLI | PLANNED | none | E1 none; E2 INIT-FK E1b; C1 INIT-FK C1 and the engine release and repin |
| PROJECT-LAYOUT | 1.x (1.2, after PIPE-PARAMS in 1.1). The project folder layout becomes expected and mandatory (decided 2026-12-10): `rules/`, `params/`, `layouts/`, `pipelines/`, `out/` and `.decoy/library/`. `layouts/` holds the fixed-width layouts and CSV column lists that a pipeline names, instead of writing them inline. `decoy project new` creates the five visible folders; the record writer makes `.decoy/library/`. `decoy project show` and `decoy doctor` report a missing folder, and `decoy project new .` in the project root adds it. Files are never moved automatically. Slice L1 sits in the INIT-RULES plan | CLI | PLAN BEING WRITTEN | with INIT-RULES | L1 after INIT-RULES C1; named layouts (LY-C1) after L1, PIPE-PARAMS PP-C1 and a one-page companion plan |

### Candidates with no plan yet

Non-breaking ideas, so 1.x by rule. A candidate becomes a row in the table above when a release picks it up.

| Item | Source | Why it does not break |
|---|---|---|
| F18 config composition (includes, inheritance) | Council features | New optional keys; complete inline configs unchanged. |
| F19 semantic diff and repair | Council features | New command; no change to how a reviewed pipeline runs. |
| F41 expression evaluator preview | Council features | New command. |
| DECOY-LANG S8 convert half: `decoy convert` writes the column classifier's type guesses as suggested rules in a `.decoy` file (`starter_config`, `ColumnSuggestion`) | Dev board answer (DECOY-LANG S8; convert does not read data) | It writes a new `.decoy` output only. No existing run changes. |

## Maintenance

No user-visible change. Merges at any time and never gates a release.

None.
