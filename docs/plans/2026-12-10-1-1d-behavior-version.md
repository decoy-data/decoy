Status: plan

# Decoy 1.1d: BEHAVIOR-VERSION, one key that pins behavior

Rules consulted: dev-rules `README.md`, `00-universal.md`, `risk-and-exceptions.md`, `development-loop.md` (PLAN, REMEDIATE round cap), `testing.md` (Test depth), `architecture.md`, `cross-cutting-concerns.md`, `proportionality.md`, `reuse-first.md`, `scope-discipline.md`, `api-and-compatibility.md`, `release-and-rollback.md`; CLI `CODEMAP.md` ("Where Things Go").

Owner: Cam. Author: planner (Architect role). Date: 2026-12-10. Revision 1 of this file. It was section 6 of the 1.1 program plan, which Codex refused at `9c36ddf62`. Bases: CLI `origin/main` `c893f958`, engine `origin/main` `696a0b5c0` (0.28.14).

Reviewed alone. Sibling plans: 1.1a `docs/plans/2026-12-10-1-1-production-pipelines.md` (the shared proof P0, the releases and the file order), 1.1b (resume), 1.1c (evidence sidecar).

Anchors: a path that starts with `src/decoy/` or `tests/` is in the CLI repo. `E:` is the engine repo, and an `E:` path with no folder prefix is under `src/decoy_engine/`. Risk: R2 for both slices.

## 0. Why this plan exists, and what it answers

Owner direction, 2026-12-10: generation and date levers that change output bytes land after 1.0 behind this key. So the contract covers versioned output end to end: the config, the plan, the records, fit, the snapshot and generate.

| Codex R2 finding | Answer |
|---|---|
| V1-6, first half: the plan asked for a different config hash and byte-identical plan YAML for an explicit `"1.0"`. The plan embeds the config hash and the serializer writes it (`E:plan/_serialize.py:100-110`) | 2.1: exact bytes are promised only for the absent key. For an explicit `"1.0"` the plan differs in the embedded config hash, and in nothing else |
| V1-6, second half: a non-default version written into a version-5 plan is accepted by an old reader, which drops the field | 2.2: a non-default plan carries `plan_version` 6, which every old reader already refuses (`E:plan/_serialize_declared.py:131-150`). The same rule for the snapshot. Test BV-13 |

## 1. Goal and today

**Goal.** A config written for 1.0 gives the same output on every 1.x engine. A user opts in to changed behavior with one line. A new project gets the newest behavior.

**Today on main.** No such key. The config has a schema `version: 2`, which is the file format. `GlobalSettings` forbids unknown keys (`E:config/_global_settings.py:112`), so an old engine refuses a config that has the new key. An unset optional block stays out of dumps so hashes do not move (`E:config/_pipeline.py:181-194`). The plan has `PLAN_VERSION = 5` (`E:plan/_types.py:38`); its reader refuses a version above its own (`E:plan/_serialize_declared.py:131-150`). The snapshot carries a `schema_version` (`E:profiling/_snapshot_values.py:468`). The CLI pins that the compile hash is the validated dump hash the run records (`tests/e2e/test_compile_explain_command.py:371`).

## 2. Behavior

### 2.1 Cases

| Case | Result |
|---|---|
| No key | 1.0 behavior on every 1.x engine. The config hash, the plan bytes, the plan hash, the snapshot bytes and the output bytes are what they are today, byte for byte |
| `global_settings.behavior_version: "1.0"` | 1.0 behavior and the same output bytes. The key is part of the config dump, so the config hash differs from the no-key config. The plan embeds that hash, so the plan differs in that one field. The plan has no `behavior_version` field and stays `plan_version` 5 |
| A listed version other than `"1.0"` | every behavior registered at or before that version, by position in the list, is on. The plan and the snapshot are written in their next format (2.2) |
| A version the engine does not list | refused at validate, before any read, with `config.behavior_version_unknown`. The message names the newest version this engine lists and never echoes the submitted text |
| `decoy init` | writes the newest version the engine lists |
| `decoy scan` or `decoy fit` with no pipeline | 1.0 behavior, unless `--behavior-version X` is given (OQ-6) |
| `decoy fit` | the fit request carries the version; fit-time handlers read it from the request |
| Generate from a snapshot | the pipeline's version and the snapshot's version must be equal. A mismatch is refused before any row is made, with the registered code `behavior_version_mismatch` |
| A record (run result, evidence manifest, run metadata, scan record) | carries `behavior_version` only when it is not `"1.0"`. These are reports; a reader that ignores the field loses no safety |

Versions are release names. A version exists only for a release that changed behavior (OQ-5). 1.1 lists `("1.0",)` unless a gated lever lands in 1.1.

### 2.2 Downgrade: a non-default artifact is refused by an old reader

An artifact that an engine executes must not be read by an engine that does not know its behavior version. Three artifacts are executed:

| Artifact | At `"1.0"` or no key | At another version | Why an old engine refuses it |
|---|---|---|---|
| The config | as today | has the key | `GlobalSettings` forbids unknown keys (`E:config/_global_settings.py:112`). Characterized by BV-12 on main |
| The plan | `plan_version` 5, no field | `plan_version` 6, with the field `behavior_version` | the reader refuses a version above its own with `plan.plan_version_unsupported` (`E:plan/_serialize_declared.py:131-150`). Characterized by BV-13 on main |
| The profile snapshot | today's `schema_version`, no field | the next `schema_version`, with the field | the snapshot reader must refuse a newer schema version. BV-14 characterizes that on main first. If the reader on main accepts it, BV-E1 stops and reports before it writes any non-default snapshot |

A 1.1 engine reads both plan versions and both snapshot versions. It writes version 6 and the next snapshot schema only for a non-default behavior version. With one listed version, 1.1 can write neither in production; the tests inject a test tuple.

### 2.3 Design notes

- One place for the fact: `E:behavior/_registry.py` holds the closed, ordered tuple of versions and one entry per gated behavior (`name`, `since`, summary). No other module holds a version literal.
- One question function, `behavior.enabled(version, name)`. It compares positions in the tuple, never strings: `"1.10"` sorts before `"1.9"` as text.
- A sentry walks the syntax tree of `src/` and fails on a comparison or equality test of a behavior-version value outside the registry module. It normalizes attribute access, `getattr(x, "behavior_version")` and `.get("behavior_version")`.
- When the function ships. The levers that need it are FIT-DATE-SHAPE, RUST-DATE-TEXT and GEN-POOL-WIDEN. If one has a passed plan when BV-E1 starts, BV-E1 ships `enabled` and the sentry, and that lever's first slice is the recorded caller; this row closes only after it merges. If none has, BV-E1 ships the tuple and this contract, and the first lever builds the function and the sentry to it (proportionality: code with no production caller does not merge). The same rule decides the version-6 writer and the next snapshot schema: the readers and the contract ship in BV-E1; the writers ship with the first non-default version.
- A handler reads the version from the compiled plan, or from the fit request at fit time, not from the raw config.
- Pattern: Rust editions (section 8).

### 2.4 Not promised

That a pre-release build's version list equals the released list. That an explicit `"1.0"` config has the same config hash or plan hash as a no-key config.

## 3. Invariants

- I-B1: for a config with no key, every persisted byte is what main writes. Structure: omit-when-unset in the config dump; no plan field and no snapshot field at `"1.0"`. Tests BV-1, BV-4, and P0 scenario `compile_output_no_key`.
- I-B2: an executed artifact of a non-default version is refused by every engine that does not list that version. Structure: 2.2. Tests BV-12 to BV-15.
- I-B3: a snapshot is generated only under the version it was fitted with. Test BV-8.
- I-B4: a version is compared only in the registry, by position. Tests BV-5, BV-6.

## 4. Slices

| Slice | Repo | Src lines | Content |
|---|---|---|---|
| BV-E1 | engine | ~280 | the tuple; the `GlobalSettings` field (`E:config/_global_settings.py:58`); the two refusal codes; omit-when-unset in the config; the plan reader for versions 5 and 6 and the snapshot reader for both schemas; the fit request field; the generate mismatch refusal; records omit `"1.0"`; the frozen schema snapshot and the contract note; `enabled`, the sentry and the two writers by the rule of 2.3 |
| BV-C1 | CLI | ~170 | `decoy init` writes the key in YAML and in `.decoy` text; `--behavior-version` on `scan` and `fit`; CLI records omit `"1.0"`; `decoy explain` text; docs; CHANGELOG. After the engine release that carries BV-E1 (REL-C or REL-2 of plan 1.1a) |

If BV-E1 passes about 400 source lines, it is split at the snapshot: config and plan first, fit and generate second. BV-E1 writes `E:config/_global_settings.py`, `E:config/_pipeline.py`, `E:plan/_serialize.py`, `E:plan/_serialize_declared.py`, `E:plan/_types.py` and the snapshot reader; no slice of the sibling plans writes them. BV-C1 writes `init.py`, the scan package and `evidence.py`; the order with L2, S3a, S7 and CC2b is in plan 1.1a, 14.2.

Budgets: BV-E1 changes no engine baseline file and no existing hash-stability test. BV-C1's P0 budget is "none"; `compile_output_no_key` stays byte-identical.

Named changes: N6 (`decoy init` writes `behavior_version`; "Changed"), N7 (new config key and the refusal `config.behavior_version_unknown`; "Added"), N16 (a record at a non-default version carries `behavior_version`; "Added"), N17 (generate refuses a snapshot of another version; "Added").

## 5. Acceptance tests, red first

BV-5 to BV-9 and BV-15 use a test-only tuple injected into the registry. BV-12 to BV-14 are characterization on main, in a tests-only PR before BV-E1.

| Test | Asserts | Mutation |
|---|---|---|
| BV-1 | every config of the hash-stability tests with no key keeps its hash | dump the key always |
| BV-2 | an unlisted version, a non-string and an empty string are refused at validate with the code; the error text holds no part of the submitted value | echo the value |
| BV-3 | the frozen `pipeline-config.schema.json` snapshot gains exactly one optional property; `docs/compatibility-contract.md` has the note | regenerate without the note |
| BV-4 | golden: `plan_to_yaml` for every no-key config of the plan golden tests is byte-identical to the file recorded on main. For the same config with an explicit `"1.0"`, the plan differs from the no-key plan in the embedded config hash field and in no other line, and is `plan_version` 5 | write the field always |
| BV-5 | with a test tuple `("1.0", "1.9", "1.10")` and an entry `since="1.10"`: `enabled` is false for `"1.0"` and `"1.9"`, true for `"1.10"` | compare the strings |
| BV-6 | the sentry fails on a seeded comparison written each of the three ways | match attribute access only |
| BV-7 | a fit at a test version records it in the snapshot, in the next schema; a fit at `"1.0"` writes a snapshot byte-identical to main's | read the version from a global |
| BV-8 | generate with a pipeline version that differs from the snapshot's is refused before a row is made, with the registered code and no value in the text | warn and continue |
| BV-9 | each record kind at `"1.0"` has no `behavior_version` key; at a test version it has it | write the key always |
| BV-10 (CLI) | `decoy init` output has the key with the engine's newest version, in YAML and in `.decoy`; `decoy validate` passes on it; the `.decoy` round trip keeps it | write a literal version in the CLI |
| BV-11 (CLI) | `decoy scan --behavior-version` with an unlisted value exits `EXIT_USAGE` before a read; the existing compile-hash test (`tests/e2e/test_compile_explain_command.py:371`) still passes | skip the check |
| BV-12 (main) | the engine at the base refuses a config with `global_settings.behavior_version` | none: characterization |
| BV-13 (main) | the plan reader at the base refuses a plan with `plan_version` 6 with `plan.plan_version_unsupported` | none: characterization |
| BV-14 (main) | the snapshot reader at the base refuses a snapshot with the next `schema_version` | none: characterization. Red here stops BV-E1 |
| BV-15 | a plan compiled at a test version has `plan_version` 6 and the field; a plan at `"1.0"` has `plan_version` 5 and no field; the 1.1 reader loads both | write the field into a version-5 plan |

## 6. Failure modes: class table

| # | Class | Where | Closing structure | Sentry or test | Mutation |
|---|---|---|---|---|---|
| 1 | Value-bearing output | the two refusal texts | fixed text; the submitted value is never echoed | BV-2, BV-8 | echo the value |
| 2 | Cleanup missing on an exit path | N/A: both refusals fire before any file or resource is opened | the refusal points | BV-2 and BV-8 assert no read | N/A: nothing is opened to clean |
| 3 | State that outlives its owner | a snapshot fitted at one version, used at another; a plan compiled by a newer engine | the snapshot records its version and generate refuses a mismatch; the format numbers of 2.2 | BV-7, BV-8, BV-13 to BV-15 | ignore the snapshot's version |
| 4 | Route parity and silent fallback | a handler that reads the raw config on one route and the plan on another; an old reader that drops the field | the version rides on the plan and the fit request; old readers refuse | BV-15, BV-13 | write the field into a version-5 plan |
| 5 | Referential integrity | N/A: 1.1 gates no behavior, so no key or relationship path changes; a later lever that touches keys answers this class in its own plan | none needed in 1.1 | BV-1 holds every no-key hash | N/A: no key path is edited |
| 6 | Untrusted input | the key in a config; the field in a stored plan or snapshot | checked against the closed tuple at load | BV-2, BV-15 | accept any string |
| 7 | TOCTOU, check then use | N/A: the version is resolved once at validate and carried on the plan; nothing re-reads the config later | the plan field | BV-15 | N/A: one read only |
| 8 | Weak test or fixture | one listed version makes every gated path unreachable | a test tuple injected into the registry; characterization of old readers on main | BV-5 to BV-9, BV-12 to BV-14 | run BV-5 with the production tuple |
| 9 | Refactor drift | the serializer edits | golden bytes on main; `compile_output_no_key` | BV-4 | reorder a plan field |
| 10 | Frozen contract | the config schema, the plan format, the snapshot format, reason codes | one optional property; version 5 unchanged; version 6 only for a non-default version; two new codes | BV-3, BV-4, registry snapshot tests | bump `PLAN_VERSION` for every plan |

## 7. Enumerations

### Exit paths

- An unlisted version: refused at validate, exit `EXIT_USAGE` (`src/decoy/cli/exit_codes.py:49`), before any read.
- A snapshot of another version: refused before any row is made; the exit comes from `exit_code_for` (`src/decoy/cli/exit_codes.py:208`).
- A plan or snapshot written by a newer engine: the existing refusal of the reader (`E:plan/_serialize_declared.py:131-150`).

### Routes

N/A for route-specific behavior: the version is resolved before routing and rides on the plan, so every route reads the same value.

- Run from a config: the version comes from `global_settings`.
- Run from a stored plan: the version comes from the plan field, or is `"1.0"` for a version-5 plan.
- Fit: the version comes from the fit request.

### FK shapes

N/A: 1.1 gates no behavior, so no FK path depends on the version. A later lever that changes key handling lists its FK shapes in its own plan.

### Fields

- `global_settings.behavior_version` (optional string).
- The plan field `behavior_version`, present only in `plan_version` 6.
- The snapshot field, present only in the next `schema_version`.
- `behavior_version` in the run result, the manifest, run metadata and the scan record, absent at `"1.0"`.

### Output surfaces

- The file `decoy init` writes (N6).
- The compiled plan and the snapshot (2.2).
- Records (N16).
- The two refusal messages.

## 8. Reuse inventory

| Need | Reused | Where |
|---|---|---|
| Omit an unset key from dumps | the wrap serializer | `E:config/_pipeline.py:181-194` |
| Refuse a newer plan | `check_plan_version` | `E:plan/_serialize_declared.py:131` |
| Refuse an unknown config key | `extra="forbid"` | `E:config/_global_settings.py:112` |
| Snapshot format number | `schema_version` | `E:profiling/_snapshot_values.py:468` |
| Refusal codes | the reason registry | `E:reasons/` |

New: the registry module `E:behavior/` (a tuple, and one function when a lever needs it). Placement: `E:behavior/__init__.py` and `_registry.py`, beside `E:reasons/`; BV-E1 adds one "Behavior versions" row to the engine CODEMAP.

Established solutions. Searches run on 2026-12-10: "dbt behavior change flags", "Rust editions guide edition key Cargo.toml", "Stripe API versioning pinned version".

- Rust editions (doc.rust-lang.org/edition-guide/editions): one key per crate; a missing key means 2015; `cargo new` writes the newest edition. This is the model: one key, a missing key means the first version, the scaffold writes the newest.
- dbt behavior change flags (docs.getdbt.com/reference/global-configs/behavior-changes): one flag per change. Not taken: the owner asked for one key. Kept as the fallback if one version proves too coarse.
- Stripe API versions (docs.stripe.com/api/versioning): an account is pinned at its first call; a newer version is opt-in. It confirms "pin at creation, opt in to change".
- Format numbers that old readers refuse: the engine's own plan reader already works this way.

## 9. Frozen contracts touched

`pipeline-config.schema.json`: one optional property. The plan format: version 5 unchanged; version 6 defined, written only for a non-default version. The snapshot: the next schema version defined, written only for a non-default version. The reason registry: two codes. The manifest and `--json`: one optional field, absent at `"1.0"`.

## 10. Slices

Two slices, BV-E1 and BV-C1 (section 4), and one tests-only PR before them for BV-12 to BV-14.

## 11. Owner questions

- **OQ-5.** The key is `global_settings.behavior_version`; values are release names; a version exists only for a release that changed behavior. **Recommended: as written.**
- **OQ-6.** `decoy scan` and `decoy fit` with no pipeline use 1.0 behavior unless `--behavior-version` is given. **Recommended: yes.** A CI job that compares scans must not change its result on an engine upgrade.
- **OQ-15.** An explicit `"1.0"` gives a different config hash and plan hash than no key (2.1). The other option is to drop an explicit `"1.0"` from the dump, so both hash alike; then a config's text and its hash disagree about what was written. **Recommended: as written**, and `decoy init` therefore changes the hash of a new project's config relative to a hand-written one with no key.

## 12. Pre-mortem

1. A 1.0 config changed its plan hash after the upgrade. Guard: I-B1, BV-1, BV-4, `compile_output_no_key`.
2. An old engine in a CI image ran a plan compiled for a new behavior and gave 1.0 output. Guard: I-B2 and BV-13.
3. A snapshot fitted with the new date behavior was generated with the old one. Guard: BV-8.
4. A lever shipped with its own flag. Guard: 2.3 fixes the contract, and that lever's plan review checks it.
5. `"1.10"` was treated as older than `"1.9"`. Guard: BV-5.

## 13. Not verified

- No test was run. BV-12 to BV-14 are the checks of what old readers do; BV-14 (the snapshot reader) was not read in code.
- Which levers have a passed plan when BV-E1 starts.
- The reason family of `behavior_version_mismatch`, and the snapshot's field name. BV-E1 fixes both by the registry and snapshot rules.
- How the `.decoy` language spells the key. BV-C1 finds the settings table of the language compiler first; if a new statement kind is needed, the slice stops and reports.
- GEN-POOL-WIDEN is named as the coordinator gave it; it is not on the roadmap branch.
