# Performance

Status: current

Part of the corrective backlog: [index](../corrective-backlog.md). Item format and how to add an item are in the index.

Themes (added 2026-12-11; the counts come from keyword matching, so read them as rough):

1. Bench and release-check tooling: about 10 items, imp M, size S. Fix before the one benchmark sweep at the end of Section 1, so the sweep numbers are trusted.
2. Single notes: about 3 items, imp L, size S each. Notes that fit no theme. Fix each one when its file is next touched, or close it as a record.

- [200M scale run, 2026-12-11] pre-release 200M-row scale and stress run (test activity). (source: platform repo docs/backlog/v2-candidate-plan.md)
- [NO-ROW, 2026-11-25] engine _sequential.py: per-table df/out locals stay referenced while the next table's source_loader runs (same on main). Add del df, out after eviction. Tier: 1.x memory hygiene.
- [NO-ROW, 2026-11-27] test speed: tests/native/test_c8_iii_b_numeric_refs.py::test_generated_partitions_equal_the_whole_frame spends ~5 s per Hypothesis example on 8-40 row frames, almost all fixed run_pipeline cost (data generation is 1-6 ms; each example writes parquet and runs the pipeline twice). 40 examples = 220-340 s. Profile one example to find the fixed cost (plan compile, native load, parquet write, pool start-up) and cut it at the source; the same cost likely slows every small-frame pipeline test. Tier: 1.x efficiency.
- [PERF S1a, 2026-11-29] unreadable-record error keeps cause chain; JSON true accepted as schema version 1; fixture_bytes estimate per host; DESIGN: pins+writer options from one settings def, reuse sha256_file, shared conftest path setup.
- [PERF-GUIDE S3, 2026-12-05] class-failure codes listed once in _limits.CLASS_FAILURE_CODES but producers keep their own literals; _write staging helper duplicates packaging_tools/sign_release.py; route_reason not checked against engine reason codes; test_publish.py 862 lines (split above 800); no direct test for "repeatability not shown" on unmeasured cells.
- [PERF-GUIDE S3, 2026-12-02] PERFGUIDE-S3B-LOWS: delivered-file path resolution is written twice (scripts/bench/_attempt.py:146 and _guard.py:78); parallel reservoir sampling can vary between runs.
- [PERF-GUIDE S3, 2026-12-05] publisher accepts hand-edited or copied attempt records that the harness never writes: (1) a warmup with state ok but a failed required check; (2) a timed run whose facts.config_sha256 differs from the other five; (3) a SUBSET-MASK run whose facts.subset_digest differs from the manifest reference while checks.subset_rows is true. Not V1: accidental-only threat model, the writer refuses each of these before recording. Also: _publish_checks.py copies the IdentityCheck alias from _attempt.py (reuse it).
- [PERF-GUIDE S3a-2, 2026-12-02] Release disk check covers only the output on the temp dir; install copy and first fixture write can still refuse after started.json and spend the cell. Move the check to just before run_attempt, probing workdir.
- [PERF-GUIDE S3a-2, 2026-12-02] Frozen pipeline templates (scripts/bench/scenarios.py) still spell customers/orders.parquet; add a guard test that @SRC@ names equal fixtures.PARQUET_FILES.
- [PERF-GUIDE S3a-2, 2026-12-02] packaging_tools/candidate.py check_candidate is not type-strict ("schema": true accepted as 1).
- [PERF-GUIDE S3a-2, 2026-12-02] _release._attempt_in_install: untyped args/expected; comment at :192 reads cut off.
- [PERF-GUIDE S3c, 2026-12-05] the subset parent digest hashes count, min, max, sum and sum of squares, so a deliberately built different parent set with the same five numbers passes (e.g. {1,5,6} vs {2,3,7}). Accidental wrong output is still caught: the five-number match by chance is negligible and the two EXCEPT ALL child checks are exact. V2: hash the sorted id list (DuckDB `sha256(string_agg(... ORDER BY id))`) in both `scenarios.subset_digest` and `_subset_sql.parent_digest`. Also: the new test helper does not escape apostrophes in tmp paths.
- [NO-ROW, 2026-11-15] engine scripts/fk_memory_probe.py:250 `_peak_rss_mb` divides ru_maxrss by 1024 (KB on Linux, bytes on macOS); test_fk_scale_infra fails on the Mac. [bucket: 1.x patch]
