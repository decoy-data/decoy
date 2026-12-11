# Handoff: backlog items placed in 1.x, and the new Section 5

Status: current. Written 2026-12-11. For the owner, the orchestrator and any planner who picks the next
1.x rows. It explains what this branch changes in the roadmap, why, and what is still open.

Branch: `claude/nice-bohr-qxhqx7`. Docs only. No code, no plan file and no test changed.

## In one page

- The 1.x schedule now has five sections. Section 5, "Backlog releases", is new. Section 4 is not
  changed.
- Before Section 5 was planned, the backlog items that deserve an earlier place moved into the 1.x
  releases: 11 feature items and 9 corrective themes (owner, decided 2026-12-11).
- Section 5 holds what is left: 51 feature items in eight lanes, 11 feature items with no lane, and 10
  corrective themes. Nothing in it is urgent.
- Section 5 is a way to release, not a list of minors. No Section 5 release is called.

## Why

On 2026-12-11 the two backlogs came into the repo: 210 feature items and 1069 corrective items. The
schedule said where the rows with a release go. It did not say how the other items reach a release.

The review found three groups:

1. About 120 of the 210 feature items already had a release in Sections 1 to 3 or the speed program.
2. Most corrective themes come "before" a row that has a release, so they ship with that row.
3. A few items had high importance or were small and had no release. These were the wrong things to
   leave in a backlog section.

So the work went in this order: place group 3 in the releases, then plan what is left as Section 5.

## What moved

Feature items:

| Item | Was | Now |
|---|---|---|
| SCAN-DELIMITER, the warning | 1.x, no release | a 1.0.x patch (a stderr warning is not a contract change) |
| SCAN-DELIMITER, the flag | 1.x, no release | 1.2 as fill, 1.3 if 1.2 does not fit |
| CSV-SOURCE-ENCODING | 1.x, no release | 1.2 as fill, 1.3 if 1.2 does not fit |
| CSV-TARGET-DIALECT | 1.x, no release | 1.2 as fill, 1.3 if 1.2 does not fit |
| SRC-OUT-COMPARE (was FB-020) | no release | 1.2, the proof minor; 1.3 if 1.2 does not fit |
| FB-051 multi-table drift baseline in CI | no release | 1.2, right after row 32 |
| OPTIONAL-TABLES | the pool | 1.2 as fill, 1.4 if 1.2 does not fit |
| FB-024 dry run and sample preview | no release | 1.3 |
| FB-023 helper commands | no release | 1.3 as fill |
| FB-018 generate columns on a masked table | no release | 1.6 |
| FB-007 temporal and decimal Faker sources | no release | 1.6 as fill |
| FB-033 subset from non-Parquet sources | fill in 1.8 | a row in 1.8 |

Corrective themes:

| Theme (area) | Now |
|---|---|
| Signing keys and upgrade path (release) | 1.0.1 or the patch before it |
| Contract, strategy and reference pages behind the code (docs) | the launch documentation update, step 3b |
| Text splice kernel limits (engine native) | the speed program, before the final benchmark sweep |
| Sentry scanners miss aliases and dynamic forms (tests) | 1.0.x fill, beside the TNR rows |
| Exception context and frame locals (leak) | 1.0.x patch fill |
| Shared refusal builders (leak) | 1.0.x patch fill |
| Post-mask comparison edge cases (other) | 1.2, before SRC-OUT-COMPARE |
| Relational generation rules (generation) | 1.6, before FB-018 |
| Pointers to other lists (other) | the next roadmap pull request |

Not moved: X-16, FB-027 and DELTA-RUNS. The decision of 2026-12-11 that they come later stands.

## How Section 5 works

The full text is in [`../roadmap/releases-1x/section-5.md`](../roadmap/releases-1x/section-5.md).

- A **lane** is one area of the code. Two lanes do not edit the same files, so they can be built at the
  same time.
- A **step** is the next piece of a lane: the corrective theme for that code first, then the features
  built on it.
- A **batch** takes the next ready step from several lanes. A batch ships as fill in an earlier minor
  that has room, or as its own minor after Section 4. It never delays a row of Sections 1 to 4.
- A corrective theme with no user-visible change is a patch and ships between minors.

| Lane | Area | Feature items |
|---|---|---|
| A | Files and formats | 8 |
| B | Commands and authoring | 6 |
| C | Scan and detection | 3 |
| D | Masking options | 12 |
| E | Generation | 5 |
| F | Large runs and routes | 12 |
| G | Integrations and the local library | 5 |
| H | Test and release health (corrective only) | 0 |

Lanes D and F hold almost half of the items, so the first real Section 5 minor would come from them.

## What is where

| You want | Go to |
|---|---|
| The Section 5 plan: lanes, steps, batches | [`../roadmap/releases-1x/section-5.md`](../roadmap/releases-1x/section-5.md) |
| The five sections in one table | [`../roadmap/releases-1x.md`](../roadmap/releases-1x.md#release-schedule), [`../roadmap/post-1.0-plan.md`](../roadmap/post-1.0-plan.md) |
| The two decisions of 2026-12-11 | [`../roadmap/decisions.md`](../roadmap/decisions.md): "backlog items get release slots" and "Section 5, backlog releases" |
| Where each moved item now sits | [`section-1.md`](../roadmap/releases-1x/section-1.md) (1.0.x and the speed program), [`section-2.md`](../roadmap/releases-1x/section-2.md) (1.2, 1.3), [`section-3.md`](../roadmap/releases-1x/section-3.md) (1.6, 1.8) |
| The release of a backlog item | its line in [`../roadmap/feature-backlog.md`](../roadmap/feature-backlog.md) ("planned for ...") |
| The place of a corrective theme | its Themes entry in [`../roadmap/corrective/`](../roadmap/corrective/) ("Placed 2026-12-11: ...") |

## Files changed

- New: `roadmap/releases-1x/section-5.md`, this handoff.
- Schedule: `roadmap/releases-1x.md`, `roadmap/releases-1x/section-1.md`, `section-2.md`, `section-3.md`,
  `roadmap/post-1.0-plan.md`, `ROADMAP.md`.
- Rows: `roadmap/groups/connect.md`, `scan.md`, `trust.md`, `config.md` (the release text of five rows).
- Backlogs: `roadmap/feature-backlog.md`, `roadmap/corrective-backlog.md` and seven area files in
  `roadmap/corrective/` (release, docs, engine-native, tests, leak, other, generation).
- Records: `roadmap/decisions.md`, `roadmap/future-work.md` (decision 7).

Not changed: `roadmap/releases-1x/section-4.md`.

## Limits of this pass

- The counts come from matching ids against the section files. They are a first pass.
- Minors were not re-sized. 1.2 now has ten rows with no size, and it already had fallbacks to 1.3 and
  1.4. Size it before the release is called.
- The 17 corrective items tagged `[bucket: 1.x minor]` and the 38 tagged `[bucket: either: ...]` were
  not read one by one.
- No test was run. The one sentry that reads the roadmap
  (`tests/sentry/release/test_retired_name_residual.py`) could not start in the session, because
  `hypothesis` was not installed. CI must run it.

## Open points

1. Six placed items have no row in a group file yet: FB-051, FB-024, FB-023, FB-018, FB-007 and FB-033.
   Each gets a row when its minor is planned.
2. FB-052 (progress events on the chunked mask route) looks covered by the 1.1 plan, PG1. Confirm, then
   link the backlog line.
3. Which Section 5 batch goes first, and whether a batch ever gets its own minor number before Section 4
   is done.
4. The A2 and A3 formats (Excel, XML, Delta Lake, Iceberg) have no user request. They could move to "on
   request only".
