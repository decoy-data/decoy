Status: plan

# After 0.1.0: what ships in 1.x and what waits for 2.0

Part of the roadmap: [ROADMAP.md](../ROADMAP.md). Path shorthand (`E:`, `C:`, `P:`, vault) is defined there.
In short (decided 2026-11-18): anything that does not break the contract is 1.x; anything that breaks it is 2.0.
Decided 2026-11-22: the labels v1+ and V2 are retired. Work built or planned on a branch under them is 1.x, scheduled in [releases-1x.md](releases-1x.md).
This page holds the rule. The items it used to list moved on 2026-11-18: see "Where the items are" below.
(decided 2026-12-26) The first release is 0.1.0. "1.x" is the name of the program that follows it: see [release names](../ROADMAP.md#release-names). The contract below binds from 1.0 on; until then a 0.1.x release may break it, and the changelog names the break.
This page replaces `out-of-scope.md`. Direction decided 2026-11-16.

## The rule

After the CLI ships 0.1.0, any change that keeps the contract the same is a 1.x release, whatever the
roadmap called it before. "V2" now means 2.0.0 only, and 2.0.0 means a change that breaks the contract.

The contract is the REL-GATE versioning freeze (roadmap row 93 and [release-gates.md](release-gates.md)):
CLI commands and flags, exit codes (including 6), the result schema, the YAML config schema, the reason
registry, versioned report tags (`name/vN`, for example `post-scan-integrity/v3`), install and signature
verification, and the engine compatibility contract (engine `docs/compatibility-contract.md`: artifact
formats, the vault, determinism, the public API, disguises).

Every item has one bucket:

| Bucket | Meaning |
|---|---|
| Before 1.0 freeze | Would be 2.0 if it shipped after the stable 1.0, but can be done before it. The ones done for 0.1.0 were 0.1.0 rows in a group file. |
| 1.x minor | Adds a command, flag, option, format or feature, or turns a refusal into a success. Every existing valid config and run still gives the same result. |
| 1.x patch | A fix or an internal cleanup with no user-visible change. |
| 2.0 | Removes or renames a public name, changes a default output or the determinism of an existing config, changes the meaning of an exit code or reason, or drops an old config key or report tag. |

Four tests decide, in this order. (1) Does a name, default, output byte, exit code, reason string, schema
field or report tag change for a config or run that is valid today? Then it is 2.0, or before 1.0 freeze if
it can be done now. (2) Can it be done by adding something next to the old behavior? Then 1.x minor.
(3) Does nothing user-visible change? Then 1.x patch. (4) Could the design go either way? Then write
"1.x if <design>, else 2.0" and name the design that keeps it 1.x. A new refusal of something that works
today is a contract change. A new warning on stderr is not.

Where the source says "V2", "V2-LOG", "post-V1" or "V1+", read the bucket on this page instead. The 1.x ids of the old V1+ and V2 branches are in the alias table of [releases-1x.md](releases-1x.md).

## Where the items are

| Bucket | Home |
|---|---|
| Before 1.0 freeze | 0.1.0 rows: PROP-FALLBACK (24zi), PROP-SURFACE (24zj), PROP-SHIMS (24zk), FREEZE-OUTPUT in the group files; open choices in [inbox.md](inbox.md) |
| 1.x minor | "Candidates with no plan yet" under Later in each [group file](groups/); platform-only ones in [platform-parked.md](platform-parked.md) |
| 1.x patch | "Maintenance candidates" in [groups/health.md](groups/health.md) |
| 2.0, and "2.0 only if built the other way" | [2.0-holding.md](2.0-holding.md) |

## The five sections of 1.x

Decided 2026-12-10: the releases after 0.1.0 are cut into four sections, in this order. Section 5 was
added on 2026-12-11 for the two backlogs. The minors of each
section are in the release schedule of [releases-1x.md](releases-1x.md#release-schedule). Minor numbers
inside a section may still shift, because no product decision is locked until the release is called.

| Section | Releases | What it holds |
|---|---|---|
| 1. Fast and solid | fix releases and 0.1.1 | Windows, the fix releases with the small TNR rows as fill, the routing and native-speed program, 0.1.1 run in production pipelines; the final benchmark sweep (step 6) once the speed work is done |
| 2. Enterprise ready | about 0.1.2 to 0.1.5 | secrets and keys, proof, larger runs with vaults and buckets, Azure Blob, install methods and support policy, database and warehouse sources (read only) |
| 3. Breadth | about 1.6 to 1.13 | generate completeness, joint-distribution synthesis, file formats, masking options and policy, quality contracts and privacy risk, the rest of the evidence work, scan baselines, nested data |
| 4. Later | after Section 3 | database write-back (row 86 F01) and application-ready databases, the platform restart, 2.0 |
| 5. Backlog releases | beside Sections 1 to 4, then after Section 4 | the feature-backlog items with no release and the corrective themes that no scheduled row needs first, cut into lanes that can be built in parallel ([section-5.md](releases-1x/section-5.md)) |

There are two benchmarks, in the order of the [development sequence](future-work.md) (decided
2026-12-11): the step 3a launch benchmark after QA, and the step 6 final sweep once the speed work is
done. The rule is in [releases-1x.md](releases-1x.md). The release field of a slot below names its minor.

## Named 1.x speed slots

Decided 2026-11-19: work from the engine speed and route record `E:docs/records/2026-11-19-engine-speed-and-route-completeness.md` (engine #715) that had no row became named slots.
Each slot is a row in the Later table of its group file, tagged with its release. The rule for every
1.x speed release (changed 2026-12-26): one release gives the same output for the same input, secret and
config, on every route. Until 1.0, a slot may change the output bytes against the release before it. The
changelog then names the change. The release notes and the proof manifest carry the before and after numbers.

Decided 2026-11-22 (scope cut): rows 36, 29 and 32c, F09 rotation and remap (79b), F25 quotas (58b), the GEN-TYPES distribution families (24qb), DELIV best-effort (61b), F26 `decoy cleanup` (74b) and the DECOY-LANG sidecar (LANG-SIDECAR) moved from 0.1.0 to the slots below. They are not speed slots, but the same rule applies to them.

(decided 2026-11-22): the speed slots below that were fix releases or 0.1.1 (GEN-VECTOR-STREAMS, TEXT-REDACT-RUST-SPLICE, FPE-CHECKSUM-NATIVE, PER-COLUMN-ROUTING) moved into 0.1.0, and FAKER-NATIVE-WIDEN, LARGE-STRING-CAST and UF-DOMAIN are firm 0.1.0. Engine fast-path gaps close in 0.1.0. SEAM-REASONS stays a candidate; its first decline reason ships inside ROUTE-LABEL-TRUTH.

| Release | Slot | Group |
|---|---|---|
| a later 0.1.x release | 89 WIN-FEAS and 6 WIN-RUNNER: Windows support, no code signing (decided 2026-12-04) | [release](groups/release.md) |
| 0.1.1 | 36 L2-cli, then 29 SCAN-MULTI S3-cli | [library](groups/library.md), [scan](groups/scan.md) |
| 0.1.1 | LANG-SIDECAR (DECOY-LANG S7, compiled pipeline fingerprint in run evidence) | [config](groups/config.md) |
| 0.1.1 | INIT-RULES (user rule files override `decoy init` suggestions; `decoy rules`) | [config](groups/config.md) |
| 0.1.1 | 32c SCAN-ML-MD as an opt-in model (the small model stays the default) | [scan](groups/scan.md) |
| 0.1.1, speed program (was 0.1.2) | RUST-DATE-TEXT | [mask](groups/mask.md) |
| 0.1.1 | OUTPUT-CASE (the letter case of output text) | [mask](groups/mask.md) |
| 0.1.2 (Section 2, beside CLIENT-KEYS) | 79b F09 rotation and remap | [mask](groups/mask.md) |
| 0.1.2 (after PIPE-PARAMS in 0.1.1) | PROJECT-LAYOUT (mandatory project folders, `layouts/`) | [config](groups/config.md) |
| 1.6 (was 0.1.2) | 24qb GEN-TYPES E1b distribution families | [generate](groups/generate.md) |
| 0.1.1, speed program (was 0.1.3; moved so that all speed work comes before the benchmark sweep) | CHUNK-PARALLEL | [run](groups/run.md) |
| 0.1.3 | 58b F25 quotas, opt-in with no default quota | [run](groups/run.md) |
| 0.1.3 | 74b F26 `decoy cleanup` and stage reclaim | [run](groups/run.md) |
| fix releases (fill) | TNR-TEST-SIZE, TNR-REL-FALLBACK; TNR-API-MANIFEST after 0.1.0 (manifest only) | [health](groups/health.md) |
| Section 1, speed program (fix releases and 0.1.1) | TNR-PLAN with ROUTE-RULES as one program, with the `stream_table` and `run_sequential` parts of TNR-LIFECYCLE; then PER-COLUMN-ROUTING-S2, UNIFIED-MULTI-TABLE, FK-CHUNKED-NATIVE. Plan: engine `docs/plans/2026-12-10-routing-1x.md` on branch `plan/routing-1x`, in review | [run](groups/run.md), [health](groups/health.md) |
| Section 1, speed program (fix releases and 0.1.1) | The generate speed catalog: every generate provider native or fast on every route, tracked as one strategy-by-route table. Plan: engine branch `plan/gen-speed`, planned, not written. The mask strategies get the same table through the routing plan | [generate](groups/generate.md), [run](groups/run.md) |
| 1.x, between two minors, after the routing program | TNR-ROUTES (the `execution/` package moves touch every open branch, so they land while few branches are open) | [health](groups/health.md) |
| 1.6 (before or inside) and 1.9 (were 0.1.2 and 1.7: the identifiers minor and the masking options minor) | TNR-DESCRIPTORS and TNR-REDACT-CATALOG, before the minors that add identifiers and masking options add more copied tables | [health](groups/health.md) |
| 1.x, with the minor that next touches each function | the other three TNR-LIFECYCLE functions (`_build_seed_envelope`, `train_and_evaluate`, `_mask_chunk_native`) | [health](groups/health.md) |
| 1.x, fill, each with the row named in its After column | TNR-OOC-PASS, TNR-CHECK-TABLE, TNR-POSTCHECK-ONE, TNR-REASON-CATALOG, TNR-STAGE-DIR, TNR-CLI-PUBLISH, TNR-CLI-RUN-STATE, TNR-CLI-COMMANDS (structure review pass 2, 2026-12-23; no release chosen yet) | [health](groups/health.md) |
| 1.x, last | STRUCTURE-REVIEW (the end-of-1.x pass; the engine pass ran 2026-11-25, and a second engine pass and an early CLI pass ran 2026-12-23). It grades what is left after the TNR rows and lists the 2.0 items | [health](groups/health.md) |
| 0.1.3 | 61b DELIV best-effort and exit 6 (0.1.0 refuses `best_effort` at validate) | [run](groups/run.md) |
| On request (decided 2026-12-22) | PIP-NATIVE-EXTRA | [release](groups/release.md) |
| 1.x | OOC-QUARANTINE, then OOC-DATE-BUCKET | [run](groups/run.md) |
| 0.1.1, routing program, before or inside FK-CHUNKED-NATIVE (was 1.x, on demand) | FK-CHUNKED-HASH-CHILD | [run](groups/run.md) |
| 1.x, speed program (step 5, after V1; decided 2026-12-11) | ROUTING-END-STATE, RUN-EVENTS, POSTMASK-KEYCHECK, OOC-FROM-PARENT, FK-LINK-NO-LOOKUP, SEQ-RETIRE, DATE-SHIFT-GLUE, PARQUET-WRITE-TUNE, EVIDENCE-HASH-NATIVE, ROUTE-PROBE-WORKER, ROUTE-RECORD, OOC-COLUMN-FALLBACK, OOC-TRANSFORMS, LINKED-CHECKS-BOUNDED, ROUTE-SET, OOC-SELF-REF, BOUNDED-PRICE | [run](groups/run.md) |
| 1.x, speed program (step 5, after V1; decided 2026-12-11) | GEN-FAKER-POOL | [generate](groups/generate.md) |

## Corrective backlog (vault)

The vault holds the corrective backlog in one file, `handoffs/V2-CORRECTIVE-BACKLOG.md`, merged on 2026-11-16 from two
overlapping copies (nothing was dropped: every line of both is in the merged file). Each of its 528 entries carries a
bucket tag. The tags are a first pass. These are the counts:

| Bucket | Entries |
|---|---|
| 1.x patch | 436 |
| 1.x minor | 17 |
| either (1.x if a named design, else 2.0) | 38 |
| before 1.0 freeze | 2 (now in FREEZE-OUTPUT and FREEZE-SURFACE) |
| 2.0 | 0 |
| V1 (entry says it stays V1 or was kept V1) | 16 |
| check (needs a decision or a fact) | 10 |
| n/a (index rows and notes) | 9 |

## Open questions

1. Reason codes (audit B9): 68 of 69 platform codes and others are unreferenced in the engine and CLI. Record the platform
   consumer, or remove the code before the freeze?
2. Package A: A1, A3, A4 and A8 are 0.1.0 work (row 24zi) because each turns a run that works today into an
   error, and A8 changes the exit code of a run with no outputs from success to failure. A2, A5, A6 and A7 turn a
   fallback into an error only on a broken install or an internal bug and are kept as 1.x patch. Confirm the split.
3. F17 and F27: the companion scope marks them V1 and the old list kept them as V2. Which is right? This page treats them
   as 1.x minor.
4. Which public renames belong in "Before 1.0 freeze" for the detection taxonomy split and the F22 names?
5. Does the platform API count as contract? The rule above lists the CLI and the engine. The backlog's platform entries are
   tagged for that reading (patch unless named otherwise).
6. The ten `check` entries in the vault file (`grep '\[check:'`) each name the open question or the missing fact.
7. Platform V2 plan feature 1 (reversible tokenization vault, de-tokenize half) waits on an auth-model decision: who may
   de-tokenize, under what policy, with what key custody.

## Notes kept from closed plans

- Column-shape candidates not built (decided 2026-11-21): exact Decimal bucketize and fractional top_code; named shapes (shape us_date = date(...)) and a table-level shape block; typed CSV reading (csv(..., types: {...})); `as` on keep and link columns; optional windowed_date anchor_format (default iso8601). Each is an output change with its own row.
