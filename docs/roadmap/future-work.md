# Future work: how to use the two backlogs

Status: current

Part of the roadmap: [ROADMAP.md](../ROADMAP.md). Added to the repo on 2026-12-11 (decided 2026-12-11: the backlogs and this guide must live in the repo as retained future work).

**For:** planners and whoever picks the next 1.x rows or the next corrective work. Written 2026-12-11 as a planner's first pass. Product decides the order; this note recommends one.

The roadmap ([ROADMAP.md](../ROADMAP.md), [releases-1x.md](releases-1x.md)) stays the source of truth for release slots. This guide ranks the two lists against it and says where it differs.

## Sequence

This is the master development order (decided 2026-12-11, changed 2026-12-26). The roadmap and both backlogs are planned from it.

QA and bug fixes run through the first quarter of 2027. Work on 0.1.1 and later runs at the same time. The rows and fixes that block 0.1.0 come first. The numbers below give the priority, not a wait.

1. Finish the 0.1.0 rows.
2. The full QA pass and its fixes.
3. Launch preparation, in two parts. 3a: benchmark for the initial launch and update the website benchmark tables. 3b: documentation update.
4. 0.1.0 comes out.
5. Speed, efficiency and code health: router consolidation, each column on its own fastest strategy, and single factories for cross-cutting concerns.
6. Final benchmark, after all speed work.
7. Engine complete.

Other 1.x feature rows and corrective rows that do not affect speed or efficiency have a lower priority than step 7.

This order does not move any release row. Release slots stay as [releases-1x.md](releases-1x.md) gives them. Where a ranking below conflicts with this order, this order wins.

## How to use the two lists

There are two lists.

- [feature-backlog.md](feature-backlog.md) holds the additive items: new capability beyond 0.1.0. Every item has a rank tag.
- [corrective-backlog.md](corrective-backlog.md) indexes 1069 corrective items: bugs, gaps, weak tests, cleanup and wrong docs that did not block V1. The items are in one file per area in [corrective/](corrective/). It is too large to rank line by line, so each area file starts with a Themes block.

Rules for both:

1. Nothing here lands before the first public release, 0.1.0, ships. This is the land rule in [releases-1x.md](releases-1x.md). One exception (decided 2026-12-11): breaking changes land before the 1.0 freeze, as 0.1.0 work. They are the exit-code fix (corrective item M-2), the Python 3.12 floor, the CLI flag renames and the `validate --json` shape. See decision 5 below.
2. Before you plan a feature row, read the themes that name it under "Do it before". Fix first, then build, when both touch the same code.
3. Before you plan any row, check it against [2.0-holding.md](2.0-holding.md).
4. A new feature idea goes to [feature-backlog.md](feature-backlog.md) with a tag. A new finding goes to the matching area file listed in [corrective-backlog.md](corrective-backlog.md). Both go in through a docs PR; there is no separate inbox file.
5. How backlog items become releases is in [releases-1x/section-5.md](releases-1x/section-5.md): lanes by code area, ordered steps, and release batches.

### Feature tags

Each feature line ends with `{imp: H|M|L, size: S|M|L|XL, wave: 1|2|3|2.0, needs: <ids>}`.

| Field | Meaning |
|---|---|
| `imp` | Importance. How many common users the item helps and how much, judged against the V1 goal: the fastest engine for the most common scenarios. H helps most users or removes a blocker. M helps a clear group. L helps few users or is a nice extra. |
| `size` | Rough build effort. S is under 2 days. M is up to a week. L is up to 3 weeks. XL is larger. |
| `wave` | Build priority, independent of release. 1 is built first, 2 next, 3 later. 2.0 needs a compatibility break under [post-1.0-plan.md](post-1.0-plan.md). An item can be wave 1 and still have a later release, or none. Ship order comes from the release tables in [releases-1x.md](releases-1x.md) and `releases-1x/section-*.md`. |
| `needs` | Items that must ship first. |

Wave 1 has 45 items, wave 2 has 68, wave 3 has 98, and 2 items are tagged 2.0. The importance counts are 37 H, 96 M and 80 L (tags decided 2026-12-11, counted 2026-12-25).

How the tags were set:

- Speed on common jobs (CSV and Parquet files, PII columns, foreign keys, multi-table jobs) ranks highest. That is the V1 goal.
- Only accidental leaks count. Hardening against hostile in-process code ranks low.
- Decoy is self-hosted for one organization, with a cap of about 100M rows. Multi-tenant and very large scale items rank low.
- The platform is parked, so every platform item is wave 3.

### Corrective themes

A theme groups the items of one area that one design change can close. Each theme gives a rough count, importance, size and a recommended fix. The counts come from keyword matching and are rough. Where a theme names a choke point, fix the choke point; do not patch the items one by one.

"Single notes" are items that fit no theme. Fix each one when its file is next touched.

An item marked `(likely fixed)` looked fixed on origin/main in a quick check (10 items). Confirm, then close it.

## Recommended sequence: the first feature rows

This order applies inside the [Sequence](#sequence) above: rows for speed, efficiency and code health are built in step 5, and the other rows here come after step 7. Within that, it follows the four sections set on 2026-12-10 and starts with Section 1 (fast and solid). Corrective themes that must come first are named in the next section.

| Order | Row | Why now |
|---|---|---|
| 1 | 89 WIN-FEAS, then 6 WIN-RUNNER | Already planned as a later 0.1.x release. Windows users cannot run Decoy at all until it ships. |
| 2 | BEHAVIOR-VERSION | Small, and six later rows wait for it: the fit fixes, the generation draw speed-ups, wider pools, detector sets. Build it first so nothing queues behind it. |
| 3 | PER-COLUMN-ROUTING-S2, with SEAM-REASONS | Today one slow column takes the whole table off the fast path. This is the most common cause of a slow mask run. SEAM-REASONS tells the user why a job left the fast lane. |
| 4 | UNIFIED-MULTI-TABLE | Several tables with no foreign key is the most common job. Each table gets the native slice. |
| 5 | FK-CHUNKED-HASH-CHILD, then FK-CHUNKED-NATIVE | Foreign-key jobs on large tables are the next most common job. These keep them native. |
| 6 | RUST-DATE-TEXT | Dates and free text are in almost every table. |
| 7 | CHUNK-PARALLEL | Uses all cores on large files. It comes after the routing rows so it runs the final routes in parallel, not routes that are about to change. |
| 8 | GEN-ONE-DRAW, then GEN-ARROW-HANDOFF and the early GEN-VECTOR-DRAWS slices | The generation speed program in its planned order ([ROADMAP.md](../ROADMAP.md)). GEN-ONE-DRAW means each later speed-up is built once. The `statistical` slice of GEN-VECTOR-DRAWS comes after KEYED-ID-NATIVE. |
| 9 | KEYED-ID-NATIVE | SSN, card number and the other keyed identifiers are in most masking configs. One Rust kernel serves the mask side and the generate side, so it follows the generation program's order in the roadmap. |
| 10 | 64 CLI-CLOUD | S3 and GCS are where production data sits. Three rows need it directly (87, FB-003, CLOUD-CHUNKED), and SRC-PREFIX needs it for cloud paths. |
| 11 | 85 F23 resume | A large run that fails on its last table costs hours today. Resume keeps the finished tables. |
| 12 | PIPE-PARAMS, then MASK-KEEP | Scheduled jobs need dated paths. Without parameters a user edits the YAML each night. It moved to 0.1.1 (decided 2026-12-11). MASK-KEEP (email domain, card BIN, IP prefix) is built on branches and also lands in 0.1.1 as one port lane. |
| 13 | CSV-SOURCE-ENCODING, SCAN-DELIMITER, CSV-TARGET-DIALECT | Three small rows. Real CSV files are often latin-1 or use semicolons, and today they fail on the first command. They are placed: see the [placement table](releases-1x/section-5.md#corrective-themes-placed-elsewhere). |
| 14 | SRC-PREFIX and FB-020 | A folder of part files is the normal form of a large table. FB-020 compares a source and its output, with a leak check. Both are wave 1 (decided 2026-12-11). Slot, order and prerequisites are in the [placement table](releases-1x/section-5.md#corrective-themes-placed-elsewhere). SRC-PREFIX is in [groups/connect.md](groups/connect.md); FB-020 is the row SRC-OUT-COMPARE in [groups/trust.md](groups/trust.md). |
| 15 | 36 L2-cli and 29 SCAN-MULTI S3-cli | These are the 0.1.1 scope-cut rows. They open the way to scan baselines and drift in 0.1.2. FB-024 (dry run and sample preview) is placed, see the [placement table](releases-1x/section-5.md#corrective-themes-placed-elsewhere). |

After these, wave 2 starts with the Section 2 rows in the roadmap order: 83 and 79b (keys), 72 (signed evidence), 90a (container image), then 64b (PostgreSQL source). FB-033 (subset from CSV) is placed, see the [placement table](releases-1x/section-5.md#corrective-themes-placed-elsewhere). The final benchmark sweep (step 6) comes at the end of Section 1, after the speed work in rows 3 to 9. The launch benchmark (step 3a) runs earlier.

High-importance items that stay later (decided 2026-12-11): X-16 (generate from a schema) and FB-027 (relationship discovery from values) are wave 3. X-02 (JSON and JSONL files) stays in 1.13. DELTA-RUNS is not scheduled; it waits until a customer asks.

## Top corrective themes, in order

Area names are the titles of the files in [corrective/](corrective/); the index is [corrective-backlog.md](corrective-backlog.md).

| Order | Theme (area) | Why | Do it before |
|---|---|---|---|
| 1 | Flaky tests and shared-runner effects (Tests, sentries and CI) | Pipeline speed comes before feature rows. Every row below pays for a flaky gate. | Everything |
| 2 | Route choice, hazard and evidence labels (Engine native and Rust routes) | This is TNR-PLAN with ROUTE-RULES: one route-rule table. The routing rows change route choice, so they should change one table, not many sites. | PER-COLUMN-ROUTING-S2, SEAM-REASONS, UNIFIED-MULTI-TABLE, FK-CHUNKED-HASH-CHILD, FK-CHUNKED-NATIVE, CHUNK-PARALLEL |
| 3 | Companion presence and silent fallback (Engine native and Rust routes), with DOCTOR-NATIVE (Release) | The companion is required, yet a broken one can fall back to Python with no notice and tests skip. Speed work cannot be trusted until a missing companion fails loudly. | 89, KEYED-ID-NATIVE, RUST-DATE-TEXT, PIP-NATIVE-EXTRA |
| 4 | Draw sites and determinism (Generation and fit), with GEN-BOUNDARY-CORPUS (Tests) | GEN-CROSS-ARCH is a wrong result on a common setup (Mac arm64 and Linux x86_64 give different data). The corpus shows which speed step changes the output, so that the changelog can name it. | Every GEN speed row |
| 5 | Delivery journal, publish and commit (File access, scratch and delivery) | One publish protocol for every sink. Cloud, resume and best-effort delivery each add a publish path; build them on one protocol. | 64, 85, 61b, CLOUD-CHUNKED, VAULT-STREAM, FB-004, 86 |
| 6 | Command surface and refusal consistency (CLI and .decoy language) | `validate` passes configs that `run` refuses, and error output differs by command. Users meet this on day one. | PIPE-PARAMS, 85, FB-024, FB-023 |
| 7 | Vault, tokenize and key handling (Engine masking, faker and keys) | A blocked run leaves token mappings in the vault. Two-phase vault writes fix that, and the large-run vault rows need the same staging. | VAULT-STREAM, TOKENIZE-CHUNKED, TOKENIZE-BATCH, TOKEN-VAULT-MAC, 79b, 83, CLIENT-KEYS |
| 8 | User names and paths in messages (Leak safety and error text) | This is the accidental-leak class that is in the 1.x threat model. Finish F31 on the remaining sites. | Any row that adds reason codes: 61b, 85, 81 |
| 9 | Post-scan gate modes and coverage (Init and scan) | The gate must act the same on every route, and a gate that cannot run must fail the run. | 32, DRIFT-LIGHT, 31, 80, FB-020 |
| 10 | Fit quality and snapshot shape (Generation and fit) | Fitted dates lose the month and weekday mix, and two inferences disagree. Both fixes change output, so they wait for BEHAVIOR-VERSION. | 24qb, COPULA, HC5-FIT-CLI, FB-016 |

Next in line: Rust crate hygiene before the new kernels of rows 6 and 7; the date theme before RUST-DATE-TEXT; Windows and odd filesystems inside row 89; generated capability and strategy pages (Docs and wording).

Themes to leave: the notes on old plans in every area, the platform themes until the platform restarts, and scanner findings that need hostile code to trigger.

## Items that look like 2.0

Nothing is scheduled for 2.0. These are the candidates.

Tagged 2.0 in the feature backlog:

- F20 config migration. A migrate command is needed only when a config schema version stops loading, and that is a break.
- WIDE-SIGNATURES. The gain is the removal of the wide engine keywords. Adding config objects beside them is 1.x but gives little.

1.x only if built as an opt-in or behind a version setting (from `2.0-holding.md`). If the opt-in form has too little value, each one is 2.0:

- F08, F11, F38, X-11, FB-025, FB-031, HC1-CORPORA, FB-012.
- Generation output changes: GEN-VECTOR-DRAWS (random draws), GEN-POOL-WIDEN, FB-019. They stay 1.x behind BEHAVIOR-VERSION.
- A Faker upgrade. It changes deterministic output unless FB-011 (Decoy's own pool snapshot) ships first.

Corrective items that are 2.0 or may be:

- PARQUET-FIXEDLIST-NULL. It was deferred to 2.0.
- The 36 entries tagged `[bucket: either: ...]`. Most are a new refusal or a changed reason string. Each stays 1.x only if it warns or adds a reason beside the old one.
- The freeze-surface audit notes (CLI area): dead environment variables, six output-flag spellings, the `--native` and `--no-native` pair, legacy wire codes. Removing any of them after 1.0 is 2.0.
- Exit codes 1 and 2 each carry two meanings (QA note M-2). Changing a meaning after 1.0 is 2.0, so the fix is made before the freeze (decided 2026-12-11, see below).
- Dropping Python 3.10 and 3.11. The floor moves to 3.12 before the freeze (decided 2026-12-11, see below).

## Decisions (decided 2026-12-11)

1. PIPE-PARAMS moves from 0.1.2 to 0.1.1 (decided 2026-12-11). CLIENT-KEYS and RUN-PARAMS stay in 0.1.2.
2. SRC-PREFIX and FB-020 get early slots, wave 1 (decided 2026-12-11). Both are placed (decision 7). FB-020 (compare source and output) is the new row SRC-OUT-COMPARE. FB-033 is wave 2. X-16 and FB-027 come later, wave 3.
3. MASK-KEEP moves from 1.9 to 0.1.1 (decided 2026-12-11). It is built, opt-in, and nothing blocks it. If 0.1.1 is too full, it drops to 0.1.2 as fill. X-02 stays in 1.13.
4. DELTA-RUNS stays unscheduled (decided 2026-12-11). It waits until a customer asks.
5. Pre-freeze breaks (decided 2026-12-11). Seven slices land before the 1.0 freeze, in this order: (1) PY-FLOOR compare, an output compare between the 3.10 and 3.12 stacks plus a 3.12 certified row; (2) PY-FLOOR raise, the Python minimum becomes 3.12; (3) an engine batch: legacy reason-code renames, rollout switches off the frozen `run_pipeline` signature, reserved `when:` names, one CSV line ending; (4) EXIT-CLEAN-A, the new exit-code table; (5) EXIT-CLEAN-B, flag refusals exit 2; (6) one `validate --json` shape; (7) a CLI flag batch: `--no-native` gets the internal tier, `--post-validate` and `--post-validate-enforce` become `--check-output` and `--check-output-enforce`, and the `cli-local-1` evidence tag takes the `name/vN` form. The other entries of the freeze-surface list (dead environment variables, never-raised error classes, output-flag spellings, legacy wire codes) are checked in the same work and change only if a slice above needs it.
6. Standing direction (decided 2026-12-11): make breaking changes as early as possible, so they land before the freeze and not in 2.0.
7. Backlog items get release slots (decided 2026-12-11). The features SCAN-DELIMITER, SRC-OUT-COMPARE, FB-051, CSV-SOURCE-ENCODING, CSV-TARGET-DIALECT, OPTIONAL-TABLES, FB-024, FB-023, FB-018, FB-007 and FB-033, and nine corrective themes, are placed. The one complete placement table is [placement table](releases-1x/section-5.md#corrective-themes-placed-elsewhere). X-16, FB-027 and DELTA-RUNS do not move. What has no slot after these moves is grouped in [releases-1x/section-5.md](releases-1x/section-5.md).

The roadmap carries these moves: PIPE-PARAMS and MASK-KEEP in [section-1.md](releases-1x/section-1.md), SRC-PREFIX in [section-1.md](releases-1x/section-1.md) (moved to 0.1.1, decided 2026-12-14), and the row SRC-OUT-COMPARE in [groups/trust.md](groups/trust.md).
