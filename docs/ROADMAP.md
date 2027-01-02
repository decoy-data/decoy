# Decoy Roadmap: CLI V1 first, then Platform V1

Status: plan

This is the one Decoy roadmap for all four repos (engine, CLI, platform, web). It is an index: it
says what the goal is, what is in each release and where each item lives. Status detail lives in the
group files. History lives in the shipped log ([`RECENTLY-SHIPPED.md`](RECENTLY-SHIPPED.md)) and in
git. The roadmap as it stood before the 2026-11-18 split, with its history notes, is kept whole behind the history tag
([history.md](history.md)).

Path shorthand: `E:` is the engine repo (`decoy-data/decoy-engine`), `C:` is this repo
(`decoy-data/decoy`), `P:` is the platform repo (`decoy-data/decoy-platform`). "Vault" is
`~/obsidian-vault/10_Projects/decoy/`.

---

## 1. Goal

**CLI V1** is the engine plus the CLI: a finished, downloadable Decoy application from the website,
fit for production pipelines on Linux and macOS. Windows is not in 0.1.0 (decided 2026-12-04): it follows in a later 0.1.x release,
when the CLI must download, install and run the demo on a Windows machine; WIN-FEAS reports any blocker.
There is no Windows code signing. The goal as decided:
"CLI V1 is going to be a finished, working Decoy application available for download on the website
and use in production pipelines." On Windows (2026-11-18): "would be ideal if possible."

**Platform V1** comes after. It is the paid self-hosted product. Its track to V1 is
[roadmap/platform-v1.md](roadmap/platform-v1.md): cleanup, then triage, then audit, then a reformed
roadmap (decided 2026-12-25). The rows written before the pause are in
[roadmap/platform-parked.md](roadmap/platform-parked.md) until triage has re-checked them. Decided: "Platform is paid, so we don't need to release that at the same time as Decoy
CLI."

**0.1.0 scope is cut** (2026-11-18). 0.1.0 is the rows in the 0.1.0 tables of the group files below and nothing else. This replaces the 2026-11-05 rule that every track row ships in 0.1.0. The additive rows move to 1.x.

**Schedule (decided 2026-12-26).** 0.1.0 comes out in the first quarter of 2027. There is no fixed day. QA and bug fixes run through that quarter, and work on 0.1.1 and later runs at the same time. The rows of 0.1.0 and the fixes that block it come first. 0.1.0 is for developers to use, and the full product is built in the releases after it. Until 1.0 there is no promise that two releases write the same bytes for the same job: see [the versioning policy](release/versioning.md#before-10). 1.0 is the first version with full support, and it has no date.

**QA triage (decided 2026-11-21).** Each QA finding gets a severity when it comes in: either it blocks 0.1.0, or it becomes a 1.x row. Format, code-correctness and architecture findings are fixed first, before new features in the same area. The known architecture findings are row ENGINE-ARCH ([health](roadmap/groups/health.md)).

In the release gates ([roadmap/release-gates.md](roadmap/release-gates.md)), R1 is CLI V1 and R2 is Platform V1.

### Release names

The first public release is 0.1.0 (decided 2026-12-26). The planned releases after it are 0.1.1 to 0.1.5.
The product gets the number 1.0 when it is stable. Until then a 0.1.x release may make a breaking change,
and the changelog names it ([versioning policy](release/versioning.md)). The freeze of the public surfaces
and general availability of the engine are [the 1.0 step](release/gates.md#the-10-step).

"1.x" stays the name of the program that follows 0.1.0. Themes 1.6 to 1.13, a fix release and Windows
have no release number yet. Each takes the next free number when it is scheduled.

Older pages keep the old numbers: records, the shipped log, archives, dated decisions, old changelog
entries and closed plans. Read them as follows:

| In an older page | Release |
|---|---|
| 1.0 or 1.0.0 | 0.1.0 |
| 1.1 to 1.5 | 0.1.1 to 0.1.5 |
| 1.0.x and 1.0.1 (Windows) | No number yet |

## 2. The one pipeline

The CLI and the platform build the same pipeline configuration and run the same engine. In order, a
pipeline holds:

1. **Source**: files, databases, cloud paths.
2. **Subset** (optional), keeping related rows consistent.
3. **Pre-scan**: opt-in, available by default; profiles and detects sensitive data, with ML or
   without.
4. **Mask and generate**, per table.
5. **Post-scan**: the output is safe and faithful (leaks, fidelity). Integrity checks are standard.
6. **Delivery**: stage, then write the finished dataset to its targets.

The tokenization vault and CI use are part of the baseline on both products. Workflows are retired:
the pipeline is the only job unit. The CLI is single-user and does not self-orchestrate; it returns
exit codes and a result document. The platform adds teams, orchestration and records.

Full text: [`P:docs/product/v1-pipeline-baseline.md`](https://github.com/decoy-data/decoy-platform/blob/main/docs/product/v1-pipeline-baseline.md).
It stays in the platform repo next to the journeys, the capabilities page and the V1 UX map that
link to it. The V1 UX map is `P:docs/product/v1-ux-map.md` (branch `docs/v1-ux-map`, in its own
review); its section 8 is the source of the UX map rows below.

**Engine contracts stay platform-ready.** The platform will later compile the same YAML. A contract
(a config key such as `delivery:`, a reason code, the result document, the publication record) is
built once in the engine and the CLI consumes it. No CLI-only fork of an engine contract.

## 3. How to use this roadmap

The reasons are in the 2026-11-18 roadmap strategy handoff, which is not in this repository.
The day-to-day steps follow.

1. **New work enters through the inbox.** A finding, review note, QA result or idea is one line in
   [roadmap/inbox.md](roadmap/inbox.md). It is not a row until triage places it.
2. **A row blocks 0.1.0 only on one of three tests.** Freeze: it changes a public name, default, output,
   exit code, reason or stored format, or adds a refusal of something that works today. Safety: a
   leak, a wrong result reported as success, or a known advisory. Broken today: a shipped command
   fails or misleads on the documented path. Anything else is Later or Maintenance.
3. **Every row has one home.** Its group file, in one of three tables: 0.1.0, Later, Maintenance. This
   index lists row names only.
4. **State is short.** One state word (NOT STARTED, PLANNED, BUILDING, IN REVIEW, PARTLY MERGED), then
   what is left. Pull request numbers, hashes and dates of merged slices go to the shipped log, not
   the row. Rows carried from the old track are trimmed to this shape when they are next touched.
5. **A finished row leaves.** When its last slice merges, add it to the shipped log and delete the
   row in the same change.
6. **Three release buckets** (decided 2026-11-18). 0.1.0 is the 0.1.0 tables. Anything that does not break
   the contract is 1.x, planned as themed minors (one headline group from Later plus what fits a fixed
   time budget). Anything that breaks the contract is 2.0 and waits in
   [roadmap/2.0-holding.md](roadmap/2.0-holding.md). The contract binds from the stable 1.0: before it, a
   0.1.x release may make a break that the changelog names. The contract and the tests that decide are in
   [roadmap/post-1.0-plan.md](roadmap/post-1.0-plan.md). The labels "v1+" and "V2" are retired (decided
   2026-11-22): built or planned branch work under them is 1.x, and
   [roadmap/releases-1x.md](roadmap/releases-1x.md) gives each item its 1.x id, category and release.
7. **Process rules are not here.** The dev loop, the choke-point rules and the sequencing rules are in
   [roadmap/working-rules.md](roadmap/working-rules.md).

## 4. Scope by feature group

79 rows block 0.1.0 (5 are open), 132 are Later and 15 are Maintenance (2027-01-02: 0.1.0 row MEMORY-CHECK closed, so 6 became 5; 2027-01-01: 0.1.0 row TABLE-OPS-CHUNKED closed, so 7 became 6; 2027-01-01: 0.1.0 row SUM-TYPE closed, so 8 became 7; setting bad rows aside in chunks moved out of TABLE-OPS-CHUNKED into the new Later row QUARANTINE-CHUNKED, so 131 became 132; 2026-12-31: 0.1.0 row TYPED-CHUNKED closed, so 9 became 8; 2026-12-31: five 0.1.0 rows for the memory work were added (SUM-TYPE, LINKED-CHUNKED, TYPED-CHUNKED, MEMORY-CHECK, TABLE-OPS-CHUNKED), so 4 became 9, and five Later rows (DECIMAL-CHUNKED, CALC-CHUNKED, CHECKS-CHUNKED, SORT-DEDUPE-DISK, GEN-CHUNKED), so 126 became 131; 2026-12-30: 0.1.0 row INIT-STARTERS closed, so 5 became 4; 2026-12-29: 0.1.0 row DATE-SHIFT-PERSON closed, so 6 became 5; 2026-12-29: 0.1.0 rows SYNTHEA-PRODSIM, SCAN-SOURCE-TEXT, PRE-RUN-CHECK, ZIP-STARTER, OPTION-VALUES, CHILD-KEY-RULE and POST-SCAN-KEPT closed, so 13 became 6; 2026-12-28: 0.1.0 rows OPTION-KEYS, STRATEGY-KEYS, UNMASK-ORIGIN and CELL-ERROR-CODE closed, so 17 became 13; 2026-12-27: PRE-RUN-CHECK moved from Later to 0.1.0 and two rows were added for 0.1.0 (ZIP-STARTER, SCAN-SOURCE-TEXT), so 14 became 17 and 127 became 126; 2026-12-27: five rows were added for 0.1.0 (INIT-STARTERS, DATE-SHIFT-PERSON, UNMASK-ORIGIN, POST-SCAN-KEPT, CELL-ERROR-CODE), so 9 became 14, and two Later rows for 0.1.1 (PRE-RUN-CHECK, CELL-SCAN), so 125 became 127; 2026-12-26: 0.1.0 row 90 REL-PKG closed, so 10 became 9; 2026-12-26: 0.1.0 row TARGET-NOT-SOURCE closed (CLI #755), so 11 became 10; 2026-12-26: five rows were added for 0.1.0 (OPTION-VALUES, OPTION-KEYS, CHILD-KEY-RULE, STRATEGY-KEYS, TARGET-NOT-SOURCE), so 6 became 11; 0.1.0 rows REPO-CLEANUP and 3 CI-E2 closed, so 8 became 6; 2026-12-25: 0.1.0 row RELEASE-HYGIENE closed, so 9 became 8; 2026-12-25: Later rows INIT-DDL, INIT-EXPLAIN and PATTERN-GEN had no plan and no release and moved to the [feature backlog](roadmap/feature-backlog.md), so 128 became 125; 2026-12-25: 0.1.0 row GEO-KEEP closed (engine #1142, #1143, #1148 and #1170, CLI #720 and #727), so 10 became 9; 2026-12-25: closed rows left the group tables for the [shipped log](RECENTLY-SHIPPED.md), so a 0.1.0 table now holds open rows only; the closed Later rows 24r and ORACLE-SPEC left the Later count, so 130 became 128, and the 0.1.0 counts did not change; 2026-12-24: Later row OUTPUT-CASE was added to the masking group, so 129 became 130; 2026-12-24: 0.1.0 row NO-OWN-VALUE closed (engine #1074, #1075, #1081, #1088, #1107, #1140, #1154 and #1161), so 11 became 10; 2026-12-24: 0.1.0 row PRE-FREEZE closed (engine #1058, #1078, #1079, #1080, #1084, #1085, #1097, #1120, #1149, #1151, #1153 and #1160, CLI #638, #642, #645, #648, #649, #650, #652, #654, #655, #683, #692 and #698), so 12 became 11; 2026-12-23: after the second structure review pass (decided 2026-12-23), eight Later rows were added to the health group, TNR-OOC-PASS, TNR-CHECK-TABLE, TNR-POSTCHECK-ONE, TNR-REASON-CATALOG, TNR-STAGE-DIR, TNR-CLI-PUBLISH, TNR-CLI-RUN-STATE and TNR-CLI-COMMANDS, so 121 became 129, and Maintenance row TNR-DEAD-PRIVATE, so 14 became 15; 2026-12-22: 0.1.0 row ROUTE-OUTPUT-AGREE closed (engine #1095, #1102, #1114 and #1120, CLI #691, #696 and #706), so 13 became 12; 0.1.0 row EXACT-PRODUCED-INTS closed (engine #1123, #1126, #1133, #1134, #1139, #1141 and #1144), so 14 became 13; 0.1.0 row MEMLIMIT-REFUSE closed (engine #1093, #1105, #1113, #1115, #1116 and CLI #701), so 15 became 14; 0.1.0 rows F31-AUDIT and INIT-REVIEW-QUIET closed, so 17 became 15; Later row INIT-EXPLAIN added to the config group, so 120 became 121; 2026-12-21: 0.1.0 rows NO-OWN-VALUE and GEO-KEEP added to the masking group, which had no rows for that work, so 59 became 61 and 15 became 17; earlier on 2026-12-21: 0.1.0 rows KEY-ONE, VAULT-EXIT-ABORT, NESTED-SOURCE-EXACT, POST-VALIDATE-JSON and QA-BETA closed, and the 0.1.0 part of row 88 F44 CLI half closed (decided 2026-12-12) with its two remaining items moved to Later row 78, so 21 became 15; Later row NO-OWN-VALUE-S3b added in the masking group (decided 2026-12-21), so 119 became 120; 2026-12-18: 91 REL-WEB closed and its two unbuilt slices moved to Later row REL-WEB-CHECKS (decided 2026-12-18), so 22 became 21; 2026-12-18: 0.1.0 rows EXACT-PRODUCED-INTS and NESTED-SOURCE-EXACT added to the masking group (decided 2026-12-17), so 57 became 59 and 20 became 22; 2026-12-16: INIT-FK-KEYS, CSV-READ-ONCE and 24zo CI-SELECT-GAP closed, so 23 became 20; 2026-12-16: 0.1.0 row SYNTHEA-PRODSIM added to the release group (decided 2026-12-16), so 56 became 57 and 22 became 23; the INIT-FK-KEYS E1b part and the CSV-READ-ONCE estimate part moved to 1.x as Later rows INIT-FK-KEYS-E1b and CSV-READ-ONCE-ESTIMATE (decided 2026-12-16), so 116 became 118; Later rows PATTERN-GEN in the generate group and INIT-DDL in the config group added (decided 2026-12-16), so 114 became 116; 2026-12-16: 0.1.0 row INIT-REVIEW-QUIET added to the config group (decided 2026-12-16), so 55 became 56 and 21 became 22; 2026-12-13: recounted from the group files, no row closed or added since 2026-12-11, so the counts hold; 2026-12-11: after the run-path audit of the 10M standard run, decided 2026-12-11, four 0.1.0 rows were added, CSV-READ-ONCE, MEMLIMIT-REFUSE, ROUTE-OUTPUT-AGREE and POST-VALIDATE-JSON, so 51 became 55 and 17 became 21, and eighteen Later rows, ROUTING-END-STATE, RUN-EVENTS, POSTMASK-KEYCHECK, OOC-FROM-PARENT, FK-LINK-NO-LOOKUP, SEQ-RETIRE, DATE-SHIFT-GLUE, PARQUET-WRITE-TUNE, EVIDENCE-HASH-NATIVE, ROUTE-PROBE-WORKER, ROUTE-RECORD, OOC-COLUMN-FALLBACK, OOC-TRANSFORMS, LINKED-CHECKS-BOUNDED, ROUTE-SET, OOC-SELF-REF, BOUNDED-PRICE and GEN-FAKER-POOL, so 96 became 114; earlier on 2026-12-11: PRE-FREEZE added, decided 2026-12-11, so 16 became 17; earlier, after UPGRADE-KEY closed (CLI #576, the backup key pin), so 17 became 16; the 0.1.0 part of EXPR-ENGINE was already closed on 2026-12-08 and is not in the open count; 2026-12-10: after 0.1.0 rows RELEASE-HYGIENE and REPO-CLEANUP were added for a clean public codebase at launch, so 48 became 50 and 15 became 17; 2026-12-10: after 0.1.0 row VAULT-EXIT-ABORT, Later rows INIT-RULES and PROJECT-LAYOUT, and Maintenance row SEC-SCANS were added for in-progress work that had no row, so 47 became 48, 14 became 15, the Later count was 93, not 94, and became 95, and 13 became 14; 2026-12-10: 63a RUN-STREAM closed (CLI #581), so 15 became 14. Before that, on the same day, after 24zc CERT-PIN-CVES (CLI #546) and NATIVE-THREADS-DEFAULT (S1 to S2e merged, S3 dropped at the 1.3x gate) closed, so 17 became 15; 2026-12-09, after QA-MASK-1, QA-MASK-2 and QA-MASK-5 closed (CLI #564, engine #1026 and #1029), so 20 became 17; after seven rows from the CLI feature-gap audit were added (decided 2026-12-09): INIT-FK-KEYS to the 0.1.0 table of the config group, and six Later rows: RUN-PARAMS and VALIDATE-SECRET in config, CSV-SOURCE-ENCODING in connect, SCAN-DELIMITER in scan, REPORT-LIBRARY in library and DOCTOR-NATIVE in release; the Later count includes the two later 0.1.x rows 89 and 6, which the index lists in the Later column; 2026-12-09, after GEN-PER-COLUMN-REST, a Later row of the generate group that the index left out, was added to it; 2026-12-09, after 0.1.0 row KEY-ONE was added to the masking group, and after seven Later rows from the multi-client database refresh scenario were added: PIPE-PARAMS, CLIENT-KEYS, CLOUD-CHUNKED, DRIFT-LIGHT, DELTA-RUNS and two rows now in the [placement table](roadmap/releases-1x/section-5.md#corrective-themes-placed-elsewhere); 2026-12-08, after QA fix row QA-MASK-5 was added to the 0.1.0 table of the masking group (same build rule as QA-MASK-1 and QA-MASK-2), and the 0.1.0 part of EXPR-ENGINE was closed (engine #932 and #948); that part was never in the open count, so the close does not change it, and the 1.x rows of EXPR-ENGINE stay in Later; 2026-12-08, after QA fix rows QA-MASK-1 and QA-MASK-2 were added to the 0.1.0 table of the masking group (decided 2026-12-08: build them in spare capacity before the V1 build switch); 2026-12-08, after row 24zj PROP-SURFACE closed (CLI #557), and a recount from the group files: the old 17 still counted FAKER-DEFAULT-POOL, which closed on 2026-11-23, so 15 rows are open: 63a, NATIVE-THREADS-DEFAULT, 3, 24zo, F31-AUDIT, 24zc, 88, 90, 91, 92, 93, 94, UPGRADE-KEY, QA-BETA and PERF-GUIDE; 2026-12-08, after row 58 F25 scratch and orphan recovery closed (engine #1023); 2026-12-07, after the row sync with the rows board: 61 CLI delivery is closed on the board, so it left the open column, though the board still lists REL and C3 as open slices; 24r and ORACLE-SPEC are closed on the board but still appear in the Later column; 2026-12-07, after BUCKET-TOPCODE-NATIVE (engine #1012) closed; 2026-12-07, after GEN-PER-COLUMN (engine #1008) and RATCHET-GROWTH (CLI #549) closed; 2026-12-07, after 24zk PROP-SHIMS (engine #1007) and DATE-SHIFT-TYPED (engine #1010) closed; 2026-12-07, after SCAN-SHOW-LEAK closed (CLI #547); 2026-12-06, after PER-COLUMN-ROUTING, TEXT-REDACT-RUST-SPLICE and PROP-FALLBACK closed and SCAN-SHOW-LEAK added; 2026-12-06, after COMPANION-REQUIRED, ROUTE-LABEL-TRUTH, WHEN-READS-SOURCE and FAKER-MIGRATE closed; 2026-12-05, after DECOY-LANG and row 59 F22 closed and LARGE-STRING-DISPATCH and the DECOY-LANG S8 convert candidate added; 2026-12-05, after GEN-STREAM-ALL and GEN-VECTOR-STREAMS closed; 2026-12-05, after LARGE-STRING-CAST and UF-DOMAIN, TYPE-ROUNDTRIP, DATE-RANGE-SENTINEL, row 63 SAMPLE, row 74 F26, PRE-SCAN-RUN, CLI-SPLIT, row 24p GEN-PROVIDERS, EXPECT-OFF-ROUTE, FPE-CHECKSUM-NATIVE and EXPERIMENTAL-TIER closed; 2026-12-05, after GEN-NONFAKER-DRAWS and NONFK-OOM closed; 2026-12-04, after Windows, rows 89 and 6, moved to a later 0.1.x release and PARQUET-FIXEDLIST-NULL moved to 2.0, and the Later count was reconciled with the tables; 2026-12-03, after 24q, CODE-SET-NATIVE, COLUMN-SHAPE-RULE and FIT-CODES-TEXT closed; 2026-12-02, after VALIDATE-SUBSET-EDGES and CHUNKED-STRUCT closed; 2026-12-02, after the 11 speed rows from the strategy and route matrix went to 1.x; 2026-12-02, after TYPE-ROUNDTRIP and COMPANION-REQUIRED were added to 0.1.0 and ARROW-MOVE, ORACLE-SPEC and EXPR-ENGINE to 1.x; 2026-11-30, after POSTMASK-FAIL-CLOSED closed; 2026-11-27, after RATCHET-BURNDOWN was added to 1.x; 2026-11-25, after the engine code-quality audit added STRUCTURE-REVIEW and eight TNR rows to 1.x; 2026-11-24, after F31-AUDIT, POSTMASK-FAIL-CLOSED and RATCHET-GROWTH were added to 0.1.0 and TOKEN-VAULT-MAC to 1.x from the 2026-11-24 health audit; 2026-11-23, after rows 29, 32c and 36 and parts of rows 24q, 58, 61, 74, 79 and DECOY-LANG moved to 1.x, PROMO-VIDEO moved to the website roadmap, and NESTED-FREEZE and FIT-CODES-TEXT were added in the V2-to-V1 cut). Each cell lists the row
number and short name; the row itself is in the group file. Each group file also lists its 1.x
candidates that have no plan yet (91 in all), and the health file lists 31 maintenance candidates. The named 1.x slots (fix releases to 0.1.3) are listed in [roadmap/post-1.0-plan.md](roadmap/post-1.0-plan.md). The 1.x program (the old V1+ and V2 work) and the order of the 1.x releases are in [roadmap/releases-1x.md](roadmap/releases-1x.md). Since 2026-12-10 the 1.x releases come in four sections, in this order: Fast and solid (fix releases and 0.1.1), Enterprise ready (about 0.1.2 to 0.1.5), Breadth (about 1.6 to 1.13) and Later (database write-back, the platform restart, 2.0). Since 2026-12-11 a fifth section, Backlog releases, holds the release plan for the feature backlog and the corrective backlog ([roadmap/releases-1x/section-5.md](roadmap/releases-1x/section-5.md)). Minor numbers inside a section may still shift. PROMO-VIDEO is on the website roadmap.

| Group | 0.1.0 (open) | Later (1.x) | Maintenance |
|---|---|---|---|
| [Scan and detection](roadmap/groups/scan.md) | none | 29 SCAN-MULTI S3-cli (0.1.1), CELL-SCAN (0.1.1), 30 SCAN-LIB (0.1.2), 31 DIST-INTEGRITY (1.12), 32 DRIFT (0.1.2), 32c SCAN-ML-MD opt-in (0.1.1), 80 F15 (1.12), DRIFT-LIGHT (0.1.2), SCAN-DELIMITER | none |
| [Config, validation and the init wizard](roadmap/groups/config.md) | none | LANG-SIDECAR (0.1.1), PIPE-PARAMS (0.1.1), RUN-PARAMS (0.1.2), VALIDATE-SECRET, INIT-RULES (0.1.1), PROJECT-LAYOUT (0.1.2), INIT-FK-KEYS-E1b, OPTIONAL-TABLES | none |
| [Masking, policy, vault and secrets](roadmap/groups/mask.md) | none | 24zt F16-PROHIBIT-DOC (1.9), 79b F09 rotation and remap (0.1.2), 81 F16 (1.9), 83 F13 external adapters (0.1.2), RUST-DATE-TEXT (0.1.1, speed program), INTL-IDS (0.1.1, 1.6), MASK-KEEP (0.1.1), DATE-ENTITY (1.9), TOKEN-VAULT-MAC (0.1.2), FK-FINAL-PARENT-READ, ARROW-MOVE, EXPR-ENGINE, KEYED-ID-NATIVE, WHOLE-COLUMN-KERNELS, TOKENIZE-BATCH, NESTED-JSON-NATIVE, LARGE-STRING-DISPATCH, CLIENT-KEYS (0.1.2), NO-OWN-VALUE-S3b, OUTPUT-CASE (0.1.1) | none |
| [Fit and generate](roadmap/groups/generate.md) | none | 24qb GEN-TYPES E1b distribution families (1.6), EDGE-CASES (1.6), COPULA (1.7), GEN-VECTOR-DRAWS, GEN-EXPR-ENGINE, GEN-CHUNKED (0.1.4), GEN-PER-COLUMN-REST, GEN-FAKER-POOL (all 1.x, program below) | none |
| [Run, publication and results](roadmap/groups/run.md) | LINKED-CHUNKED | 58b F25 quotas (0.1.3), 61b DELIV best-effort (0.1.3), 74b F26 `decoy cleanup` (0.1.3), 85 F23 resume, CLI half, CHUNK-PARALLEL (0.1.1, speed program), OOC-QUARANTINE (1.x), OOC-DATE-BUCKET (0.1.1), FK-CHUNKED-HASH-CHILD (0.1.1, speed program), WHOLE-COLUMN-PREPASS (0.1.2), DECIMAL-CHUNKED (0.1.1), CALC-CHUNKED (0.1.1), CHECKS-CHUNKED (0.1.3), QUARANTINE-CHUNKED (0.1.1), SORT-DEDUPE-DISK (0.1.4), ROUTE-RULES, FF-NATIVE-SEAM, UNIFIED-MULTI-TABLE, FK-CHUNKED-NATIVE, OOC-NATIVE-GAPS, MIXED-ARROW-ECHO, ROUTE-LABEL-TRUTH-HARDEN, PER-COLUMN-ROUTING-S2, DELTA-RUNS, ROUTING-END-STATE, RUN-EVENTS, POSTMASK-KEYCHECK, OOC-FROM-PARENT (0.1.1), FK-LINK-NO-LOOKUP, SEQ-RETIRE, DATE-SHIFT-GLUE, PARQUET-WRITE-TUNE, EVIDENCE-HASH-NATIVE, ROUTE-PROBE-WORKER, ROUTE-RECORD, OOC-COLUMN-FALLBACK (0.1.1), OOC-TRANSFORMS, LINKED-CHECKS-BOUNDED (0.1.3), ROUTE-SET, OOC-SELF-REF (0.1.1), BOUNDED-PRICE (all 1.x, speed program), CSV-READ-ONCE-ESTIMATE | none |
| [Local record library](roadmap/groups/library.md) | none | 36 L2-cli (0.1.1), 38 L3b-cli, 42 L5b-cli, REPORT-LIBRARY | none |
| [Sources and targets](roadmap/groups/connect.md) | none | 64 CLI-CLOUD, 64b CLI-DB-SRC (0.1.5), 82 F07 (1.13), 86 F01 (Section 4, Later), 87 F02 (1.8), AVRO-ORC (1.8), WAREHOUSE (0.1.5), CLOUD-CHUNKED (0.1.4), CSV-TARGET-DIALECT, CSV-SOURCE-ENCODING, SRC-PREFIX (0.1.1) | none |
| [Quality and evidence](roadmap/groups/trust.md) | none | 68 F36 (1.10, registry slice 4 in 1.11), 69 F35 (1.10), 70 F32 remainder (1.11), 72 F33 CLI verifier and engine signature (0.1.2), 78 F10 (1.11), ANON (1.10), SRC-OUT-COMPARE | none |
| [Install, packaging and release](roadmap/groups/release.md) | 92 REL-DOCS, 93 REL-GATE, 94 CLI-REL, PERF-GUIDE | 89 WIN-FEAS (later 0.1.x), 6 WIN-RUNNER (later 0.1.x), 90a REL-IMAGE, REL-WEB-CHECKS, PIP-NATIVE-EXTRA (on request), DOCTOR-NATIVE | 24zr SETUP-NER-JSON |
| [Codebase health and CI](roadmap/groups/health.md) | none | TNR-PLAN, TNR-ROUTES, TNR-DESCRIPTORS, TNR-REDACT-CATALOG, TNR-LIFECYCLE, TNR-TEST-SIZE, TNR-API-MANIFEST, TNR-REL-FALLBACK, TNR-OOC-PASS, TNR-CHECK-TABLE, TNR-POSTCHECK-ONE, TNR-REASON-CATALOG, TNR-STAGE-DIR, TNR-CLI-PUBLISH, TNR-CLI-RUN-STATE, TNR-CLI-COMMANDS, RATCHET-BURNDOWN, STRUCTURE-REVIEW (last) | ENGINE-ARCH, SEC-SCANS, TNR-DEAD-PRIVATE, 24ze DUP-GUARDS, 24zl PROP-GUARDS, 46 H-1 C0, 47 H-1 C1, 48 H-1 E1.1, 49 H-1 E6a, 50 H-1 E0r, 51 H-1 E1.2, then E1.3, 52 H-1 E2 and E4, 53 H-1 C3, 54 H-1 E7 |

SRC-PREFIX is in 0.1.1 (decided 2026-12-14). Placed items SCAN-DELIMITER, OPTIONAL-TABLES, CSV-TARGET-DIALECT, CSV-SOURCE-ENCODING and SRC-OUT-COMPARE have a slot in the [placement table](roadmap/releases-1x/section-5.md#corrective-themes-placed-elsewhere).

**Generation speed program (1.x, decided 2026-12-10).** The goal is the fastest path for every generation provider and strategy on every generate route. Until 1.0 a change may alter the output for the same seed, and the changelog names it (decided 2026-12-26). It no longer waits for BEHAVIOR-VERSION (0.1.1). The plan is the generate speed catalog, in the engine repo once it merges. Build steps, in order:

1. GEN-BOUNDARY-CORPUS (G0): tests only. Records what generation returns today, so each later step shows if it changed the output. The changelog names each change. Every step below waits for it.
2. GEN-ONE-DRAW: one draw per kind, so each later speed-up is built once instead of per route.
3. GEN-ARROW-HANDOFF S1 and S2: key readers and provider streams hand Arrow arrays over directly. Formatted `sequence` values beyond `int64` stay a Python loop.
4. GEN-VECTOR-DRAWS, `random` and `sequential` reference: array draws for FK parents.
5. GEN-VECTOR-DRAWS, `categorical`, `lookup` and weighted reference: array draws in place of one call per value.
6. GEN-ROW-PARALLEL: worker processes for per-row Faker with built-in providers, built only if a spike shows at least a 3x speedup on eight workers. Built-ins that read the clock stay serial.
7. GEN-PER-COLUMN-REST S2b to S4: ends most plan-level fallbacks to the legacy route.
8. GEN-ARROW-HANDOFF S3: `windowed_date` with `anchor_via`.
9. KEYED-ID-NATIVE: native keyed identifiers, shared with the mask side.
10. GEN-EXPR-ENGINE: `formula`, `derived`, `derived_aggregate` and `grouped_series`.
11. GEN-UNIQUE-STREAM: unique columns on the core. In 0.1.5 (decided 2026-12-31).
12. GEN-COMPOSITE-STREAM: composite provider groups on the core.
13. GEN-VECTOR-DRAWS, `statistical`: array sampling.
14. BEHAVIOR-VERSION (0.1.1): the version key. It moves no speed cell.
15. GEN-POOL-WIDEN: wider Faker pools and pooled `address_full`, only for a config that sets the version key.
16. GEN-PER-COLUMN-REST S5: delete the legacy route, only if every held case proved equal bytes.

GEN-POOL-CACHE is a candidate, built only if a bench shows the pool build matters.

Engine fast-path gaps close in 0.1.0 (decided 2026-11-22). Every masking strategy and generation provider runs its fastest path by default in V1. The named pandas exceptions in 0.1.0 are shuffle, geo_generalize, joint_mask, nested, tokenize, formula, derived, derived_aggregate, grouped_series and windowed_date (the last five added by the decided 2026-12-02); they show on the run card.

Build order inside 0.1.0 follows each row's After column and the sequencing rules in
[roadmap/working-rules.md](roadmap/working-rules.md). The release rows (90 to 94) come last.

Platform V1 has its own track, in four phases: [roadmap/platform-v1.md](roadmap/platform-v1.md). Its rows from before the pause: [roadmap/platform-parked.md](roadmap/platform-parked.md).

## 5. Linked roadmap documents

| Document | What it holds |
|---|---|
| [roadmap/groups/](roadmap/groups/) | one file per feature group: its 0.1.0, Later and Maintenance rows |
| [roadmap/inbox.md](roadmap/inbox.md) | untriaged items and open questions |
| [roadmap/working-rules.md](roadmap/working-rules.md) | how work moves, develop correctly, sequencing rules |
| [roadmap/platform-v1.md](roadmap/platform-v1.md) | the Platform V1 track: cleanup, triage, audit and reform rows |
| [roadmap/platform-parked.md](roadmap/platform-parked.md) | the platform rows written before the pause, kept until triage re-checks them |
| [roadmap/post-1.0-plan.md](roadmap/post-1.0-plan.md) | the compatibility rule: what breaks the contract (2.0) and what does not (1.x) |
| [roadmap/2.0-holding.md](roadmap/2.0-holding.md) | 2.0: accepted breaks, items that are 2.0 only if built the breaking way, and what is fixed for the life of 1.x |
| [roadmap/releases-1x.md](roadmap/releases-1x.md) | the 1.x program: old V1+ and V2 work with 1.x ids, categories, landing steps and decisions; the five 1.x sections and the order of releases 0.1.1 to 0.1.5 and themes 1.6 to 1.13 (per-release detail in [roadmap/releases-1x/](roadmap/releases-1x/section-1.md), one file per section) |
| [roadmap/no-guessing.md](roadmap/no-guessing.md) | the 1.x program to remove pandas, retire legacy paths and stop run-time type inference: census, row sequence with status, end-state checks |
| [roadmap/expr-engine.md](roadmap/expr-engine.md) | proposal for row EXPR-ENGINE: compile `formula`, `derived` and the group and window strategies to DuckDB SQL |
| [roadmap/feature-backlog.md](roadmap/feature-backlog.md) | unscheduled additive features by area, with importance, size and wave tags; the expansion candidates are items here |
| [roadmap/corrective-backlog.md](roadmap/corrective-backlog.md) | index of deferred corrective findings; one file per area in [roadmap/corrective/](roadmap/corrective/), each with a Themes block |
| [roadmap/future-work.md](roadmap/future-work.md) | the master development order (the Sequence section, decided 2026-12-11), how to use the two backlogs, the recommended sequence, top corrective themes, 2.0 candidates and the decisions of 2026-12-11 |
| [roadmap/v2-v3-expansion-candidates.md](roadmap/v2-v3-expansion-candidates.md) | moved: now a pointer to feature-backlog.md |
| [roadmap/release-gates.md](roadmap/release-gates.md) | R1 (CLI V1) and R2 (Platform V1) completion gates |
| [roadmap/row-detail.md](roadmap/row-detail.md) | detail, sources and FRAME findings for the track rows |
| [roadmap/phase-principles.md](roadmap/phase-principles.md) | the phase pillars (the acceptance lens at FRAME) |
| [roadmap/decisions.md](roadmap/decisions.md) | dated decisions |
| [roadmap/findings-register.md](roadmap/findings-register.md) | review notes and reconciliation findings G1 to G24 |
| [roadmap/feature-checklist.md](roadmap/feature-checklist.md) | the 29 Council-V1 features and where each lands |
| [roadmap/sources.md](roadmap/sources.md) | source documents |
| [RECENTLY-SHIPPED.md](RECENTLY-SHIPPED.md) | the shipped log; older entries behind the history tag, see [history.md](history.md) |
