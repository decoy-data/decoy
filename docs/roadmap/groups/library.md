# Local record library

Status: current

Part of the roadmap: [ROADMAP.md](../../ROADMAP.md). Path shorthand (`E:`, `C:`, `P:`, vault) is defined there.

Rows keep their number from the pre-split track. A row number or section number that is not in a group file is a closed row (see the [shipped log](../../RECENTLY-SHIPPED.md) for the last 30 days, or the [log at the history tag](https://github.com/decoy-data/decoy/blob/docs-history-2026-12/docs/RECENTLY-SHIPPED.md) for older ones) or an old section in the roadmap snapshot of 2026-11-18 (behind the history tag).

## 0.1.0

Blocks the 0.1.0 release.

None. Row 36 moved to 0.1.1 (decided 2026-11-22).

## Later (1.x)

Additive. Not scheduled until a 1.x release picks it up.

| # | Item | Repo | State | Branch, plan or handoff | After |
|---|---|---|---|---|---|
| 36 | 0.1.1. L2-cli: scan snapshots on the library (~380 lines; replaces SCAN-MULTI S1d) | CLI | MERGED (CLI #595, 2026-12-10): `decoy scan --save` keeps a scan record in the library (plan section 8). Moved from 0.1.0 (decided 2026-11-22) | `C:docs/plans/2026-12-10-1-1-production-pipelines.md` | none |
| 38 | L3b-cli: sample-run records and scratch lifecycle (~450 lines); three OS lanes | CLI | Plan passed 2026-11-06; the CSV reader, REG-RENUMBER and L1a (engine 0.20.0, first pinned by CLI #164) are in place; NOT STARTED. L1c and SAMPLE are closed, so nothing in After is open | LIB plan `C:docs/plans/2026-11-05-local-record-library.md` on `C:plan/local-record-library` | L1c; SAMPLE (both closed) |
| 42 | L5b-cli: job logs (~500 lines); three OS lanes | CLI | Plan passed 2026-11-06; the CSV reader, REG-RENUMBER and L1a (engine 0.20.0, first pinned by CLI #164) are in place; NOT STARTED. L3a is merged (CLI #309, #367), so nothing in After is open | LIB plan `C:docs/plans/2026-11-05-local-record-library.md` on `C:plan/local-record-library` | L3a (merged) |
| REPORT-LIBRARY | 1.x. `decoy report` reads evidence from the record library. A default run stores its evidence in `.decoy/library`, but `decoy report show sha256:...` fails with "evidence file not found" and its hint says to run again with `--evidence-out`. The report subcommands that take an evidence file (`show`, `render`, `verify`, `diff`) also accept a library id or ref, and the run card names the command that shows the stored record. Found by the CLI feature-gap review, decided 2026-12-09 | CLI | NOT STARTED. No plan yet | none | none |

### Candidates with no plan yet

Non-breaking ideas, so 1.x by rule. A candidate becomes a row in the table above when a release picks it up.

| Item | Source | Why it does not break |
|---|---|---|
| User-level library store (LIB Q7) | Post-V1 on demand (old list) | New location for the library; the project library is unchanged. |
| 15 Local catalog of scans, runs and evidence | DuckDB opportunities (vault `v2/duckdb/`, platform `plan/v2-duckdb-plans`) | New local store. |

## Maintenance

No user-visible change. Merges at any time and never gates a release.

None.

## Notes carried from the track

LIB plan: `C:docs/plans/2026-11-05-local-record-library.md` on CLI branch `plan/local-record-library`
`6b50e72` (revision 2 records the decided answers); review fixes were in progress. Four
retention classes under one project root `.decoy/`; `decoy run` writes records by default
(`--no-library` turns it off).

The L4a and L4b command split above is this roadmap's reading of the plan changes; the plan's next
revision is the authority.
