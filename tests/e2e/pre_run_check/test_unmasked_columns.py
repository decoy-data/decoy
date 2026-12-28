"""PRE-RUN-CHECK: `decoy run` and `decoy validate` name the unmasked sensitive columns.

The expectations are the promise: a short block on stderr when a sensitive column is not fully
masked, nothing when none is, the same answer in `--json`, no value from the data, and no change
to exit codes or output.
"""

from __future__ import annotations

import json
import logging
import re
from pathlib import Path
from unittest import mock

import pandas as pd
import pytest
import yaml
from typer.testing import CliRunner

from decoy.__main__ import app
from tests.csv_sources import csv_source
from tests.keyed_secret import TEST_MASK_SECRET, TEST_MASK_SECRET_ENV

runner = CliRunner()
ROWS = 30
SSNS = [f"{501 + i}-22-{3000 + i}" for i in range(ROWS)]
EMAILS = [f"user{i}@realmail.com" for i in range(ROWS)]
CARDS = ["4111111111111111", "4012888888881881", "5555555555554444", "5105105105105100"]
FRAME = pd.DataFrame(
    {
        "ssn": SSNS,
        "email": EMAILS,
        "card": [CARDS[i % 4] for i in range(ROWS)],
        "country": ["US" if i % 2 else "DE" for i in range(ROWS)],
    }
)
VALUES = [*SSNS, *EMAILS, *CARDS]
HEAD = "not fully masked:"
FAILED_LINE = "the check before the run could not read the source"


@pytest.fixture(autouse=True)
def _env(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    monkeypatch.setenv(TEST_MASK_SECRET_ENV, TEST_MASK_SECRET)
    monkeypatch.delenv("DECOY_LIBRARY", raising=False)
    FRAME.to_csv(tmp_path / "people.csv", index=False)


def _rules(**changed: dict) -> list[dict]:
    rules = {name: {"name": name, "strategy": "passthrough"} for name in FRAME.columns}
    for name, rule in changed.items():
        rules[name] = {"name": name, **rule}
    return list(rules.values())


def _config(root: Path, *, columns: list[dict] | None = None, **extra: object) -> Path:
    raw = {
        "version": 2,
        "global_settings": {"seed": 7},
        "sources": {"people": csv_source(root / "people.csv")},
        "tables": [{"name": "people", "columns": columns or _rules()}],
        "targets": {"people": {"type": "file", "format": "csv", "path": str(root / "out.csv")}},
        **extra,
    }
    path = root / "pipeline.yaml"
    path.write_text(yaml.safe_dump(raw, sort_keys=False), encoding="utf-8")
    return path


def _cli(*args: object):
    result = runner.invoke(app, [str(a) for a in args])
    assert result.exception is None or isinstance(result.exception, SystemExit), result.exception
    return result


def _named(text: str) -> dict[str, str]:
    """`{column: line}` of the block, the columns in the order shown."""
    return dict(re.findall(r"^\s+people\.(\S+)\s+(.*)$", text, flags=re.MULTILINE))


def _doc(result) -> dict:
    return json.loads(result.stdout.strip().splitlines()[-1])


@pytest.mark.parametrize("command", ["run", "validate"])
def test_kept_columns_are_named_with_their_kinds(tmp_path: Path, command: str) -> None:
    result = _cli(command, _config(tmp_path))
    assert result.exit_code == 0, result.output
    assert f"3 sensitive-looking columns are {HEAD}" in result.stderr
    named = _named(result.stderr)
    assert sorted(named) == ["card", "email", "ssn"]
    assert "SSN" in named["ssn"] and "email address" in named["email"]
    assert "card number" in named["card"]
    assert all(line.endswith("stays unmasked") for line in named.values())
    assert HEAD not in result.stdout


def test_the_check_changes_no_output(tmp_path: Path) -> None:
    cfg = _config(tmp_path, columns=_rules(email={"strategy": "redact"}))
    assert _cli("run", cfg).exit_code == 0
    checked = (tmp_path / "out.csv").read_bytes()
    with mock.patch("decoy.cli.run._pre_scan.check_pre_scan", return_value=None):
        assert _cli("run", cfg).exit_code == 0
    assert (tmp_path / "out.csv").read_bytes() == checked


@pytest.mark.parametrize("command", ["run", "validate"])
def test_masked_columns_print_nothing(tmp_path: Path, command: str) -> None:
    masked = _rules(
        ssn={"strategy": "redact"}, email={"strategy": "redact"}, card={"strategy": "redact"}
    )
    result = _cli(command, _config(tmp_path, columns=masked))
    assert result.exit_code == 0, result.output
    assert HEAD not in result.output and "Pre-scan" not in result.output


def test_a_rule_with_when_is_masked_only_in_some_rows(tmp_path: Path) -> None:
    columns = _rules(
        ssn={"strategy": "redact"},
        card={"strategy": "redact"},
        email={"strategy": "redact", "when": "country == 'US'"},
    )
    result = _cli("run", _config(tmp_path, columns=columns))
    assert list(_named(result.stderr)) == ["email"]
    assert _named(result.stderr)["email"].endswith("masked only in some rows")


def test_validate_exits_zero_also_with_fail_on_warning(tmp_path: Path) -> None:
    result = _cli("validate", _config(tmp_path), "--fail-on-warning")
    assert result.exit_code == 0, result.output
    assert HEAD in result.stderr


@pytest.mark.parametrize("command", ["run", "validate"])
def test_a_written_block_that_would_fail_keeps_its_meaning(tmp_path: Path, command: str) -> None:
    result = _cli(command, _config(tmp_path, pre_scan={"on_findings": "fail"}))
    assert HEAD in result.stderr
    assert result.exit_code == (4 if command == "run" else 0), result.output
    assert (tmp_path / "out.csv").exists() is False


def _entries(stderr: str) -> list[dict]:
    """The YAML entries `validate` prints."""
    lines = [line.strip() for line in stderr.splitlines() if line.strip().startswith("- {")]
    return [yaml.safe_load(line)[0] for line in lines]


@pytest.mark.parametrize("integrity", [False, True])
def test_the_printed_entry_confirms_a_column_in_yaml(tmp_path: Path, integrity: bool) -> None:
    printed = _entries(_cli("validate", _config(tmp_path)).stderr)
    mine = [e for e in printed if e["column"] == "ssn"]
    assert mine and {e["strategy"] for e in mine} == {"passthrough"}
    post = {"dismissed": mine} | ({"integrity": True} if integrity else {})
    cfg = _config(tmp_path, post_scan=post)
    report_file = tmp_path / "report.json"
    for command in ("validate", "run"):
        flags = ["--integrity-out", report_file] if integrity and command == "run" else []
        result = _cli(command, cfg, *flags)
        assert result.exit_code == 0, result.output
        assert sorted(_named(result.stderr)) == ["card", "email"]
    if integrity:
        report = json.loads(report_file.read_text("utf-8"))
        rows = {r["column"]: r for r in report["residual_pii"]}
        assert rows["ssn"]["dismissed"] is True


KEEP_ALL = "keep ssn, email, card, country"
# The source column is dropped, and the new column of that name, made from the card column, has no
# rule.
NO_RULE = "drop ssn\n    ssn = card == country\n    keep email, card, country"


def _program(root: Path, statement: str = "", *, table: str = KEEP_ALL) -> Path:
    """A `.decoy` pipeline over people.csv with one pipeline statement and one table body."""
    path = root / "pipeline.decoy"
    path.write_text(
        f"decoy 1\n\npipeline {{\n  seed 7\n  {statement}\n"
        '  mask people from csv("people.csv", header: true) to csv("out.csv") {\n'
        f"    {table}\n  }}\n}}\n",
        encoding="utf-8",
    )
    return path


def _printed(stderr: str, column: str) -> str:
    """The one line `validate` prints to confirm `column`, as a user copies it."""
    (line,) = [x.strip() for x in stderr.splitlines() if f"column: {column}," in x]
    return line


def test_validate_says_where_an_entry_goes(tmp_path: Path) -> None:
    in_yaml = _cli("validate", _config(tmp_path)).stderr
    assert in_yaml.count("add its entry to the pipeline file under post_scan, dismissed.") == 1
    in_decoy = _cli("validate", _program(tmp_path)).stderr
    place = "add its entry to the pipeline file in scan after(dismissed: [...])."
    assert in_decoy.count(place) == 1


@pytest.mark.parametrize("command", ["run", "validate"])
@pytest.mark.parametrize("table", [KEEP_ALL, NO_RULE], ids=["kept", "no_rule"])
def test_one_pasted_entry_confirms_one_column_in_decoy(
    tmp_path: Path, command: str, table: str
) -> None:
    entry = _printed(_cli("validate", _program(tmp_path, table=table)).stderr, "ssn")
    assert ("strategy: passthrough" in entry) is (table == KEEP_ALL)
    program = _program(tmp_path, f"scan after(dismissed: [{entry}])", table=table)
    result = _cli(command, program)
    assert result.exit_code == 0, result.output
    assert sorted(_named(result.stderr)) == ["card", "email"]


def test_an_entry_for_a_column_without_a_rule_survives_convert(tmp_path: Path) -> None:
    program = _program(tmp_path, table=NO_RULE)
    entry = _printed(_cli("validate", program).stderr, "ssn")
    program = _program(tmp_path, f"scan after(dismissed: [{entry}])", table=NO_RULE)
    as_yaml, back = tmp_path / "back.yaml", tmp_path / "back.decoy"
    assert _cli("convert", program, "-o", as_yaml).exit_code == 0
    in_yaml = _printed(_cli("validate", _without_dismissals(as_yaml)).stderr, "ssn")
    assert yaml.safe_load(as_yaml.read_text("utf-8"))["post_scan"]["dismissed"] == (
        yaml.safe_load(in_yaml)
    )
    assert _cli("convert", as_yaml, "-o", back).exit_code == 0
    assert entry in back.read_text("utf-8")
    for path in (as_yaml, back):
        assert sorted(_named(_cli("validate", path).stderr)) == ["card", "email"]


def _without_dismissals(path: Path) -> Path:
    raw = yaml.safe_load(path.read_text("utf-8"))
    del raw["post_scan"]
    bare = path.with_name("bare.yaml")
    bare.write_text(yaml.safe_dump(raw, sort_keys=False), encoding="utf-8")
    return bare


def test_an_entry_is_pasted_beside_an_existing_block_in_yaml(tmp_path: Path) -> None:
    stderr = _cli("validate", _config(tmp_path)).stderr
    first, second = _printed(stderr, "email"), _printed(stderr, "ssn")
    path = _config(tmp_path)
    block = f"post_scan:\n  integrity: true\n  dismissed:\n    {first}\n"
    base = path.read_text("utf-8")
    path.write_text(base + block, encoding="utf-8")
    assert sorted(_named(_cli("validate", path).stderr)) == ["card", "ssn"]
    path.write_text(f"{base}{block}    {second}\n", encoding="utf-8")
    _assert_confirmed_after_the_run_too(path, tmp_path)


def test_an_entry_is_pasted_beside_an_existing_block_in_decoy(tmp_path: Path) -> None:
    stderr = _cli("validate", _program(tmp_path)).stderr
    first, second = _printed(stderr, "email"), _printed(stderr, "ssn")
    path = _program(tmp_path, f"scan after(integrity: true, dismissed: [{first}])")
    assert sorted(_named(_cli("validate", path).stderr)) == ["card", "ssn"]
    path = _program(tmp_path, f"scan after(integrity: true, dismissed: [{first}, {second}])")
    _assert_confirmed_after_the_run_too(path, tmp_path)


def _assert_confirmed_after_the_run_too(path: Path, root: Path) -> None:
    """`integrity: true` still holds: the check after the run ran and read the entries."""
    report = root / "report.json"
    result = _cli("run", path, "--integrity-out", report)
    assert result.exit_code == 0, result.output
    assert list(_named(result.stderr)) == ["card"]
    rows = json.loads(report.read_text("utf-8"))["residual_pii"]
    assert {r["column"] for r in rows if r["dismissed"]} == {"email", "ssn"}


ODD_NAMES = ["contact:rocket:", "[bold]mail[/bold]", 'it\'s "x"', "caf\u00e9", "a\u202eb", "null"]


@pytest.mark.parametrize("form", ["yaml", "decoy"])
@pytest.mark.parametrize("name", ODD_NAMES)
def test_a_pasted_entry_holds_the_name_of_the_json_finding(
    tmp_path: Path, form: str, name: str
) -> None:
    pd.DataFrame({name: EMAILS}).to_csv(tmp_path / "people.csv", index=False)
    quoted = "keep '" + name.replace("'", "''") + "'"
    if form == "decoy":
        path = _program(tmp_path, table=quoted)
    else:
        path = _config(tmp_path, columns=[{"name": name, "strategy": "passthrough"}])
    result = _cli("validate", path)
    (entry,) = [x.strip() for x in result.stderr.splitlines() if "detector_id: email" in x]
    assert entry.isprintable()
    (finding,) = _doc(_cli("validate", path, "--json"))["pre_scan"]["findings"]
    assert finding["column"] == name
    if form == "decoy":
        path = _program(tmp_path, f"scan after(dismissed: [{entry}])", table=quoted)
    else:
        assert yaml.safe_load(entry)[0]["column"] == name
        with path.open("a", encoding="utf-8") as file:
            file.write(f"post_scan:\n  dismissed:\n    {entry}\n")
    assert HEAD not in _cli("validate", path).stderr


def test_a_column_with_two_kinds_has_an_entry_for_each(tmp_path: Path) -> None:
    names = ["Anna", "Maria", "James", "Peter", "Laura", "David"] * 5
    pd.DataFrame({"first_name": names}).to_csv(tmp_path / "people.csv", index=False)
    program = _program(tmp_path, table="keep first_name")
    line = _printed(_cli("validate", program).stderr, "first_name")
    assert line.count("detector_id: ") == 2
    program = _program(tmp_path, f"scan after(dismissed: [{line}])", table="keep first_name")
    assert HEAD not in _cli("validate", program).stderr
    cfg = _config(tmp_path, columns=[{"name": "first_name", "strategy": "passthrough"}])
    assert len(_entries(_cli("validate", cfg).stderr)) == 2


@pytest.mark.parametrize("name", ODD_NAMES[:2])
def test_the_list_shows_a_name_as_it_is(tmp_path: Path, name: str) -> None:
    pd.DataFrame({name: EMAILS}).to_csv(tmp_path / "people.csv", index=False)
    cfg = _config(tmp_path, columns=[{"name": name, "strategy": "passthrough"}])
    for command in ("run", "validate"):
        assert f"  people.{name}  email address" in _cli(command, cfg).stderr


def test_a_confirmation_holds_when_a_rule_with_when_takes_over_part(tmp_path: Path) -> None:
    printed = _entries(_cli("validate", _config(tmp_path)).stderr)
    columns = _rules(ssn={"strategy": "redact", "when": "country == 'US'"})
    cfg = _config(tmp_path, columns=columns, post_scan={"dismissed": printed})
    assert HEAD not in _cli("run", cfg).stderr
    other = [{**e, "strategy": "redact"} for e in printed]
    cfg = _config(tmp_path, columns=columns, post_scan={"dismissed": other})
    assert sorted(_named(_cli("run", cfg).stderr)) == ["card", "email", "ssn"]


@pytest.mark.parametrize("command", ["run", "validate"])
def test_quiet_prints_nothing(tmp_path: Path, command: str) -> None:
    result = _cli(command, _config(tmp_path), "--quiet")
    assert result.exit_code == 0 and result.stderr == "", result.output


@pytest.mark.parametrize("command", ["run", "validate"])
def test_json_gives_the_findings_as_fields(tmp_path: Path, command: str) -> None:
    result = _cli(command, _config(tmp_path), "--json")
    assert result.exit_code == 0 and result.stderr == "", result.output
    member = _doc(result)["pre_scan"]
    assert member["status"] == "warned"
    found = {f["column"]: f for f in member["findings"]}
    assert sorted(found) == ["card", "email", "ssn"]
    ssn = found["ssn"]
    assert (ssn["table"], ssn["partial"], ssn["strategy"]) == ("people", False, "passthrough")
    assert ssn["confirm_strategy"] == "passthrough"
    assert {"detector_id": "ssn", "source": "regex"}.items() <= ssn["kinds"][0].items()


def test_the_run_result_holds_the_check(tmp_path: Path) -> None:
    out = tmp_path / "result.json"
    assert _cli("run", _config(tmp_path), "--result", out).exit_code == 0
    (check,) = json.loads(out.read_text("utf-8"))["checks"]
    assert (check["id"], check["status"], check["blocking"]) == ("pre_scan", "warned", False)


@pytest.mark.parametrize("command", ["run", "validate"])
def test_a_scan_that_fails_says_one_line_and_goes_on(tmp_path: Path, command: str) -> None:
    cfg = _config(tmp_path)
    with mock.patch("decoy.cli.scanning.scan_descriptors", side_effect=RuntimeError(SSNS[0])):
        result = _cli(command, cfg)
        document = _doc(_cli(command, cfg, "--json"))
    assert result.exit_code == 0, result.output
    assert result.stderr.count(FAILED_LINE) == 1
    assert HEAD not in result.stderr and SSNS[0] not in result.output
    assert document["pre_scan"]["status"] == "not_run"
    assert "Pre-scan" not in result.output and "not_run" not in result.output
    if command == "run":
        assert (tmp_path / "out.csv").exists()


@pytest.mark.parametrize("command", ["run", "validate"])
def test_no_value_is_shown_or_logged(
    tmp_path: Path, command: str, caplog: pytest.LogCaptureFixture
) -> None:
    cfg = _config(tmp_path)
    with caplog.at_level(logging.DEBUG):
        shown = [_cli(command, cfg, *flags).output for flags in ([], ["--json"], ["-v"])]
    text = "".join(shown) + caplog.text
    assert not [v for v in VALUES if v in text]


@pytest.mark.parametrize("command", ["run", "validate"])
def test_a_headerless_file_declared_with_a_header_names_the_table(
    tmp_path: Path, command: str
) -> None:
    FRAME.to_csv(tmp_path / "people.csv", index=False, header=False)
    first = [SSNS[0], EMAILS[0], CARDS[0]]
    columns = [{"name": v, "strategy": "passthrough"} for v in [*first, "DE"]]
    result = _cli(command, _config(tmp_path, columns=columns))
    assert result.exit_code == 0, result.output
    assert "people was not checked" in result.stderr
    assert "unmasked)" not in result.stdout  # the card counts columns, and this names a table
    assert not [v for v in VALUES if v in result.stderr]


def test_more_than_ten_columns_are_counted(tmp_path: Path) -> None:
    wide = pd.DataFrame({f"ssn_{i:02}": SSNS for i in range(13)})
    wide.to_csv(tmp_path / "people.csv", index=False)
    columns = [{"name": c, "strategy": "passthrough"} for c in wide.columns]
    for command in ("run", "validate"):
        result = _cli(command, _config(tmp_path, columns=columns))
        assert "13 sensitive-looking columns" in result.stderr
        assert len(_named(result.stderr)) == 10
        assert "and 3 more" in result.stderr


def _block(stderr: str) -> str:
    start = stderr.index("notice:")
    lines = stderr[start:].splitlines()
    return "\n".join(line for line in lines if line.startswith(("notice:", "  people.")))


def test_every_source_form_gives_the_same_block(tmp_path: Path) -> None:
    duckdb = pytest.importorskip("duckdb")
    cfg = _config(tmp_path)
    expected = _block(_cli("run", cfg).stderr)
    assert _block(_cli("run", cfg, "--chunked").stderr) == expected

    raw = yaml.safe_load(cfg.read_text("utf-8"))
    FRAME.to_parquet(tmp_path / "people.parquet", index=False)
    widths = [int(FRAME[c].str.len().max()) for c in FRAME.columns]
    (tmp_path / "people.txt").write_text(
        "".join(
            "".join(v.ljust(w) for v, w in zip(row, widths, strict=True)) + "\n"
            for row in FRAME.itertuples(index=False)
        ),
        encoding="utf-8",
    )
    layout = [
        {"name": c, "start": sum(widths[:i]), "width": w}
        for i, (c, w) in enumerate(zip(FRAME.columns, widths, strict=True))
    ]
    forms = {
        "parquet": {"type": "file", "format": "parquet", "path": str(tmp_path / "people.parquet")},
        "fixed_width": {
            "type": "file",
            "format": "fixed_width",
            "path": str(tmp_path / "people.txt"),
            "layout": {"columns": layout},
        },
    }
    for source in forms.values():
        raw["sources"]["people"] = source
        cfg.write_text(yaml.safe_dump(raw, sort_keys=False), encoding="utf-8")
        result = _cli("run", cfg)
        assert result.exit_code == 0, result.output
        assert _block(result.stderr) == expected

    db = tmp_path / "in.duckdb"
    con = duckdb.connect(str(db))
    con.register("df", FRAME)
    con.execute('CREATE TABLE "people" AS SELECT * FROM df')
    con.close()
    raw["sources"] = {}
    cfg.write_text(yaml.safe_dump(raw, sort_keys=False), encoding="utf-8")
    assert _block(_cli("run", cfg, "--duckdb-source", f"people={db}").stderr) == expected


@pytest.mark.parametrize("command", ["run", "validate"])
@pytest.mark.parametrize("source", ["s3", "missing"])
def test_a_source_the_ordinary_checks_refuse_is_not_scanned(
    tmp_path: Path, command: str, source: str
) -> None:
    cfg = _config(tmp_path)
    raw = yaml.safe_load(cfg.read_text("utf-8"))
    if source == "s3":
        raw["sources"]["people"] = {"type": "s3", "bucket": "b", "key": "p.csv", "format": "csv"}
    else:
        raw["sources"]["people"]["path"] = str(tmp_path / "absent.csv")
    cfg.write_text(yaml.safe_dump(raw, sort_keys=False), encoding="utf-8")
    with mock.patch("decoy.cli.scanning.scan_descriptors") as scan:
        result = _cli(command, cfg)
    assert scan.call_count == 0
    assert result.exit_code == 1, result.output
    assert "not checked" not in result.stderr and FAILED_LINE not in result.stderr


def test_every_detector_has_a_name() -> None:
    from decoy_engine.detection.ner import NER_ENTITY_MAP
    from decoy_engine.profiling import known_detector_ids

    from decoy.ui.unmasked import KIND_NAMES

    assert set(known_detector_ids()) | set(NER_ENTITY_MAP.values()) <= set(KIND_NAMES)
