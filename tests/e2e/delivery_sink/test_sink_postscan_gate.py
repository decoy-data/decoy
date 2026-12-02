"""C5: the post-scan gate on a plain run, through the one predicate (plan row 6, row 7, AT-38).

AT-38 (strict half): the engine blocks a run, so it exits 4, delivers nothing and leaves the
previous run current; the error carries the verdict's first code. A relationship-only config
(`post_scan.integrity` unset) is gated like one that asks for the report: a run that comes back
with no report delivers nothing and exits 4, and a run with its report delivers.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from unittest import mock

import pytest
import yaml

from tests.e2e.delivery_sink._support import latest, post_scan, project, run, runs
from tests.e2e.integrity._fixtures import blocked_error
from tests.keyed_secret import TEST_MASK_SECRET_REF

posix = pytest.mark.skipif(sys.platform == "win32", reason="the strict stage is POSIX only")
pytestmark = [posix, pytest.mark.usefixtures("mask_secret")]


def _related(yml: Path) -> None:
    """Declare a relationship between the two tables and leave `post_scan` unset."""
    cfg = yaml.safe_load(yml.read_text(encoding="utf-8"))
    cfg["global_settings"]["mask_secret_ref"] = TEST_MASK_SECRET_REF
    for table in cfg["tables"]:
        table["columns"] = [
            {"name": "code", "strategy": "hash", "namespace": "ns", "dtype": "string"}
        ]
    cfg["relationships"] = [
        {
            "parent": {"table": "t1", "columns": ["code"]},
            "children": [{"table": "t2", "columns": ["code"]}],
            "orphan_policy": "remap",
            "namespace": "ns",
        }
    ]
    yml.write_text(yaml.safe_dump(cfg), encoding="utf-8")


def _without_report():
    """The engine runs and hands back no post-scan report, as if it had skipped the suite."""
    import decoy_engine

    real = decoy_engine.run_pipeline

    def run_without_report(*args, **kwargs):
        result = real(*args, **kwargs)
        result.quality_metrics.pop("post_scan_integrity", None)
        return result

    return mock.patch("decoy_engine.run_pipeline", run_without_report)


def _csvs(root: Path) -> list[str]:
    return sorted(str(p.relative_to(root)) for p in (root / "out").rglob("*.csv"))


def _error(result) -> dict:
    return json.loads(result.output[result.output.index("{") :])


def test_at38_an_engine_block_delivers_nothing_and_exits_4_with_the_first_code(
    tmp_path: Path,
) -> None:
    root, yml = project(tmp_path)
    post_scan(yml)
    first = run(yml)
    assert first.exit_code == 0, first.output
    (previous,) = runs(root)
    delivered = _csvs(root)
    assert delivered and latest(root) == previous.name

    from decoy_engine.verification.postmask import post_scan_verdict

    from tests.e2e.integrity._fixtures import ner_report

    expected = post_scan_verdict(ner_report(), ner_findings="fail").codes[0]
    with mock.patch("decoy_engine.run_pipeline", side_effect=blocked_error()):
        result = run(yml)

    assert result.exit_code == 4, result.output
    assert _error(result)["code"] == f"{expected.namespace}.{expected.code}"
    assert latest(root) == previous.name  # the previous run stays current
    assert _csvs(root) == delivered  # no table of the blocked run was delivered


def test_a_relationship_only_run_without_a_report_delivers_nothing(tmp_path: Path) -> None:
    root, yml = project(tmp_path)
    _related(yml)

    with _without_report():
        result = run(yml)

    assert result.exit_code == 4, result.output
    assert latest(root) is None
    assert _csvs(root) == []


def test_a_relationship_only_run_with_its_report_delivers(tmp_path: Path) -> None:
    root, yml = project(tmp_path)
    _related(yml)

    result = run(yml)

    assert result.exit_code == 0, result.output
    assert latest(root) is not None
    assert len(_csvs(root)) == 2


def test_a_run_with_neither_relationships_nor_integrity_is_not_gated(tmp_path: Path) -> None:
    root, yml = project(tmp_path)

    with _without_report():
        result = run(yml)

    assert result.exit_code == 0, result.output
    assert latest(root) is not None
