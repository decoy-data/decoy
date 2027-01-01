# 1.x Section 1: Fast and solid (fix releases and 0.1.1)

Status: plan

The per-release detail of Section 1. The overview, the section tables and the rules are in
[releases-1x.md](../releases-1x.md#release-schedule).

## Fix releases

A patch release carries fixes and internal cleanup. For a config or run that is valid today it never
changes a name, a default, an exit code, a reason string, a schema field or a report tag. Until 1.0 a
fix may change output bytes, and the changelog names the change (decided 2026-12-26). Cut one when a
fix is ready.

Windows support is a later 0.1.x release (decided 2026-12-04): rows 89 WIN-FEAS and 6 WIN-RUNNER
([release](../groups/release.md)). It has no code signing.

In order:

1. A fix that a user reports and that breaks a function or loses data, in its own patch.
2. Broken-today items from the inbox that miss 0.1.0, and row 24zr SETUP-NER-JSON ([release](../groups/release.md)).
3. The Maintenance rows and maintenance candidates in [health](../groups/health.md). This includes TNR-TEST-SIZE and TNR-REL-FALLBACK, and TNR-API-MANIFEST once 0.1.0 has shipped (decided 2026-12-10). The other TNR rows are placed in [post-1.0-plan.md](../post-1.0-plan.md).
4. GEN-VECTOR-STREAMS, TEXT-REDACT-RUST-SPLICE,
   FPE-CHECKSUM-NATIVE, PER-COLUMN-ROUTING, FAKER-NATIVE-WIDEN, LARGE-STRING-CAST and UF-DOMAIN are
   0.1.0 rows (decided 2026-11-22, fast path), not fix-release work. Output bytes must not change.
5. The patch entries of the corrective backlog, by theme, when a builder is free. Four themes and one
   warning are placed here (decided 2026-12-11; slots and order are in the [placement table](section-5.md#corrective-themes-placed-elsewhere)):
   - Signing keys and upgrade path ([corrective/release.md](../corrective/release.md)): the first upgrade
     a user does is the first release after 0.1.0, and a broken upgrade path locks users out.
   - The SCAN-DELIMITER warning ([scan](../groups/scan.md)): `decoy scan` and `decoy init` warn on
     stderr when a delimited file reads as one column whose header holds `;`, a tab or a vertical bar.
     A new stderr warning is not a contract change. The `--delimiter` flag is placed, see the [placement table](section-5.md#corrective-themes-placed-elsewhere).
   - Sentry scanners miss aliases and dynamic forms ([corrective/tests.md](../corrective/tests.md)): one
     shared AST scan helper. Every later row adds sentries.
   - Exception context and frame locals, and shared refusal builders
     ([corrective/leak.md](../corrective/leak.md)).
6. The corrective theme "Contract, strategy and reference pages behind the code"
   ([corrective/docs.md](../corrective/docs.md)) is not patch work. It goes in the launch documentation
   update, step 3b of the [development sequence](../future-work.md#sequence) (decided 2026-12-11).

## The speed program (fix releases and 0.1.1)

Goal decided 2026-12-10: every mask strategy and every generate provider runs native or on a fast
path on every route. Two strategy-by-route tables track it: one for the mask strategies, one for the
generate providers. Each table has one row per strategy or provider and one column per route.

| Plan | State | What it covers |
|---|---|---|
| Routing 1.x: engine the `routing-1x` plan (2026-12-10) on branch `E:plan/routing-1x` | in review | TNR-PLAN with ROUTE-RULES as one program, with the `stream_table` and `run_sequential` parts of TNR-LIFECYCLE; then PER-COLUMN-ROUTING-S2, UNIFIED-MULTI-TABLE, FK-CHUNKED-NATIVE. TNR-ROUTES lands after it, between two minors. The mask strategy-by-route table |
| Generate speed catalog: engine branch `E:plan/gen-speed` | planned; not written | the generate strategy-by-route table and the rows that close its gaps |
| CHUNK-PARALLEL ([run](../groups/run.md)) | not planned | several chunks in flight under the memory budget. Moved from 0.1.3 (decided 2026-12-10), so that all speed work comes before the benchmark sweep |
| RUST-DATE-TEXT ([mask](../groups/mask.md)) | not planned | Rust date parse and format, full-Unicode text paths, batch-level hash, index and group_key kernels. Moved from the old 0.1.2, so that all speed work comes before the benchmark sweep. About 3 slices |
| Text splice kernel limits ([corrective/engine-native.md](../corrective/engine-native.md)) | no plan yet | corrective theme, placed here on 2026-12-11: the row bound and the offset limit move inside the splice helper, and the speed floor is measured again (order: see the [placement table](section-5.md#corrective-themes-placed-elsewhere)) |
| FK-CHUNKED-HASH-CHILD ([run](../groups/run.md)) | not planned | the native hash child key on the chunked FK lane. FK-CHUNKED-NATIVE extends it, so it lands before or inside FK-CHUNKED-NATIVE in the routing program. It was "on demand" in the pool |
| Run-path audit rows ([run](../groups/run.md), [generate](../groups/generate.md)) | not planned | ROUTING-END-STATE (plan `E:plan/routing-end-state`, in progress), RUN-EVENTS, POSTMASK-KEYCHECK, OOC-FROM-PARENT, FK-LINK-NO-LOOKUP, SEQ-RETIRE, DATE-SHIFT-GLUE, PARQUET-WRITE-TUNE, EVIDENCE-HASH-NATIVE, ROUTE-PROBE-WORKER, ROUTE-RECORD, OOC-COLUMN-FALLBACK, OOC-TRANSFORMS, LINKED-CHECKS-BOUNDED, ROUTE-SET, OOC-SELF-REF, BOUNDED-PRICE and GEN-FAKER-POOL. From the 2026-12-11 audit of the 10M standard run (decided 2026-12-11). They sit in step 5 (speed and code health, after V1) and before the final benchmark sweep. OOC-FROM-PARENT, OOC-COLUMN-FALLBACK and OOC-SELF-REF have their release in the memory work of 0.1.1, and LINKED-CHECKS-BOUNDED in 0.1.3 (decided 2026-12-31) |

The candidate rows for the two plans are the speed rows from the strategy and route matrix
(2026-12-02) and the engine speed record (2026-11-19): FF-NATIVE-SEAM, OOC-NATIVE-GAPS,
MIXED-ARROW-ECHO, ROUTE-LABEL-TRUTH-HARDEN, OOC-QUARANTINE and OOC-DATE-BUCKET ([run](../groups/run.md));
KEYED-ID-NATIVE, WHOLE-COLUMN-KERNELS, TOKENIZE-BATCH,
NESTED-JSON-NATIVE, LARGE-STRING-DISPATCH, ARROW-MOVE and EXPR-ENGINE ([mask](../groups/mask.md));
GEN-VECTOR-DRAWS, GEN-EXPR-ENGINE and GEN-PER-COLUMN-REST ([generate](../groups/generate.md)). The plans
decide which rows each takes. Until then these rows keep the release "1.x".
OOC-DATE-BUCKET and the row-error channel of OOC-QUARANTINE are fixed: 0.1.1 (decided 2026-12-31). WHOLE-COLUMN-PREPASS
([run](../groups/run.md)) is also speed work, but it keeps its own slot: 0.1.2
(decided 2026-12-31).

The rule for every speed release (changed 2026-12-26): one release gives the same output for the same
input, seed and secret, on every route. Until 1.0 a row may change the output bytes against the release
before it. The changelog names the change.

## 0.1.1: run in production pipelines

Theme: the decided 0.1.0 goal is "use in production pipelines". Most pipelines read and write cloud
storage, and need a failed run to restart without redoing finished tables.

| Row or item | Group | What is left | Slices |
|---|---|---|---|
| Memory work: DECIMAL-CHUNKED, CALC-CHUNKED, QUARANTINE-CHUNKED | [run](../groups/run.md) | decimal, currency and calculated columns in chunks (decided 2026-12-31); setting bad rows aside in chunks (decided 2027-01-01) | not sized |
| Memory work: linked tables | [run](../groups/run.md) | the Parquet part of LINKED-CHUNKED; OOC-DATE-BUCKET, OOC-COLUMN-FALLBACK, OOC-SELF-REF, OOC-FROM-PARENT and the row-error channel of OOC-QUARANTINE, so linked jobs with shifted dates, `fpe` keys or a table that points to itself run on disk (decided 2026-12-31) | not sized |
| 64 CLI-CLOUD | [connect](../groups/connect.md) | EC2b to EC5, REL-C, CC1 to CC5 | about 9 |
| 85 F23 resume, CLI half | [run](../groups/run.md) | R2 to R5 (RE1 and R1 are merged) | 4 |
| SEAM-REASONS | [run](../groups/run.md) | not planned; PER-COLUMN-ROUTING moved to 0.1.0 and the first decline reason ships inside 0.1.0 row ROUTE-LABEL-TRUTH (decided 2026-11-22) | about 2 |
| 36 L2-cli, then 29 SCAN-MULTI S3-cli | [library](../groups/library.md), [scan](../groups/scan.md) | moved from 0.1.0 (decided 2026-11-22); 36 is merged (CLI #595); 29 has `--emit-config` in the SCAN-MULTI plan and a stub for `--compare` | 29 not re-sized |
| 32c SCAN-ML-MD | [scan](../groups/scan.md) | moved from 0.1.0: md as an opt-in model, the small model stays the default; M-2a3, M-2b re-cut, M-3 | about 3 |
| LANG-SIDECAR | [config](../groups/config.md) | DECOY-LANG S7 CLI half (engine half merged, #1047), moved from 0.1.0 (decided 2026-11-22) | 1 |
| BEHAVIOR-VERSION | [releases-1x.md](../releases-1x.md) | one behavior-version key for generation, detection and profiling (not three keys). No key means 0.1.0 behavior; `decoy init` writes the newest version. Additive, so not a 0.1.0 row. Not planned | about 2 |
| PIPE-PARAMS | [config](../groups/config.md) | step 1 `--param NAME=VALUE` and step 2 `--param-file`, in YAML and `.decoy`; moved from 0.1.2 (decided 2026-12-11); CLIENT-KEYS and RUN-PARAMS in 0.1.2 build on it. The [slice plan](../../plans/2026-12-10-1-2a-secret-stores-params.md) was written for 0.1.2 and its release split is superseded: a re-plan of the 0.1.1 lane is pending, so the row is not ready to build | not sized |
| MASK-KEEP.1 to .3 | [mask](../groups/mask.md) | card BIN (.2) is merged; .1 and .3 are built on branches, port them (email domain, IP prefix); moved from 1.9 (decided 2026-12-11) | about 3 |
| SRC-PREFIX | [connect](../groups/connect.md) | a folder, glob or cloud prefix of Parquet part files read as one table; moved from 0.1.2 (decided 2026-12-14) because warehouse exports write many part files; plan it with the WAREHOUSE.1 multi-part reader design (strict schema match across parts, fixed part order, bounded memory); needs row 64 for cloud paths | not sized |
| INIT-RULES | [config](../groups/config.md) | user rule files override the `decoy init` suggestions (global, client, then pipeline; the nearer source wins); the row already said 0.1.1, now listed in this table (2026-12-14) | not sized |
| OUTPUT-CASE | [mask](../groups/mask.md) | a column option for the letter case of masked or generated text; placed in 0.1.1 (decided 2026-12-24); no plan yet | not sized |
| 82-E3b (fill) | [connect](../groups/connect.md) | merged (engine #1043) | 0 |
| INTL-IDS.1 (fill) | [mask](../groups/mask.md) | merge #671 | 1 |
| TARGET-DUP-REFUSE (fill) | [releases-1x.md](../releases-1x.md) | two tables written to one target: warn at compile (a new refusal would break configs valid today). Pending check, see below | 1 |

Moved in on 2026-12-11: PIPE-PARAMS from 0.1.2 and MASK-KEEP.1 to .3 from 1.9. MASK-KEEP is opt-in and
built, and no other release blocks it. PIPE-PARAMS must land before CLIENT-KEYS. If 0.1.1 does not fit,
MASK-KEEP moves to 0.1.2 as fill; PIPE-PARAMS stays.

Moved out on 2026-12-10: 64b CLI-DB-SRC (about 5 slices, with its Postgres CI lane) goes to 0.1.5,
because the database sources were put in Section 2. Nothing moved back in its place. 0.1.1 was the
largest minor.

Other fill: job-outcome notifications ([run](../groups/run.md)); the corrective-backlog minor on the subset signal in `decoy.mask()` and `decoy tokenize`.

If 0.1.1 does not fit, SEAM-REASONS moves to 1.6 as fill.

TARGET-DUP-REFUSE is pending a check. Data loss is a V1 blocker under the V1 bar, so the orchestrator
first checks whether main already refuses two tables written to one target (engine #589 added
`target_identity`). If main loses data, the item moves to 0.1.0 as a refusal.

Depends on: 0.1.0 rows 61 (CLI delivery) and 59 (F22).

## The benchmark sweep (end of Section 1)

Two benchmarks run (decided 2026-12-11). The step 3a launch benchmark runs before the speed
work, after QA and before V1 is complete. It measures V1 as shipped, fills the website tables, and makes
no strategy-by-route claims. The step 6 final sweep, described here, is gated on the speed work being
complete. It does not wait for 0.1.1 rows that are not speed work. The final sweep measures every mask
strategy and every generate provider on every route, and puts the numbers in the two strategy-by-route tables. The release notes and the proof manifest carry the
before and after numbers, as the named speed slots require ([post-1.0-plan.md](../post-1.0-plan.md)).
