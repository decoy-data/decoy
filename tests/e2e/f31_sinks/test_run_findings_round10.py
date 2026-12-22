"""Round 10 of the F31 `decoy run` output: one restricted output entry on every run route.

Rules consulted: universal, testing, cross-cutting-concerns.

Each case plants an operand (a result file named like the only member) and resolves every lookup
the run prints to the file it published.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from typer.testing import CliRunner

from decoy.__main__ import app
from tests.e2e.f31_sinks.test_run_failure_origins import _config, _held, _project, _run, _write
from tests.e2e.f31_sinks.test_run_findings_round9 import _leaky_config, _library_project

runner = CliRunner()


# The credential-table-key runs that stood here (round 10) are refusal tests now: a key that
# fails the name rule never reaches a run. See `test_table_identity_admission.py`, which also
# resolves the restricted target and implicit-report lookups of an admitted name.


# -- B: the library outcome is final before either renderer shows it --------------------------


def test_a_withheld_strict_run_names_the_stored_result_in_json(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = _library_project(tmp_path, monkeypatch)
    # A relative target in a project run folder: the enforced failure withholds delivery, so no
    # evidence is published and the result record is the only one stored.
    cfg = _leaky_config(root, "leaky.yaml", "lout.csv")
    result = runner.invoke(app, ["run", cfg.name, "--json", "--check-output-enforce"])
    assert result.exit_code == 4, result.output
    library = json.loads(result.stdout)["library"]
    assert library["status"] == "stored" and library["result"], library
    assert "root" not in library
    shown = runner.invoke(
        app, ["library", "show", library["result"], "--json", "--library", str(root / ".decoy")]
    )
    assert shown.exit_code == 0, shown.output
    assert "run-result" in shown.stdout


def test_a_withheld_strict_run_names_the_stored_result_on_the_card(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = _library_project(tmp_path, monkeypatch)
    cfg = _leaky_config(root, "leaky.yaml", "lout.csv")
    result = runner.invoke(app, ["run", cfg.name, "--check-output-enforce"])
    assert result.exit_code == 4, result.output
    (line,) = [ln for ln in result.stdout.splitlines() if "Library" in ln]
    assert "result" in line and "not stored" not in line, line


# -- C: the member the discovery picked rides in the lookup whatever the operands say ----------


def test_the_only_member_is_carried_when_a_result_file_has_its_name(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = _project(tmp_path / "proj")
    _write(root / "pipelines" / "orders" / "pipeline.yaml", _config(tmp_path))
    _, body = _run(monkeypatch, ["--result", "orders.json"], root)
    where = body["output_location"]
    assert (where["pipeline"], where["member"]) == ("member_only", "orders"), where
    _held(root / "out" / "orders" / where["run_id"])


# -- D: a restricted record needs no label, so an unresolvable one cannot fail its store -------


def test_a_restricted_label_is_an_absent_label_not_a_failed_resolution(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from decoy.cli.io import LayoutError
    from decoy.cli.run import _context

    def refuse(_config: Path) -> str:
        raise LayoutError("output_path_refused", "the label cannot be resolved")

    monkeypatch.setattr(_context, "pipeline_label", refuse)
    config = tmp_path / "pipeline.yaml"
    ordinary = _context.library_label(config, restricted=False)
    assert ordinary.label is None and ordinary.failed is not None
    restricted = _context.library_label(config, restricted=True)
    assert restricted.label is None and restricted.failed is None
