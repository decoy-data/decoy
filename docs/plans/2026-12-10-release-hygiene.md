Status: plan

# RELEASE-HYGIENE: a clean public main in both repos

Rules consulted: dev-rules `README.md`, `00-universal.md`, `risk-and-exceptions.md`, `development-loop.md` (PLAN), `cross-cutting-concerns.md`, `documentation.md`, `destructive-operations.md`, `proportionality.md`, `reuse-first.md`, `scope-discipline.md`, `testing.md` (Test depth), `workspace-and-vcs.md` (commit messages)

Row: RELEASE-HYGIENE in `docs/roadmap/groups/release.md` (branch `docs/roadmap-rows-1210`). Date: 2026-12-10. Bases: CLI `origin/main` `99a96e34`, engine `origin/main` as fetched on 2026-12-10. Repos: `C:` is `decoy-data/decoy`, `E:` is `decoy-data/decoy-engine`. Both are public.

This file is written to the old document convention. It names the markers it bans, so the check in section 5 would refuse it. Sweep D2 cleans it with the other plans. The marker list then has one home, `ci/hygiene.toml`.

## 1. The decision this plan carries out

Decided 2026-12-10, in three steps on the same day. The last step replaces the first two.

1. No AI workflow file is public. `CLAUDE.md`, `AGENTS.md`, `.claude/`, `.codex/`, agent hooks and settings, briefs, prompts and handoffs move to a private companion repo. It is checked out next to the public repo at a fixed path.
2. AI review history leaves plans and records. That covers verdict lines, gate tables, review rounds, and agent and model names. The design text stays. The history goes to the companion repo.
3. Owner tags become neutral. `(owner DATE)` and `Owner: ...` become `(decided DATE)`. Text addressed to the owner is removed.
4. One required CI check on every PR to main refuses all three classes. The same rule feeds `.gitignore` (paths only) and the wheel, sdist and install contents check.
5. Git history stays. The repos stay public. Only the current main must be clean, and stay clean.
6. The roadmap, plans and records stay public in their current paths, cleaned per 2 and 3.

Board key RELEASE-HYGIENE-HISTORY is answered by item 5. Nothing in this plan rewrites history. Section 10 says what would change if that answer changed later.

## 2. Guarantee and non-goals

Guarantee, when the last slice is merged:

- G1. No tracked path on main of either repo matches the path denylist.
- G2. No tracked text file on main holds a review-history marker or an owner marker, outside the rule file and its own tests.
- G3. A PR to main that adds a denied path or a marker cannot merge. The check is a required job.
- G4. Every denied path pattern is a `.gitignore` row, so a local agent file cannot be staged by accident.
- G5. The built wheel, sdist and release bundle hold no denied path and no marker.
- G6. Agents and local tools still find their files, at one fixed private path.

Non-goals:

- Git history, PR bodies, commit messages, issue text and branch names on GitHub. Item 5 covers the first. Sister row REPO-CLEANUP owns branches.
- Moving the roadmap, plans or records. They stay.
- Rewriting design content. A sweep edits marker lines only.
- The word `owner` in its code meaning (file owner, owning module, table owner). The rule matches named patterns, not the bare word.
- `decoy-platform` and `decoy-web`. They are not in this row.

## 3. Established solutions

Search run on 2026-12-10: the packaging tools named in the brief, the build backend both repos use, how git and the agent tools handle local files, and what the two repos already have. The outside sources below were cited from the planner's knowledge of them and were not fetched again in this session; S0 and S1 confirm each behavior by test before relying on it.

| Need | Established answer | Use here |
|---|---|---|
| Keep files out of an sdist | Hatchling selects sdist files from the VCS and honours `.gitignore`; `[tool.hatch.build.targets.sdist] exclude` removes tracked paths; the wheel ships only `packages` plus `force-include`. Source: Hatch build configuration, https://hatch.pypa.io/latest/config/build/ | Both repos use hatchling. Once the paths are untracked and ignored, hatchling leaves them out by default. The `exclude` rows for denied paths become dead and are removed. |
| Check an sdist against the VCS | `check-manifest` (https://github.com/mgedmin/check-manifest) compares the sdist with tracked files, for setuptools and `MANIFEST.in`. | Not adopted. There is no `MANIFEST.in`, and hatchling already builds from the VCS list. The gap it closes does not exist here. |
| Check wheel contents | `check-wheel-contents` (https://github.com/jwodder/check-wheel-contents) flags common wheel mistakes. It has no custom denylist. | Not adopted. Both repos already open the built archives in tests (`E:tests/packaging/test_wheel_ships_pack.py`, `C:tests/unit/distribution/test_wheel_ships_pins.py`). The engine test already refuses `/.claude/` in the sdist. The plan widens that existing check to the shared rule. |
| Keep local files out of a repo | `.gitignore` for rules every clone needs; `.git/info/exclude` and `core.excludesFile` for one machine. Source: gitignore(5). | `.gitignore` rows, because the rule must hold for every clone and for CI. |
| Give each new worktree its local files | git runs `post-checkout` after `git worktree add`. Source: githooks(5). | The link helper in section 4 runs from that hook. |
| Agent instructions outside the repo | Claude Code reads `CLAUDE.md` from the working directory and its parents, plus user-level memory and settings in `~/.claude/`. Hooks can be registered at user level. Source: https://code.claude.com/docs/en/memory and https://code.claude.com/docs/en/hooks. Codex reads `AGENTS.md` from the project root and `~/.codex/AGENTS.md`. | Symlinks in the worktree for the two instruction files. User-level registration for the hook. S0 proves both before anything is deleted. |
| How public projects treat agent files | Two patterns exist. Some projects commit `AGENTS.md` on purpose as contributor documentation. Others ignore agent files and keep them local. | The decision in section 1 picks the second pattern. |
| A rule many sites must follow | One choke point plus a guard test that walks the real artifact, with a shrink-only ratchet for known exceptions. Source: dev-rules `cross-cutting-concerns.md`. | One rule file, one scanner, four callers. The repo precedent is `C:tests/sentry/release/test_retired_name_residual.py` with `tests/sentry/baselines/old-org-refs.json`. |
| Private files beside a public tree | Private development repo with a public export (Copybara), or a private repo beside the public one. | The second, as decided. No export tool is needed because the public repo stays the source of truth for code. |

Custom code that remains: one stdlib script per repo (the scanner) and one rule file. Nothing found does a three-class denylist over a tree and over archives.

## 4. Destination: the companion repo and how tools find it

### 4.1 Layout

One private repo, `decoy-data/decoy-internal`, checked out at `/home/cam/vscode/decoy-internal`. It has one tree per public repo. One repo is recommended over two because review history and handoffs often span both repos (question Q1).

```
decoy-internal/
  cli/agent/CLAUDE.md, AGENTS.md
  cli/handoffs/                    was C:docs/handoffs/
  cli/review-history/<same path>   pre-clean copies of swept files
  engine/agent/CLAUDE.md, AGENTS.md
  engine/agent/hooks/              was E:.claude/hooks/
  engine/handoffs/
  engine/review-history/<same path>
  rules/public-docs.md             the doc-writing rule (section 8)
  tools/hygiene_rewrite.py         the sweep helper (section 9.3)
```

The Obsidian vault keeps what it holds today: owner notes, the loop prompt, the builder brief. The companion repo holds only files that are tied to a repo path.

Review history is kept as a full copy of each file as it was before its sweep, at the same relative path, with the source commit in a header line. This is cheaper and safer than cutting the history out section by section. Nothing is lost, and the public file can then be edited freely.

### 4.2 Readers today and where each one reads after the move

Found with `grep` over `~/bin`, `~/dev-rules`, `~/.claude`, `~/dev-loop-plugin`, both repos' `.github/`, `scripts/`, `tests/` and `pyproject.toml`.

| Reader | Reads today | After |
|---|---|---|
| Claude Code, in any worktree | `CLAUDE.md` at the worktree root | A symlink at the same path to `decoy-internal/<repo>/agent/CLAUDE.md`. `.gitignore` hides it. |
| Codex (`~/bin/codex-review`, `codex-fix`, `codex-builder`, `codex-docs`) | `AGENTS.md` at the worktree root | A symlink, same pattern. Each wrapper calls the link helper before it starts Codex. |
| Engine push gate | `E:.claude/settings.json` registers `E:.claude/hooks/decoy-quality-gate.sh` as a `PreToolUse` hook | S0 first checks if the user-level `pr_gate.py` and `check-push-gate.py` hooks already cover it. If they do, the engine hook is retired. If not, it is registered in `~/.claude/settings.json` and runs from `decoy-internal/engine/agent/hooks/`, with a guard that exits 0 outside an engine checkout. Nothing then needs to exist under `.claude/` in a worktree. |
| `rules_gate` hook (`~/dev-loop-plugin/hooks/rules_gate.py`) | lints `docs/plans/*.md` and `docs/handoffs/*.md` | Plans: unchanged. Handoffs: add `decoy-internal/*/handoffs/` to its handoff paths. It also calls the scanner on each plan it lints (section 8). |
| `~/bin/decoy-rows`, `~/bin/decoy-board` | `docs/roadmap/groups/*.md` on CLI `origin/main`; they read table cells and the word `CLOSED` | Unchanged. The roadmap does not move, and no cell they parse holds an owner tag. S0 re-runs both against the swept roadmap branch before D1 merges. |
| `~/bin/branch-analysis` | platform `docs/ROADMAP.md` | Unchanged. Not in this row. |
| `qmd` collection `decoy-engine` | every tracked `*.md` in the engine | Unchanged for plans and records. Add a `decoy-internal` collection so review history stays searchable. |
| Vault notes | 257 notes cite `docs/handoffs/...` | Old notes are history and stay as written. The loop prompt and the builder brief get the new path. |
| `C:tests/sentry/test_engine_internal_boundary.py` and `tests/sentry/baselines/engine-internal-allow.json` | `docs/handoffs/inputs/cli-needs-engine-public-api.md` (11 references) | That file is an engineering register, not a handoff. It moves inside the repo to `docs/roadmap/engine-api-needs.md`. The sentry constant and the ten baseline strings change in the same slice. |
| `C:tests/sentry/release/test_retired_name_residual.py` | allow rows for `docs/handoffs/`, `docs/superpowers/plans/`, `docs/overnight-dev/findings/` | The three rows are removed with the folders. |
| `C:pyproject.toml` and `E:pyproject.toml` sdist `exclude` | `docs/handoffs`, `docs/superpowers/plans`, `docs/overnight-dev/findings`, `.claude` | Rows removed with the paths. |
| `E:scripts/dev/gates.sh` `NON_CODE_GLOBS` | `.aiignore`, `.claude/*` | Rows removed. |
| `E:.github/workflows/ci.yml` and `E:.mergify.yml` comments | `CAM-STEPS.md` | Comments reworded when the file moves. |
| Source comments | `CLAUDE.md` as the home of the engineering rules: 41 lines in 37 engine `src` files, 7 engine test files, 3 CLI `src` files | The rules text (module size cap, established methodology, validation never mutates, comments) moves into each repo's `CONTRIBUTING.md` under "Engineering rules". Comments are re-pointed in sweep D5. |
| `E:docs/index.md` lines 29, 30, 55; `C:CODEMAP.md` line 94 | links to `CLAUDE.md` and `AGENTS.md` | Re-pointed to `CONTRIBUTING.md` in the removal slice. |

### 4.3 The link helper

`~/bin/decoy-agent-link`: given a directory, it finds the repo by its `origin` URL and makes the two symlinks if they are missing. It is the one place that knows the mapping. Three callers:

1. The local `post-checkout` hook in each repo's shared `.git/hooks/` (the engine has one already, for `qmd-refresh`; the CLI gets one). It covers every new worktree.
2. A user-level `SessionStart` hook. It covers the 50 or more worktrees that exist today.
3. The Codex wrappers.

If S0 finds that an agent tool does not follow a symlinked instruction file, the helper copies the file instead, and a `SessionStart` check refuses a copy that differs from the source.

Cloud sessions that clone from GitHub will not have the files. The dev loop runs on the devbox only, so this is accepted and stated in `decoy-internal/README.md`.

## 5. The rule: one file, three classes

### 5.1 Rule file

`ci/hygiene.toml` in each repo. The CLI copy is the source. The engine copy is a vendored copy, kept equal the way `ci/required-jobs.toml` formats are kept equal today.

```toml
schema = 1

[paths]            # class A, gitignore-style globs
deny = [
  "CLAUDE.md", "CLAUDE.local.md", "AGENTS.md", "AGENTS.override.md", "GEMINI.md",
  ".claude/", ".codex/", ".cursor/", ".cursorrules", ".aider*", ".aiignore", ".mcp.json",
  ".github/copilot-instructions.md",
  "docs/handoffs/", "docs/superpowers/", "docs/overnight-dev/",
  "**/*plangate*", "**/*-brief.md", "**/*-prompt.md",
]

[[marker]]         # class B, review history
id = "agent-name"
pattern = '''\b([Dd]ennis|[Cc]odex|Barry|Claude|CLAUDE\.md|AGENTS\.md|Opus \d|Sonnet|Haiku|Fable \d|GPT-\d|gpt-\d)\b'''

[[marker]]
id = "verdict"
pattern = '''\bNO-GO\b|\bR\d+ (GO|NO-GO)\b|\bGO-WITH'''

[[marker]]
id = "gate-round"
pattern = '''[Pp]lan gate|plan-gate|[Rr]e-?gated?\b|[Rr]eview round|[Ff]ix round|[Gg]ate table|double gate|cross-model|\b(gate|review) (round|R) ?\d'''

[[marker]]
id = "agent-role"
pattern = '''\b(subagent|sub-agent|slice runner|agentic)\b'''

[[marker]]         # class C, owner text
id = "owner-tag"
pattern = '''\(owner,? ?(on )?20\d\d-\d\d-\d\d|\b[Oo]wner,? (on )?20\d\d-\d\d-\d\d|^Owner:|\*\*Owner:?\*\*'''

[[marker]]
id = "owner-addressed"
pattern = '''[Oo]wner (question|Q\d|decision|call|answer|approv\w*|said|asked|wants|review)|(for|ask|with|to) the owner|[Oo]pen owner'''

[[marker]]
id = "owner-name"
pattern = '''\bCam\b|CAM-STEPS|/home/cam\b'''

[scan]
exempt = ["ci/hygiene.toml", "tests/unit/release/test_hygiene_check.py"]
```

These are close to the patterns the scale numbers in section 6 were measured with (the appendix gives the exact ones). The builder may tighten a pattern that gives false hits, and records each change in the PR. A bare `round N` is not a marker: format-preserving encryption code uses it in its real meaning.

Rejected: an allowlist of the whole tree (the first form of this row). The decision is a denylist of named classes, and an allowlist would need an entry for each of about 7,200 tracked files.

### 5.2 The scanner

`scripts/release/hygiene_check.py` in each repo. Standard library only, so the CI job needs no install. One function does the work, `scan(names, read_text, rules) -> list[Finding]`. A finding holds the path, the class, the marker id and the line number. It never holds line text, so CI logs carry no content.

| Mode | Input | Used by |
|---|---|---|
| `tree` | `git ls-files` and each tracked text file | the `hygiene` CI job; the sentry test |
| `gitignore` | `.gitignore` | same job: every `paths.deny` row must be present |
| `archive FILE...` | members of a wheel, sdist or bundle | the packaging jobs |
| `file PATH...` | named files | `rules_gate`, so a planner sees findings when the plan is written |

Binary files and files that are not UTF-8 are checked by name only.

### 5.3 The ratchet

Main has about 6,500 marker lines today (section 6). The check cannot start strict. It starts with a baseline: `tests/sentry/baselines/hygiene.json`, a count per file and class. Rules:

- A file with no entry must be clean. Every new file is clean from its first commit.
- A file's count may fall and may never rise.
- A fall must be written back, so the baseline always equals the tree. The job prints the command.
- Denied paths get baseline entries only until slice A2 removes them. After A2 the path class has no baseline.

Each sweep deletes entries. When the file is empty, the last slice removes baseline support from the scanner.

### 5.4 Choke point, guard and mutations

- Rule: no AI workflow path, review-history marker or owner marker reaches main or a release artifact.
- Choke point: `ci/hygiene.toml` read by `scan()`. No caller has its own pattern list. The hand-written `.claude` test in `E:tests/packaging/test_wheel_ships_pack.py` is replaced by a call to it.
- Guard: `tests/sentry/release/test_hygiene.py` (CLI) and `tests/sentry/test_hygiene.py` (engine) walk `git ls-files`, not a list kept by hand. The packaging tests walk the real built archives.
- Mutations that must turn the guard red, each proved once in a scratch copy and recorded in the S1 PR: (1) add an empty `CLAUDE.md` at the root; (2) add the line `Codex R2 GO` to a clean doc; (3) add `(owner 2026-12-10)` to a clean doc; (4) delete the `.claude/` row from `.gitignore`; (5) add `docs/handoffs/x.md` to a built sdist; (6) raise one count in the baseline by hand with no matching line.
- Seed test: the walk must report a file that a text search of the working tree would miss, namely a tracked file under a dot directory.

## 6. Scale

Measured on both `origin/main` trees on 2026-12-10 with `git grep -c` and the patterns in the appendix. A line with two markers counts once. These are estimates. Class B counts are upper bounds: the names match some branch names and a few ordinary words. The S1 baseline gives the exact numbers.

### 6.1 Class A, AI workflow paths

| Repo | Files | Lines | Paths |
|---|---|---|---|
| CLI | 13 | 1,412 | `CLAUDE.md`, `AGENTS.md`, `.aiignore`, `docs/handoffs/` (8), `docs/overnight-dev/` (1), `docs/superpowers/` (1) |
| Engine | 10 | 1,498 | `CLAUDE.md`, `AGENTS.md`, `.aiignore`, `.claude/` (3), `docs/handoffs/` (1), `docs/superpowers/` (1), `docs/plans/codex-phase2-plangate.md`, `docs/plans/codex-phase3-plangate.md` |

Two more engine root files leave under classes B and C: `SC1-REVIEW-NOTES.md` and `CAM-STEPS.md`.

### 6.2 Class B, review history, and class C, owner text (files / lines)

| Area | CLI B | CLI C | CLI either | Engine B | Engine C | Engine either |
|---|---|---|---|---|---|---|
| `docs/plans/` | 44 / 199 | 36 / 138 | 44 / 325 | 234 / 1,826 | 198 / 701 | 250 / 2,416 |
| `docs/records/` | 24 / 73 | 20 / 60 | 34 / 133 | 105 / 507 | 47 / 99 | 117 / 602 |
| roadmap (`docs/ROADMAP.md`, `docs/roadmap/`, `docs/RECENTLY-SHIPPED.md`) | 18 / 84 | 28 / 246 | 29 / 312 | 0 | 0 | 0 |
| other `docs/` | 12 / 220 | 9 / 133 | 15 / 327 | 78 / 252 | 30 / 89 | 92 / 339 |
| root files, changelog, `.github/` | 5 / 6 | 1 / 1 | 6 / 7 | 10 / 54 | 11 / 16 | 18 / 70 |
| scripts and tools | 1 / 1 | 6 / 8 | 7 / 9 | 31 / 89 | 11 / 96 | 40 / 185 |
| `src/` | 11 / 19 | 11 / 14 | 20 / 32 | 192 / 520 | 18 / 19 | 207 / 539 |
| `tests/` | 58 / 91 | 24 / 49 | 77 / 139 | 336 / 933 | 40 / 82 | 365 / 1,011 |
| Class A paths (leave whole) | 4 / 9 | 7 / 19 | 8 / 27 | 1 / 4 | 0 | 1 / 4 |
| Total | 177 / 702 | 142 / 668 | 240 / 1,311 | 987 / 4,185 | 355 / 1,102 | 1,090 / 5,166 |

For size: the CLI tracks 1,478 files, 204 of them Markdown with 43,270 lines. The engine tracks 5,731 files, 640 of them Markdown with 153,320 lines.

Three facts drive the slicing:

1. Docs are the smaller half. In the engine, 572 of the 1,090 files are source or tests. Their marker lines are comments.
2. The owner tag is also a machine grammar. `C:src/decoy/distribution/release_identity.py` defines `is_dated_owner_decision`. The ratchet uses it for every `approved_growth` and `decision` row. `E:scripts/dev/sentry_registry.toml` holds 76 such rows. The CLI has one row and 25 test lines. A text rewrite alone would break the ratchet (section 9.2).
3. Open work is large: 16 open CLI PRs and 41 open engine PRs. The engine PRs touch 546 files: 181 under `src/decoy_engine`, about 230 under `tests/`, 27 records, 19 plans. Six open CLI PRs touch the roadmap (#598, #505, #425, #424, #319, #295). There are 31 CLI and 145 engine `plan/*` branches.

## 7. Verdict on every path

"Stays" means the path stays on public main and is scanned for classes B and C. Every path below was read from `git ls-tree -r --name-only origin/main`.

### 7.1 CLI top level

| Path | Verdict |
|---|---|
| `src/`, `tests/`, `scripts/`, `ci/`, `packaging_tools/`, `examples/`, `integrations/` | Stays. |
| `.github/` (8 files) | Stays. |
| `.gitignore`, `.gitattributes`, `.importlinter`, `.pre-commit-hooks.yaml` | Stays. `.gitignore` gains the deny rows. |
| `pyproject.toml`, `requirements-certified.txt`, `requirements-dev.lock` | Stays. |
| `README.md`, `CONTRIBUTING.md`, `CODEMAP.md`, `CHANGELOG.md`, `SECURITY.md`, `LICENSE.md`, `LICENSING.md`, `NOTICE`, `TRADEMARKS.md` | Stays. `CONTRIBUTING.md` gains the engineering rules. |
| `dev-help.md` | Stays. It is contributor help. |
| `PLAN.md` | Stays. Its text says planning is private, which is no longer true. Reworded in A2 to point at `docs/ROADMAP.md`. |
| `.tours/` | Stays. It is a contributor onboarding tour. |
| `CLAUDE.md`, `AGENTS.md` | Moves to `decoy-internal/cli/agent/`. |
| `.aiignore` | Deleted from main. No tool in the loop reads it. A copy goes to the companion repo. |

### 7.2 CLI `docs/`

| Path | Verdict |
|---|---|
| `ROADMAP.md`, `RECENTLY-SHIPPED.md`, `roadmap/` (31) | Stays. Sweep D1. |
| `plans/` (45), `records/` (66), `archive/` (5) | Stays. Sweeps D2 and D3. |
| `guides/` (18), `cli-reference.md`, `install.md`, `library.md`, `ci-contracts.md`, `project-layout.md`, `schemas/` (2), `diagrams/` (3) | Stays. User and contributor docs. `guides/decoy-language/agent-card.md` is a product page for users' own tools and stays. |
| `qa/` (7), `release/` (8), `distribution/` (4), `ci-evidence/` (2) | Stays. Sweep D4. |
| `handoffs/` (8) | Moves to `decoy-internal/cli/handoffs/`, except `inputs/cli-needs-engine-public-api.md`, which moves inside the repo to `docs/roadmap/engine-api-needs.md` (a sentry reads it). |
| `overnight-dev/findings/` (1) | Moves to `decoy-internal/cli/review-history/`. It is a review verdict. |
| `superpowers/plans/` (1) | The plan moves to `docs/plans/` with its agent header removed. The folder goes on the denylist. |

### 7.3 Engine top level

| Path | Verdict |
|---|---|
| `src/`, `tests/`, `scripts/`, `ci/`, `decoy-engine-native/`, `testflight/`, `examples/`, `custom_providers/`, `changelog.d/` | Stays. |
| `.github/` (22 files), `.mergify.yml`, `.pre-commit-config.yaml`, `.semgrep/`, `.importlinter`, `.gitignore` | Stays. |
| `pyproject.toml`, `uv.lock` | Stays. |
| `README.md`, `CONTRIBUTING.md`, `CODEMAP.md`, `CHANGELOG.md`, `SECURITY.md`, `LICENSE`, `NOTICE`, `TRADEMARKS.md`, `dev-help.md` | Stays. |
| `PLAN.md` | Stays, reworded as in the CLI. |
| `CODEBASE_AUDIT_MAP.md` | Stays. It is a pointer page. Sweep D4. |
| `.tours/` (2) | Stays. |
| `CLAUDE.md`, `AGENTS.md` | Moves to `decoy-internal/engine/agent/`. |
| `.claude/settings.json`, `.claude/hooks/` (2) | Moves to `decoy-internal/engine/agent/`, or is retired (section 4.2). |
| `.aiignore` | Deleted from main, as in the CLI. |
| `CAM-STEPS.md` | Moves to `decoy-internal/engine/`. It is a list of manual steps for one person. |
| `SC1-REVIEW-NOTES.md` | Moves to `decoy-internal/engine/review-history/`. |

### 7.4 Engine `docs/`

| Path | Verdict |
|---|---|
| Sphinx files (`conf.py`, `Makefile`, `make.bat`, `_static/`, `.gitignore`, `index.md`) | Stays. `index.md` loses its two agent links. |
| Reference pages at the top of `docs/` (`quickstart.md`, `cli.md`, `strategies.md`, `recipes.md`, `reasons.md`, `relationships.md`, `determinism.md`, `declared-casting.md`, `execution-backends.md`, `capability-matrix.md`, `compatibility-contract.md`, `frozen-surfaces.md`, `publication.md`, `license-policy.md`, `sbom.md`, `what-we-cannot-prove.md`, `ml-benchmarking-and-privacy.md`, `acceptance-test-flight.md`, `ci-regression-gate.md`, `remediation-source.md`, `methodology-registry.yaml`, `proof-manifest.json`) | Stays. Sweep D4. |
| `guides/` (2), `security/` (12), `native/` (4), `distribution-integrity/` (5), `decisions/` (4), `design/` (1), `product/` (2), `v2/` (7), `qa/` (19) | Stays. Sweep D4. `v2/ml/packs/lgbm-v1` ships in the wheel and must not move. |
| `plans/` (365), `records/` (186), `archive/` (18), `backlog/` (10), `quality/` (76) | Stays. Sweeps D2, D3 and D4. |
| `plans/codex-phase2-plangate.md`, `plans/codex-phase3-plangate.md` | Moves to `decoy-internal/engine/review-history/`. Each is a review prompt, not a plan. |
| `handoffs/inputs/` (1) | Moves to `decoy-internal/engine/handoffs/`. |
| `superpowers/plans/` (1) | The plan moves to `docs/plans/` with its agent header removed. |

One engine test file is named after a review round: `tests/unit/profile/arrow_profile/test_bounded_profile_codex_round1.py`. Sweep D6 renames it.

## 8. The doc-writing rules change

The check changes how every agent writes. These land in S0, before the check is on, so new work passes from the first day.

| Place | Change |
|---|---|
| `decoy-internal/rules/public-docs.md` (new) | The rule in full: no agent or model names; no verdict lines, gate tables or review rounds; `(decided DATE)` for a dated decision; no text addressed to a person; no local paths. Review status, gate results and open questions go to the companion repo and the dev board. |
| `~/dev-rules/documentation.md` | One DO and one DON'T that point at that rule for public repos. |
| Vault `LOCAL-BUILDER-BRIEF.md` and the loop prompt in `orchestrator-loop.md` | The rule, the scanner command, and the new handoff path. |
| `~/.claude/agents/dennis.md`, `barry.md`; the `codex-review`, `codex-fix`, `codex-docs` prompts | Verdicts and round notes are written to `decoy-internal/<repo>/review-history/`, never into the plan or record. |
| Plan header | Today: an owner line, an author line and a revision line with review rounds. New: `Status:`, `Rules consulted:`, `Decided: DATE`. Review state is a file in the companion repo with the plan's name. A plan's "open owner questions" section becomes "Open decisions" and holds the question only; the asking happens on the board. |
| Ratchet rows | `decision = "decided DATE ..."` (section 9.2). The tools and briefs that write `approved_growth` rows use the new word. |
| `rules_gate` | Runs `hygiene_check.py file` on each plan it lints and feeds findings back at write time. |
| Each repo's `CONTRIBUTING.md` | One short public paragraph: documents state decisions and designs, not who reviewed them. |

Code comments follow the same rule. dev-rules `documentation.md` already bans task ids, review rounds and reviewer names in comments. The check makes that rule hold.

## 9. Order and slices

### 9.1 Order

```
S0  companion repo, link helper, briefs and rules      (no public repo change)
G1  decision grammar accepts both words                (CLI, then engine pin)
S1  rule file, scanner, baseline, CI job               (both repos)
A2  class A paths leave main; .gitignore rows          (both repos)
P1  archive checks                                     (both repos)
D1..D6  content sweeps, cold areas first               (both repos)
G2  decision grammar refuses the old word
Z   baseline empty; ratchet support removed; job required everywhere
```

Why this order holds:

- S0 before anything: agents read from the companion repo while the old files still exist. A2 only deletes files nobody reads any more.
- G1 before S1: after S1 a branch that adds an `owner DATE` ratchet row would raise a count and go red. With G1 merged, such a branch writes `decided DATE` and passes.
- S1 before the sweeps: from S1 on, no new debt arrives, so each sweep is done once.
- A2 after S1: the check already holds the paths in its baseline, so A2 is a pure removal and the path class goes strict in the same PR.

### 9.2 Slices

| Slice | Repo | Touches | Risk | Notes |
|---|---|---|---|---|
| S0 | none public | Create `decoy-internal`. Copy the class A files and the handoffs into it at their source commit. `~/bin/decoy-agent-link`. The local `post-checkout` hooks. User-level `SessionStart` hook and the engine gate hook decision. Codex wrappers. Section 8 rule and brief changes. `qmd` collection. | R1 | Proof before S0 is done: in a scratch worktree with `CLAUDE.md` and `AGENTS.md` deleted and linked, a Claude Code session lists the instruction file as loaded, a Codex run shows it read `AGENTS.md`, and an engine `git push` attempt is still gated. |
| G1 | CLI, engine | `C:src/decoy/distribution/release_identity.py` (accept `decided` beside `owner`), `C:tests/sentry/release/test_decision_grammar.py`, `tests/sentry/ratchet/`, `tests/sentry/test_ratchet_check.py`; the engine's ratchet reader if it has its own copy. | R2 | The grammar is shared by the ratchet and release identity. Check `docs/release/frozen-surfaces.md` before the edit. Test tooling changes, so the full-suite trigger in `testing.md` applies. No data row changes yet. |
| S1 | CLI, then engine | New: `ci/hygiene.toml`, `scripts/release/hygiene_check.py`, `tests/unit/release/test_hygiene_check.py`, the sentry test, `tests/sentry/baselines/hygiene.json`. Edited: `.github/workflows/ci.yml` (job `hygiene`), `ci/required-jobs.toml`, `CODEMAP.md`, the sentry registry if it lists sentries. | R1 | The baseline is generated, not typed. The six mutations in 5.4 are proved here. |
| A2 | CLI | Remove the 13 class A paths. Move the API-needs register and the one superpowers plan. Edit `.gitignore`, `pyproject.toml` excludes, `CODEMAP.md` line 94, `PLAN.md`, `CONTRIBUTING.md`, `tests/sentry/test_engine_internal_boundary.py`, `tests/sentry/baselines/engine-internal-allow.json`, `tests/sentry/release/test_retired_name_residual.py`, and the 17 roadmap lines that link to handoffs. | R1 | Roadmap files are busy. This slice is built and merged by the orchestrator's docs lane right after a docs merge. Moved tests or baselines trigger a full suite. |
| A2 | engine | Remove the 10 class A paths plus `CAM-STEPS.md` and `SC1-REVIEW-NOTES.md`. Move the one superpowers plan. Edit `.gitignore`, `pyproject.toml` excludes, `scripts/dev/gates.sh`, `docs/index.md`, `PLAN.md`, `CONTRIBUTING.md`, comments in `.github/workflows/ci.yml` and `.mergify.yml`. | R1 | The engine sdist test is switched to the shared rule in P1, not here. |
| P1 | CLI | `fresh-install-smoke` job builds the sdist beside the wheel and runs `hygiene_check.py archive dist/*`. `packaging_tools/candidate.py` runs the same call on each bundle, so the release path cannot skip it. `install.sh`, `install.ps1` and `uninstall.sh` are tracked text and are covered by `tree`. | R1 | Archive mode checks paths from this slice on. It checks markers once slice Z lands, because the wheel carries source comments. The builder confirms that `candidate.py` is the one place every bundle passes through; if it is not, the builder names the place that is. |
| P1 | engine | `tests/packaging/test_wheel_ships_pack.py`: the hand-written `.claude` test becomes a call to the shared rule, over the wheel and the sdist. It runs in the existing `packaging-gate` job. | R1 | |
| D1 | CLI | Roadmap sweep: 29 files, about 312 lines. | R0 | One PR. See 9.3 for timing. |
| D2 | CLI, engine | Plans: CLI 44 files and 325 lines in one PR. Engine 250 files and 2,416 lines in four PRs by date range. | R0 | Old plans are cold. The 19 engine plan files in open PRs are skipped and picked up in the last batch. |
| D3 | CLI, engine | Records: CLI 34 files and 133 lines. Engine 117 files and 602 lines in two PRs. | R0 | The 27 engine record files in open PRs wait for the last batch. |
| D4 | CLI, engine | Other docs, root files, changelog, scripts, `.github/` comments: CLI about 28 files and 343 lines. Engine about 150 files and 594 lines. | R0 to R1 | Script edits are comments only. |
| D5 | CLI, engine | Source comments: CLI 20 files and 32 lines in one PR. Engine 207 files and 539 lines in about six PRs, one per package. | R1 | Comment-only edits with the line count of each file unchanged, so the module size census and any line-keyed baseline stay true. A changed engine `execution/` module must stay on the physical-seam allowlist. No mutation ledger is rerun for a comment-only diff; the diff check proves it is comment-only. |
| D6 | CLI, engine | Tests: CLI 77 files and 139 lines. Engine 365 files and 1,011 lines in about six PRs. One file rename in the engine. | R1 | Comments and docstrings only. Strings that a test asserts on are data and need the owning source change first; the builder lists any such case and leaves it for its own slice. The rename is a moved test, so that PR takes the full-suite trigger. |
| G2 | CLI, engine | Rewrite the ratchet data rows to `decided DATE` (engine 76, CLI 1, plus test corpora). Then the grammar refuses `owner`. | R2 | `sentry_registry.toml` is a parallel ledger file that many branches append to. G2 merges only when no open PR holds an old-form row. |
| Z | CLI, engine | Delete the empty baseline and the ratchet code path. Archive mode checks markers. Update the engine branch protection contexts from `scripts/dev/required_checks.py contexts`. | R1 | The row closes here. |

Each sweep PR has the same shape: (1) copy the files, as they are at the base commit, into `decoy-internal/<repo>/review-history/`; (2) edit; (3) regenerate the baseline; (4) the diff holds only marker lines and the baseline.

Expected size of the build: 5 new files per repo in S1, one new job per repo, about 22 PRs in the engine and about 9 in the CLI. A slice that needs a new module beyond the scanner stops and reports.

### 9.3 Keeping clear of open branches

1. Nothing breaks an open branch at S1. A branch that adds no marker and no new marked file passes. A branch that adds a marked file fails with the file and line number, and the author cleans it.
2. Every sweep skips files that an open PR changes. The builder computes the list with `gh pr diff --name-only` over the open PRs on the day of the sweep. Skipped files stay in the baseline and are swept when their PR merges or closes.
3. Cold areas go first: old plans, old records, the archive. Source and tests go last, after the V1 rows that are in flight have merged.
4. The mechanical part is a rerunnable tool. `decoy-internal/tools/hygiene_rewrite.py` rewrites owner tags to `(decided DATE)` and nothing else, and running it twice changes nothing. A branch that conflicts with a sweep takes main's side of the file and runs the tool again. Review-history removal is not mechanical: a builder rewrites each marked line so the reason stays and the reviewer goes.
5. The roadmap sweep D1 waits for the six open roadmap PRs to merge or close, then runs between two docs merges. The 70 CLI `docs/*` branches and 31 `plan/*` branches that are not yet PRs are cleaned by their authors before they open one; the brief change in S0 tells them how.
6. `plan/*` branches in the engine (145) hold plans that are not on main. They meet the check when they open a PR. The planner runs the tool and the scanner first.
7. A branch that edited `CLAUDE.md` or `AGENTS.md` gets a modify/delete conflict after A2. The resolution is always "deleted"; the change is made in the companion repo instead. S0 announces a freeze on edits to those files.

### 9.4 Making the job required

| Repo | Today | Change |
|---|---|---|
| Engine | Branch protection is on, with admin enforcement and 24 required contexts. `ci/required-jobs.toml` is the list in the tree; `scripts/dev/required_checks.py contexts` prints the names for GitHub. | S1 adds `hygiene` to `ci/required-jobs.toml` under `ci.yml`. The lane sentry checks it against the workflow. After S1 is green on main, the context `hygiene` is added to branch protection. That is a repository settings change and needs the owner's go-ahead. |
| CLI | `main` has no branch protection. `ci/required-jobs.toml` lists seven jobs, and the orchestrator's merge procedure is what enforces them. | S1 adds `hygiene` to the list. The recommendation is to turn on branch protection for CLI `main` with at least `hygiene` required, so the rule does not depend on a procedure (question Q2). |

A required context blocks any PR whose head has no run of that job. Each open PR must merge main once after S1. To spread the CI load, the context is added to branch protection at A2, not at S1.

## 10. History

Decided: history stays and the repos stay public. This plan does not touch history.

The plan still works under the other two answers. If the repos went private for a time, nothing here changes. If history were ever rewritten, `ci/hygiene.toml` `paths.deny` is already the input list a path filter needs, and the companion repo already holds the removed files. Class B and C text in old commits could not be filtered by path; that would be a new plan.

Known limit, accepted: the removed files and the old text remain readable in the public history and in old tags.

## 11. Acceptance tests

| Id | Test | Proves |
|---|---|---|
| AT-1 | `hygiene_check.py tree` exits 0 on main with the committed baseline, in both repos. | The baseline equals the tree. |
| AT-2 | The six mutations in 5.4 each exit 1 and name the path, class and marker id. | The guard sees each class. |
| AT-3 | No finding line holds file text. | Logs stay clean. |
| AT-4 | After A2: `git ls-files` matches no `paths.deny` row, and the baseline has no path entries. | G1. |
| AT-5 | After A2: `git check-ignore` accepts `CLAUDE.md`, `AGENTS.md`, `.claude/x` and `.codex/x`. | G4. |
| AT-6 | After P1: an sdist built with an untracked `.claude/x` and `docs/handoffs/x.md` in the tree passes, because hatchling leaves ignored files out; an archive with either file added by hand fails. | G5, and the check is not vacuous. |
| AT-7 | After S0: the three proofs in the S0 row. | G6. |
| AT-8 | After G2: a ratchet row in the old form is refused; every row on main is in the new form. | Item 3 holds for the grammar. |
| AT-9 | After Z: the baseline file is gone and `tree` exits 0 with no ratchet code. | G2. |
| AT-10 | `~/bin/decoy-rows` and `~/bin/decoy-board` give the same row counts on the swept roadmap as before D1. | The roadmap tools still read it. |

Tests run on the test nodes, never on the devbox. The scanner's unit tests are stdlib-only and belong to the T0 set of the files they touch.

## 12. Placement

| New file | Directory | Map line | Sits beside |
|---|---|---|---|
| `ci/hygiene.toml` | `ci/` | CLI CODEMAP "CI install, vendor and lane policy" | `ci/required-jobs.toml` |
| `scripts/release/hygiene_check.py` | `scripts/release/` | "Release scripts" | `check_shape_changelog.py` |
| `tests/unit/release/test_hygiene_check.py` | `tests/unit/release/` | "Release scripts", tests column | `test_readiness_check.py` |
| `tests/sentry/release/test_hygiene.py` (CLI) | `tests/sentry/release/` | "Sentry test" | `test_retired_name_residual.py` |
| `tests/sentry/baselines/hygiene.json` | `tests/sentry/baselines/` | "Sentry test" | `old-org-refs.json` |
| `docs/roadmap/engine-api-needs.md` (moved) | `docs/roadmap/` | roadmap registers | `findings-register.md` |

The engine files take the matching rows of the engine CODEMAP. The planner did not read those rows; the engine S1 builder checks them and adds a map row in the same PR if one is missing. That is a map change and is named in the PR.

## 13. Design notes

- New structure: one script and one data file per repo. No new package.
- One place per fact: patterns are in `ci/hygiene.toml` only. `.gitignore` is checked against it, not generated from it, because `.gitignore` also holds rows the rule does not own.
- Pattern followed: the retired-name residual sentry and its baseline in the CLI, and the ratchet rule "may shrink, never grows".
- The scanner has no option that switches a class off. A file is exempt only by a row in `scan.exempt`, and that list is two paths.
- Rejected: a content rule that guesses at prompts by phrasing. Prompts are caught by path and by the agent-name markers.
- Rejected: one large sweep PR per repo. It would conflict with most of the 41 open engine PRs.

## 14. Risks

| Risk | Handling |
|---|---|
| An agent tool does not follow a symlinked instruction file. | S0 proves it first. The fallback is copy mode with a drift check. |
| A marker pattern hits real product text (for example a customer-facing page that names an AI tool). | The builder narrows the pattern in `ci/hygiene.toml` and records it. No per-line escape comment is added. |
| Comment edits disturb a line-keyed baseline or a ledger in the engine. | D5 keeps each file's line count. The builder runs the touched file's sentries at T0. |
| The roadmap sweep collides with daily roadmap edits. | D1 is one PR, merged between two docs merges by the lane that owns the roadmap. |
| The sweeps take review capacity from V1 rows. | Sweeps are R0 or R1 and diff-checked. They run in spare capacity. D5 and D6 start after the V1 code rows in flight have merged. |
| A branch reintroduces a removed file by a bad conflict resolution. | The path class is strict after A2. The PR goes red. |
| Class B names in branch names inside the roadmap (`claude/...` branches in the branch register). | Question Q5. |
| The engine gate hook is retired when it was still the only guard. | S0 proves a gated push in a scratch worktree before A2 removes the tracked hook. |

## 15. Failure modes: class table

| # | Class | Where | Closing structure | Sentry or test | Mutation |
|---|---|---|---|---|---|
| 1 | Value-bearing output | the scanner's findings in CI logs | a finding holds path, class, marker id and line number, never line text | AT-3 | print the matched line |
| 2 | Cleanup missing on an exit path | a scratch build directory in the archive tests | the tests build under `tmp_path`, as the existing packaging tests do | the existing packaging tests | N/A: no new cleanup path is added |
| 3 | State that outlives its owner | the baseline after a sweep; a stale symlink after the companion repo moves | the baseline must equal the tree, so a stale entry is red; the link helper remakes a link whose target is missing | AT-1, AT-7 | leave a baseline entry for a clean file |
| 4 | Route parity and silent fallback | the four scanner modes; copy mode against link mode | one `scan()` for every mode; copy mode has a drift check | AT-2, AT-6 | give `archive` its own pattern list |
| 5 | Referential integrity | N/A: the change holds no keyed data and no foreign key | N/A: no data model | N/A: nothing to test | N/A: nothing to mutate |
| 6 | Untrusted input | archive member names; file bytes that are not UTF-8 | names are compared as text and never extracted to disk; non-text files are checked by name only | unit test with a member named `../x` and a binary member | extract members before the check |
| 7 | TOCTOU, check then use | the check reads the PR merge tree; main moves before the merge | the job also runs on push to main, so a bad merge is red on main at once | the `hygiene` job on push | drop the push trigger |
| 8 | Weak test or fixture | a guard that passes because the baseline hides everything; an archive test that passes because nothing was built | AT-2 seeds each class; AT-6 adds a denied member by hand and expects red | AT-2, AT-6 | make the baseline loader accept a higher count |
| 9 | Refactor that changes behavior | comment sweeps D5 and D6; the grammar change G1 | D5 and D6 diffs are comment-only with the line count kept; G1 keeps every old row valid | the diff check; `test_decision_grammar.py` | change a string a test asserts on |
| 10 | Frozen contract | the decision grammar; the engine sdist layout that carries the model pack | section 17 | `test_frozen_surface_map.py`; `test_wheel_ships_pack.py` | move `docs/v2/ml/packs/lgbm-v1` |

## 16. Enumerations

### Exit paths

- Scanner exit 0: no finding, and the baseline equals the tree.
- Scanner exit 1: a finding, a count above the baseline, or a baseline entry above the tree.
- Scanner exit 2: a rule file that does not parse, or an archive that cannot be opened. An error is never a pass, as in `scripts/dev/required_checks.py`.

### Routes

- `tree`, from the CI job and from the sentry test.
- `gitignore`, in the same job.
- `archive`, from `fresh-install-smoke`, from `candidate.py` and from `E:tests/packaging/test_wheel_ships_pack.py:116`.
- `file`, from `rules_gate`.

### FK shapes

N/A: the change reads paths and text and holds no relational data.

### Fields

- Rule file: `schema`, `paths.deny`, `marker.id`, `marker.pattern`, `scan.exempt`.
- Finding: path, class, marker id, line number.
- Baseline: path, class, count.

### Output surfaces

- CI job log: findings without line text.
- `.gitignore` rows.
- Readers that change with the paths: `C:tests/sentry/test_engine_internal_boundary.py:57`, `C:CODEMAP.md:94`, `E:docs/index.md:29`, `E:scripts/dev/gates.sh:93`, `C:src/decoy/distribution/release_identity.py:27`.

## 17. Reuse inventory

| Need | Existing thing | Use |
|---|---|---|
| A residual-name sentry with a baseline | `C:tests/sentry/release/test_retired_name_residual.py`, `tests/sentry/baselines/old-org-refs.json` | Same pattern and same baseline folder. |
| A built-archive membership test | `E:tests/packaging/test_wheel_ships_pack.py`, `C:tests/unit/distribution/test_wheel_ships_pins.py` | The engine test calls the shared rule. The CLI builds in the existing smoke job. |
| A list of required jobs | `ci/required-jobs.toml` and its lane sentry in both repos; `E:scripts/dev/required_checks.py` | One new entry per repo. |
| A small script job in `ci.yml` | `shape-changelog` in `C:.github/workflows/ci.yml` runs one script from `scripts/release/` | Same job style. The builder confirms what that job installs. |
| A dated-decision grammar | `is_dated_owner_decision` in `C:src/decoy/distribution/release_identity.py` | Extended in place. No second grammar. |
| A plan check at write time | `~/dev-loop-plugin/hooks/rules_gate.py` | One more call from it. |
| A private repo with a backup | `louiskeep/agent-config` holds agent settings for the machine | Not reused: it is per machine, not per product. The companion repo is new. |

## 18. Frozen contracts

- `docs/release/frozen-surfaces.md` (CLI) and `docs/frozen-surfaces.md` (engine) list the frozen surfaces. G1 checks if the decision constant in `release_identity.py` is on the CLI list. If it is, G1 changes the grammar only and leaves the frozen string as it is, and the question goes to the board.
- The engine sdist must keep `docs/v2/ml/packs/lgbm-v1` at its path, because the wheel is built from it. No slice moves it.
- No CLI command, exit code, result schema or reason code changes in any slice.
- `ci/required-jobs.toml` keeps `schema = 1`.

## 19. Pre-mortem

It is three weeks later and the row has gone wrong. The likely causes:

1. A2 merged before every agent read from the companion repo, and builders ran with no instruction file. Guard: S0's three proofs and the `SessionStart` hook.
2. The check was made required on the first day and 57 open PRs went red at once. Guard: section 9.4 adds the context at A2, and the ratchet lets untouched branches pass.
3. A sweep of engine source collided with a V1 code row and cost a rebase round. Guard: sweeps skip files in open PRs, and D5 and D6 run last.
4. A marker pattern refused a product page and someone added a wide exemption. Guard: `scan.exempt` is a two-path list reviewed in each PR; patterns are narrowed instead.
5. G2 refused the old word while a branch still carried old rows, and the ratchet went red on main. Guard: G2 waits until no open PR holds an old-form row.
6. Planners kept writing review rounds into plans because their briefs still said to. Guard: section 8 lands in S0, and `rules_gate` shows findings when the plan is written.

## 20. Open decisions

| Key | Question | Recommended |
|---|---|---|
| Q1 | One companion repo for both public repos (`decoy-data/decoy-internal`, with `cli/` and `engine/` trees), or one per public repo? | One repo. |
| Q2 | Turn on branch protection for CLI `main`, with `hygiene` required? | Yes. Without it the CLI check is enforced by procedure only. |
| Q3 | Do classes B and C apply to source comments and tests now, or to documents first and code after 1.0? Code is 572 of the engine's 1,090 marked files. | All of it before QA-BETA, code last. If time is short, D5 and D6 may move after 1.0 with the baseline still holding the line. |
| Q4 | The ratchet decision grammar changes from `owner DATE` to `decided DATE` (slices G1 and G2). Confirm. | Yes. Item 3 reads that way, and a text rewrite alone would break the ratchet. |
| Q5 | Branch names that start with `claude/` are listed in `docs/roadmap/branch-register.md`. Exempt that one file until REPO-CLEANUP removes those branches, or drop the names from the register now? | Exempt the one file, with the exemption removed by REPO-CLEANUP. |
| Q6 | Local paths (`/home/cam/...`) and the first name are treated as owner markers. Confirm. | Yes. |
| Q7 | Adding the `hygiene` context to engine branch protection is a settings change. Go-ahead needed at A2. | Yes, at A2. |

## Appendix: the patterns behind the section 6 numbers

Run as `git grep -I -c -E PATTERN origin/main`, grouped by path prefix.

- Class B: `\b(Dennis|dennis|Codex|codex|Barry|Opus [0-9]|Sonnet|Haiku|Fable [0-9]|GPT-[0-9]|gpt-[0-9])\b|\bNO-GO\b|\bR[0-9]+ (GO|NO-GO)\b|\bGO-WITH|[Pp]lan gate|plan-gate|plangate|[Rr]e-?gated?\b|[Rr]eview round|[Ff]ix round|[Gg]ate table|double gate|cross-model|\b(subagent|sub-agent|slice runner|agentic)\b|\b(Codex|Dennis|gate|review) (round|R)[ -]?[0-9]`
- Class C: `\(owner,? ?(on )?20[0-9]{2}-[0-9]{2}-[0-9]{2}|[Oo]wner,? (on )?20[0-9]{2}-[0-9]{2}-[0-9]{2}|^Owner:|\*\*Owner:?\*\*|\bCam\b|CAM-STEPS|/home/cam|[Oo]wner (question|Q[0-9]|decision|call|answer|approv|said|asked|wants|review)|for the owner|ask the owner|with the owner|to the owner|[Oo]pen owner`

The measured class B pattern does not include `Claude`, `CLAUDE.md` or `AGENTS.md`. With them the counts rise by about 50 lines in the CLI and about 200 in the engine, most of them branch names and the source comments listed in section 4.2.
