# Roadmap inbox

Status: current

Part of the roadmap: [ROADMAP.md](../ROADMAP.md). Path shorthand (`E:`, `C:`, `P:`, vault) is defined there.

Every new finding, review note, QA result, audit item and idea lands here first, as one line: the
date, where it came from, and what it is. Nothing goes straight into a group file.

Triage empties this page. Each item gets exactly one outcome:

| Outcome | Where it goes |
|---|---|
| Blocks 0.1.0 | The 0.1.0 table of its group file. Only if it meets freeze, safety or broken-today (see the roadmap). |
| Later | The Later table of its group file, with its bucket from [post-1.0-plan.md](post-1.0-plan.md). |
| Maintenance | The Maintenance table of its group file. |
| Rejected | Deleted, with one line in [decisions.md](decisions.md) if someone may ask again. |

## Untriaged

- 2026-12-23, structure review pass 2 ([record](../records/2026-12-23-structure-review-pass-2.md)): public engine names with no production caller in the engine, CLI or platform: `E:phase.py` (585 lines, listed as a frozen surface), `validation.validate_config`, `plan.validate.validate_plan`, `progress.StructuredEventsSink`, the V1 graph codes in `E:validation_result.py`, the v2 vault reader (`E:vault/_v2_reader.py`, nothing writes v2) and `register_faker_provider_v2` (also in the 2026-11-22 freeze-surface item below). Open question: delete before the 1.0 freeze, or keep through 1.x. A removal after 1.0 is a 2.0 break, so this meets the freeze test if the answer is delete.
- 2026-12-23, structure review pass 2: the CLI decides output bytes that the engine does not own: lossless integer coercion and the CSV type rules in `C:cli/io/_targets.py` (ported from the platform). Open question: move the table writer into the engine, or keep the CLI choke point in [working-rules.md](working-rules.md) and close this. OUTPUT-SCHEMA and PANDAS-DEP-DROP touch the same code.
- 2026-12-23, structure review pass 2 (low confidence, callers not traced): two quarantine sinks, plaintext JSONL in `E:quarantine.py` under `quarantine:` and the encrypted sink in `E:declared_casting/` under `protected_quarantine:`. Check whether OOC-QUARANTINE should leave one.
- 2026-12-23, checklist reconciliation ([record](../records/2026-12-23-cli-qa-checklist-reconciliation.md)): with one object file under `.decoy/library/objects/` corrupted, `decoy library fsck` exits 4 with `object_corrupt` but `decoy library path` still reports `mode: normal`. The checklist (LIB-03) expected degraded mode. Decide which is intended.
- 2026-12-23, checklist reconciliation: the scan scaffold's comment says "use keep to leave the values alone", but `column : keep` is refused with `lang.unknown_strategy` (`passthrough` works; `keep` is a statement). Make the comment show the form that works.
- 2026-12-10, enterprise readiness review ([record](../records/2026-12-10-enterprise-readiness-reconciliation.md)): eight findings E1 to E8 on what blocks enterprise use after 0.1.5, each with a proposed move (row 86 to 0.1.5; row 83 to 0.1.2; row 72 to 0.1.1; slots for CLIENT-KEYS, TOKEN-VAULT-MAC, VAULT-STREAM, TOKENIZE-CHUNKED, CLOUD-CHUNKED and DRIFT-LIGHT; a two-minor security window; no runtime license check in row 90a; a dated platform restart). Proposal only; no row changed.
- 2026-11-22, header promo video (vault `10_Projects/decoy/header-promo-video-2026-11-22.md`): `decoy scan` does not flag a 16-digit `card_number` column.
- 2026-11-22, header promo video: the run card prints `v` where a check mark is expected.
- 2026-11-22, freeze-surface audit (vault `10_Projects/decoy/freeze-audit-2026-11-22.md`), QA notes: env-var freeze rows; `DECOY_PK_LENIENT` and `DECOY_FK_STRICT_DETERMINISM` are dead; five error classes are never raised; freeze rows for the CLI `settings.json` and the library layout; six spellings of the output flags; the `--post-validate` name; the `--native` and `--no-native` pair; the library gaps in `-y`, `-q`, `-v`, `--json` and `status`; the legacy wire codes `route.legacy_lane` and `safe_output.legacy_withheld`; the mix of stored-tag styles; `register_faker_provider_v2`.
- 2026-11-22, QA (found at CLI #381 CI, exempted in `test_items_error_envelope`): `decoy validate CONFIG --json` reports a bad config as a validation-result document (status error), while `validate config` emits the `decoy-error/v1` envelope. The two disagree. Fixed 2026-12-14 (CLI #648, `fdb749f0`).
- 2026-11-22, QA, engine #757 (DELIV E2a): LOW-1 `FD_STAGED_LABELS` placement; LOW-2 a duplicate `os.replace` in `_local` (one `_rename_staged` would keep registry 201); LOW-3 the mode refusal class differs per policy; LOW-4 a pointer of kind `dir` is not refused (unreachable).
- 2026-11-22, V2-LOG, CHUNKED-STRUCT: the `_fk_keys` rebuild has two ways to restore the source type (the declared-type rebuild and the post-cast `_with_source_types`); fold them into one per-column policy. `is_nested_type` misses list views (`pa.types.is_nested` includes them); this predates engine #754.
- 2026-11-22, V2-LOG, NATIVE-MISSING-WARN: the notice uses `any()` over the plan, while unified-slice admission uses `all()` per table, so a partial companion can fall back with no notice; decide per table. Keep one cached probe per process. `run_pipeline_isolated` does not carry `native_fallback_code`. Text-only configs get no warning (Q2).
- 2026-11-22, V2-LOG, DELIV C0 (CLI #378): in `CREATE_ONCE`, an interrupt between REPLACED and the restore leaves a collision window; an existing hard-link collision is adopted through `_same_file`. `publish_local_targets` is about 80 lines with a nested `try` (moved code).
- 2026-11-22, V2-LOG, platform: docs and comments mention engine names that engine #760 removed (`FlagPauseSignal`, `get_default_executor`, `VALIDATION_CODES`): `api/models.py:2960`, `notifications/router.py:53` and `docs/architecture/*`.
- 2026-11-22, V2-LOG: a route-table sentry for the engine route docs (DOC-DRIFT-ROUTES Q1, recommended answer applied). `run_mask_chunked` defaults `native_threads` to 1 (ENGINE-THREADS-DEFAULT Q1).
- 2026-11-24, V2-LOG, FREEZE-OUTPUT O2 (CLI #403, review): a DataFrame CSV target follows `os.linesep` (`_targets.py`, pandas writer), so Windows writes CRLF where Linux and macOS write LF. Windows is outside the V1 support tier; pin the line terminator when Windows lands.
- 2026-11-22, code-quality handoff (not in this repository): run one full read-only quality audit at V1 alpha, beside QA, and triage its findings with QA's; a delta pass on the alpha-to-release diff before REL-GATE. Candidate for release-gates R1.
- 2026-11-22, code-quality handoff section 4: a narrow freeze-surface audit now (public names, reason codes, flags, exit codes, `--json` shapes, config keys, env vars, stored formats) for anything rows 24zj and FREEZE-SURFACE miss.
- 2026-11-22, code-quality handoff section 5: standard pre-merge checks in the dev loop (`/simplify` and `/code-review` on every PR diff, `/security-review` and a Windows checklist by area) and a `lintdebt` ratchet step in `gates.sh` for both repos. Open questions in section 6.
- 2026-11-22, 1.x program ([releases-1x.md](releases-1x.md)): six decisions (the `risk-utility-report/v1` tag, the copula DP route, the Faker locales compatibility call, Q15 for F01, the copula snapshot, dark landing). Listed there, not repeated here.
- 2026-11-18, carried from draft CLI #321 (not on main before): freeze, proportionality audit C9: `DateShiftStrategy`, a V1 class never built (two helpers are used); if it is exported, remove it before the freeze. FREEZE-SURFACE holds C10, C16 and J2 but not C9.
- 2026-11-18, carried from CLI #321, outside review (docs PR #319): freeze, drop Python 3.10 and move the certified DP profile to a supported version. Dropping an interpreter after 1.0 refuses an install that works.
- 2026-11-18, carried from CLI #321, outside review: broken today, a generated sequential id came out negative and a date column came out as lorem text; the fidelity report scored that column 1.000, and the run card and the report disagree. A reproduced function break is a 0.1.0 row.
- 2026-11-18, carried from CLI #321, outside review: broken today, `examples/mask_example.yaml` fails `decoy validate`, and `decoy init --preset generate` fails on the demo's own CSV (EXAMPLES-FIX).
- 2026-11-18, carried from CLI #321, outside review: broken today, the README gives the wrong output location and exit-code meanings (README-FIX). Row 92 (REL-DOCS) may fix it first.
- 2026-11-21, language write-up (decided: go with recommended): `decoy validate` on a `.decoy` file shows an engine schema error with the config path but no line number, while `compile_text` has the line. Fix inside row DECOY-LANG.
- 2026-11-21, language write-up: check that the guide's `date_shift(min_days: -30, max_days: 30)` examples (02-masking.md, cheat-sheet.md, agent-card.md) still compile now that DATE-SHIFT-FORMAT requires `date_format` on text dates; fix the guide in that row if not.
- 2026-11-21, language write-up: `decoy validate` accepts an S3 target that `decoy run` refuses. Cloud buckets are out of 0.1.0 (decided 2026-11-21), so this goes with row 64 CLI-CLOUD.
- 2026-11-18, engine #695 review (FAKER-MIGRATE S1): masking with Faker `address_city` (and the
  reflected `city`) in locale `it_IT` is not deterministic across processes. The same seed and key
  give different output under different `PYTHONHASHSEED` values, on the real `run_pipeline` route,
  in both deterministic and positional mode. Cause: Faker builds the it_IT city list from a set, so
  its order follows the string hash. en_US is stable. Likely blocks 0.1.0 (broken today: same-seed
  masking must be reproducible). Separately, unseeded module-level `random` makes `passport_*` and
  some es_ES, es_MX, uk_UA, sv_SE, th and el_GR providers non-reproducible in generation.
- 2026-11-28, V2-LOG, FIXED-LIST-NULL (PARQUET-FIXEDLIST-NULL S1, planner probe): no CLI source (CSV, Parquet, fixed width, DuckDB, Postgres, cloud) can deliver a null fixed-size list to the CLI Parquet writers. DuckDB refuses the write. Not V1. Moved to 2.0, decided 2026-12-04: see [2.0-holding.md](2.0-holding.md).
- 2026-11-28, V2-LOG, F25 G7-3 (design review): target anchoring, a runtime audit hook (9.1 to 9.3), about 100 fault-matrix cells, and a rerun of mutations G47, G48, G50 to G55 and G14 to G33. Not V1: no caller changes the working directory mid-run, and the static scanner covers the current code.
- 2026-11-28, V2-LOG, E1 r4: mutation witness notes (M4 R8 lone newline, M5, H2).
- 2026-11-28, V2-LOG, E1 rev 5: percent-encoded URLs in name positions (X15, N1) pass `approve_name`. This is an edge case. The CLI d6 plan rows 57 to 60 need their example values edited before the repin.
- 2026-11-28, V2-LOG, E1 G3: the sentry checks field-list membership, not the class. A misclassified future pointer could pass.
- 2026-11-28, V2-LOG, TEST-SPEED: the baseline-ids slice (stopped-running, `ran_sha`, failing-id expiry) moved here. Findings 1 to 3 of its plan review are design input.
- 2026-11-28, V2-LOG, E1 export: the judge header ref keys use `local_form`. The CLI grammar bounds them today.
- 2026-11-28, V2-LOG, E1 export: `holds_refused` skips the placeholder at path positions only. A re-export lists the name placeholder as unstripped again.
- 2026-11-28, V2-LOG, E1 export: the text `(remote location)` also shows for refused names that are not locations (run_id, warning column).
- 2026-11-28, V2-LOG, `records/_kinds.py`: the same tuple goes to both `path_fields` and `pointer_rule`.
- 2026-11-28, V2-LOG, G7-3: the R1a/M fault fires at the ledger's pre-removal `lstat`, not inside `rmtree`. A `MemoryError` in `rmtree` is covered elsewhere.
- 2026-11-28, V2-LOG, TEST-SPEED E1 to E2: the env-change guard test fails if `DECOY_X=1` is already set. Clear it before the first lookup.
- 2026-11-28, V2-LOG, PROP-FALLBACK: name and narrow the three catch-all handlers in `_text_redact_kernel.py`.
- 2026-11-28, V2-LOG, #812: drop the empty `TYPE_CHECKING` block in `_publication_observer.py`.
- 2026-11-28, V2-LOG, check: the eight strict ids in `test_loader_outcomes_value_free` fail on Mac main (FileAccessDenied). Confirm that it is Mac-only. `import_layers` fails in the vm-run venv because importlinter is missing. Add importlinter to the node venvs.
- 2026-11-28, V2-LOG, #824: the scp-shape search is quadratic. Check that the linear test covers it. Seed a sentry for prefix removal and the keyword regex. Fold `_codeset_loader._display_path` into `scan_locator` in E-S2.
- 2026-11-28, V2-LOG, PUSH-GATE: the plan header says plugin main has no `devloop/` folder, which is stale. The AT32, AT33 and B6 narrowing of `check_base_pushes` is unverified. Rerun `mutations.sh` with the venv.
- 2026-11-28, V2-LOG, RUN-STATUS plan V2: (A) validate the goal block in `project.py` at load; (B) the I10 replay waits for S2 event mode; (C) a per-repo label for the I2 shipped-log match; (D) headless `snapshot.build` reads the questions page after the invariants; (E) count dispatch `started_at` as I12 activity.
- 2026-11-28, V2-LOG, DASH-GOAL B5: the security review flags the write token that every page carries (CSRF and DNS rebinding). The threat model is a local, single-user LAN. Later, consider a Host allowlist (the test machine address, localhost) and a per-session token.
- 2026-11-28, V2-LOG, DASH-GOAL edge cases from review (deferred under the no-edge-case rule): an unpaired surrogate in a goal title gives a 500 (fix it in the shared line normalizer). A non-UTF-8 group filename drops the goal (keep the filename bytes). `view.py` and `test_controls.py` are past 900 lines.
- 2026-11-28, V2-LOG, RUN-STATUS S1: a damaged slice file turns every check UNCHECKED. Limit that to the checks that read the damaged slice.
- 2026-11-28, V2-LOG, RUN-STATUS S1: events-unreadable stays open until a person closes it. Consider a transient form.
- 2026-11-28, V2-LOG, RUN-STATUS S1: a cache of merged PRs would cut cold-cache GraphQL calls for a long DONE history.
- 2026-11-28, V2-LOG, RUN-STATUS S1: the I7 last-run head fallback is not built. An open PR with no slice head reads unchecked.
- 2026-11-28, V2-LOG, RUN-STATUS S1: `state_cli`, `evidence`, `board.close_row_checked` and the `slices.py` overlap check still raise on a damaged slice file.
- 2026-11-28, V2-LOG, RUN-STATUS S1: the questions page read in `dash/view.py` does not catch a decode error.
- 2026-11-28, V2-LOG, UF-S2: `_with_source_hints` in `_source_types.py` repeats `_file_metadata._with_carried_entries` and uses plain `json.loads`. Fold it into the carried metadata path.
- 2026-11-28, V2-LOG, UF-S2: no flag-on and flag-off parity test exists for the newly admitted lossy types (plan U9 is not built).
- 2026-11-28, V2-LOG, UF-S2: `designates_stored_index` is a third pandas `index_columns` parser. The test helper `_pandas_written` is dead. The name `_unified_slice_resident_types.py` no longer matches its contents.
- 2026-11-28, V2-LOG, #818: on a case-insensitive volume, `remove_tree('.DECOY-ARENA')` can unlink the marker.
- 2026-11-28, V2-LOG, UF-S2: the route-parity test strips schema metadata before it compares.

Carried from the track on 2026-11-18 (the "V2-LOG" list found at the 2026-11-17 merges):

- 24f one-year bucket: the one-year datetime bucket in a plain fit snapshot (engine #632 review).
- F24 native term: a native-route term for the lifecycle estimate (engine #635 review).
- F24 L1 and L4: two review notes on the lifecycle estimate (engine #635).
- SCAN-ML C2a: a blocked run that cannot write its post-scan report keeps exit 4 and prints a warning (CLI #301).
- F22 L1 and L3: the duplicate writer-type guard, and the adopt path serializing the writer twice (engine #622).
- F16 `canonical_sha256` helper scatter: the `canonical_sha256` helper is spread over several places (engine #631 review).

Carried from the old open-questions list:

- First-user QA (2026-11-08): suggested new commands `secret generate`, `ci init`, `subset init`,
  `report summary`, `run --dry-run`, help panels, `relationships detect`.
- The SBOM lock-mode refusal prints lock package names.
- The engine `vault_key_mismatch` message still says "the config's seed does not decrypt this vault".

- 2026-11-19, DECOY-LANG foreign-key experiment (engine 0.28.0 checkout, three-row tables, one run,
  not investigated further): with a parent key masked by `faker` (`person_email`, namespace set,
  `deterministic` off) and a relationship with `orphan_policy: remap`, the orphan child key was
  remapped to the same fake value as an existing parent row, so the orphan joins to a parent it never
  had. With `deterministic: true`, or with `hash`, the orphan got a distinct value. Possible safety
  item (a wrong join reported as success); needs a repro on the pinned engine before triage.

- 2026-11-19, open question during DECOY-LANG: a fixed-width `layout` can only be written inline
  in the pipeline file; there is no way to keep it in a separate file, as `column_names_file` does
  for a headerless CSV. Idea: an engine source option `layout_file` (and the same on a fixed-width
  target), read where `column_names_file` is read. YAML and `.decoy` would both get it with no
  language change, since options pass through. The engine's fixed-width notes already name a COBOL
  copybook import as a separate later step; this is the plain-file form of the same need. Engine
  work, additive; likely Later.
- 2026-12-17, docs examples review (decoy-web #49, #50): CSV quoting as an option on input and output. A CSV target quotes every text field today (`"C001","REDACTED"`). Idea: a quoting option on `csv(...)` sources and targets (for example all, minimal, none), so a user can read and write unquoted files. The engine has an unused `convert_quoting_mode` helper (`E:src/decoy_engine/internal/fs.py`) with these names. Wanted for V1.

## Freeze candidates (decide before REL-GATE)

Triaged 2026-11-18. The freeze-list items with no row became the 0.1.0 rows FREEZE-SURFACE (health),
FREEZE-OUTPUT (run) and FAKER-MIGRATE (mask). The default-on choices (F11, F38, F08, profiling
aggregates, the sibling FK key) stay opt-in and are listed in [2.0-holding.md](2.0-holding.md). The
experimental tier is the 0.1.0 row EXPERIMENTAL-TIER (release). Nothing is left to triage here.

## Engine speed and route record (promoted, decided 2026-11-19)

The section 9 lines of `E:docs/records/2026-11-19-engine-speed-and-route-completeness.md` (engine
#715). The recommended answers were taken on 2026-11-19, so each line is placed. Nothing is left
to triage here.

- NONFK-OOM (M1): promoted (decided 2026-11-19). 0.1.0 row NONFK-OOM, [run](groups/run.md).
- NATIVE-MISSING-WARN (M3): promoted (decided 2026-11-19). 0.1.0 row NATIVE-MISSING-WARN, [run](groups/run.md).
- GEN-WINDOWED-BATCH (F1): promoted (decided 2026-11-19). 0.1.0 row GEN-WINDOWED-BATCH, [generate](groups/generate.md).
- ENGINE-THREADS-DEFAULT (F3): promoted (decided 2026-11-19). 0.1.0 row ENGINE-THREADS-DEFAULT, [run](groups/run.md).
- FAKER-NATIVE-WIDEN (C1): promoted (decided 2026-11-19). 0.1.0 row, made firm V1 on 2026-11-22, [mask](groups/mask.md).
- GEN-VECTOR-STREAMS (C2): promoted (decided 2026-11-19). Later row, a fix release, [generate](groups/generate.md).
- TEXT-REDACT-RUST-SPLICE (C3), FPE-CHECKSUM-NATIVE (C5): promoted (decided 2026-11-19). Later rows, a fix release, [mask](groups/mask.md).
- LARGE-STRING-CAST and UF-DOMAIN (C4): promoted (decided 2026-11-19). 0.1.0 row, V1 if a slot is free, else a fix release, [mask](groups/mask.md).
- RUN-STREAM M1 scope: promoted (decided 2026-11-19). Added to row 63a, [run](groups/run.md).
- DOC-DRIFT-ROUTES: promoted (decided 2026-11-19). 0.1.0 row DOC-DRIFT-ROUTES, [run](groups/run.md).

## Open questions

Carried whole from the old section 5.6.

- First-user QA (2026-11-08, [report](../records/2026-11-08-cli-qa-first-user.md)), answered
  the same day with the recommended options: scan values redacted by default (row 24c); gate catches
  run-time config errors with exit 1 (row 24b); `shuffle` must be deterministic (row 24d); QA bugs are
  V1 (row 24e). The QA wizard asks (data-aware presets, multi-table, color, `--no-input`) go to
  INIT-WIZARD (row 32b). Suggested new commands (`secret generate`, `ci init`, `subset init`,
  `report summary`, `run --dry-run`, help panels, `relationships detect`) are V1-nice-to-have,
  triaged after the critical path; FK detection across files is SCAN-MULTI. The uncovered-column
  finding is CONFIG-EXPLICIT E2 (row 22, rule decided 2026-11-05).

- The other open H-1 questions (Q3 answered: after CLI V1).
- Phase 1 tracks questions still open from `PHASE1-TRACKS.md`: Q9 (fate of `feat/f25-protected-scratch`;
  recommendation: keep it as the F25 build base) and Q11 (F36-P timing; recommendation: with the
  platform, after CLI V1). Q5 answered 2026-11-08: F35 E1a before F32 E1b.
- Still open from earlier: the SBOM lock-mode refusal that prints lock package names; the engine
  `vault_key_mismatch` message still says "the config's seed does not decrypt this vault"
  (`vault.py:520-524`).
- 2026-11-25, V2-LOG, CLI-SPLIT S1: `cli/report/_compare.py` builds its warning set-diff key with a local `json.dumps(sort_keys=True)`; fold it into the one canonical-bytes helper once that helper sits outside `distribution/signing.py`, which the CLI report package should not import. Its baseline reason still says "when report.py is next split": a moved entry must equal its base entry, so reword it in a follow-up after #411 merges.

## Notes kept from closed plans

- 2026-11-28, V2-LOG, TEST-SPEED E1 to E2 (built: `CellMemo` in test_auto_chunk_output_delta.py): the memo drops the accidental "run every cell twice" on the companion-present job (decided 2026-11-28); repeat-run determinism stays with the nightly `determinism` job. Not done: matrix cuts E3 to E8 of the test-reduction report (each needs a mutation check on the kept cells and a maintainer decision), a shared test-memo helper with a key sentry if a second user appears, and building the proof manifest once per CI run as an artifact for the sentry lane and the proof page.

- 2026-11-13, V2-LOG, GEN-REL: the validate-time rules for `anchor_via` and per-parent aggregates run only in the `PipelineConfig` validator. A raw config dict sent to `compile_plan` skips them. A repeated parent key then fails at run time with `runtime.parent_lookup_key_not_unique`, and a self-reference lookup fails as `runtime.windowed_date_anchor_invalid`, which names the symptom and not the cause. [bucket: 1.x patch]

- 2026-11-13, V2-LOG, GEN-REL: the per-parent aggregate matches parent keys by raw pandas equality, not `config.value_key`. This is safe while validation limits the key to a non-null `sequence`. If parent keys widen, `True` and `1` would share a group and a list key would crash `groupby`. A raw config that skips `PipelineConfig` validation also reaches the text join for a `sequence` child (`ArrowTypeError` for `sum`, `TypeError` for `mean`). [bucket: 1.x patch]
