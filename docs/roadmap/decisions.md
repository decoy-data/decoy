# Decisions (dated)

Status: record

Part of the roadmap: [ROADMAP.md](../ROADMAP.md). Path shorthand (`E:`, `C:`, `P:`, vault) is defined there.

- **2026-12-31 (large tables).** Decided 2026-12-31: a standard job is not limited by the memory of the computer where Decoy can do it in chunks; a refusal is for special cases such as unique values. In 0.1.0: `sum`, `mean`, `min` and `max` need a declared type; linked tables run in chunks, first CSV to CSV; text, whole number and date columns run in chunks; a memory check runs before the run; `filter`, `derive`, `drop_column`, `limit` and setting bad rows aside run in chunks for one table. The rest is in 0.1.1 to 0.1.5. Rows: [run](groups/run.md), [generate](groups/generate.md).
- **2026-12-27 (licensor).** Decided 2026-12-27: the licensor of Decoy is the person Cameron Keeperman, not a company. The license files of the CLI, the engine and the native companion source carry this name. The contributor license agreement stays open (R1-c in [release-gates.md](release-gates.md)).
- **2026-12-27 (checks before a run, ZIP codes, number columns).** Decided 2026-12-27: PRE-RUN-CHECK moves from 0.1.1 to 0.1.0, and ZIP-STARTER and SCAN-SOURCE-TEXT join 0.1.0. `decoy init` writes `hash` for a column that is named like a key when the scan finds nothing sensitive in it, and it writes a note beside each column that no longer fits the old table. The `hipaa` template shows at most three ZIP digits.
- **2026-12-27 (first-time-user review).** Decided 2026-12-27: five rows join 0.1.0 (INIT-STARTERS, DATE-SHIFT-PERSON, UNMASK-ORIGIN, POST-SCAN-KEPT, CELL-ERROR-CODE) and two join 0.1.1 (PRE-RUN-CHECK, CELL-SCAN). Each fix starts with a test of what the user gets. From this day only security updates are in scope for the platform repository. It is not archived.
- **2026-12-26 (0.1.0 in the first quarter of 2027, no fixed day).** Decided 2026-12-26: 0.1.0 comes out in the first quarter of 2027. QA runs through the quarter, and the features and improvements of 0.1.1 and later are built at the same time. The release is for developers to use; the full product is built after it. There is no promise of byte-identical output between releases before 1.0, the version with full support, which has no date. This replaces the build and QA dates, and the rule that a 1.x speed change must keep the output bytes. One release stays deterministic.
- **2026-12-26 (first release is 0.1.0).** Decided 2026-12-26: the first public release is 0.1.0, with the scope that this roadmap calls 1.0. The planned releases 1.1 to 1.5 become 0.1.1 to 0.1.5. The number 1.0 comes when the product is stable. The engine phase `ga`, the corpus freeze and the frozen surfaces are not part of 0.1.0; they are [the 1.0 step](../release/gates.md#the-10-step). This replaces the answer of 2026-11-21 to REL-GATE Q3 and the launch version `1.0.0` of row 93. Names: [release names](../ROADMAP.md#release-names).
- **2026-12-25 (Platform V1 track).** Decided 2026-12-25: "let's build a roadmap for platform to bring us to V1. first is cleanup, then triage, then audit and reform roadmap. We want platform roadmap to use the same format as CLI/engine progress." The track is [platform-v1.md](platform-v1.md), in the row format of the group files. [platform-parked.md](platform-parked.md) keeps the rows written before the pause until triage re-checks them. Not decided here: whether the Platform V1 build waits for CLI V1 to ship (the 2026-11-05 rule); it is an open question in row PT-5.
- **2026-12-25 (ideas with no plan leave the roadmap).** Decided 2026-12-25: Later rows INIT-DDL, INIT-EXPLAIN and PATTERN-GEN move to the [feature backlog](feature-backlog.md). None had a plan or a release, and none is in 1.0. DELTA-RUNS stays a roadmap row, because the multi-client database refresh scenario needs it (decided 2026-12-09).
- **2026-12-24 (OUTPUT-CASE in 1.1).** Decided 2026-12-24: new Later row OUTPUT-CASE, a column option for the letter case of masked or generated text, is placed in 1.1. See the row in [groups/mask.md](groups/mask.md).
- **2026-12-22 (pip installs leave 1.3).** Decided 2026-12-22: PIP-NATIVE-EXTRA and the PYPI candidate leave the 1.3 schedule and wait for a customer request. Installs are the curl download from the website and the official container image (row 90a REL-IMAGE stays in 1.3). Rows 38, 42 and the support window stay in 1.3. A pip install without the Rust companion refuses to run (COMPANION-REQUIRED), and a second release channel costs signing, testing and support for little demand. Release tables: [releases-1x.md](releases-1x.md); rows: [release](groups/release.md).
- **2026-12-14 (SRC-PREFIX moves to 1.1).** Decided 2026-12-14: SRC-PREFIX, the multi-part Parquet reader that reads a folder or cloud prefix of part files as one table, moves from 1.2 to 1.1, beside PIPE-PARAMS. Warehouse exports to a bucket write many part files, so a warehouse round trip needs it early. PIPE-PARAMS and INIT-RULES stay in 1.1. The rest of WAREHOUSE.1 (DuckDB attach and the catalog browser) stays in 1.5. Release tables: [releases-1x.md](releases-1x.md); row: [connect](groups/connect.md).
- **2026-12-11 (backlog items get release slots).** Decided 2026-12-11: before Section 5 is planned, the backlog items that deserve an earlier place move into the 1.x releases. The features SCAN-DELIMITER, SRC-OUT-COMPARE, FB-051, CSV-SOURCE-ENCODING, CSV-TARGET-DIALECT, OPTIONAL-TABLES, FB-024, FB-023, FB-018, FB-007 and FB-033, and nine corrective themes, are placed. The one complete placement table is [placement table](releases-1x/section-5.md#corrective-themes-placed-elsewhere). X-16, FB-027 and DELTA-RUNS do not move (the earlier decision of this day stands). Section 5 holds what is left: 49 feature items in lanes and 10 corrective themes. Placement: [releases-1x/section-1.md](releases-1x/section-1.md), [section-2.md](releases-1x/section-2.md), [section-3.md](releases-1x/section-3.md) and [section-5.md](releases-1x/section-5.md).
- **2026-12-11 (Section 5, backlog releases).** Decided 2026-12-11: the 1.x schedule gets a fifth section for the two backlogs. Work both the feature backlog and the corrective backlog, slot each item where it makes sense, and group the items so that the work flows and can run in parallel. Section 4 is not changed. The plan is a planner's first pass: lanes by code area, ordered steps inside a lane, and release batches that take one step from several lanes. No Section 5 release is called. Detail: [releases-1x/section-5.md](releases-1x/section-5.md).
- **2026-12-11 (master development order).** The order of work (decided 2026-12-11): (1) finish V1; (2) QA; (3a) benchmark for the initial launch and update the website benchmark tables; (3b) documentation update; (4) V1 complete; (5) speed, efficiency and code health: router consolidation, each column on its own fastest strategy, single factories for cross-cutting concerns; (6) final benchmark after all speed work; (7) engine complete. Other 1.x feature rows and corrective rows that do not affect speed or efficiency come after step 7. The roadmap and both backlogs are planned from this order. No release row moves for it. The list is the Sequence section of [future-work.md](future-work.md).
- **2026-12-11 (pre-freeze breaking changes).** Decided 2026-12-11: seven slices land before the 1.0 freeze, and breaking changes land as early as possible. The slices, in order: PY-FLOOR compare (3.10 and 3.12 output compare plus a 3.12 certified row), PY-FLOOR raise (Python minimum 3.12), an engine batch (legacy reason-code renames, rollout switches off the frozen `run_pipeline` signature, reserved `when:` names, one CSV line ending), EXIT-CLEAN-A (the exit-code table), EXIT-CLEAN-B (flag refusals exit 2), one `validate --json` shape, and a CLI flag batch (`--no-native` internal tier, `--check-output` and `--check-output-enforce` replace the `--post-validate` flags, the `cli-local-1` evidence tag takes the `name/vN` form). The 1.3 certified-row item moves into PY-FLOOR. Detail: [future-work.md](future-work.md).
- **2026-12-11 (PIPE-PARAMS and MASK-KEEP move earlier).** Decided 2026-12-11: PIPE-PARAMS moves from 1.2 to 1.1. CLIENT-KEYS and RUN-PARAMS stay in 1.2 and build on it. MASK-KEEP.1 to .3 move from 1.9 to 1.1: they are built, opt-in, and no other release blocks them. If 1.1 does not fit, MASK-KEEP drops to 1.2 as fill. X-02 JSON and JSONL stays in 1.13. DELTA-RUNS stays unscheduled until a customer asks. Release tables: [releases-1x.md](releases-1x.md); rows: [config](groups/config.md), [mask](groups/mask.md).
- **2026-12-10 (RUST-DATE-TEXT declares its limits).** Decided: Rust date parsing works from a declared list of supported pattern codes instead of accepting every layout. A declared layout outside the list is refused at `decoy check`, with a coded reason that names the code. Date strategies require a declared layout behind BEHAVIOR-VERSION, and `decoy init` writes the detected layout. Row text in [mask](groups/mask.md).
- **2026-12-10 (1.x in four sections).** Decided: the releases after 1.0 are cut into four sections, in this order. (1) Fast and solid, 1.0.x to 1.1: Windows 1.0.1, the 1.0.x patches, the small TNR rows as fill, the routing and native-speed program, and 1.1 run in production pipelines. The speed program is the engine routing 1.x plan and the generate speed catalog (planned). The goal: every mask strategy and every generate provider native or fast on every route, tracked as one strategy-by-route table each. One benchmark sweep comes at the end of the section, after all speed and efficiency work, so CHUNK-PARALLEL moves from 1.3 and RUST-DATE-TEXT from the old 1.2 into the speed program. WHOLE-COLUMN-PREPASS keeps its 1.0.x slot (decided 2026-11-23). (2) Enterprise ready, about 1.2 to 1.5, from the enterprise readiness record (findings E1 to E8, pending merge): secrets and keys (row 83, CLIENT-KEYS, TOKEN-VAULT-MAC, a crypto inventory); proof (row 72, DRIFT-LIGHT); scale (VAULT-STREAM, TOKENIZE-CHUNKED, CLOUD-CHUNKED); database and warehouse sources, read only (64b, DB-NEXT, SNOWFLAKE); Azure Blob storage as a source and target; the install methods of 1.3; and the policy items of E6 to E8 (a support window for the previous minor, a certified row on a supported Python, digest pins for custom providers, and the minor where the connector SDK leaves experimental, still to decide). Windows signing stays as decided on 2026-12-04, and the row 90a image check is an open question, not a change. (3) Breadth, about 1.6 to 1.10 (the schedule runs it to 1.13): generate completeness, joint-distribution synthesis, more file formats, quality contracts and privacy risk, scan baselines, nested data. (4) Later: database write-back (row 86 F01 and application-ready databases) after Section 3, because reading comes first and database writes wait for a while; the platform restart; 2.0. The TNR placement of the same day (CLI #583) stands: TNR rows are fill and the structure grading row comes last. The TNR-DESCRIPTORS and TNR-REDACT-CATALOG deadlines follow the identifiers and masking themes, so they are now 1.6 and 1.9; this supersedes the 1.2 and 1.7 of that entry. Row 83 moves from 1.7 to Section 2; this supersedes the 2026-12-04 call that kept it in 1.7. These are sections and their order. Under the pre-release rule no product decision is locked until the release is called, so minor numbers inside a section may still shift. Placement and every row move: [releases-1x.md](releases-1x.md#release-schedule).
- **2026-12-10 (RUN-STREAM closed).** Decided: row 63a RUN-STREAM closes. The M1 records cover streaming on the Mac and the Linux test machine, the 10M end-to-end run, the Linux test machine FK sweep and the Mac native comparison (Parquet 3.5 to 7.4 times faster with native, CSV about 1.9 times). Linux native and 100M rows were outside the M1 requirement.
- **2026-12-10 (where the TNR rows go in 1.x).** Decided: the engine audit rows are spread over 1.x, not done as one push before the structure review. TNR-PLAN joins ROUTE-RULES as one routing program early in 1.x, with the two route-function splits of TNR-LIFECYCLE. TNR-ROUTES lands after that program, between two minors. TNR-DESCRIPTORS and TNR-REDACT-CATALOG land before or inside 1.2 and 1.7. TNR-TEST-SIZE, TNR-REL-FALLBACK and TNR-API-MANIFEST are fill in 1.0.x patches. The CLI pass of STRUCTURE-REVIEW stays last and grades what is left. Reason: the routing rows build on TNR-PLAN, and one large refactor batch at the end would conflict with every open branch. Placement: [post-1.0-plan.md](post-1.0-plan.md).
- **2026-12-09 (CLI feature-gap rows).** Decided: INIT-FK-KEYS is 1.0 (silent join break on the documented init path); DOCTOR-NATIVE stays 1.x; the other five feature-gap rows are 1.x. INIT-FK-KEYS moves to the 1.0 table of [config](groups/config.md). RUN-PARAMS and PIPE-PARAMS are built as one `params` mechanism.
- **2026-12-09 (the seed and the mask key, V1).** Decided: a masking user should not have to choose both a seed and a mask key, and masked values should stay the same by default; this must be addressed in V1. New 1.0 row KEY-ONE ([mask](groups/mask.md)): the seed becomes optional and masking `faker` is keyed by value by default, before the freeze, because a changed default after 1.0 is a 2.0 break. The four scope questions were reviewed and answered the same day: with no mask secret a value-keyed `faker` refuses (no seed fallback); `categorical` keeps its position default; the remaining random draws stay on the seed (P3 closed); the field keeps the name `deterministic`. Reasons: a keyed `faker` with no mask secret refuses because the seed sits in the config and is not a key. `categorical` keeps its by-position default because it stands in for a distribution: keyed by value, the output mix follows how often each source value repeats, not the configured weights. The field keeps the name `deterministic` because a rename touches several hundred files for no change in behavior; a clearer spelling can be added beside it in 1.x.
- **2026-12-09 (rows for the multi-client database refresh scenario).** Decided: every feature the scenario uses must have a 1.x row. The scenario: a large database exported to S3 as one prefix per client with the same table structure, masked by one reviewed pipeline, with a full first run and later updates. Seven Later rows are new: PIPE-PARAMS and OPTIONAL-TABLES ([config](groups/config.md)), CLIENT-KEYS ([mask](groups/mask.md)), SRC-PREFIX and CLOUD-CHUNKED ([connect](groups/connect.md)), DRIFT-LIGHT ([scan](groups/scan.md)) and DELTA-RUNS ([run](groups/run.md)). None has a plan or a release yet; the pool table of [releases-1x.md](releases-1x.md) lists them with the existing rows the scenario uses. The release order is unchanged.
- **2026-12-04 (Windows to 1.0.1, no code signing, one row to V2).** Windows support moves from 1.0 to the 1.0.1 patch: rows 89 WIN-FEAS and 6 WIN-RUNNER leave the 1.0 table and sit in a 1.0.1 section of [groups/release.md](groups/release.md). 1.0 ships for Linux and macOS. Row 89 loses code signing from its scope: the CLI is a free tool, so it gets no Windows code-signing certificate (this closes the open question of 2026-11-21). PARQUET-FIXEDLIST-NULL moves from the 1.x candidates to 2.0 ([2.0-holding.md](2.0-holding.md)).
- **2026-11-24 (health review, go with recommended).** New 1.0 rows: F31-AUDIT (health: audit every outbound text path for data values, then one checked safe-output boundary and a planted-secret test), POSTMASK-FAIL-CLOSED (trust: G8, a failed post-mask identity comparison is an error finding) and RATCHET-GROWTH (health: ratchet lists grow only with a maintainer sign-off, plus an integrity check; was row 9). New 1.x row TOKEN-VAULT-MAC (mask: G9, keyed MAC and optional encryption for the CLI token vault; V1 ships it as a known limitation). Row 58 F25 acceptance now names G6 and G7; its state is unchanged. G11 is verified fixed.
- **2026-11-24 (ratchet sign-off).** Decided 2026-11-24: a ratchet list grows only through a dated decision row in `scripts/dev/sentry_registry.toml`, and the checker prints every new row for the gate reviewer. Signed approvals checked from a main checkout are 1.x. Known limits: a decision row is plain text that anyone with write access can add; a sentry can be weakened inside its test body without touching a baseline; a limit constant that is not in `sentry-limits` is not seen; a branch can edit `gates.sh`, a workflow or the checker that starts the base run; runtime single assignment of ratchet constants is not checked.
- **2026-11-22 (1.x program).** The labels "V1+" and "V2" are retired. All work built or planned on a branch under them is 1.x: renamed, sorted into categories, slotted into 1.x releases and planned in [releases-1x.md](releases-1x.md), so none of it is lost. Nothing in it lands before the 1.0.0 release. "2.0" is kept only for a change that breaks the contract.
- **2026-11-22 (V2-to-V1 cut and 1.x reorder).** On the evaluation in vault `V2-TO-V1-EVALUATION-2026-11-22.md`: (1) New 1.0 rows NESTED-FREEZE (connect: a closed RFC 9535 subset for the nested `target` path, checked at compile, and a coded refusal for a native struct, list or map column with no rule) and FIT-CODES-TEXT (generate: `decoy fit` keeps zero-padded codes as text). NESTED-NATIVE stays 1.x. (2) The standby items go to 1.x: fitted date shape (M3) and one fidelity column-kind inference (M5) in 1.2, opt-in through one behavior-version key in 1.1. Two tables written to one target is a 1.1 warning, pending a check that moves it to 1.0 if main loses data. (3) 1.x reorder: 64b to 1.1; one more database (MySQL or SQL Server) and Snowflake in 1.5; the copula from 1.10 to 1.6; the other themes keep their order (policy 1.7, scan 1.8, quality and anonymity 1.9, evidence 1.10, nested data and F01 1.11). Detail in [releases-1x.md](releases-1x.md).
- **2026-11-22 (1.x program review, go with recommended).** (1) `risk-utility-report/v1` is frozen only in the release that ships ANON.9; ANON.6 lands dark without the freeze edits. (2) The copula DP route is chosen at the COPULA.5 plan, after a survey. (3) INTL-IDS.3 lands before the 1.0 freeze with FAKER-MIGRATE, a named exception to the land rule. (4) Q15: F01 bounds a statement with a watchdog session (`pg_cancel_backend`) plus `statement_timeout`, `lock_timeout` and `PGCONNECT_TIMEOUT`; #667 merges as a record with cell e marked expected-fail; row 86 is 1.x (1.9). (5) The standalone copula model is kept; `distribution-snapshot/v1` does not change, so COPULA.4 is not needed. (6) Library-only items may land dark after 1.0.0, marked private or experimental. New rule: a common use case does not wait for 2.0 when it could ship in V1; the evaluation is vault `V2-TO-V1-EVALUATION-2026-11-22.md`. Detail in [releases-1x.md](releases-1x.md).
- **2026-11-22 (1.0 scope cut).** Moved from 1.0 to 1.x: row 36 L2-cli (1.1, library), row 29 SCAN-MULTI S3-cli `--emit-config` and `--compare` (1.1, scan; row 27 S1c-cli stays in 1.0), row 32c SCAN-ML-MD as an opt-in larger model with the small model kept as the default (1.1, scan). Row 79 F09 is split: the authenticated, versioned vault header and tamper refusal stay in 1.0 (CLI #390 on engine 0.28.3); rotation and remap are row 79b (1.2). Row 58 F25 is split: protected scratch and orphan recovery stay in 1.0; quotas are row 58b (1.3), opt-in only. PROMO-VIDEO leaves the CLI roadmap for the website roadmap. Second set, same day: row 24q E1b (the normal, lognormal, exponential, poisson, beta and zipf families) is row 24qb (1.2); constant, uniform, `output_type`, lookup and `if()` stay V1. DELIV C3 (`delivery: best_effort` and exit 6) is row 61b (1.3); strict delivery stays V1, a new 1.0 slice refuses `best_effort` at validate with a coded error in the engine and the `.decoy` grammar, exit 6 stays reserved in the freeze, and C2b no longer waits on C3. QA moves the matching checks to 1.x. Third set, same day: row 74 F26 keeps only the E3 arena sweep (the F25 orphan recovery), which takes over E2b's shared apply arm; the `decoy cleanup` command (C1a, C1b) and publication-stage reclaim are row 74b (1.3). DECOY-LANG S7, the compiled-YAML sidecar and its two manifest fields, is row LANG-SIDECAR (1.1). DECOY-LANG S5 `decoy fmt` stays V1, so users can format files to one standard layout. 1.0 is now 61 rows.
- **2026-11-21 (Windows QA).** Windows stays in 1.0 (the 2026-11-18 call) and is built last, after the V1 build. QA covers the Windows build as well as Linux and macOS: the Windows install, upgrade, rollback and demo run are QA items before release. Install stays a one-line script (`install.ps1`), with no `.exe` or setup wizard in 1.0. A Windows code-signing certificate is an open question.
- **2026-11-21 (REL-GATE Q3, go with recommended).** (a): the engine flips `RELEASE_PHASE` to `"ga"` in the D-4 launch engine release, so the 1.0.0 CLI ships on a binding compatibility contract. RG-GA and RG-GA-C are built before the freeze.
- **2026-11-21 (work found off the roadmap, go with recommended).** COLUMN-SHAPE-RULE (decision of the same day; `bucket_perturb` format detection is a freeze item) becomes a 1.0 row in the mask group. PRE-SCAN-RUN stays the 1.0 row added by CLI #368. F07 82-E3b (engine #684) is a new feature on row 82, which the 2026-11-18 scope triage moved to 1.1, so it is held as a draft until 1.1 and no further F07 slices are built before 1.0.
- **2026-11-21 (language write-up findings).** Cloud bucket delivery stays out of 1.0 (row 64 CLI-CLOUD). Go with recommended on the rest: `decoy run` running the `pre_scan` block becomes 1.0 row PRE-SCAN-RUN; the missing line number on `.decoy` schema errors goes into DECOY-LANG; the guide `date_shift` examples are checked inside DATE-SHIFT-FORMAT.
- **2026-11-21 (engine data-flow gaps).** Go with recommended on the twelve gaps in vault `30_Resources/Decoy-Engine-Data-Flow-Gaps.md`. Gap 2 (no row-count check after a mask handler on the pandas paths) becomes 1.0 row HANDLER-ROW-COUNT. Gap 1 (config read after compile) and gaps 4, 5, 6 and 8 (mutation and golden-test depth) are v1+ candidates in the run group. Gap 9 (the `Plan` docstring seed history) and the gap 7 contract sentence on `vault-key` are doc fixes carried by the HANDLER-ROW-COUNT slice. Gaps 3, 7, 10, 11 and 12 are not gaps.
- **2026-11-19 (init wizard stops).** The `decoy init` guided wizard (row 32b) is not developed further. Finish
  what is open (engine #653 E1 and #654 E2) and stop; that is the 1.0 scope for this surface. If the surface
  is incomplete as it stands, 1.0 reduces it to simple table structures only. A different
  way to author pipelines. E1 and E2 ship in the experimental tier, since no 1.0 command calls them. The rest of
  `C:plan/init-wizard-v1-rest` is stopped.
- **2026-11-19 (Decoy language).** The Decoy language (`.decoy` files) is a 1.0 focus: it is the
  native way to define a pipeline, ahead of the wizard plus hand-edited YAML. YAML stays supported.
  `decoy validate`, `decoy run` and the other pipeline commands read `.decoy` directly in 1.0. An
  inferred line from `decoy init` carries a `?` review marker and `decoy run` refuses until it is
  cleared. The `lark` dependency and the lock regeneration it needs are approved. Row DECOY-LANG;
  plan `docs/plans/2026-11-19-decoy-language-completion.md` (decisions E1, E3, E4, E5).
- **2026-11-19 (Decoy language commands, O1 to O5).** The format command is `decoy fmt`. A run
  record keeps the compiled YAML next to the `.decoy` file's hash. A folder with both
  `pipeline.yaml` and `pipeline.decoy` is refused. `decoy init` writes `.decoy` by default at 1.0,
  with `--yaml` for the old output, after the loader and the run commands read `.decoy`; this is
  an output-format change only, so the wizard freeze otherwise holds. The subset guard gets one
  narrow exemption: `lang/_subset.py` may build the `subset` block (stores and dict displays);
  pop, delete and filtering stay banned everywhere. Plan
  `docs/plans/2026-11-19-decoy-language-commands.md`.
- **2026-11-19 (physical seam and Faker).**
  - Physical seam: option C. The physical-plan compiler stays and becomes a "what would run and why"
    explainer for every route; execution stays in today's routes. The shadow-only execution branches
    and audit C4 and C5 may be deleted. Work: SEAM-REASONS, then SEAM-EXPLAIN (run group, 1.x).
    The 2026-11-19 physical-seam handoff is not in this repository.
  - FAKER-REPRO questions: recommended on Q1 and Q3 to Q6. Q2: no upstream Faker pull requests.
  - Engine speed and route record (engine #715): recommended on Q1 to Q6. M1 blocks 1.0 (parts (a)
    and (c); part (b) only if small). F1, F3, F4 and M3 are V1. C1 and C4 are V1 if a slot is free,
    else 1.0.x. F2 is held to 2.0. `date_shift` requires `date_format`. GEN providers, types and
    catalog are V1. pip installs get a warning in V1 and a `native` extra in 1.x. Work with no row
    became named slots (1.0.x, 1.1, 1.2, 1.3); scheduled work stays where it is. Every 1.x speed
    release keeps output byte-identical.
- **2026-11-18 (decisions on the bucket list).**
  - Opt-in defaults: F11 output ordering, F38 dataset metadata and F08 free-text identity binding stay
    opt-in for 1.0 (option A). The docs tell users to turn F08 on for free-text columns.
  - Upgrade key: 1.0 ships a backup release key and a coded refusal of an unknown version-document
    format (option B). Row UPGRADE-KEY. Creating the backup key and keeping it offline is a manual task.
  - The 2.0 holding list was checked item by item: none of the ten needs 2.0. Generation, detection
    and profiling changes ship in 1.x behind a version setting that new configs get and old configs
    do not. The URL scheme check moves to 1.0 (FREEZE-SURFACE).
  - Source metadata reaches masked output on the out-of-core route. This is a leak and blocks 1.0:
    row OUTPUT-METADATA-LEAK.
  - Chunked and whole-file profiles do not disagree (no route merges chunks), but sampled numbers are
    shown as if whole-file and can wrongly flag a key column. Fixed before the freeze: row
    PROFILE-SAMPLE-LABELS.
- **2026-11-18 (release buckets and freeze work).** Anything that does not break the contract is v1+;
  anything that breaks it is v2 (`roadmap/2.0-holding.md`). Work that would be a breaking change after
  1.0 is done in v1: rows FREEZE-SURFACE, FREEZE-OUTPUT and FAKER-MIGRATE. Faker moves to 40.31 before
  the freeze, not after R1. The unreferenced platform reason codes (audit B9) stay in the registry as
  the platform wire contract, with the platform consumer recorded beside each (row 24zj). Default-on
  choices (F11, F38, F08) stay opt-in.
- **2026-11-18 (Windows is 1.0).** WIN-FEAS (row 89) and WIN-RUNNER (row 6) are back in 1.0: it must be
  possible to download the CLI and demo it on a Windows machine. This reverses the same day's move
  of Windows to 1.x.
- **2026-11-18 (experimental tier).** 1.0 labels two surfaces experimental, so they may change in a 1.x
  minor: the Python API (`decoy.mask`, `decoy.scan`) and custom providers with the connector SDK. The
  `decoy library` commands are decided at the release gate. Row EXPERIMENTAL-TIER.
- **2026-11-18 (1.0 scope cut and roadmap split).** 1.0 is the rows in the 1.0 tables of the group
  files (`roadmap/groups/`), not the whole track; this replaces the 2026-11-05 "CLI 1.0 scope" entry
  below. A row blocks 1.0 only on freeze, safety or broken-today; additive rows are Later (1.x) and
  internal cleanup is Maintenance. INIT-WIZARD stays in 1.0: a user cannot be asked to hand build
  complex YAML on a new product they do not yet trust. CLI-CLOUD, CLI-DB-SRC, F01, the additive GEN
  rows and Windows move to 1.x. New work enters through `roadmap/inbox.md`. The row-by-row triage record is behind the history tag.
- **2026-11-05 (this move).** CLI V1 complete, then platform; the roadmap moves to the CLI repo and
  the platform links to it. Develop correctly: central registries for cross-cutting concerns and
  correctly sized files and directories (ROADMAP section 4). Registry slices may build in parallel with
  REG-RENUMBER renumbering at merge. Engine releases every 2 to 3 days with a cumulative CLI repin.
  A Windows self-hosted runner on GCP is approved spend. Platform: Group 1 merges, the rest is
  parked.
- **2026-11-05 (X0a-h off the V1 path).** Platform H1, H2, H4 and H6 stay parked, and the engine
  and CLI ports (E1, E2, C1, C2) leave the CLI V1 path. Meanwhile the orchestrator flags any ratchet
  baseline growth by hand at each gate. Re-entry trigger: a hidden exception slips past review, or the
  platform restarts.
- **2026-11-05 (CLI 1.0 scope).** CLI 1.0 is everything on the CLI V1 track; no early 1.0 cut with
  later phases as 1.x.
- **2026-11-05 (detector role floor).** Developers can manage detector settings (custom detectors
  and overrides). The code already gates those routes at `developer`
  (`P:api/storm/detectors_router.py`, `storm.override`, `min_role="developer"`) and does not change.
  This supersedes the 2026-11-03 "STORM detector mutations stay admin-only" wording; docs that said
  admin-only are corrected. New V2 row: detection settings profiles ([post-1.0-plan.md](post-1.0-plan.md)).
- **2026-11-05 late night (OQ-1 to OQ-4).** OQ-1 = A1: X0a-h H1, H2, H4 are shared gate tooling on
  the finish-out list (now parked; see the X0a-h entry above). OQ-2 = B1: re-cut the STORM CLI half; CLI V1 ships the
  new names. OQ-3 = C1: SUB-STOP 1.6.0, STORM E1 1.7.0, then build order. OQ-4: Windows "would be
  ideal if possible" (WIN-FEAS). SAMPLE confirmed CLI V1. The starter YAML defaults columns with no PII
  to `redact`. LIB rows added before SCAN-MULTI; SCAN-MULTI S1d becomes LIB L2.
- **2026-11-05 night (scan and checks model).** Two kinds of integrity run through both scans: data
  integrity and distribution integrity ("2 different things but both incorporated in pre/post
  scans"). Standard: strict delivery; post-scan integrity on every route; output PK and FK checks
  when keys are declared; every validate check before a run. Opt-in: drift, distribution integrity,
  user rules and contracts (F35, F36), NER. Explicit config (CONFIG-EXPLICIT). `decoy scan` stores a
  versioned snapshot in a local library, referenced by the YAML and hashed into evidence.
- **2026-11-05 (CLI V1 scope).** SCAN-MULTI is CLI V1: "a decoy scan should be able to scan multiple
  files at once in order to build the single YAML for the pipeline." FK discovery parked for V2:
  "users can set up their own FKs, but we do want multi-file discovery at once. 1 scan for 1 pipeline
  build, on however many tables the user selects". CLI-CLOUD assumed CLI V1.
- **2026-11-05 (release order).** CLI V1 first, platform after (quotes in section 1). Supersedes the
  2026-10-22 "CLI-LAUNCH after V1" order and the 2026-11-04 sequence. UX map round 2: Q22 strict
  delivery and Q24 sample block CLI V1 for their CLI halves; OUT-PATH (Q23) is a platform row.
- **2026-11-05 (UX map section 8 adopted).** "Section 8, proposed roadmap changes, let's update our
  roadmap now." Workflows retired (X10b becomes WF-R). Stage then deliver, strict and best-effort.
  Sample output through the subset. "Studio" is the platform web UI, a prototype owned by a separate
  frontend developer. The CLI does not self-orchestrate; the platform applies per-job policy (form
  pending Q21).
- **2026-11-04.** Phase 0.5 cross-cutting foundations before the STORM wave; R1-c to the pre-release
  list; H-1 Wave B completes before Phase 1, after the STORM rename; GEN-API real-host rows after the
  STORM wave; reviews stay org-wide; the self-hosted CI runner may use the Mac; no OpenRouter gates.
- **2026-11-03.** B-5 job vault write: option A (#152's path-based persist kept behind a platform
  output handle); the `bounded_child.py` annotation not approved. Registry chain order F34 E0 1.3.0,
  F06 1.4.0, F31 E0c 1.5.0, then STORM E1, F35 E1a, F32 E1b, F36 slice 4. Merge B-5 without polish.
  V2 audit after V1 from the V2 log. Phases 1 to 3 are hardening. F06 after B-6 lifted. Role floors:
  users are developers; everyone except a viewer builds and runs pipelines including formulas. (The
  2026-11-03 "STORM detector mutations stay admin-only" wording is superseded by the 2026-11-05
  detector role floor.) Docs audit applied (platform #161, #162). The Apple test machine is a test
  node; stacked PRs get one full suite on the stack top.
- **2026-11-02 night.** STORM Q8 refuse `variable.unknown_scope`; Q9 (a) keep the W0 forward shims;
  Q11 version A (E1 rides R-c). B-5 161 DEFER rows approved. F33 Q16 False; E1b waiver. F36-P planning
  after Phase 0. F32 re-cut accepted. Engine release order: F34 first. F31 CUT the alias, legend and
  run-UUID stack.
- **2026-11-02.** F31 O1 to O3 (see [row-detail.md](row-detail.md), F31). Stale STORM rename branches re-cut from main. B-6
  existing-vault compatibility is a hard cut; the CLI refuses to overwrite an existing vault. The
  dormant scheduler code is to be finished and activated, never deleted (still dormant). DuckDB opportunities added to V2.
- **2026-10-31.** Pre-release, no backwards compatibility; no migration for seed-keyed vaults; two
  engine releases (R-a, R-b); R1-c key generated offline by hand; SBOM tool CycloneDX; CLI
  enterprise-hardening work (`11edd7bd`) parked.
- **2026-10-30.** V1 threat model: self-hosted, single org, engine process trusted; in scope are
  accidental leaks of values or paths into exceptions, logs, reprs, results and reports; hostile
  in-process hardening is V2. Slice 0 before F31. F25 before F22. F13 preflight stays in Phase 1.
  Secret retention in `KeyboardInterrupt(secret)` args is a V2 note.
- **2026-10-29.** STORM concept reframe. GEN-API 1f ships default OFF with per-deployment opt-in.

Full text of the 2026-10-30 to 2026-11-03 decisions: `OWNER-DECISIONS-2026-10-30.md` in the vault
handoffs folder (mirrored on platform `handoffs/queue`).
