Status: proposal

# Stub 1.1e: cloud pipelines (roadmap row 64 CLI-CLOUD)

Rules consulted: dev-rules `README.md`, `00-universal.md`, `risk-and-exceptions.md`, `development-loop.md` (PLAN, REMEDIATE round cap), `scope-discipline.md`, `proportionality.md`.

This is a stub, not a plan. No slice starts from it. It holds what moved out of plan 1.1a on 2026-12-10 and the findings a full plan must answer before review.

Why it moved. Three review rounds each found new blocking defects in the cloud lane. The orchestrator's rule: a cloud-specific slice stays in 1.1a only if a `## 1.0` roadmap row needs it to close. None does. Row 64 is in the "Later (1.x)" table of `docs/roadmap/groups/connect.md`, on `origin/main` and on `origin/docs/roadmap-1x-sections`.

Row plan: engine `docs/plans/2026-11-12-cli-cloud.md` on engine branch `plan/cli-cloud`, revision 3.5 (`bfbcefd6`). It stays the base. Merged already: EC0, EC1, EC2a, EC2b (engine #554), CC1 (CLI #239).

## Slices that moved here

| Slice | Repo | Content |
|---|---|---|
| EC3 | engine | `ObjectPointerStore` behind `PointerStore` |
| EC4 | engine | `CloudDeliveryStage` |
| REL-C | engine, CLI | the release that carries EC3 and EC4, and the CLI repin |
| CC2a | CLI | `RootKind.cloud_prefix`, the cloud placer |
| CC2b | CLI | the run route, evidence, the S3 target refusal lifted |
| CC3 | CLI | S3 and GCS sources through the spool |
| CC4 | CLI | scratch sweep at run start |
| EC5 | engine | GCS write operations, fake-gcs-server CI job |
| CC5 | CLI | the GCS target refusal lifted |

## Contracts that moved here

- Invariants I-C1 (the pointer, confirmed failure against uncertain commit), I-C2 (delete only on a confirmed failure) and I-C3 (the spool lives on the run's exit stack; the same `ExitStack` encloses `prepare` and `execute`, `src/decoy/cli/run/_flow.py:218`).
- Tests 64-B1 to 64-B5.
- Named changes N1 (S3 targets), N2 (S3 and GCS sources), N3 (GCS targets), N15 (scratch sweep at run start).
- P0 scenario `scratch_dead_arena`, and the budgets of the cloud slices.
- Owner decision OQ-10 (2026-12-10): "GCP is allowed for development but not for running tests." One recorded manual check on a real GCS bucket is allowed, with the `decoy-test-ops` service account and a small bucket that is deleted after. The suites and CI never run on GCP.
- Owner question OQ-1: a cloud run cannot resume. Plan 1.1b refuses resume for any cloud source or target.
- The cloud cell of resume test R-B6 (an S3 source with a local target leaves no store): it runs on the head that has both CC3 and the resume activation slice.

## Findings the full plan must answer

From Codex round 1 on plan 1.1a (`9b156f5d3`):

1. **Lost-reply recovery has one outcome, not two.** The existing pointer does one outcome read in the call that wrote. Row plan AT-C19c requires exit 0 with `publication_commit_uncertain` when that read is not conclusive. AT-C26 lets the store apply the write after a read returned the old pointer. So no later invocation has proof that allows deletion. Remove next-run cleanup of an uncertain attempt. Keep the manifest, the objects and the vault. Leave live evidence untouched while the outcome is not resolved. Extend 64-B5: start a second invocation before the delayed write applies.
2. **Cloud evidence against `build_manifest`.** AT-C30 needs an `object` basename and the digest of the staged output. The writer validates its own result and every fingerprint entry needs `path` (`src/decoy/cli/evidence.py:125`, `:408`). `report verify` and `ci check` resolve every digest against a local file (`:546`). Define the cloud entry and how it is verified, in the writer and the reader. Test: deliver with `--evidence-out`, remove the arena, put an unrelated local file of the same name in place, and verify. The local file must never stand in for the object.
3. **A chunked cloud CSV source.** The CLI builds lazy candidates and refuses a selected table with no candidate (`src/decoy/cli/run/_execute.py:318`). The engine's lazy file reader needs `type: file` and an explicit `has_header` for CSV. Neither cloud descriptor accepts that field. Specify the read-side descriptor built from the spool, use the header convention of `csv_file_source` (`src/decoy/cli/_sources.py:238`), and keep the original binding for admission and evidence. 64-B4 checks the first data row and the total for CSV and for Parquet.
4. **The cloud `MANIFEST` row format.** It is `table<TAB>basename<TAB>digest<LF>` and assumes a table name has no tab or newline. `TableConfig.name` is a plain string. Specify an encoding with no ambiguity, or a cloud-layout refusal before upload. Test both delimiters with a valid object key.
5. **A cloud source in a scan.** The engine's data-looking-header check runs only for `type: file`. A headerless cloud CSV can put first-row values into field names. Plan 1.1a refuses `--save` and `--compare` for a source that is not a local file. The full plan here either applies the shared header check to cloud readers and lifts that refusal, or keeps it.

From Codex round 2 on the program plan (`9c36ddf62`): V1-7 (the pointer after a lost response) and the spool half of V1-3. Item 1 and I-C3 above are their current form.

From Dennis round 1 (`22ee538b`): the scratch sweep is a user-visible change (N15) and needs its own scenario.

## Order when it is planned

The full plan goes through the plan gate alone. Its CLI slices share `run/_execute.py`, `run/_prepare.py`, `run/_context.py`, `io/_delivery.py`, `run/_evidence.py` and `extras.py` with plans 1.1a to 1.1d; it takes its turn after whichever of them has merged.
