# Speed coverage gaps (row SPEED-COVERAGE-GAPS)

Status: gap list, not a plan

Part of the roadmap: [ROADMAP.md](../ROADMAP.md). Row SPEED-COVERAGE-GAPS is in the Later (1.x) table of
the [run group](groups/run.md). Path shorthand (`E:`, `C:`, vault) is defined in the roadmap.

This file lists the pieces of the speed program that the roadmap does not hold yet, or holds only in
part. It was written on 2026-12-11 from a read of the two engine plans and the roadmap files. Nothing
here is built. The row closes when every piece below has a row in a group file, or a written decision
that it will not be built.

## The goal the pieces serve

Every mask strategy and every generation provider runs its fastest path on every route.

| Side | Table | Cells | Fast or native today | Source |
|---|---|---|---|---|
| Mask | 25 strategies by 7 routes | 175 | 71 | `E:docs/plans/2026-12-10-routing-1x.md` section 2 |
| Generate | 48 provider and strategy rows by 4 routes | 192 | 26 | `E:docs/plans/2026-12-10-generate-speed-catalog.md` section 2 |

The routing plan makes 11 more mask cells native (slices F1 and P2). The other 93 mask cells and all
166 generation gap cells are outside those slices.

## 1. Mask rows with no dedicated group row

The routing plan names these four in section 2.3. They have no dedicated group row. SEQ-RETIRE in
[groups/run.md](groups/run.md) already names OOC-WHOLE-COLUMN.

| Row to add | Cells | Scope | Waits for |
|---|---|---|---|
| CODE-SET-OPERATOR | 6 | `code_set` on the chunked, mixed, chunked FK, sequential, unified and full-frame routes. Register the out-of-core Arrow dictionary map (`E:execution/out_of_core/_mask_group_c.py:335`) as an operator. No Rust kernel | none named |
| TOKENIZE-ROUTES | 4 | `tokenize` on the chunked FK, sequential, out-of-core and unified routes | TOKENIZE-BATCH |
| OOC-WHOLE-COLUMN | 3 | `shuffle`, `geo_generalize` and `joint_mask` on the out-of-core route, from the pre-pass state. Low priority: these jobs run bounded on the sequential route today | WHOLE-COLUMN-PREPASS |
| BUCKET-TOPCODE-UNIFIED | 2 | Move `bucketize` and `top_code` from the chunked-only operator list to the unified slice's list (`E:execution/_operator_registry.py:330-331`) | none named |

One existing row needs a wider scope. The plan says OOC-DATE-BUCKET also takes `top_code` (1 cell).
The row in [groups/run.md](groups/run.md) does not say so.

## 2. Generation rows with no row in a group file

These are in the build-order list of [ROADMAP.md](../ROADMAP.md) ("Generation speed program"). They
have no row in [groups/generate.md](groups/generate.md), and
[releases-1x/section-1.md](releases-1x/section-1.md) does not list them. Scope and size are in
section 6.2 of the generate speed catalog.

| Row to add | Gap cells | In `feature-backlog.md` |
|---|---|---|
| GEN-BOUNDARY-CORPUS | 0. Tests only. Every other step waits for it | no |
| GEN-ONE-DRAW | 57 | yes |
| GEN-ARROW-HANDOFF | 14 | yes |
| GEN-ROW-PARALLEL | 10. Built only if a spike shows 3x on eight workers | yes |
| GEN-UNIQUE-STREAM | 8. An unreviewed plan is on `E:origin/plan/gen-unique-stream` | yes |
| GEN-POOL-WIDEN | 6. After BEHAVIOR-VERSION | yes |
| GEN-COMPOSITE-STREAM | 2 | yes |
| GEN-POOL-CACHE | candidate. Only if a bench shows the pool build matters | yes |

A cell with two owners counts for both, so the counts overlap.

One existing row needs a wider scope. Section 6.1 of the catalog asks GEN-PER-COLUMN-REST to add: the
`condition_on` sibling stream, the plan-level fallbacks, bounded memory for held tables as its own
completion condition, and that deleting the legacy route is conditional. The row in
[groups/generate.md](groups/generate.md) still has its old one-line scope.

## 3. Existing rows that need implementation plans

These group rows still need implementation plans for their 1.x work.

| Row | Group | Cells |
|---|---|---|
| EXPR-ENGINE (1.x part; proposal [expr-engine.md](expr-engine.md)) | mask | 29 |
| WHOLE-COLUMN-PREPASS | run | 12 |
| FF-NATIVE-SEAM (slices N1 to N6, plan after routing slice P2) | run | 9 |
| WHOLE-COLUMN-KERNELS | mask | 9 |
| NESTED-JSON-NATIVE | mask | 7 |
| ARROW-MOVE | mask | 5 |
| TOKENIZE-BATCH | mask | 3 |
| GEN-PER-COLUMN-REST | generate | 32 |
| GEN-EXPR-ENGINE | generate | 14 |
| GEN-VECTOR-DRAWS | generate | 12 |
| KEYED-ID-NATIVE | mask | 3 generation cells, plus keyed identifiers on the mask side |

The routing end-state plan covers OOC-DATE-BUCKET (3 cells, G14) and OOC-NATIVE-GAPS (1 cell, G16).

Rows that close no cell and still gate the program:

- ROUTE-RULES with TNR-PLAN. The written ROUTE-RULES plan (`E:docs/plans/route-rules.md`) waits for
  re-anchoring after PER-COLUMN-ROUTING and ROUTE-LABEL-TRUTH merge.
- Routing slice C0 and GEN-BOUNDARY-CORPUS. One boundary checker serves both. Neither is built.
- CHUNK-PARALLEL, FK-CHUNKED-HASH-CHILD, RUST-DATE-TEXT and MIXED-ARROW-ECHO. Each still needs an implementation plan.
- BEHAVIOR-VERSION. Its plan is `C:docs/plans/2026-12-10-1-1d-behavior-version.md`. It gates every
  generation lever that changes bytes.

## 4. Stale pointers

- [post-1.0-plan.md](post-1.0-plan.md) and [releases-1x/section-1.md](releases-1x/section-1.md) say the
  generate speed catalog is "planned, not written" on `E:plan/gen-speed`. It is written and on engine
  main.
- The routing plan cites the strategy and route matrix. Neither repo holds a copy.

## 5. Cells that stay off the fast path by decision

These are not gaps. They are listed so nobody adds a row for them by mistake.

- NER configs of `text_redact` and `text_mask` stay on Python on every route (spaCy inference).
- `tokenize` gets no kernel. Its gain is one vault call per distinct value.
- A strategy that is not injective stays refused as an FK key. This is a correctness rule.
- Pinned generation refuses 26 cells by design. The catalog (OQ-4) recommends not counting them and
  looking again when the platform is unparked. That note is in the engine plan only.
- A generation column with a declared `output_type` always takes the Python list path. No lever in the
  catalog changes that.

## What the build-out does

1. Add the four rows of section 1 to [groups/run.md](groups/run.md) or [groups/mask.md](groups/mask.md),
   and the eight rows of section 2 to [groups/generate.md](groups/generate.md), each as 1.x NOT STARTED.
2. Widen the OOC-DATE-BUCKET and GEN-PER-COLUMN-REST rows.
3. Reconcile each row one by one with the Later index in [ROADMAP.md](../ROADMAP.md),
   [feature-backlog.md](feature-backlog.md) and [releases-1x/section-1.md](releases-1x/section-1.md).
   Seven of the eight generation rows are already in Later. Only GEN-POOL-CACHE needs a new generation
   entry there. Take the roadmap counts from the group files.
4. Fix the two stale pointers of section 4.
5. Check the cell counts against the two engine plans as they are on main that day. The plans may have
   moved.
6. Close this row and replace this file with a pointer, or delete it.
