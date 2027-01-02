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
ONE = "1 row of table t was set aside and is not in the output."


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


def test_the_card_says_the_count_and_names_no_place() -> None:
    _pipeline(ONE_BAD, ["v"])
    result = _run()
    assert _line(result) == ONE
    assert "quarantine file" not in result.output and BAD not in _said(result)


def test_two_bad_columns_in_one_row_set_one_row_aside() -> None:
    _pipeline(f"v,w\n2020-01-02,2020-01-02\n{BAD},{BAD_2}\n", ["v", "w"])
    assert ONE in _run().output


def test_rows_a_validator_refuses_are_counted() -> None:
    _pipeline(
        "v\n2020-01-02\n2020-01-03\n2020-01-04\n",
        ["v"],
        validators=[{"name": "regex_match", "columns": {"t": ["v"]}, "params": {"pattern": "^zz"}}],
        quarantine={"enabled": True, "output_path": "q.jsonl", "triggers": ["validation_fail"]},
    )
    assert "3 rows of table t were set aside and are not in the output." in _run().output


def test_json_and_the_evidence_file_carry_the_same_count() -> None:
    _pipeline(ONE_BAD, ["v"])
    result = _run("--json", "--evidence-out", "ev.json", "--result", "r.json")
    (table,) = json.loads(result.stdout)["tables"]
    assert table["quarantined_rows"] == 1
    evidence = json.loads(Path("ev.json").read_text(encoding="utf-8"))
    (warning,) = [w for w in evidence["warnings"] if w["code"] == "rows_quarantined"]
    assert warning["detail"] == {"at": 0, "rows": 1}
    assert not [key for key in table if key.startswith("quarantine_file")]
    assert [t["row_errors"] for t in json.loads(Path("r.json").read_text())["tables"]] == [1]
    for text in (_said(result), Path("ev.json").read_text(), Path("r.json").read_text()):
        assert BAD not in text
    checked = runner.invoke(app, ["report", "verify", "ev.json"])
    assert checked.exit_code == 0, checked.output


def test_report_show_and_render_show_the_count() -> None:
    _pipeline(ONE_BAD, ["v"])
    _run("--evidence-out", "ev.json")
    shown = runner.invoke(app, ["report", "show", "ev.json"])
    assert "Set aside" in shown.output and ONE in shown.output, shown.output
    markdown = runner.invoke(
        app, ["report", "render", "ev.json", "--format", "markdown", "-o", "r.md"]
    )
    assert markdown.exit_code == 0, markdown.output
    text = Path("r.md").read_text(encoding="utf-8")
    assert "| Table | Rows | Set aside |" in text and "| t | 2 | 1 |" in text, text
    assert ONE in text and "quarantine file" not in text
    html = runner.invoke(app, ["report", "render", "ev.json", "--format", "html", "-o", "r.html"])
    assert html.exit_code == 0, html.output
    page = Path("r.html").read_text(encoding="utf-8")
    assert "<th>Set aside</th>" in page and "<td>t</td><td>2</td><td>1</td>" in page
    assert ONE in page and "quarantine file" not in page
    assert BAD not in shown.output + text + page


def test_a_run_that_sets_nothing_aside_says_nothing_of_it() -> None:
    _pipeline("v\n2020-01-02\n", ["v"])
    result = _run("--evidence-out", "ev.json", "--json")
    (table,) = json.loads(result.stdout)["tables"]
    assert not {"quarantined_rows", "quarantine_file"} & set(table)
    assert "set aside" not in _run().output
    assert "quarantin" not in Path("ev.json").read_text(encoding="utf-8")
    assert "Set aside" not in runner.invoke(app, ["report", "show", "ev.json"]).output


@pytest.mark.parametrize(("pointer", "said"), [(True, "withheld"), (False, "written")])
def _project(monkeypatch: pytest.MonkeyPatch, rows: str, pointer: bool, **extra: object) -> None:
    """A run folder project `p`; without the pointer the run delivers in place."""
    if not pointer:
        monkeypatch.setattr("decoy.cli.io._pointer._pointer_supported", lambda: False)
    assert runner.invoke(app, ["project", "new", "."]).exit_code == 0
    folder = Path("pipelines/p")
    folder.mkdir(parents=True)
    _pipeline(rows, ["v"], **extra)
    Path("in.csv").rename(folder / "in.csv")
    Path("p.yaml").rename(folder / "pipeline.yaml")


def _line(result: Result) -> str:
    (line,) = [x.strip() for x in result.output.splitlines() if "set aside" in x]
    return line


@pytest.mark.parametrize("pointer", [True, False])
def test_a_withheld_run_says_the_count_and_nothing_of_the_file(
    monkeypatch: pytest.MonkeyPatch, pointer: bool
) -> None:
    leaky = {"strategy": "truncate", "namespace": "code", "provider_config": {"length": 3}}
    tables = [{"name": "t", "columns": [_shift("v"), {"name": "code", **leaky}]}]
    rows = f"v,code\n2020-01-02,AAAAA\n2020-01-03,AAA\n{BAD},BBBBB\n"
    _project(monkeypatch, rows, pointer, tables=tables, post_scan={"integrity": True})

    result = runner.invoke(app, ["run", "p", "--check-output-enforce"])

    assert result.exit_code == EXIT_FINDINGS, result.output
    assert _line(result) == ONE
    assert "quarantine file" not in result.output
    assert BAD not in _said(result)


def test_a_failure_right_after_the_engine_returns_holds_the_count() -> None:
    from unittest import mock

    _pipeline(ONE_BAD, ["v"])
    boom = "decoy.cli.io._delivery.DeliverySink.settle_quarantine"  # the first step after it
    with mock.patch(boom, side_effect=RuntimeError("boom")):
        result = runner.invoke(app, ["run", "p.yaml", "--json"])

    assert result.exit_code == 3, result.output
    document = json.loads(result.stdout[result.stdout.index("{") :])
    assert document["quarantine"] == [{"table": "t", "rows": 1}]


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


def test_an_uncertain_commit_says_the_count_and_nothing_of_the_file(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from unittest import mock

    from decoy_engine.publication import LocalPointerStore

    _project(monkeypatch, ONE_BAD, pointer=True)
    real = LocalPointerStore.replace_if

    def replace_then_doubt(self, expected, payload):
        real(self, expected, payload)
        return "uncertain"

    with mock.patch.object(LocalPointerStore, "replace_if", replace_then_doubt):
        card = runner.invoke(app, ["run", "p"])
        document = runner.invoke(app, ["run", "p", "--json"])

    assert _line(card) == ONE
    assert "quarantine file" not in card.output, card.output
    payload = json.loads(document.stdout[document.stdout.index("{") :])
    assert payload["tables"][0]["quarantined_rows"] == 1


def test_a_failure_after_publication_holds_the_count(monkeypatch: pytest.MonkeyPatch) -> None:
    """On a host without the `LATEST` pointer the outputs are published before the evidence."""
    from unittest import mock

    from decoy._atomic import AtomicWriteError

    _project(monkeypatch, ONE_BAD, pointer=False)
    refuse = AtomicWriteError("atomic.write_failed", 28)
    with mock.patch("decoy.cli.run._evidence._put", side_effect=refuse):
        result = runner.invoke(app, ["run", "p", "--json", "--evidence-out", "ev.json"])

    assert result.exit_code == 3, result.output
    document = json.loads(result.stdout[result.stdout.index("{") :])
    assert document["quarantine"] == [{"table": "t", "rows": 1}]


def test_a_findings_run_that_delivered_names_no_place() -> None:
    """A fixed folder keeps its output when the check fails."""
    leaky = {"strategy": "truncate", "namespace": "code", "provider_config": {"length": 3}}
    _pipeline(
        f"v,code\n2020-01-02,AAAAA\n2020-01-03,AAA\n{BAD},BBBBB\n",
        ["v"],
        tables=[{"name": "t", "columns": [_shift("v"), {"name": "code", **leaky}]}],
    )
    args = ["run", "p.yaml", "--check-output-enforce", "--out-dir", "built"]
    result = runner.invoke(app, args)
    assert result.exit_code == EXIT_FINDINGS, result.output
    assert _line(result) == ONE
    assert "quarantine file" not in result.output


@pytest.mark.parametrize("flags", [[], ["--json"]], ids=["terminal", "json"])
def test_a_delivery_that_delivers_nothing_still_says_the_count(
    monkeypatch: pytest.MonkeyPatch, flags: list[str]
) -> None:
    from unittest import mock

    from decoy_engine.publication import LocalPointerStore

    _project(monkeypatch, ONE_BAD, pointer=True)
    with mock.patch.object(LocalPointerStore, "replace_if", lambda *_a: "conflict"):
        result = runner.invoke(app, ["run", "p", *flags])

    assert result.exit_code == 3, result.output
    assert "nothing was delivered" in _said(result), result.output
    if flags:
        document = json.loads(result.stdout[result.stdout.index("{") :])
        assert document["quarantine"] == [{"table": "t", "rows": 1}]
    else:
        assert ONE in result.stderr.splitlines(), result.stderr


def test_a_report_file_named_like_the_table_keeps_the_count() -> None:
    _pipeline(ONE_BAD, ["v"])
    _run("--evidence-out", "ev.json")
    args = ["report", "render", "ev.json", "--format", "markdown", "-o", "t.md"]
    assert runner.invoke(app, args).exit_code == 0
    assert "| t | 2 | 1 |" in Path("t.md").read_text(encoding="utf-8")


@pytest.mark.parametrize(
    "detail",
    [
        {"at": 0, "table": "t", "rows": SECRET},
        {"at": 0, "table": f"https://u:{SECRET}@host/x", "rows": 1},
        {"at": 0, "table": "t", "rows": 1, "path": f"q.jsonl?token={SECRET}"},
        {"at": 0, "table": "t", "rows": 1, "extra": SECRET},
    ],
    ids=["rows", "table", "path", "extra"],
)
def test_reports_print_only_the_checked_fields_of_the_warning(detail: dict) -> None:
    _pipeline(ONE_BAD, ["v"])
    _run("--evidence-out", "ev.json")
    evidence = json.loads(Path("ev.json").read_text(encoding="utf-8"))
    for warning in evidence["warnings"]:
        warning.update(detail=detail, provider=SECRET, column=SECRET)
    Path("bad.json").write_text(json.dumps(evidence), encoding="utf-8")
    seen = [
        _said(runner.invoke(app, ["report", "show", "bad.json", *extra]))
        for extra in ([], ["--json"])
    ]
    for kind in ("markdown", "html"):
        args = ["report", "render", "bad.json", "--format", kind, "-o", f"r.{kind}"]
        assert runner.invoke(app, args).exit_code == 0
        seen.append(Path(f"r.{kind}").read_text(encoding="utf-8"))
    assert not [text for text in seen if SECRET in text], seen


def _manifest(*details: dict, tables: tuple[str, ...] = ("a", "b")) -> dict:
    warnings = [
        {"code": "rows_quarantined", "provider": None, "column": None, "detail": d} for d in details
    ]
    counts = {name: 2 + i for i, name in enumerate(tables)}
    return {"schema_version": "cli-evidence/v1", "row_counts": counts, "warnings": warnings}


def _count_rows(text: str) -> list[list[str]]:
    """The body of the row count table of a markdown report."""
    lines = text.split("## Row Counts")[1].strip().split("\n\n")[0].splitlines()[2:]
    return [[cell.strip() for cell in line.split("|")[1:-1]] for line in lines]


def test_two_tables_that_display_alike_keep_their_own_counts() -> None:
    from decoy.cli.manifest import quarantine_warning
    from decoy.cli.report._markdown import render_markdown

    names = ["https://u:p@host/x", "https://v:q@host/x"]
    manifest = _manifest(tables=tuple(names))
    manifest["warnings"] = [
        quarantine_warning(names, names[0], 1),
        quarantine_warning(names, names[1], 7),
    ]
    text = render_markdown(manifest)
    assert [row[1:] for row in _count_rows(text)] == [["2", "1"], ["3", "7"]], text
    assert ":p@" not in text and ":q@" not in text


def test_the_stored_warning_holds_no_table_name() -> None:
    from decoy.cli.manifest import quarantine_warning

    name = f"https://u:{SECRET}@host/x"
    assert quarantine_warning([name], name, 2)["detail"] == {"at": 0, "rows": 2}


@pytest.mark.parametrize(
    ("details", "shown"),
    [
        (({"at": 0, "rows": -1},), ["unknown", "0"]),
        (({"at": 0, "rows": 0},), ["unknown", "0"]),
        (({"at": 0, "rows": True},), ["unknown", "0"]),
        (({"at": 0, "rows": "999"},), ["unknown", "0"]),
        (({"at": 0},), ["unknown", "0"]),
        (({"at": True, "rows": 999},), ["unknown", "unknown"]),
        (({"rows": 999},), ["unknown", "unknown"]),
        (({"at": 0, "rows": 999}, {"at": 0, "rows": 998}), ["unknown", "0"]),
        (({"at": 0, "rows": 999}, {"at": 0, "rows": "x"}), ["unknown", "0"]),
        (({"at": 0, "rows": 4},) * 2, ["4", "0"]),
    ],
    ids=[
        "negative",
        "zero",
        "boolean",
        "text",
        "missing",
        "bool-place",
        "no-place",
        "two-counts",
        "one-unsound",
        "said-twice",
    ],
)
def test_the_entries_are_decided_once_for_every_place(details: tuple, shown: list[str]) -> None:
    from decoy.cli.report._markdown import render_markdown

    text = render_markdown(_manifest(*details))
    assert [row[2] for row in _count_rows(text)] == shown, text
    listed = [line for line in text.splitlines() if "| rows_quarantined |" in line]
    assert len(listed) == len(details), text
    if "unknown" in shown:
        assert all("unknown" in line and "999" not in line for line in listed), listed
        assert "999" not in text


UNLISTED = "a table that is not listed"


def test_a_place_the_manifest_does_not_list_is_never_read_as_a_table() -> None:
    """The one table is named like a place label; the entry speaks of a second place."""
    from decoy.cli.report._markdown import render_markdown

    text = render_markdown(_manifest({"at": 1, "rows": 7}, tables=("table 2",)))
    assert _count_rows(text) == [["table 2", "2", "0"], [UNLISTED, "", "7"]], text
    said = [line for line in text.splitlines() if "set aside and" in line]
    assert said == [f"7 rows of {UNLISTED} were set aside and are not in the output."], text


@pytest.mark.parametrize("rows", [0, -1, True, 1.0])
def test_the_writer_refuses_a_count_that_is_no_row_count(rows: object) -> None:
    from decoy.cli.manifest import quarantine_warning

    with pytest.raises(ValueError):
        quarantine_warning(["a"], "a", rows)  # type: ignore[arg-type]


COUNTED = {"code": "rows_quarantined", "table": "t", "column": None, "count": 1}


@pytest.mark.parametrize("delivers", [True, False], ids=["delivered", "nothing-delivered"])
def test_the_run_result_counts_the_rows_among_its_warnings(
    monkeypatch: pytest.MonkeyPatch, delivers: bool
) -> None:
    from unittest import mock

    from decoy_engine.publication import LocalPointerStore

    _project(monkeypatch, ONE_BAD, pointer=True)
    args = ["run", "p", "--json", "--result", "r.json"]
    if delivers:
        result = runner.invoke(app, args)
    else:
        with mock.patch.object(LocalPointerStore, "replace_if", lambda *_a: "conflict"):
            result = runner.invoke(app, args)

    assert result.exit_code == (0 if delivers else 3), result.output
    document = json.loads(result.stdout[result.stdout.index("{") :])
    # A run that ends in an error is restricted: its result names no table.
    counted = COUNTED if delivers else {**COUNTED, "table": None}
    assert counted in document["result"]["warnings"], document["result"]["warnings"]
    assert counted in json.loads(Path("r.json").read_text(encoding="utf-8"))["warnings"]
    if not delivers:
        assert document["code"] and document["quarantine"] == [{"table": "t", "rows": 1}]


def test_the_count_per_table_is_the_engines_own() -> None:
    """The run counts nothing itself: what the engine's summary says per table is what is shown."""
    from types import SimpleNamespace

    from decoy.cli.run._outputs import rows_set_aside

    def finished(quarantine: object) -> SimpleNamespace:
        return SimpleNamespace(quality_metrics={"quarantine": quarantine}, row_errors=())

    summary = {"total_quarantined": 3, "rows_by_table": {"a": 2, "b": 1}}
    assert rows_set_aside(finished(summary)) == {"a": 2, "b": 1}
    assert rows_set_aside(finished({"total_quarantined": 0, "rows_by_table": {}})) == {}
    assert rows_set_aside(SimpleNamespace(quality_metrics={}, row_errors=())) == {}


def test_a_summary_with_rows_removed_and_no_table_counts_is_an_error() -> None:
    from types import SimpleNamespace

    from decoy.cli.run._outputs import rows_set_aside

    broken = SimpleNamespace(quality_metrics={"quarantine": {"total_quarantined": 2}})
    with pytest.raises(KeyError):
        rows_set_aside(broken)
