Status: record (2026-12-22, part 2 added 2026-12-25). Fix lines applied to the roadmap on 2026-12-25. Archive lines applied on 2026-12-25 for INIT-DDL, INIT-EXPLAIN and PATTERN-GEN; DELTA-RUNS stays on the roadmap (decided 2026-12-25). REPO-CLEANUP R2a and R2b. Base: CLI main b2d9a9cb618437e5c95309ed8ffca0ec090df0ec. Engine main 8e17f91a5c149e6db5f5a9f18a7a05e52be6cd06. Inventory: 2026-12-22T17:15:32Z.

# Later row triage

## Part 1 (R2a): run, mask and generate

Part of REPO-CLEANUP (`docs/plans/2026-12-16-repo-cleanup.md`, sections 5.2 and 6). This record has one line for each row of the `## Later (1.x)` and `## Maintenance` tables in `docs/roadmap/groups/run.md`, `mask.md` and `generate.md`, read at the CLI base commit in the header. It changes no roadmap file. A later slice (R3) applies it.

## Method

Each row was checked against five signals.

1. The state word disagrees with the board or with a merged PR in either repo.
2. The row names a branch that is not on the remote, or a plan path that is missing from main and from every kept branch of its repo. Markdown links were resolved from the file that holds them.
3. The row repeats an item in `docs/roadmap/feature-backlog.md` or a `docs/roadmap/corrective/` file. A line there that only says "see the row" or names the row as its source points back to the row. It is not a repeat and is not counted.
4. A closed 1.0 row already did the work. A partial closure does not count for the part that is still open.
5. The row is NOT STARTED, has no plan, and has no release slot. A slot is a table row or sentence in `docs/roadmap/releases-1x.md` or `docs/roadmap/releases-1x/` that puts the row in a named release or program. A row in the speed program table of section 1 counts as slotted, because that table sits under the 1.0.x and 1.1 heading. A mention in the candidate list below that table is not a slot. Signal 5 rows stay Keep in three cases, and signal 5 is shown: the row is named in that candidate list (the list points at it and the speed plans pick its release), another live row depends on it or an end-state gap names it, or it is the split-off remainder of an active row. Any other signal 5 row is Archive.

Dispositions. Keep: no signal, or the signals are explained. Fix: signal 1 or 2, so a state word or a dead branch needs a change. Archive: moves to `feature-backlog.md` or a `corrective/` file; needs an approval batch before R3 applies it. Refactor: same work as an existing refactor row; none here. A row whose state starts with CLOSED is Fix with the reason "closed; R1 moves it out of the table".

Sources. Board records for the row; merged PRs of both repos; `git ls-remote` of both repos and the branch inventory taken at the time in the header; `git cat-file` of cited paths at the base, engine main and every kept branch head; `git grep` of the backlog, corrective and release files at the base. Every Fix reason names the fact to check.

The "Candidates with no plan yet" tables in the three files are not covered. They are ideas, not rows: they have no state cell, branch cell or plan. R3 or a later pass can take them.

## run (docs/roadmap/groups/run.md)

| Row | Signals | Disposition | Reason |
|---|---|---|---|
| 58b | 2 | Fix | Branch plan/f25-4c-consumer-capabilities is not on the remote. Point the cell at a live plan or say none. Slot 1.3. |
| 61b | 2 | Fix | Branch plan/deliv is not on the remote. Re-home the slice C3 plan. The BE0 refusal merged (CLI #535). Slot 1.3. |
| ROUTE-LABEL-TRUTH-HARDEN | none | Keep | Plan branch plan/route-label-truth is kept. Listed as a speed candidate. The corrective note only points back to this row. |
| 74b | none | Keep | Plan branch plan/f26-v1-rescope is kept. Slot 1.3 in section 2. CLI PR #68 is still open, as the row says. |
| 85 | 1 | Fix | State says IN PROGRESS but no F23 slice is on the board. E1 and E2 shipped in engine 0.27.0. Slot 1.1. |
| CHUNK-PARALLEL | none | Keep | Own line in the section 1 speed program table. No plan written yet. |
| WHOLE-COLUMN-PREPASS | none | Keep | Own 1.0.x slot in section 1. The study it cites exists. No plan written yet. |
| ROUTE-RULES | none | Keep | Plan written on the kept route-rules plan branch. Part of the routing 1.x program. Board slice STRATEGY-BINDING-AUDIT is parked. |
| OOC-QUARANTINE | 5 | Keep | Speed candidate. End-state gap G14 covers it, and OOC-FROM-PARENT and OOC-COLUMN-FALLBACK depend on it. |
| OOC-DATE-BUCKET | 5 | Keep | Speed candidate. End-state gap G14 covers it, and SEQ-RETIRE depends on it. Needs OOC-QUARANTINE first. |
| FK-CHUNKED-HASH-CHILD | none | Keep | Own line in the section 1 speed program table. Lands before or inside FK-CHUNKED-NATIVE. |
| FF-NATIVE-SEAM | 5 | Keep | Speed candidate. ROUTING-END-STATE names it as one of its routing rows. No plan yet. |
| UNIFIED-MULTI-TABLE | none | Keep | Named in the routing 1.x plan line of section 1, so it has a place. No plan of its own yet. |
| FK-CHUNKED-NATIVE | none | Keep | Named in the routing 1.x plan line of section 1. End-state gaps G17 and G27 cover it. |
| OOC-NATIVE-GAPS | 5 | Keep | Speed candidate. End-state gap G16 covers it, and OOC-COLUMN-FALLBACK names it. No plan yet. |
| MIXED-ARROW-ECHO | 5 | Keep | Speed candidate in section 1. No plan yet. The plans pick its release. |
| PER-COLUMN-ROUTING-S2 | none | Keep | Named in the routing 1.x plan line of section 1. Board slice S2a is parked for a redesign, so NOT STARTED is true. |
| DELTA-RUNS | 5 | Archive | Not in the speed candidate list, no dependent row, no plan, and section 4 calls it unscheduled. Target feature-backlog.md; it waits until a customer asks. |
| ROUTING-END-STATE | none | Keep | Plan written (decided 2026-12-11) on kept branch plan/routing-end-state. Named in the speed program. |
| ROUTE-RECORD | none | Keep | Run-path audit row placed in the speed program, step 5. End-state gaps G8, G11 and G12. |
| ROUTE-SET | none | Keep | Run-path audit row placed in the speed program, step 5. End-state gaps G6, G7, G29 and G32. |
| OOC-SELF-REF | none | Keep | Run-path audit row placed in the speed program, step 5. End-state gap G35. |
| BOUNDED-PRICE | none | Keep | Run-path audit row placed in the speed program, step 5. End-state gaps G36 and G33. |
| CSV-READ-ONCE-ESTIMATE | 5 | Keep | Release not set. Split from CSV-READ-ONCE (decided 2026-12-16). Covered by end-state gap G34. |
| OOC-COLUMN-FALLBACK | none | Keep | Run-path audit row placed in the speed program, step 5. End-state gap G14. |
| OOC-TRANSFORMS | none | Keep | Run-path audit row placed in the speed program, step 5. End-state gap G26. |
| LINKED-CHECKS-BOUNDED | none | Keep | Run-path audit row placed in the speed program, step 5. End-state gap G24. |
| RUN-EVENTS | none | Keep | Run-path audit row placed in the speed program, step 5. End-state gap G13. |
| POSTMASK-KEYCHECK | none | Keep | Run-path audit row placed in the speed program, step 5. No plan written yet. |
| OOC-FROM-PARENT | none | Keep | Run-path audit row placed in the speed program, step 5. End-state gap G15. |
| FK-LINK-NO-LOOKUP | none | Keep | Run-path audit row placed in the speed program, step 5. It needs FK-FINAL-PARENT-READ. |
| SEQ-RETIRE | none | Keep | Run-path audit row placed in the speed program, step 5. End-state gap G14. |
| DATE-SHIFT-GLUE | none | Keep | Run-path audit row placed in the speed program, step 5. It follows RUST-DATE-TEXT. |
| PARQUET-WRITE-TUNE | none | Keep | Run-path audit row placed in the speed program, step 5. No plan written yet. |
| EVIDENCE-HASH-NATIVE | none | Keep | Run-path audit row placed in the speed program, step 5. No plan written yet. |
| ROUTE-PROBE-WORKER | none | Keep | Run-path audit row placed in the speed program, step 5. No plan written yet. |

run: 36 rows, Keep 32, Fix 3, Archive 1, Refactor 0

## mask (docs/roadmap/groups/mask.md)

| Row | Signals | Disposition | Reason |
|---|---|---|---|
| 24zt | none | Keep | Slot 1.9 with row 81. Engine #631, the cited source, is merged. |
| 79b | none | Keep | Plan branch plan/f09-domain-version is kept. Slot 1.2, and CLIENT-KEYS needs its key_version. |
| 81 | 1 | Fix | State says E2b is open, but engine #642 merged on 2026-11-17. Update the left list. Slot 1.9. |
| 83 | none | Keep | Slot 1.2 in section 2. The F13 preflight it follows has merged. |
| INTL-IDS | none | Keep | Engine #671 is still an open draft, as the row says. Slots 1.1 and 1.6 are set. All three branches are kept. |
| MASK-KEEP | 1 | Fix | State says no PR, but engine #1041 (card BIN, 2026-12-10) and #1046 merged. Update the state for MASK-KEEP.2. Slot 1.1. |
| DATE-ENTITY | none | Keep | Slot 1.9 as DATE-ENTITY.1. The branch is kept and still waits for a port to main. |
| FK-FINAL-PARENT-READ | 5 | Keep | No plan and no slot, but FK-LINK-NO-LOOKUP depends on it. A defect in existing behavior; corrective/engine-masking.md only points back here. |
| RUST-DATE-TEXT | none | Keep | Own line in the section 1 speed program table, release 1.1. No plan written yet. |
| TOKEN-VAULT-MAC | none | Keep | Slot 1.2 in section 2. No plan yet. The cited CLI files exist. |
| ARROW-MOVE | 5 | Keep | Speed candidate. The row it waits on, TYPE-ROUNDTRIP, has shipped (engine #956, #962). No plan yet. |
| ORACLE-SPEC | none | Fix | Closed; R1 moves it out of the table. |
| EXPR-ENGINE | none | Keep | The 1.0 part is closed and does not count for the rest. The 1.x part has a written proposal and is a speed candidate. |
| KEYED-ID-NATIVE | 5 | Keep | Speed candidate in section 1 (the plans pick the release). Its generate side waits on GEN-NONFAKER-DRAWS. |
| WHOLE-COLUMN-KERNELS | 5 | Keep | Speed candidate in section 1 (the plans pick the release). Pairs with WHOLE-COLUMN-PREPASS. |
| TOKENIZE-BATCH | 5 | Keep | Speed candidate in section 1 (the plans pick the release). Needs a vault API change first. |
| NESTED-JSON-NATIVE | 5 | Keep | Speed candidate in section 1 (the plans pick the release). Waits on the NESTED-NATIVE plan. |
| LARGE-STRING-DISPATCH | 5 | Keep | Speed candidate in section 1 (the plans pick the release). The design round for S3b comes first. S3a merged (engine #961). |
| CLIENT-KEYS | none | Keep | Slot 1.2 in section 2. Needs PIPE-PARAMS (1.1) and 79b. |
| NO-OWN-VALUE-S3b | 5 | Keep | Not a speed candidate. Release not set. It is the split-off remainder of the active 1.0 row NO-OWN-VALUE (decided 2026-12-21). |

mask: 20 rows, Keep 17, Fix 3, Archive 0, Refactor 0

## generate (docs/roadmap/groups/generate.md)

| Row | Signals | Disposition | Reason |
|---|---|---|---|
| 24qb | none | Keep | Plan branch plan/gen-types is kept. Slot 1.6. The design is not written yet. |
| 24r | none | Fix | Closed; R1 moves it out of the table. |
| EDGE-CASES | none | Keep | Slot 1.6. The branch is kept and still waits for a port to main. |
| COPULA | none | Keep | Slot 1.7. Engine #703 and #705 are open drafts, as the row says. All three branches are kept. |
| PATTERN-GEN | 5 | Archive | New capability with no plan, no branch and release not set. Target feature-backlog.md, which holds items with no slot. |
| GEN-VECTOR-DRAWS | 5 | Keep | Speed candidate. Reference batching already shipped in GEN-VECTOR-STREAMS S2-lite (engine #952); a partial overlap, so re-scope at plan time. |
| GEN-EXPR-ENGINE | 5 | Keep | Speed candidate in section 1 (the plans pick the release). Waits on EXPR-ENGINE and GEN-PER-COLUMN. |
| GEN-PER-COLUMN-REST | 1, 5 | Fix | State says it waits on GEN-PER-COLUMN S1, but the board shows S1 done and S2a merged (engine #1008). Fix the state word. |
| GEN-FAKER-POOL | none | Keep | Run-path audit row placed in the speed program, step 5. It waits on BEHAVIOR-VERSION unless the plan proves equal bytes. |

generate: 9 rows, Keep 6, Fix 2, Archive 1, Refactor 0

# Part 2 (R2b): the other seven group files

Read on 2026-12-25 at CLI main 536f1b8b42338c62e732660dd5357fece0a31ca9 with the row changes made the same day (closed rows out of the tables, row states refreshed), and engine main 15e3babf6fcfbcb3ba4849c5664020ad3ab97658. Branch facts are from `git ls-remote` of the three repos on that day. Method and dispositions are as above. The 1.0.1 rows 89 and 6 are covered because the index counts them as Later. This part only proposes; no roadmap row was changed from it.

## config (docs/roadmap/groups/config.md)

| Row | Signals | Disposition | Reason |
|---|---|---|---|
| LANG-SIDECAR | 1 | Fix | State says PLANNED. Plan 1.1c replaced the sidecar with one fingerprint field: its engine half merged (engine #1047); the CLI half (FP-C1) is not in the CLI source. Update the item and state. |
| RUN-PARAMS | none | Keep | Plan in pipeline-parameterization.md. Slot 1.2. |
| VALIDATE-SECRET | none | Keep | No plan. Slot 1.1 through the CLI theme "Command surface and refusal consistency"; the corrective line points back here. `validate` still has no `--mask-secret`. |
| PIPE-PARAMS | 1 | Fix | State says PLANNED; engine slice PP-E1 is open as engine #1050 and parked on the board. Slot 1.1. |
| OPTIONAL-TABLES | none | Keep | Placed item with a slot. The backlog line points back here. |
| INIT-RULES | 1 | Fix | State says PLANNED; engine slice E1 is open as engine #1053 and parked on the board. Slot 1.1. |
| PROJECT-LAYOUT | none | Keep | Slot 1.2. Slice L1 sits in the INIT-RULES plan. |
| INIT-DDL | 3, 5 | Archive | No plan, release not set. The row builds on backlog item X-16 (generate from a schema), which covers SQL DDL. Target: that item in feature-backlog.md. |
| INIT-EXPLAIN | 5 | Archive | No plan, release not set, no row depends on it. Target: feature-backlog.md. |
| INIT-FK-KEYS-E1b | 1 | Fix | State says NOT STARTED; a slice is open as engine #1051 and parked on the board. INIT-RULES E2 depends on it, so it stays a row. |

config: 10 rows, Keep 4, Fix 4, Archive 2, Refactor 0

## connect (docs/roadmap/groups/connect.md)

| Row | Signals | Disposition | Reason |
|---|---|---|---|
| 64 | none | Keep | Engine plan branch plan/cli-cloud is on the remote. Slot 1.1. No later slice found in the shipped log. |
| 64b | none | Keep | Slot 1.5. |
| 82 | 1 | Fix | State says 82-E3b is held as draft engine #684 and lists "E3b merge" as left; engine #1043 (several rules per nested column) merged on 2026-12-10. Update the left list. |
| AVRO-ORC | none | Keep | Slot 1.8. The built branch is on the remote. |
| WAREHOUSE | none | Keep | Slot 1.5. Both warehouse branches and the DuckDB plans branch are on the remote. |
| 86 | none | Keep | Slot in section 4. Draft engine #667 is still open, as the row says. |
| 87 | none | Keep | Slot 1.8. Plan branch on the remote. |
| CSV-TARGET-DIALECT | none | Keep | Placed item with a slot. |
| CSV-SOURCE-ENCODING | none | Keep | Placed item with a slot. |
| SRC-PREFIX | none | Keep | Slot 1.1. The backlog line points back here. |
| CLOUD-CHUNKED | none | Keep | Slot 1.4. No plan yet. |

connect: 11 rows, Keep 10, Fix 1, Archive 0, Refactor 0

## health (docs/roadmap/groups/health.md)

| Row | Signals | Disposition | Reason |
|---|---|---|---|
| STRUCTURE-REVIEW | 2 | Fix | The record links point at branch docs/tnr-audit-records, which is not on the remote; engine PR #820 has merged and the records are on engine main. Re-point the record link. The routing end-state plan branch is on the remote. |
| TNR-PLAN | 1, 2 | Fix | The record links point at branch docs/tnr-audit-records, which is not on the remote; engine PR #820 has merged and the records are on engine main. Re-point the plan cell. |
| TNR-ROUTES | 1, 2 | Fix | The record links point at branch docs/tnr-audit-records, which is not on the remote; engine PR #820 has merged and the records are on engine main. Re-point the plan cell. |
| TNR-DESCRIPTORS | 1, 2 | Fix | The record links point at branch docs/tnr-audit-records, which is not on the remote; engine PR #820 has merged and the records are on engine main. Re-point the plan cell. ENGINE-ARCH finding 2 is the same work; the row already says to build them as one. |
| TNR-REDACT-CATALOG | 1, 2 | Fix | The record links point at branch docs/tnr-audit-records, which is not on the remote; engine PR #820 has merged and the records are on engine main. Re-point the plan cell. |
| TNR-LIFECYCLE | 1, 2 | Fix | The record links point at branch docs/tnr-audit-records, which is not on the remote; engine PR #820 has merged and the records are on engine main. Re-point the plan cell. |
| TNR-TEST-SIZE | 1, 2 | Fix | The record links point at branch docs/tnr-audit-records, which is not on the remote; engine PR #820 has merged and the records are on engine main. Re-point the plan cell. |
| TNR-API-MANIFEST | 1, 2 | Fix | The record links point at branch docs/tnr-audit-records, which is not on the remote; engine PR #820 has merged and the records are on engine main. Re-point the plan cell. |
| TNR-REL-FALLBACK | 1, 2 | Fix | The record links point at branch docs/tnr-audit-records, which is not on the remote; engine PR #820 has merged and the records are on engine main. Re-point the plan cell. |
| TNR-OOC-PASS | none | Keep | Plan stub on main. Placed as fill in post-1.0-plan.md. |
| TNR-CHECK-TABLE | none | Keep | Plan stub on main. Placed as fill. |
| TNR-POSTCHECK-ONE | none | Keep | Plan stub on main. Placed as fill. |
| TNR-REASON-CATALOG | none | Keep | Plan stub on main. Placed as fill. |
| TNR-STAGE-DIR | none | Keep | Plan stub on main. Placed as fill; waits on a corrective theme. |
| TNR-CLI-PUBLISH | none | Keep | Plan stub on main. Placed as fill; waits on a corrective theme. |
| TNR-CLI-RUN-STATE | none | Keep | Plan stub on main. Placed as fill. |
| TNR-CLI-COMMANDS | none | Keep | Plan stub on main. Placed as fill. |
| RATCHET-BURNDOWN | 1, 2 | Fix | State says the other slices are not recorded as merged; the shipped log has BD-E3 (engine #957), BD-E4 (#1011) and MK-E1 (#872). The plan path is not on engine main and branch plan/ratchet-burndown is not on the remote. |
| 24ze | none | Keep | Plan branch on the remote. The row's wait was on the proportionality rows: 24zi, 24zj and 24zk have closed, 24zl is open. |
| 24zl | none | Keep | Engine slices E-G2a, E-G2b and E-G3 and CLI slice C-G2 have no merge on record. |
| ENGINE-ARCH | none | Keep | Findings record is on main. Slot 1.0.x with the Maintenance rows. Only finding 2 and part of finding 4 overlap TNR rows. |
| SEC-SCANS | none | Keep | The handoff is on its branch. Slot 1.0.x with the Maintenance rows. Which scans gate CI is still to be decided. |
| TNR-DEAD-PRIVATE | none | Keep | Plan stub on main. Slot 1.0.x. |
| 46 | none | Keep | Slot 1.0.x with the Maintenance rows. The CLI now has a module size census test; check what is left when the row is picked up. |
| 47 | 2 | Fix | The path `C:src/decoy/cli/distribution/installer.py` does not exist; the file is `src/decoy/distribution/installer.py` (755 lines, under the 800 cap). |
| 48 | none | Keep | Slot 1.0.x. No handoff yet. |
| 49 | none | Keep | Slot 1.0.x. No handoff yet. |
| 50 | none | Keep | Slot 1.0.x. No handoff yet. |
| 51 | none | Keep | Slot 1.0.x. No handoff yet. |
| 52 | none | Keep | Slot 1.0.x. No handoff yet. |
| 53 | none | Keep | Slot 1.0.x. The vibrant-feynman branch it waits on is on the remote. |
| 54 | none | Keep | Slot 1.0.x. Waits on each file's blocker. |

health: 32 rows, Keep 21, Fix 11, Archive 0, Refactor 0

## library (docs/roadmap/groups/library.md)

| Row | Signals | Disposition | Reason |
|---|---|---|---|
| 36 | 1, 4 | Fix | State says NOT STARTED; slice L2-cli (`decoy scan --save`) merged as CLI #595 on 2026-12-10, and plan 1.1a names it as row 36. Confirm and close the row. |
| 38 | 1 | Fix | State says it waits on the rows in After; L1c and SAMPLE have closed. Slot 1.3. |
| 42 | 1 | Fix | State says it waits on the rows in After; L3a has merged (CLI #309, #367). Slot 1.3. |
| REPORT-LIBRARY | none | Keep | Slot 1.1 through the CLI theme "Library and records"; the corrective line points back here. |

library: 4 rows, Keep 1, Fix 3, Archive 0, Refactor 0

## release (docs/roadmap/groups/release.md)

| Row | Signals | Disposition | Reason |
|---|---|---|---|
| 89 | none | Keep | Slot 1.0.1. |
| 6 | none | Keep | Slot 1.0.1. The Windows lane record is on main. |
| REL-WEB-CHECKS | none | Keep | Has a plan on branch plan/rel-web. Follows 94 CLI-REL. |
| 90a | none | Keep | Slot 1.3. |
| PIP-NATIVE-EXTRA | none | Keep | On request (decided 2026-12-22), named in post-1.0-plan.md. |
| DOCTOR-NATIVE | none | Keep | Slot 1.3 through the release theme "installer, doctor and update check". `doctor` still has no companion row. |
| 24zr | none | Keep | Slot 1.0.x. |

release: 7 rows, Keep 7, Fix 0, Archive 0, Refactor 0

## scan (docs/roadmap/groups/scan.md)

| Row | Signals | Disposition | Reason |
|---|---|---|---|
| 30 | none | Keep | Slot 1.2. CLI #595 merged the library scan records the state refers to. |
| 31 | none | Keep | Slot 1.12. |
| 32 | none | Keep | Slot 1.2. |
| 80 | none | Keep | Slot 1.12. Plan branch on the remote. |
| 29 | 1 | Fix | State says it waits on LIB L2; L2 merged (CLI #595). `--compare` now sits in plan stub 1.1f. Update what it waits on. Slot 1.1. |
| 32c | none | Keep | Slot 1.1. Engine #1049 (slice M-A of plan 1.1a) is open and parked on the board. |
| SCAN-DELIMITER | none | Keep | Placed item with a slot. |
| DRIFT-LIGHT | none | Keep | Slot 1.2. |

scan: 8 rows, Keep 7, Fix 1, Archive 0, Refactor 0

## trust (docs/roadmap/groups/trust.md)

| Row | Signals | Disposition | Reason |
|---|---|---|---|
| 68 | none | Keep | Slot 1.10 and 1.11. |
| 69 | none | Keep | Slot 1.10. Plan branch on the remote. |
| 70 | none | Keep | Slot 1.11. Plan branch on the remote. |
| 72 | none | Keep | Slot 1.2. Engine #335 is still open. |
| ANON | none | Keep | Slot 1.10. The six feature branches and drafts are on the remote. |
| 78 | 1 | Fix | The left list starts with the engine release and CLI repin; both E1 and E2 are in engine 0.28.20, which the CLI pins. Remove only those two; 78-C1 and the upgrade preflight and `decoy upgrade --bundle` moved from row 88 are still left. |
| SRC-OUT-COMPARE | none | Keep | Placed item with a slot. The backlog item FB-020 points to the same work. |

trust: 7 rows, Keep 6, Fix 1, Archive 0, Refactor 0

## Added since part 1 (docs/roadmap/groups/mask.md)

| Row | Signals | Disposition | Reason |
|---|---|---|---|
| OUTPUT-CASE | none | Keep | Added 2026-12-24. Slot 1.1. No plan yet. |

mask additions: 1 row, Keep 1

## Count check

Part 2 has 80 lines: Keep 57, Fix 21, Archive 2, Refactor 0. Part 1 has 65 lines, two of them for rows that have since left their tables (ORACLE-SPEC and 24r). 65 - 2 + 80 = 143 rows in the Later, 1.0.1 and Maintenance tables of all ten group files, which matches the index count before the archive lines were applied, 128 Later and 15 Maintenance rows.
