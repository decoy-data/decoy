Status: plan

# REPO-CLEANUP: branches, rows and docs cleaned before launch

Rules consulted: dev-rules `README.md`, `00-universal.md`, `risk-and-exceptions.md`, `development-loop.md` (PLAN), `destructive-operations.md`, `proportionality.md`, `reuse-first.md`, `scope-discipline.md`, `documentation.md`, `workspace-and-vcs.md` (commit messages), `testing.md` (Test depth)

Row: REPO-CLEANUP in `docs/roadmap/groups/health.md:23`. Date: 2026-12-16. Revision 3 incorporates the review of `184711f3` and retains the first review’s fixes. Bases: CLI `origin/main` `4f4b4ed3`, engine `origin/main` `abbac56a6`. Repos: `C:` is `decoy-data/decoy`, `E:` is `decoy-data/decoy-engine`. Both are public.

## 1. The row

Decided 2026-12-10: the repos are clean before launch. The row has three parts.

1. Branches. Delete merged and dead branches, and rescue unmerged work a row still needs. A branch delete on the remote is a repo-admin step.
2. Rows. Triage stale and Later rows, then archive each or turn it into a planned refactor.
3. Docs. Fold old handoffs and records into the wiki or an archive.

The row is on the path to 1.0. The release gate plan puts every 1.0 row except 93 and 94 in G0, including RELEASE-HYGIENE and REPO-CLEANUP, and G0 comes before the D-4 engine tag. The roadmap "After" cell says REPO-CLEANUP comes before RELEASE-HYGIENE. RELEASE-HYGIENE names REPO-CLEANUP as the owner of branches (`docs/plans/2026-12-10-release-hygiene.md:38`) and exempts `docs/roadmap/branch-register.md` from its check until REPO-CLEANUP removes the branches it names (same file, lines 183 to 184 and 636).

## 2. Guarantee and non-goals

When the last slice is done:

- G1. Neither repo has a remote branch whose same-repo PR merged into `main` at exactly the branch head, apart from branches that are class K (section 5.1) and branches merged after the inventory was taken.
- G2. Every other remote branch except `main` is in one of two states: kept, with a reason in the inventory (owner hold, open PR, open slice, named by a roadmap row or a current plan note, a local worktree, or a commit in the last 7 days), or archived in a private repo at its exact head and then deleted.
- G3. Every deleted branch can be restored from a recorded ref: `refs/pull/N/head` on the same repo for a merged branch, or the archive ref for any other branch.
- G4. GitHub auto-delete is on in both repos (decided 2026-12-16; this plan first said off, see D-3). It deletes the head of a merged pull request, and touches no other branch. After a merge, `slice-cleanup` queues only heads that `classify()` marks A. The repo admin runs `branch-prune` to delete eligible heads (D-2).
- G5. No row marked CLOSED stays in a roadmap group table, and each such row has a shipped log entry (roadmap rule 5, `docs/ROADMAP.md:78`).
- G6. Every Later and Maintenance row has a triage line in one record, and the archive list approved from that record is applied.
- G7. `docs/roadmap/branch-register.md` is gone. Any branch it named that is kept is named by the row that owns it.
- G8. Every completed plan in `docs/plans/` of both repos says so in its header (`Status: record`).

Non-goals:

- Branches in any repo other than the CLI and the engine. Platform, web and dev-loop branches are not in this row. The unfinished platform scheduler code is never deleted.
- Moving plans or records to new paths (section 5.3 and decision D-4).
- Removing review history or agent files from docs. RELEASE-HYGIENE owns that.
- Tags, releases, issues and PR text.
- Code. No file under `src/` or `tests/` of either repo changes, and no census, baseline or allowlist grows.

## 3. Established solutions

Search run on 2026-12-16: GitHub's branch and PR behaviour, git's delete and lease options, and what the loop already has. Each outside behaviour below is cited from the planner's knowledge of the docs. B0 and B4 confirm each one by a check before a slice relies on it.

| Need | Established answer | Use here |
|---|---|---|
| Stop merged branches piling up | GitHub offers repository-wide `delete_branch_on_merge`. Source: GitHub Docs, "Managing the automatic deletion of branches". | On in both repos (decided 2026-12-16). B4 checks the setting and uses the shared classifier for post-merge cleanup. |
| Recover a merged branch after delete | GitHub keeps `refs/pull/N/head` for every PR after the head branch is deleted. | The restore source for class A. Checked today: `refs/pull/665/head` and `refs/heads/docs/roadmap-init-review-quiet` both point at `89e2a629`. |
| Delete only if the branch did not move | `git push --porcelain --force-with-lease=refs/heads/B:<sha> origin :refs/heads/B`. Source: git-push(1), `--force-with-lease=<refname>:<expect>`. | Every delete carries the lease. A branch that moved after the inventory is refused, not lost. `--porcelain` gives a status line per ref, so one refused ref does not hold back the rest of a batch. |
| Classify a branch with conflicting changes | The old `merge-tree --write-tree` probe reported whether a squash appeared landed. | Remove the probe. Neither its tree nor its conflict status decides a class. |
| Keep work while removing it from a public repo | Push the exact head to a private repo, check it with `git ls-remote`, then delete the public ref. | B2 uses the private companion repo `decoy-data/decoy-internal` that RELEASE-HYGIENE S0 creates. |
| Inventory every branch | `~/bin/branch-analysis` (read-only classifier) and `~/bin/slice-cleanup` (queues merged slice branches in `~/.local/state/decoy/BRANCH-DELETE-QUEUE.tsv`). | Reused and fixed (B0). No second classifier. |

Custom code that remains: the fixes to `branch-analysis`, one small executor `~/bin/branch-prune` that reads the inventory and runs the lease-guarded pushes, and one change in `slice-cleanup`. Nothing found reads this loop's board and roadmap to decide which branch is still owned.

## 4. Facts today

### 4.1 Remote branches (2026-12-16, `git ls-remote --heads` and `gh pr list --state all --limit 2000`)

| Class | CLI | Engine |
|---|---|---|
| Branches other than `main` | 334 | 581 |
| PR merged into `main` at exactly the branch head | 238 | 281 |
| PR merged, then the branch moved | 1 | 3 |
| Open PR | 15 | 49 |
| Closed PR, not merged | 7 | 5 |
| No PR | 73 | 243 |
| Unmerged, no open PR, named in `docs/roadmap/**` on main | 15 | 49 |
| Unmerged, no open PR, last commit within 7 days | 22 | 8 |
| Unmerged, no open PR, older and not named | 44 | 194 |
| Squash-landed (merge-tree no-op) | 0 | 5 |

Prefixes of the older, unnamed set: engine `plan/` 110, `train/` 37, `feat/` 18, `docs/` 14; CLI `plan/` 17, `docs/` 11. The 266-line `BRANCH-DELETE-QUEUE.tsv` holds slice branches already found merged. They are a subset of class A.

### 4.2 Defects in `~/bin/branch-analysis`

1. Line 27: with no `--roadmap`, it reads `decoy-platform` `docs/ROADMAP.md`. The roadmap moved to the CLI repo on 2026-11-05, so every CLI and engine branch is judged against the wrong file.
2. Line 32: `gh pr list --limit 500`. The engine has more than 1,100 PRs, so older merged branches read as having no PR.
3. Line 15: `INFLIGHT` matches every `plan/.*` branch, so 127 old plan branches show as in flight and never reach the cleanup list.
4. Line 14: it includes `decoy-platform`, which this row does not touch.
5. Line 34: `json.loads(pr.stdout or "[]")` turns a failed `gh` call into "no PRs", and the helper `g()` at lines 17 to 19 returns the git return code but most callers drop it. A failed call can therefore send every branch of a repo to the wrong class.
6. The PR query does not ask for `baseRefName` or `isCrossRepository`, so it cannot tell a PR merged into `main` from one merged into another branch (the stacked case of CLI #749), and it cannot see that a branch is the base of an open PR.
7. It does not read the dev board (`~/.local/state/devloop/decoy/slices/*.json`, fields `branch` and `phase`) or local worktrees, so it cannot tell which branch an open slice uses.

### 4.3 Roadmap

- 37 rows marked CLOSED still sit in group tables: config 2, generate 4, health 5, mask 10, release 2, run 11, scan 1, trust 1. One more scan row has a retired state word. Two closed rows have no shipped log entry: `24r` (generate) and `SIGNATURE-SENTRY` (health).
- `docs/roadmap/branch-register.md` (32 lines, 15 entries) is linked from `docs/ROADMAP.md:161` and from the archived snapshot `docs/archive/2026-11-18-roadmap-before-split.md:640`.
- `~/bin/decoy-rows` (lines 77 to 100) already skips a CLOSED row in a table, and `~/bin/decoy-board` (lines 357 to 395) counts closed rows from the row state file. Removing closed rows changes no count that either tool prints.
- `tests/sentry/release/test_release_identity_sentry.py:559` and `:574` read row 94 from `docs/roadmap/groups/release.md`. Row 94 is open and stays.
- `tests/sentry/release/test_retired_name_residual.py:55` treats `docs/RECENTLY-SHIPPED.md` as history, so text moved there is allowed.

### 4.4 Docs

- CLI: `docs/plans` 46 files, `docs/records` 68, `docs/handoffs` 8, `docs/archive` 5. Engine: `docs/plans` 369, `docs/records` 188, `docs/archive` 18, `docs/handoffs` 1.
- 42 CLI files and 306 engine files under `src/`, `tests/`, `scripts/`, `ci/` and `.github/` cite a path under `docs/plans/`, `docs/records/` or `docs/handoffs/`. There are 53 CLI and 17 engine Markdown links into plans and records.
- Plan header words today. Engine: 98 `plan`, 82 `built`, 32 `record`, 6 `superseded`, and 18 other spellings of done or draft (`BUILT`, `DONE`, `implemented`, `built+gated` and others); about 114 plans have no `Status:` line. CLI: 21 `plan`, 7 `build`, 6 `proposal`, 3 `record`, and 9 others.
- RELEASE-HYGIENE A2 already moves both repos' `docs/handoffs/` to the private companion repo (its sections 7.2 and 7.4).

## 5. Design

### 5.1 One inventory, one executor

```
branch_rules.classify()   one function for branch-analysis, slice-cleanup and branch-prune
branch-analysis  (read-only)   -> inventory JSON + vault report
branch-prune     (dry run by default; --apply is run by the repo admin)
    before each batch: classify() again on live facts; a branch now K is skipped and logged
    class A -> live head == inventory sha == PR headRefOid == refs/pull/N/head -> lease delete
    class X -> push sha to decoy-internal archive/<repo>/<full-sha>/<branch> -> ls-remote check -> lease delete
    class K -> never touched
```

Classes, in this order (first match wins): K-named comes before A, so a cited branch never gets A or X even when its PR merged at the exact head.

| Class | Rule | Action |
|---|---|---|
| K-owner | An explicit keep or unresolved disposition in the reviewed register migration below covers this repo and branch. | keep until owner release |
| K-open | An open PR uses the branch as head or as base (`headRefName` or `baseRefName`). | keep |
| K-slice | A board slice record with `phase` other than `DONE` has the same `repo` (`engine` or `cli`) and the same `branch`. A branch of the same name in the other repo does not match. | keep |
| K-worktree | A local worktree of either repo has the branch checked out. | keep (`slice-cleanup` frees it) |
| K-named | A maintained roadmap or plan cites the full branch name (source and matching rules below). | keep; reason = the citing file and line |
| A | A same-repo PR (`isCrossRepository` false) merged with `baseRefName` `main` and `headRefOid` equal to the branch head. | delete; restore from `refs/pull/N/head` |
| K-recent | Last commit within 7 days. | keep this pass |
| X | Everything else, landed or not. A branch whose PR merged into a base other than `main` is X with the flag `stranded`; the B2 note lists stranded branches first, because their work may never have reached `main`. | archive, then delete |

Before B1 or B2 apply, account for all 15 register entries, including every branch in a grouped entry. Transfer explicit keeps and unresolved compare, fold, replay or conditional retire decisions to their owning roadmap rows or to a reviewed repo/branch/disposition table on the REPO-CLEANUP row. Include explicit holds from `releases-1x.md:457–462`. Keep all three engine route-coverage branches, including the held `blissful-goldberg-mkwpdk` branch (`e1f96acb`, under the `claude/...` prefix; `docs/roadmap/branch-register.md` holds the full ref). Record an owner release before removing a hold. B0 prepares the mapping on the existing roadmap and obtains review before either admin run. An unmapped disposition blocks apply. D-1 covers only unowned X branches. B0 reads the register dispositions until the migration lands, then reads their reviewed replacements. B3 verifies the mapping before retiring the register.

For K-named, the sources are `docs/ROADMAP.md` and every Markdown file under `docs/roadmap/` at CLI main, except `branch-register.md` and the holds table. The sources also include each vault note that exists under `10_Projects/decoy/` or `30_Resources/`, is cited by file name in a roadmap source, and has a `Status: current` header. Never scan the vault by status alone. Generated inventories, branch lists and cleanup handoffs are outputs and cannot supply citations, even when cited. A cited note that does not exist is not a source and does not stop the run. A note that exists but cannot be read stops the run. A file named with `--plan-note` is required.

Matching starts from the remote branch list, not from the text. A branch is cited when its full name appears in a source and the characters next to it are boundaries. Letters, digits, `_` and `-` continue a name. On the right, `/` also continues a name, and a period continues it only when a name character follows. On the left, a period continues a name. Every other character is a boundary, including a `/` on the left, so `origin/x` and `refs/heads/x` cite `x`. Punctuation inside a branch name is matched literally. A longer name such as `plan/key-one-v2` does not cite `plan/key-one`. (B0 redesign: tokenizing and link following lost citations.)

Why archive instead of reading each branch: an archived branch keeps every commit at its exact head, so no work is lost and no one has to judge 280 old branches one by one. A branch that turns out to be needed comes back with one push from the archive.

The inventory records full object IDs, class, reason, flags, PR numbers and last commit date per repo and branch, plus the complete merged PR records per repo. Store the collection timestamp. `branch-prune` refuses an inventory older than 24 hours.

`~/bin/branch_rules.py` owns `classify(branch, facts)` and the shared fact readers. Inventory reads all PR states. Before each apply batch, retain the inventory’s merged records and replace the open records with a complete live read per repo. Both reads use `gh pr list -R <repo> --state <all-or-open> --limit 5000 --json number,state,headRefName,headRefOid,baseRefName,isCrossRepository`. Refuse a capped result, invalid fields or a failed read. Index open heads and bases independently. Refresh board slices, worktrees, source citations, owner holds and remote heads, then call the same classifier. Only an unchanged eligible class at the same full SHA proceeds. Recheck A’s recovery ref immediately before delete. Restrict apply to the two named public repos and full branch refs other than main.

Fact readers fail closed on command errors, missing required output, invalid types or unreadable sources. A valid empty PR list is an observed result. B0 publishes an inventory only after both repos complete. A batch read failure stops further pushes and preserves recovery records for earlier batches.

Restore needs no local objects. A fetches `refs/pull/N/head` from the recorded public repo. X uses `refs/heads/archive/<repo>/<full-sha>/<branch>` on the verified private repo. Create with an expected-absent lease, verify the advertised ref equals the full SHA, and reuse an existing ref only after verifying exact equality. Never advance an archive ref. For either class, generate the TSV `restore` cell as `git fetch --no-tags <source> <source-ref> && test "$(git rev-parse --verify FETCH_HEAD)" = <sha> && git push --force-with-lease=<target-ref>: "${RESTORE_DEST:?set restore destination}" <sha>:<target-ref>`. Render each generated argument with POSIX shell quoting (including the full lease and refspec). Record the trusted source URL without credentials. Require an explicit destination; a real admin restore selects the original repo, and a drill selects a disposable local bare repo. A mismatched fetch or occupied destination refuses the restore.

Before a destructive push, atomically publish and fsync the updated recovery TSV and its parent directory, adding a recovery row for each target, keyed by repo, branch and full SHA. Keep the original TSV columns. A row records an intent and remains available even when the push outcome is unknown. Serialize writers, durably journal per-ref results in `BRANCH-DELETED-<date>.outcomes.tsv` beside the intent file, and reconcile pending intents against exact remote refs after interruption. Mark absent refs complete, retain moved refs, and require fresh eligibility and authorization before retrying a still-present target. Remove only confirmed queue entries under one queue-update helper in `branch_rules.py` that locks the complete read/modify/write for both prune and `slice-cleanup`’s append (wire both writers in B1), preserving concurrent additions.

Push form. Each delete is `git push --porcelain --force-with-lease=refs/heads/<b>:<sha> origin :refs/heads/<b>`, batched as several refspecs in one push without `--atomic`. The tool reads the porcelain status per ref: a ref the lease refused stays and is logged, and the rest of the batch goes through. No push uses `--force` or a `+` refspec.

Count limit. Both apply modes require `--expect-max N` for each repo, copied from the vault note. Preflight the entire candidate set for every repo before any push, including archive creation. Refuse any repo above N. Batch rechecks can only shrink that approved set.

### 5.2 Rows

AT-6 compares immutable base and candidate commits for each docs PR using the same frozen `rows.json`. Extract one shared group-table reader from `~/bin/decoy-rows:78` and `~/bin/decoy-board:356`; both reporters retain their existing defaults. Give their read-only comparison path an explicit repo, commit and board snapshot (`--roadmap-at <repo> <sha> --rows-state <snapshot>` on each tool prints only the comparable IDs, count and progress data), bypassing fetch, cache and notifications. Enumerate blobs recursively at each commit. In `## 1.0` tables extract the number or, if blank, the item ID. Compare sorted IDs with multiplicity and counts under each reporter’s existing open rule (table state for rows, frozen board state for board), and compare board progress totals. IDs come from the Git trees. A missing tree, unreadable state or parser failure fails the check.

R1 moves the 37 CLOSED rows out. R2 writes one triage record over every Later and Maintenance row, with these signals per row:

1. The state word disagrees with the board (`decoy-rows`, slice records).
2. The row names a branch that is not on the remote after B1 and B2, or a plan path that is on neither main nor a kept branch.
3. The row repeats an item already in `feature-backlog.md` or a `corrective/` file.
4. A closed 1.0 row already did the work.
5. NOT STARTED, no plan, and no release slot in `releases-1x/`.

Each row gets one disposition. Keep. Fix: a state word or a dead link, a tech fix applied in R3. Archive: move to `feature-backlog.md` or the matching `corrective/` file as an unscheduled item; needs D-5. Refactor: fold into an existing refactor row such as STRUCTURE-REVIEW or a TNR row; also needs D-5. Signal 2 uses the dry-run inventory from B0 (which branches B1 and B2 would remove), so R2 can start once B0 is merged; R3 re-checks signal 2 against the applied state.

### 5.3 Docs

The documentation rulebook says not to leave completed plans in active planning folders. Moving them is the costly part: 348 code files and 70 Markdown links cite plan and record paths, the RELEASE-HYGIENE sweeps D2 and D3 edit the same files, and plans and records stay public by the 2026-12-10 decision.

Recommended for 1.0 (decision D-4):

1. Handoffs leave through RELEASE-HYGIENE A2. Nothing more here.
2. Plans and records keep their paths. Slices D1-C and D1-E set `Status: record` on every completed plan, so a reader can tell history from live plans. They change the header line only.
3. Moving completed plans and old records under `docs/archive/` with every citing path rewritten is a 1.x item in the corrective backlog (D-4). It is cheaper after the RELEASE-HYGIENE sweeps, when each file has been touched once.

A plan is completed when its header word says so (`built`, `BUILT`, `build`, `DONE`, `implemented`, `built+gated`, `shipped`, `superseded`), or when it has no `Status:` line and every row it names is closed in the roadmap. A plan with no `Status:` line whose row is open gets `Status: plan`.

## 6. Slices

| Slice | Repo | Touches | Tests | Risk | After |
|---|---|---|---|---|---|
| B0 | `~/bin`, CLI roadmap (disposition migration) | `~/bin/branch-analysis`: fix the seven defects of 4.2. New `~/bin/branch_rules.py` holds `classify()` and the fact readers, shared with `branch-prune`. Apply the ownership sources, register migration and token boundaries of 5.1; remove the merge-tree probe; PRs are read with `--limit 5000` and the fields `number,state,headRefName,headRefOid,baseRefName,isCrossRepository`, and the run fails if the count equals the limit; every `gh` and `git` call fails closed; the blanket `plan/.*` match goes; repos are `decoy` and `decoy-engine` by default, with `--repos` to select within that pair; the board and worktree checks are added; the class table of 5.1 is written to `--json`. The vault report path stays. | New `~/bin/tests/test_branch_analysis.py`: a temp bare origin with one branch per class and a fake PR list passed by `--prs-json`. Each branch lands in its class. A board record in `DEVELOP` turns an A branch into K-slice; a record with the same branch name but the other repo does not. A PR merged into a non-`main` base gives X with `stranded`. A cross-repo merged PR does not give A. A branch that is the base of an open PR is K-open. Run B0 twice with its actual report in the fixture vault and an inventory, branch list and cleanup handoff naming X. X stays X; a genuine plan citing `origin/plan/key-one.` gives K, an exact backtick citation matches and longer hyphenated or dotted names do not. Register-only engine `blissful-goldberg-mkwpdk` (full ref under the `claude/...` prefix, as the register writes it) stays K-owner against both A and X evidence, including after migration. A conflicting and a clean branch both appear in the completed inventory. Fail closed: a `gh` error, malformed PR JSON and a git error each exit non-zero and write no inventory file. A PR list whose length equals the limit exits non-zero. Mutation: restore `or "[]"`; the gh-error test goes red. | R1 | none |
| B1 | none public (`~/bin`, vault) | New `~/bin/branch-prune`: reads the inventory JSON. For class A only. Before each batch of 50 it re-runs `classify()` with inventory merged PR records plus all live open heads and bases from the shared completeness-checked reader, refreshed board, worktree, ownership and head facts (5.1) and checks `refs/pull/N/head` equals the sha. The dry run lists the deletes. `--apply` needs `--expect-max N` per repo and pushes in the form of 5.1 (per-ref lease, porcelain status, no `--atomic`, no `--force`). Before deleting it durably records each recovery intent in `~/.local/state/decoy/BRANCH-DELETED-<date>.tsv` with the fetch-then-push restore command of 5.1 (same columns as `BRANCH-DELETED-2026-11-27.tsv`) and reconciles per-ref outcomes before removing confirmed lines from `BRANCH-DELETE-QUEUE.tsv`. Test an interleaved `slice-cleanup` append and prune reconciliation: the new queue entry survives. It writes the vault command note `10_Projects/decoy/handoffs/REPO-CLEANUP-delete-merged.md` with the exact command, the expected count per repo, and the check to run after. | New `~/bin/tests/test_branch_prune.py` on a temp bare origin with fake PR refs. A branch that moved after the live check is refused by the lease and stays, and the other refs of its batch are still deleted. A branch whose `refs/pull/N/head` differs is skipped. A K branch is never in the push. After the inventory, each of these makes an A branch skipped and logged: a new open PR beyond result 30 with the branch as head, then as base in a separate case (exercise the shared query via a gh stub honoring the requested limit); a board slice for that repo and branch moving to `DEVELOP`; a worktree checking the branch out. `--expect-max` set to the target count minus 1 refuses before any push and leaves the origin refs byte-equal. A dry run leaves the origin refs byte-equal. The restore command from the TSV, run in a fresh empty clone after `git gc --prune=now` on the origin, brings the branch back at the same sha. A saturated live PR read stops the batch. An unchanged merged control remains A and is deleted. Interrupt immediately before and after the delete push: the TSV is durable in both cases and restart reconciles each ref without deleting a replacement. Mutations: drop the lease (the moved-branch test goes red); skip the live `classify()` call (the new-open-PR tests go red); remove the `--expect-max` check (the N-1 test goes red). | R2. The `--apply` run is R3 and is done by the repo admin. | B0; D-2 (board key REPO-CLEANUP-BRANCHES) for the apply run only |
| B2 | none public (`~/bin`, vault, `decoy-internal`) | `branch-prune --archive --apply`: for class X, fetch each sha, push it to `decoy-data/decoy-internal` at the create-only full-SHA ref of 5.1, check with `git ls-remote` that the archive ref equals the sha, then lease-delete the public ref in the form of 5.1. After archive verification, refresh batch facts and rerun `classify()` immediately before public deletion. B1’s count preflight, durable intents and reconciliation apply. Before the first push, check that `gh repo view decoy-data/decoy-internal --json visibility --jq .visibility` prints `PRIVATE`, or stop. Restore lines fetch from the archive (5.1). Vault command note `REPO-CLEANUP-archive-unmerged.md` lists the `stranded` branches first, then each X branch with its last commit subject, grouped by prefix, so the reader can move any branch to K before the run. Apply such a hold through the reviewed K-owner table, even if the branch would otherwise be A. | Extend `test_branch_prune.py` with a second temp bare repo as the archive. The delete is refused when the archive ref is missing or differs. A target that is not private stops the run before any push. The new-open-PR (head and base), board and worktree cases of B1, repeated for an X branch. Archive two generations of `a;b`, the second a descendant. In separate empty repos execute each actual quoted TSV command against a disposable bare destination and assert the exact branch and each generation’s SHA. Substituting the wrong fetched SHA fails before push. Repeat interruption/reconciliation for X. Mutation: skip the archive check; the missing-archive test goes red. | R2. The `--apply` run is R3 and is done by the repo admin. | B1 executor and `test_branch_prune.py`; D-1, D-2 and D-6 (board key REPO-CLEANUP-BRANCHES) |
| B3 | CLI | Delete `docs/roadmap/branch-register.md` and its row at `docs/ROADMAP.md:161`. Reconcile all 15 pre-apply dispositions with the owning rows and recorded releases. Carry every outstanding hold and reason into its owning row (for example the two engine plan branches and the warehouse branch named in `docs/roadmap/releases-1x.md:457` to `:462`). Turn the link in `docs/archive/2026-11-18-roadmap-before-split.md:640` into plain text. If RELEASE-HYGIENE S1 has merged, remove its `scan.exempt` row for the register in the same PR. | T0: `tests/sentry/release/test_retired_name_residual.py`, `tests/sentry/release/test_release_identity_sentry.py`. `git grep -n "branch-register.md"` finds only plan files. | R1 | B1 and B2 applied |
| B4 | none public (`~/bin`, vault) | Vault note `10_Projects/decoy/handoffs/REPO-CLEANUP-auto-delete-branches.md`. Check that `gh api repos/decoy-data/<repo> --jq .delete_branch_on_merge` prints `true` for each repo. After a merge, `slice-cleanup` calls `classify()` in `~/bin/branch_rules.py` on live facts. Queue only a class A remote head. For the backlog, `branch-prune` queues a delete only after the shared classifier and the B1 or B2 recovery checks pass. Only the repo admin applies remote deletes (D-2). `~/bin/slice-cleanup` (lines 259 to 264): the branch counts as gone only when `git ls-remote` at line 260 returns 0 with empty output; then print `remote branch already deleted` and add no queue line. A read failure keeps both refs, prints `keep: cannot read remote` and adds no queue line. Decide local deletion separately from remote queue eligibility. Retain the existing merged-PR, open-slice and worktree safeguards. For an unchecked-out local ref verify `git merge-base --is-ancestor <observed-local-sha> <verified-merged-head>` succeeds. Only on apply, delete with `git update-ref --no-deref -d refs/heads/<branch> <observed-local-sha>`; a changed tip or failed proof stays. Remove the `branch -D` path. Share the queue lock from 5.1. | New `~/bin/tests/test_slice_cleanup_remote_gone.py`: a merged slice whose remote branch is absent (rc 0, empty output) adds no line to the queue file; a merged slice whose branch still exists adds one when eligible, even when an unchecked-out local branch is one unpushed commit ahead (assert its ref survives at that commit). An eligible unchanged merged local tip is removed; a tip advanced after proof survives. An `ls-remote` failure (rc non-zero) adds no queue line and prints the keep verdict. A held head and a head merged into a non-main base both stay out of the slice queue. | R1 | B0 classifier. Local-tip safety can ship independently of B1’s queue writer change. |
| R1 | CLI, `~/bin` | Move the 37 CLOSED rows and the one retired scan row out of the group tables. Check that `docs/RECENTLY-SHIPPED.md` has an entry for each; add short entries for `24r` and `SIGNATURE-SENTRY`. Keep the open count in `docs/ROADMAP.md:92` true and add a dated note that closed rows left their tables. | T0: the two sentries named in B3. Implement AT-6 through the shared reader of 5.2. With one frozen board, removing a CLOSED row also closed on the board passes; removing an open row fails, as does replacing its ID at constant count. | R1 | none. Merge right after a docs merge, because roadmap files are busy. |
| R2a | CLI | Triage record, part 1: `docs/records/2026-12-XX-later-row-triage.md`, one line per Later and Maintenance row of `run.md`, `mask.md` and `generate.md`: row, signals hit, disposition, one-line reason. | Record only. Every Later and Maintenance row of those three files has exactly one line (count check). | R0 | B0 merged (dry-run inventory) |
| R2b | CLI | The same record, part 2: the other seven group files. | The same count check over all ten files. | R0 | R2a |
| R3 | CLI | Apply the R2 record. "Fix" lines at once. "Archive" and "refactor" lines only as approved under D-5. An archived row becomes one item in `feature-backlog.md` or the matching `corrective/` file, keeps its id, and leaves its table. Update the Later count in `docs/ROADMAP.md:92`. | AT-6 on R3’s merge base and final candidate with one frozen board. T0: the two sentries named in B3. | R1 | R2b; D-5 for archive and refactor lines |
| D1-C | CLI | Header line only, in `docs/plans/*.md`: `Status: record` for each completed plan by the rule in 5.3, `Status: plan` for a plan with no header whose row is open. No other line changes. | Record only. `git diff --numstat` shows 1 added and 1 removed line, or 1 added and 0 removed, per file. | R0 | D-4 |
| D1-E | engine | The same in `E:docs/plans/*.md`, skipping files that an open engine PR touches (list them in the PR). | Same diff check. Sphinx `-W` docs build stays green (plans are outside the toctree; check that once). | R0 | D-4 |

Expected size: four changed tools, one new tool and two shared modules in `~/bin`, four new test files there, three vault notes, the B0 disposition migration and five CLI docs changes (B3, R1, R2, R3, D1-C) and one engine docs PR (D1-E). No file under `src/` or `tests/` of either repo changes. A slice that needs more stops and reports.

The row closes when B1 and B2 are applied, the B4 local-ref and remote queue guards are installed, B3, R1, R3, D1-C and D1-E are merged, and AT-4 passes with auto-delete on in both repos.

Builder briefs carry the commit rule (Conventional Commits subject, no body unless it says why, last line `cam`) and the test scope block of `testing.md`. The `~/bin` slices edit a copy of each tool and move it into place, because a running loop may be executing it.

## 7. Acceptance tests

| Id | Check | Pass |
|---|---|---|
| AT-1 | After B1 apply, `branch-analysis` on both repos. | No class A branch, apart from branches merged after the inventory and branches the live re-check moved to K. |
| AT-2 | After B2 apply. | Every branch except `main` is class K with a reason, or was created or merged after the inventory. |
| AT-3 | Sample five confirmed deletions per class and repo (all if fewer). For each, `git init` a fresh empty work repo, set `RESTORE_DEST` to a newly created local bare repo, and run the actual TSV command with read-only access to its real recovery source. Isolate Git configuration and allow only file transport for the push. | Only the disposable destination receives a push. Its exact `refs/heads/<branch>` equals the recorded full SHA. Compare sorted public head refs before and after the drill; require equality. |
| AT-4 | After B4, check `delete_branch_on_merge` is `true` on both repos. Exercise three same-repo PR merges with disposable bare remotes. Inspect the queue and remote refs. | For an eligible merge into `main`, `slice-cleanup` queues the head and admin apply deletes it. The disposable remotes have no auto-delete, so a head there stays until the tools act; on GitHub the head of a merged PR is gone at the merge (D-3) and the tools skip it. A K-owner head stays at its SHA after apply, with no queue entry. A head merged into a non-main base stays out of the slice queue. It survives B2 apply with a missing or mismatched archive SHA. Admin apply deletes it only after B2 verifies the exact archive SHA. |
| AT-5 | After R1. | No group table row has a state cell that starts with CLOSED. Every moved row id is in `docs/RECENTLY-SHIPPED.md`. |
| AT-6 | For each of R1 and R3, compare that PR’s merge-base SHA and final candidate SHA with one frozen board snapshot as in 5.2. | Both reporters preserve the exact open 1.0 IDs and their counts, and board progress totals match. For each tool, capture `~/bin/<tool> --roadmap-at "$repo" "$base_sha" --rows-state "$snapshot"` and the same command with `"$candidate_sha"`; require successful reads and `diff -u` exit 0. Record both SHAs. |
| AT-7 | After B3. | No Markdown link in either repo points at `branch-register.md`. |
| AT-8 | Any run without `--apply`. | Origin refs are byte-equal before and after. |
| AT-9 | After D1-C and D1-E. | Every file in `docs/plans/` has a `Status:` line, and no file holds a done-word other than `record`. |

All checks run read-only against public repos; checks that exercise pushes use only disposable bare destinations. Only the separately authorized admin operations change public refs. Test-node command: `pytest -q ~/bin/tests/test_branch_analysis.py ~/bin/tests/test_branch_prune.py ~/bin/tests/test_slice_cleanup_remote_gone.py ~/bin/tests/test_roadmap_rows.py` (all pass required). Exercise recovery on disposable fixtures before either admin apply. The `~/bin` tests use pytest with temp repos under `~/scratch/repo-cleanup/` and need no project venv. The CLI T0 sentries run on a test node through the usual runner, never on the devbox.

## 8. Open decisions

None of these blocks building B0, B1, B4 or R1. REPO-CLEANUP-BRANCHES (D-1, D-2, D-6) gates the B1 and B2 apply runs and the B2 build. D-4 and D-5 are asked when D1 and R3 are next.

| Key | Question | Recommended |
|---|---|---|
| D-1 | Archive, then delete, the about 280 unmerged branches that no open PR, slice, row, current plan note or recent commit holds (class X). Each is pushed to the private `decoy-internal` repo at its exact head before the public delete. | Yes. Nothing is lost, and reading 280 old branches one by one buys little. |
| D-2 | Who runs `branch-prune --apply` for B1 and B2. Remote deletes are a repo-admin step today. | The repo admin reviews the disposition migration, counts and recovery evidence, then authorizes and runs each apply on its final inventory. Each note gives the expected count, and the tool stops if a run would delete more. |
| D-3 | GitHub auto-delete on both repos. | Changed (decided 2026-12-16): auto-delete is on. It removes the head of a pull request when that pull request merges, a held branch included, so a branch that must stay is kept without an open pull request or restored from the merged one. |
| D-4 | Docs part: keep plans and records at their paths for 1.0, mark completed plans `Status: record` (D1-C, D1-E), and put the physical move under `docs/archive/` in the corrective backlog as a 1.x item. | Yes (section 5.3). The other choice is to move now, which needs its own plan with a path rewrite and a link check, and conflicts with the RELEASE-HYGIENE sweeps. |
| D-5 | Approve the "archive" and "refactor" lines of the R2 record, as one batch or row by row. Archiving a Later row moves it from 1.x to the unscheduled backlog. | Approve as a batch, with any row pulled out by name. |
| D-6 | Create the private repo `decoy-data/decoy-internal`. B2 needs it. This is its own repo-admin step; RELEASE-HYGIENE S0 also uses the repo, but B2 does not wait on S0. | Create it now, private, so both rows can start. |

No census, baseline, allowlist or module-cap growth is needed. If `test_retired_name_residual.py` keeps a per-file count, R1 may shrink it. A shrink is not growth.

## 9. Placement

| New file | Directory | Why there | Sits beside |
|---|---|---|---|
| `branch-prune` | `~/bin/` | Loop tools live there, backed up by the agent-config repo | `branch-analysis`, `slice-cleanup` |
| `branch_rules.py` | `~/bin/` | The one place the class rules live | `branch-analysis` |
| `roadmap_rows.py` | `~/bin/` | Shared Git-tree table reader for AT-6 and the two reporters | `decoy-rows`, `decoy-board` |
| `test_roadmap_rows.py`, `test_branch_analysis.py`, `test_branch_prune.py`, `test_slice_cleanup_remote_gone.py` | `~/bin/tests/` | The existing test folder for `~/bin` tools | `test_plan_lint.py` |
| `REPO-CLEANUP-*.md` (3) | vault `10_Projects/decoy/handoffs/` | Commands for a repo admin go in a vault note first | the RELEASE-HYGIENE branch protection note (planned) |
| `2026-12-XX-later-row-triage.md` | `C:docs/records/` | Dated records | `2026-11-18-1.0-scope-triage.md` |

## 10. Design notes

- New structure: one branch rules module, one executor script and one shared roadmap table reader. `classify()` is the only place that decides a class; the analyser and the executor both call it, so the delete rule is written once and the live re-check cannot drift from the inventory rule.
- House style: the executor takes the inventory path and one target class (A by default, `--archive` selects X). Both modes preview unless `--apply` is also present. No flag changes the class rules.
- Pattern followed: the 2026-11-27 delete record (`BRANCH-DELETED-2026-11-27.tsv`, one restore command per branch) and the merged-head test in `slice-cleanup` (lines 256 to 280), now with a git lease and the PR ref as the proof of recovery.
- Rejected: archive tags on the public repos. A tag on a public repo is public, so the old branch names stay visible.
- Rejected: deleting class X without an archive. 194 engine and 44 CLI old branches hold commits that no other ref holds.

## 11. Risks

| Risk | Handling |
|---|---|
| A branch moved between inventory and delete. | The lease refuses it. It stays and shows in the next inventory. |
| A builder pushes while B1 runs. | The same lease. Open slices are K-slice and never in the push. |
| A plan that an open row needs exists only on a `plan/` branch. | K-owner protects explicit holds and K-named keeps a branch cited by the roadmap or a current vault plan note. Any other plan branch is archived and can be restored. The B2 note lists each X branch so the reader can move one to K first. |
| The archive repo is public by mistake. | B2 checks visibility before the first push and stops. |
| A PR merges while its head is held or before B2 archives it. | Accepted (D-3): GitHub deletes the head at the merge. The merged pull request keeps the commits, and its Restore branch button brings the head back. |
| Roadmap files conflict with open docs PRs. | B3, R1 and R3 are built and merged by the docs lane right after a docs merge, as RELEASE-HYGIENE D1 is. |
| D1-E conflicts with open engine PRs that edit plans. | D1-E skips those files. Each such PR sets its own plan header before it merges. |

## 12. Failure modes: class table

| # | Class | Where it can happen here | Closing structure | Guard test | Mutation that turns it red |
|---|---|---|---|---|---|
| 1 | value leak | N/A: no slice reads or prints customer data. The tools print branch names, shas and PR numbers only. | none needed | none | none |
| 2 | cleanup left behind | A deleted branch leaves its queue line in `BRANCH-DELETE-QUEUE.tsv`, or a slice queues a branch GitHub already deleted. | `branch-prune` reconciles durable intents and removes confirmed queue entries under the shared lock; `slice-cleanup` adds no line when the remote branch is gone (B4) | `test_branch_prune.py` queue case; `test_slice_cleanup_remote_gone.py` | keep the queue line after delete; the queue test goes red |
| 3 | state drift | The inventory goes stale: a branch moves, a PR opens, a slice starts. | Live re-check per branch plus the git lease; inventory older than 24 hours refused | moved-branch and stale-inventory cases in `test_branch_prune.py` | drop the lease; the moved-branch test goes red |
| 4 | route | N/A: no run route, data path or backend is touched. The only "routes" are the two delete modes, covered in Enumerations. | none needed | none | none |
| 5 | referential break | A kept row or plan points at a deleted branch; a link points at the deleted register. | K-named class reads the roadmap and current plan notes; B3 moves kept names into their rows; R2 signal 2 lists dead branch and plan refs | `test_branch_analysis.py` named case; AT-7 | remove the roadmap source from the named set; the named case goes red |
| 6 | untrusted input | Branch names come from a public remote and are passed to git. | Names are passed as list arguments, never through a shell; refs are fully qualified `refs/heads/<name>` | `test_branch_prune.py` with a branch named `-x` and one with a space-free odd name such as `a;b` | build the command as a shell string; the odd-name case goes red |
| 7 | toctou | Check-then-use between the archive check and the public delete, and between the PR check and the delete. | The delete is a lease on the exact sha that was checked; the archive check reads the archive after the push | moved-branch and missing-archive cases | skip the archive ls-remote check; the missing-archive test goes red |
| 8 | weak test | A test that passes against a tool that deletes nothing, or that only checks its own fake. | Every delete test asserts on the temp origin's real refs before and after, not on the tool's output | AT-8 dry-run byte-equal check; restore round trip | make `--apply` a no-op; the "branch is gone" assertions go red |
| 9 | refactor drift | B0 edits a tool other loops use (`branch-analysis` writes the vault report). | The report path and columns stay; new fields are added to the JSON only | `test_branch_analysis.py` checks the report header columns | rename a report column; the header check goes red |
| 10 | frozen surface | N/A: no frozen contract is touched. See Frozen contracts. | none needed | none | none |

## 13. Enumerations

### Exit paths

- `branch-analysis`: exit 0 with an inventory; non-zero, with no inventory written, when either PR read hits the limit, a `gh` call fails or returns JSON that does not parse, or a git call fails (B0, replacing the silent `--limit 500` at the tool's line 32).
- `branch-prune` dry run: exit 0, pushes nothing.
- `branch-prune --apply` or `--archive --apply`: exit 0 when every target is deleted or skipped with a reason; non-zero when the inventory is stale, the archive is not private, the target count is over `--expect-max`, or a required read or recovery write fails (preflight failures prevent all pushes; later batch failures halt remaining work). A ref the lease refuses is logged and skipped; the run still exits 0 and the next inventory shows it.
- `slice-cleanup`: unchanged exit codes 0, 2 and 3 (its docstring); B4 guards both the queue write and the local-ref delete.

### Routes

- Class A delete: proof is `refs/pull/N/head` equal to the sha (for example `refs/pull/665/head`).
- Class X archive then delete: proof is the archive ref equal to the sha.
- Class K: no action.
- Roadmap edits go through the docs lane, one PR each (B3, R1, R3), per `docs/ROADMAP.md:78`.

### FK shapes

N/A: no table, key or foreign key is involved; this row changes branches and docs only.

### Fields

- Inventory row: `repo`, `branch`, `sha`, `class`, `reason`, `flags`, `prs`, `last_commit`; inventory metadata also retains timestamp and merged PR records by repo.
- Delete record row: the columns of `BRANCH-DELETED-2026-11-27.tsv`: `repo`, `branch`, `class`, `sha`, `restore`.
- Triage record line: row, signals, disposition, reason.

### Output surfaces

- The vault report from `branch-analysis` and the three vault command notes. No data values; names, shas and counts only.
- `~/.local/state/decoy/BRANCH-DELETED-<date>.tsv` and its sibling outcomes journal.
- CLI docs: `docs/roadmap/groups/*.md`, `docs/RECENTLY-SHIPPED.md`, `docs/ROADMAP.md:92` and `docs/ROADMAP.md:161`, the new triage record, and plan headers. The sentries that read them: `tests/sentry/release/test_release_identity_sentry.py:559` and `tests/sentry/release/test_retired_name_residual.py:55`.

## 14. Reuse inventory

| Need | Existing piece | Reused how |
|---|---|---|
| Classify branches | `~/bin/branch-analysis` | Fixed and extended (B0), not replaced |
| Find merged slice branches | `~/bin/slice-cleanup` merged-head test and its queue file | Queue lines feed class A; remote eligibility, local ancestry and exact-tip guards in B4 |
| Restore record format | `BRANCH-DELETED-2026-11-27.tsv` | Same columns |
| Private place for kept work | `decoy-data/decoy-internal` from RELEASE-HYGIENE S0 | Archive refs under `archive/<repo>/` |
| Row state and counts | `~/bin/decoy-rows`, `~/bin/decoy-board` | Share the ref-aware table reader in 5.2 and compare pinned inputs |
| Unscheduled items | `docs/roadmap/feature-backlog.md`, `docs/roadmap/corrective/` | Home of an archived Later row |

## 15. Frozen contracts

None touched. No public CLI or engine name, default, output, exit code, reason or stored format changes. `docs/release/frozen-surfaces.md` lists nothing under `docs/roadmap/`, `docs/plans/` or `~/bin`; the B3 builder checks that once before deleting the register.

## 16. Pre-mortem

1. The delete removed a branch an open row needed. Guard: K-owner, K-named, K-slice and K-recent; the archive keeps every X branch; restore is one push.
2. The tool deleted far more than expected. Guard: the vault note states the expected count per repo, and `--apply` stops when the target count is over it.
3. A merged branch could not be restored because its PR ref differed. Guard: class A requires `refs/pull/N/head` equal to the sha, else the branch is skipped.
4. The roadmap tools counted differently after R1. Guard: AT-6 before and after.
5. D1-E broke an open engine PR with a header conflict. Guard: files in open PRs are skipped.
