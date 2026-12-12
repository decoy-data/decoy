"""AC1g5: every forwarding helper of `scan`, `init` and `run --all` prints typed text only.

Each case plants a canary where the code reads exception text or a flag operand, and checks the
exact line, the exit code, and that the canary is absent from stderr and from `--json`.
"""

from __future__ import annotations

import json
from pathlib import Path
from unittest import mock

import pytest
from typer.testing import CliRunner

from decoy.__main__ import app

CANARY = "DECOY_CANARY_F31_G5X7"
runner = CliRunner()


@pytest.fixture
def work(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.chdir(tmp_path)
    (tmp_path / "people.csv").write_text(
        "id,email\n" + "".join(f"{i},u{i}@example.com\n" for i in range(30)), encoding="utf-8"
    )
    return tmp_path


def _both(argv: list[str]):
    return runner.invoke(app, [*argv, "--json"]), runner.invoke(app, argv)


def _clean(*results) -> None:
    for r in results:
        assert CANARY not in r.stdout + r.stderr, r.stderr


def test_scan_gate_refusal_shows_engine_text_not_the_exception_str(work: Path) -> None:
    """Mutation: print `str(exc)` in `scan_refusal_fields`."""
    from decoy_engine import PipelineValidationError, reasons

    code = reasons.config.SOURCE_FILE_FILE_NOT_FOUND
    boom = PipelineValidationError(f"{code}: leaked {CANARY}", code=code)
    with mock.patch("decoy.cli.scanning._multi.scan_prepared_sources", side_effect=boom):
        as_json, human = _both(["scan", "people.csv", "--has-header"])
    assert as_json.exit_code == human.exit_code == 1
    _clean(as_json, human)
    assert json.loads(as_json.stdout)["code"] == str(code)


def test_scan_failure_shows_a_label_not_the_exception_text(work: Path) -> None:
    """Mutation: render `str(exc)` in `_failure_message`."""
    with mock.patch("decoy.cli.scanning._multi.scan_descriptors", side_effect=RuntimeError(CANARY)):
        as_json, human = _both(["scan", "people.csv", "--has-header"])
    assert as_json.exit_code == human.exit_code == 3
    _clean(as_json, human)
    assert json.loads(as_json.stdout)["error"].startswith("scan failed: ")


def test_scan_usage_error_prints_its_typed_text_and_hint(work: Path) -> None:
    """Mutation: let `ScanUsageError` keep a plain str (the canary is then planted below)."""
    result = runner.invoke(app, ["scan", "people.csv"])
    assert result.exit_code == 1
    assert "people.csv: say whether the first row is a header." in result.stderr
    assert "pass --has-header (row 1 holds the column names)" in result.stderr


def test_scan_format_operand_is_not_echoed(work: Path) -> None:
    """Mutation: add `got {fmt!r}` back to the format refusal (the CLI flag is an enum, so the
    free-text route is `decoy.scan(format=...)`)."""
    import decoy
    from decoy.cli.scanning import ScanUsageError

    with pytest.raises(ScanUsageError) as caught:
        decoy.scan(work / "people.csv", format=CANARY, has_header=True)  # type: ignore[arg-type]
    assert CANARY not in str(caught.value)
    assert str(caught.value) == "format must be one of ['delimited', 'fixed-width', 'parquet']."


def test_scan_bad_json_file_names_no_decoder_text(work: Path) -> None:
    """Mutation: print `exc.msg` of the JSON decoder again."""
    (work / "bad.json").write_text('{"a": ' + CANARY, encoding="utf-8")
    result = runner.invoke(app, ["scan", "fields", "bad.json"])
    assert result.exit_code == 1
    _clean(result)
    assert "could not parse bad.json as JSON." in result.stderr


def test_scan_show_field_operand_goes_through_the_display_rule(work: Path) -> None:
    """Mutation: print `{field!r}` in the not-in-scan message."""
    runner.invoke(app, ["scan", "people.csv", "--has-header", "--output", "scan.json"])
    result = runner.invoke(app, ["scan", "show", "scan.json", f"https://u:{CANARY}@h/x"])
    assert result.exit_code == 1
    _clean(result)
    assert "Field <withheld> not in scan." in result.stderr


def test_init_starter_failure_shows_a_label(work: Path) -> None:
    """Mutation: print `str(starting.error)` in `_starter`."""
    with mock.patch("decoy_engine.profiling.starter_config", side_effect=RuntimeError(CANARY)):
        as_json, human = _both(["init", "people.csv", "--has-header", "-o", "out.yaml", "--yes"])
    assert as_json.exit_code == human.exit_code == 3
    _clean(as_json, human)
    assert "the starter config failed: " in human.stderr


def test_init_scan_flag_refusal_names_its_flags_from_a_closed_table(work: Path) -> None:
    """Mutation: join the operands the user typed instead of the flag table."""
    result = runner.invoke(
        app, ["init", "--preset", "minimal", "--column-names", CANARY, "--layout", CANARY]
    )
    assert result.exit_code == 1
    _clean(result)
    assert (
        "--column-names, --layout only apply when init scans data files; drop them or --preset."
        in result.stderr
    )


def test_init_output_that_is_an_input_has_its_fixed_text(work: Path) -> None:
    """Mutation: spell the path of the file in the refusal."""
    result = runner.invoke(app, ["init", "people.csv", "--has-header", "-o", "people.csv"])
    assert result.exit_code == 1
    assert (
        "The output file is one of the input files; init will not overwrite an input."
        in result.stderr
    )


def test_decoy_scaffold_error_shows_a_label_of_the_convert_error() -> None:
    """Mutation: print `refusal.message` in the `.decoy` scaffold error."""
    from decoy.cli.lang._scaffold import decoy_scaffold
    from decoy.cli.project import ScaffoldError
    from decoy.lang import ConvertError

    boom = ConvertError.__new__(ConvertError)
    boom.message = CANARY
    with mock.patch("decoy.lang.convert_config", side_effect=boom):
        with pytest.raises(ScaffoldError) as caught:
            decoy_scaffold({}, {}, header=["# header"])
    assert CANARY not in str(caught.value)
    assert str(caught.value) == "the .decoy scaffold could not be written: ConvertError"


def test_run_all_refusal_shows_a_label_for_an_untyped_layout_error(work: Path) -> None:
    """Mutation: print `failure.message` in `_project_or_fail`."""
    from decoy.cli.io import LayoutError

    boom = LayoutError("layout.project_not_found", CANARY)
    with mock.patch("decoy.cli.project._run_all.find_project", side_effect=boom):
        as_json, human = _both(["run", "--all"])
    assert as_json.exit_code == human.exit_code == 1
    _clean(as_json, human)


def test_generate_scaffold_fit_failure_shows_a_label(work: Path) -> None:
    """Mutation: print `failure.message` of the fit error."""
    from decoy.cli.gen import FitSourceError
    from decoy.cli.gen._fit import _changed_text

    boom = FitSourceError(_changed_text())
    boom.args = (f"the CSV broke {CANARY}",)  # the sink reads the typed text, never `args`
    with mock.patch("decoy.cli.gen._scaffold.fit_exact_snapshot", side_effect=boom):
        as_json, human = _both(["init", "people.csv", "--preset", "generate", "-o", "g.yaml"])
    assert as_json.exit_code == human.exit_code == 1
    _clean(as_json, human)
    assert "the CSV changed while it was being read" in " ".join(human.stderr.split())


def test_generate_scaffold_findings_show_typed_text_or_the_code_only() -> None:
    """Mutation: print `finding.text` for a message that is a plain str."""
    from decoy._display import Loc
    from decoy.cli.gate import GateFinding
    from decoy.cli.gen._scaffold_text import finding_text

    finding = GateFinding(
        "config", "error", "plan.some_code", f"leaked {CANARY}", Loc.of("tables", "t")
    )
    text = str(finding_text(finding))
    assert CANARY not in text
    assert text == "plan.some_code (at tables.t)"


def test_generate_scaffold_fit_and_resource_failures_show_their_typed_text(work: Path) -> None:
    """The refusal under `init --preset generate` is the error's own typed text, not a class label.

    Mutation: print only the class name of `FitSourceError` or `ResourceError`.
    """
    from decoy._resources import ResourceError
    from decoy.cli.gen import FitSourceError
    from decoy.cli.gen._fit import _changed_text

    cases = [
        (FitSourceError(_changed_text()), "the CSV changed while it was being read"),
        (ResourceError("--max-memory", "size"), "--max-memory must be a size such as 8GiB"),
    ]
    for boom, expected in cases:
        with mock.patch("decoy.cli.gen._scaffold.fit_exact_snapshot", side_effect=boom):
            as_json, human = _both(["init", "people.csv", "--preset", "generate", "-o", "g.yaml"])
        assert as_json.exit_code == human.exit_code == 1
        for result in (as_json, human):
            assert expected in " ".join((result.stdout + result.stderr).split())
