"""A run says how many rows its quarantine took: card, `--json`, evidence and both reports."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
import yaml
from typer.testing import CliRunner

from decoy.__main__ import app
from tests.keyed_secret import TEST_MASK_SECRET_REF, secret_env

runner = CliRunner(env={"COLUMNS": "200"})

BAD = "qa-not-a-date"
BAD_2 = "qa-not-a-day"


@pytest.fixture(autouse=True)
def _folder(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("DECOY_HOME", str(tmp_path / "home"))
    for name, value in secret_env().items():
        monkeypatch.setenv(name, value)


def _shift(name: str) -> dict[str, Any]:
    config = {"min_days": 1, "max_days": 5, "date_format": "%Y-%m-%d"}
    return {"name": name, "strategy": "date_shift", "namespace": name, "provider_config": config}


def _pipeline(rows: str, columns: list[str], **extra: Any) -> str:
    Path("in.csv").write_text(rows, encoding="utf-8")
    config = {
        "version": 2,
        "global_settings": {"seed": 1, "mask_secret_ref": TEST_MASK_SECRET_REF},
        "sources": {"t": {"type": "file", "format": "csv", "has_header": True, "path": "in.csv"}},
        "tables": [{"name": "t", "columns": [_shift(c) for c in columns]}],
        "targets": {"t": {"type": "file", "format": "csv", "path": "out.csv"}},
        "quarantine": {
            "enabled": True,
            "output_path": "q.jsonl",
            "triggers": ["format_error", "mask_error"],
        },
        **extra,
    }
    Path("p.yaml").write_text(yaml.safe_dump(config), encoding="utf-8")
    return "p.yaml"


ONE_BAD = f"v\n2020-01-02\n2020-01-03\n{BAD}\n"


def _run(*args: str) -> Any:
    result = runner.invoke(app, ["run", "p.yaml", *args])
    assert result.exit_code == 0, result.output
    return result


def _said(result: Any) -> str:
    return result.stdout + result.stderr


def test_the_card_names_the_table_the_count_and_the_file() -> None:
    _pipeline(ONE_BAD, ["v"])
    result = _run()
    lines = [line.strip() for line in result.output.splitlines()]
    assert "1 row set aside: q.jsonl" in lines, result.output
    assert BAD not in _said(result)


def test_two_bad_columns_in_one_row_set_one_row_aside() -> None:
    _pipeline(f"v,w\n2020-01-02,2020-01-02\n{BAD},{BAD_2}\n", ["v", "w"])
    assert "1 row set aside" in _run().output


def test_rows_a_validator_refuses_are_counted() -> None:
    _pipeline(
        "v\n2020-01-02\n2020-01-03\n2020-01-04\n",
        ["v"],
        validators=[{"name": "regex_match", "columns": {"t": ["v"]}, "params": {"pattern": "^zz"}}],
        quarantine={"enabled": True, "output_path": "q.jsonl", "triggers": ["validation_fail"]},
    )
    assert "3 rows set aside" in _run().output


def test_json_and_the_evidence_file_carry_the_same_count() -> None:
    _pipeline(ONE_BAD, ["v"])
    result = _run("--json", "--evidence-out", "ev.json", "--result", "r.json")
    (table,) = json.loads(result.stdout)["tables"]
    assert table["quarantined_rows"] == 1
    assert Path(table["quarantine_file"]).resolve() == Path("q.jsonl").resolve()
    evidence = json.loads(Path("ev.json").read_text(encoding="utf-8"))
    assert {
        "code": "rows_quarantined",
        "provider": None,
        "column": None,
        "detail": {"table": "t", "rows": 1},
    } in evidence["warnings"]
    assert [t["row_errors"] for t in json.loads(Path("r.json").read_text())["tables"]] == [1]
    for text in (_said(result), Path("ev.json").read_text(), Path("r.json").read_text()):
        assert BAD not in text
    checked = runner.invoke(app, ["report", "verify", "ev.json"])
    assert checked.exit_code == 0, checked.output


def test_report_show_and_render_show_the_count() -> None:
    _pipeline(ONE_BAD, ["v"])
    _run("--evidence-out", "ev.json")
    shown = runner.invoke(app, ["report", "show", "ev.json"])
    assert "Set aside" in shown.output, shown.output
    markdown = runner.invoke(app, ["report", "render", "ev.json", "--format", "markdown"])
    assert "| Table | Rows | Set aside |" in markdown.output, markdown.output
    assert "| t | 2 | 1 |" in markdown.output
    html = runner.invoke(app, ["report", "render", "ev.json", "--format", "html", "-o", "r.html"])
    assert html.exit_code == 0, html.output
    page = Path("r.html").read_text(encoding="utf-8")
    assert "<th>Set aside</th>" in page and "<td>t</td><td>2</td><td>1</td>" in page
    assert BAD not in shown.output + markdown.output + page


def test_a_run_folder_names_the_file_where_it_lies() -> None:
    assert runner.invoke(app, ["project", "new", "."]).exit_code == 0
    folder = Path("pipelines/p")
    folder.mkdir(parents=True)
    _pipeline(ONE_BAD, ["v"])
    Path("in.csv").rename(folder / "in.csv")
    Path("p.yaml").rename(folder / "pipeline.yaml")
    result = runner.invoke(app, ["run", "p", "--json"])
    assert result.exit_code == 0, result.output
    (table,) = json.loads(result.stdout)["tables"]
    assert Path(table["quarantine_file"]).is_file()
    assert Path(table["quarantine_file"]).parent == Path(table["path"]).parent


def test_a_run_that_sets_nothing_aside_says_nothing_of_it() -> None:
    _pipeline("v\n2020-01-02\n", ["v"])
    result = _run("--evidence-out", "ev.json", "--json")
    (table,) = json.loads(result.stdout)["tables"]
    assert not {"quarantined_rows", "quarantine_file"} & set(table)
    assert "set aside" not in _run().output
    assert "quarantin" not in Path("ev.json").read_text(encoding="utf-8")
    assert "Set aside" not in runner.invoke(app, ["report", "show", "ev.json"]).output
