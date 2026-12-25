"""The identity rule at the operands `test_table_identity_admission.py` does not reach.

Rules consulted: universal, testing, cross-cutting-concerns, recurring-defects.

Each case plants a password in a file name or table key and scans every stream and every new file
for it. The choke points are `decoy.operands._identity` (the role walk and `operand_refused`) and
`decoy.operands._location.target` (the restricted lookup shape).
"""

from __future__ import annotations

import json
from pathlib import Path

import pandas as pd
import pytest
import yaml
from typer.testing import CliRunner

from decoy.__main__ import app
from decoy.cli.exit_codes import EXIT_INPUT
from tests.e2e.f31_sinks.test_table_identity_admission import (
    FILE_MARKS,
    MARKS,
    PW,
    _assert_refused,
    _base,
    _df,
    _files,
    _operand,
    _text_of,
    _write,
)

runner = CliRunner()


def _plain_csv(root: Path, name: str = "src.csv") -> Path:
    path = root / name
    pd.DataFrame({"id": [1, 2], "name": ["a", "b"]}).to_csv(path, index=False)
    return path


# -- generate `derived_aggregate.from_table` ----------------------------------------------------


@pytest.mark.parametrize("mark", sorted(MARKS))
def test_convert_refuses_a_credential_from_table(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, mark: str
) -> None:
    """Mutation: drop `from_table` from `_COLUMN_TABLE_KEYS` in `decoy.operands._identity`."""
    monkeypatch.chdir(tmp_path)
    cfg = _write(tmp_path, "generate_columns.from_table", MARKS[mark])
    before = _files(tmp_path)
    args = ["convert", str(cfg), "-o", str(tmp_path / "out.decoy")]
    _assert_refused(runner.invoke(app, [*args, "--json"]), tmp_path, before)
    human = runner.invoke(app, args)
    assert human.exit_code == EXIT_INPUT, human.output
    assert PW not in _text_of(human, tmp_path, before)
    assert _files(tmp_path) == before


# -- init: every classified source is admitted before placement ---------------------------------


@pytest.mark.parametrize("mark", sorted(FILE_MARKS))
@pytest.mark.parametrize("via", ["preset_source", "preset_positional", "multi_file"])
def test_init_admits_each_source_before_placement(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, mark: str, via: str
) -> None:
    monkeypatch.chdir(tmp_path)
    bad = _operand(tmp_path, mark)
    other = _plain_csv(tmp_path)
    out = str(tmp_path / "pipeline.yaml")
    args = {
        "preset_source": ["init", "--preset", "minimal", "--source", str(bad), "--output", out],
        "preset_positional": ["init", str(bad), "--preset", "minimal", "--output", out],
        "multi_file": ["init", str(other), str(bad), "--has-header", "--output", out],
    }[via]
    before = _files(tmp_path)
    # A line break meets init's own unsafe-name refusal first, which has its own code.
    _assert_refused(runner.invoke(app, [*args, "--json"]), tmp_path, before, code=mark != "newline")
    human = runner.invoke(app, args)
    assert human.exit_code == EXIT_INPUT, human.output
    assert PW not in _text_of(human, tmp_path, before)
    assert _files(tmp_path) == before


# -- report integrity and report fidelity --------------------------------------------------------


@pytest.mark.parametrize("mark", sorted(FILE_MARKS))
def test_report_integrity_admits_the_source_operand(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, mark: str
) -> None:
    monkeypatch.chdir(tmp_path)
    bad = _operand(tmp_path, mark)
    masked = _plain_csv(tmp_path, "masked.csv")
    before = _files(tmp_path)
    args = ["report", "integrity", str(masked), "--source", str(bad)]
    _assert_refused(runner.invoke(app, [*args, "--json"]), tmp_path, before)
    human = runner.invoke(app, args)
    assert human.exit_code == EXIT_INPUT, human.output
    assert PW not in _text_of(human, tmp_path, before)


@pytest.mark.parametrize("mark", sorted(FILE_MARKS))
def test_a_configured_integrity_report_admits_the_masked_operand(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, mark: str
) -> None:
    monkeypatch.chdir(tmp_path)
    config = tmp_path / "pipeline.yaml"
    config.write_text(yaml.dump(_base(tmp_path)), encoding="utf-8")
    bad = _operand(tmp_path, mark)
    before = _files(tmp_path)
    args = [
        "report",
        "integrity",
        str(bad),
        "--source",
        str(tmp_path / "in.csv"),
        "--config",
        "pipeline.yaml",
    ]
    _assert_refused(runner.invoke(app, [*args, "--json"]), tmp_path, before)


@pytest.mark.parametrize("mark", sorted(FILE_MARKS))
@pytest.mark.parametrize("side", ["source", "output"])
def test_report_fidelity_admits_both_operands(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, mark: str, side: str
) -> None:
    monkeypatch.chdir(tmp_path)
    bad = _operand(tmp_path, mark)
    good = _plain_csv(tmp_path)
    files = (bad, good) if side == "source" else (good, bad)
    before = _files(tmp_path)
    args = ["report", "fidelity", str(files[0]), str(files[1])]
    _assert_refused(runner.invoke(app, [*args, "--json"]), tmp_path, before)
    human = runner.invoke(app, args)
    assert human.exit_code == EXIT_INPUT, human.output
    assert PW not in _text_of(human, tmp_path, before)


# -- positional scan: the derived identity ------------------------------------------------------


def test_scan_checks_the_identity_it_derives_from_the_file_name(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A 127-digit stem is a legal name, but the scanner's `t_` prefix makes it 129 characters.

    Mutation: drop the `table_name_from_path` check in `_refuse_unusable_names`."""
    monkeypatch.chdir(tmp_path)
    path = _plain_csv(tmp_path, "1" * 127)
    before = _files(tmp_path)
    result = runner.invoke(app, ["scan", str(path), "--has-header", "--json"])
    assert result.exit_code == EXIT_INPUT, result.output
    assert json.loads(result.stdout)["code"] == "config.table_name_refused"
    assert _files(tmp_path) == before
    short = _plain_csv(tmp_path, "1" * 126)
    assert runner.invoke(app, ["scan", str(short), "--has-header", "--json"]).exit_code == 0


# -- a file-backed `mask()` ---------------------------------------------------------------------


@pytest.mark.parametrize("mark", ["at", "semicolon", "long"])
def test_a_file_backed_mask_keeps_the_loader_code_and_hides_the_config_path(
    tmp_path: Path, mark: str
) -> None:
    """The caller's config path can hold a credential, so `str(exc)` never shows it.

    Mutation: put the path back in the `ConfigValidationError` text in `_load_config_dict`."""
    import decoy

    cfg = _base(tmp_path)
    cfg["validators"] = [{"name": "luhn", "columns": {MARKS[mark]: ["code"]}}]
    path = tmp_path / f"u-{PW}-config.yaml"
    path.write_text(yaml.dump(cfg), encoding="utf-8")
    with pytest.raises(decoy.ConfigValidationError) as caught:
        decoy.mask(_df(), path, out=str(tmp_path / "o.csv"))
    exc = caught.value
    assert "config.table_name_refused" in str(exc)
    assert PW not in str(exc)
    assert exc.__cause__ is None and exc.__context__ is None
    # The dict case answers with the same code, so the two routes agree.
    with pytest.raises(decoy.ConfigValidationError) as from_dict:
        decoy.mask(None, cfg)
    assert "config.table_name_refused" in str(from_dict.value)
