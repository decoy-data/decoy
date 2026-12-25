# Platform V1

Status: plan

Part of the roadmap: [ROADMAP.md](../ROADMAP.md). Path shorthand (`E:`, `C:`, `P:`, vault) is defined there.

This page is the platform's track to V1, in the same shape as the [group files](groups/): tables of
rows, one state word per row, then what is left. It replaces nothing yet. The rows written before the
pause stay in [platform-parked.md](platform-parked.md) until phase 2 below has re-checked each one.

Decided 2026-12-25: "let's build a roadmap for platform to bring us to V1. first is cleanup, then
triage, then audit and reform roadmap." ([decisions.md](decisions.md)).

Sources: the restart direction, drift measurement and catch-up plan
([`P:docs/plans/2026-12-14-platform-restart-direction.md`](https://github.com/decoy-data/decoy-platform/blob/main/docs/plans/2026-12-14-platform-restart-direction.md),
"restart plan" below), the pause record ([`P:docs/PARKED.md`](https://github.com/decoy-data/decoy-platform/blob/main/docs/PARKED.md)),
the R2 gates ([release-gates.md](release-gates.md)) and the platform file of the corrective backlog
([corrective/platform.md](corrective/platform.md)).

## The four phases

| Phase | What it does | Done when |
|---|---|---|
| 1. Cleanup | Removes what the direction says the platform will not keep, and fixes what is broken on the way. No new features. | Every Phase 1 row is closed or moved by triage, and `P:main` holds the result. |
| 2. Triage | Gives every known item exactly one outcome: V1, Later, Maintenance or closed. Uses the three tests of the roadmap (freeze, safety, broken today), read against Platform V1. | No untriaged platform item is left: the parked rows, the parked branches, the corrective items, the cleanup findings and the open questions. |
| 3. Audit | Measures the cleaned platform against the engine and CLI as they are then, and against the R2 gates. Findings go to the [inbox](inbox.md) and are triaged the same way. | Each audit row has a dated record and its findings are triaged. |
| 4. Reform | Rewrites this page as the Platform V1 track: V1 rows by feature group, in build order, with the R2 gates restated. | [platform-parked.md](platform-parked.md) is archived and the roadmap index lists the platform rows. |

The phases run in this order. A later phase may start a row early only where the row says so in its
After column.

Row ids: PC is cleanup, PT is triage, PA is audit, PF is reform. State words are the roadmap's: NOT
STARTED, PLANNED, BUILDING, IN REVIEW, PARTLY MERGED. A finished row leaves for the
[shipped log](../RECENTLY-SHIPPED.md).

## Phase 1: Cleanup

| # | Item | Repo | State | Branch, plan or handoff | After |
|---|---|---|---|---|---|
| PC-1 | Delete before porting (restart plan P1): the workflows runtime, tables and page (the parked row WF-R backend); the platform's own scan runner, its results, tables, pages and names; the startup schema shims; the graph-mode preflight; dead scheduler and report code; web pages that call the deleted connector system. Also in the change: a pipeline save and its version row commit together; reports render for version 2 configs; a `quality_policy` block works on a real job; the evidence manifest goes from `r3.1` to `r4.0`; a shrink-only gate on private engine imports (64 found, 47 left) | platform, web | IN REVIEW. Done: the full suite on the locked environment (14 failures left, all known or load-sensitive, see PC-6); the three schema migrations on Postgres 16; the browser pass; `r4.0` confirmed 2026-12-25. The browser pass also found that a mask column with no strategy ran and wrote its source values; such a run is now refused. Left: the two required reviews and the merge | decoy-data/decoy-platform#206 | none |
| PC-2 | One writer for job status: every write goes through the compare-and-set writer. Six in-memory writes remain. The change renames inventory keys, and the ratchet check accepts removed keys only, so it needs a reviewed way to rename a key first | platform | NOT STARTED. A patch was built and not merged (the ratchet refused it) | corrective theme 2 | PC-1; a key-rename path in `P:scripts/dev/ratchet_check.py` |
| PC-3 | One of each shared layer: one error module for the API, one typed loader for stored pipeline YAML (about 17 sites parse it directly, corrective theme 3), one fetch helper in the web app | platform, web | NOT STARTED | corrective theme 3 | PC-1 |
| PC-4 | Web leftovers: the Studio "Privacy / scan" and "Verification" tabs showed fixture values as results and are hidden in PC-1 until engine results are wired in; Studio "Subsetting", the schedule and "Connectors" blocks in Studio settings, and `/studio/schedules` are still mock screens; `Files.tsx` is oversized; a stub column fetch stays in the HiFi canvas; unused connector types stay in `pipeline.types.ts`; the backend keeps a stub `POST /api/admin/seed-demo-connector` | platform, web | NOT STARTED. The remaining mock screens need a decision (PT-5) | none | PC-1 |
| PC-5 | Backend routes no web screen calls: 13 route prefixes, 35 routes by literal-string matching (approximate), among them `data-tables`, `passport`, `analytics`, `unmask`, `v2` and `webhooks`. Decide per prefix: API-only by design, missing screen, or delete | platform | NOT STARTED | none | PC-1 |
| PC-6 | A green base: the tests that fail on unmodified `P:main` are fixed, or recorded in one stored baseline the gate reads. The `gate` check on a platform pull request finishes as skipped today | platform | IN PROGRESS. Measured on `requirements-dev.lock`: 34 ids; 22 are fixed in decoy-data/decoy-platform#206. Left: 9 file-access cases recorded for V2, 1 job-create baseline case, 2 lock checks that need the engine repository, and 2 load-sensitive files; then the stored baseline and the `gate` check | parked rows CI-P1 to CI-P3 | none |
| PC-7 | Small fixes found in review: `reset_instance_data` unlinks files before its commit; the web lockfile needs a refresh; `P:docs/ROADMAP.md` points at the old repository owner | platform, web | IN REVIEW, except the lockfile refresh. The other two are in decoy-data/decoy-platform#206 | none | PC-1 |

Not cleanup, by decision: the dormant scheduler, lease and cgroup code is to be finished and
activated, never deleted (decided 2026-11-02). What happens to it is the job runtime decision (PT-5).

## Phase 2: Triage

| # | Item | Repo | State | Branch, plan or handoff | After |
|---|---|---|---|---|---|
| PT-1 | The parked rows: every row and restart step in [platform-parked.md](platform-parked.md) sections 6.1 to 6.3 is re-checked against `P:main` and gets one outcome. Known already: WF-R backend is built in PC-1; "Re-enable pre-scans" names a flag and a file that PC-1 deletes, so it closes and the pre-scan stage becomes part of parity (PA-2) | platform | NOT STARTED | [platform-parked.md](platform-parked.md) | PC-1 |
| PT-2 | The parked branches: each branch in sections 6.1 and 6.2 is merged, rebuilt on current main or dropped, with its head recorded. The NAME-REMOVAL platform half and the H-1 Wave B splits are re-planned against the cleaned tree, not replayed | platform | NOT STARTED | [platform-parked.md](platform-parked.md) sections 6.1 and 6.2 | PC-1 |
| PT-3 | The corrective backlog, platform file: its items in five themes. Theme 1 (notes on old plans) is read once and closed or rewritten; themes 2 to 4 become rows or close | platform | NOT STARTED | [corrective/platform.md](corrective/platform.md) | PT-1 |
| PT-4 | The cleanup findings: what PC-1 changed for an operator and what it found and left, as listed in the pull request. Each goes to the [inbox](inbox.md) as one line and is triaged | platform, web | NOT STARTED | decoy-data/decoy-platform#206 | PC-1 |
| PT-5 | The open decisions: the job runtime (restart plan P0: what is kept, rebuilt and deleted); the seven open questions in section 7 of the restart plan (one box or a pool, who installs custom providers, the role set, environments, GEN-API, the `.decoy` parser); UX map Q19, Q21 and Q25; whether the V1 build waits for CLI V1 to ship | platform | NOT STARTED. Each answer is one dated line in [decisions.md](decisions.md) | restart plan sections 5.1 and 7 | none |
| PT-6 | The triage record: one dated record that lists every item with its outcome and reason, in the form of the [1.0 scope triage](../records/2026-11-18-1.0-scope-triage.md) | platform | NOT STARTED | none | PT-1 to PT-5 |

## Phase 3: Audit

| # | Item | Repo | State | Branch, plan or handoff | After |
|---|---|---|---|---|---|
| PA-1 | Engine drift at the repin target: run the platform suite on the engine release the platform will pin and sort every failure by cause. Measured 2026-12-14 before cleanup: the pin is 0.18.0, and on 0.28.16 the suite had 850 more failing or erroring tests (restart plan section 3.2). Re-measure on the cleaned tree | platform, engine | NOT STARTED | restart plan section 3 | PC-1, PT-5 (the pin target) |
| PA-2 | Stage parity with the CLI: for each of the six stages of the one pipeline (source, subset, pre-scan, mask and generate, post-scan, delivery), what the engine provides, what the CLI exposes and what the platform does today. The platform wraps the engine and orchestrates; it has no screen today that shows engine pre-scan or post-scan findings | platform, web, engine | NOT STARTED | restart plan section 5.5 | PA-1 |
| PA-3 | Private engine names: every remaining import of a private engine module (47 after PC-1) is mapped to a public name at the pin target, or to a request for one, in the form of the CLI's list ([engine-api-needs.md](engine-api-needs.md)) | platform, engine | NOT STARTED | restart plan section 5.3 | PA-1 |
| PA-4 | Security: the R2 gates in [release-gates.md](release-gates.md) (the security ledger, the audit packet findings, dependency hygiene) checked against the cleaned tree, with the two live bugs recorded at the pause: SSO can resolve to the wrong account and does not bind the issuer; the outputs API returns an absolute path to a non-admin (OUT-PATH) | platform | NOT STARTED | [release-gates.md](release-gates.md) | PC-1 |
| PA-5 | Screens: every reachable screen is opened in a browser against a running backend and checked against the V1 UX map; every backend capability with no screen is listed (known: files-mode iteration by cloud account, cloud browse in Files) | web, platform | NOT STARTED | `P:docs/product/v1-ux-map.md` | PC-1 |
| PA-6 | Tests and CI: what runs where. The Postgres cases skip without a server, so migrations are proven on SQLite only; the full suite has no recent clean run; hosted CI is off | platform | NOT STARTED | parked rows CI-P1 to CI-P3, TT-T2, TT-T4 | PC-6 |
| PA-7 | Documents: every platform reference page and guide is checked against the cleaned tree; product pages that describe removed features are corrected | platform | NOT STARTED | none | PC-1 |

## Phase 4: Reform

| # | Item | Repo | State | Branch, plan or handoff | After |
|---|---|---|---|---|---|
| PF-1 | Rewrite this page as the Platform V1 track: V1, Later and Maintenance tables by platform feature group, each row with a state and an After column, from the triage record and the audit records | all | NOT STARTED | none | PT-6, PA-1 to PA-7 |
| PF-2 | Restate the R2 gates against the reformed rows, and name the Platform V1 release rows (packaging, install, upgrade and recovery run, documents, the final gate) | platform | NOT STARTED | [release-gates.md](release-gates.md) | PF-1 |
| PF-3 | Retire the old pages: [platform-parked.md](platform-parked.md) moves to the archive, the roadmap index lists the platform rows, and the platform-only Later candidates join the [feature backlog](feature-backlog.md) | CLI docs | NOT STARTED | none | PF-1 |

## What the V1 build is expected to hold

Not rows. This is the restart plan's order, kept here so the reform has a starting point; PF-1
replaces it.

1. The job runtime, as decided in PT-5: the database queue, admission from the engine's capacity
   estimate, slots enforced with cgroups, cancel and retry.
2. Public engine names only (PA-3), then the repin to the engine release chosen in PT-5.
3. Stage parity with the CLI (PA-2).
4. The management plane: users and roles, connections and secrets, schedules and triggers, audit
   and run history.
5. The release: packaging, install, upgrade and recovery, documents and the R2 gate.

## Later

Additive. Not scheduled until a release picks it up. The platform-only candidates stay in
[platform-parked.md](platform-parked.md#later-candidates-platform-only) until PF-3 moves them.

## Maintenance

No user-visible change. Merges at any time and never gates a release.

None yet. Triage places rows here.
