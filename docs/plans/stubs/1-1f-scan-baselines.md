Status: proposal

# Stub 1.1f: a pinned scan baseline and `decoy scan --compare` (roadmap row 29, SCAN-MULTI S3-cli)

Rules consulted: dev-rules `README.md`, `00-universal.md`, `risk-and-exceptions.md`, `development-loop.md` (PLAN, REMEDIATE round cap), `scope-discipline.md`, `proportionality.md`, `reuse-first.md`.

This is a stub, not a plan. No slice starts from it. It holds what moved out of plan 1.1a on 2026-12-10, the design direction for the full plan, and the findings that plan must answer.

Why it moved. Every review round found new blocking defects in the saved baseline: a header row stored as field names, ref names, retirement of an old baseline, two projects on one library, the envelope id. The rule applied: the feature stays in 1.1a only if a `## 1.0` roadmap row needs `--save` or `--compare`. None does. Row 29 is in the "Later (1.x)" table of `docs/roadmap/groups/scan.md`, and row 36 in the "Later (1.x)" table of `docs/roadmap/groups/library.md`.

Row plan: engine `docs/plans/2026-11-05-scan-multi-fk-discovery.md` on engine branch `plan/scan-multi`, slices S3a-cli and S3b-cli.

## Slices that moved here

| Slice | Repo | Content |
|---|---|---|
| S3a | CLI | `decoy init --save-scan`: write a baseline and pin it in the pipeline |
| SB-E1 | engine | not needed under the direction below: `bind_baseline` already reads a bare `scan-set/v1` file |
| S3b | CLI | `decoy scan --config PIPELINE --compare`, and the preflight check of the baseline |

Also moved: named changes N11, N18 and N20; owner questions OQ-7, OQ-12 and OQ-17; the P0 scenarios `preflight_with_baseline` and `scan_diff_strict_drift`; tests SC-1 to SC-5, SA-1 to SA-4 and SB-1.

## Design direction for the full plan: the simplest store

The earlier designs kept the baseline as a record in the shared library, protected by a ref. That needs ref names, retirement and a rule for two projects on one library. The full plan uses none of it:

1. **One baseline file per pipeline, in the project.** A bare `scan-set/v1` file beside the pipeline, at a name derived from the pipeline's file name. It is never in the shared library.
2. **Written with the atomic writer.** A failed write leaves the earlier baseline as it was.
3. **Pinned by digest.** The pipeline's `scan_baseline` block records `path` and `sha256`. The engine already refuses a baseline whose bytes do not match (`bind_baseline`, engine `src/decoy_engine/profiling/bound_baseline.py:92`).
4. **`--compare` and preflight read that file through `bind_baseline` only**, then compare with the engine's `diff_scan_documents` (engine `src/decoy_engine/profiling/scan_diff.py:248`). No CLI comparison loop.
5. **No refs and no prune path.** The file's life is the pipeline's life; the user deletes both.
6. **No header row is ever stored as field names.** Writing a baseline refuses a delimited source unless its column names are declared (`--column-names`, or the pipeline's declared columns). The engine's header check has a documented miss (engine `tests/unit/profiling/test_scan_set.py:167`), so the check is not relied on.
7. **Exits of `--compare`:** clean 0; drift under `--strict` 4, as `decoy scan diff --strict` returns today (`src/decoy/cli/scan.py:646`); unusable invocation 1.

## Findings the full plan must answer

From Codex round 2 on plan 1.1a (`a3cd02b00`):

1. A headerless local CSV can expose its first row: `Jane Doe,42,NY` read as a header gives no warning. Direction item 6 closes it; the test uses that fixture.
2. Baseline ref names were invalid (a record id is `sha256:` plus 64 hex digits; a ref segment allows 64 characters and no `:`). Direction item 5 removes refs.
3. `remove_refs` is a repair operation and cannot retire a live ref. Direction item 5.
4. Two projects with one library and the same relative pipeline path shared a retention identity. Direction item 1 keeps the file in the project.
5. Preflight accepted an envelope stored under the wrong object id. Direction items 1 and 3: a bare file, pinned by `sha256`; a block with no `sha256` is refused by preflight and by `--compare`.

From Codex round 1 on plan 1.1a (`9b156f5d3`): a replaced baseline must not compare clean (item 3); the strict exit code (item 7); first-row values from a cloud CSV (the full plan takes local file sources only, or waits for the cloud plan, stub 1.1e).

Still open for the full plan: N18 (preflight starts to fail on a bad baseline) changes an existing command and needs an owner answer; the `.decoy` form of the block is the existing `baseline("path", ...)` statement (`src/decoy/lang/_safety.py:55-60`); S3a must write no `on_drift`, so a run does not warn `DRIFT_NOT_CHECKED` (`src/decoy/cli/run/_pre_scan.py:170-175`).
