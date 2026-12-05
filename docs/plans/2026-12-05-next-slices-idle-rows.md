# Next slices for the idle 1.0 rows (CLI half)

Status: plan (delta on passed plans, read against CLI main `09156ece` and engine main `cb8036513`,
2026-12-05)

Rows: 24zj PROP-SURFACE (C2), PER-COLUMN-ROUTING (S3), DECOY-LANG (close), RATCHET-BURNDOWN (not
1.0).
Risk tier: R1 for both slices (import paths and one test; no CLI behavior changes). They ride an
engine repin, which is a full-suite trigger.
Approver: one independent reviewer per slice.
Rules consulted: universal rules, risk and exceptions, development loop, scope discipline,
proportionality, API and compatibility, testing (test depth).

The engine half is in the engine repo: branch `plan/next-1205`,
`docs/plans/2026-12-05-next-slices-idle-rows.md`.

Established solutions: no new design problem. C2 follows `E:docs/plans/PROP-SURFACE-WIDE-PLAN.md`
section 7; S3 follows the PER-COLUMN-ROUTING plan, slice S3.

## 1. 24zj C2: fix the two imports the next engine pin breaks

### 1.1 Why now

The CLI pins engine 0.28.11. Engine #968 and #973 merged after that tag and took 70 names off the
engine root. Two CLI imports use names that are gone from the root on engine main:

| Site | Import today | New home on engine main |
|---|---|---|
| `src/decoy/cli/project/_scan_scaffold.py:289` and `:315` | `from decoy_engine import keyed_columns_for_config` | `decoy_engine.secret_providers` |
| `tests/e2e/run_progress/test_run_progress_events.py:25` | `from decoy_engine import PhaseEvent, event_to_dict` | `event_to_dict` is in `decoy_engine.progress`; `PhaseEvent` stays on the root |

The first one is product code: `decoy init SOURCES` would fail at the header step on the next pin.
The passed plan's C2 list was written before that module existed, so it does not name this site.

Guarantee: on the next engine pin, every CLI import of an engine name resolves, and
`decoy init SOURCES` and the progress tests behave as on 0.28.11. Non-goal: the 22 working
home-path imports of `PipelineConfigError`, `PlanCompileError` and `Profile` (13 source files).
The passed plan moves them to the root for one style. They work on both pins, so they are not a
V1 blocker and go to V2-LOG.

### 1.2 Behavior

1. `_header` and `_decoy_header` import `keyed_columns_for_config` from
   `decoy_engine.secret_providers`. Output text of `decoy init` does not change.
2. The progress test imports `event_to_dict` from `decoy_engine.progress`.
3. Engine W7 (if it is in the pinned release) removes `register_secret_provider` and
   `ConnectorAuthError` from the root. The CLI imports neither, so nothing to do.

### 1.3 Acceptance tests (red first)

- `tests/sentry/test_engine_import_surface.py::test_every_engine_import_resolves_against_the_pinned_engine`
  is the red-first proof. It exists. On the repin branch before this fix it fails and names
  `_scan_scaffold.py:289` and `:315`. After the fix it passes. No new sentry.
- `tests/e2e/init_scan/` (existing): the scaffold header cells pass on the new pin. They cover the
  keyed-column line in both the YAML and the `.decoy` header.
- `tests/e2e/run_progress/test_run_progress_events.py` collects and passes on the new pin. Before
  the fix it fails at import.
- The full CLI suite on the paired heads (engine release, CLI repin head) has no new failing id
  against the saved main baseline.

Failure modes: the fix lands without the pin bump (the new home exists on 0.28.11 too, so this is
safe and may merge first); the repin lands without the fix (the sentry stops it).

### 1.4 Files and size

`src/decoy/cli/project/_scan_scaffold.py` (2 lines), the progress test (1 line split in 2). About
4 lines. No new file and no new public name. Both new homes exist on 0.28.11, so the fix can merge
on today's pin, before the repin PR.
Overlap: none with RUN-STREAM S1b-3 or S2-0 (they do not edit `_scan_scaffold.py` or the progress
test).

## 2. PER-COLUMN-ROUTING S3: the mixed label on a full-frame table

The chunked half of S3 is on main:
`tests/e2e/chunked_route/test_chunked_route_labels.py:174`
(`test_chunked_label_is_mixed_for_one_table_with_native_and_python_columns`).

Left for S3: one test, after the engine release that holds S2b is pinned.

- `test_full_frame_label_is_mixed_for_one_table_with_native_and_python_columns`, in
  `tests/e2e/test_run_native.py`. A 2,000-row table with one `shuffle` column and nine `hash`
  columns, run with the companion present. Behaviour: exit 0; the run card and `--json`
  `native_route` say mixed (native and Python columns), read from `_native_gate.py:330`; the
  output equals a `--no-native` run byte for byte. Failure mode: the card says `native` while one
  column ran on pandas, or says `pandas` for the whole table. Red on the pin before S2b (the table
  is not mixed there).

No CLI source change is expected. If the label is wrong on the new pin, that is a
ROUTE-LABEL-TRUTH defect; stop and report it, do not patch the label in this slice.
Size: about 40 test lines. Overlap: none.

## 3. Rows with no build slice

- **DECOY-LANG: close-ready.** S1 to S6 are merged (#333, #359, #419, #444, #445, #446, and S6
  through #462, #467 to #471). S7 is row LANG-SIDECAR (1.1). S8's `decoy init` half shipped with
  S6: `cli/project/_scan_scaffold.py:86-87` reads the engine's `ColumnSuggestion.decided_by`, which
  includes `classifier`, and writes each suggestion as a rule to check. S8's `decoy convert` half
  moved to 1.x (dev board answer in OWNER-QUESTIONS: convert does not read data). The `.decoy`
  line number on schema errors shipped in S2 (#419). Left: the roadmap row and the 1.x candidate
  line for the convert half, in the next docs batch.
- **RATCHET-BURNDOWN: not a 1.0 row.** `docs/ROADMAP.md` lists it under Later for the health group.
  BD-A0, BD-E1, BD-E1b, BD-E2 and BD-E3 are merged. No more burndown slices before 1.0. The 1.0
  guard is RATCHET-GROWTH.

## 4. Enumerations

### Exit paths

- C2: none new. Without the fix on the new pin, `decoy init SOURCES` would exit 3 on an
  `ImportError` at `_scan_scaffold.py:289`.
- S3: none new; the test asserts exit 0.

### Routes

- C2: N/A: import paths only, no route code.
- S3: the full-frame unified slice with a mixed table. The chunked label is already tested
  (`test_chunked_route_labels.py:174`).

### FK shapes

- C2 and S3: N/A: neither touches relationships; the S3 table has no key.

### Fields

- C2: none.
- S3: reads `native_route.label` in `--json`, built from the table state at
  `src/decoy/_native_gate.py:330`; adds no field.

### Output surfaces

- C2: the `decoy init` scaffold header (unchanged text).
- S3: the run card and `--json` (asserted, not changed).

## 5. Class table

| Class | Topic | Closing structure | Sentry or property test | Mutation |
|---|---|---|---|---|
| 1 | value-free errors and logs | N/A: no message is added or changed | | |
| 2 | cleanup | N/A: no resource is opened | | |
| 3 | state | N/A: no state is kept | | |
| 4 | route | the label comes from the engine's `executed_backends` through `_native_gate.py`; S3 asserts it for the full-frame mixed case | the S3 test; `test_chunked_route_labels.py` | make the gate report `native` when any column is native: the S3 test fails |
| 5 | referential | N/A: no key or relationship | | |
| 6 | untrusted input | N/A: no new input | | |
| 7 | toctou | N/A: no check then use | | |
| 8 | weak tests | S3 compares output bytes with a `--no-native` run, not only the label | the S3 test | none in the CLI (test-only slice); the engine P5 mutations cover the mixed run |
| 9 | refactor | C2 moves two imports; behavior is pinned by the existing init and progress tests | `tests/e2e/init_scan/`; the progress test | import a wrong name: the import surface sentry fails |
| 10 | frozen | every engine name the CLI imports must exist on the pin | `test_engine_import_surface.py` | revert one import to the root on the new pin: the sentry fails |

## 6. Reuse inventory

| Need | Reused | New code |
|---|---|---|
| Find a CLI import the pin lacks | `tests/sentry/test_engine_import_surface.py` | none |
| Mixed-table fixtures and label helpers | `tests/e2e/chunked_route/test_chunked_route_labels.py` | one test |
| Repin steps | the engine repin checklist (compatibility, fences, pin prefix, Dockerfile ARG, catalog) | none |

## 7. Frozen contracts and compatibility

No CLI flag, exit code, `--json` shape or config key changes. The CLI's contract with the engine pin
is its import surface; C2 keeps it true on the next pin.

## 8. Slices

| Slice | Content | Size | Starts |
|---|---|---|---|
| C2 | two import fixes | about 4 lines | now (works on 0.28.11) |
| S3 | one e2e test | about 40 lines | after the pin that holds engine S2b |

## 9. Pre-mortem

- The repin PR is opened before C2 merges. The import surface sentry fails and names the site; the
  repin builder applies section 1 in the same diff.
- The engine release also holds W7. The CLI imports neither W7 name, so the repin is not affected.
- S3 is written before S2b ships and asserts `pandas`. Guard: S3 starts only on the new pin.
- Someone widens C2 to the 22 home-path imports. That is V2-LOG; it adds review cost and no fix.
