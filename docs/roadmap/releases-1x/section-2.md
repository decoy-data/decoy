# 1.x Section 2: Enterprise ready (about 0.1.2 to 0.1.5)

Status: plan

The per-release detail of Section 2. The overview, the section tables and the rules are in
[releases-1x.md](../releases-1x.md#release-schedule).

## 0.1.2: secrets, keys and proof

Theme: a security review asks where the keys are, who can read them, and what proves what a run did.

| Row or item | Group | What is left | Slices |
|---|---|---|---|
| 83 F13 external adapters | [mask](../groups/mask.md) | NOT STARTED. The engine has the F13 preflight and a HashiCorp Vault KV v2 adapter. The CLI scheme allowlist must also admit `vault:`. Then AWS and GCP Secret Manager and Azure Key Vault | about 4 |
| WHOLE-COLUMN-PREPASS | [run](../groups/run.md) | memory work: shuffled columns, sums, grouped values and ZIP groups without the whole table in memory (decided 2026-12-31) | about 4 |
| 79b F09 rotation and remap | [mask](../groups/mask.md) | stays in 0.1.2; CLIENT-KEYS needs its `key_version` | about 4 |
| RUN-PARAMS | [config](../groups/config.md) | dated input and output paths for scheduled jobs, on the `params` mechanism that PIPE-PARAMS builds in 0.1.1 (moved to 0.1.1, decided 2026-12-11); CLIENT-KEYS reads its secret name from a parameter | not sized |
| CLIENT-KEYS | [mask](../groups/mask.md) | one mask key per client; no plan | not sized |
| TOKEN-VAULT-MAC | [mask](../groups/mask.md) | keyed MAC and optional encryption at rest (decided 2026-11-24); a new stored-format tag beside the reader for the current format | not sized |
| Crypto inventory | [releases-1x.md](../releases-1x.md) (docs) | one page: each primitive, where Decoy uses it, its standard and its validation status. It is an inventory, not a FIPS 140 validation | docs |
| 72 F33 | [trust](../groups/trust.md) | C1a and C1b (CLI verification) and the release slice that repins the certified stack. No engine route writes a signed bundle yet, so a signing producer is still missing. Plan the producer before the release calls its evidence signed | 3, plus the producer (not sized) |
| 30 SCAN-LIB and 32 DRIFT | [scan](../groups/scan.md) | moved with DRIFT-LIGHT, which needs row 32; row 32 needs row 30 | about 4 |
| DRIFT-LIGHT | [scan](../groups/scan.md) | local inputs first; cloud inputs wait for row 87 (1.8) | not sized |
| SRC-OUT-COMPARE | [trust](../groups/trust.md) | a command that compares a source with its masked output and reports changed, unchanged and leaked cells; moved from "no release" (decided 2026-12-11), because this is the proof minor. Prerequisites and fallback are in the [placement table](section-5.md#corrective-themes-placed-elsewhere) | not sized |
| FB-051 multi-table drift baseline in CI | [scan](../groups/scan.md), candidate in [feature-backlog.md](../feature-backlog.md) | the CI drift check accepts a multi-table baseline through a `table:` key; (decided 2026-12-11); prerequisites and fallback are in the [placement table](section-5.md#corrective-themes-placed-elsewhere) | about 1 |
| CSV-SOURCE-ENCODING, SCAN-DELIMITER (the flag), CSV-TARGET-DIALECT | [connect](../groups/connect.md), [scan](../groups/scan.md) | one plan for the three: `encoding` on CSV sources, `--delimiter` and `--encoding` on scan and init, `header` and `delimiter` on CSV targets; moved from "1.x" (decided 2026-12-11); the warning, prerequisites and fallback are in the [placement table](section-5.md#corrective-themes-placed-elsewhere) | not sized |
| OPTIONAL-TABLES | [config](../groups/config.md) | a table or column marked `optional` is skipped with a coded note when a client's source lacks it; beside CLIENT-KEYS for the multi-client refresh scenario; moved from the pool (decided 2026-12-11); prerequisites and fallback are in the [placement table](section-5.md#corrective-themes-placed-elsewhere) | not sized |

Moved out on 2026-12-11: PIPE-PARAMS to 0.1.1. Moved out on 2026-12-14: SRC-PREFIX to 0.1.1.

Moved in on 2026-12-10: 83 from 1.7, 72 from 1.10, and 30 and 32 from 1.8. 79b stays. The rest of
the old 0.1.2 theme (generate completeness and identifiers) moved back to 1.6. If 0.1.2 does not fit, the
proof part (72, 30, 32 and DRIFT-LIGHT) moves to 0.1.4 as one unit, with the placed items that need it (see the [placement table](section-5.md#corrective-themes-placed-elsewhere)).

Depends on: the 0.1.0 part of row 79 (the vault header); 0.1.1 (row 36, for row 30; PIPE-PARAMS, for CLIENT-KEYS and RUN-PARAMS). The vault format is
fixed for the life of 1.x.

## 0.1.3: container image and support policy

Theme: reach, and the promises an enterprise needs before it installs. Decoy installs by the curl
download and the official container image (decided 2026-12-22). PIP-NATIVE-EXTRA and PYPI left 0.1.3
and wait for a customer request: a pip install without the Rust companion refuses to run
(COMPANION-REQUIRED), and a second release channel costs signing, testing and support for little
demand. Enterprises need managed installs, so this minor stays in Section 2. L3b and L5b ride here because their plans ask for three OS
lanes, which exist once the Windows runner (row 6) is in place.

| Row or item | Group | What is left | Slices |
|---|---|---|---|
| 90a REL-IMAGE | [release](../groups/release.md) | needs a plan | about 3 |
| VAULT-STREAM | [mask](../groups/mask.md) (candidate) | a vault run on the chunked, out-of-core and sink routes, through a staged two-step publish; no plan | not sized |
| CHECKS-CHUNKED, LINKED-CHECKS-BOUNDED | [run](../groups/run.md) | memory work: the output check and the fidelity report in chunks (decided 2026-12-31) | not sized |
| PY-VERSIONS | [release](../groups/release.md) | add Python 3.13 | about 1 |
| A certified row on a supported Python | [releases-1x.md](../releases-1x.md) | moved to 0.1.0 (decided 2026-12-11): PY-FLOOR adds the CPython 3.12 certified row and raises the Python minimum to 3.12 before the freeze, so 0.1.3 adds no interpreter row | none in 0.1.3 |
| 38 L3b-cli, 42 L5b-cli | [library](../groups/library.md) | plans passed | 2 |
| 58b F25 quotas | [run](../groups/run.md) | opt-in, no default quota (moved from 0.1.0, decided 2026-11-22) | about 1 |
| 61b DELIV best-effort | [run](../groups/run.md) | DELIV C3 and exit 6; lifts the 0.1.0 refusal (moved from 0.1.0, decided 2026-11-22) | 1 |
| 74b F26 `decoy cleanup` | [run](../groups/run.md) | stage half of E2b, C1a, C1b (moved from 0.1.0, decided 2026-11-22) | about 3 |
| FB-024 dry run and sample preview | [run](../groups/run.md), candidate in [feature-backlog.md](../feature-backlog.md) | `decoy run --dry-run` and a deterministic sample output, so a user can see the output without a full run; placed here on 2026-12-11 (decided); prerequisites are in the [placement table](section-5.md#corrective-themes-placed-elsewhere). No plan and no row yet | not sized |
| FB-023 helper commands | [config](../groups/config.md), candidate in [feature-backlog.md](../feature-backlog.md) | `secret generate`, `ci init`, `subset init`, `report summary` and help panels; placed here on 2026-12-11 (decided); slot, status and prerequisites are in the [placement table](section-5.md#corrective-themes-placed-elsewhere). No plan and no row yet | not sized |

Policy items (findings E6, E7 and E8). They cost no slices in a minor:

- Support window: security fixes go to the newest planned release and the planned release before it.
- Windows signing is decided (decided 2026-12-04). Windows ships in a later 0.1.x release without a code-signing
  certificate. The install docs explain how to check the Ed25519 bundle signature. There is no new
  decision.
- Open question: reconsider the row 90a image check (a public image that refuses to run
  without a valid license, decided 2026-11-08) against the licence FAQ. Row 90a does not change until
  that is decided.
- The minor where the connector SDK leaves the experimental tier: to decide.

Moved out on 2026-12-10: CHUNK-PARALLEL went to the speed program in Section 1, because all speed work
comes before the benchmark sweep. The certified row moved in on 2026-12-10 and moved out again on
2026-12-11, to 0.1.0 as PY-FLOOR. 58b still sits next to CHUNK-PARALLEL's
memory budget, which is then already in place.

L3b and L5b depend on how the release gate settles the `decoy library` commands (row EXPERIMENTAL-TIER).
58b, 61b and 74b are the engine work in this minor.

## 0.1.4: larger runs with vaults and buckets

Theme: the largest tables, in the cloud, with a vault. A refusal on the main table ends an
evaluation. VAULT-STREAM moved to 0.1.3 (decided 2026-12-31).

| Row or item | Group | What is left | Slices |
|---|---|---|---|
| TOKENIZE-CHUNKED | [mask](../groups/mask.md) (candidate) | `decoy tokenize` on the chunked and auto-chunk routes; TOKENIZE-BATCH (speed program) comes first; no plan | not sized |
| SORT-DEDUPE-DISK, GEN-CHUNKED | [run](../groups/run.md), [generate](../groups/generate.md) | memory work: sort, remove duplicates and generate new rows in chunks or on disk (decided 2026-12-31) | not sized |
| CLOUD-CHUNKED | [connect](../groups/connect.md) | chunked and out-of-core runs that write to S3 or GCS; no plan | not sized |
| Azure Blob storage | no row yet | Azure Blob as a source and a target, like S3 and GCS, through the object-store seam of row 64. Add a row at the next triage | not sized |

Moved on 2026-12-10: the old 0.1.4 theme (row 87 and AVRO-ORC) moved back to 1.8. The other items above
moved in from the pool. The pool had SRC-PREFIX and CLOUD-CHUNKED beside row 87; SRC-PREFIX moved out
on 2026-12-11.

Depends on: 0.1.1 (64 CLI-CLOUD); 0.1.3 (VAULT-STREAM, for TOKENIZE-CHUNKED).

## 0.1.5: database and warehouse sources, read only

Theme: database to database is the most common test-data use. Competitors list MySQL, SQL Server and
Snowflake among their standard connectors (evaluation section 3). In this section Decoy reads
databases. It does not write to them (decided 2026-12-10).

| Item | Group | What is left | Slices |
|---|---|---|---|
| 64b CLI-DB-SRC | [connect](../groups/connect.md) | not started; includes a Postgres CI lane (moved from 0.1.1, decided 2026-12-10) | about 5 |
| GEN-UNIQUE-STREAM | [generate](../groups/generate.md) | memory work: unique generated values without holding them all (decided 2026-12-31) | not sized |
| DB-NEXT | [connect](../groups/connect.md) (candidate X-06) | one more database as a source, MySQL or SQL Server; the choice is made at the plan | not sized |
| SNOWFLAKE | [connect](../groups/connect.md) (candidate X-06) | Snowflake as a source | not sized |
| WAREHOUSE.1 | [connect](../groups/connect.md) | fresh plan for DuckDB attach; the multi-part Parquet reader is SRC-PREFIX in 0.1.1 (decided 2026-12-14); it may be the route for DB-NEXT | not sized |
| WAREHOUSE.3 | platform docs | merge the DuckDB plans as docs (input to WAREHOUSE.1) | 0 (docs) |
| Digest pins for custom providers | no row yet | opt-in: a pipeline lists each provider file with a SHA-256 digest, and a run refuses a file that does not match (finding E8) | not sized |

Moved on 2026-12-10: 64b moved in from 0.1.1. DuckDB 12 (write-back), which was fill here, moved to
Section 4. WAREHOUSE.2 (the platform half) waits for the platform restart (Section 4).

Fill: DuckDB 13 (SQL filters on sources), the rest of X-06 as sources.

Depends on: 0.1.0 row CONFIG-EXPLICIT (for 64b).
