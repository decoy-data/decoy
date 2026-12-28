Status: plan
Tracks: BEHAVIOR-VERSION (docs/roadmap/releases-1x/section-1.md)

# Decoy 1.1d: BEHAVIOR-VERSION, the key and the contract for its first use

Rules consulted: dev-rules `README.md`, `00-universal.md`, `risk-and-exceptions.md`, `development-loop.md` (PLAN, REMEDIATE round cap), `testing.md` (Test depth), `architecture.md`, `cross-cutting-concerns.md`, `proportionality.md`, `reuse-first.md`, `scope-discipline.md`, `api-and-compatibility.md`, `release-and-rollback.md`; CLI `CODEMAP.md` ("Where Things Go").

Date: 2026-12-10. Revision 3 of this file. Bases: CLI `origin/main` `c893f958`, engine `origin/main` `696a0b5c0` (0.28.14).

Reviewed alone. Sibling documents: 1.1a `docs/plans/2026-12-10-1-1-production-pipelines.md` (the shared proof P0, the release REL-A and the file order), 1.1b, 1.1c.

Anchors: a path that starts with `src/decoy/` or `tests/` is in the CLI repo. `E:` is the engine repo, and an `E:` path with no folder prefix is under `src/decoy_engine/`. Risk: R2 for both slices.

## 0. The design in one paragraph, and what it answers

Direction, decided 2026-12-10: generation and date levers that change output bytes land after 0.1.0 behind this key. 0.1.1 itself changes no behavior, so 0.1.1 lists one version, `"1.0"`. Revision 1 built the machinery for a second version (a new plan format, a new snapshot format, fit and generate checks) with no behavior to drive it, and four of the five findings were defects in that unused machinery. This revision has two parts. **Part A is what 0.1.1 builds: the key, the closed list with one entry, the refusal of an unknown value, and the line `decoy init` writes. A value equal to `"1.0"` is left out of the hash and of the plan, at the one compile entry every caller reaches, so it changes no hash and no artifact. The text a user or `decoy init` wrote keeps it.** Part B is a written contract: what the first lever that adds a second version must build and prove. A guard test stops a second version from landing without it.

| Finding (second set) | Closed by |
|---|---|
| V1-1: the raw compiler accepts an unsupported version; platform admission calls `compile_pinned_plan_with_generation` with a parsed dict and passes neither `GlobalSettings` nor `compile_pinned_plan` | A.2: the version is resolved, and an explicit `"1.0"` is dropped from the mapping, inside the shared `compile_plan` (`E:plan/_compile.py:124`), before the hash and before any snapshot read. Every compile caller reaches it. Tests BV-4, BV-5 on the direct call and on the entry the platform calls |
| V1-2: `.decoy` conversion drops the key that `init` promises, because the converter renders from a normalized dump | A.1 and A.3: the model's own dump keeps an authored key. Only the hash function and `compile_plan` leave `"1.0"` out. Test BV-7 reads the authored text after conversion and after a path-adjusted `init` |
| V2-LOG: fixing the DP release id does not make two independent certified fits byte-identical | A.4: snapshot byte equality is stated for one frozen release replayed, not for two fits |

| Finding (first set) | Closed by |
|---|---|
| V1-1: an explicit `"1.0"` changes a second field of a generate plan, `generation.config_json` (`E:plan/_generation.py:460`) | A.1 and A.2: `"1.0"` is dropped from the mapping at `compile_plan`, before it is hashed or embedded. So the config hash, the embedded hash and the generation payload are those of the no-key config. Test BV-4, on a mask plan and a generate plan |
| V1-2: the snapshot contract left out `distribution-snapshot/v1` against `/v2` and the date encodings | 0.1.1 writes no new snapshot format. Part B, item B3, states what the first lever must cover, with the files |
| V1-3: `decoy init CSV --preset generate` can write a pipeline that refuses its own snapshot | A.3: the newest version is resolved once and passed to both builders. Test BV-8. The two-version case is B6 |
| V1-4: pinned generation loses the version (`E:generation/_pinned_compile.py:332`) | A.2: the resolver runs inside the shared `compile_plan`, which the pinned entries call. Test BV-5. Carrying a non-default version through the pinned plan is B5 |
| V1-5: the no-key byte promise conflicts with the engine version in the plan and with DP release ids | A.4: the promise is stated over fixed producer metadata, and names what survives an upgrade. Test BV-4 |

## 1. Goal and today

**Goal.** A config written for 0.1.0 gives the same output on every 1.x engine. A user opts in to changed behavior with one line. A new project gets the newest behavior.

**Today on main.** No such key. The config has a schema `version: 2`, which is the file format. `GlobalSettings` forbids unknown keys (`E:config/_global_settings.py:112`). A block or value equal to its default stays out of dumps so hashes do not move: `delivery` is the precedent (`E:config/_pipeline.py:181-194`). The plan embeds the config hash and, for a generate table, the full config as `generation.config_json` (`E:plan/_serialize.py:100-110`, `E:plan/_generation.py:460`). The plan also carries the engine version. `PLAN_VERSION` is 5, and the reader refuses a higher one (`E:plan/_serialize_declared.py:131-150`). The public `compile_pinned_plan` takes a config dict and calls the lower compiler directly (`E:generation/_pinned_compile.py:332`). `decoy init CSV --preset generate` fits the CSV and builds the YAML as a pair (`src/decoy/cli/gen/_scaffold.py:220`, `:243`). The `.decoy` language has a general `settings` block with lowering and conversion (`src/decoy/lang/_lower.py:113`, `src/decoy/lang/_convert.py:540`).

## 2. Part A: what 0.1.1 builds

### A.1 The key

| Case | Result |
|---|---|
| No key | 0.1.0 behavior on every 1.x engine |
| `global_settings.behavior_version: "1.0"` | the same behavior, hashes and artifacts. The value equals the default, so the config hash function and `compile_plan` leave it out: the config hash, the plan and its embedded config, the snapshot and the output are those of the no-key config. The authored text keeps the line: the model's dump, the converter and `decoy init` all show it |
| A value the engine does not list | refused at validate, before any read, with `config.behavior_version_unknown`. The message names the newest version this engine lists and never echoes the submitted text |
| `decoy init` | writes `behavior_version` with the newest version the engine lists, which is `"1.0"` in 0.1.1 |

Versions are behavior names. `"1.0"` names the behavior of the first release, 0.1.0. A version exists only for a release that changed behavior (OQ-5).

### A.2 One list, one resolver

- `E:behavior/_registry.py` holds the closed, ordered tuple of versions, `("1.0",)`, and two functions. `resolve(value)` returns the version for a missing or listed value and raises the coded refusal for anything else. `without_default(mapping)` returns the config mapping with `global_settings.behavior_version` removed when it equals `"1.0"`. No other module holds a version literal.
- **The choke point is the shared `compile_plan`** (`E:plan/_compile.py:124`). Its first step, before it hashes the mapping and before it reads a snapshot, is `resolve` on the mapping's value and then `without_default`. Every caller that compiles reaches it: the validated pipeline route, `compile_pinned_plan` (`E:generation/_pinned_compile.py:332`), and `compile_pinned_plan_with_generation` (`E:generation/_pinned_compile.py:302`), which platform admission calls with a dict parsed from YAML. So an unlisted version cannot reach a plan, and an explicit `"1.0"` cannot change the hash or `generation.config_json`, on any entry.
- The config hash function calls `without_default` too, so a hash taken without a compile (the hash `decoy run` records) equals the compile's.
- The physical planner calls `without_default` on the config it puts into its own hash input. It captures the original config after logical compilation and hashes it apart from `pipeline_config_hash` (`E:execution/physical/_snapshot.py:267`, `E:execution/physical/_inputs.py:327`), and the result is the `plan_hash` a run returns (`E:execution/_unified_slice.py:410`).
- So three hashes leave `"1.0"` out, and all three go through the one helper: the config hash, the `compile_plan` input, and the physical plan hash. A sentry lists the callers of `without_default` and fails when a function that hashes a config mapping is not among them.
- `GlobalSettings` declares the field and calls `resolve` in its validator, so `decoy validate` refuses an unlisted value with no compile. That is the second caller of `resolve`, not the guard.
- The model's own dump is not changed. It keeps a key that was set, as it keeps any authored value. The converter and the scaffold render from it.
- 0.1.1 adds no plan field, no snapshot field, no record field, no fit option and no `enabled` function. None has a production consumer while the list has one entry (proportionality: code with no production caller does not merge).

### A.3 `decoy init` and the converter

`decoy init` asks the engine for the newest version once per invocation and writes it into the pipeline: `global_settings.behavior_version` in YAML, the same key in the `settings` block of `.decoy` text. The generate preset passes that one value to both of its builders, the fit and the YAML.

The converter keeps an authored key. It renders `.decoy` text from the model dump (`src/decoy/lang/_convert.py:618`), and the dump keeps the key (A.2), so the `settings` emitter sees it. This holds for YAML to `.decoy`, for `.decoy` to YAML, and for the path-adjusted preset rendering of `init` (`src/decoy/cli/init.py:153`). The converter's own round-trip check compares normalized dumps and cannot see a lost line; BV-7 reads the authored text.

### A.4 What is promised about bytes

For a config with no key, and for the same config with `"1.0"`:

- the config hash is the one main gives;
- with the plan's engine version field held fixed, every byte of the compiled plan is the one main gives;
- a snapshot is byte-equal to main's when one frozen release is serialized again: the same fitted measurements, written by main and by this change. Two independent certified DP fits are not byte-equal on main either, because their released bin counts vary (`E:tests/unit/quality/test_dp.py:1517`), so no promise is made across two fits;
- the output data bytes are the ones main gives, for the same input and seed.

Across a real engine upgrade the plan's engine version field changes, as it does today. Nothing else in the plan changes because of this key. Released artifacts keep the real version; only the golden tests fix it.

Not promised: that the engine of CLI 0.1.0 accepts a pipeline that `decoy init` of 0.1.1 wrote. It refuses the unknown key on the validated route, which is the safe direction (OQ-19).

### A.5 The guard

One engine test asserts that the tuple is exactly `("1.0",)`. Its failure text points at Part B of this plan. The slice that adds a second version replaces that test with the tests of Part B. So a second version cannot land by an edit of the tuple alone.

## 3. Part B: the contract for the first lever that adds a version

Nothing in this part is built in 0.1.1. It binds the plan of the first lever that changes behavior behind the key (FIT-DATE-SHAPE, RUST-DATE-TEXT or GEN-POOL-WIDEN). That plan answers each item, and its review checks them.

| Item | Requirement | Where it lands |
|---|---|---|
| B1 | A plan at a version other than `"1.0"` is written as `plan_version` 6 with a `behavior_version` field. Every older reader already refuses 6 (`E:plan/_serialize_declared.py:131-150`, `E:tests/unit/plan/test_plan_column_shapes.py:160`). A `"1.0"` plan stays version 5 with no field | plan writer and reader |
| B2 | For a non-default version the config dump has the key, so the hash and `generation.config_json` carry it; the stored-plan reader parses it back (`E:plan/_serialize.py:272`, `:449`). Proven by write, reload and execution of a mask plan and a generate plan | plan |
| B3 | The snapshot: the reader handles `distribution-snapshot/v1`, `/v2` and the new format. The new format states its bucket encoding and its preserved-date encoding, and the outer schema a certified DP fit writes (`E:quality/snapshot.py:243`, `E:contracts/distribution_snapshot.py:122`, `E:contracts/distribution_sentinels.py:154`, `E:quality/dp.py:548`). Proven by a real fit-to-generate round trip in the new format and by v1 and v2 fixtures. An older engine must refuse the new format on the full snapshot-loading path | snapshot |
| B4 | The fit request carries the version; fit-time handlers read it there. Generate refuses a snapshot fitted at another version through the existing shared schema check (`E:plan/_generation.py:129`, `:331`), with a registered code. Proven: one snapshot read on a fresh compile, no reopen on a stored-plan load, zero generated rows, no output replaced | fit, generate |
| B5 | Pinned generation: the version rides through pinned serialization, the fingerprint and execution (`E:generation/_pinned_compile.py:410`, `E:generation/_pinned_execute.py:233`), or a non-default pinned compile is refused until it does. Proven on the config entry point and a serialized round trip, same engine and seed | pinned plan |
| B6 | `decoy init CSV --preset generate` with two registered versions publishes a pair that generates its expected 120 rows (`tests/e2e/first_user/test_items_generate_init.py:92`) | CLI |
| B7 | `behavior.enabled(version, name)` compares positions in the tuple, never strings (`"1.10"` sorts before `"1.9"` as text). A sentry fails on a comparison of a behavior-version value outside the registry, written as attribute access, `getattr` or `.get` | registry |
| B8 | Records (run result, manifest, run metadata, scan record) carry the version only when it is not `"1.0"`. `--behavior-version` on `decoy scan` and `decoy fit`, each tested, with a synthetic credential as the rejected value checked in human stderr and in JSON. The `explain` text. Each is a named change | CLI |
| B9 | Gates: the old-reader refusals are tested against the pinned old reader, not the head that changes them. A writer's tests belong to the slice that ships the writer. The CLI slice starts from the repin that carries the engine slice | process |

## 4. Invariants (Part A)

- I-B1: `"1.0"` and no key are the same config to every hash and artifact. Structure: one helper, `without_default`, at three places: the config hash function, the `compile_plan` input, and the physical planner's hash input. Tests BV-1, BV-4, BV-5, BV-11.
- I-B2: an unknown version never reaches a plan. Structure: `resolve` as the first step of the shared `compile_plan`. Tests BV-2, BV-5.
- I-B4: an authored key is never dropped from authored text. Structure: the model dump is unchanged; only two named functions omit the default. Test BV-7.
- I-B3: a second version cannot be added without Part B. Structure: the guard test. Test BV-6.

## 5. Slices

| Slice | Repo | Src / test lines | Content |
|---|---|---|---|
| BV-E1 | engine | ~90 / ~260 | the registry module with the tuple, `resolve` and `without_default`; both as the first step of `compile_plan`; `without_default` in the config hash function and on the physical planner's hash input; the `GlobalSettings` field (`E:config/_global_settings.py:58`) with `resolve` in its validator; the refusal code; the frozen schema snapshot and the contract note; the guard test. In REL-A of plan 1.1a |
| BV-C1 | CLI | ~90 / ~220 | `decoy init` writes the key in YAML and in `.decoy` (A.3); the generate preset passes one value to both builders; the converter tests of BV-7; docs; CHANGELOG. After the repin of REL-A |

About 180 source lines. BV-E1 writes `E:config/_global_settings.py`, `E:plan/_compile.py`, the config hash function, `E:execution/physical/_inputs.py` and the new `E:behavior/`; no slice of the sibling plans writes them.

Budgets: BV-E1 changes no engine baseline file and no existing hash-stability or plan golden test. BV-C1's P0 budget is "none"; `compile_output_no_key` stays byte-identical.

Named changes. N7: the config key `global_settings.behavior_version` and the refusal `config.behavior_version_unknown` ("Added"). N6: `decoy init` writes `behavior_version` ("Changed: `decoy init` writes `behavior_version`; a config without the key keeps 0.1.0 behavior").

## 6. Acceptance tests, red first

BV-10 is characterization on main, in a tests-only PR before BV-E1.

| Test | Asserts | Mutation |
|---|---|---|
| BV-1 | every config of the hash-stability tests keeps its hash with no key, and has the same hash with `"1.0"` added, through the config hash function and through a compile | hash the raw mapping |
| BV-2 | an unlisted version, a non-string and an empty string are refused at validate with the code. With a synthetic credential as the value, through `decoy validate`: no part of it is in human stderr or in `--json` | echo the value |
| BV-3 | the frozen `pipeline-config.schema.json` snapshot gains exactly one optional property; `docs/compatibility-contract.md` has the note | regenerate without the note |
| BV-4 | goldens with the engine version field fixed, for a mask plan and a generate plan: `plan_to_yaml` with no key, and with `"1.0"`, is byte-identical to the file recorded on main, including `generation.config_json`. Each is compiled three ways: through the validated route, by a direct `compile_plan` call on a raw dict, and through `compile_pinned_plan_with_generation` on a dict parsed from YAML. Write, reload and run each plan: the output digests equal main's | drop the default in `GlobalSettings` only |
| BV-5 | an unlisted version in a raw dict is refused with the code, before any snapshot read, by a direct `compile_plan` call, by `compile_pinned_plan` and by `compile_pinned_plan_with_generation`. With `"1.0"` each result equals the no-key result, same engine and seed. A sentry: `resolve` is called in `compile_plan` before its first hash or snapshot read | validate on the pipeline route only |
| BV-6 | the tuple is `("1.0",)`; the failure text names Part B | none: a guard |
| BV-7 (CLI) | on the authored text, not on dumps: `decoy init` output has the `behavior_version` line with the engine's newest version, in YAML and in `.decoy`; a path-adjusted preset `init` has it; a YAML file with the key converted to `.decoy` has the setting, and converted back has the key; `decoy validate` passes on each. The compiled config hash of each equals that of the same file with the line removed | render from a dump that leaves the default out; write a literal version in the CLI |
| BV-8 (CLI) | `decoy init CSV --preset generate`: the published pipeline generates its 120 rows; the engine's newest-version call happens once and its value reaches both builders (a spy) | resolve in each builder |
| BV-9 (CLI) | `compile_output_no_key` is unchanged; the existing compile-hash test (`tests/e2e/test_compile_explain_command.py:371`) passes | none: the checker is the test |
| BV-11 | parity of the returned `plan_hash`: the same job run with no key and with `"1.0"` returns the same physical `plan_hash` in its execution metrics, on the unified slice and on the full-frame route | hash the captured config as it is |
| BV-10 (main) | the engine at the base refuses a pipeline config with `global_settings.behavior_version` on the validated route. This is the documented result of running a 0.1.1 pipeline on the engine of CLI 0.1.0 | none: characterization |

## 7. Failure modes: class table

| # | Class | Where | Closing structure | Sentry or test | Mutation |
|---|---|---|---|---|---|
| 1 | Value-bearing output | the refusal text | fixed text; the submitted value is never echoed | BV-2 | echo the value |
| 2 | Cleanup missing on an exit path | N/A: the refusal fires at validate, before any file or resource is opened | the refusal point | BV-2 asserts no read | N/A: nothing is opened to clean |
| 3 | State that outlives its owner | a pipeline written by 0.1.1 `init`, run on the engine of CLI 0.1.0 | the old engine refuses the unknown key; documented | BV-10 | none in 0.1.1; Part B covers stored plans and snapshots |
| 4 | Route parity and silent fallback | the pipeline route, the pinned routes and the platform's admission call; the two builders of the generate preset; the converter beside `init` | the shared `compile_plan` is the choke point; one value for both builders; one unchanged dump for every renderer | BV-4, BV-5, BV-7, BV-8 | validate on one route |
| 5 | Referential integrity | N/A: 0.1.1 gates no behavior, so no key or relationship path changes; a lever that touches keys answers this class in its own plan | none needed in 0.1.1 | BV-1 holds every hash | N/A: no key path is edited |
| 6 | Untrusted input | the key in a config, or in a raw dict from any caller | checked against the closed tuple by `resolve`, first step of `compile_plan` | BV-2, BV-5 | accept any string |
| 7 | TOCTOU, check then use | N/A: the value is resolved once at validate; nothing re-reads it | one resolver call per entry | BV-8 | N/A: one read only |
| 8 | Weak test or fixture | a byte golden that tokenizes the field it claims to hold; a plan test with no generate table | BV-4 fixes producer metadata and has a generate plan; `compile_output_no_key` has both kinds | BV-4, BV-9 | drop the generate plan |
| 9 | Refactor drift | the dump serializer edit | existing hash-stability and plan golden tests, not edited | BV-1, BV-4 | reorder a dumped key |
| 10 | Frozen contract | the config schema; reason codes | one optional property; one new code; no plan or snapshot format change in 0.1.1 | BV-3, registry snapshot tests | bump `PLAN_VERSION` |

## 8. Enumerations

### Exit paths

- An unlisted version: refused at validate, exit `EXIT_USAGE` (`src/decoy/cli/exit_codes.py:49`), before any read.
- On every compile entry, the pinned ones and the platform's included: the same coded refusal, raised by `resolve` inside `compile_plan` (`E:plan/_compile.py:124`).
- A 0.1.1 pipeline on the engine of CLI 0.1.0: the old engine's unknown-key refusal (`E:config/_global_settings.py:112`).

### Routes

N/A for execution routes: the key changes no behavior in 0.1.1, so no route reads it. One function, `compile_plan`, validates it for every compile caller.

- The validated pipeline config, used by `decoy run` and compile; `decoy validate` refuses through `GlobalSettings` with no compile.
- A raw config dict: `compile_pinned_plan` and `compile_pinned_plan_with_generation` (`E:generation/_pinned_compile.py:302`, `:332`).

### FK shapes

N/A: 0.1.1 gates no behavior, so no FK path depends on the version. A later lever that changes key handling lists its FK shapes in its own plan.

### Fields

- `global_settings.behavior_version` (optional string). At `"1.0"` it is left out of the hash and the plan, and kept in authored text and in the model dump.
- No plan field, snapshot field, record field or CLI option in 0.1.1.

### Output surfaces

- The file `decoy init` writes (N6).
- The refusal message (N7).
- No other surface changes.

## 9. Reuse inventory

| Need | Reused | Where |
|---|---|---|
| The one compile entry | `compile_plan` | `E:plan/_compile.py:124` |
| The `.decoy` renderer | the converter, unchanged | `src/decoy/lang/_convert.py:618` |
| Refuse an unknown key on an old engine | `extra="forbid"` | `E:config/_global_settings.py:112` |
| Refuse a newer plan (Part B) | `check_plan_version` | `E:plan/_serialize_declared.py:131` |
| The setting in `.decoy` text | the `settings` block | `src/decoy/lang/_lower.py:113`, `src/decoy/lang/_convert.py:540` |
| The generate preset's pair writer | the existing staged pair | `src/decoy/cli/gen/_scaffold.py:243` |
| Refusal codes | the reason registry | `E:reasons/` |

New: the registry module `E:behavior/` (a tuple, `resolve` and `without_default`, about 40 lines). Placement: `E:behavior/__init__.py` and `_registry.py`, beside `E:reasons/`; BV-E1 adds one "Behavior versions" row to the engine CODEMAP. No new CLI file.

Established solutions. Searches run on 2026-12-10: "dbt behavior change flags", "Rust editions guide edition key Cargo.toml", "Stripe API versioning pinned version".

- Rust editions (doc.rust-lang.org/edition-guide/editions): one key per crate; a missing key means 2015; `cargo new` writes the newest edition. This is the model: one key, a missing key means the first version, the scaffold writes the newest.
- dbt behavior change flags (docs.getdbt.com/reference/global-configs/behavior-changes): one flag per change. Not taken: the direction is one key. Kept as the fallback if one version proves too coarse.
- Stripe API versions (docs.stripe.com/api/versioning): an account is pinned at its first call; a newer version is opt-in.
- A format number that old readers refuse (Part B): the engine's own plan reader already works this way.

## 10. Frozen contracts touched

`pipeline-config.schema.json`: one optional property. The reason registry: one code. No change to the plan format, the snapshot format, the manifest or `--json` in 0.1.1.

## 11. Slices and order

BV-10 (tests-only, on main), then BV-E1, then REL-A, then BV-C1 (section 5).

## 12. V2-LOG

| Note | State |
|---|---|
| The mismatch test promised "no read" of the snapshot, which the compiler cannot do | carried into B4 with the right assertions |
| The CLI options for scan and fit and the `explain` text were not named changes; fit had no test | carried into B8; none is built in 0.1.1 |
| The `.decoy` language already has a `settings` block | applied: A.3 and BV-C1 use it |
| Old-reader tests must run against the pinned old reader; writer tests belong to the writer's slice; BV-C1 needs the repin | applied: BV-10 is characterization on main; B9; section 11 |
| The order L2, BV-C1, S3a moves with the release | applied: BV-C1 goes after REL-A (plan 1.1a, 14.3) |
| GEN-POOL-WIDEN is named as the coordinator gave it; it is not on the roadmap branch | logged |
| Fixing the DP release id cannot make two certified fits byte-identical | applied: A.4 scopes snapshot equality to one frozen release |
| The order with S3a | moot: S3a is in stub 1.1f; BV-C1 is the only 0.1.1 writer of `init.py` |

## 13. Questions

- **OQ-5.** The key is `global_settings.behavior_version`; values are behavior names, and `"1.0"` is the behavior of 0.1.0; a version exists only for a release that changed behavior. **Recommended: as written.**
- **OQ-15.** An explicit `"1.0"` is left out of the hash and the plan, so it hashes like no key; the authored text keeps it. The other option hashes it; then `decoy init` gives a new project a different config hash than a hand-written config, and the generate plan carries the key twice. **Recommended: leave it out of the hash and the plan.**
- **OQ-19.** A pipeline that 0.1.1 `decoy init` writes is refused by the engine of CLI 0.1.0, because of the unknown key. **Recommended: accept, and say it in the release notes.** The other option is that `init` writes no key while the newest version is `"1.0"`, which breaks "init writes the newest version" for one release.
- **OQ-20.** 0.1.1 ships the key with no second version and no version machinery; the first lever's plan builds Part B. **Recommended: yes.** OQ-6 (which version `decoy scan` and `decoy fit` use with no pipeline) moves to that plan, with the earlier recommendation: 0.1.0 behavior unless the option is given.

## 14. Pre-mortem

1. A 0.1.0 config changed its hash or its plan after the upgrade. Guard: I-B1, BV-1, BV-4, `compile_output_no_key`.
2. A lever added `"1.1"` to the tuple and shipped with a version-5 plan. Guard: BV-6 and Part B, item B1.
3. Generate refused a new date snapshot. Guard: Part B, item B3, and that lever's plan review.
4. The generate preset wrote a pipeline that refused its own snapshot. Guard: A.3, BV-8, and B6 for two versions.
5. A lever shipped with its own flag. Guard: A.2 gives one list and one resolver; B7.
6. The platform admitted a plan with a version no engine lists. Guard: the check is in `compile_plan`, BV-5 on the entry the platform calls.
7. `decoy init` wrote a `.decoy` file with no version line. Guard: the dump is unchanged, BV-7 on the authored text.

## 15. Not verified

- No test was run. That `compile_plan` is the one function every compile caller reaches, and that it hashes and embeds the mapping only after its first step. BV-E1's brief reads `E:plan/_compile.py` and greps for other callers of the hash and of the plan builder first; BV-5's sentry holds it after.
- That the config hash is computed in one function. If there are several, each calls `without_default`, and BV-1 runs over each.
- That the resume fingerprint (plan 1.1b) takes its config hash from that function.
- The platform call site was cited by the reviewer (`decoy-platform` `api/generation/pinned_adapter.py:171`) and was not read.
- That the generate preset's fit has a seam for a passed version; with one version it can ignore the value, and BV-8 checks only that one value is passed.
- Which levers have a passed plan, and when. Part B waits for the first one.
