# 1.x Section 4: Later

Status: plan

The per-release detail of Section 4. The overview, the section tables and the rules are in
[releases-1x.md](../releases-1x.md#release-schedule).

## Database write-back and application-ready databases

| Row or item | Group | What is left | Slices |
|---|---|---|---|
| 86 F01 | [connect](../groups/connect.md) | E1 onward, with the watchdog design (decision 4). Was 1.11. 86-E0 still merges as a record when a merge is allowed | about 7 |
| DuckDB 12 (write-back) | platform `plan/v2-duckdb-plans` (WAREHOUSE.3) | was fill in 0.1.5 | not sized |

Depends on: 0.1.5 (64b, the Postgres CI lane).

## The platform restart

Platform V1 restarts here, with WAREHOUSE.2, the platform half of the warehouse work. The rows for the
restart are in [platform-parked.md](../platform-parked.md).

## The pool (after Section 3)

Every other candidate waits here. Pick each next theme on evidence: a user asked, it unblocks other
rows, or it is cheap next to work in flight.

| Theme | Candidates | Groups |
|---|---|---|
| Multi-client database refresh (decided 2026-12-09) | Row DELTA-RUNS (unscheduled). Two more rows have slots, listed under the table. The other rows of the scenario now have a release: PIPE-PARAMS (0.1.1), CLIENT-KEYS (0.1.2), DRIFT-LIGHT (0.1.2), CLOUD-CHUNKED (0.1.4). The scenario also uses 64 (0.1.1), 85 (0.1.1), 29 (0.1.1), 79b and 83 (0.1.2), 30 and 32 (0.1.2), 90a (0.1.3), 64b and DB-NEXT (0.1.5, SQL Server is the database this scenario needs), 87 (1.8), 80 (1.12) and CHUNK-PARALLEL (speed program). | [config](../groups/config.md), [mask](../groups/mask.md), [connect](../groups/connect.md), [scan](../groups/scan.md), [run](../groups/run.md) |
| Larger-than-memory runs | OOC-QUARANTINE and OOC-DATE-BUCKET (candidates for the speed program; FK-CHUNKED-HASH-CHILD moved into the routing program), route-coverage phase 2, chunk-level resume, multi-hop FK chains, FK cycles, bounded reorder, nested relationships out of core, the mixed-job deferrals, F05, F42. VAULT-STREAM moved to 0.1.3 (decided 2026-12-31) and TOKENIZE-CHUNKED to 0.1.4 | [mask](../groups/mask.md), [run](../groups/run.md), [connect](../groups/connect.md) |
| File formats | X-02 to X-05, F03 | [connect](../groups/connect.md) |
| Streams | X-07 | [run](../groups/run.md) |
| Masks and detectors | the rest of X-08 (region disguises, detectors), the rest of X-10 and X-13, F47, F50, cross-job joinable masking, `when:` hashing of number columns, `windowed_date` range, the Faker pool snapshot, value-based FK discovery (the temporal and decimal Faker sources, FB-007, are placed, see the [placement table](section-5.md#corrective-themes-placed-elsewhere)) | [mask](../groups/mask.md), [scan](../groups/scan.md) |
| Synthesis | X-15 to X-18 (the built part of X-17 is EDGE-CASES.1), dirty output on the mixed route (generate columns on a masked table, FB-018, is placed, see the [placement table](section-5.md#corrective-themes-placed-elsewhere)) | [generate](../groups/generate.md) |
| Authoring tools | F18, F19, F41 (sample preview and dry run, FB-024, is placed, see the [placement table](section-5.md#corrective-themes-placed-elsewhere)) | [config](../groups/config.md), [run](../groups/run.md) |
| Integrations and extension | F49, F40 and X-25 (the plugin SDK), SEAM-EXPLAIN | [connect](../groups/connect.md), [mask](../groups/mask.md), [run](../groups/run.md) |
| Documents and media | X-19 to X-24 | [mask](../groups/mask.md), [connect](../groups/connect.md) |
| Local library | the user-level store, the local catalog | [library](../groups/library.md) |

OPTIONAL-TABLES and SRC-PREFIX are placed, see the [placement table](section-5.md#corrective-themes-placed-elsewhere).

The plugin SDK builds on custom providers and the connector SDK, which 0.1.0 labels experimental (row
EXPERIMENTAL-TIER). A 1.x minor may reshape that surface. The minor where the connector SDK leaves
the experimental tier is to decide (0.1.3 policy items).

STRUCTURE-REVIEW is the last 1.x item. It grades what is left after the TNR rows and lists the 2.0
items ([health](../groups/health.md)).

## 2.0

2.0 is not a feature release. The 0.1.0 rows that settle every known break before the freeze are 24zi,
24zj, 24zk, FREEZE-SURFACE, FREEZE-OUTPUT, FAKER-MIGRATE and EXPERIMENTAL-TIER. The items that are 1.x
only if built a named way, and the surfaces fixed for the life of 1.x, are in
[2.0-holding.md](../2.0-holding.md). [releases-1x.md](../releases-1x.md) added HC1-CORPORA and WIDE-SIGNATURES there (carried from
#321). Nothing in this program is 2.0: INTL-IDS.3 is a 1.x item in 1.6, subject to the compatibility
check in [Flagged items](../releases-1x.md#flagged-items), and COPULA.4 is not needed because the standalone copula
model is kept (decision 5).
