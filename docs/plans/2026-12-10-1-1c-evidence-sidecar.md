Status: plan

# Decoy 1.1c: the compiled pipeline in run evidence, first cut (LANG-SIDECAR)

Rules consulted: dev-rules `README.md`, `00-universal.md`, `risk-and-exceptions.md`, `development-loop.md` (PLAN, REMEDIATE round cap), `testing.md` (Test depth), `architecture.md`, `cross-cutting-concerns.md`, `proportionality.md`, `reuse-first.md`, `scope-discipline.md`, `api-and-compatibility.md`; CLI `CODEMAP.md` ("Where Things Go").

Owner: Cam. Author: planner (Architect role). Date: 2026-12-10. Revision 2 of this file (after Codex round 1 on it, NO-GO on `9b156f5d3`, eight V1). Bases: CLI `origin/main` `c893f958`, engine `origin/main` `696a0b5c0` (0.28.14).

Reviewed alone. Sibling documents: 1.1a `docs/plans/2026-12-10-1-1-production-pipelines.md` (the shared proof P0, the release REL-A and the file order), 1.1b, 1.1d.

Anchors: a path that starts with `src/decoy/` or `tests/` is in the CLI repo. `E:` is the engine repo, and an `E:` path with no folder prefix is under `src/decoy_engine/`. Risk: R2 for both slices.

## 0. The design in one paragraph, and what it answers

Seven of the eight findings have one root: the row plan publishes a second file beside the manifest. A second file needs its own publication order, name, path rule, writer contract, routes and disclosure rule. This cut ships no second file. **The manifest of a `.decoy` run gains one optional field, `compiled_pipeline_fingerprint`: the SHA-256 of the YAML the compiler makes from the pipeline file.** A reviewer who has the `.decoy` file gets the same YAML from `decoy convert`, which exists, and compares its digest. The file sidecar is a later row (section 11), with the findings it must answer.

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
| V1-8: "an earlier bundle still verifies" promised more than verify can give | the promise is gone with the file. Section 2.4 says what is promised |
| DESIGN: the disclosure decision belongs beside the lowering code; use `decoy.lang.emit_yaml` | 2.1 uses `emit_yaml`. The disclosure decision is a requirement on the later row (section 11) |

## 1. Goal and today

**Goal.** The evidence of a `.decoy` run identifies the exact YAML that the pipeline compiled to, so a reviewer can check it against the pipeline file.

**Today on main.** The manifest names and hashes the `.decoy` file (`src/decoy/cli/evidence.py:114-115`, `src/decoy/cli/run/_evidence.py:62`). One builder makes every manifest and validates its own result (`src/decoy/cli/evidence.py:228`, `:408`). The reader tolerates extra top-level keys (`:100`). The manifest is written by the attempt path (`src/decoy/cli/run/_evidence.py:125`), by the direct writer on the in-place tail (`:78`, called at `src/decoy/cli/run/_flow.py:295`), and to write-through destinations such as `/dev/stdout`. The CLI stores the full disk manifest as the library evidence record (`src/decoy/cli/library/_run_records.py:86`), and a test requires the two to be equal (`tests/e2e/library/test_run_evidence_records.py:110`). The engine's `EvidencePayload` forbids fields it does not declare (`E:records/_payloads.py:126`). The compiler's serializer is public: `decoy.lang.emit_yaml` (`src/decoy/lang/__init__.py:110`), used by `decoy convert` (`src/decoy/cli/lang/_convert.py:163`). The manifest card already lives in the UI package; `report show` passes it `hash_ok` (`src/decoy/cli/report/_show.py:126`).

## 2. Behavior

### 2.1 The field

- Name: `compiled_pipeline_fingerprint`. Value: 64 lowercase hex digits, the SHA-256 of the UTF-8 bytes of `decoy.lang.emit_yaml(config)`, where `config` is what the compiler returns for the pipeline file, before any run-time rewrite (resolved paths, a spool, `--rows`). So the value depends only on the pipeline text and the compiler, and equals the digest of what `decoy convert PIPELINE` prints with the same CLI.
- Present only for a run of a `.decoy` pipeline. A YAML run's manifest is unchanged.
- It is one more key of the manifest, so `manifest_hash` covers it like every other key.
- `check_manifest` accepts the field when it has that form and reports `malformed` when it is present with another form. Absent is valid: old manifests verify unchanged.

### 2.2 One place sets it

The run passes the compiled config's digest to the one manifest builder. Every route gets the field because every route calls that builder: the attempt path, the fixed-folder batch, the in-place tail, and a write-through destination. No route writes any other file.

### 2.3 The library record

The disk manifest and the library evidence record stay equal. That needs the engine model to know the field. FP-E1 adds it as an optional string with the same form. FP-C1 starts from the CLI repin that carries FP-E1; until then the CLI does not write the field.

### 2.4 Promised and not promised

Promised: for a `.decoy` run, the manifest carries the digest of 2.1; no evidence file holds any part of the compiled YAML; a manifest written before this change, and every YAML-run manifest, verifies as before.

Not promised: that `report verify` recomputes the digest. A later CLI can compile the same pipeline to different YAML bytes, so a mismatch at verify time is not proof of a changed run. A reviewer compares with `decoy convert` of the CLI version the manifest names in `cli_version`. Not promised: a copy of the compiled YAML in the evidence (section 11).

## 3. Slices

| Slice | Repo | Src / test lines | Content |
|---|---|---|---|
| FP-E1 | engine | ~15 / ~60 | `EvidencePayload` gains the optional field `compiled_pipeline_fingerprint` with its form check; the compat corpus sample; in REL-A of plan 1.1a |
| FP-C1 | CLI | ~60 / ~200 | the digest of 2.1 computed once in the run's prepare step for a `.decoy` pipeline; the field in the manifest builder and in `check_manifest`; the docs page on how to check it with `decoy convert`; CHANGELOG. After the repin of REL-A |

About 75 source lines. FP-C1 edits `src/decoy/cli/evidence.py` (771 lines; it adds about 10) and `src/decoy/cli/run/_evidence.py`; no other 1.1 plan edits them now that the cloud lane is a stub.

P0 budget (plan 1.1a), added by a tests-only PR when this plan passes: FP-C1 "`evidence_decoy`: one manifest key". `evidence_yaml` is in no budget.

Named change N12: the manifest of a `.decoy` run gains `compiled_pipeline_fingerprint`. Changelog: "Added: run evidence records the fingerprint of the compiled pipeline".

## 4. Invariants

- I-F1: no evidence file holds compiled YAML or any literal from it. Structure: the only new content is a fixed-length digest. Test F-5.
- I-F2: the field is in every manifest of a `.decoy` run, whatever route wrote it, and in none of a YAML run. Structure: one builder. Test F-3.
- I-F3: the disk manifest equals the library evidence record. Structure: the engine model declares the field before the CLI writes it. Test F-4.

## 5. Acceptance tests, red first

| Test | Asserts | Mutation |
|---|---|---|
| F-1 | a `.decoy` run with `--evidence-out`: the field equals the SHA-256 of the stdout of `decoy convert` for the same file; `report verify` and `decoy ci check` pass | hash the config after run-time rewrites |
| F-2 | a YAML run's manifest has no such key (`evidence_yaml` unchanged); a manifest fixture written before this change verifies | write the key for every run |
| F-3 | the field is present and equal on each route: run folder, `--out-dir`, the in-place tail, and `--evidence-out /dev/stdout`. In each case the evidence folder gains no file other than the manifest | set the field in the attempt path only |
| F-4 | with the library on, an eligible `.decoy` run stores an evidence record whose payload equals the disk manifest, and the run-result record links it (the existing equality test, extended to a `.decoy` run) | write the field before the engine model has it |
| F-5 | four `.decoy` pipelines, each with a canary row value in one construct: a `when` condition, a table `where` filter, a subset key list, a generator constant. With `--evidence-out` and `--integrity-out`: the canary is in no evidence file | add the compiled YAML to the manifest |
| F-6 | `check_manifest`: a value that is not 64 lowercase hex digits is `malformed`; absent is valid | accept any string |
| F-7 (engine) | `EvidencePayload` accepts a payload with the field and one without; it refuses a wrong form; existing corpus samples decode unchanged | make the field required |
| F-8 | the same pipeline run from two working directories, and once with `--chunked`, gives the same value | hash absolute paths |

## 6. Failure modes: class table

| # | Class | Where | Closing structure | Sentry or test | Mutation |
|---|---|---|---|---|---|
| 1 | Value-bearing output | the new manifest key | a digest of the full document; no YAML text | F-5 | add the compiled YAML to the manifest |
| 2 | Cleanup missing on an exit path | N/A: the slice opens and writes no new file; the manifest's own attempt cleanup is unchanged | the existing attempt list | F-3 checks no extra file | N/A: no new resource to clean |
| 3 | State that outlives its owner | a digest read with a later compiler | 2.4: verify does not recompute; the docs name `cli_version` | F-1, the docs page | recompute at verify and fail on a difference |
| 4 | Route parity and silent fallback | four evidence routes | one builder sets the field | F-3 | set it in one route |
| 5 | Referential integrity | N/A: no table data or key is read or written | none needed | none needed | N/A: no key path is edited |
| 6 | Untrusted input | the field in a manifest that verify reads | the form check in `check_manifest` | F-6 | accept any string |
| 7 | TOCTOU, check then use | N/A: the digest is computed once from the config in memory and never re-read from disk | one computation in prepare | F-8 | N/A: nothing is read twice |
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

### Output surfaces

- The evidence manifest: one more key for a `.decoy` run.
- The library evidence record: the same key.
- No new file, no new stderr line, no change to `report show`.

## 8. Reuse inventory

| Need | Reused | Where |
|---|---|---|
| The compiled YAML text | `decoy.lang.emit_yaml` | `src/decoy/lang/__init__.py:110` |
| The reviewer's way to get that text | `decoy convert` | `src/decoy/cli/lang/_convert.py:163` |
| One manifest for every route | the manifest builder | `src/decoy/cli/evidence.py:228` |
| Form checks | `check_manifest` and its field table | `src/decoy/cli/evidence.py:105-123`, `:457` |
| The library record | `records.build` with `EvidencePayload` | `src/decoy/cli/library/_run_records.py:86` |

New: nothing but the field. No new file, writer, resolver or module. Established source: recording a digest of a build input in a provenance record, as in-toto and SLSA provenance do; the digest identifies the input and the record does not carry it.

## 9. Frozen contracts touched

The `cli-local-1` manifest and the engine's `EvidencePayload` each gain one optional field. Old manifests, YAML-run manifests and old payloads are unchanged.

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
| N12 named only the success case; `ci check` findings carry a safe message and the manifest location | applied: N12 is one manifest key, and no public `ci check` output changes |

## 12. Owner question

- **OQ-14.** 1.1 ships the fingerprint only; the YAML copy is a later row. Options: (a) as written; (b) hold LANG-SIDECAR out of 1.1 until the file sidecar is planned; (c) plan the file sidecar now, about 3 more slices and the eight answers of section 11. **Recommended: (a).** It gives the reviewer a check today with about 75 lines and no new file.

## 13. Pre-mortem

1. The library stopped storing evidence for `.decoy` runs. Guard: FP-E1 before FP-C1, and F-4.
2. A reviewer's digest did not match and they suspected the run. Guard: 2.1 fixes the input of the digest; the docs name `cli_version`; F-1 and F-8.
3. One evidence route had no field. Guard: one builder, F-3.
4. A value reached evidence through the new field. Guard: a digest only, F-5.

## 14. Not verified

- No test was run. That the compiler's output for a pipeline file is available in the run's prepare step before run-time rewrites, as one dict. FP-C1's brief finds that point first; if the run only has the rewritten config, the slice stops and reports.
- That `decoy convert` prints `emit_yaml` of the same dict with no added header or trailing text. F-1 tests it.
- That `EvidencePayload` is the only engine model that sees the manifest.
- The row plan was read at `:310-332` and `:744-756`.
