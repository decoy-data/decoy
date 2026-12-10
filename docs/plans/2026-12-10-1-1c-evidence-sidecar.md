Status: plan

# Decoy 1.1c: the compiled pipeline beside the evidence manifest (LANG-SIDECAR, slice S7)

Rules consulted: dev-rules `README.md`, `00-universal.md`, `risk-and-exceptions.md`, `development-loop.md` (PLAN, REMEDIATE round cap), `testing.md` (Test depth), `architecture.md`, `cross-cutting-concerns.md`, `proportionality.md`, `reuse-first.md`, `scope-discipline.md`, `api-and-compatibility.md`; CLI `CODEMAP.md` ("Where Things Go").

Owner: Cam. Author: planner (Architect role). Date: 2026-12-10. Revision 1 of this file. It was section 10 of the 1.1 program plan, which Codex refused at `9c36ddf62`. Base: CLI `origin/main` `c893f958`.

Reviewed alone. Sibling plans: 1.1a `docs/plans/2026-12-10-1-1-production-pipelines.md` (the shared proof P0 and the file order), 1.1b (resume), 1.1d (behavior version).

Anchors: every path is in the CLI repo. Risk: R2, one slice, two reviewers in sequence.

## 0. Why this plan exists, and what it answers

The row plan is slice S7 of `docs/plans/2026-11-19-decoy-language-commands.md` ("What a run stores", `:310-332`; acceptance at `:744`). It writes `<manifest stem>.compiled.yaml` beside the manifest, sidecar first and manifest second, and removes the sidecar when the manifest write fails. Two blocking defects were found in that design. This file replaces the storage and failure rules of S7. The manifest fields, the verify rules and the card move stay as the row plan has them.

| Codex R2 finding | Answer |
|---|---|
| V1-4: a rerun to the same manifest path overwrites the old sidecar; when the manifest write then fails, cleanup removes it, and the old manifest points at a missing file. Two manifest names with one stem also share a sidecar | 2.1: the sidecar's name holds its own content hash, so no run ever overwrites one. It is written and published through the manifest's existing attempt path. Cleanup removes only files this attempt created |
| V1-5: the sidecar reproduces the compiled YAML byte for byte, and a condition can hold a literal copied from a real row. Mode 0600 does not protect a file that is handed to a reviewer | 2.2: when the compiled config holds a value literal in an expression, no sidecar is written and the manifest gets neither field |

## 1. Goal and today

**Goal.** A `.decoy` run with `--evidence-out` leaves the exact YAML that ran, so a reviewer can verify the run without the compiler. A bundle that verified before a later run still verifies after it, whatever happens to the later run.

**Today on main.** The manifest names and hashes the `.decoy` file (`src/decoy/cli/evidence.py:114-115`, `src/decoy/cli/run/_evidence.py:62`). The manifest is written under an attempt name before the visibility point and published after a delivered receipt; an attempt is registered before its write, so a failed write is cleaned up (`src/decoy/cli/run/_evidence.py:106-120`, `:125`, `:176-187`). `report verify` and `decoy ci check` rehash stored files through `_stored_files` (`src/decoy/cli/evidence.py:546`) and resolve paths through `resolve_manifest_path` (`:635`). The compiler keeps the literals of a `when` condition in the compiled text (`tests/unit/lang/test_compile.py:261-270`). `evidence.py` is 771 lines.

## 2. Behavior: the simple choices, named

### 2.1 A content-named sidecar, published with the manifest

- Name: `<manifest stem>.<first 16 hex digits of the compiled YAML's SHA-256>.compiled.yaml`, beside the manifest. The manifest's `compiled_pipeline_path` records that name, and `compiled_pipeline_fingerprint` the full hash.
- A sidecar is never overwritten and never edited. When the file already exists with the same bytes, the run uses it and does not write. When it exists with other bytes (a hash-prefix clash, or a tampered file), the run refuses the evidence write with the existing typed refusal and exit `EXIT_RUNTIME`; nothing is replaced.
- Publication: the sidecar is one more attempt on the list the manifest already uses. It is registered before its write, written under an attempt name, and published in the same step as the manifest, sidecar first. In a fixed folder both are members of the batch, as the manifest is today.
- Cleanup: a failed run removes only attempt files it registered. A sidecar that existed before this run is never on that list, so it is never removed.
- An earlier manifest at the same path is replaced by the new manifest only at publication, as today. Its sidecar stays on disk under its own name.
- Two manifests with one stem in one folder: each names its own sidecar by content. When the content is equal, they share one file, and both verify.

Not promised: removal of old sidecars. A folder that receives many runs with different compiled bytes collects one small file per distinct config. The docs say so.

### 2.2 No sidecar when an expression holds a value literal

- One function, `has_value_literal(compiled_config)`, in the language command package. It walks the compiled config and returns true when any expression field holds a string or number literal. The expression fields are a closed list read from the compiler's own lowering tables: a column's `when`, a `formula` or `derived` expression, and a validator's condition.
- When it returns true: no sidecar is written, the manifest gets neither `compiled_pipeline_path` nor `compiled_pipeline_fingerprint`, and the run prints one note on stderr with a fixed code, `evidence_sidecar_withheld`. The manifest then equals a 1.0 manifest: it names and hashes the `.decoy` file only. The exit code does not change.
- When it returns false: the sidecar is written, as in 2.1.

This withholds the sidecar for many real pipelines, since conditions such as `status == 'active'` are common. That is the named cost of the simple rule. A later row can ship a redacted form (expressions replaced by their digest); it is not in 1.1.

### 2.3 Unchanged from the row plan

`check_manifest` requires both fields or neither; one alone is `malformed`. `report verify` and `ci check` report a missing or changed sidecar as `pipeline_missing` or `pipeline_fingerprint_changed`, naming it. A YAML run's manifest is unchanged. Old manifests verify unchanged. The sidecar is mode 0600. The manifest card moves to the UI package first, so `evidence.py` stays at most 800 lines.

## 3. Invariants

- I-S1: a bundle that verified before a run verifies after it, for every outcome of that run. Structure: content-named sidecars that are never overwritten, and cleanup limited to this attempt's registered files. Test S-1.
- I-S2: a manifest never names a sidecar that is not published. Structure: sidecar and manifest are attempts of one publication step, sidecar first. Test S-3.
- I-S3: no shareable evidence file holds a value literal from an expression. Structure: `has_value_literal` is checked before the sidecar is built, and the sidecar builder is reached only through it. Test S-4. Mutation: write the sidecar always.
- Corpus (P0 of plan 1.1a): `evidence_yaml` unchanged. `evidence_decoy` gains two manifest keys and one file. `evidence_rerun_same_path` gains the same on both runs, and its first bundle still verifies after the second run.

## 4. Slice

S7, CLI, R2, about 170 source lines and 220 test lines: the card move (about 80 lines, no output change; the existing `report show` output tests are the proof and S7 does not edit them), the sidecar attempt in `run/_evidence.py`, the two fields in `evidence.py`, `has_value_literal`. It edits `run/_evidence.py` and `evidence.py`, which CC2b of plan 1.1a and BV-C1 of plan 1.1d also edit: one writer at a time (plan 1.1a, 14.2).

Named change N12: a `.decoy` run with `--evidence-out`, whose expressions hold no value literal, writes a second file and two manifest fields. Changelog: "Added: the compiled pipeline sidecar beside the evidence manifest".

## 5. Acceptance tests, red first

| Test | Asserts | Mutation |
|---|---|---|
| S-1 | seed a valid earlier bundle at `report.json`. Rerun to `report.json` with changed compiled bytes and make the manifest publication fail. The earlier manifest and its sidecar are byte-identical, and `report verify` passes on them. No attempt file is left | name the sidecar by stem only |
| S-2 | the same rerun with a publication that works: the new manifest names the new sidecar and verifies; the old sidecar is still on disk | delete other `*.compiled.yaml` files of the stem |
| S-3 | fail the sidecar publication: no manifest is published and the exit is `EXIT_RUNTIME` | publish the manifest first |
| S-4 | a `.decoy` pipeline whose `when` condition holds a canary literal, run with `--evidence-out` and `--integrity-out`: the canary is in no shareable evidence file (manifest, integrity report, any sidecar); no sidecar exists; the manifest has neither field; stderr has `evidence_sidecar_withheld` | skip `has_value_literal` |
| S-5 | `has_value_literal` is true for a literal in each expression field of the closed list, and false for a pipeline with no expression. The list is read from the compiler's tables: a test adds a fake expression field to the table and the function sees it | hard-code `when` only |
| S-6 | two manifests `a.json` and `a.yaml.json`-style names with one stem and different configs: two sidecars, both verify | one sidecar per stem |
| S-7 | an existing file at the sidecar name with other bytes: the evidence write is refused, the file is unchanged | overwrite |
| S-8 | the row plan's cells that stay: one field alone is `malformed`; paths resolve through `resolve_manifest_path`; an edited or deleted sidecar is reported by `report verify` and `ci check`; a YAML run's manifest is unchanged; an old manifest verifies; `evidence.py` at most 800 lines | the row plan's mutations |

## 6. Failure modes: class table

| # | Class | Where | Closing structure | Sentry or test | Mutation |
|---|---|---|---|---|---|
| 1 | Value-bearing output | the sidecar's bytes; the stderr note | `has_value_literal` before the builder; the note is a fixed code and text | S-4, S-5 | write the sidecar always |
| 2 | Cleanup missing on an exit path | a failed publication | the attempt list; only registered files are removed | S-1, S-3 | remove by glob |
| 3 | State that outlives its owner | old sidecars | never overwritten; kept on purpose; documented | S-2 | delete old sidecars of the stem |
| 4 | Route parity and silent fallback | N/A: the slice adds no execution route and no fallback; a withheld sidecar is announced on stderr with a code | the note of 2.2 | S-4 checks the note | N/A: no route exists to mutate |
| 5 | Referential integrity | N/A: no table data or key is read or written by this slice | none needed | none needed | N/A: no key path is edited |
| 6 | Untrusted input | the sidecar path in a manifest; an existing file at the sidecar name | `resolve_manifest_path` containment; compare bytes before use | S-7, the S-8 path cell | accept a `..` path |
| 7 | TOCTOU, check then use | "exists with the same bytes" then publish | the publish step uses create-only for a new sidecar; an existing one is compared by hash at publish | S-7 | check early, write late with replace |
| 8 | Weak test or fixture | a failure test with no earlier bundle; a canary only in the manifest | S-1 seeds a valid earlier bundle; S-4 puts the canary in a condition and reads every evidence file | S-1, S-4 | start S-1 from an empty folder |
| 9 | Refactor drift | the card move | the existing `report show` output tests, not edited | those tests | change a label in the moved card |
| 10 | Frozen contract | the `cli-local-1` manifest | two optional fields, both or neither; old manifests unchanged | S-8 | require the fields |

## 7. Enumerations

### Exit paths

- The run succeeds and evidence is published: exit as the run decides (`src/decoy/cli/exit_codes.py:45`).
- The evidence write is refused or fails before the visibility point: exit `EXIT_RUNTIME` (`src/decoy/cli/exit_codes.py:66`), nothing delivered, as today (`src/decoy/cli/run/_evidence.py:125`).
- The sidecar is withheld: the exit code does not change.

### Routes

N/A: evidence is written after the engine call on every route by the same code; the slice adds no route.

- Fixed folder: sidecar and manifest are batch members.
- Run folder: both are attempts, published after the delivered receipt (`src/decoy/cli/run/_evidence.py:176`).

### FK shapes

N/A: the slice reads no table data and no relationship; the compiled config is copied as text or withheld.

### Fields

- `compiled_pipeline_path` and `compiled_pipeline_fingerprint` in the manifest, both or neither.
- No config field and no `--json` field.

### Output surfaces

- The evidence folder: one content-named sidecar per distinct compiled config.
- stderr: the code `evidence_sidecar_withheld`.
- `report verify` and `decoy ci check` output: the existing issue codes, naming the sidecar.

## 8. Reuse inventory

| Need | Reused | Where |
|---|---|---|
| Staged write and cleanup | the attempt list of the manifest | `src/decoy/cli/run/_evidence.py:106-120`, `:176-187` |
| Path rule | `resolve_manifest_path` | `src/decoy/cli/evidence.py:635` |
| Rehash on verify | `_stored_files` | `src/decoy/cli/evidence.py:546` |
| The exact compiled text | `decoy.cli.lang.compiled_yaml` | row plan F2 |
| Owner-only file | `decoy._private_file`, `_atomic` | CODEMAP "Private shared filesystem" row |

New: `has_value_literal` (about 40 lines) in `src/decoy/cli/lang/`, beside `_convert.py`. Established source: content-addressed file names, as git objects and container image layers use, so that a write can never change what an earlier reference points at.

## 9. Frozen contracts touched

The `cli-local-1` manifest gains two optional fields. Old manifests and YAML-run manifests are unchanged. One new stderr code.

## 10. Slices

One slice, S7 (section 4). P0 budget, added by a tests-only PR when this plan passes: `evidence_decoy` and `evidence_rerun_same_path`: two manifest keys and one file per run.

## 11. Owner question

- **OQ-14.** The sidecar is withheld for any pipeline with a value literal in an expression (2.2). **Recommended: accept for 1.1**, and log a row for the redacted form.

## 12. Pre-mortem

1. An auditor's saved bundle stopped verifying after a later failed run. Guard: I-S1 and S-1.
2. A reviewer read a customer value in a sidecar. Guard: I-S3 and S-4.
3. A new expression field was added to the language and the check missed it. Guard: S-5 reads the compiler's table.
4. Users expected a sidecar and got none. Guard: the stderr code, the docs, OQ-14.

## 13. Not verified

- No test was run. The names of the compiler's lowering tables that list expression fields: the builder finds them first and stops if no single table exists.
- Whether the fixed-folder batch accepts a member that already exists with equal bytes. S-2 tests it in both root kinds.
- The row plan was read at `:310-332` and `:744-756`.
