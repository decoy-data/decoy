"""A run says how many rows its quarantine took: card, `--json`, evidence and both reports."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
import yaml
from typer.testing import CliRunner, Result

from decoy.__main__ import app
from decoy.cli.exit_codes import EXIT_FINDINGS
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


def _pipeline(rows: str, columns: list[str], **extra: object) -> str:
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


def _run(*args: str) -> Result:
    result = runner.invoke(app, ["run", "p.yaml", *args])
    assert result.exit_code == 0, result.output
    return result


def _said(result: Result) -> str:
    return result.stdout + result.stderr


def test_the_card_names_the_table_the_count_and_the_file() -> None:
    _pipeline(ONE_BAD, ["v"])
    result = _run()
    lines = [line.strip() for line in result.output.splitlines()]
    (line,) = [line for line in lines if line.startswith("1 row set aside: ")]
    assert Path(line.split(": ", 1)[1]).is_file() and line.endswith("q.jsonl"), result.output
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
    assert Path(table["quarantine_file"]).name == "q.jsonl"
    assert Path(table["quarantine_file"]).is_file()
    evidence = json.loads(Path("ev.json").read_text(encoding="utf-8"))
    (warning,) = [w for w in evidence["warnings"] if w["code"] == "rows_quarantined"]
    detail = warning["detail"]
    assert (detail["at"], detail["table"], detail["rows"], detail["file"]) == (
        0,
        "t",
        1,
        "published",
    )
    assert Path(detail["path"]).name == "q.jsonl"
    assert table["quarantine_file_state"] == "published"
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
    markdown = runner.invoke(
        app, ["report", "render", "ev.json", "--format", "markdown", "-o", "r.md"]
    )
    assert markdown.exit_code == 0, markdown.output
    text = Path("r.md").read_text(encoding="utf-8")
    assert "| Table | Rows | Set aside |" in text and "| t | 2 | 1 |" in text, text
    html = runner.invoke(app, ["report", "render", "ev.json", "--format", "html", "-o", "r.html"])
    assert html.exit_code == 0, html.output
    page = Path("r.html").read_text(encoding="utf-8")
    assert "<th>Set aside</th>" in page and "<td>t</td><td>2</td><td>1</td>" in page
    assert BAD not in shown.output + text + page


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


@pytest.mark.parametrize(("pointer", "said"), [(True, "withheld"), (False, "written")])
def test_a_withheld_run_names_no_quarantine_file(
    monkeypatch: pytest.MonkeyPatch, pointer: bool, said: str
) -> None:
    """The quarantine file is dropped whenever the run holds its output back, also where a table
    was in place before the check settled (a host without the `LATEST` pointer)."""
    if not pointer:
        monkeypatch.setattr("decoy.cli.io._pointer._pointer_supported", lambda: False)
    assert runner.invoke(app, ["project", "new", "."]).exit_code == 0
    folder = Path("pipelines/p")
    folder.mkdir(parents=True)
    leaky = {"strategy": "truncate", "namespace": "code", "provider_config": {"length": 3}}
    _pipeline(
        f"v,code\n2020-01-02,AAAAA\n2020-01-03,AAA\n{BAD},BBBBB\n",
        ["v"],
        tables=[{"name": "t", "columns": [_shift("v"), {"name": "code", **leaky}]}],
        post_scan={"integrity": True},
    )
    Path("in.csv").rename(folder / "in.csv")
    Path("p.yaml").rename(folder / "pipeline.yaml")

    result = runner.invoke(app, ["run", "p", "--check-output-enforce"])

    assert result.exit_code == EXIT_FINDINGS, result.output
    text = " ".join(result.output.split())
    assert f"outputs were {said}" in text, result.output
    assert "1 row set aside: the quarantine file was not kept" in text, result.output
    assert list(Path().rglob("q.jsonl")) == []
    assert BAD not in _said(result)


SECRET = "F05SECRET"


def test_a_password_in_the_quarantine_path_reaches_no_text() -> None:
    _pipeline(
        ONE_BAD,
        ["v"],
        quarantine={
            "enabled": True,
            "output_path": f"d/https://user:{SECRET}@host/q.jsonl",
            "triggers": ["format_error", "mask_error"],
        },
    )
    seen = []
    for extra in ([], ["--json"], ["--evidence-out", "ev.json"]):
        seen.append(_said(_run(*extra)))
    seen.append(Path("ev.json").read_text(encoding="utf-8"))
    seen.append(_said(runner.invoke(app, ["report", "show", "ev.json"])))
    assert not [text for text in seen if SECRET in text]


def test_an_uncertain_commit_says_the_file_may_exist() -> None:
    from unittest import mock

    from decoy_engine.publication import LocalPointerStore

    assert runner.invoke(app, ["project", "new", "."]).exit_code == 0
    folder = Path("pipelines/p")
    folder.mkdir(parents=True)
    _pipeline(ONE_BAD, ["v"])
    Path("in.csv").rename(folder / "in.csv")
    Path("p.yaml").rename(folder / "pipeline.yaml")
    real = LocalPointerStore.replace_if

    def replace_then_doubt(self, expected, payload):
        real(self, expected, payload)
        return "uncertain"

    with mock.patch.object(LocalPointerStore, "replace_if", replace_then_doubt):
        card = runner.invoke(app, ["run", "p"])
        document = runner.invoke(app, ["run", "p", "--json"])

    text = " ".join(card.output.split())
    assert "the quarantine file may exist" in text and "not kept" not in text, card.output
    payload = json.loads(document.stdout[document.stdout.index("{") :])
    assert payload["tables"][0]["quarantine_file_state"] == "uncertain"
    assert payload["tables"][0]["quarantine_file"] is None  # as the table paths of such a run


def test_a_failure_after_publication_names_the_quarantine_file(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """On a host without the `LATEST` pointer the outputs are published before the evidence."""
    from unittest import mock

    from decoy._atomic import AtomicWriteError

    monkeypatch.setattr("decoy.cli.io._pointer._pointer_supported", lambda: False)
    assert runner.invoke(app, ["project", "new", "."]).exit_code == 0
    folder = Path("pipelines/p")
    folder.mkdir(parents=True)
    _pipeline(ONE_BAD, ["v"])
    Path("in.csv").rename(folder / "in.csv")
    Path("p.yaml").rename(folder / "pipeline.yaml")
    refuse = AtomicWriteError("atomic.write_failed", 28)
    with mock.patch("decoy.cli.run._evidence._put", side_effect=refuse):
        result = runner.invoke(app, ["run", "p", "--json", "--evidence-out", "ev.json"])

    assert result.exit_code == 3, result.output
    (kept,) = list(Path("out").rglob("q.jsonl"))
    (entry,) = json.loads(result.stdout[result.stdout.index("{") :])["quarantine"]
    assert (entry["table"], entry["rows"], entry["file"]) == ("t", 1, "published")
    assert entry["path"].endswith(kept.name)


def test_a_findings_run_names_the_file_below_the_pipeline_folder() -> None:
    """A fixed folder keeps its output when the check fails, and the card is restricted."""
    leaky = {"strategy": "truncate", "namespace": "code", "provider_config": {"length": 3}}
    _pipeline(
        f"v,code\n2020-01-02,AAAAA\n2020-01-03,AAA\n{BAD},BBBBB\n",
        ["v"],
        tables=[{"name": "t", "columns": [_shift("v"), {"name": "code", **leaky}]}],
        targets={"t": {"type": "file", "format": "csv", "path": str(Path("o.csv").resolve())}},
        quarantine={
            "enabled": True,
            "output_path": str(Path("review/bad/q.jsonl").resolve()),
            "triggers": ["format_error", "mask_error"],
        },
    )
    result = runner.invoke(app, ["run", "p.yaml", "--check-output-enforce"])
    assert result.exit_code == EXIT_FINDINGS, result.output
    assert Path("review/bad/q.jsonl").is_file()
    assert "1 row set aside: review/bad/q.jsonl" in result.output, result.output


def _manifest(*details: dict, tables: tuple[str, ...] = ("a", "b")) -> dict:
    warnings = [
        {"code": "rows_quarantined", "provider": None, "column": None, "detail": d} for d in details
    ]
    counts = {name: 2 + i for i, name in enumerate(tables)}
    return {"schema_version": "cli-evidence/v1", "row_counts": counts, "warnings": warnings}


def test_two_tables_that_display_alike_keep_their_own_counts() -> None:
    from decoy.cli.report._markdown import render_markdown

    names = ("https://u:p@host/x", "https://v:q@host/x")
    manifest = _manifest(
        {"at": 0, "table": "x", "rows": 1, "file": "published"},
        {"at": 1, "table": "x", "rows": 7, "file": "published"},
        tables=names,
    )
    text = render_markdown(manifest)
    rows = [line for line in text.splitlines() if line.startswith("| https://")]
    assert [row.split("|")[2:4] for row in rows] == [[" 2 ", " 1 "], [" 3 ", " 7 "]], text


@pytest.mark.parametrize(
    "details",
    [
        ({"at": 0, "table": "a", "rows": -1},),
        ({"at": 0, "table": "a", "rows": 0},),
        ({"at": 0, "table": "a", "rows": True},),
        ({"at": 0, "table": "a", "rows": "999"},),
        ({"at": 0, "table": "a"},),
        ({"at": 9, "table": "a", "rows": 999},),
        ({"at": 0, "table": "a", "rows": 999}, {"at": 0, "table": "a", "rows": 999}),
    ],
    ids=["negative", "zero", "boolean", "text", "missing", "no-such-table", "twice"],
)
def test_a_warning_with_no_usable_count_gives_none(details: tuple) -> None:
    from decoy.cli.report._markdown import render_markdown

    text = render_markdown(_manifest(*details))
    assert "Set aside" not in text and "999" not in text, text
    assert "rows_quarantined" in text  # still listed as a warning
