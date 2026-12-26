# 1.x Section 5: Backlog releases

Status: plan

The release plan for what is left of the two backlogs: [feature-backlog.md](../feature-backlog.md) and
[corrective-backlog.md](../corrective-backlog.md). The overview, the section tables and the rules are in
[releases-1x.md](../releases-1x.md#release-schedule). Started 2026-12-11 as a planner's first pass. No
Section 5 release is called.

Decided 2026-12-11: work both backlogs, slot each item where it makes sense, and group the items so that
the work flows and can run in parallel. First move the items that belong earlier into the 1.x releases;
Section 5 is what is left.

## What this section holds

The backlog items that deserved an earlier place moved into Sections 1 to 3 on 2026-12-11
([decisions.md](../decisions.md), "backlog items get release slots"). Section 5 holds the rest:

- 49 feature items in lanes, and 13 more that are not in a lane yet, and
- 10 corrective themes (about 120 items) that no scheduled row needs first.

By importance the 49 are 2 H, 16 M and 31 L. The two H items (X-16 and FB-027) come later by the
decision of 2026-12-11. So nothing in this section is urgent: it is breadth and test health.

It does not hold:

- A feature item with a release. It stays in its minor.
- A corrective theme with a "Do it before" row in Sections 1 to 4, or with a place of its own. It
  ships there. The list is in [the placement table](#corrective-themes-placed-elsewhere).
- The platform items and platform themes. They wait for the platform restart
  ([platform-parked.md](../platform-parked.md)).
- The 2.0 items (F20, WIDE-SIGNATURES) and [2.0-holding.md](../2.0-holding.md).

Some items here are also named in the pool of [section-4.md](section-4.md). The pool says which
candidates wait. This page says how they are grouped and released. Section 4 is not changed.

## How the releases work

1. **Lanes.** The work is cut into lanes. A lane is one area of the code, so two lanes do not edit the
   same files and can be built at the same time.
2. **Steps.** Inside a lane the work is in steps, in order. A step starts with the corrective theme for
   that code and then builds the features on it (the "fix first, then build" rule of
   [future-work.md](../future-work.md)). A later step may start only when the earlier one is merged.
3. **Batches.** A release batch takes the next ready step from several lanes. One batch is one minor, or
   fill in a minor that has room.
4. **Where a batch ships.** A batch has no fixed place in the queue. It ships in the first release that
   is open when it is ready: as fill in a Section 1 to 4 minor, or as its own minor after Section 4.
   An earlier section's own rows come first. A batch never delays them.
5. **Patch work.** A corrective theme with no user-visible change is a 1.x patch. It ships in any patch
   release, between minors. Lane H holds only this kind of work.
6. **The contract.** The four tests of [post-1.0-plan.md](../post-1.0-plan.md) apply to every item. A
   corrective item tagged `[bucket: either: ...]` ships only in its 1.x form (a warning, or a reason
   beside the old one). An item that changes output waits for BEHAVIOR-VERSION (0.1.1).
7. **Promotion.** When a step is picked, its feature items get a row in a group file and the backlog
   line becomes a link to the row. A corrective theme becomes one row, not one row per item. The items
   it closes are struck from the area file in the merge that closes them.
8. **Order.** Inside a lane the order is by `needs`, then importance, then size. Between lanes there is
   no order. A user request can move a step earlier.

The master order of [future-work.md](../future-work.md#sequence) still wins: nothing here lands before
the first public release (0.1.0), and work that does not affect speed comes after step 7.

## The lanes

Tags are from the backlogs: importance (H, M, L) and size (S, M, L, XL). "Theme" means a Themes entry
in the named area file of [corrective/](../corrective/).

### Lane A: files and formats (8 items)

Code: readers and writers. Group: [connect](../groups/connect.md).

| Step | Corrective first | Features | Needs |
|---|---|---|---|
| A1 | Test and sentry gaps (file access), for the readers touched | F42 stdin and stdout (M, M) | none |
| A2 | Type and label round trip (engine masking), if 1.8 has not closed it | X-03 Excel (M, M), F05 fixed-width streaming (L, M), FB-001 copybook import (L, M) | none |
| A3 | none | X-05 Delta Lake and Iceberg (M, L), X-04 XML (L, L), F38 metadata preserve (L, M), X-19 metadata scrubbing (L, M) | none |

No user has asked for the A2 and A3 formats. Each waits for a request.

### Lane B: commands and authoring (5 items)

Code: the CLI command layer and the `.decoy` language. Group: [config](../groups/config.md).

| Step | Corrective first | Features | Needs |
|---|---|---|---|
| B1 | none | F18 config composition (M, M) | PIPE-PARAMS (0.1.1) |
| B2 | see placement | F41 expression check (L, S), FB-022 convert suggestions (L, S), F11 output ordering (M, M) | see placement |
| B3 | File size and structure (CLI) | F19 semantic diff and repair (L, L) | none |

### Lane C: scan and detection (3 items)

Code: detectors, profiling and relationship discovery. Group: [scan](../groups/scan.md).

| Step | Corrective first | Features | Needs |
|---|---|---|---|
| C1 | Starter inference and key strategy (init), if 0.1.1 has not closed it | FB-027 relationship discovery from values (H, M) | none |
| C2 | none | X-11 better free-text detection (M, L), FB-025 whole-file profiling aggregates (L, M) | the detector set version (1.12 fill), BEHAVIOR-VERSION |

### Lane D: masking options (12 items)

Code: strategies, Faker sources and keys. Group: [mask](../groups/mask.md).

| Step | Corrective first | Features | Needs |
|---|---|---|---|
| D1 | see placement | FB-009 wider `windowed_date` range (L, S), FB-010 conditional hashing of numbers (L, S), FB-012 sibling reads of the FK key (L, S) | see placement |
| D2 | none | FB-014 cross-job joinable masking (M, M), FB-011 Faker pool snapshot (M, L) | 79b, 83 (0.1.2) for FB-014 |
| D3 | Bucket, top-code and code_set (engine masking), the `code_set` cost fix | HC1-CORPORA (L, M), FB-008 NDC chapter derivation (L, S), F47 healthcare packs (L, L) | none |
| D4 | none | X-08 region disguises and detectors (M, L), F08 coherent free-text identities (M, L), X-13 time-series masking (L, L) | INTL-IDS (1.6) for X-08 |
| D5 | none | FB-013 de-tokenize (M, L) | a product decision on the auth model |

### Lane E: generation (5 items)

Code: the generate route and fit. Group: [generate](../groups/generate.md).

| Step | Corrective first | Features | Needs |
|---|---|---|---|
| E1 | none | X-16 generate from a schema (H, M) | none |
| E2 | Streamed generation memory pricing (generation), if the speed program has not closed it; see placement | FB-019 streamed bounded generation (M, L), FB-038 mixed-job composite FK keys (L, M) | BEHAVIOR-VERSION; see placement |
| E3 | none | X-15 multi-table synthesis (M, XL), X-18 sequential and event synthesis (L, XL) | COPULA (1.7) |

### Lane F: large runs and routes (12 items)

Code: the execution routes. Group: [run](../groups/run.md). This lane starts after the routing program of
Section 1, and after TNR-ROUTES moves the `execution/` package.

| Step | Corrective first | Features | Needs |
|---|---|---|---|
| F1 | see placement | FB-042 resident escape hatch (L, S), SEAM-EXPLAIN (L, M), FB-031 enforced capacity admission (L, S) | see placement |
| F2 | none | FB-034 multi-hop FK chains (M, L), FB-036 bounded reorder for large parents (M, L) | none |
| F3 | none | FB-032 chunk-level resume (L, L), FB-035 FK cycles (L, L), FB-037 nested relationships out of core (L, L) | 85 (0.1.1) for FB-032 |
| F4 | none | FB-039, FB-040, FB-041 (the out-of-core gaps), FB-050 native `text_mask` for partial overlap (L, M) | none |

### Lane G: integrations and the local library (4 items)

Code: sinks, exports and the library. Group: [connect](../groups/connect.md), [library](../groups/library.md).

| Step | Corrective first | Features | Needs |
|---|---|---|---|
| G1 | Library and records (CLI), if 0.1.1 has not closed it | FB-029 user-level library store (L, M), FB-030 local catalog (L, M) | 36 (0.1.1) |
| G2 | none | F40 plugin SDK (M, XL), F50 native masking-policy export (L, L) | the connector SDK leaves the experimental tier |

### Lane H: test and release health (corrective only)

Every step is a 1.x patch and can ship between minors. The steps do not depend on each other, so this
lane can run beside every other lane.

| Step | Theme (area) | Tags |
|---|---|---|
| H1 | Weak assertions and missing cases (tests), with mutation runs for plan compile | M, M |
| H2 | Dev loop and gate tooling (tests) | M, S |
| H3 | Safe-text gate and sentry completeness (leak), the receiver-type fix only; hand-built inputs skip checks (other); license and SBOM gates (release); observability spans and update check (other) | L, S each |

The docs themes "Roadmap and shipped-log rows", "Changelog lines" and "Stale comments and docstrings"
are not steps. They are done in the next roadmap pull request, the next release-notes pass, or on touch.

### Not in a lane (13 items)

- On request only: X-20 document redaction, X-21 DICOM, X-22 OCR, X-23 faces and plates, X-24 audio.
  Each is XL and importance L, and needs a user request and its own plan.
- No step: DELTA-RUNS (H, XL; it waits until a customer asks, decided 2026-12-11), F28 local execution
  node (L, L), X-07 streaming and CDC (L, XL).
- After Section 4: FB-004, F49 and GREENMASK-PARITY need row 86 or a database target.
- From the roadmap (2026-12-25): PATTERN-GEN (M, S) and INIT-EXPLAIN (L, S). No step is set.

## Single notes

Each area file that has themes has a "Single notes" theme (about 150 items in all). These are not steps. Fix a note when
its file is next touched by any step, in any section, or close it as a record.

## First batches (proposal)

A first cut, to show how the lanes combine. The choice is open.

| Batch | Steps | Why together | Earliest place |
|---|---|---|---|
| S5-1 | D1, F1 | The first small masking options with the first route steps. D and F hold 7 of the 16 medium-importance items, but D1 and F1 hold only low-importance ones | see placement for F1; then the first minor after Section 4, or fill |
| S5-2 | A1, B1, C1, E1 | One step from each other lane, with the two H items | after S5-1, or when a user asks |
| S5-3 | D2, F2 | The next step of lanes D and F. Each waits until D1 and F1 are merged | after S5-1 |
| patches | H1, H2, H3 | No user-visible change | any patch release |

Steps not in a batch (A2, A3, B2, B3, C2, D3 to D5, E2, E3, F3, F4, G1 and G2) wait for a later batch
or a user request.

## Corrective themes placed elsewhere

This is the one placement table. Every placed item is here, and no other page repeats a release
number for it (decided 2026-12-11). It holds the items that have a slot before Section 5, the
nine corrective themes placed on 2026-12-11, the themes that ship with an earlier row, and the
prerequisites that lane steps wait for. "Needs first" is the only place that lists a prerequisite.
"Moves with" says what moves together if the slot does not fit.

| Item | Slot | Moves with (fallback) | Needs first |
|---|---|---|---|
| SCAN-DELIMITER warning | a fix release | none | none |
| SCAN-DELIMITER flag, CSV-SOURCE-ENCODING, CSV-TARGET-DIALECT (fill) | 0.1.2 | 0.1.3, the three together (one plan) | none |
| SRC-OUT-COMPARE (FB-020) | 0.1.2 | 0.1.3, with the post-mask comparison theme | Post-mask comparison edge cases (below); Post-scan gate modes and coverage (init) |
| FB-051 | 0.1.2 | 0.1.4, with row 32 (the whole proof part moves as one unit) | rows 29 (0.1.1) and 32 |
| SRC-PREFIX | 0.1.1 (moved from 0.1.2, decided 2026-12-14) | 0.1.2 | row 64 (0.1.1) |
| OPTIONAL-TABLES (fill) | 0.1.2 | 0.1.4 | PIPE-PARAMS (0.1.1) |
| FB-024 | 0.1.3 | none | Command surface and refusal consistency (CLI) |
| FB-023 (fill) | 0.1.3 | none | Command surface and refusal consistency (CLI) |
| FB-055 (fill) | 0.1.3, with L3b and L5b | none | none |
| FB-018 | 1.6 | none | Relational generation rules (below) |
| FB-007 (fill) | 1.6 | none | none |
| FB-033 | 1.8, as a row | none | none |
| FB-054 (fill) | 1.8 | none | none |
| Signing keys and upgrade path (release) | the Windows release or the release before it | none | none |
| Contract, strategy and reference pages behind the code (docs) | the launch documentation update, step 3b | none | none |
| Text splice kernel limits (engine native) | the speed program, before the final benchmark sweep | none | none |
| Sentry scanners miss aliases and dynamic forms (tests) | fix release fill, beside the TNR rows | none | none |
| Exception context and frame locals (leak) | fix release fill | none | none |
| Shared refusal builders (leak) | fix release fill | none | none |
| Post-mask comparison edge cases (other) | 0.1.2 (order: Post-mask comparison edge cases goes before FB-020) | 0.1.3, with SRC-OUT-COMPARE | none |
| Relational generation rules (generation) | 1.6 (order: Relational generation rules goes before X-15 and FB-038) | none | none |
| Pointers to other lists (other) | the next roadmap pull request | none | none |
| Nested rules and strategy sites (engine masking) | with 82-E3b (0.1.1 fill) (order: Nested rules and strategy sites goes before 82, 82-E3b and NESTED-JSON-NATIVE) | wherever 82-E3b goes | none |
| FB-009 (lane step D1) | Section 5 | none | Date range, sentinel and date edge cases (engine masking) |
| FB-012 (lane step D1) | Section 5 | none | Formula and expression engine (engine masking) |
| F41 (lane step B2) | Section 5 | none | Formula and expression engine (engine masking) |
| FB-022 (lane step B2) | Section 5 | none | `.decoy` language and convert (CLI); Starter inference and key strategy (init) |
| FB-038 (lane step E2) | Section 5 | none | Relational generation rules; BEHAVIOR-VERSION |
| Lane step F1 (FB-042, SEAM-EXPLAIN, FB-031) | Section 5 | none | TNR-ROUTES; SEAM-REASONS (it can slip to 1.6); Test proof gaps (engine native) |
| Formula and expression engine (engine masking) | with the EXPR-ENGINE row (order: goes before GEN-EXPR-ENGINE, F41 and FB-012) | none | none |
| Starter inference and key strategy (init) | 0.1.1 and 0.1.2 | none | none |
| Flaky tests and shared-runner effects (tests) | before everything, Section 1 | none | none |
| Route choice, hazard and evidence labels; companion presence; Rust crate hygiene; thread budget (engine native) | the routing and speed program, Section 1 (order: Rust crate hygiene goes before KEYED-ID-NATIVE and RUST-DATE-TEXT add more kernels) (order: Route choice, hazard and evidence labels goes before PER-COLUMN-ROUTING-S2, UNIFIED-MULTI-TABLE, FK-CHUNKED-NATIVE and CHUNK-PARALLEL) | none | none |
| Draw sites and determinism; streamed generation memory pricing (generation) | the generate speed catalog, Section 1 (order: Streamed generation memory pricing and parity goes before FB-019 and the generation speed rows) | none | none |
| Bench and release-check tooling (performance) | before the final benchmark sweep | none | none |
| Windows and odd filesystems (file access) | the Windows release | none | none |
| Command surface and refusal consistency; library and records; `.decoy` language and convert (CLI) | 0.1.1 (order: Library and records goes before 36, 30, 38, 42, FB-029 and FB-030) (order: `.decoy` language and convert goes before LANG-SIDECAR and FB-022) (order: Command surface and refusal consistency goes before PIPE-PARAMS, 85, FB-023 and FB-024) | none | none |
| Delivery journal, publish and commit; cloud clients (file access) | 0.1.1 (order: Delivery journal, publish and commit goes before 61b, 85, CLOUD-CHUNKED, VAULT-STREAM, FB-004 and 86) (order: Cloud clients goes before 64, 87, FB-003 and CLOUD-CHUNKED) | none | none |
| Date range, sentinel and date edge cases (engine masking) | RUST-DATE-TEXT, 0.1.1 (order: Date range, sentinel and date edge cases goes before RUST-DATE-TEXT, DATE-ENTITY, OOC-DATE-BUCKET and FB-009) | none | none |
| User names and paths in messages (leak) | 0.1.1 and 0.1.3 (order: User names and paths in messages goes before any row that adds reason codes (61b, 85, 81)) | none | none |
| Starter inference; rule files; scan set and saved-scan format (init) | 0.1.1 and 0.1.2 (order: Scan set and saved-scan format goes before 29 and 30) (order: Starter inference and key strategy goes before INIT-RULES, FB-022 and FB-027) | none | none |
| Vault, tokenize and key handling (engine masking) | 0.1.2, and before TOKENIZE-BATCH if that is picked for the speed program (order: Vault, tokenize and key handling goes before VAULT-STREAM, TOKENIZE-CHUNKED, TOKENIZE-BATCH, TOKEN-VAULT-MAC, 79b and CLIENT-KEYS) | none | none |
| Post-scan gate modes and coverage (init) | 0.1.2 (order: Post-scan gate modes and coverage goes before 31, 80, 32 and FB-020) | none | none |
| Scratch arena lifecycle and reclaim (file access) | 0.1.3 (order: Scratch arena lifecycle and reclaim goes before 58b, 74b and 38) | none | none |
| Release build script hardening; installer, doctor and update check (release) | 0.1.3 (order: Release build script hardening goes before 90a reuses the script) | none | none |
| Fit quality and snapshot shape (generation) | 1.6 (order: Fit quality and snapshot shape goes before 24qb, COPULA, HC5-FIT-CLI and FB-016) | none | BEHAVIOR-VERSION (0.1.1), for the fixes that change output |
| Type and label round trip (engine masking) | 1.8 (order: Type and label round trip goes before NESTED-NATIVE and AVRO-ORC) | none | none |
| Structure and maintainability program (other); engine seam and private imports (CLI); flat test folders (tests) | the TNR rows and STRUCTURE-REVIEW | none | none |
| QA harness (tests) | the QA program | none | none |

Where a lane step names one of these themes, it says "see placement". The earlier release owns the
theme. The step only checks that it is closed.

## Open points

1. The counts come from matching ids against the section files. Confirm each item when its step is
   picked.
2. The corrective area files have 12 items tagged `[bucket: 1.x minor]` and 36 tagged `[bucket: either: ...]`.
   They have not been read one by one. Some are user-visible and may belong in a minor.
3. FB-052 (progress events on the chunked mask route) looks covered by the 0.1.1 plan
   (plan item PG1 of the 0.1.1 production pipelines plan). Confirm, then link the backlog line to it.
4. Six placed feature items have no row in a group file yet: FB-051, FB-024, FB-023, FB-018, FB-007 and
   FB-033. Each gets a row when its minor is planned.
5. Whether a Section 5 batch gets its own minor number, or is always fill until Section 4 is done.
