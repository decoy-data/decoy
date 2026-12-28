"""PRE-SCAN-RUN C1: the run-start pre-scan on `decoy run` (acceptance rows C1-T1 to C1-T19).

Each test names its row. A source file holds email and ssn cells the regex detector flags;
`redact` covers a column and `passthrough` leaves it, so a pipeline picks what it leaves
unmasked. Every `detectors` list holds `regex`.
"""

from __future__ import annotations

import contextlib
import json
import re
from pathlib import Path
from unittest import mock

import pytest
import yaml
from typer.testing import CliRunner

from decoy.__main__ import app
from tests.e2e.integrity._fixtures import blocked_error
from tests.e2e.pre_scan_run._fixtures import CANARY, config, write_pipeline, write_sources
from tests.keyed_secret import TEST_MASK_SECRET, TEST_MASK_SECRET_ENV

runner = CliRunner()
SCAN = "decoy.cli.io.scan_prepared_sources"
DESCRIBE = "decoy.cli.scanning.scan_descriptors"
ENGINE_SCAN = "decoy_engine.scan_sources"
PROFILER = "decoy_engine.profiling.scan_set._read_and_profile"
WARN_LINE = "pre-scan: customers.email looks like PII (regex) and is not masked"
SSN_LINE = "pre-scan: customers.ssn looks like PII (regex) and is not masked"
FAIL = {"detectors": ["regex"], "on_findings": "fail"}


@pytest.fixture(autouse=True)
def _env(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    monkeypatch.setenv(TEST_MASK_SECRET_ENV, TEST_MASK_SECRET)
    monkeypatch.delenv("DECOY_LIBRARY", raising=False)


def _run(cfg: Path, *args: str):
    return runner.invoke(app, ["run", str(cfg), "--json", *args])


def _doc(result) -> dict:
    return json.loads(result.stdout.strip().splitlines()[-1])


def _checks(doc: dict) -> list[dict]:
    return doc["result"]["checks"]


def _lines(text: str, needle: str) -> int:
    return sum(needle in " ".join(line.split()) for line in text.splitlines())


# C1-T1: B1, nothing declared means no scan and no pre_scan member or check.
def test_t1_absent_block_never_scans(tmp_path: Path) -> None:
    cfg = write_pipeline(tmp_path, email="passthrough")
    with mock.patch(SCAN) as scan, mock.patch(DESCRIBE) as describe:
        result = _run(cfg)
    assert result.exit_code == 0, result.output
    assert scan.call_count == 0 and describe.call_count == 0
    doc = _doc(result)
    assert "pre_scan" not in doc and _checks(doc) == []


def test_t1_post_scan_only_block_keeps_its_result_without_a_check(tmp_path: Path) -> None:
    cfg = write_pipeline(tmp_path, post_scan={"integrity": True})
    out = tmp_path / "result.json"
    with mock.patch("decoy_engine.run_pipeline", side_effect=blocked_error()):
        result = _run(cfg, "--result", str(out))
    assert result.exit_code == 4, result.output
    doc = json.loads(out.read_text(encoding="utf-8"))
    assert doc["checks"] == [] and doc["exit_code"] == 4


# C1-T2: B2 and B3, a clean scan passes.
def test_t2_all_flagged_columns_masked_passes(tmp_path: Path) -> None:
    cfg = write_pipeline(tmp_path, pre_scan={"detectors": ["regex"]})
    result = _run(cfg)
    assert result.exit_code == 0, result.output
    (check,) = _checks(_doc(result))
    assert check["id"] == "pre_scan" and check["status"] == "passed"
    assert check["blocking"] is False and check["codes"] == []


# C1-T3: the one scan call, with the head sample and no relationship pass.
def test_t3_scan_call_is_head_sample_without_integrity(tmp_path: Path) -> None:
    import decoy_engine

    cfg = write_pipeline(tmp_path, pre_scan={})
    real = decoy_engine.scan_sources
    import decoy.cli.scanning as _engine_call

    with mock.patch.object(
        _engine_call, "scan_descriptors", wraps=_engine_call.scan_descriptors
    ) as describe:
        with mock.patch(ENGINE_SCAN, wraps=real) as engine:
            result = _run(cfg)
    assert result.exit_code == 0, result.output
    assert describe.call_count == 1
    kwargs = describe.call_args.kwargs
    assert kwargs["rows"] == 10_000 and kwargs["strategy"] == "head"
    assert kwargs["integrity"] is False
    assert engine.call_args.kwargs["integrity"] is False
    assert engine.call_args.kwargs["sample_rows"] == 10_000
    assert engine.call_args.kwargs["count_rows"] is False


# C1-T4: B4, uncovered under warn.
def test_t4_uncovered_column_warns_and_writes(tmp_path: Path) -> None:
    cfg = write_pipeline(tmp_path, pre_scan={"detectors": ["regex"]}, email="passthrough")
    result = runner.invoke(app, ["run", str(cfg)])
    assert result.exit_code == 0, result.output
    assert _lines(result.output, WARN_LINE) == 1
    assert (tmp_path / "masked" / "c.csv").exists()
    again = _run(cfg)
    (check,) = _checks(_doc(again))
    assert check["status"] == "warned" and check["codes"] == ["uncovered_pii"]


# C1-T5: B5, uncovered under fail stops before the load and any write. KEY-ONE C3 admits the key
# first, so each of the two runs admits once.
def test_t5_fail_stops_before_load_and_write(tmp_path: Path) -> None:
    cfg = write_pipeline(tmp_path, pre_scan=FAIL, email="passthrough", ssn="passthrough")
    with (
        mock.patch("decoy.cli.run._prepare._load_sources_from_config") as load,
        mock.patch("decoy._mask_secret.admitted_key_provider") as admitted,
    ):
        human = runner.invoke(app, ["run", str(cfg)])
        asjson = _run(cfg)
    assert load.call_count == 0
    assert admitted.call_count == 2
    assert human.exit_code == 4, human.output
    assert _lines(human.output, WARN_LINE) == 1 and _lines(human.output, SSN_LINE) == 1
    assert not (tmp_path / "masked").exists()
    assert asjson.exit_code == 4
    doc = _doc(asjson)
    assert doc["status"] == "error" and doc["code"] == "uncovered_pii_blocked"
    assert doc["pre_scan"] == {
        "status": "failed",
        "detectors": ["regex"],
        "tables_scanned": ["customers", "orders"],
        "findings": [
            {"table": "customers", "column": "email", "sources": ["regex"], "partial": False},
            {"table": "customers", "column": "ssn", "sources": ["regex"], "partial": False},
        ],
    }
    check = _checks(doc)[0]
    assert check["id"] == "pre_scan" and check["blocking"] is True and check["status"] == "failed"
    assert doc["result"]["status"] == "findings" and doc["result"]["exit_code"] == 4


# C1-T6: B7, the gate keeps an unreadable source; a scan parser failure is exit 3 with fixed text.
def test_t6_unreadable_source_keeps_the_gate_diagnostic(tmp_path: Path) -> None:
    cfg = write_pipeline(tmp_path, pre_scan={})
    (tmp_path / "customers.csv").unlink()
    with mock.patch(SCAN) as scan:
        result = _run(cfg)
    assert result.exit_code == 1, result.output
    assert scan.call_count == 0


def test_t6_scan_failure_is_profile_failed_with_fixed_text(tmp_path: Path) -> None:
    cfg = write_pipeline(tmp_path, pre_scan={}, canary=True)
    with mock.patch(ENGINE_SCAN, side_effect=ValueError(CANARY)) as engine:
        result = _run(cfg)
    assert engine.call_count == 1
    assert result.exit_code == 3, result.output
    doc = _doc(result)
    assert doc["error"] == "profile_failed: The Pre-scan profile did not complete."
    assert doc["result"]["failure"]["reason"]["namespace"] == "pre_scan"
    assert doc["result"]["failure"]["reason"]["code"] == "profile_failed"
    assert CANARY not in result.output


def test_t6_core_error_has_no_cause_or_context(tmp_path: Path) -> None:
    from decoy_engine.profiling import PreScanFailedError

    from decoy.cli.gate import check_static_before_acquire
    from decoy.cli.run import check_pre_scan

    cfg = write_pipeline(tmp_path, pre_scan={}, canary=True)
    validated = check_static_before_acquire(yaml.safe_load(cfg.read_text()), cfg)
    with mock.patch(ENGINE_SCAN, side_effect=ValueError(CANARY)):
        with pytest.raises(PreScanFailedError) as raised:
            check_pre_scan(validated, tmp_path)
    assert str(raised.value) == "the pre-scan did not complete"
    assert raised.value.__cause__ is None and raised.value.__context__ is None


# C1-T7: no cell text reaches any surface.
@pytest.mark.parametrize("mode", ["warn", "fail", "error"])
def test_t7_canary_never_shown(tmp_path: Path, mode: str) -> None:
    pre = FAIL if mode == "fail" else {"detectors": ["regex"]}
    cfg = write_pipeline(tmp_path, pre_scan=pre, email="passthrough", canary=True)
    out = tmp_path / "result.json"
    patch = (
        mock.patch(ENGINE_SCAN, side_effect=ValueError(CANARY))
        if mode == "error"
        else contextlib.nullcontext()
    )
    with patch:
        human = runner.invoke(app, ["run", str(cfg), "--result", str(out)])
        asjson = _run(cfg)
    written = out.read_text(encoding="utf-8") if out.exists() else ""
    for text in (human.output, asjson.output, written):
        assert CANARY.lower() not in text.lower()


# C1-T8: routes.
def test_t8_chunked_scans(tmp_path: Path) -> None:
    cfg = write_pipeline(tmp_path, pre_scan={"detectors": ["regex"]}, email="passthrough")
    result = runner.invoke(app, ["run", str(cfg), "--chunked"])
    assert result.exit_code == 0, result.output
    assert _lines(result.output, WARN_LINE) == 1


def test_t8_preview_does_not_scan(tmp_path: Path) -> None:
    cfg = tmp_path / "gen.yaml"
    cfg.write_text(
        yaml.safe_dump(
            {
                "version": 2,
                "global_settings": {"seed": 1},
                "pre_scan": {},
                "tables": [
                    {
                        "name": "t",
                        "row_count": 20,
                        "generate_columns": [{"name": "n", "type": "sequence", "start": 1}],
                    }
                ],
                "targets": {
                    "t": {"type": "file", "format": "csv", "path": str(tmp_path / "t.csv")}
                },
            }
        ),
        encoding="utf-8",
    )
    with mock.patch(SCAN) as scan:
        result = runner.invoke(app, ["run", str(cfg), "--rows", "3"])
    assert result.exit_code == 0, result.output
    assert scan.call_count == 0


@pytest.mark.parametrize("flag", ["--no-library", "--no-subset"])
def test_t8_flags_still_scan(tmp_path: Path, flag: str) -> None:
    cfg = write_pipeline(tmp_path, pre_scan={"detectors": ["regex"]}, email="passthrough")
    result = runner.invoke(app, ["run", str(cfg), flag])
    assert result.exit_code == 0, result.output
    assert _lines(result.output, WARN_LINE) == 1


def test_t8_duckdb_source_scans_the_staged_parquet(tmp_path: Path) -> None:
    duckdb = pytest.importorskip("duckdb")
    import pandas as pd

    write_sources(tmp_path)
    db = tmp_path / "in.duckdb"
    con = duckdb.connect(str(db))
    con.register("df", pd.read_csv(tmp_path / "customers.csv"))
    con.execute('CREATE TABLE "customers" AS SELECT * FROM df')
    con.close()
    raw = config(tmp_path, pre_scan={"detectors": ["regex"]}, email="passthrough")
    raw["tables"] = raw["tables"][:1]
    raw["sources"] = {}
    raw["targets"] = {"customers": raw["targets"]["customers"]}
    cfg = tmp_path / "duck.yaml"
    cfg.write_text(yaml.safe_dump(raw), encoding="utf-8")
    result = runner.invoke(app, ["run", str(cfg), "--duckdb-source", f"customers={db}"])
    assert result.exit_code == 0, result.output
    assert _lines(result.output, WARN_LINE) == 1


# C1-T9: B10, the .decoy form gives the same verdict.
def test_t9_decoy_form_matches_yaml(tmp_path: Path) -> None:
    write_sources(tmp_path)
    prog = tmp_path / "pipeline.decoy"
    prog.write_text(
        "decoy 1\n\npipeline {\n  seed 7\n  scan before(regex, on_findings: fail)\n\n"
        '  mask customers from csv("customers.csv", header: true) to csv("masked/c.csv") {\n'
        "    id : passthrough\n    email : passthrough\n    ssn : redact\n  }\n}\n",
        encoding="utf-8",
    )
    ref = write_pipeline(tmp_path, pre_scan=FAIL, email="passthrough")
    ref_doc = _doc(_run(ref))
    from_decoy = _run(prog)
    assert from_decoy.exit_code == 4, from_decoy.output
    doc = _doc(from_decoy)
    assert doc["pre_scan"]["status"] == "failed"
    assert [f["column"] for f in doc["pre_scan"]["findings"]] == ["email"]
    assert doc["pre_scan"]["findings"] == ref_doc["pre_scan"]["findings"]


# C1-T10: B11, a warned pre-scan and a blocking post-scan.
def test_t10_warned_pre_scan_then_blocking_post_scan(tmp_path: Path) -> None:
    cfg = write_pipeline(
        tmp_path,
        pre_scan={"detectors": ["regex"]},
        email="passthrough",
        post_scan={"integrity": True},
    )
    error = blocked_error()
    out = tmp_path / "result.json"
    with mock.patch("decoy_engine.run_pipeline", side_effect=error):
        result = _run(cfg, "--result", str(out))
    assert result.exit_code == 4, result.output
    doc = json.loads(out.read_text(encoding="utf-8"))
    assert [c["id"] for c in doc["checks"]] == ["pre_scan", "post_scan_integrity"]
    first, second = doc["checks"]
    assert first["status"] == "warned" and first["blocking"] is False
    assert second["status"] == "failed" and second["blocking"] is True
    report = error.report
    assert second["counts"] == {
        "pass": report["pass_count"],
        "warning": report["warning_count"],
        "fail": report["fail_count"],
        "error": report["error_count"],
    }


# C1-T11: LIB L3a, the stored record carries the check.
def test_t11_stored_record_holds_the_check(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from decoy.cli.io import DECOY_DIR
    from decoy.cli.library import open_library

    root = tmp_path / "proj"
    root.mkdir()
    (root / ".git").mkdir()
    (root / "decoy.yaml").write_text("kind: decoy-project/v1\n", encoding="utf-8")
    cfg = write_pipeline(root, pre_scan={"detectors": ["regex"]}, email="passthrough")
    monkeypatch.chdir(root)
    result = _run(cfg)
    assert result.exit_code == 0, result.output
    (row,) = open_library(root / DECOY_DIR).rows(kind="run-result")
    stored = open_library(root / DECOY_DIR).get(row.id).raw["payload"]
    assert [c["id"] for c in stored["checks"]] == ["pre_scan"]
    assert stored["checks"][0]["status"] == "warned"


# C1-T12: B12, a refusal that reads no row wins over the scan.
def test_t12_check_before_read_refusal_wins_over_the_scan(tmp_path: Path) -> None:
    from decoy.cli.io import scan_prepared_sources
    from decoy.cli.run._context import UsageRefusal

    cfg = write_pipeline(tmp_path, pre_scan={})
    with (
        mock.patch("decoy.cli.run._prepare.check_before_read", side_effect=UsageRefusal("refused")),
        mock.patch(SCAN, wraps=scan_prepared_sources) as scan,
    ):
        result = _run(cfg)
    assert result.exit_code == 1, result.output
    assert scan.call_count == 0


@pytest.mark.parametrize(
    "refusal", ["cloud", "chunked_quarantine", "target_format", "missing_column"]
)
def test_t12_no_row_refusals_win(tmp_path: Path, refusal: str) -> None:
    raw = config(tmp_path, pre_scan={})
    args: list[str] = []
    if refusal == "cloud":
        raw["targets"]["orders"] = {"type": "file", "format": "csv", "path": "s3://bucket/o.csv"}
    elif refusal == "missing_column":
        raw["tables"][0]["columns"].append({"name": "nope", "strategy": "redact"})
    elif refusal == "target_format":
        raw["targets"]["orders"] = {
            "type": "file",
            "format": "csv",
            "path": str(tmp_path / "o.parquet"),
        }
    else:
        raw["quarantine"] = {"enabled": True, "output_path": str(tmp_path / "q.jsonl")}
        args = ["--chunked"]
    write_sources(tmp_path)
    cfg = tmp_path / "pipeline.yaml"
    cfg.write_text(yaml.safe_dump(raw), encoding="utf-8")
    from decoy.cli.io import scan_prepared_sources

    with mock.patch(SCAN, wraps=scan_prepared_sources) as scan:
        result = _run(cfg, *args)
    assert result.exit_code == 1, result.output
    assert scan.call_count == 0


# C1-T13: B6 and B17, a missing model.
def _no_model():
    from decoy_engine import ModelUnavailableError

    return mock.patch(
        "decoy_engine.load_detectors",
        side_effect=ModelUnavailableError("classifier_unavailable", cause="pack"),
    )


def test_t13_missing_model_refuses_before_source_work(tmp_path: Path) -> None:
    cfg = write_pipeline(tmp_path, pre_scan={"detectors": ["regex", "classifier"]})
    (tmp_path / "customers.csv").write_text("not,a\x00csv", encoding="utf-8")
    with (
        _no_model(),
        mock.patch(SCAN) as scan,
        mock.patch("decoy.cli.run._prepare.check_before_run") as gate,
    ):
        result = _run(cfg)
    assert result.exit_code == 1, result.output
    assert scan.call_count == 0 and gate.call_count == 0
    assert "pre_scan.detectors" in result.output


def test_t13_core_returns_model_refusal_without_raising(tmp_path: Path) -> None:
    from decoy.cli.gate import check_static_before_acquire
    from decoy.cli.run import check_pre_scan
    from decoy.cli.run._pre_scan import PreScanModelRefused

    cfg = write_pipeline(tmp_path, pre_scan={"detectors": ["regex", "classifier"]})
    validated = check_static_before_acquire(yaml.safe_load(cfg.read_text()), cfg)
    with _no_model(), mock.patch(SCAN) as scan:
        outcome = check_pre_scan(validated, tmp_path)
    assert isinstance(outcome, PreScanModelRefused) and scan.call_count == 0


# C1-T14: B15, capacity passes through.
def test_t14_memory_and_capacity_keep_exit_5(tmp_path: Path) -> None:
    from decoy_engine import DecoyError

    from decoy.cli.gate import capacity_codes

    cfg = write_pipeline(tmp_path, pre_scan={})
    with mock.patch(ENGINE_SCAN, side_effect=MemoryError()):
        assert _run(cfg).exit_code == 5
    error = DecoyError("x")
    error.code = sorted(capacity_codes())[0]
    with mock.patch(ENGINE_SCAN, side_effect=error):
        assert _run(cfg).exit_code == 5


# C1-T15: the one predicate.
def test_t15_one_blocking_predicate(tmp_path: Path) -> None:
    from decoy_engine.profiling import PreScanBlockedError, PreScanVerdict
    from decoy_engine.profiling.pre_scan import PreScanFinding

    from decoy.cli import exit_codes

    verdict = PreScanVerdict(
        "failed", (PreScanFinding("t", "c", ("regex",), False),), 0, ("regex",), ("t",)
    )
    assert exit_codes.is_blocking_verdict(PreScanBlockedError(verdict))
    assert exit_codes.exit_code_for(PreScanBlockedError(verdict)) == 4
    assert not exit_codes.is_blocking_verdict(RuntimeError("x"))
    cfg = write_pipeline(tmp_path, pre_scan=FAIL, email="passthrough")
    with mock.patch("decoy.cli.run._errors.blocked_run") as writer:
        result = _run(cfg)
    assert result.exit_code == 4 and writer.call_count == 0
    assert "Traceback" not in result.output and "--verbose" not in result.output
    sources = Path(exit_codes.__file__).read_text(encoding="utf-8")
    assert sources.count("isinstance(exc, PostScanBlockedError") == 0


# C1-T16: B14, a blocked child exits 4 through `run --all`.
def test_t16_run_all_child_exit_4(tmp_path: Path) -> None:
    root = tmp_path / "proj"
    (root / "pipelines" / "a").mkdir(parents=True)
    (root / "decoy.yaml").write_text("kind: decoy-project/v1\n", encoding="utf-8")
    write_pipeline(root / "pipelines" / "a", pre_scan=FAIL, email="passthrough")
    result = runner.invoke(app, ["--project", str(root), "run", "--all", "--no-native"])
    assert result.exit_code == 4, result.output


# C1-T17 and T19: the member is present on every verdict, and a generate pipeline scans nothing.
def test_t17_member_on_pass(tmp_path: Path) -> None:
    cfg = write_pipeline(tmp_path, pre_scan={"detectors": ["regex"]})
    doc = _doc(_run(cfg))
    assert doc["pre_scan"] == {
        "status": "passed",
        "detectors": ["regex"],
        "tables_scanned": ["customers", "orders"],
        "findings": [],
    }


def test_t19_generate_only_pipeline_does_not_scan(tmp_path: Path) -> None:
    cfg = tmp_path / "gen.yaml"
    cfg.write_text(
        yaml.safe_dump(
            {
                "version": 2,
                "global_settings": {"seed": 1},
                "pre_scan": {},
                "tables": [
                    {
                        "name": "t",
                        "row_count": 5,
                        "generate_columns": [{"name": "n", "type": "sequence", "start": 1}],
                    }
                ],
                "targets": {
                    "t": {"type": "file", "format": "csv", "path": str(tmp_path / "t.csv")}
                },
            }
        ),
        encoding="utf-8",
    )
    with mock.patch(SCAN) as scan:
        result = _run(cfg)
    assert result.exit_code == 0, result.output
    assert scan.call_count == 0
    doc = _doc(result)
    assert doc["pre_scan"] == {
        "status": "passed",
        "detectors": ["regex"],
        "tables_scanned": [],
        "findings": [],
    }
    (check,) = _checks(doc)
    assert check["status"] == "passed"


# C1-T18: B16, the drift policy gets one warning, with or without a pre-scan.
def _baseline(tmp_path: Path) -> dict:
    import hashlib

    path = tmp_path / "base.json"
    made = runner.invoke(
        app, ["scan", str(tmp_path / "customers.csv"), "--has-header", "-o", str(path)]
    )
    assert made.exit_code == 0, made.output
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    return {
        "scan_baseline": {
            "path": str(path),
            "schema": "scan-set/v1",
            "on_drift": "fail",
            "sha256": digest,
        }
    }


@pytest.mark.parametrize("pre_scan", [None, {"detectors": ["regex"]}])
def test_t18_drift_warning_once(tmp_path: Path, pre_scan: dict | None) -> None:
    write_sources(tmp_path)
    cfg = tmp_path / "pipeline.yaml"
    cfg.write_text(
        yaml.safe_dump(config(tmp_path, pre_scan=pre_scan, extra=_baseline(tmp_path))),
        encoding="utf-8",
    )
    from decoy.cli.io import scan_prepared_sources

    with mock.patch(SCAN, wraps=scan_prepared_sources) as scan:
        result = _run(cfg)
    if pre_scan is None:
        assert scan.call_count == 0
    assert result.exit_code == 0, result.output
    doc = _doc(result)
    assert [w["code"] for w in doc["warnings"]].count("drift_not_checked") == 1
    assert ("pre_scan" in doc) is (pre_scan is not None)
    human = runner.invoke(app, ["run", str(cfg)])
    assert _lines(human.output, "does not compare the scan") == 1


def test_t18_no_policy_no_warning(tmp_path: Path) -> None:
    cfg = write_pipeline(tmp_path, pre_scan={})
    assert "drift_not_checked" not in json.dumps(_doc(_run(cfg))["warnings"])


def test_t18_code_is_accepted_by_the_warning_registry() -> None:
    from decoy.cli.run._context import RunContext

    ctx = object.__new__(RunContext)
    ctx._cli_warnings = []
    ctx.add_cli_warning("drift_not_checked", "m")
    assert ctx._cli_warnings == [{"code": "drift_not_checked", "message": "m"}]


# C1-T20: placement and size.
def test_t20_facade_and_size() -> None:
    import ast

    root = Path(__file__).resolve().parents[3] / "src" / "decoy"
    facade = (root / "cli" / "run" / "__init__.py").read_text(encoding="utf-8")
    assert "check_pre_scan" in ast.literal_eval(
        next(
            ast.get_source_segment(facade, n.value)
            for n in ast.parse(facade).body
            if isinstance(n, ast.Assign) and n.targets[0].id == "__all__"  # type: ignore[attr-defined]
        )
    )
    for node in ast.walk(ast.parse((root / "api.py").read_text(encoding="utf-8"))):
        if isinstance(node, ast.ImportFrom) and any(a.name == "check_pre_scan" for a in node.names):
            assert node.module == "decoy.cli.run"
    prepare = root / "cli" / "run" / "_prepare.py"
    assert len(prepare.read_text(encoding="utf-8").splitlines()) <= 598


# C1-T-S: B19, SAMPLE SC2 is merged, so `--sample` scans once before the sample stage.
def _sample_project(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, pre_scan: dict, email: str):
    from tests.e2e.sample._support import home_env, single_table

    home_env(monkeypatch, tmp_path / "home")
    root, yml = single_table(tmp_path, "csv")
    raw = yaml.safe_load(yml.read_text(encoding="utf-8"))
    raw["pre_scan"] = pre_scan
    raw["tables"][0]["columns"][1]["strategy"] = email
    yml.write_text(yaml.safe_dump(raw), encoding="utf-8")
    return root, yml


def test_ts_sample_scans_once_under_warn(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    import decoy.cli.scanning as _engine_call
    from tests.e2e.sample._support import run

    _, yml = _sample_project(tmp_path, monkeypatch, {"detectors": ["regex"]}, "passthrough")
    with mock.patch.object(
        _engine_call, "scan_descriptors", wraps=_engine_call.scan_descriptors
    ) as d:
        result = run(yml, "--sample", "5")
    assert result.exit_code == 0, result.output
    assert d.call_count == 1


def test_ts_sample_fail_leaves_no_scratch(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from tests.e2e.sample._support import run, scratch_dirs

    root, yml = _sample_project(tmp_path, monkeypatch, FAIL, "passthrough")
    result = run(yml, "--sample", "5")
    assert result.exit_code == 4, result.output
    assert scratch_dirs(root) == []


# A header that looks like data is named by position in the scan core, so
# rules must never be matched to columns by those names.
def _data_like_header(tmp_path: Path, first: str, second: str, first_strategy: str) -> Path:
    raw = config(tmp_path, pre_scan={"on_findings": "fail"})
    raw["sources"].pop("orders")
    raw["targets"].pop("orders")
    raw["tables"] = raw["tables"][:1]
    raw["tables"][0]["columns"] = [
        {"name": first, "strategy": first_strategy},
        {"name": second, "strategy": "redact"},
    ]
    (tmp_path / "customers.csv").write_text(
        first + "," + second + "\n" + "".join(f"u{i}@example.org,OK\n" for i in range(30)),
        encoding="utf-8",
    )
    cfg = tmp_path / "pipeline.yaml"
    cfg.write_text(yaml.safe_dump(raw), encoding="utf-8")
    return cfg


@pytest.mark.parametrize(
    ("first", "second", "strategy"),
    [("mailbox@example.org", "c0", "passthrough"), ("2024", "2025", "redact")],
)
def test_data_like_header_fails_closed_and_writes_nothing(
    tmp_path: Path, first: str, second: str, strategy: str
) -> None:
    cfg = _data_like_header(tmp_path, first, second, strategy)
    result = _run(cfg, "--no-library")
    assert result.exit_code == 4, result.output
    assert not (tmp_path / "masked").exists()
    # A year-like header must not match digits inside a number (the run's timings); a
    # dotted place such as ``customers.2024`` still counts.
    assert not re.search(rf"(?<!\d)(?<!\d\.){re.escape(first)}(?!\d)", result.output), result.output
    assert "u0@example.org" not in result.output


def test_matching_header_is_still_judged(tmp_path: Path) -> None:
    cfg = write_pipeline(tmp_path, pre_scan={"on_findings": "fail"})
    assert _run(cfg).exit_code == 0


# A capacity failure inside the engine's table profiler keeps exit 5.
def test_profiler_memory_error_exits_5(tmp_path: Path) -> None:
    cfg = write_pipeline(tmp_path, pre_scan={})
    with mock.patch(PROFILER, side_effect=MemoryError()):
        assert _run(cfg).exit_code == 5


def test_profiler_wrapped_capacity_error_exits_5(tmp_path: Path) -> None:
    """The engine wraps a profiler failure as `ScanSourceError` with the class name it keeps."""
    from decoy_engine.profiling.scan_set import ScanSourceError

    cfg = write_pipeline(tmp_path, pre_scan={})
    with mock.patch(PROFILER, side_effect=ScanSourceError("customers", "ArrowCapacityError")):
        result = _run(cfg)
    assert result.exit_code == 5, result.output
    assert "profile_failed" not in result.output


def test_profiler_arrow_capacity_error_exits_5(tmp_path: Path) -> None:
    import pyarrow as pa

    cfg = write_pipeline(tmp_path, pre_scan={})
    with mock.patch(PROFILER, side_effect=pa.ArrowCapacityError("x")):
        assert _run(cfg).exit_code == 5
