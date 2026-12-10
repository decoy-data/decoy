Status: proposal

# 1.2e stub: scan baseline in evidence, drift and the structure check (rows 30, 32, DRIFT-LIGHT)

This is a stub, not a plan. It is not ready for review or for a builder. The plan author turns it
into a full plan (`docs/plans/`, `plan-lint plan` OK) and that plan is reviewed alone.

Starting text: sections 12, 13 and 14 of revision 2 (`git show b63dd820:docs/plans/2026-12-10-1-2-secrets-keys-proof.md`). Index and round 2 map:
[1.2a plan](../2026-12-10-1-2a-secret-stores-params.md).

## Simpler behavior already chosen

1. **A column finding prints a position, never a name.** This holds for the drift check and the
   structure check, on both sides of the comparison, under `warn` and `fail`, on every surface.
   A pinned baseline proves its bytes; it does not prove where its column names came from (the
   header check misses personal names, `E:src/decoy_engine/profiling/_scan_text_checks.py:38`;
   names are stored at `E:src/decoy_engine/profiling/scan_set.py:488`). Table names come from the
   pipeline and can be printed. Showing the operator-declared name beside a position is a later
   improvement.
2. **The pin is checked before any source access.** Order for a run with `scan_baseline`: bind
   parameters, hash the baseline file and compare the pin, admit the key (1.2a rule), then the
   structure check, the pre-scan and the drift check. A bad pin stops the run with no source
   opened, including metadata reads.
3. **`links.baseline` holds a record id or nothing.** A library baseline writes its record id
   (the model is `BaselineLink(record_id)`, `E:src/decoy_engine/run_result/_model.py:361`). A
   plain file baseline leaves the link empty. The `scan_baseline` section records the schema tag,
   the SHA-256 and `bound`. No path is recorded.
4. **The structure check compares presence only in 1.2.** Tables and columns added or removed.
   `column_type_changed` waits until the scan set stores a physical type that a Parquet footer can
   be compared with (the baseline stores an inferred type, `scan_set.py:467`;
   `source_columns()` returns names only, `E:src/decoy_engine/profile/_declared_columns.py:124`).
5. **Sampling is not in 1.2** (revision 2 Q14; decided, owner 2026-12-10).

## Open V1 findings the plan must answer (Codex round 2)

| # | Finding | Required answer |
|---|---|---|
| 1 | A removed-column finding can print a value that is only in the old baseline | choice 1, with a cell: build a baseline from a headerless file with a personal name in row 1, change that row, check stderr, JSON, result and evidence under `warn` and `fail` |
| 3 | Structure before baseline binding breaks "a bad pin stops before any source open" | choice 2, with a cell: a bad pin with the structure check on, over the CLI, the API and tokenize |
| 4 | `links.baseline` cannot hold a path | choice 3, with a round trip of a library entry and a nested local file through the real builder and reader |
| 5 | No comparable Parquet types; a removal alone does not set the `scan_diff` drift flag (`E:src/decoy_engine/profiling/scan_diff.py:112`) | choice 4; the structure verdict reads additions and removals itself, not the drift flag; cells: unchanged file, removed low-PII column, removed table; full-drift results do not change |

## Also carry

- Dennis round 1 B4 (header names can be data), H2 (reuse `source_columns()` and the
  `scan_diff` presence diff; add only the size limit) and H6 (b): binding any `scan_baseline`
  at run start is a named change with its own boundary cell.
- `RunResult` forbids unknown keys: `scan_baseline`, `drift` and `structure` need one engine
  slice, after 1.2a's PP-E1 in writer order.
- Owner question Q15 (`on_drift: fail` starts to stop runs).
- Row 36 (1.1) for the library-path case; row 87 (1.8) for cloud inputs.

Depends on: 1.2a only for the run order (parameters and key admission come first). Size: about 6
slices (one engine fields slice, 30-C1, 32-C1, 32-C2, DL-E1, DL-C1).
