Status: plan

# RELEASE-HYGIENE: a clean public main in both repos

Rules consulted: dev-rules `README.md`, `00-universal.md`, `risk-and-exceptions.md`, `development-loop.md` (PLAN), `cross-cutting-concerns.md`, `documentation.md`, `destructive-operations.md`, `proportionality.md`, `reuse-first.md`, `scope-discipline.md`, `testing.md` (Test depth), `workspace-and-vcs.md` (commit messages)

Row: RELEASE-HYGIENE in `docs/roadmap/groups/release.md` (branch `docs/roadmap-rows-1210`). Date: 2026-12-10. Revision 2: it closes the seven blocking and five medium findings of the first plan review, and records the settled decisions in section 20. Bases: CLI `origin/main` `99a96e34`, engine `origin/main` as fetched on 2026-12-10. Repos: `C:` is `decoy-data/decoy`, `E:` is `decoy-data/decoy-engine`. Both are public.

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

- W1. No tracked path on main of either repo matches the path denylist.
- W2. No tracked text file on main holds a review-history marker or an owner marker, outside the rule file and its own tests.
- W3. A PR to main that adds a denied path or a marker cannot merge. The check is a required job.
- W4. Every denied path pattern is a `.gitignore` row, so a local agent file cannot be staged by accident.
- W5. The built wheel, sdist and release bundle hold no denied path and no marker.
- W6. Agents and local tools still find their files, at one fixed private path.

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

One private repo, `decoy-data/decoy-internal`, checked out at `/home/cam/vscode/decoy-internal`. It has one tree per public repo (settled Q1). Review history and handoffs often span both repos, so one repo holds both.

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
| Claude Code, in any worktree | `CLAUDE.md` at the worktree root | A link (or a copy, see 4.3) at the same path, from `decoy-internal/<repo>/agent/CLAUDE.md`. `.gitignore` hides it. |
| Codex (`~/bin/codex-review`, `codex-fix`, `codex-builder`, `codex-docs`) | `AGENTS.md` at the worktree root | A symlink, same pattern. Each wrapper calls the link helper before it starts Codex. |
| Engine push gate | `E:.claude/settings.json` registers `E:.claude/hooks/decoy-quality-gate.sh` as a `PreToolUse` hook | S0 first checks if the user-level `pr_gate.py` and `check-push-gate.py` hooks already cover it. If they do, the engine hook is retired. If not, it is registered in `~/.claude/settings.json` and runs from `decoy-internal/engine/agent/hooks/`, with a guard that exits 0 outside an engine checkout. Nothing then needs to exist under `.claude/` in a worktree. |
| `rules_gate` hook (`~/dev-loop-plugin/hooks/rules_gate.py`) | lints `docs/plans/*.md` and `docs/handoffs/*.md` | Plans: unchanged. Handoffs: add `decoy-internal/*/handoffs/` to its handoff paths. It also calls the scanner on each plan it lints (section 8). |
| `~/bin/decoy-rows`, `~/bin/decoy-board` | `docs/roadmap/groups/*.md` on CLI `origin/main`; they read table cells and the word `CLOSED` | Unchanged. The roadmap does not move, and no cell they parse holds an owner tag. S0 re-runs both against the swept roadmap branch before D1 merges. |
| `~/bin/branch-analysis` | platform `docs/ROADMAP.md` | Unchanged. Not in this row. |
| `qmd` collection `decoy-engine` | every tracked `*.md` in the engine | Unchanged for plans and records. Add a `decoy-internal` collection so review history stays searchable. |
| Vault notes | 257 notes cite `docs/handoffs/...` | Old notes are history and stay as written. The loop prompt and the builder brief get the new path. |
| `C:tests/sentry/test_engine_internal_boundary.py` and `tests/sentry/baselines/engine-internal-allow.json` | `docs/handoffs/inputs/cli-needs-engine-public-api.md` (11 references) | That file is an engineering register, not a handoff. It moves inside the repo to `docs/roadmap/engine-api-needs.md`. The sentry constant and the ten baseline strings change in the same slice. |
| `C:tests/sentry/release/test_retired_name_residual.py` | allow rows for `docs/handoffs/`, `docs/superpowers/plans/`, `docs/overnight-dev/findings/` | The three rows are removed with the folders. |
| `C:pyproject.toml` and `E:pyproject.toml` sdist `exclude` | `docs/handoffs`, `docs/superpowers/plans`, `docs/overnight-dev/findings`, `.claude` | Rows stay until AT-6 has passed on main, then leave in P1. |
| `E:scripts/dev/gates.sh` `NON_CODE_GLOBS` | `.aiignore`, `.claude/*` | Rows removed. |
| `E:.github/workflows/ci.yml` and `E:.mergify.yml` comments | `CAM-STEPS.md` | Comments reworded when the file moves. |
| Source comments | `CLAUDE.md` as the home of the engineering rules: 41 lines in 37 engine `src` files, 7 engine test files, 3 CLI `src` files | The rules text (module size cap, established methodology, validation never mutates, comments) moves into each repo's `CONTRIBUTING.md` under "Engineering rules". Comments are re-pointed in sweep D5. |
| `E:docs/index.md` lines 29, 30, 55; `C:CODEMAP.md` line 94 | links to `CLAUDE.md` and `AGENTS.md` | Re-pointed to `CONTRIBUTING.md` in the removal slice. |

### 4.3 The link helper

`~/bin/decoy-agent-link`: given a directory, it finds the repo by its `origin` URL and puts the two instruction files in place if they are missing. It is the one place that knows the mapping. With `--all` it walks every checkout: each clone under `/home/cam/vscode` whose `origin` is one of the two repos, and every entry of that clone's `git worktree list`.

Scale on 2026-12-10: `git worktree list` gives 166 entries in the engine and 83 in the CLI (the review counted 154 and 81 a few hours earlier). There are also 17 `wt-acct2-*` directories, one of them a separate clone, and the clone `engine-tag-0285`. The helper lists them itself and never trusts a count.

Which event puts the files back, and which caller handles it:

| Event | git hook that fires | Caller |
|---|---|---|
| `git worktree add`, `git switch`, `git checkout <branch>` | `post-checkout` | `post-checkout` in each repo's shared `.git/hooks/`. The engine hook today exits unless `$3` is `1` and then only runs `qmd-refresh`. The link call goes before that test, because a new worktree must get its files whatever the flag says. The CLI gets the same hook. |
| `git merge`, `git pull` (main deletes the tracked files in the worktree) | `post-merge` | `post-merge`. The engine has one for `qmd-refresh`; the call is added. The CLI gets one. |
| A merge stops on conflicts | `post-merge` does not fire | The `SessionStart` check covers the missing files. |
| `git rebase`, `git commit --amend` | `post-rewrite` | `post-rewrite`, new in both repos. |
| The A2 merge itself | none in the other worktrees | `decoy-agent-link --all`, run by the orchestrator in the same step as each A2 merge, and again after the first fetch that follows it. |
| A Codex run | none | the Codex wrappers call the helper first. |
| A Claude Code session start | none | the user-level `SessionStart` hook, with the limit below. |

S0 must prove one more case: a worktree with no `CLAUDE.md` when the session starts. The `SessionStart` hook makes the link. The proof is that the same session then lists the file as loaded. If it does not, `SessionStart` cannot be a creator. In that case the files are placed ahead of time only (the git hooks and `--all`), in copy mode, and `SessionStart` stops the session with a one-line message when the file is missing or differs from the source.

Link mode is used only if S0 shows that both agent tools follow a symlinked instruction file. Otherwise the helper copies, and `--all` refreshes every copy when the source changes.

Cloud sessions that clone from GitHub will not have the files. The dev loop runs on the devbox only, so this is accepted and stated in `decoy-internal/README.md`.

## 5. The rule: one file, three classes

### 5.1 Rule file

`ci/hygiene.toml` in each repo. The CLI copy is the source. The two files must be equal except for the lines of `scan.exempt`, which is the one declared difference. The scanner prints a digest of the file with `scan.exempt` removed (`hygiene_check.py digest`), and each repo's sentry test pins the digest of the other repo's file, so a change on one side is red until the other side follows.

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
pattern = '''\b([Dd]ennis|[Cc]odex|[Bb]arry|Claude|Opus \d|Sonnet|Haiku|Fable \d|GPT-\d|gpt-\d)\b|CLAUDE\.md|AGENTS\.md|\bclaude/[a-z0-9]'''

[[marker]]
id = "verdict"
pattern = '''\bNO-GO\b|\bR\d+ (GO|NO-GO)\b|\bGO-WITH'''

[[marker]]
id = "gate-round"
pattern = '''[Pp]lan gate|plan-gate|plangate|\b[Rr]e-?gate[ds]?\b|[Rr]eview round|[Ff]ix round|[Gg]ate table|double gate|cross-model|\b(gate|review) (round|R) ?\d'''

[[marker]]
id = "agent-role"
pattern = '''\b(subagent|sub-agent|slice runner|agentic)\b'''

[[marker]]         # class C, owner text
id = "owner-tag"
pattern = '''\(owner,? ?(on )?20\d\d-\d\d-\d\d|\b[Oo]wner,? (on )?20\d\d-\d\d-\d\d|^Owner:|\*\*Owner:?\*\*'''

[[marker]]
id = "owner-addressed"
pattern = '''[Oo]wner (question|Q\d|decision|call|answer|approv\w*|said|asked|wants|review)|\b(asks?|asked|tell|told|flag(ged)?|escalated?|report(ed)?|questions?|decision|handoff|note) (for|to|with) the owner|[Oo]pen owner'''

[[marker]]
id = "owner-name"
pattern = '''\bCam\b|CAM-STEPS|/home/cam\b'''

[scan]
# Outside docs/, these file types get the class A path check only.
data = ["*.csv", "*.tsv", "*.jsonl", "*.parquet", "*.lock"]
# Per repo. The only lines that may differ between the two repos.
exempt = [
  "ci/hygiene.toml",
  "tests/unit/release/test_hygiene_check.py",
  "docs/roadmap/branch-register.md",   # CLI only; removed by REPO-CLEANUP (settled Q5)
]
```

Three false-positive fixes from the first review are in these patterns:

- `re-?gate` matched "aggregate". The arm is now `\b[Rr]e-?gate[ds]?\b`. It has no hit on "aggregate" in either repo.
- Generated names such as "Connor Dennis" occur in data. Engine review text occurs in `tests/integration/golden/test_execution_e2e.py:9,371`, `tests/vectors/README.md:3` and `testflight/jobs/d_longitudinal_visits/manifest.yaml:396`. Four lines also match in the record `docs/records/audit-2026-09-30/runs.jsonl`. D4 and D6 cover these hits.
- `(with|to) the owner` matched file-permission prose (`E:src/decoy_engine/fileaccess/_output.py:18` and `:149`, `_local.py:170`, and `C:` `_mask_secret.py:22`). The arm now needs an addressing word before it. Those four lines no longer match.

A bare `round N` is not a marker: format-preserving encryption code uses it in its real meaning. The builder may tighten a pattern that still gives a false hit, and records each change in the PR.

Rejected: an allowlist of the whole tree (the first form of this row). The decision is a denylist of named classes, and an allowlist would need an entry for each of about 7,200 tracked files.

### 5.2 The scanner

`scripts/release/hygiene_check.py` in each repo. Standard library only, so the CI job needs no install. One function does the work, `scan(names, read_text, rules) -> list[Finding]`. A finding holds the path, the class, the marker id and the line number. It never holds line text, so CI logs carry no content.

| Mode | Input | Used by |
|---|---|---|
| `tree` | `git ls-files` and each tracked text file | the `hygiene` CI job; the sentry test |
| `gitignore` | `.gitignore` | same job: every `paths.deny` row must be present |
| `archive FILE...` | members of a wheel, sdist or bundle | the packaging jobs |
| `file PATH...` | named files | `rules_gate`, so a planner sees findings when the plan is written |
| `digest` | the rule file | the cross-repo equality pin (5.1) |

Binary files, files that are not UTF-8 and `scan.data` files are checked by name only. Match `scan.data` against the file name only. Never apply it under `docs/`. Use the repo-relative path for this decision, including for members under an sdist root.

`.gitignore` must name the denied paths, and three of those names are also markers (`CLAUDE.md`, `AGENTS.md`, `.codex/`). So `tree` mode skips a `.gitignore` line when the whole line, after trimming, equals a `paths.deny` row. Every other line of `.gitignore` is scanned as text.

### 5.3 The ratchet

Main has about 5,400 marker lines today (section 6). The check cannot start strict. It starts with a baseline: `tests/sentry/baselines/hygiene.json`, a count per file and marker id. Rules:

- A file with no entry must be clean. Every new file is clean from its first commit.
- A count may fall and may never rise.
- A fall must be written back, so the baseline always equals the tree. The job prints the command.
- Denied paths get baseline entries only until slice A2 removes them. After A2 the path class has no baseline.

The baseline is keyed by marker id, not by class. A PR cannot remove a verdict line and add an agent name in the same file under one count. The hole that remains is a swap inside one marker id in one file: a PR removes one agent name and adds another on a different line. That is accepted. It is the same tradeoff the retired-name baseline makes, each sweep empties the file's entry anyway, and review sees the added line.

Each sweep deletes entries. When the file is empty, the last slice removes baseline support from the scanner.

### 5.4 Choke point, guard and mutations

- Rule: no AI workflow path, review-history marker or owner marker reaches main or a release artifact.
- Choke point: `ci/hygiene.toml` read by `scan()`. No caller has its own pattern list. The hand-written `.claude` test in `E:tests/packaging/test_wheel_ships_pack.py` is replaced by a call to it.
- Guard: `tests/sentry/release/test_hygiene.py` (CLI) and `tests/sentry/test_hygiene.py` (engine) walk `git ls-files`, not a list kept by hand. The packaging tests walk the real built archives.
- Mutations that must turn the guard red, each proved once in a scratch copy and recorded in the S1 PR:
  1. add an empty `CLAUDE.md` at the root;
  2. add the line `Codex R2 GO` to a clean doc;
  3. add `(owner 2026-12-10)` to a clean doc;
  4. delete the `.claude/` row from `.gitignore`;
  5. add `docs/handoffs/x.md` to a built sdist;
  6. raise one count in the baseline by hand with no matching line;
  7. add the comment line `# Codex notes` to `.gitignore`. It must be red, while a `.gitignore` that holds only the exact deny rows is green. This proves the skip in 5.2 is by whole line.
- Green unit cases include a line with "aggregate", `tests/fixtures/people.csv` holding "Connor Dennis", and the sentence "born mode with the owner bits forced".
- Red unit cases: `tests/integration/golden/example.py` holding "Codex" and `docs/records/example.jsonl` holding "Codex". Both must report `agent-name`.
- Seed test: the walk must report a file that a text search of the working tree would miss, namely a tracked file under a dot directory.

## 6. Scale

The estimates below come from an earlier count on both `origin/main` trees on 2026-12-10. That count excluded whole fixture directories and data files under `docs/`. The S1 baseline counts the full scope in section 5.1. A line with two markers counts once.

Revision 2 re-measured everything with the corrected patterns. The engine total fell from 1,090 files and 5,166 lines to 886 files and 4,153 lines. Most of the fall is the "aggregate" false hit in source and tests. The CLI total fell from 240 files and 1,311 lines to 223 and 1,269.

### 6.1 Class A, AI workflow paths

| Repo | Files | Lines | Paths |
|---|---|---|---|
| CLI | 13 | 1,412 | `CLAUDE.md`, `AGENTS.md`, `.aiignore`, `docs/handoffs/` (8), `docs/overnight-dev/` (1), `docs/superpowers/` (1) |
| Engine | 10 | 1,498 | `CLAUDE.md`, `AGENTS.md`, `.aiignore`, `.claude/` (3), `docs/handoffs/` (1), `docs/superpowers/` (1), `docs/plans/codex-phase2-plangate.md`, `docs/plans/codex-phase3-plangate.md` |

Two more engine root files leave under classes B and C: `SC1-REVIEW-NOTES.md` and `CAM-STEPS.md`.

### 6.2 Class B, review history, and class C, owner text (files / lines)

| Area | CLI B | CLI C | CLI either | Engine B | Engine C | Engine either |
|---|---|---|---|---|---|---|
| `docs/plans/` | 43 / 198 | 36 / 129 | 44 / 318 | 247 / 1,838 | 194 / 687 | 253 / 2,402 |
| `docs/records/` | 22 / 66 | 16 / 51 | 29 / 117 | 103 / 364 | 42 / 91 | 110 / 440 |
| roadmap (`docs/ROADMAP.md`, `docs/roadmap/`, `docs/RECENTLY-SHIPPED.md`) | 18 / 90 | 28 / 241 | 29 / 322 | 0 | 0 | 0 |
| other `docs/` | 9 / 217 | 8 / 131 | 11 / 323 | 63 / 177 | 29 / 88 | 76 / 263 |
| root files, changelog, `.github/` | 4 / 5 | 1 / 1 | 5 / 6 | 5 / 18 | 9 / 12 | 11 / 30 |
| scripts and tools | 1 / 1 | 6 / 8 | 7 / 9 | 16 / 30 | 11 / 95 | 25 / 125 |
| `src/` | 8 / 9 | 10 / 13 | 18 / 22 | 136 / 291 | 15 / 15 | 149 / 306 |
| `tests/` | 51 / 72 | 23 / 48 | 70 / 120 | 225 / 490 | 38 / 79 | 255 / 565 |
| Class A paths (leave whole) | 8 / 17 | 7 / 16 | 10 / 32 | 7 / 21 | 1 / 1 | 7 / 22 |
| Total | 164 / 675 | 135 / 638 | 223 / 1,269 | 802 / 3,229 | 339 / 1,068 | 886 / 4,153 |

Seven of the CLI roadmap lines are in `docs/roadmap/branch-register.md`, which is exempt until REPO-CLEANUP.

For size: the CLI tracks 1,478 files, 204 of them Markdown with 43,270 lines. The engine tracks 5,731 files, 640 of them Markdown with 153,320 lines.

Sizing, restated:

1. Documents are most of the lines. In the engine, plans and records are 363 files and 2,842 lines, 68 percent of the lines. Old plans and records are cold files.
2. Code is 404 of the engine's 886 files (149 source, 255 tests) but only 871 lines, about two lines a file. Every one is a comment or a docstring, except the strings section 9.5 names.
3. The CLI is about a third of the engine: 223 files, and its largest single area is the roadmap.
4. The owner tag is also a machine grammar, in both repos (section 9.5).
5. Open work is large: 16 open CLI PRs and 41 open engine PRs. The engine PRs touch 546 files: 181 under `src/decoy_engine`, about 230 under `tests/`, 27 records, 19 plans. Six open CLI PRs touch the roadmap (#598, #505, #425, #424, #319, #295). There are 31 CLI and 145 engine `plan/*` branches. Three open engine PRs add old-form decision rows (#1050, #1040, #705).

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
| Ratchet rows | `decision = "decided DATE ..."` (section 9.5). Accepted from each repo's S1 merge. The tools and briefs that write `approved_growth` rows use the new word from that day. |
| `rules_gate` | Runs `hygiene_check.py file` on each plan it lints and feeds findings back at write time. |
| Each repo's `CONTRIBUTING.md` | One short public paragraph: documents state decisions and designs, not who reviewed them. |

Code comments follow the same rule. dev-rules `documentation.md` already bans task ids, review rounds and reviewer names in comments. The check makes that rule hold.

## 9. Order and slices

### 9.1 Order

```
S0  companion repo, link helper, git hooks, briefs and rules   (no public repo change)
S1  rule file, scanner, baseline, CI job, and the decision
    grammar accepting both words                               (one PR per repo)
A2  class A paths leave main; .gitignore rows; relink step     (both repos)
P1  archive checks; dead sdist exclude rows removed            (both repos)
D1..D6  content sweeps, cold areas first                       (both repos)
G2  decision rows and strings move to the new word;
    the grammar refuses the old word                           (both repos)
Z   baseline empty; ratchet support removed
```

Why this order holds:

- S0 before anything: agents read from the companion repo while the old files still exist. A2 only deletes files nobody reads any more.
- The grammar change is inside S1, not a slice of its own. Each repo has its own grammar (section 9.5), so there is no pin to wait for. From the S1 merge a branch can write `decided DATE` rows and pass both the ratchet and the hygiene check.
- S1 before the sweeps: from S1 on, no new debt arrives, so each sweep is done once.
- A2 after S1: the check already holds the paths in its baseline, so A2 is a pure removal and the path class goes strict in the same PR.

Branches that go red at S1, and the fix: an open PR that adds an old-form decision row raises the `owner-tag` count of `sentry_registry.toml` or of a baseline file. Today that is engine #1050, #1040 and #705, and no CLI PR. The fix for each is the same: merge main, which brings the accept-both grammar, and write the new rows as `decided DATE`. The job's message says this. The S1 builder lists the open PRs again on merge day and posts the fix on each one.

### 9.2 Slices

| Slice | Repo | Touches | Risk | Notes |
|---|---|---|---|---|
| S0 | none public | Create `decoy-internal`. Copy the class A files and the handoffs into it at their source commit. `~/bin/decoy-agent-link` with `--all`. The `post-checkout`, `post-merge` and `post-rewrite` hooks in both repos. The user-level `SessionStart` hook and the engine gate hook decision. Codex wrappers. Section 8 rule and brief changes. `qmd` collection. | R1 | Proofs before S0 is done: (1) `gh repo view decoy-data/decoy-internal --json visibility` prints `PRIVATE`, checked before the first push of content; (2) in a scratch worktree with `CLAUDE.md` and `AGENTS.md` deleted, a Claude Code session lists the instruction file as loaded and a Codex run shows it read `AGENTS.md`; (3) the missing-file case of section 4.3; (4) an engine `git push` attempt is still gated; (5) `decoy-agent-link --all` reports every checkout it found and each result. |
| S1 | CLI | New: `ci/hygiene.toml`, `scripts/release/hygiene_check.py`, `tests/unit/release/test_hygiene_check.py`, `tests/sentry/release/test_hygiene.py`, `tests/sentry/baselines/hygiene.json`. Add `.github/workflows/hygiene.yml` as specified in 9.4. Edit `ci/required-jobs.toml`, `CODEMAP.md`. Grammar: `is_dated_owner_decision` in `src/decoy/distribution/release_identity.py` accepts `decided` beside `owner`, with the positive cases added to `tests/sentry/release/test_decision_grammar.py`. | R2 | The baseline is generated, not typed. The seven mutations in 5.4 are proved here. AT-6 runs here. The grammar is shared with the ratchet, which is test tooling, so the full-suite trigger in `testing.md` applies. Check `docs/release/frozen-surfaces.md` first. |
| S1 | engine | The same new files (the sentry is `tests/sentry/test_hygiene.py`). Add the separate workflow from 9.4. Edit `.mergify.yml`, `ci/required-jobs.toml`, `CODEMAP.md`. Grammar: `DECISION` in `tests/sentry/_ratchet.py:36` accepts both words; the two messages at lines 154 and 196, the docstring at `scripts/dev/ratchet_check.py:8` and the comments at `scripts/dev/sentry_registry.toml:3-4` and `:9` name the new form. | R2 | Same notes. The engine has no copy of the CLI function; its grammar is the regex above. `ratchet_check.py --with-base` runs the base checker against the tree, so no data row changes in this PR. |
| A2 | CLI | Remove the 13 class A paths. Move the API-needs register and the one superpowers plan. Edit `.gitignore`, `CODEMAP.md` line 94, `PLAN.md`, `CONTRIBUTING.md`, `tests/sentry/test_engine_internal_boundary.py`, `tests/sentry/baselines/engine-internal-allow.json`, `tests/sentry/release/test_retired_name_residual.py`, and the 17 roadmap lines that link to handoffs. | R1 | Roadmap files are busy. This slice is built and merged by the orchestrator's docs lane right after a docs merge. Moved tests or baselines trigger a full suite. The sdist `exclude` rows stay until P1. In the same step as the merge: `decoy-agent-link --all`, and the vault note of section 9.4. |
| A2 | engine | Remove the 10 class A paths plus `CAM-STEPS.md` and `SC1-REVIEW-NOTES.md`. Move the one superpowers plan. Remove `.claude/worktrees/` at `.gitignore:40`. The new `.claude/` row covers it. Edit `scripts/dev/gates.sh`, `docs/index.md`, `PLAN.md`, `CONTRIBUTING.md`, comments in `.github/workflows/ci.yml` and `.mergify.yml`. | R1 | Same relink step and the same vault note. The sdist `exclude` rows stay until P1. |
| P1 | CLI | `fresh-install-smoke` job builds the sdist beside the wheel and runs `hygiene_check.py archive dist/*`. `packaging_tools/candidate.py` runs the same call on each bundle, so the release path cannot skip it. `install.sh`, `install.ps1` and `uninstall.sh` are tracked text and are covered by `tree`. Then the dead `exclude` rows for denied paths leave `pyproject.toml`. | R1 | The `exclude` rows are removed only after AT-6 has passed on main, in this PR or a later one. Archive mode checks paths from this slice on. It checks markers once slice Z lands, because the wheel carries source comments. The builder confirms that `candidate.py` is the one place every bundle passes through; if it is not, the builder names the place that is. |
| P1 | engine | `tests/packaging/test_wheel_ships_pack.py`: the hand-written `.claude` test becomes a call to the shared rule, over the wheel and the sdist. It runs in the existing `packaging-gate` job. Then the `.claude` row leaves the sdist `exclude` list. | R1 | Same AT-6 condition. |
| D1 | CLI | Roadmap sweep: 28 files, about 315 lines (the branch register is exempt). | R0 | One PR. See 9.3 for timing. |
| D2 | CLI, engine | Plans: CLI 44 files and 318 lines in one PR. Engine 253 files and 2,402 lines in four PRs by date range. | R0 | Old plans are cold. The 19 engine plan files in open PRs are skipped and picked up in the last batch. |
| D3 | CLI, engine | Records: CLI 29 files and 117 lines. Engine 110 files and 440 lines in two PRs. | R0 | The 27 engine record files in open PRs wait for the last batch. |
| D4 | CLI, engine | Other docs, root files, changelog, scripts, `.github/` comments: CLI about 23 files and 338 lines. Engine about 112 files and 418 lines. Include the comment at `testflight/jobs/d_longitudinal_visits/manifest.yaml:396`. Sweep the four marked lines in `docs/records/audit-2026-09-30/runs.jsonl` as record text, or move the record to the private repo. | R0 to R1 | Script edits are comments only. The 95 class C lines in engine scripts are mostly the 76 registry rows, which belong to G2, not D4. |
| D5 | CLI, engine | Source comments: CLI 18 files and 22 lines in one PR. Engine 149 files and 306 lines in about four PRs, one per package group. | R1 | Comment-only edits with the line count of each file unchanged, so the module size census and any line-keyed baseline stay true. A changed engine `execution/` module must stay on the physical-seam allowlist. No mutation ledger is rerun for a comment-only diff; the diff check proves it is comment-only. |
| D6 | CLI, engine | Tests: CLI 70 files and 120 lines. Engine 255 files and 565 lines in about four PRs. Include `tests/integration/golden/test_execution_e2e.py:9,371` and `tests/vectors/README.md:3`. One file rename in the engine. | R1 | Clean comments, docstrings and README prose. D6 does not touch the strings that section 9.5 gives to G2. Any other string that a test asserts on (for example `assert "Dennis" not in msg` in `E:tests/unit/plan/test_normalize_job_seed.py:116`) is listed by the builder and changed with its source in the same PR. The rename is a moved test, so that PR takes the full-suite trigger. |
| G2 | CLI, engine | Section 9.5: the data rows, the strings that carried the old word, and the refusal. | R2 | Merges only when no open PR holds an old-form row. |
| Z | CLI, engine | Delete the empty baseline and the ratchet code path. Archive mode checks markers. | R1 | Preconditions: every sweep merged; G2 merged in both repos; no literal old-form string in any test (9.5, list A); `ARTIFACT_HOST_EXCEPTION` and its test in the new form (9.5, list B). The row closes here. |

Each sweep PR has the same shape: (1) copy the files, as they are at the base commit, into `decoy-internal/<repo>/review-history/`; (2) edit; (3) regenerate the baseline; (4) the diff holds only marker lines and the baseline.

Expected size of the build: 6 new files per repo in S1, one new job per repo, about 16 PRs in the engine and about 9 in the CLI. A slice that needs a new module beyond the scanner stops and reports.

If the code sweeps D5 and D6 slip past QA-BETA, the ratchet holds the line and they ship in a 1.0.x patch (settled Q3). G2 and Z then follow them.

### 9.3 Keeping clear of open branches

1. Nothing breaks an open branch at S1, with the one exception named in 9.1. A branch that adds no marker and no new marked file passes. A branch that adds a marked file fails with the file and line number, and the author cleans it.
2. Every sweep skips files that an open PR changes. The builder computes the list with `gh pr diff --name-only` over the open PRs on the day of the sweep. Skipped files stay in the baseline and are swept when their PR merges or closes.
3. Cold areas go first: old plans, old records, the archive. Source and tests go last, after the V1 rows that are in flight have merged.
4. The mechanical part is a rerunnable tool. `decoy-internal/tools/hygiene_rewrite.py` rewrites owner tags to `(decided DATE)` and nothing else, and running it twice changes nothing.
5. Clean the branch before merging a sweep from main.
   1. On the branch, run `hygiene_rewrite.py`. Clean review-history lines by hand and commit.
   2. Merge main into the branch.
   3. Resolve each remaining conflict hunk by hand. Never take a whole file from one side.
   4. Run `hygiene_check.py file` on the resolved file and regenerate its baseline entry. Commit the resolution and baseline before review.
   5. The reviewer checks `git diff main...HEAD -- <file>`. It must show no removal of lines main added after the branch base.
6. The roadmap sweep D1 waits for the six open roadmap PRs to merge or close, then runs between two docs merges. The 70 CLI `docs/*` branches and 31 `plan/*` branches that are not yet PRs are cleaned by their authors before they open one; the brief change in S0 tells them how.
7. `plan/*` branches in the engine (145) hold plans that are not on main. They meet the check when they open a PR. The planner runs the tool and the scanner first.
8. A branch that edited `CLAUDE.md` or `AGENTS.md` gets a modify/delete conflict after A2. The resolution is "deleted", and the branch's change to that file is made in the companion repo instead. S0 announces a freeze on edits to those files.

### 9.4 Making the job required, and running it on main

| Repo | Today | Change |
|---|---|---|
| Engine | Branch protection requires 24 contexts. `scripts/dev/required_checks.py contexts` prints their names. `ci.yml` has no push trigger. | Add `.github/workflows/hygiene.yml` and its registry entry below. Add `check-success = hygiene` to `merge_conditions` in `.mergify.yml`. |
| CLI | The merge procedure enforces seven jobs. `ci.yml` already runs on pushes to main. | Add the same separate workflow and registry entry. The CLI lane sentry reads workflows by filename and accepts a separate PR workflow (`tests/sentry/tooling/_ci_lanes.py:172,480-490,588-590`). |

In both repos, S1 leaves `ci.yml` untouched. Trigger `hygiene.yml` on `pull_request` and on `push` with `branches: [main]`. Use no path filters or schedule. Set `permissions: {contents: read}`. Copy the shared workflow concurrency block from engine `tests/sentry/tooling/_ci_lanes.py:43-46`:

```yaml
concurrency:
  group: ${{ github.workflow }}-${{ github.event.pull_request.number || github.ref }}
  cancel-in-progress: ${{ github.event_name == 'pull_request' }}
```

Use one job with key `hygiene` on `ubuntu-latest`. Set `timeout-minutes: 10`. Omit job `if:`, `needs` and a display name. Pin actions to full commit SHAs as in the existing workflows. No other job may report the name `hygiene`. Register it in each `ci/required-jobs.toml`:

```toml
[[merge]]
workflow = "hygiene.yml"
jobs = ["hygiene"]
```

Branch protection (settled Q2 and Q7): both repos get `hygiene` as a required status check, and the CLI gets branch protection on `main`. The owner changes the settings himself. No agent changes branch protection. The A2 slice writes the exact steps as a vault note, `/home/cam/obsidian-vault/10_Projects/decoy/handoffs/RELEASE-HYGIENE-branch-protection.md`: for each repo the settings page, the context name to add (taken from `required_checks.py contexts` on the engine), the other contexts to keep, and a check to run afterwards (`gh api repos/<repo>/branches/main/protection`). The note is written when A2 merges, because a required context blocks any PR whose head has no run of the job, and by A2 the job has been on main for some days.

After the setting is on, each open PR must merge main once to get a `hygiene` run.

### 9.5 The decision grammar and the strings that carry the old word

Both repos check a dated decision with their own code:

| Repo | Grammar | Data in the old form |
|---|---|---|
| CLI | `is_dated_owner_decision` in `src/decoy/distribution/release_identity.py`; `tests/sentry/_ratchet.py` loads it | 1 row in `scripts/dev/sentry_registry.toml`; `ARTIFACT_HOST_EXCEPTION` at `release_identity.py:27` |
| Engine | `DECISION = re.compile(r"^owner \d{4}-\d{2}-\d{2} .{10,}$")` at `tests/sentry/_ratchet.py:36` | 76 rows in `scripts/dev/sentry_registry.toml`; 9 lines in 5 files under `tests/sentry/baselines/` |

S1 makes each grammar accept both words. G2 then does three things in each repo, in one PR per repo:

List A, tests that must keep proving the old form. After G2 some tests still need an old-form string, because they prove that the grammar refuses it. A literal would trip the `owner-tag` marker for ever. Each such string is built from parts (for example `OLD = "own" + "er"`, then `f"{OLD} 2026-11-18 ..."`), so no literal remains.

- CLI: `tests/sentry/release/test_decision_grammar.py:22-27` (the refused cases), `tests/sentry/test_ratchet_check.py:767-771`, `tests/sentry/ratchet/test_integrity.py:235`. In `tests/unit/release/test_release_identity.py`, move the dated fixture at line 26 to `decided`. Keep the bad date at line 43 and the wrong text at line 45 as refusal cases. Build any old-form inputs from parts. The accepted cases in the same files (`test_decision_grammar.py:15-17`, `test_ratchet_check.py:710`, `ratchet/test_bounds.py:21-22`, `ratchet/test_integrity.py:142,228,245`, `tests/sentry/run/test_no_subset_edit.py`) move to the new word, and each file gains one refused case for the old word.
- Engine: the same treatment for `tests/sentry/ratchet/test_integrity.py` (9 lines), `test_malformed_registry.py` (5), `test_bounds.py` (2), `test_base_run.py` (1), `tests/sentry/test_ratchet_check.py` (5) and `tests/sentry/_ci_lock_scan.py` (1). The builder reads each line and sorts it into "accepted case, move to the new word" or "refused case, build from parts".

List B, production strings.

- CLI `ARTIFACT_HOST_EXCEPTION` at `release_identity.py:27` becomes `"decided 2026-11-18: ..."`, and `tests/unit/release/test_release_identity.py:85` asserts the new prefix. The builder first checks `docs/release/frozen-surfaces.md` for this constant (section 18).
- The data rows: the CLI's one registry row, the engine's 76 registry rows and 9 baseline lines.
- The function name `is_dated_owner_decision` and the names of tests that hold the word are identifiers, not marker hits. They stay.

Last, the grammar refuses the old word, the messages name only the new form, and AT-8 passes. `sentry_registry.toml` is a file many branches append to, so G2 merges only when no open PR holds an old-form row.

## 10. History

Decided: history stays and the repos stay public. This plan does not touch history.

The plan still works under the other two answers. If the repos went private for a time, nothing here changes. If history were ever rewritten, `ci/hygiene.toml` `paths.deny` is already the input list a path filter needs, and the companion repo already holds the removed files. Class B and C text in old commits could not be filtered by path; that would be a new plan.

Known limit, accepted: the removed files and the old text remain readable in the public history and in old tags.

## 11. Acceptance tests

| Id | Test | Proves |
|---|---|---|
| AT-1 | `hygiene_check.py tree` exits 0 on main with the committed baseline, in both repos. | The baseline equals the tree. |
| AT-2 | The seven mutations in 5.4 each exit 1 and name the path, class and marker id. The three green cases exit 0. The golden Python file and the JSONL record both report `agent-name`. | The guard sees each class and does not fire on the known false hits. |
| AT-3 | No finding line holds file text. | Logs stay clean. |
| AT-4 | After A2: `git ls-files` matches no `paths.deny` row, and the baseline has no path entries. | W1. |
| AT-5 | After A2: `git check-ignore` accepts `CLAUDE.md`, `AGENTS.md`, `.claude/x` and `.codex/x`. | W4. |
| AT-6 | In S1: an sdist built with an untracked `.claude/x` and `docs/handoffs/x.md` in the tree passes, because hatchling leaves ignored files out; an archive with either file added by hand fails. | W5, and the check is not vacuous. The sdist `exclude` rows are removed only after this has passed on main. |
| AT-7 | After S0: the five proofs in the S0 row. After each A2 merge: `decoy-agent-link --all` reports no checkout without its files. | W6. |
| AT-8 | After S1: a row in either form is accepted, in each repo. After G2: a row in the old form is refused; every row on main is in the new form; no test file holds a literal old-form string. | Item 3 holds for the grammar. |
| AT-9 | After Z: the baseline file is gone and `tree` exits 0 with no ratchet code. | W2. |
| AT-10 | `~/bin/decoy-rows` and `~/bin/decoy-board` give the same row counts on the swept roadmap as before D1. | The roadmap tools still read it. |
| AT-11 | In both repos, verify that a PR and a push to main each report one `hygiene` check from `hygiene.yml`. In the engine, confirm the push starts no `ci.yml` run. | The required check runs on the PR and the merged tree. |
| AT-12 | The digest pin of 5.1: with a pattern changed in one repo's rule file only, the pin test in the other repo is red against the new digest. | The two rule files stay equal outside `scan.exempt`. |

Tests run on the test nodes, never on the devbox. The scanner's unit tests are stdlib-only and belong to the T0 set of the files they touch.

## 12. Placement

| New file | Directory | Map line | Sits beside |
|---|---|---|---|
| `.github/workflows/hygiene.yml` (both repos) | `.github/workflows/` | Engine CODEMAP:332, "Lightweight automatic PR checks". Add the matching CLI map row in S1. | `ci.yml` |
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
- The scanner has no option that switches a class off. A file is exempt only by a row in `scan.exempt` (two paths, plus the branch register in the CLI until REPO-CLEANUP) or by the `scan.data` class, which is still checked by path.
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
| Class B names in branch names inside the roadmap (`claude/...` branches in the branch register). | Settled: that one file is exempt until REPO-CLEANUP removes the branches. |
| A worktree loses its instruction files after a merge of main, and a builder runs without them. | Section 4.3: three git hooks, `--all` in the A2 step, and the `SessionStart` check. |
| The engine starts expensive CI jobs on every merge. | Only the new `hygiene.yml` gets the push trigger. AT-11 checks that `ci.yml` stays idle on a main push. |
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
| 7 | TOCTOU, check then use | main moves after the PR check | `hygiene.yml` also checks each push to main in both repos | AT-11 | remove the main push trigger from `hygiene.yml` |
| 8 | Weak test or fixture | a guard that passes because the baseline hides everything; an archive test that passes because nothing was built | AT-2 seeds each class; AT-6 adds a denied member by hand and expects red | AT-2, AT-6 | make the baseline loader accept a higher count |
| 9 | Refactor that changes behavior | comment sweeps D5 and D6; the grammar change in S1 | D5 and D6 diffs are comment-only with the line count kept; S1 keeps every old row valid | the diff check; `test_decision_grammar.py`; the engine ratchet tests | change a string a test asserts on |
| 10 | Frozen contract | the decision grammar; the engine sdist layout that carries the model pack | section 17 | `test_frozen_surface_map.py`; `test_wheel_ships_pack.py` | move `docs/v2/ml/packs/lgbm-v1` |

## 16. Enumerations

### Exit paths

- Scanner exit 0: no finding, and the baseline equals the tree.
- Scanner exit 1: a finding, a count above the baseline, or a baseline entry above the tree.
- Scanner exit 2: a rule file that does not parse, an unknown key in it, or an archive that cannot be opened. An error is never a pass, as in `scripts/dev/required_checks.py`.

### Routes

- `tree`, from the CI job and from the sentry test.
- `gitignore`, in the same job.
- `archive`, from `fresh-install-smoke`, from `candidate.py` and from `E:tests/packaging/test_wheel_ships_pack.py:116`.
- `file`, from `rules_gate`.
- `digest`, from the equality pin.

### FK shapes

N/A: the change reads paths and text and holds no relational data.

### Fields

- Rule file: `schema`, `paths.deny`, `marker.id`, `marker.pattern`, `scan.data`, `scan.exempt`.
- Finding: path, class, marker id, line number.
- Baseline: path, marker id, count.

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
| A dated-decision grammar | `is_dated_owner_decision` in `C:src/decoy/distribution/release_identity.py`; `DECISION` in `E:tests/sentry/_ratchet.py:36` | Each is extended in place. No third grammar. |
| A plan check at write time | `~/dev-loop-plugin/hooks/rules_gate.py` | One more call from it. |
| A private repo with a backup | A private machine-settings backup repo holds agent settings for the machine | Not reused: it is per machine, not per product. The companion repo is new. |

## 18. Frozen contracts

- `docs/release/frozen-surfaces.md` (CLI) and `docs/frozen-surfaces.md` (engine) list the frozen surfaces. S1 and G2 check if `ARTIFACT_HOST_EXCEPTION` or the decision grammar in `release_identity.py` is on the CLI list. If the constant is frozen, G2 stops before changing it and the question goes to the board; Z waits for the answer.
- The engine sdist must keep `docs/v2/ml/packs/lgbm-v1` at its path, because the wheel is built from it. No slice moves it.
- No CLI command, exit code, result schema or reason code changes in any slice.
- `ci/required-jobs.toml` keeps `schema = 1`.

## 19. Pre-mortem

It is three weeks later and the row has gone wrong. The likely causes:

1. A2 merged before every agent read from the companion repo, and builders ran with no instruction file. Guard: S0's five proofs, the git hooks and `--all` in the A2 step.
2. The check was made required on the first day and 57 open PRs went red at once. Guard: the setting is changed by the owner after A2, from the vault note, and the ratchet lets untouched branches pass.
3. A sweep of engine source collided with a V1 code row and cost a rebase round. Guard: sweeps skip files in open PRs, and D5 and D6 run last.
4. A marker pattern refused a product page and someone added a wide exemption. Guard: `scan.exempt` is a short list reviewed in each PR; patterns are narrowed instead, as revision 2 did for three of them.
5. G2 refused the old word while a branch still carried old rows, and the ratchet went red on main. Guard: G2 waits until no open PR holds an old-form row.
7. Main deleted the instruction files and 250 worktrees lost them at their next merge. Guard: the `post-merge` and `post-rewrite` hooks and `--all`.
6. Planners kept writing review rounds into plans because their briefs still said to. Guard: section 8 lands in S0, and `rules_gate` shows findings when the plan is written.

## 20. Settled

Decided 2026-12-10. These were the open questions of revision 1.

| Key | Decision |
|---|---|
| Q1 | One private companion repo, `decoy-data/decoy-internal`, with `cli/` and `engine/` trees. |
| Q2, Q7 | Branch protection on both repos with `hygiene` required. The settings are changed by hand from the vault note that A2 writes (section 9.4). No agent changes them. |
| Q3 | Everything is cleaned before QA-BETA, with code comments and tests last. If the code sweeps slip, the ratchet holds and they ship in a 1.0.x patch. |
| Q4 | The decision grammar becomes `decided DATE` (section 9.5). |
| Q5 | `docs/roadmap/branch-register.md` is exempt until REPO-CLEANUP removes the branches it names. |
| Q6 | `/home/cam` paths and the first name are owner markers. |

No decision is open. One may arise in G2: if `ARTIFACT_HOST_EXCEPTION` is on the frozen-surface list, the builder stops and asks (section 18).

## Appendix: the patterns behind the section 6 numbers

For a fresh count, group `git grep -I -c -E PATTERN origin/main` hits by path prefix. Exclude `scan.data` file types only outside `docs/`. For `.gitignore`, skip only the exact deny rows described in 5.2.

- Class B: `\b([Dd]ennis|[Cc]odex|[Bb]arry|Claude|Opus [0-9]|Sonnet|Haiku|Fable [0-9]|GPT-[0-9]|gpt-[0-9])\b|CLAUDE\.md|AGENTS\.md|\bclaude/[a-z0-9]|\bNO-GO\b|\bR[0-9]+ (GO|NO-GO)\b|\bGO-WITH|[Pp]lan gate|plan-gate|plangate|\b[Rr]e-?gate[ds]?\b|[Rr]eview round|[Ff]ix round|[Gg]ate table|double gate|cross-model|\b(subagent|sub-agent|slice runner|agentic)\b|\b(gate|review) (round|R) ?[0-9]`
- Class C: `\(owner,? ?(on )?20[0-9]{2}-[0-9]{2}-[0-9]{2}|\b[Oo]wner,? (on )?20[0-9]{2}-[0-9]{2}-[0-9]{2}|^Owner:|\*\*Owner:?\*\*|\bCam\b|CAM-STEPS|/home/cam\b|[Oo]wner (question|Q[0-9]|decision|call|answer|approv[a-z]*|said|asked|wants|review)|\b(ask|asks|asked|tell|told|flag|flagged|escalate|escalated|report|reported|question|questions|decision|handoff|note) (for|to|with) the owner|[Oo]pen owner`

The corrected patterns have zero hits on "aggregate" in either repo and none in `E:src/decoy_engine/fileaccess/`. The engine sweep includes these hits:

- D4: `testflight/jobs/d_longitudinal_visits/manifest.yaml:396` and `docs/records/audit-2026-09-30/runs.jsonl` at lines 25, 27, 29 and 31.
- D6: `tests/integration/golden/test_execution_e2e.py` at lines 9 and 371, and `tests/vectors/README.md:3`.
