# 1.x Section 5: Backlog releases

Status: plan

The release plan for the two backlogs: [feature-backlog.md](../feature-backlog.md) and
[corrective-backlog.md](../corrective-backlog.md). The overview, the section tables and the rules are in
[releases-1x.md](../releases-1x.md#release-schedule). Started 2026-12-11 as a planner's first pass. No
release is called and no row has moved.

Owner, 2026-12-11: work both backlogs, slot each item where it makes sense, and group the items so that
the work flows and can run in parallel.

## What this section holds

Section 5 holds the backlog work that Sections 1 to 4 do not place:

- feature items with no release slot (about 90 of the 210), and
- corrective themes that no scheduled row needs first (about 20 of the 75 themes).

It does not hold:

- A feature item with a release. It stays in its minor.
- A corrective theme with a "Do it before" row in Sections 1 to 4. It ships with that row. The list is
  in [Themes that ship with an earlier section](#themes-that-ship-with-an-earlier-section).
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
   beside the old one). An item that changes output waits for BEHAVIOR-VERSION (1.1).
7. **Promotion.** When a step is picked, its feature items get a row in a group file and the backlog
   line becomes a link to the row. A corrective theme becomes one row, not one row per item. The items
   it closes are struck from the area file in the merge that closes them.
8. **Order.** Inside a lane the order is by `needs`, then importance, then size. Between lanes there is
   no order. A user request can move a step earlier.

The master order of [future-work.md](../future-work.md#sequence) still wins: nothing here lands before
1.0.0, and work that does not affect speed comes after step 7.

## The lanes

Tags are from the backlogs: importance (H, M, L) and size (S, M, L, XL). "Theme" means a Themes entry
in the named area file of [corrective/](../corrective/).

### Lane A: files and first run

Code: readers, writers and the scan inputs. Group: [connect](../groups/connect.md), [scan](../groups/scan.md).

| Step | Corrective first | Features | Needs |
|---|---|---|---|
| A1 | none | CSV-SOURCE-ENCODING (H, S), SCAN-DELIMITER (M, S), CSV-TARGET-DIALECT (M, S) | none |
| A2 | Test and sentry gaps (file access), for the readers touched | FB-033 subset from CSV (H, M), F42 stdin and stdout (M, M) | none |
| A3 | Type and label round trip (engine masking), if 1.8 has not closed it | X-03 Excel (M, M), F05 fixed-width streaming (L, M), FB-001 copybook import (L, M) | none |
| A4 | none | X-05 Delta Lake and Iceberg (M, L), X-04 XML (L, L), F38 metadata preserve (L, M), X-19 metadata scrubbing (L, M) | none |

### Lane B: commands and authoring

Code: the CLI command layer and the `.decoy` language. Group: [config](../groups/config.md), [run](../groups/run.md).

| Step | Corrective first | Features | Needs |
|---|---|---|---|
| B1 | Command surface and refusal consistency (CLI), if 1.1 has not closed it | FB-024 dry run and sample preview (H, M), FB-052 progress events on the chunked route (M, S), FB-023 helper commands (M, S) | none |
| B2 | none | OPTIONAL-TABLES (M, M), F18 config composition (M, M) | PIPE-PARAMS (1.1) |
| B3 | Formula and expression engine (engine masking), if EXPR-ENGINE has not closed it | F41 expression preview (L, S), FB-022 convert suggestions (L, S), F11 output ordering (M, M) | none |
| B4 | File size and structure (CLI) | F19 semantic diff and repair (L, L), FB-055 hard-link layout identity (L, M) | none |

### Lane C: trust and leak safety

Code: the post-mask comparison, reasons and error text. Group: [trust](../groups/trust.md).

| Step | Corrective first | Features | Needs |
|---|---|---|---|
| C1 | Post-mask comparison edge cases (other) | SRC-OUT-COMPARE, was FB-020 (H, M) | the post-scan gate theme (1.2) |
| C2 | Exception context and frame locals (leak); shared refusal builders (leak) | none: corrective only | none |
| C3 | Safe-text gate and sentry completeness (leak), the receiver-type fix only | FB-031 enforced capacity admission (L, S), FB-021 support bundle as Parquet (L, S) | 70 (1.11) for FB-021 |

### Lane D: scan and detection

Code: detectors, profiling and relationship discovery. Group: [scan](../groups/scan.md).

| Step | Corrective first | Features | Needs |
|---|---|---|---|
| D1 | Starter inference and key strategy (init), if 1.1 has not closed it | FB-027 relationship discovery from values (H, M), FB-051 multi-table drift baseline in CI (M, S) | 29 (1.1), 32 (1.2) for FB-051 |
| D2 | none | X-11 better free-text detection (M, L), FB-025 whole-file profiling aggregates (L, M) | FB-028 (1.12 fill), BEHAVIOR-VERSION |

### Lane E: masking options

Code: strategies, Faker sources and keys. Group: [mask](../groups/mask.md).

| Step | Corrective first | Features | Needs |
|---|---|---|---|
| E1 | none | FB-007 temporal and decimal Faker sources (M, S), FB-009 wider `windowed_date` range (L, S), FB-010 conditional hashing of numbers (L, S), FB-012 sibling reads of the FK key (L, S) | none |
| E2 | none | FB-014 cross-job joinable masking (M, M), FB-011 Faker pool snapshot (M, L) | 79b, 83 (1.2) for FB-014 |
| E3 | Bucket, top-code and code_set (engine masking), the `code_set` cost fix | HC1-CORPORA (L, M), FB-008 NDC chapter derivation (L, S), F47 healthcare packs (L, L) | none |
| E4 | none | X-08 region disguises and detectors (M, L), F08 coherent free-text identities (M, L), X-13 time-series masking (L, L) | INTL-IDS (1.6) for X-08 |
| E5 | none | FB-013 de-tokenize (M, L) | an owner decision on the auth model |

### Lane F: generation

Code: the generate route and fit. Group: [generate](../groups/generate.md).

| Step | Corrective first | Features | Needs |
|---|---|---|---|
| F1 | Relational generation rules (generation) | FB-018 generate columns on a masked table (M, M), X-16 generate from a schema (H, M) | none |
| F2 | Streamed generation memory pricing (generation), if the speed program has not closed it | FB-019 streamed bounded generation (M, L), FB-038 mixed-job composite FK keys (L, M) | BEHAVIOR-VERSION |
| F3 | none | X-15 multi-table synthesis (M, XL), X-18 sequential and event synthesis (L, XL) | COPULA (1.7) |

### Lane G: large runs and routes

Code: the execution routes. Group: [run](../groups/run.md). This lane starts after the routing program of
Section 1, and after TNR-ROUTES moves the `execution/` package.

| Step | Corrective first | Features | Needs |
|---|---|---|---|
| G1 | Test proof gaps (engine native); text splice kernel limits (engine native) | FB-042 resident escape hatch (L, S), SEAM-EXPLAIN (L, M) | SEAM-REASONS |
| G2 | none | FB-034 multi-hop FK chains (M, L), FB-036 bounded reorder for large parents (M, L) | none |
| G3 | none | FB-032 chunk-level resume (L, L), FB-035 FK cycles (L, L), FB-037 nested relationships out of core (L, L) | 85 (1.1) for FB-032 |
| G4 | none | FB-039, FB-040, FB-041 (the out-of-core gaps), FB-050 native `text_mask` for partial overlap (L, M) | none |

DELTA-RUNS (H, XL) and F28 (L, L) are not in a step. DELTA-RUNS waits until a customer asks (decided
2026-12-11).

### Lane H: tests, docs and release health

Corrective only. Every step is a 1.x patch and can ship between minors. The steps do not depend on each
other, so this lane can run beside every other lane.

| Step | Theme (area) | Tags |
|---|---|---|
| H1 | Contract, strategy and reference pages behind the code (docs): generate the tables from the registries | H, M |
| H2 | Signing keys and upgrade path (release) | H, M |
| H3 | Sentry scanners miss aliases and dynamic forms (tests): one shared AST scan helper | M, L |
| H4 | Weak assertions and missing cases (tests), with mutation runs for plan compile | M, M |
| H5 | Dev loop and gate tooling (tests); license and SBOM gates (release); observability spans and update check (other) | M to L, S |
| H6 | Pointers to other lists (other): fold the four finding notes into the corrective list | M, S |

The docs themes "Roadmap and shipped-log rows", "Changelog lines" and "Stale comments and docstrings"
are not steps. They go in the next roadmap pull request, the next release notes pass, or on touch.

### Lane I: integrations and the local library

Code: sinks, exports and the library. Group: [connect](../groups/connect.md), [library](../groups/library.md).

| Step | Corrective first | Features | Needs |
|---|---|---|---|
| I1 | none | FB-006 job-outcome notifications (L, S), FB-002 SFTP host-key pinning (L, S), FB-054 readable-sink protocol (L, M) | 87 (1.8) for FB-002 |
| I2 | Library and records (CLI), if 1.1 has not closed it | FB-029 user-level library store (L, M), FB-030 local catalog (L, M) | 36 (1.1) |
| I3 | none | F40 plugin SDK (M, XL), F50 native masking-policy export (L, L) | the connector SDK leaves the experimental tier |

Database items that need row 86 or a database target (FB-004, F49, GREENMASK-PARITY) follow Section 4
and are not placed here. X-07 streaming and CDC (L, XL) is not in a step.

### On request only

Documents and media: X-20 document redaction, X-21 DICOM, X-22 OCR, X-23 faces and plates, X-24 audio.
Each is XL and importance L. None is in a lane. Each needs a user request and its own plan.

## Single notes

Each area file has a "Single notes" theme (about 150 items in all). These are not steps. Fix a note when
its file is next touched by any step, in any section, or close it as a record.

## First batches (proposal)

A first cut, to show how the lanes combine. The owner picks.

| Batch | Steps | Why together | Earliest place |
|---|---|---|---|
| S5-1 | A1, B1, C1, H1 | The wave 1 items that have no release. Four lanes, no shared files. Real CSV files load, a user sees output before a full run, and can check an output for leaks | fill in 1.1 or 1.2 |
| S5-2 | A2, D1, E1, F1, H2 | The other H items (FB-033, FB-027, X-16) with the small masking options | fill in Section 2, or the first minor after Section 4 |
| S5-3 | B2, C2, G1, G2, H3 | Config for many clients, the leak themes, and the first route steps after the routing program | after Section 3 |

Steps not in a batch (A3, A4, B3, B4, C3, D2, E2 to E5, F2, F3, G3, G4, H4 to H6, I1 to I3) wait for a
later batch.

## Themes that ship with an earlier section

These corrective themes are not Section 5 work. Each one comes before a row that already has a release,
so it ships with that row ([future-work.md](../future-work.md#top-corrective-themes-in-order)).

| Theme (area) | Ships with |
|---|---|
| Flaky tests and shared-runner effects (tests) | before everything, Section 1 |
| Route choice, hazard and evidence labels; companion presence; Rust crate hygiene; thread budget (engine native) | the routing and speed program, Section 1 |
| Draw sites and determinism; streamed generation memory pricing (generation) | the generate speed catalog, Section 1 |
| Bench and release-check tooling (performance) | before the final benchmark sweep |
| Windows and odd filesystems (file access) | 1.0.1 |
| Command surface and refusal consistency; library and records; `.decoy` language and convert (CLI) | 1.1 |
| Delivery journal, publish and commit; cloud clients (file access) | 1.1 |
| Date range, sentinel and date edge cases (engine masking) | RUST-DATE-TEXT, 1.1 |
| User names and paths in messages (leak) | 1.1 and 1.3 |
| Starter inference; rule files; scan set and saved-scan format (init) | 1.1 and 1.2 |
| Vault, tokenize and key handling (engine masking) | 1.2 |
| Post-scan gate modes and coverage (init) | 1.2 |
| Scratch arena lifecycle and reclaim (file access) | 1.3 |
| Release build script hardening; installer, doctor and update check (release) | 1.3 |
| Fit quality and snapshot shape (generation) | 1.6 |
| Type and label round trip (engine masking) | 1.8 |
| Nested rules and strategy sites (engine masking) | 1.13 |
| Structure and maintainability program (other); engine seam and private imports (CLI); flat test folders (tests) | the TNR rows and STRUCTURE-REVIEW |
| QA harness (tests) | the QA program |

Where a lane step above names one of these themes, it says "if ... has not closed it". The earlier
release owns the theme. The step only checks that it is closed.

## Open points

1. Which batch goes first, and whether S5-1 rides as fill in 1.1 or 1.2 or waits.
2. Whether a Section 5 minor gets its own number or a batch is always fill until Section 4 is done.
3. The first-pass counts ("about 90", "about 20") come from matching ids against the section files.
   Confirm each item when its step is picked.
