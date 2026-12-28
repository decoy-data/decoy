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


def test_the_printed_line_confirms_a_column_in_decoy(tmp_path: Path) -> None:
    rows = "".join(f"    {name} : passthrough\n" for name in FRAME.columns)
    head = "decoy 1\n\npipeline {\n  seed 7\n"
    body = (
        '\n  mask people from csv("people.csv", header: true) to csv("out.csv") {\n'
        f"{rows}  }}\n}}\n"
    )
    program = tmp_path / "pipeline.decoy"
    program.write_text(head + body, encoding="utf-8")
    shown = _cli("validate", program).stderr
    (statement,) = [s.strip() for s in shown.splitlines() if s.strip().startswith("scan after(")]
    program.write_text(f"{head}  {statement}\n{body}", encoding="utf-8")
    for command in ("validate", "run"):
        result = _cli(command, program)
        assert result.exit_code == 0, result.output
        assert HEAD not in result.output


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


def test_a_cloud_source_is_said_to_be_unchecked_by_validate(tmp_path: Path) -> None:
    cfg = _config(tmp_path)
    raw = yaml.safe_load(cfg.read_text("utf-8"))
    raw["sources"]["people"] = {"type": "s3", "bucket": "b", "key": "p.csv", "format": "csv"}
    cfg.write_text(yaml.safe_dump(raw, sort_keys=False), encoding="utf-8")
    with mock.patch("decoy.cli.scanning.scan_descriptors") as scan:
        result = _cli("validate", cfg)
    assert scan.call_count == 0
    if result.exit_code == 0:
        assert "people was not checked" in result.stderr


def test_every_detector_has_a_name() -> None:
    from decoy_engine.detection.ner import NER_ENTITY_MAP
    from decoy_engine.profiling import known_detector_ids

    from decoy.ui.unmasked import KIND_NAMES

    assert set(known_detector_ids()) | set(NER_ENTITY_MAP.values()) <= set(KIND_NAMES)
