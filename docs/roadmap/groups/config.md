# Config, validation and the init wizard

Status: current

Part of the roadmap: [ROADMAP.md](../../ROADMAP.md). Path shorthand (`E:`, `C:`, `P:`, vault) is defined there.

Rows keep their number from the pre-split track. A row number or section number that is not in a group file is a closed row or old section in the [snapshot](../../archive/2026-11-18-roadmap-before-split.md).

## 1.0

Blocks the 1.0 release.

| # | Item | Repo | State | Branch, plan or handoff | After |
|---|---|---|---|---|---|
| DECOY-LANG | The Decoy language (owner 2026-11-19: V1). `.decoy` files define pipelines; the CLI stays the control surface and the wizard plus hand editing stays for basic jobs. Owner calls: O1 `decoy fmt`; O2 the run record keeps the compiled YAML beside the `.decoy` hash; O3 a folder with both `pipeline.yaml` and `pipeline.decoy` is refused; O4 `decoy init` writes `.decoy` by default, `--yaml` for YAML; O5 narrow subset-guard exemption for `lang/_subset.py`. | CLI | PARTLY BUILT. The compiler, converter, formatter and guide MERGED (CLI #333, `254fb342f`, 2026-11-20). Commands S2 to S7 are not merged (S1 MERGED as CLI #359, 2026-11-21): S1 (merged) one loader so every command reads `.decoy`, S2 source positions, S3 both-kinds route cells, S4 project layout (MERGED, CLI #446, `becb77d7`, 2026-11-29: a project member can hold `pipeline.decoy`), S5 `decoy fmt` and `decoy convert`, S6 `decoy init` writes `.decoy` (MERGED; row INIT-SCAN-SCAFFOLD C3a to C3c CLI #467, #468 and #469 and C5a CLI #470, 2026-12-01, scan the sources and write a reviewed `.decoy` scaffold by default, and C12 CLI #462, 2026-12-01, shows model evidence in `decoy scan`; C5b CLI #471, 2026-12-02: `decoy init --preset` and `decoy show template` write `.decoy` text by default; `--yaml` or a `.yaml` output name still gives YAML), S7 run record sidecar (moved to row LANG-SIDECAR, 1.1, owner 2026-11-22). S8 (from SCAN-ML M3b, owner 2026-11-20): the column classifier's type guesses become suggested rules when `decoy init` or `decoy convert` writes a `.decoy` file (`starter_config`, `ColumnSuggestion`); M3b was planned onto the init wizard, which stopped on 2026-11-19. | C:`docs/plans/2026-11-19-decoy-language-commands.md` (revision 3, branch `plan/decoy-lang-commands`) | none; S1 first |
| VALIDATE-SUBSET-EDGES | `decoy validate` runs the subset edge-direction check, so a wrong-way edge fails at validate and not at run. Owner 2026-11-22 (V1 fast path) | CLI | CLOSED (CLI #463, 2026-12-01, slice C1): `decoy validate` and `decoy run` refuse a subset `follow` that names a link the config does not declare, with `subset_unknown_edge`. The engine edge check is engine #785 (in 0.28.5) | `C:docs/plans/2026-11-24-validate-subset-edges.md` (on `C:plan/validate-subset-edges`) | none |
| VAR-TOKEN-REFUSE | `decoy validate` refuses any `${...}` token in a config with a coded reason, so a config never runs with the token left as literal text (owner 2026-12-04). Variables themselves are CLI-VARS (1.x) | CLI | NOT STARTED. No plan yet | none | none |

## Later (1.x)

Additive. Not scheduled until a 1.x release picks it up.

| # | Item | Repo | State | Branch, plan or handoff | After |
|---|---|---|---|---|---|
| LANG-SIDECAR | 1.1. DECOY-LANG S7: a `.decoy` run with `--evidence-out` writes the compiled YAML to an owner-only sidecar beside the manifest, and the manifest gains the optional `cli-local-1` fields `compiled_pipeline_path` and `compiled_pipeline_fingerprint`, rehashed by `report verify` and `decoy ci check`. Split from DECOY-LANG (owner 2026-11-22). In 1.0 the manifest names and hashes the `.decoy` file only. 1.x because both fields are optional and additive; old manifests verify unchanged | CLI | PLANNED. Plan slice S7 | C:`docs/plans/2026-11-19-decoy-language-commands.md` | DECOY-LANG |

### Candidates with no plan yet

Non-breaking ideas, so 1.x by rule. A candidate becomes a row in the table above when a release picks it up.

| Item | Source | Why it does not break |
|---|---|---|
| F18 config composition (includes, inheritance) | Council features | New optional keys; complete inline configs unchanged. |
| F19 semantic diff and repair | Council features | New command; no change to how a reviewed pipeline runs. |
| F41 expression evaluator preview | Council features | New command. |

## Maintenance

No user-visible change. Merges at any time and never gates a release.

None.
