Status: plan

# Decoy 1.1c: the compiled pipeline in run evidence, first cut (LANG-SIDECAR)

Rules consulted: dev-rules `README.md`, `00-universal.md`, `risk-and-exceptions.md`, `development-loop.md` (PLAN, REMEDIATE round cap), `testing.md` (Test depth), `architecture.md`, `cross-cutting-concerns.md`, `proportionality.md`, `reuse-first.md`, `scope-discipline.md`, `api-and-compatibility.md`; CLI `CODEMAP.md` ("Where Things Go").

Owner: Cam. Author: planner (Architect role). Date: 2026-12-10. Revision 3 of this file (at the review cap: Codex round 2, NO-GO on `a3cd02b00`, three V1; its eight round 1 findings are closed). Bases: CLI `origin/main` `c893f958`, engine `origin/main` `696a0b5c0` (0.28.14).

Reviewed alone. Sibling documents: 1.1a `docs/plans/2026-12-10-1-1-production-pipelines.md` (the shared proof P0, the release REL-A and the file order), 1.1b, 1.1d.

Anchors: a path that starts with `src/decoy/` or `tests/` is in the CLI repo. `E:` is the engine repo, and an `E:` path with no folder prefix is under `src/decoy_engine/`. Risk: R2 for both slices.

## 0. The design in one paragraph, and what it answers

Seven of the eight findings have one root: the row plan publishes a second file beside the manifest. A second file needs its own publication order, name, path rule, writer contract, routes and disclosure rule. This cut ships no second file. **The manifest of a `.decoy` run gains one optional field, `compiled_pipeline_fingerprint`: the SHA-256 of the YAML the compiler makes from the pipeline file.** A reviewer who has the `.decoy` file writes the same YAML with `decoy convert PIPELINE -o FILE`, which exists, and compares the digest of that file. The file sidecar is a later row (section 11), with the findings it must answer.

The row plan is slice S7 of `docs/plans/2026-11-19-decoy-language-commands.md` ("What a run stores", `:310-332`). This file replaces it for 1.1.

| Codex round 1 finding | Closed by |
|---|---|
| V1-1: a failed sidecar publish still lets the manifest publish (`src/decoy/cli/run/_evidence.py:187`) | no sidecar is published. The field is part of the manifest, so it is published with it or not at all |
| V1-2: a table filter, subset keys, generator constants and categories put row values in the sidecar | no YAML is shipped. A digest of the full compiled document is the only new content. Test F-5 has a canary in each construct |
| V1-3: the engine's `EvidencePayload` forbids the new fields, so the library evidence record is lost (`E:records/_payloads.py:126`) | 3: engine slice FP-E1 adds the optional field first; the CLI writer FP-C1 starts from the repin that carries it. Test F-4 |
| V1-4: a sibling basename does not resolve from a nested or external evidence folder | no path is recorded |
| V1-5: fixed-folder publication and reuse of an existing file | no file |
| V1-6: the in-place tail and stream destinations such as `/dev/stdout` | 2.2: the field is set in the one manifest builder, so every route and destination that writes a manifest has it. Test F-3 |
| V1-7: the sidecar name passes 255 bytes for a 240-byte manifest name | no file name |
| V1-8: "an earlier bundle still verifies" promised more than verify can give | the promise is gone with the file. Section 2.5 says what is promised |
| Round 2, V1-1: `decoy convert` can refuse a pipeline that `decoy run --out-dir` ran, because it applies the project-layout checks | 2.4: `decoy convert` takes `--out-dir` and selects its gate layers with the same function `decoy run` uses for that flag. Test F-9 |
| Round 2, V1-2: the stdout checksum depends on the reviewer's output encoding | 2.1 and 2.4: the documented check is the file that `decoy convert -o` writes, which is explicit UTF-8 (`src/decoy/cli/lang/_shared.py:109`). Stdout is not part of the contract. Test F-1 |
| Round 2, V1-3: one manifest can name two pipeline revisions, because the evidence builder reopens the path | 2.2: both fingerprints come from the bytes prepare parsed and are carried to the builder; a `.decoy` run never reopens the pipeline path. Test F-10 |
| DESIGN: the disclosure decision belongs beside the lowering code; use `decoy.lang.emit_yaml` | 2.1 uses `emit_yaml`. The disclosure decision is a requirement on the later row (section 11) |

## 1. Goal and today

**Goal.** The evidence of a `.decoy` run identifies the exact YAML that the pipeline compiled to, so a reviewer can check it against the pipeline file.

**Today on main.** The manifest names and hashes the `.decoy` file (`src/decoy/cli/evidence.py:114-115`, `src/decoy/cli/run/_evidence.py:62`). One builder makes every manifest and validates its own result (`src/decoy/cli/evidence.py:228`, `:408`). The reader tolerates extra top-level keys (`:100`). The manifest is written by the attempt path (`src/decoy/cli/run/_evidence.py:125`), by the direct writer on the in-place tail (`:78`, called at `src/decoy/cli/run/_flow.py:295`), and to write-through destinations such as `/dev/stdout`. The CLI stores the full disk manifest as the library evidence record (`src/decoy/cli/library/_run_records.py:86`), and a test requires the two to be equal (`tests/e2e/library/test_run_evidence_records.py:110`). The engine's `EvidencePayload` forbids fields it does not declare (`E:records/_payloads.py:126`). The compiler's serializer is public: `decoy.lang.emit_yaml` (`src/decoy/lang/__init__.py:110`), used by `decoy convert` (`src/decoy/cli/lang/_convert.py:163`). The manifest card is already in the UI package; `report show` passes it `hash_ok` (`src/decoy/cli/report/_show.py:126`).

## 2. Behavior

### 2.1 The field

- Name: `compiled_pipeline_fingerprint`. Value: 64 lowercase hex digits, the SHA-256 of the UTF-8 bytes of `decoy.lang.emit_yaml(config)`, where `config` is what the compiler returns for the pipeline file, before any run-time rewrite (resolved paths, a spool, `--rows`). So the value depends only on the pipeline text and the compiler, and equals the SHA-256 of the file that `decoy convert PIPELINE -o FILE` writes with the same CLI (2.4).
- Present only for a run of a `.decoy` pipeline. A YAML run's manifest is unchanged.
- It is one more key of the manifest, so `manifest_hash` covers it like every other key.
- `check_manifest` accepts the field when it has that form and reports `malformed` when it is present with another form. Absent is valid: old manifests verify unchanged.

### 2.2 One read, one place that sets it

Prepare reads the pipeline file once and already hashes the exact bytes it parses (`src/decoy/cli/run/_prepare.py:66-76`). For a `.decoy` run, prepare computes the compiled fingerprint from the config compiled out of those same bytes, and carries both values forward on the run context: the source hash, in the existing `sha256:` form of `pipeline_fingerprint`, and the compiled fingerprint. The manifest builder takes both as arguments for a `.decoy` run and does not open the pipeline path again (today it rehashes the path, `src/decoy/cli/evidence.py:261`). So both fingerprints of one manifest describe one revision of the file, the one that ran. If the file changes during the run, `report verify` reports `pipeline_fingerprint_changed`, as it does today for an edit after the run. A YAML run is unchanged.

The run passes those values to the one manifest builder. Every route gets the field because every route calls that builder: the attempt path, the fixed-folder batch, the in-place tail, and a write-through destination. No route writes any other file.

### 2.3 The library record

The disk manifest and the library evidence record stay equal. That needs the engine model to know the field. FP-E1 adds it as an optional string with the same form. FP-C1 starts from the CLI repin that carries FP-E1; until then the CLI does not write the field.

### 2.4 The reviewer's check

The documented check, and the only one promised:

1. Install the CLI version the manifest names in `cli_version`.
2. Make a new private temporary directory (`mktemp -d`, mode 0700). Run `decoy convert PIPELINE -o FILE` with `FILE` a name that does not exist yet inside it. Never name a file that exists: the writer keeps the mode of an existing file (`src/decoy/cli/lang/_shared.py:100`), and the compiled YAML can hold literal values. A new file is owner-only. When the run used `--out-dir`, add the same `--out-dir DIR` option. Delete the directory after step 3.
3. Compare the SHA-256 of `FILE` with `compiled_pipeline_fingerprint`.

Two rules make it hold:

- The file writer of `convert -o` encodes the text as UTF-8 (`src/decoy/cli/lang/_shared.py:109`), the same bytes the fingerprint hashes. What `convert` prints to a terminal or a pipe depends on the output encoding and is not part of the check.
- `decoy convert` applies the same layout rule as `decoy run` for the given flags. Today it always applies the default project-layout checks (`src/decoy/cli/lang/_convert.py:159`, `src/decoy/cli/gate/_layers.py:356`), and a run with `--out-dir` skips them. FP-C1 gives `convert` the `--out-dir` option and selects the gate layers through the one function the run uses for that flag. The option changes which checks run and nothing in the emitted text. The language and schema checks always run.

### 2.5 Promised and not promised

Promised: for a `.decoy` run, the manifest carries the digest of 2.1; no evidence file holds any part of the compiled YAML; a manifest written before this change, and every YAML-run manifest, verifies as before.

Not promised: that `report verify` recomputes the digest. A later CLI can compile the same pipeline to different YAML bytes, so a mismatch at verify time is not proof of a changed run. A reviewer uses the check of 2.4. Not promised: a copy of the compiled YAML in the evidence (section 11).

## 3. Slices

| Slice | Repo | Src / test lines | Content |
|---|---|---|---|
| FP-E1 | engine | ~15 / ~60 | `EvidencePayload` gains the optional field `compiled_pipeline_fingerprint` with its form check; the compat corpus sample; in REL-A of plan 1.1a |
| FP-C1 | CLI | ~90 / ~260 | the two fingerprints carried from prepare (2.2); the field in the manifest builder and in `check_manifest`; `--out-dir` on `decoy convert` through the run's layer selection (2.4); the docs page with the check of 2.4; CHANGELOG. After the repin of REL-A |

About 105 source lines. FP-C1 edits `src/decoy/cli/evidence.py` (771 lines; it adds about 10) and `src/decoy/cli/run/_evidence.py`; no other 1.1 plan edits them now that the cloud lane is a stub.

P0 budget (plan 1.1a), added by a tests-only PR when this plan passes: FP-C1 "`evidence_decoy`: one manifest key". `evidence_yaml` is in no budget.

Named change N12: the manifest of a `.decoy` run gains `compiled_pipeline_fingerprint`, and `decoy convert` gains `--out-dir`. Changelog: "Added: run evidence records the fingerprint of the compiled pipeline; `decoy convert --out-dir`". One more visible effect, also under N12: for a `.decoy` run, `pipeline_fingerprint` is the hash of the bytes the run parsed, not of the file as it is when evidence is written. They differ only when the file changed during the run.

## 4. Invariants

- I-F1: no evidence file holds compiled YAML or any literal from it. Structure: the only new content is a fixed-length digest. Test F-5.
- I-F2: the field is in every manifest of a `.decoy` run, whatever route wrote it, and in none of a YAML run. Structure: one builder. Test F-3.
- I-F4: both fingerprints of a manifest describe the bytes the run parsed. Structure: computed in prepare, carried, never re-read. Test F-10.
- I-F5: for every `.decoy` run that wrote the field, the check of 2.4 can be made. Structure: `convert` and `run` share the layer selection. Tests F-1, F-9.
- I-F3: the disk manifest equals the library evidence record. Structure: the engine model declares the field before the CLI writes it. Test F-4.

## 5. Acceptance tests, red first

| Test | Asserts | Mutation |
|---|---|---|
| F-1 | a `.decoy` run with `--evidence-out`: the field equals the SHA-256 of the file that `decoy convert PIPELINE -o FILE` writes, with `FILE` new in a fresh 0700 directory, as the docs page gives it; the file is mode 0600; `report verify` and `decoy ci check` pass. The pipeline holds a non-ASCII name, and the test runs `convert` under two output encodings: the file's digest is the same in both | hash the config after run-time rewrites; hash stdout |
| F-2 | a YAML run's manifest has no such key (`evidence_yaml` unchanged); a manifest fixture written before this change verifies | write the key for every run |
| F-3 | the field is present and equal on each route: run folder, `--out-dir`, the in-place tail, and `--evidence-out /dev/stdout`. In each case the evidence folder gains no file other than the manifest | set the field in the attempt path only |
| F-4 | with the library on, an eligible `.decoy` run stores an evidence record whose payload equals the disk manifest, and the run-result record links it (the existing equality test, extended to a `.decoy` run) | write the field before the engine model has it |
| F-5 | four `.decoy` pipelines, each with a canary row value in one construct: a `when` condition, a table `where` filter, a subset key list, a generator constant. With `--evidence-out` and `--integrity-out`: the canary is in no evidence file | add the compiled YAML to the manifest |
| F-6 | `check_manifest`: a value that is not 64 lowercase hex digits is `malformed`; absent is valid | accept any string |
| F-7 (engine) | `EvidencePayload` accepts a payload with the field and one without; it refuses a wrong form; existing corpus samples decode unchanged | make the field required |
| F-8 | the same pipeline run from two working directories, and once with `--chunked`, gives the same value | hash absolute paths |
| F-9 | the fixed-folder case of the layout gate test (`tests/e2e/project_layout/test_layout_gate.py:391`) as a `.decoy` pipeline: `decoy run --out-dir DIR --evidence-out` succeeds and writes the field; `decoy convert PIPELINE --out-dir DIR -o FILE` succeeds and its file's digest equals the field. Without `--out-dir`, `convert` refuses with the layout code, as on main | give `convert` its own copy of the layer rule |
| F-10 | replace pipeline revision A with revision B after prepare and before evidence is written: the manifest's `pipeline_fingerprint` and `compiled_pipeline_fingerprint` both describe A; `report verify` reports `pipeline_fingerprint_changed` | rehash the path in the builder |

## 6. Failure modes: class table

| # | Class | Where | Closing structure | Sentry or test | Mutation |
|---|---|---|---|---|---|
| 1 | Value-bearing output | the new manifest key | a digest of the full document; no YAML text | F-5 | add the compiled YAML to the manifest |
| 2 | Cleanup missing on an exit path | N/A: the slice opens and writes no new file; the manifest's own attempt cleanup is unchanged | the existing attempt list | F-3 checks no extra file | N/A: no new resource to clean |
| 3 | State that outlives its owner | a digest read with a later compiler; a digest compared with re-encoded text | 2.5: verify does not recompute; 2.4 names `cli_version` and the `-o` file | F-1, the docs page | recompute at verify and fail on a difference |
| 4 | Route parity and silent fallback | four evidence routes; `convert` against `run` under `--out-dir` | one builder sets the field; one layer-selection function for both commands | F-3, F-9 | set it in one route; copy the layer rule |
| 5 | Referential integrity | N/A: no table data or key is read or written | none needed | none needed | N/A: no key path is edited |
| 6 | Untrusted input | the field in a manifest that verify reads | the form check in `check_manifest` | F-6 | accept any string |
| 7 | TOCTOU, check then use | the pipeline file between prepare and the evidence write | both fingerprints come from the bytes prepare parsed; a `.decoy` run never reopens the path | F-10 | rehash the path in the builder |
| 8 | Weak test or fixture | a canary only in a `when`; a route never reached | F-5 has four constructs; F-3 names four routes and checks each wrote | F-3, F-5 | drop the subset pipeline |
| 9 | Refactor drift | the manifest builder edit | `evidence_yaml` in no budget; the existing evidence tests not edited | `check_run_boundary.py` | reorder manifest keys |
| 10 | Frozen contract | the `cli-local-1` manifest; the engine evidence payload | one optional field in both; old documents unchanged | F-2, F-7 | make the field required |

## 7. Enumerations

### Exit paths

- No new exit path. The manifest write succeeds or fails exactly as on main (`src/decoy/cli/run/_evidence.py:125`).
- A manifest with a malformed field: `report verify` and `ci check` report `malformed`, with their existing exits.

### Routes

- Run folder: the attempt path (`src/decoy/cli/run/_evidence.py:125`, `:176`).
- Fixed folder: the manifest is a batch member.
- The in-place tail: the direct writer (`src/decoy/cli/run/_evidence.py:78`).
- A write-through destination: the same manifest bytes.

### FK shapes

N/A: the slice reads no table data and no relationship. A subset key list in the pipeline is covered as text by F-5.

### Fields

- `compiled_pipeline_fingerprint` in the manifest and in the engine's `EvidencePayload`: optional, 64 lowercase hex digits.
- No path field, no config field, no `--json` field.
- One CLI option: `--out-dir` on `decoy convert`, for layer selection only.

### Output surfaces

- The evidence manifest: one more key for a `.decoy` run.
- The library evidence record: the same key.
- No new file, no new stderr line, no change to `report show`.
- `decoy convert`: one more accepted option; its emitted text is unchanged.

## 8. Reuse inventory

| Need | Reused | Where |
|---|---|---|
| The compiled YAML text | `decoy.lang.emit_yaml` | `src/decoy/lang/__init__.py:110` |
| The reviewer's way to get that text | `decoy convert -o`, with its UTF-8 file writer | `src/decoy/cli/lang/_convert.py:163`, `src/decoy/cli/lang/_shared.py:109` |
| The source bytes and their hash | prepare's one read | `src/decoy/cli/run/_prepare.py:66-76` |
| Which gate layers `--out-dir` selects | the run's layer selection | `src/decoy/cli/gate/_layers.py:356` |
| One manifest for every route | the manifest builder | `src/decoy/cli/evidence.py:228` |
| Form checks | `check_manifest` and its field table | `src/decoy/cli/evidence.py:105-123`, `:457` |
| The library record | `records.build` with `EvidencePayload` | `src/decoy/cli/library/_run_records.py:86` |

New: nothing but the field and one option on `convert`. No new file, writer, resolver, module or gate rule. Established source: recording a digest of a build input in a provenance record, as in-toto and SLSA provenance do; the digest identifies the input and the record does not carry it.

## 9. Frozen contracts touched

The `cli-local-1` manifest and the engine's `EvidencePayload` each gain one optional field. Old manifests, YAML-run manifests and old payloads are unchanged. `decoy convert` gains one option.

## 10. Slices and placement

Two slices, FP-E1 then FP-C1 (section 3). No new file, so no placement entry. The docs text goes in the existing `docs/guides/decoy-language/` folder.

## 11. V2-LOG: the file sidecar, and logged notes

**Later row LANG-SIDECAR-FILE: a copy of the compiled YAML with the evidence.** It is out of 1.1. Its plan must answer the round 1 findings before review:

1. The manifest must depend on the sidecar's publication or its verified reuse; an unrelated integrity report stays independent (`src/decoy/cli/run/_evidence.py:187`, `tests/unit/test_evidence_publish_attempts.py:14`). After delivery, a failure is a cleanup warning on main, not `EXIT_RUNTIME` (`src/decoy/cli/io/_delivery.py:706`).
2. Disclosure: withhold the YAML unless every value-bearing construct is certified safe. The decision sits beside the lowering code of each construct (`src/decoy/lang/_lower.py:281`, `src/decoy/lang/_subset.py:124`, the generator lowering) behind one public entry point, with a guard that fails when a new construct has no decision. No second inventory under `cli/lang`.
3. The path: use the manifest writer's path-base convention or a sibling-relative field in the central resolver (`src/decoy/cli/evidence.py:208`, `:645`).
4. The fixed-folder writer: create, verified reuse of a regular owner-only file, or refusal; the derived name joins the output collision inventory (`src/decoy/cli/io/_run_outputs.py:201`, `src/decoy/cli/io/_batch.py:355`, `:422`).
5. The in-place tail and stream destinations (`src/decoy/cli/run/_flow.py:295`, `src/decoy/cli/io/_batch.py:482`).
6. The name within 255 bytes, through `fit_name` (`src/decoy/_private_file.py:123`).
7. What "an earlier bundle still verifies" can mean when verify rehashes the pipeline, inputs and outputs (`src/decoy/cli/evidence.py:546`, `:719`).
8. A Placement table.

Logged notes:

| Note | State |
|---|---|
| The manifest card move has shipped (`src/decoy/cli/report/_show.py:126`) | applied: it is not in this plan's scope or size |
| S-6 used two names with different stems; S-2 did not test equal-content reuse | moot: no sidecar name in this cut; carried to the later row |
| Round 2 found no new design note and no V2-LOG item | nothing to log |
| N12 named only the success case; `ci check` findings carry a safe message and the manifest location | applied: N12 is one manifest key, and no public `ci check` output changes |

## 12. Owner question

- **OQ-14.** 1.1 ships the fingerprint only; the YAML copy is a later row. Options: (a) as written; (b) hold LANG-SIDECAR out of 1.1 until the file sidecar is planned; (c) plan the file sidecar now, about 3 more slices and the eight answers of section 11. **Recommended: (a).** It gives the reviewer a check today with about 75 lines and no new file.

## 13. Pre-mortem

1. The library stopped storing evidence for `.decoy` runs. Guard: FP-E1 before FP-C1, and F-4.
2. A reviewer's digest did not match and they suspected the run. Guard: 2.1 fixes the input of the digest; 2.4 fixes the check to the `-o` file and `cli_version`; F-1, F-8, F-9.
5. A manifest named one revision of the pipeline by its source hash and another by its compiled hash. Guard: 2.2, F-10.
3. One evidence route had no field. Guard: one builder, F-3.
4. A value reached evidence through the new field. Guard: a digest only, F-5.

## 14. Not verified

- No test was run. That the compiler's output for a pipeline file is available in the run's prepare step before run-time rewrites, as one dict. FP-C1's brief finds that point first; if the run only has the rewritten config, the slice stops and reports.
- That `decoy convert -o` writes `emit_yaml` of the same dict with no added header or trailing text. F-1 tests it.
- That the run's gate has one function that maps `--out-dir` to its layers, callable from `convert`. If the selection is inline in the run, FP-C1 first moves it to one function with no behavior change (the layout gate tests are the proof) and then calls it from both.
- That no other reader of the pipeline path exists between prepare and the evidence write for a `.decoy` run.
- That `EvidencePayload` is the only engine model that sees the manifest.
- The row plan was read at `:310-332` and `:744-756`.
