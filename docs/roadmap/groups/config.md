# Config, validation and the init wizard

Status: current

Part of the roadmap: [ROADMAP.md](../../ROADMAP.md). Path shorthand (`E:`, `C:`, `P:`, vault) is defined there.

Rows keep their number from the pre-split track. A row number or section number that is not in a group file is a closed row or old section in the [snapshot](../../archive/2026-11-18-roadmap-before-split.md).

## 1.0

Blocks the 1.0 release.

| # | Item | Repo | State | Branch, plan or handoff | After |
|---|---|---|---|---|---|
| DECOY-LANG | The Decoy language (owner 2026-11-19: V1). `.decoy` files define pipelines; the CLI stays the control surface and the wizard plus hand editing stays for basic jobs. Owner calls: O1 `decoy fmt`; O2 the run record keeps the compiled YAML beside the `.decoy` hash; O3 a folder with both `pipeline.yaml` and `pipeline.decoy` is refused; O4 `decoy init` writes `.decoy` by default, `--yaml` for YAML; O5 narrow subset-guard exemption for `lang/_subset.py`. | CLI | CLOSED (2026-12-05). The compiler, converter, formatter and guide merged (CLI #333, 2026-11-20). Commands S1 to S6 merged: one loader for every command (CLI #359), source positions (CLI #419), both-kinds route cells (CLI #444), `decoy fmt` and `decoy convert` (CLI #445), the project layout that lets a member hold `pipeline.decoy` (CLI #446), and `decoy init` writing `.decoy` by default (CLI #467 to #471). The init scan and scaffold part of S8 shipped in row INIT-SCAN-SCAFFOLD. S7 is row LANG-SIDECAR (1.1). The `decoy convert` part of S8 is 1.x (candidate below). | C:`docs/plans/2026-11-19-decoy-language-commands.md` (revision 3, branch `plan/decoy-lang-commands`) | none |
| VALIDATE-SUBSET-EDGES | `decoy validate` runs the subset edge-direction check, so a wrong-way edge fails at validate and not at run. Owner 2026-11-22 (V1 fast path) | CLI | CLOSED (CLI #463, 2026-12-01, slice C1): `decoy validate` and `decoy run` refuse a subset `follow` that names a link the config does not declare, with `subset_unknown_edge`. The engine edge check is engine #785 (in 0.28.5) | `C:docs/plans/2026-11-24-validate-subset-edges.md` (on `C:plan/validate-subset-edges`) | none |
| INIT-FK-KEYS | `decoy init` with several files keeps their shared key columns joinable. Today `decoy init customers.csv orders.csv --has-header -o pipeline.yaml` suggests `truncate(length: 3)` for `customers.customer_id` (an ICD-10 match) and `redact` for `orders.customer_id`; after the run every customer key is `C00` and every order key is `REDACTED`, and neither `validate` nor `run` warns. The scaffold gives a column name shared across the scanned tables one key-preserving strategy (`hash` in one namespace) and a `# REVIEW:` line that names the likely relationship, and never suggests `truncate` or `redact` for a likely-unique key. Value-based FK discovery stays a scan candidate ([scan](scan.md)). Found by the CLI feature-gap review. 1.0 by the broken-today test (owner 2026-12-09): `decoy init` on several files silently breaks shared key columns on the documented path | CLI | NOT STARTED. No plan yet | none | none |

QA pass 2026-12-07 (record `docs/records/qa-config-2026-12-07.md` on CLI branch `qa/config-2026-12-07`): CFG 11 pass 1 fail, PLAN 11 pass, PROJ 13 pass 1 fail 4 blocked, GATE 13 pass 3 fail 3 blocked. Findings QA-CONFIG-1 to QA-CONFIG-5 are filed. Mac only.

## Later (1.x)

Additive. Not scheduled until a 1.x release picks it up.

| # | Item | Repo | State | Branch, plan or handoff | After |
|---|---|---|---|---|---|
| LANG-SIDECAR | 1.1. DECOY-LANG S7: a `.decoy` run with `--evidence-out` writes the compiled YAML to an owner-only sidecar beside the manifest, and the manifest gains the optional `cli-local-1` fields `compiled_pipeline_path` and `compiled_pipeline_fingerprint`, rehashed by `report verify` and `decoy ci check`. Split from DECOY-LANG (owner 2026-11-22). In 1.0 the manifest names and hashes the `.decoy` file only. 1.x because both fields are optional and additive; old manifests verify unchanged | CLI | PLANNED. Plan slice S7 | C:`docs/plans/2026-11-19-decoy-language-commands.md` | DECOY-LANG |
| RUN-PARAMS | 1.x. Run-time values for a pipeline: one pipeline file runs on a source or target path that changes between runs (a dated input file in a nightly job). Today the loader refuses every `${...}` token ("Decoy does not substitute variables") and `decoy run` has no source or target override other than `--duckdb-source` and `--out-dir`, so the job must rewrite the pipeline file before each run. Built with PIPE-PARAMS as one `params` mechanism; this row adds the dated-input-file case. The plan picks the form (declared parameters with `--param NAME=VALUE`, or `--source TABLE=PATH` and `--target TABLE=PATH` overrides) and says how evidence and the pipeline hash record the values. Found by the CLI feature-gap review, owner 2026-12-09 | engine, CLI | NOT STARTED. No plan yet | none | none |
| VALIDATE-SECRET | 1.x. `decoy validate` reports a keyed pipeline that has no mask secret. Today `validate` has no `--mask-secret` flag, so a keyed pipeline with no `mask_secret_ref` passes config, compile and preflight, and `decoy run` then exits 1 with `keyed_strategy_requires_secret`. The scaffold `decoy init` writes leads into this. Add `--mask-secret` to `validate` and its three subcommands, and a preflight finding when a keyed pipeline has no effective secret. Found by the CLI feature-gap review, owner 2026-12-09 | CLI | NOT STARTED. No plan yet | none | none |
| PIPE-PARAMS | 1.x. Declared pipeline parameters (owner 2026-12-09, multi-client database refresh scenario): one reviewed pipeline runs for many clients whose data has the same structure and differs by a location prefix. A `params:` block declares each name; `decoy run --param client=acme` (and `scan`, `validate`, `plan`) fills it. A parameter may appear only in a source or target location and in `mask_secret_ref` (row CLIENT-KEYS), never in a masking rule, so the reviewed rules are the same for every client. An undeclared, missing or unused parameter is refused with a coded reason. The resolved values are recorded in the result document and the evidence manifest. YAML and `.decoy`. 1.x because a `${...}` token is refused today (`config.variable_token`) and stays refused; the new form turns a refusal into a success and a config with no `params:` block is unchanged. Built with RUN-PARAMS as one `params` mechanism; RUN-PARAMS adds the dated-input-file case. The plan first surveys how established tools declare parameters (dbt vars, Terraform variables, GitHub Actions inputs). Related candidate: F18 config composition | engine, CLI | NOT STARTED. No plan yet | plan not written | none |
| OPTIONAL-TABLES | 1.x. A table or column a pipeline marks `optional` (owner 2026-12-09, multi-client database refresh scenario): when it is absent from one client's source, the run skips it and says so with a coded note in the result and evidence; a table that is not marked stays an error. Lets one pipeline serve clients whose structure differs by a few tables without a fork. First step: record what main does today for a declared source that is missing, per route. 1.x only as an opt-in key | engine, CLI | NOT STARTED. No plan yet | plan not written | PIPE-PARAMS |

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
