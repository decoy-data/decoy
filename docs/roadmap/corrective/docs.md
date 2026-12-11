# Docs and wording

Status: current

Part of the corrective backlog: [index](../corrective-backlog.md). Item format and how to add an item are in the index.

Themes (added 2026-12-11; the counts come from keyword matching, so read them as rough):

1. Contract, strategy and reference pages behind the code: about 17 items, imp H, size M. Generate the capability and strategy tables from the operator registry and the reason registry, so they cannot fall behind. This is the same source the proof page and the docs lane use. Fix the contract page by hand.
2. Roadmap and shipped-log rows: about 10 items, imp L, size S. Batch into the next roadmap pull request.
3. Changelog lines: about 5 items, imp L, size S. Fix in the next release notes pass.
4. Stale comments and docstrings: about 17 items, imp L, size S. Fix on touch.
5. Single notes: about 5 items, imp L, size S each. Notes that fit no theme. Fix each one when its file is next touched, or close it as a record.

- [#458, 2026-11-10] stale _CATEGORICAL_DISTINCT_CAP refs (docs/distribution-integrity/extending.md:134, snapshot-and-fidelity.md:77, tests/integration/test_scan_distribution_and_trail.py:111); _sample.py:406 duplicates format_numeric integer branch; two finite-cell helpers; CLI fit.py:12-15 docstring outdated at next pin bump; int64/uint64 top-of-range draws overflow (pre-existing); legacy distribution strategy histogram-only; committed old-format snapshot fixture. [bucket: 1.x patch]
- [#569, 2026-11-13] compatibility-contract.md:859 should say missing = absent, non-string, or blank. [bucket: 1.x patch]
- [24zc C1, 2026-12-09] pyproject comment still says all 70 pins unchanged; CHANGELOG omits the advisory IDs.
- [24zk, 2026-12-06] E-S2a2: historical docs and comments still mention the removed shims; the DP import test docstring still says the alias resolves (#993 exact-head corrective backlog)
- [24zt F16-PROHIBIT-DOC, 2026-12-11] document that policy prohibitions see only declared mask columns. Doc fix. (source: CLI groups/mask.md#24zt)
- [Agent-guide docs, 2026-11-03] scripts/gcp-bench/lib.sh:407 and ENGINE-BENCH.md:65 write run data into docs/product/release-1-validation-runs/ (old runs archived); move bench output out of docs/. [bucket: 1.x patch]
- [B-6 core, 2026-11-02] `run_pipeline` docstring does not state the sink+writer refusal (contract doc and CHANGELOG do) [bucket: 1.x patch]
- [BUCKET-TOPCODE-NATIVE A1, 2026-11-29] S1b must point the bucketize and top_code registry rows at `NUMERIC_BUCKET_SOURCE_TYPES`, not list the types again. Stale Shape 1 docstring in `metadata_shape_admits`; registry comment "signed ints to int64" reads like a cast.
- [BV-E1, 2026-12-11] compatibility-contract and changelog say an explicit `behavior_version: "1.0"` equals no key "to every hash and artifact". Only the three hashes routed through `without_default` honor that. Root fix: apply `without_default` once in the GlobalSettings serializer, or narrow the doc sentence.
- [CLI #233, 2026-11-13] docs/ROADMAP.md text near the release section still calls 0.23.0 a future release (2026-11-13). [bucket: 1.x patch]
- [CLI ROADMAP, 2026-11-10] row 24i says identical columns "share no rows" (chance collisions allowed); track status line still dated 11-06; RECENTLY-SHIPPED overstates changelog-fragment policy (src/ changes, commit-type exemptions). (likely fixed) [bucket: 1.x patch]
- [CLI-CLOUD EC1 #542, 2026-11-12] the engine has no retry loop for `TransientError`; the `sdk.py` docstring says callers retry and none does. Later: one engine retry choke point with a bounded policy, then make every S3 client single-request. Also: the `TransientError` docstring should say who retries. [bucket: 1.x minor]
- [CLI-CLOUD EC1 #542, 2026-11-12] stale retry wording left in the changelog fragment, one test name, the `connectors/s3.py` header, the `sdk.py` docstring and plan lines 480 and 1297. [bucket: 1.x patch]
- [CRYPTO-INVENTORY, 2026-12-11] crypto inventory page (docs) and the two-minor support window (policy) are not written. (source: CLI releases-1x/section-2.md#1.2, #1.3)
- [DATE-SHIFT-TYPED, 2026-11-29] docs 11-29: mask.md DATE-SHIFT-TYPED row: "any" out-of-boundary read should be "any new" (baseline is shrink-only). RECENTLY-SHIPPED #803: "no behavior change" too broad (configured values left errors; repeated column routing fixed).
- [F29, 2026-11-02] stale baselines (platform now ce70f962, repin met; v2_orchestrator anchors +13; test_v2_runner.py:2301 now :2317); 1.6 item 9 should say it extends P-T10 exact key set (F31 edits P-T10); item 9 fallback-prose replacement changes strings pinned by test_p6_failure_trace_baseline.py:161 and P-T6/P-T7, name F31 owner; C0 should list _key_setup_error (v2_orchestrator:253); E7 consumers: APPROVED_ERROR_MESSAGES now includes keyed_strategy_requires_secret and weak_mask_secret. [bucket: 1.x patch]
- [Docs, 2026-11-03] Archive dated product reports and run-data files out of `docs/product/`. [bucket: 1.x patch]
- [DuckDB 2.0+Polars 2.0 released, 2026-10-24] DuckDB cap: CLI docs/plans/2026-10-24-cli-duckdb-in-source.md records the old range (historic record, leave).
- [ENGINE-README-API-TABLE, 2026-12-05] validate_config is described as 'Return a ValidationResult without raising' but returns None and raises ConfigError/PipelineValidationError. Also README calls root __all__ the full public surface though the table names home modules. Fix in the next engine docs PR after the 24zj stack merges (24ZJ-STACK).
- [F22 b1, 2026-11-16] Ambient policy `_open_dir` / `_probe_dir` raw OSErrors may carry the path (fileaccess/_local.py ~242, ~531), against docs/publication.md "no path". Not reaching vault errors (fixed text). Verify and route through `_call`.
- [F22, 2026-11-11] headline retry wording vs G3/L1u; stale residues (eight vs nine slices, c2 vs w1 Windows refusal, Darwin binding/exclusive-rename mentions). Wording only. [bucket: 1.x patch]
- [F30 E1, 2026-11-03] Process: "Registry stays 1.3.0" wording in the contract row goes stale after #338 (1.4.0); fix at ER. E1 and E0a both append after the same line in `tests/sentry/test_public_import_boundary.py`: textual conflict, keep both lines; the second to merge needs a merge-main commit. [bucket: 1.x patch]
- [F34, 2026-11-02] reader exception table: Parquet invalid UTF-8 surfaces in engine decode; time64>=24h and CSV BOM unspecified; date32/time32 cast wording; L3 float32 repr/exponent wording; L5 100k-row default makes most jobs INCOMPLETE and max_rows over HTTP unspecified; M3 whitespace/NFC order not frozen; prereq P1-P4 vs slice P1-P3 labels; L4 digest-to-decode TOCTOU. [bucket: 1.x patch]
- [FAKER-MIGRATE, 2026-12-02] en_US summary lines in changelog.d/faker-migrate.md and compat contract skip the equal-bounds date_time_between change (detailed list has it); UUID note wording implies consecutive calls repeat.
- [INTL-IDS, 2026-12-04] INTL-IDS.3 still named as 1.0 in mask.md INTL-IDS row, releases-1x.md, decisions.md:64; ROADMAP index still lists FAKER-DEFAULT-POOL though CLOSED (docs batch 2026-12-06, next roadmap PR) (likely fixed)
- [KEY-ONE, 2026-12-09] KEY-ONE row still says NOT STARTED / plan not written; NATIVE-THREADS-DEFAULT row still lists S2e as left. Refresh at the next roadmap PR.
- [KEY-ONE, 2026-12-09] qualify the C2b hash-parity wording for subset pipelines (compile hashes after the subset split, run --result before). Wording only.
- [L-1, 2026-12-11] leftover Mac and recovery wording in sandbox/__init__.py, token.py:86, io.py:179 and the QA-BETA plan (EVENTS list, F10, AT-17, lines 101/304/484/527).
- [L2, 2026-12-04] stale comment at `_execute.py:534-536` ("BEFORE the first write") on a sink run.
- [LIB #210+#214, 2026-11-13] 8 + 10 corrective backlog items in the fix-list comments on CLI #210 and #214. [bucket: check: fact needed: 18 items sit in PR comments not in this file]
- [NO-ROW, 2026-11-05] docs/reference files.md, pipelines.md, the legacy run-command page and auth.md lack Status: current headers (draft or none); the TT-T3 reference check therefore skips only `draft reference` pages. Set the headers, then tighten the check to Status: current. [bucket: 1.x patch]
- [NO-ROW, 2026-11-04] Full record: decoy-engine `docs/records/2026-11-04-rust-companion-design-audit.md` (merged to engine main). Read-only audit of `decoy-engine-native/src/`. All 18 items fail closed and change no masked value, so all are V2. The repeated-boilerplate group has 7 entries across 5 files, so it is a candidate for one construction: a single kernel-entry scaffold plus a single coded error type (Rust audit items 3, 5, 6).
- [NO-ROW, 2026-11-12] `scripts/dev/registry_renumber.py` write mode does not rewrite `changelog.d/*.md`. [bucket: 1.x patch]
- [NTD S2d, 2026-12-08] `docs/compatibility-contract.md:1161` still gives the old HMAC formula for the two positional faker sites; S2d moved them to the positional PRF (the changelog declares the switch).
- [NTD S2d, 2026-12-08] `docs/native/draw-site-inventory.md`: the HMAC family section heading still says 20 (summary is correct at 18 + 2 AES); the faker entry uses `i` for both pool index and row ordinal, which misreads under a `when:` gate.
- [PASSWORD-RESET, 2026-11-05] invite tokens stored in plaintext and matched by equality (hash them like reset tokens); docs/reference/auth.md claims the reset request is rate-limited per email but no limiter exists; response timing differs for known vs unknown emails (token insert, audit row, SMTP attempt). [bucket: 1.x patch]
- [PLATFORM-X0A-CI, 2026-11-05] stale "Mac" comments now that the platform gate runs on Linux (gate-selfhosted.yml:47, test_selfhosted_workflows.py:83, test_bash32_compat.py:1, gates.sh:142); the workflow sentry checks the owner/actor substrings but not `!github.event.repository.fork` or the login value. [bucket: 1.x patch]
- [POSTSCAN PS-11, 2026-11-14] Stale `tee_loader` name at _post_scan.py:402 and CODEMAP.md:99; _post_scan.py:39 imports out_of_core._stage (private). (likely fixed) [bucket: 1.x patch]
- [QA-1X-STRUCTURE-S9, 2026-12-11] roadmap gaps: index count mismatch, eleven rows with no release, seven generate speed rows missing from groups/generate.md at the time.
- [QA-MASK, 2026-12-09] RECENTLY-SHIPPED QA-MASK-2 line says the street address "keeps its span"; #1026 keeps only the uncovered tail. Reword next roadmap PR.
- [R-b, 2026-11-02] facts doc typos and platform-main inconsistency; CHANGELOG:74 dead plan link; quarantine.py:342 Returns text stale; publish_staged_jsonl arg-type changes not in facts; cut script does not refetch main after checks; failed push leaves local tag. [bucket: 1.x patch]
- [RESULT E-OOM #544, 2026-11-12] `docs/strategies.md` capacity table omits `process_out_of_memory` (the set holds eight codes); the plan Placement table omits the E-OOM test and fragment; no test cell for a `MemoryError` subclass (PyArrow, NumPy). [bucket: 1.x patch]
- [RG-L, 2026-11-15] CLI README.md:201 still says "`decoy-engine` (PyPI)" (rows 90/92 wording). (likely fixed) [bucket: 1.x patch]
- [Rust audit 15, 2026-11-04] 88 plan/task-ID references in comments; stale "execution stays sequential" (`arrow_ffi.rs:270`, `threads.rs:9`) [bucket: 1.x patch]
- [SAMPLE SE1, 2026-11-12] `select_subset` on main reads each table's edge columns twice. The AST guard that keeps the reach walk in one place would pass a stale import plus a hand-written `for` traversal. [bucket: 1.x patch]
- [PRODUCT-RENAME plan, undated] Q6 wording, line citations, per-slice acceptance ledger wording, measured-diff gate Why V2: Plan hygiene. [bucket: 1.x patch]
- [User-role, 2026-11-03] `_enforce_advanced_expression_gate` docstring typo ("the the") in api/pipelines/router.py:361-363. [bucket: 1.x patch]
- [NO-ROW, 2026-11-15] docstring "never blocks or slows a run" should say "waits at most 1.5 s". [bucket: 1.x patch]
- [NO-ROW, 2026-11-03] label set built from two name sources (`_exception.py` vs `_progress_events.py`); labels vary by interpreter (`ExceptionGroup` on 3.11+); count values unbounded; docstring lacks the exact-type-table citation; `to_dict` calls `require_known` twice; `validation/post/_runner.py:121` and `quality/_attacks.py:108` still emit `type(exc).__name__` (route through `safe_error_type` in a later F31 slice). [bucket: 1.x patch]
- [NO-ROW, 2026-11-03] stale "after B-6 takes 1.3.0" wording in docs/reasons.md:21 and CHANGELOG.md:20 (1.3.0 went to F34); `_quarantine_local.py` header KeyError on a tampered token header and orphaned `.partial` files after SIGKILL; unified-slice metrics may describe pre-drop rows after a format-stage quarantine; DuckDB `USE_TMP_FILE false` verified only on 1.5.4 while pyproject allows >=0.10.0; em-dashes in the F06 plan doc. [bucket: 1.x patch]
- [NO-ROW, 2026-11-03] `docs/reference/capabilities.md` and `docs/reference/strategies.md` lack `default_by`; add in the merge docs pass. ROADMAP "finish geo_generalize UI" needs a shipped-log update. [bucket: 1.x patch]
- [NO-ROW, 2026-11-03] commit 8074b489 body and the record's CHANGELOG `Changed` line say only engine families gained labels; about 50 more builtins and the non-family `errors` classes are named too, and no test pins that widening. Correct the CHANGELOG text at ER and add cells (FileNotFoundError, ConnectorError). [bucket: 1.x patch]
- [VKF, 2026-11-02] stale seed wording: `vault.py:565`, `tests/unit/plan/test_job_seed_for_config.py:1` [bucket: 1.x patch]
- [WHEN-READS-SOURCE S2b, 2026-11-22] Plan: engine `docs/plans/2026-11-22-when-reads-source.md`. S2b never had its own plan section.
