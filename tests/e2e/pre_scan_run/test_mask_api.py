"""PRE-SCAN-RUN C1m: the run-start pre-scan on `decoy.mask` (acceptance rows C1m-T1 to C1m-T7).

`mask` calls the same core as `decoy run` (`check_pre_scan`). Each test names its row. The source
files hold email and ssn cells the regex detector flags; `redact` covers a column and
`passthrough` leaves it.
"""

from __future__ import annotations

import subprocess
import sys
import warnings
from pathlib import Path
from unittest import mock

import pytest
from decoy_engine import ModelStatus
from decoy_engine import profiling as engine_profiling

import decoy
import decoy.api
from tests.e2e.pre_scan_run._fixtures import CANARY, config, write_sources
from tests.keyed_secret import TEST_MASK_SECRET, TEST_MASK_SECRET_ENV

pytestmark = pytest.mark.usefixtures("mask_secret")

FAIL = {"detectors": ["regex"], "on_findings": "fail"}
WARN = {"detectors": ["regex"]}
SCAN_DESCRIPTORS = "decoy.cli.scanning.scan_descriptors"
RUN_PIPELINE = "decoy_engine.run_pipeline"


@pytest.fixture(autouse=True)
def _env(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    monkeypatch.setenv(TEST_MASK_SECRET_ENV, TEST_MASK_SECRET)


def _mask(tmp_path: Path, **kw):
    write_sources(tmp_path, canary=kw.pop("canary", False))
    return decoy.mask(config=config(tmp_path, **kw))


def _caught(tmp_path: Path, **kw):
    with warnings.catch_warnings(record=True) as seen:
        warnings.simplefilter("always")
        result = _mask(tmp_path, **kw)
    return result, [w for w in seen if issubclass(w.category, decoy.PreScanWarning)]


# C1m-T1: B13 warn, one warning with names only, and the masked frames come back.
def test_t1_warn_gives_one_warning_and_returns_the_frames(tmp_path: Path) -> None:
    result, seen = _caught(tmp_path, pre_scan=WARN, email="passthrough", ssn="passthrough")
    assert set(result) == {"customers", "orders"}
    assert len(seen) == 1
    text = str(seen[0].message)
    assert "customers.email" in text and "customers.ssn" in text
    assert "example.invalid" not in text and "123-45" not in text
    assert seen[0].message.code == "uncovered_pii"


def test_t1_the_rendered_warning_shows_no_caller_source_line(tmp_path: Path) -> None:
    # The default formatter prints the source line the warning points at. It must point inside
    # decoy, never at the caller's mask(...) line, which may hold a literal key or value.
    _, seen = _caught(tmp_path, pre_scan=WARN, email="passthrough")
    assert len(seen) == 1
    assert Path(seen[0].filename).as_posix().endswith("src/decoy/api.py")
    rendered = warnings.formatwarning(
        seen[0].message, seen[0].category, seen[0].filename, seen[0].lineno
    )
    assert "_caught" not in rendered and "decoy.mask(" not in rendered
    assert "customers.email" in rendered


def test_t1_a_covered_pipeline_warns_nothing(tmp_path: Path) -> None:
    result, seen = _caught(tmp_path, pre_scan=WARN)
    assert set(result) == {"customers", "orders"} and seen == []


# C1m-T2: B13 fail, nothing is run and nothing is written.
def test_t2_fail_raises_before_the_engine_and_writes_nothing(tmp_path: Path) -> None:
    with mock.patch(RUN_PIPELINE) as run:
        with pytest.raises(decoy.PreScanBlockedError) as raised:
            _mask(tmp_path, pre_scan=FAIL, email="passthrough")
    assert run.call_count == 0
    assert raised.value.code == "uncovered_pii_blocked"
    assert [f.column for f in raised.value.verdict.findings] == ["email"]
    assert not (tmp_path / "masked").exists()


# C1m-T3: a scan error is the fixed error, with no cell text, cause or context.
def test_t3_scan_error_is_fixed_text_without_cause(tmp_path: Path) -> None:
    with mock.patch("decoy_engine.scan_sources", side_effect=ValueError(CANARY)):
        with pytest.raises(decoy.PreScanFailedError) as raised:
            _mask(tmp_path, pre_scan=WARN, canary=True)
    assert CANARY not in str(raised.value)
    assert raised.value.__cause__ is None and raised.value.__context__ is None
    assert raised.value.code == "profile_failed"


# C1m-T4: no block means no scan and the same run_pipeline call shape.
def test_t4_no_block_never_scans_and_keeps_the_call_shape(tmp_path: Path) -> None:
    import decoy_engine

    real = decoy_engine.run_pipeline
    with (
        mock.patch(SCAN_DESCRIPTORS) as describe,
        mock.patch(RUN_PIPELINE, wraps=real) as run,
    ):
        result = _mask(tmp_path, email="passthrough")
    assert set(result) == {"customers", "orders"}
    assert describe.call_count == 0
    assert run.call_count == 1
    assert "pre_scan" not in str(run.call_args)


# C1m-T5: a missing model is a config error naming pre_scan.detectors, and nothing is scanned.
def test_t5_missing_model_is_a_config_error_with_no_scan(tmp_path: Path) -> None:
    refused = ModelStatus(
        "ner", "en_core_web_sm", False, None, None, "provider.ner_spacy_not_installed"
    )
    with (
        mock.patch("decoy.cli.io.load_detector_set", return_value=(None, refused)),
        mock.patch(SCAN_DESCRIPTORS) as describe,
    ):
        with pytest.raises(decoy.ConfigValidationError, match=r"pre_scan\.detectors"):
            _mask(tmp_path, pre_scan={"detectors": ["regex", "ner"]})
    assert describe.call_count == 0


# C1m-T6: order, check_before_read then the pre-scan then the loader with prepared=.
def test_t6_order_is_gate_then_pre_scan_then_load(tmp_path: Path) -> None:
    calls: list[str] = []
    real_check = decoy.api.check_before_read
    real_scan = decoy.api._mask_pre_scan
    real_load = decoy.api._load_sources_from_config

    def check(*a, **k):
        calls.append("check_before_read")
        return real_check(*a, **k)

    def scan(*a, **k):
        calls.append("pre_scan")
        return real_scan(*a, **k)

    def load(*a, **k):
        calls.append("load")
        assert k.get("prepared") is not None
        return real_load(*a, **k)

    with (
        mock.patch.object(decoy.api, "check_before_read", check),
        mock.patch.object(decoy.api, "_mask_pre_scan", scan),
        mock.patch.object(decoy.api, "_load_sources_from_config", load),
    ):
        _mask(tmp_path, pre_scan=WARN)
    assert calls == ["check_before_read", "pre_scan", "load"]


def test_t6_a_refusal_that_reads_no_row_wins_before_the_scan(tmp_path: Path) -> None:
    write_sources(tmp_path)
    raw = config(tmp_path, pre_scan=WARN)
    raw["sources"]["customers"] = {
        "type": "s3",
        "format": "csv",
        "bucket": "test-bucket",
        "key": "customers.csv",
    }
    with mock.patch(SCAN_DESCRIPTORS) as describe:
        with pytest.raises(decoy.UnsupportedCloudEndpointError):
            decoy.mask(config=raw)
    assert describe.call_count == 0


# C1m-T7: the three names are public, lazy and the engine's own classes.
NAMES = ("PreScanWarning", "PreScanBlockedError", "PreScanFailedError")


@pytest.mark.parametrize("name", NAMES)
def test_t7_names_resolve_to_the_engine_classes(name: str) -> None:
    engine = getattr(engine_profiling, name)
    assert getattr(decoy, name) is engine and getattr(decoy.api, name) is engine
    assert name in dir(decoy) and name in decoy.api.__all__ and name in decoy._LAZY_API


def test_t7_a_bare_import_does_not_load_the_engine() -> None:
    code = (
        "import sys, decoy; decoy.__version__; "
        "sys.exit(any(m.split('.')[0] == 'decoy_engine' for m in sys.modules))"
    )
    assert subprocess.run([sys.executable, "-c", code], check=False).returncode == 0


def test_a_malformed_record_past_the_head_keeps_the_findings_of_the_head(tmp_path: Path) -> None:
    from decoy.cli.run import check_pre_scan

    write_sources(tmp_path)
    cfg = config(tmp_path, pre_scan=WARN, email="passthrough")
    records = [f"{i:06d}{f'u{i}@example.invalid':<28}123-45-6789" for i in range(10_001)]
    text = "\n".join([*records, "short", ""])
    (tmp_path / "customers.txt").write_text(text, encoding="utf-8")
    columns = [
        {"name": "id", "start": 0, "width": 6},
        {"name": "email", "start": 6, "width": 28},
        {"name": "ssn", "start": 34, "width": 11},
    ]
    cfg["sources"]["customers"] = {
        "type": "file",
        "format": "fixed_width",
        "path": str(tmp_path / "customers.txt"),
        "layout": {"columns": columns},
    }
    verdict = check_pre_scan(cfg, tmp_path)
    assert verdict is not None and verdict.code == "uncovered_pii"
