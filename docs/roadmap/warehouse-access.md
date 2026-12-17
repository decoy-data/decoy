# Warehouse and database access: how reading and writing work

Status: research reference (2026-12-17). Nothing here is scheduled; it is input for plans.

Part of the roadmap: [ROADMAP.md](../ROADMAP.md). Path shorthand (`E:`, `C:`, vault) is defined there.
It serves these rows of the [connect group](groups/connect.md): 64b CLI-DB-SRC, DB-NEXT, SNOWFLAKE,
WAREHOUSE, 86 F01, and candidate X-06. Release 1.5 is read only
([section 2](releases-1x/section-2.md)); writing to a database is Section 4, Later.

Use this page when you write a plan for a database or warehouse connector. Sections 3 to 7 say how the
systems behave, with a source for each fact. Section 8 maps that onto our code. Section 9 is the slice
template. Section 10 lists what a spike must prove before product code.

Vendor facts were read from the vendor documentation on 2026-12-17. Limits and defaults change; a plan
re-reads the cited page before it relies on a number. A fact marked **unverified** was not found on a
vendor page and is a spike question, not a design input.

## 1. Short version

1. **There are two families, and they need different designs.** A transactional database (PostgreSQL,
   MySQL, SQL Server) enforces keys, has indexes, sequences and triggers, and runs DDL in a transaction
   (PostgreSQL). A warehouse (Snowflake, Redshift, BigQuery, Databricks) does not enforce primary or
   foreign keys, has no indexes or triggers, and moves bulk data as files through object storage.
2. **Bulk data never goes over the SQL connection row by row.** Every warehouse reads and writes large
   tables as Parquet or CSV files in a bucket or a stage. The SQL session only issues the statement
   that moves them. We already own the S3 and GCS halves of that path.
3. **A transaction is not a snapshot on most warehouses.** Snowflake is READ COMMITTED only. A
   consistent read of related tables needs one shared time-travel timestamp on every table (Snowflake,
   BigQuery, Databricks) or one transaction under snapshot isolation (Redshift, PostgreSQL).
4. **The row 86 design (one transaction, truncate, load, restore) does not carry over.** On Redshift
   `TRUNCATE` commits. On Snowflake every DDL statement commits. A whole-set atomic publish on a
   warehouse is built from DML only: load into staging tables, then replace every target inside one
   transaction.
5. **"Application-ready" means something else on a warehouse.** The warehouse will not reject a broken
   foreign key or a duplicate primary key, so our own integrity check is the only guard. What must be
   kept is grants, masking and row policies, identity counters, clustering and dependent views.
6. **No surveyed tool publishes a whole table set atomically.** Airbyte, Fivetran, dbt and Tonic all
   publish table by table. Row 86's all-or-nothing promise is a real difference; it is also the part
   with no pattern to copy.
7. **Most of the work is not the driver call.** It is authentication, the bucket role chain, the type
   map, error text hygiene, cancellation and a live test lane. Section 9 sizes those as their own
   slices.

## 2. Where the roadmap stands

| Connection | Row | Direction | Release | State on main |
|---|---|---|---|---|
| PostgreSQL | 64b | source | 1.5 | snapshot primitive merged (`E:src/decoy_engine/connectors/postgres_snapshot.py`); pipeline source not started |
| MySQL or SQL Server | DB-NEXT | source | 1.5 | choice made at the plan |
| Snowflake | SNOWFLAKE | source | 1.5 | not sized |
| DuckDB file and attach | WAREHOUSE.1 | source | 1.5 | fresh plan needed; old branch is reference only |
| PostgreSQL | 86 F01 | target | Section 4, Later | plan rev 7 on `E:plan/f01-pg-target`; spike #667 built |
| BigQuery, MariaDB, the other of MySQL or SQL Server, MongoDB | X-06 | source, then target | backlog, wave 3 | none |
| Redshift | none | none | none | not on the roadmap (owner question, section 12) |

The F01 plan (`docs/plans/2026-11-17-f01-postgres-target.md` on `E:plan/f01-pg-target`) is the reference
for the transactional family. This page does not repeat it. It says what changes for a warehouse.

## 3. The two families

| Property | PostgreSQL | Snowflake | Redshift | BigQuery | Databricks (Unity Catalog, Delta) |
|---|---|---|---|---|---|
| PK, FK, UNIQUE enforced | yes | no (hybrid tables only) | no | no | no |
| NOT NULL, CHECK enforced | yes | yes (CHECK since 2026) | NOT NULL only; no CHECK | NOT NULL unverified; no CHECK | yes |
| Indexes, triggers | yes | no | no | no | no |
| Sequences or identity | both | both | identity only | identity (Preview) | identity (BIGINT) |
| DDL inside a transaction | yes | no: DDL commits | mostly yes; `TRUNCATE` commits | no permanent DDL | no DDL |
| Isolation | READ COMMITTED default; REPEATABLE READ available | READ COMMITTED only | SNAPSHOT default on new clusters; SERIALIZABLE | snapshot | snapshot per table |
| Time travel | no | yes, 1 day default | no | yes, 7 days default | yes, rely on 7 days |
| Bulk read path | `COPY TO`, DuckDB scanner | `COPY INTO <location>`, Arrow fetch | `UNLOAD` to S3 | Storage Read API, `EXPORT DATA` | CloudFetch, `INSERT OVERWRITE DIRECTORY` |
| Bulk write path | `COPY FROM` | `PUT` then `COPY INTO <table>` | `COPY` from S3 | load job from GCS | volume upload then `COPY INTO` |
| Unquoted identifier case | lower | upper | lower, even when quoted | case kept | lower |

Sources: section 13, groups PG, SF, RS, BQ and DBX.

What follows from the table:

- The FK work that fills most of the F01 plan (drop and re-create target FKs, trigger state, deferred
  checks, `ALTER SEQUENCE ... RESTART`) has no warehouse equivalent. A warehouse target is smaller in
  that area and larger in staging, grants and policies.
- Identifier rules differ per system, so quoting and validation are per dialect. `validate_identifier`
  and `quote_ident` in `E:src/decoy_engine/connectors/_postgres_session.py` are PostgreSQL rules.
- A test double built on PostgreSQL proves nothing about a warehouse write: PostgreSQL enforces keys and
  rolls back `TRUNCATE`, and Redshift does neither.

## 4. The adapter contract

Candidate X-06 already names the contract: snapshot-consistent read, type-mapping report, staging,
constraint, index and sequence restore, atomic publish. Spelled out as stages, each one is a place where
a plan either reuses shared code or adds a per-database module.

| Stage | What it does | Shared across databases | Per database |
|---|---|---|---|
| 1. Resolve | connection reference to resolved credentials | secret reference rule, requirement names (F13) | which fields a connection has |
| 2. Open | session with timeouts, tags, read-only or write role | `Deadline`, coded errors, outbound-client sentry | driver, auth method, session settings |
| 3. Inspect | catalog read: relations, columns, keys, policies, privileges | value-free report shape | catalog SQL |
| 4. Type map | class each column exact, normalized, lossy, unsupported or generated | the five classes and the report document (F01 4.5) | the rules table |
| 5. Snapshot read | one consistent view of every selected table to Parquet | staging directory, atomic publish of the staged set, ordering | how consistency is obtained; fetch or unload |
| 6. Stage for write | masked Parquet to where the database can load it | S3 and GCS connectors, part sizing | internal stage, bucket, volume |
| 7. Load | files into staging tables | manifest of parts with digests | `COPY` statement and its options |
| 8. Publish | replace every target, all or nothing | F22 descriptor, bookkeeping row, `already_committed` logic | the transaction shape |
| 9. Restore | grants, policies, identity, statistics | the "what was captured" digest | each object kind |
| 10. Reconcile and clean | lost commit acknowledgement; remove staged files and tables | receipt types | how to read a transaction's outcome |

Stages 1 to 5 are a source. Stages 1 to 4 and 6 to 10 are a target. A read-only release builds 1 to 5.

## 5. Reading

### 5.1 The three read paths

| Path | How it works | Good for | Limit |
|---|---|---|---|
| Direct fetch | run `SELECT`, pull Arrow batches over the driver | small and medium tables, catalog reads | result passes through one client connection; warehouse compute stays busy for the whole fetch |
| Unload through storage | the warehouse writes Parquet parts to a stage or bucket; we read the parts | large tables | needs a bucket or stage and the role chain to it; type changes on the way |
| Storage API | parallel Arrow streams straight from storage | BigQuery | BigQuery only; views must be queried into a table first |

Per system:

| System | Direct fetch | Unload | Notes |
|---|---|---|---|
| Snowflake | `fetch_arrow_batches`; `get_result_batches()` gives picklable batches for parallel fetch. Results persist 24 hours; the token for large results lasts 6 hours | `COPY INTO <location>` to an internal or external stage; `GET` downloads from an internal stage | `MAX_FILE_SIZE` default 16 MB, maximum 5 GB. `HEADER = TRUE` is needed for real column names |
| Redshift | cursors materialize the whole result on the leader node; AWS recommends against them for large results | `UNLOAD ('select') TO 's3://...' IAM_ROLE ... FORMAT PARQUET` | `MAXFILESIZE` default 6.2 GB. `MANIFEST VERBOSE` lists every part with its row count. The Data API returns at most 500 MB and needs no network path |
| BigQuery | `to_arrow_iterable` over the Storage Read API | `EXPORT DATA` to GCS, up to 1 GB per file, wildcard required | read sessions last 6 hours; up to 1,000 streams |
| Databricks | `fetchmany_arrow`; CloudFetch downloads from object storage, so that network path must be open | `INSERT OVERWRITE DIRECTORY` to a volume, then `GET` | path access to managed tables is not supported |

Recommendation for a plan: build direct fetch first (it needs no bucket and proves auth, catalog and
types), then unload as a second slice. The unload read side is the SRC-PREFIX reader (a prefix of
Parquet parts as one table, 1.1), so plan them as one reader.

### 5.2 A consistent snapshot across tables

This is the property FK preservation depends on. `postgres_snapshot.py` gets it from one REPEATABLE READ
transaction. Each warehouse has a different mechanism.

| System | Mechanism | What to watch |
|---|---|---|
| PostgreSQL | one transaction at REPEATABLE READ | done; see the module docstring |
| Snowflake | `AT(TIMESTAMP => t)` on every table, the same `t` for all | `BEGIN` gives no snapshot. Retention default is 1 day, and 0 is allowed, which makes `AT` fail. A historical query returns the current column definitions. Whether `AT` works inside a `COPY INTO <location>` query is **unverified** |
| Redshift | one transaction under SNAPSHOT isolation; the snapshot is taken at the first statement, not at `BEGIN` | whether `UNLOAD` alone pins the snapshot is **unverified**: run a `SELECT` first. Catalog tables are not snapshotted. Under SERIALIZABLE a conflict is error 1023 and the remedy is retry. Read the level from `STV_DB_ISOLATION_LEVEL` |
| BigQuery | one timestamp, as `snapshot_time` on each read session or `FOR SYSTEM_TIME AS OF` | window 2 to 7 days; tables with row access policies need an extra permission for time travel |
| Databricks | one `TIMESTAMP AS OF` on every table | tables with row filters or column masks do not support time travel |

A plan states which mechanism it uses, binds the snapshot id (timestamp or transaction id) into the run
record as F01 does, and refuses before any row is read when the mechanism is not available.

### 5.3 Catalog and keys

- **Keys are declarations, not guarantees.** On every warehouse a declared PK or FK may be violated by
  the data. Relationship discovery can read them as hints; the run must not assume them.
- **Snowflake.** `INFORMATION_SCHEMA` has no latency. `ACCOUNT_USAGE` lags up to 2 hours. `SHOW PRIMARY
  KEYS` needs no warehouse. `GET_DDL` includes policy and tag assignments.
- **Redshift.** `SVV_TABLES`, `SVV_REDSHIFT_COLUMNS`, `SHOW TABLE` (re-creatable DDL), `SHOW
  CONSTRAINTS`. `PG_TABLE_DEF` only covers schemas on `search_path`. `pg_constraint` is partly
  accessible. System columns such as `ctid` do not exist, which is why a generic PostgreSQL scanner does
  not work against Redshift.
- **Structured input only.** Our rule holds everywhere: callers pass identifiers, never SQL. The
  identifier pattern and quoting are per dialect (section 3).

### 5.4 Type changes on the way out

Every one of these is a row for the type-map rules table and a cell in the golden fixture (section 11).

| System | Known changes when unloading to Parquet or fetching Arrow |
|---|---|
| Snowflake | unloading `TIMESTAMP_TZ` or `TIMESTAMP_LTZ` to Parquet is an error (cast first). `TIMESTAMP_NTZ(9)` unloads as milliseconds. `VARIANT`, `GEOGRAPHY`, `GEOMETRY` unload as JSON strings. `ENABLE_UNLOAD_PHYSICAL_TYPE_OPTIMIZATION` (default true) picks physical types from the values, so the schema can differ between runs: set it false. On fetch, `NUMBER` with a scale becomes float64 in pandas unless `arrow_number_to_decimal` is set. The Arrow-level mapping is not documented: test it |
| Redshift | `GEOMETRY`, `HLLSKETCH` and `VARBYTE` cannot unload to Parquet. `TIMESTAMPTZ` loses its zone. `SUPER` unloads as JSON. Float precision may change on a round trip. `TIMETZ`, `CHAR` padding and `DECIMAL` precision are **unverified** |
| BigQuery | `NUMERIC` is decimal(38,9), `BIGNUMERIC` decimal(76,38). `DATETIME` exports as int64 micros and does not reload into the same schema without help. `JSON` columns cannot export to Parquet |
| Databricks | `TIMESTAMP` follows the session time zone; `TIMESTAMP_NTZ`, `VARIANT` and deletion vectors need newer Delta protocol versions in any outside reader |

### 5.5 Policies that change what a reader sees

A masking tool that silently reads already-masked or filtered data produces a wrong result with no
error. Inspection (stage 3) must detect these and refuse or report.

| System | Behaviour for a role without full rights |
|---|---|
| Snowflake | a masking policy returns masked values to `SELECT`, CTAS and unload. A row access policy filters rows silently |
| Redshift | dynamic data masking returns masked values by role. Row-level security filters `SELECT` |
| BigQuery | with the Masked Reader role, masked values and no error, including through the Storage Read API. Row-level security silently filters queries and extract jobs |
| Databricks | row filters and column masks apply silently; such tables also lose time travel and clone |

## 6. Writing

### 6.1 The shape of every warehouse write

```
masked Parquet (our staged set)
   -> upload parts to a stage, bucket or volume
   -> COPY or load job into staging tables        (not yet visible to readers)
   -> publish: replace every target from staging  (the atomic step)
   -> restore: grants, policies, identity, statistics
   -> clean: staging tables and staged files
```

Row inserts are the wrong tool everywhere. Redshift calls single inserts "prohibitively slow" and caps a
statement at 16 MB. Snowflake limits `VALUES` to 200,000 rows. BigQuery limits DML statements per table.

### 6.2 Loading, per system

| System | Load statement | Facts a plan needs |
|---|---|---|
| Snowflake | `PUT` to an internal stage, then `COPY INTO <table>` | `PUT` needs `AUTO_COMPRESS = FALSE` for Parquet. Use a named stage; a table stage needs ownership. `MATCH_BY_COLUMN_NAME` maps by name (default is position). Set `USE_LOGICAL_TYPE = TRUE` and `BINARY_AS_TEXT = FALSE`; the defaults are the opposite. "The COPY command does not validate data type conversions for Parquet files." Recommended part size 100 to 250 MB compressed. Load metadata lasts 64 days: a file already loaded is skipped unless `FORCE` |
| Redshift | `COPY ... FROM 's3://...' IAM_ROLE ... FORMAT AS PARQUET` | bucket must be in the same Region. Columns map by position and the count must match. Any error fails the load (`MAXERROR` is not supported for Parquet). A manifest needs `meta.content_length` per file. Part count should be a multiple of the slice count; parts under 128 MB are not split. `EXPLICIT_IDS` loads identity values. No file tracking: a repeat `COPY` loads the rows again |
| BigQuery | load job from GCS | free on the shared pool. 1,500 loads per table per day. A load job is atomic. `WRITE_TRUNCATE` also drops the schema, row-level security and policy tags; `WRITE_TRUNCATE_DATA` keeps them |
| Databricks | upload to a Unity Catalog volume, then `COPY INTO` | already-loaded files are skipped. Needs `WRITE VOLUME` and `MODIFY` |

Ready-made ingest helpers exist and all do the same three steps: Snowflake `write_pandas` and the ADBC
Snowflake driver both write Parquet, `PUT` to a temporary stage and run `COPY INTO`. They publish one
table at a time and choose their own stage and options, so they fit a load step, not our publish step.

### 6.3 Atomic publish

Per-table primitives:

| System | Primitive | Atomic for one table | Keeps grants | Notes |
|---|---|---|---|---|
| Snowflake | `CREATE OR REPLACE TABLE` | yes | only with `COPY GRANTS`, and then future grants are not applied | DDL: commits any open transaction. Streams on the table go stale |
| Snowflake | `ALTER TABLE ... SWAP WITH` | yes | not stated in the docs; future grants are not applied | needs ownership of both tables. Airbyte moved off it to keep grants |
| Snowflake | `INSERT OVERWRITE INTO` | yes | yes | DML: runs inside the current transaction. Needs `INSERT` and `DELETE` |
| Redshift | rename swap inside a transaction | yes | no: privileges belong to the table object (**unverified** in the docs) | regular views bind to the old table; late-binding views do not |
| Redshift | `DELETE` then `INSERT ... SELECT` in a transaction | yes | yes | leaves deleted rows; `VACUUM` afterwards, outside the transaction |
| Redshift | `ALTER TABLE APPEND` | yes | yes | fastest, but commits on its own and cannot run in a transaction |
| Redshift | `TRUNCATE` | no | yes | commits the open transaction and cannot be rolled back |
| BigQuery | load job with `WRITE_TRUNCATE_DATA` | yes | yes | one table per job |
| Databricks | `CREATE OR REPLACE TABLE`, `INSERT OVERWRITE`, `REPLACE WHERE` | yes | yes | each is one Delta commit |

Whole-set publish (every target or none), which is what row 86 promises:

| System | Candidate shape | Status |
|---|---|---|
| Snowflake | `COPY INTO` transient staging tables; then `BEGIN`; `INSERT OVERWRITE INTO target SELECT ... FROM staging` for every table; bookkeeping row; `COMMIT` | our inference from the transaction and `INSERT` pages; a spike must prove it |
| Redshift | `COPY` into staging tables; then `BEGIN`; `DELETE FROM target`; `INSERT INTO target SELECT ... FROM staging` for every table; bookkeeping row; `COMMIT`; `VACUUM` and `ANALYZE` after | transactional DML is documented ("merge method 1"); the whole-set use is our inference |
| BigQuery | load into staging tables; one multi-statement transaction of `TRUNCATE` and `INSERT ... SELECT` | at most 100 tables per transaction; one mutating transaction per table |
| Databricks | staging tables, then one multi-table transaction | multi-table transactions exist (2026) for managed tables with catalog commits enabled, which is off by default |

Readers: as in F01 guarantee 3, a single statement sees all old or all new. A reader that runs several
statements can still see old in one and new in the next. The guide for each target says so.

### 6.4 What "application-ready" means on a warehouse

| Concern | PostgreSQL (F01) | Warehouse |
|---|---|---|
| Key integrity | the server rejects violations at publish | nobody rejects them. Our post-scan integrity check is the only guard and must run before publish |
| Indexes, triggers | kept in place | none exist |
| Sequences and identity | `ALTER SEQUENCE ... RESTART WITH` in the transaction | Snowflake: no restart; re-create the sequence with a new `START`, and on a non-empty table only the default can change. Redshift: `GENERATED BY DEFAULT` accepts our values but does not advance the counter, so later inserts can collide; `EXPLICIT_IDS` for `IDENTITY`. Databricks: `BY DEFAULT`, never `ALWAYS`. BigQuery: `ALWAYS` columns must be left out of a load |
| Grants | untouched (same OIDs) | depend on the publish primitive (6.3). DML-only publish keeps them |
| Masking and row policies on the target | not applicable | DML-only publish keeps them. Replace and swap can drop or bypass them. A row access policy does not stop inserts (Snowflake, Redshift) |
| Dependent views, streams, clones | kept | replace and swap break streams (Snowflake) and regular views (Redshift) |
| Layout and statistics | `ANALYZE` after commit | Snowflake clustering keys carry with the table. Redshift: `ANALYZE` and `VACUUM` after a large load; sort and distribution keys stay with the table when the publish is DML |

The conclusion for a plan: a DML-only publish into tables the customer created is the design that keeps
the most. It matches F01's "in-place, keep every object" choice and the reason F01 rejected the
staging-schema swap.

### 6.5 Retries and idempotency

- F22's database adapter contract applies unchanged: one bookkeeping row per destination, written in the
  publish transaction, compared by `result_id`. `already_committed`, `publication_operation_conflict`
  and `delivery_pointer_moved` keep their meaning.
- A warehouse adds one hazard: the load step is outside the publish transaction. A retry after a failed
  load must not double the rows in staging. Staging tables are named by `operation_id` and created
  fresh, so a repeat starts empty. Do not rely on Snowflake's 64-day file tracking for this; Redshift
  has none.
- A lost `COMMIT` acknowledgement needs a per-system way to read the outcome. PostgreSQL has
  `pg_xact_status`. For a warehouse the bookkeeping row itself is the readable outcome: read it on a new
  session. A spike confirms that this is enough.

### 6.6 How other tools write

| Tool | Stage | Publish | Whole set atomic |
|---|---|---|---|
| Airbyte, Snowflake | internal stage, gzip CSV, `PUT`, `COPY INTO` | overwrite by `CREATE OR REPLACE TABLE ... CLONE` (replaced `SWAP` to keep grants); dedup by `MERGE` | no, per stream |
| Airbyte, Redshift | customer S3, CSV parts and a manifest, `COPY` | temporary table then swap | no |
| Fivetran, Snowflake | internal stage by default | first sync `COPY`; later syncs staging table then `MERGE` | no |
| dbt-snowflake `table` | none (SQL to SQL) | one `create or replace table ... as`, optional `copy grants` | no |
| dbt-redshift `table` | none | CTAS to an intermediate relation, then rename swap in a transaction, then re-apply grants | no |
| spark-redshift | `tempdir` in S3, `UNLOAD` to read, `COPY` to write | staging table and rename in a transaction | no |
| ADBC ingest | Parquet to a temporary stage (Snowflake) or a required S3 bucket (Redshift) | `replace` mode is drop then create | no |
| Tonic Structural | S3 path or external stage (Snowflake, Redshift) | in place: drop or truncate the destination, load, re-apply constraints and sequences | no |
| Delphix | none (in-place update or insert into an empty target) | disable constraints, drop indexes, disable triggers; mirror after | no |
| Greenmask, Neosync, Jailer (PostgreSQL) | `COPY` | in place, FK-ordered; cycles by nulling a nullable FK then updating it | Greenmask has `--single-transaction` |

Where they disagree: stage location (warehouse-internal for Snowflake, customer bucket for every
Redshift path), stage format (gzip CSV, Parquet or Avro), and whether constraints are dropped, disabled
or kept with ordered inserts. Airbyte dropped its raw-table layer for direct load in 2026. None of that
changes our plan: we already hold typed Parquet.

## 7. Access and operations

### 7.1 Authentication

| System | Use for a service identity | Avoid |
|---|---|---|
| Snowflake | key pair (RSA 2048 or larger; two key slots allow rotation without downtime), OAuth, workload identity federation | passwords: password-only sign-in for service users ended in the 2026 rollout. A programmatic access token expires in 15 days by default |
| Redshift | IAM temporary database credentials (`GetClusterCredentialsWithIAM`, Serverless `GetCredentials`), 15 to 60 minutes | a stored database password |
| BigQuery | workload identity federation, or service-account impersonation | a downloaded service-account key |
| Databricks | OAuth for service principals | personal access tokens, now labelled legacy |

The engine receives resolved values (`SecretStr`, short-lived tokens). The CLI resolves the connection
reference. A new requirement name per system sits beside `postgres-dsn-v1` (row 64b).

### 7.2 The bucket role chain

The warehouse, not our process, reads and writes the staged files, so it needs its own access to the
bucket.

- **Snowflake.** A storage integration: the customer creates an IAM role that trusts the Snowflake
  account's IAM user with an external id, then an external stage uses the integration. An internal stage
  needs none of this and is the lowest-friction default.
- **Redshift.** An IAM role attached to the cluster or namespace, named in `IAM_ROLE`. Roles can be
  chained for a cross-account bucket. `IAM_ROLE 'SESSION'` on `UNLOAD` uses the caller's own identity.
  There is no internal stage: a customer S3 bucket is always required.
- **Encryption.** Redshift client-side encryption for `COPY` and `UNLOAD` ended in April 2026; only
  SSE-S3 and SSE-KMS remain.

### 7.3 Minimum privileges

| System | Read role | Write role adds |
|---|---|---|
| Snowflake | `USAGE` on warehouse, database, schema; `SELECT` on tables (and future tables); `WRITE` on an internal stage or `USAGE` on an external stage to unload | `INSERT`, `DELETE`; `CREATE TABLE` and `CREATE STAGE` in a staging schema; `READ` on the stage. Ownership only if the design swaps or replaces |
| Redshift | `USAGE` on schema; `SELECT`; permission to use the IAM role | `INSERT`, `DELETE`; `CREATE` on a staging schema. `TRUNCATE`, `ALTER` and `DROP` are now grantable privileges |
| BigQuery | `dataViewer`, `readSessionUser`, `jobUser` | `dataEditor`, plus object read on the bucket |
| Databricks | `USE CATALOG`, `USE SCHEMA`, `SELECT`, "Can use" on the warehouse | `MODIFY`, `CREATE TABLE`, `READ VOLUME`, `WRITE VOLUME` |

A DML-only publish (6.3) needs no ownership, which is the grant a security team is least willing to give.
Tonic asks for `OWNERSHIP` on the database and schema when it manages the schema.

### 7.4 Network, cost and cancellation

- **Network.** Snowflake is a public endpoint that customers restrict with network policies; PrivateLink
  needs Business Critical. Redshift is private by default; the Data API needs no network path. Databricks
  CloudFetch needs object-storage reachability as well as the workspace.
- **Where the code runs.** The CLI runs where the customer runs it, so it is already inside their
  network. That is the model Fivetran sells as Hybrid Deployment. Nothing extra to build for 1.x.
- **Cost.** Snowflake bills a 60-second minimum each time a warehouse resumes. Redshift Serverless bills
  a 60-second minimum and keeps billing while a transaction or session is open. BigQuery on-demand bills
  bytes scanned; `maximumBytesBilled` fails a query without charge.
- **Bounds.** Set a statement timeout in the session on every system (Snowflake
  `STATEMENT_TIMEOUT_IN_SECONDS`, default two days; Redshift `statement_timeout`; Databricks
  `STATEMENT_TIMEOUT`, default two days). The Snowflake Python connector ignored `execute(timeout=)`
  before 5.3.0.
- **Cancel.** Snowflake `SYSTEM$CANCEL_QUERY`; Redshift `CANCEL pid` or Data API `CancelStatement`. The
  F01 spike showed that a client-side interrupt is not a server-side cancel; assume the same here and
  prove the cancel in the spike.
- **Attribution.** Snowflake `QUERY_TAG`, Redshift `query_group`, BigQuery job labels, Databricks query
  tags. Tag every statement so a customer can find our cost.
- **Local token caches.** The Snowflake connector stores temporary credentials in the OS store by
  default (`client_store_temporary_credential`). Turn it off.

## 8. How this maps onto our code

Connectors live in the engine; the CLI resolves references and wires the run.

| Concern | Home | Existing choke point | A warehouse plan adds |
|---|---|---|---|
| Config model | `E:src/decoy_engine/config/_sources.py`, `_targets.py` | the closed source and target unions | one arm per system; no SQL field |
| Session, catalog, snapshot | `E:src/decoy_engine/connectors/` | `_postgres_session.py` pattern; `_clients.py` for outbound bounds and fixed error text | `_<system>_session.py`, `<system>_catalog.py`, `<system>_snapshot.py` |
| Retry | `E:src/decoy_engine/connectors/_retry.py` | the one retry executor | error classification per driver |
| Staged files | `E:src/decoy_engine/connectors/s3.py`, `gcs.py`, `object_store.py` | file-access policy and its sentries | nothing new for S3 and GCS; an internal-stage transfer for Snowflake |
| Publication | `E:src/decoy_engine/publication/` | F22 descriptor and receipts | a database adapter per system |
| Reason codes | `E:src/decoy_engine/reasons/` | the versioned registry | connector codes with outcomes |
| Source and target wiring | `C:src/decoy/cli/io/` | G-ONE-TARGET-WRITE and the declared-read choke point | `io/_<system>.py` |
| Run phases | `C:src/decoy/cli/run/` | one writer per hot module | an arm in `_prepare.py` and `_execute.py` |

New choke points a first warehouse plan must name (working rule 4.1):

1. **Dialect identifier rule.** One function per dialect for validate and quote, and a sentry that no
   connector builds SQL from an unvalidated name.
2. **Driver seam.** One small protocol (`execute`, fetch Arrow batches, `cancel`) per driver, so unit
   tests use a fake and the outbound-client sentry sees every construction.
3. **Type-map rules.** One rules table per system feeding the shared report document.
4. **Driver error text.** Driver exceptions carry SQL text and account names. Classify by type and code
   into fixed phrases, as `_clients.py` does, and never chain the cause.

Dependencies go in their own extras (`snowflake`, `redshift`), imported lazily like `gcs` and `sftp`, and
stay out of the certified DP profile so its fingerprint does not move. Check each driver against
`E:docs/license-policy.md` first (section 12, question 4).

## 9. Splitting the work into slices

House limits apply: a slice is about 800 source lines and 10 production files at most; the engine half
ships in a release before the CLI half; a spike comes first and alone.

### 9.1 Source (stages 1 to 5), the 1.5 shape

| Slice | Repo | Content | Needs a live lane | Risk |
|---|---|---|---|---|
| E0 | engine | Spike, test only: the cells in section 10 against a real account; a record of each result | yes | low; gates E1 |
| E1 | engine | Config arm, session module, driver seam, dialect identifier rule, error classifier, reason codes, the extra | unit only, plus a connect test | secrets, value leaks |
| E2 | engine | Catalog read, policy detection, type-map rules and report, the golden type fixture | yes | data handling |
| E3 | engine | Snapshot by direct Arrow fetch: one timestamp, ordered Parquet, atomic staging, deadline and cancel | yes | consistency, cancellation |
| E4 | engine | Snapshot by unload: stage or bucket, part manifest, read through the SRC-PREFIX reader, cleanup | yes, with a bucket | staged data left behind |
| E5 | engine | Pipeline wiring, public surface, engine doc page | T1 | frozen surface |
| REL | engine | release | none | low |
| C1 | CLI | Repin; `io/_<system>.py`; connection reference and requirement; prepare-time arm; run card | yes | version pin, secrets |
| C2 | CLI | `decoy doctor` row, the guide (grants, role chain, key pair setup), QA checklist rows | none | low |

E4 can ship after C1: direct fetch alone is a usable source for tables that fit the fetch window.

### 9.2 Target (stages 6 to 10), mirroring the F01 slices

| Slice | Repo | Content | F01 counterpart |
|---|---|---|---|
| T0 | engine | Spike: whole-set DML publish, rollback, cancel, lost commit, grants and policies kept | E0 |
| T1 | engine | Target config arm, compile check, type map in the write direction | E1 |
| T2 | engine | Read-only inspection: structure digest, privileges, policies, bookkeeping row reader | E2 |
| T3a | engine | Stage and load: upload parts, create staging tables, `COPY`, verify row counts against the manifest | none (new) |
| T3b | engine | Publish transaction, bookkeeping row, reconcile, restore (identity, statistics), cleanup | E3a to E3b |
| T3c | engine | Pipeline level and public surface, engine doc | E3c |
| REL, C1, C2 | both | as for the source | REL, C1, C2 |

### 9.3 Slices to build once and share

| Slice | Why it is separate |
|---|---|
| Live lane per system | a marker that skips without credentials and fails when the lane requires it, as `pg_integration` and `DECOY_REQUIRE_PG` do; a per-run schema dropped in `finally`; a sweep for leftovers |
| Database adapter contract | pull the stage table of section 4 out of the PostgreSQL code after 64b and before the second database, as X-06 says |
| Connection references | one rule for every database; the requirement names differ |
| Staging through object storage | the same for Snowflake external stages, Redshift, BigQuery and Databricks; depends on SRC-PREFIX (read) and CLOUD-CHUNKED (write) |

### 9.4 Order and parallel work

- 64b first: it sets the config, reference and CI-lane patterns every later source copies.
- The second database and the first warehouse can build in parallel after the adapter contract is
  pulled out; they share no module.
- Within one system the engine slices are serial (E1 to E5); C2 can be written beside E4.
- A second warehouse costs less than the first: stages 1, 4, 6 and 10 are mostly shared.
- Size, by the candidates' scale: a source is M to L (about 6 to 9 slices with the lane); a target is L
  (about 9 to 10).

## 10. Spike cells (prove before product code)

Each is a fact the vendor pages do not settle. A cell that fails changes the design, as cell e did for
F01.

| # | System | Question |
|---|---|---|
| 1 | Snowflake | Does `AT(TIMESTAMP => t)` work inside the query of `COPY INTO <location>`? |
| 2 | Snowflake | What Arrow types come back for `NUMBER(38, s)`, the three timestamp types, `VARIANT` and `BINARY`? |
| 3 | Snowflake | Is the unloaded Parquet schema stable across runs with `ENABLE_UNLOAD_PHYSICAL_TYPE_OPTIMIZATION = FALSE`? |
| 4 | Snowflake | Do several `INSERT OVERWRITE` statements in one transaction publish together and roll back together, with grants and policies kept? |
| 5 | Snowflake | Does `SYSTEM$CANCEL_QUERY` from a second session stop a running `COPY`, and what does the blocked call return? |
| 6 | Redshift | Do several `UNLOAD` statements in one transaction read one snapshot? Is a leading `SELECT` needed? |
| 7 | Redshift | Parquet output for `TIMETZ`, `CHAR` and wide `DECIMAL` |
| 8 | Redshift | `DELETE` plus `INSERT ... SELECT` for many tables in one transaction: rollback, lock behaviour, error 1023 under SERIALIZABLE |
| 9 | Redshift | What happens to grants and to regular views on a rename swap? |
| 10 | Any | After a dropped connection during `COMMIT`, does reading the bookkeeping row on a new session settle the outcome? |
| 11 | Any | Does a role subject to a masking or row policy get an error or silent data, and can inspection detect the policy with the read role's rights? |

## 11. Testing and upkeep

- **No vendor ships a local warehouse.** Emulators help with SQL shape only. fakesnow runs Snowflake SQL
  on DuckDB in process; it has partial stages and `COPY INTO` and no access control. LocalStack has a
  licensed Snowflake emulator. moto mocks the Redshift control plane and a static Data API result, with
  no SQL engine. A PostgreSQL container is not a Redshift stand-in (section 3).
- **Test tiers.** Pure functions (SQL text, identifiers, type rules, error classes); a fake behind the
  driver seam (one timestamp for every table, cleanup on failure, cancel on deadline); recorded catalog
  and Arrow fixtures; the live lane.
- **Golden type fixture.** One table with one column of every type, per system. Its recorded output is
  the type-map report's ground truth, and its diff is the review artefact for a driver bump.
- **What triggers an update.** Dependabot for driver releases and advisories; put warehouse drivers in
  their own group so a bump runs the live lane. Vendor behaviour changes that no package update shows:
  Snowflake behaviour change bundles (monthly; a bundle can be enabled early in the test account with
  `SYSTEM$ENABLE_BEHAVIOR_CHANGE_BUNDLE`), Redshift's published "upcoming behavior changes" and its
  current and trailing tracks. Snowflake supports a client version for at least two years and can block
  older ones.
- **Recurring chores.** Rotate the lane's key pair; watch the credit cap; sweep leftover schemas and
  staged files.

## 12. Open questions for the owner

1. **Redshift.** It is on no row. Is it a 1.x source, a backlog candidate under X-06, or out?
2. **Staging location for Snowflake.** Internal stage only (no customer bucket, simplest), external
   stage only (reuses our S3 and GCS code, needs a storage integration), or both?
3. **Second target.** After row 86, is the next write target a transactional database (reuses F01) or a
   warehouse (needs sections 6.3 to 6.5)?
4. **Driver choice.** Vendor connectors (`snowflake-connector-python`, `redshift_connector`) or ADBC?
   The ADBC Snowflake, Redshift and BigQuery drivers moved in 2026 from Apache to the ADBC Driver
   Foundry; the Redshift driver's source is private and its binaries carry a "Permissive Binary
   License". That needs a license-policy decision before a plan picks it.
5. **Whole-set atomic publish on a warehouse.** Keep the row 86 promise for every target, or allow a
   per-table publish with a stated weaker guarantee where the warehouse cannot do better?

## 13. Sources

All read 2026-12-17. `SF` is docs.snowflake.com/en, `RS` is docs.aws.amazon.com/redshift/latest, `BQ` is
docs.cloud.google.com/bigquery/docs, `DBX` is docs.databricks.com/aws/en, `PG` is
postgresql.org/docs/current.

| Group | Pages |
|---|---|
| SF read | `SF/developer-guide/python-connector/python-connector-api`, `.../python-connector-pandas`, `.../python-connector-distributed-fetch`, `SF/user-guide/querying-persisted-results`, `SF/sql-reference/sql/copy-into-location`, `SF/user-guide/data-unload-considerations`, `SF/sql-reference/parameters`, `SF/sql-reference/sql/get` |
| SF snapshot and catalog | `SF/sql-reference/constructs/at-before`, `SF/user-guide/data-time-travel`, `SF/sql-reference/transactions`, `SF/sql-reference/account-usage`, `SF/sql-reference/sql/show-primary-keys`, `SF/sql-reference/functions/get_ddl`, `SF/sql-reference/identifiers-syntax`, `SF/sql-reference/constraints-overview`, `SF/user-guide/tables-hybrid` |
| SF write | `SF/sql-reference/sql/put`, `SF/sql-reference/sql/copy-into-table`, `SF/user-guide/data-load-considerations-prepare`, `SF/sql-reference/sql/insert`, `SF/sql-reference/sql/create-table`, `SF/sql-reference/sql/alter-table`, `SF/sql-reference/sql/grant-privilege`, `SF/user-guide/object-clone`, `SF/sql-reference/sql/merge`, `SF/user-guide/querying-sequences`, `SF/user-guide/data-load-snowpipe-intro` |
| SF access | `SF/user-guide/security-mfa-rollout`, `SF/user-guide/key-pair-auth`, `SF/user-guide/programmatic-access-tokens`, `SF/user-guide/workload-identity-federation`, `SF/developer-guide/python-connector/python-connector-connect`, `SF/user-guide/network-policies`, `SF/user-guide/admin-security-privatelink`, `SF/user-guide/security-access-control-privileges`, `SF/user-guide/security-column-intro`, `SF/user-guide/security-row-intro`, `SF/user-guide/data-load-s3-config-storage-integration`, `SF/user-guide/data-load-gcs-config`, `SF/user-guide/warehouses-considerations` |
| SF upkeep | `SF/release-notes/intro-bcr-releases`, `SF/release-notes/bcr-bundles/managing-behavior-change-releases`, `SF/release-notes/requirements`, github.com/tekumara/fakesnow, docs.localstack.cloud/snowflake/features/ |
| RS read | `RS/dg/r_UNLOAD.html`, `RS/dg/unload-super.html`, `RS/dg/declare.html`, `RS/mgmt/data-api.html`, the redshift_connector README (github.com/aws/amazon-redshift-python-driver) |
| RS snapshot and catalog | `RS/dg/c_serial_isolation.html`, `RS/dg/r_BEGIN.html`, `RS/dg/r_SVV_TABLES.html`, `RS/dg/r_PG_TABLE_DEF.html`, `RS/dg/r_SHOW_TABLE.html`, `RS/dg/r_SHOW_CONSTRAINTS.html`, `RS/dg/r_CREATE_TABLE_NEW.html`, `RS/dg/r_names.html`, `RS/dg/c_unsupported-postgresql-features.html` |
| RS write | `RS/dg/copy-usage_notes-copy-from-columnar.html`, `RS/dg/loading-data-files-using-manifest.html`, `RS/dg/t_splitting-data-files.html`, `RS/dg/copy-parameters-data-load.html`, `RS/dg/r_INSERT_30.html`, `RS/dg/r_TRUNCATE.html`, `RS/dg/r_ALTER_TABLE_APPEND.html`, `RS/dg/r_ALTER_TABLE.html`, `RS/dg/t_updating-inserting-using-staging-tables-.html`, `RS/dg/r_MERGE.html`, `RS/dg/r_CTAS_usage_notes.html`, `RS/dg/r_DROP_TABLE.html`, `RS/dg/r_CREATE_VIEW.html`, `RS/dg/copy-parameters-data-conversion.html`, `RS/dg/t_Analyzing_tables.html`, `RS/dg/r_VACUUM_command.html` |
| RS access | `RS/mgmt/authorizing-redshift-service-chaining-roles.html`, `RS/mgmt/default-iam-role.html`, `RS/dg/copy-usage_notes-access-permissions.html`, `RS/dg/r_GRANT.html`, `RS/dg/t_rls_usage.html`, `RS/dg/t_ddm-considerations.html`, `RS/mgmt/managing-cluster-cross-vpc.html`, `RS/dg/r_statement_timeout.html`, `RS/dg/r_CANCEL.html`, `RS/mgmt/serverless-billing.html`, `RS/mgmt/amazon-redshift-limits.html` |
| RS upkeep | `RS/mgmt/behavior-changes.html`, `RS/mgmt/tracks.html`, moto.readthedocs.io (services redshift and redshift-data), docs.localstack.cloud/aws/services/redshift/ |
| BQ | `BQ/reference/storage`, `BQ/exporting-data`, `BQ/access-historical-data`, `BQ/time-travel`, `BQ/transactions`, `BQ/batch-loading-data`, `BQ/reference/rest/v2/Job`, `BQ/loading-data-cloud-storage-parquet`, `BQ/primary-foreign-keys`, `BQ/identity-columns`, `BQ/access-control`, `BQ/column-data-masking-intro`, `BQ/using-row-level-security-with-features`, docs.cloud.google.com/bigquery/quotas |
| DBX | `DBX/dev-tools/python-sql-connector`, `DBX/delta/history`, `DBX/transactions/`, `DBX/sql/language-manual/delta-copy-into`, `DBX/volumes/volume-files`, `DBX/sql/language-manual/sql-ref-syntax-ddl-create-table-using`, `DBX/delta/selective-overwrite`, `DBX/tables/constraints`, `DBX/dev-tools/auth/pat`, `DBX/data-governance/unity-catalog/manage-privileges/privileges`, `DBX/data-governance/unity-catalog/filters-and-masks/`, `DBX/sql/language-manual/parameters/statement_timeout` |
| PG | `PG/populate.html`, `PG/app-pgdump.html`, `PG/sql-copy.html`, `PG/sql-set-constraints.html`, `PG/functions-sequence.html`; the full list is section 2 of the F01 plan |
| Tools | docs.airbyte.com/integrations/destinations/snowflake, `/redshift`, `/bigquery`; docs.airbyte.com/platform/using-airbyte/core-concepts/direct-load-tables; fivetran.com/docs/destinations/snowflake/setup-guide; fivetran.com/docs/deployment-models/hybrid-deployment; github.com/dbt-labs/dbt-adapters (the `table.sql` materializations of dbt-snowflake and dbt-redshift); docs.getdbt.com/reference/resource-configs/grants; github.com/spark-redshift-community/spark-redshift; SF/user-guide/spark-connector-use; arrow.apache.org/adbc/current/driver/index.html; adbc-drivers.org/drivers/snowflake/ and `/redshift/`; docs.tonic.ai/app/workflows/data-generation-run-job/data-generation-process; developer.perforce.com/delphix/continuous-compliance/docs; greenmask.io/docs/greenmask/commands/restore; github.com/nucleuscloud/neosync; github.com/Wisser/Jailer |

Not researched: Redgate Test Data Manager, Informatica TDM, IBM Optim, K2view, Gretel, Synthesized.
MySQL and SQL Server (DB-NEXT) are outside this page; their plan needs its own survey.
