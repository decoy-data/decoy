Status: record (2026-12-22). REPO-CLEANUP R2a. Base: CLI main b2d9a9cb618437e5c95309ed8ffca0ec090df0ec. Engine main 8e17f91a5c149e6db5f5a9f18a7a05e52be6cd06. Inventory: 2026-12-22T17:15:32Z.

# Later row triage: run, mask and generate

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
