"""`report integrity`: the last line and the exit code say what happened to the rows."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
import yaml
from typer.testing import CliRunner, Result

from decoy.__main__ import app
from decoy.cli.exit_codes import EXIT_FINDINGS

runner = CliRunner(env={"COLUMNS": "200"})

SOURCE = "k,amount\nqamark1,1\nqamark2,2\nqamark3,3\n"
MASKED = "k,amount\nREDACTED,1\nREDACTED,2\nREDACTED,3\n"


@pytest.fixture(autouse=True)
def _folder(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("DECOY_HOME", str(tmp_path / "home"))
    Path("in.csv").write_text(SOURCE, encoding="utf-8")
    source = {"type": "file", "format": "csv", "has_header": True, "path": "in.csv"}
    columns = [{"name": "k", "strategy": "redact"}, {"name": "amount", "strategy": "passthrough"}]
    config = {
        "version": 2,
        "global_settings": {"seed": 1},
        "sources": {"t": source},
        "tables": [{"name": "t", "columns": columns}],
        "targets": {"t": {"type": "file", "format": "csv", "path": "m.csv"}},
    }
    Path("p.yaml").write_text(yaml.safe_dump(config), encoding="utf-8")


def _check(output: str, *args: str) -> Result:
    Path("m.csv").write_text(output, encoding="utf-8")
    return runner.invoke(app, ["report", "integrity", "m.csv", "--source", "in.csv", *args])


def _last(result: Result) -> str:
    return result.stdout.strip().splitlines()[-1]


CONFIGS = pytest.mark.parametrize("config", [[], ["--config", "p.yaml"]], ids=["bare", "config"])


@CONFIGS
def test_an_output_that_lost_every_row_fails(config: list[str]) -> None:
    result = _check("k,amount\n", *config)
    assert result.exit_code == EXIT_FINDINGS, result.output
    assert "no rows" in result.output and "source has 3" in result.output
    assert _last(result).startswith("FINDINGS")
    document = json.loads(_check("k,amount\n", *config, "--json").stdout)
    assert document["status"] == "findings" and document["report"]["fail_count"] >= 1
    assert document["report"]["row_counts"] == {"source": 3, "output": 0}


@CONFIGS
@pytest.mark.parametrize(
    ("output", "rows"),
    [("k,amount\nREDACTED,1\n", 1), (MASKED + "REDACTED,3\n", 4)],
    ids=["fewer", "more"],
)
def test_another_row_count_is_said_in_the_last_line(
    config: list[str], output: str, rows: int
) -> None:
    result = _check(output, *config)
    assert result.exit_code == 0, result.output
    last = _last(result)
    assert last.startswith("WARNING"), result.output
    assert f"source has 3 rows, output has {rows}" in last
    assert "OK" not in result.stdout


@CONFIGS
def test_the_same_row_count_reads_as_before(config: list[str]) -> None:
    result = _check(MASKED, *config)
    assert result.exit_code == 0, result.output
    assert _last(result) == "OK no fail or error findings."
    assert "row_counts" not in json.loads(_check(MASKED, *config, "--json").stdout)["report"]


def test_a_passthrough_column_is_called_not_compared() -> None:
    changed = "k,amount\nREDACTED,999\nREDACTED,999\nREDACTED,999\n"
    result = _check(changed, "--config", "p.yaml")
    assert result.exit_code == 0, result.output
    assert "1 passthrough column not compared with the source." in result.stdout
    report = json.loads(_check(changed, "--config", "p.yaml", "--json").stdout)["report"]
    (finding,) = [f for f in report["policy_validation"] if f["strategy"] == "passthrough"]
    assert finding["message"] == "strategy 'passthrough': not compared with the source."
    others = [f for f in report["policy_validation"] if f["strategy"] != "passthrough"]
    assert report["pass_count"] == len(others)


def test_an_empty_source_and_an_empty_output_pass() -> None:
    Path("in.csv").write_text("k,amount\n", encoding="utf-8")
    result = _check("k,amount\n")
    assert result.exit_code == 0, result.output
    assert _last(result) == "OK no fail or error findings."


def _config(**changes: object) -> None:
    config = yaml.safe_load(Path("p.yaml").read_text(encoding="utf-8"))
    config.update(changes)
    Path("p.yaml").write_text(yaml.safe_dump(config), encoding="utf-8")


def test_a_passthrough_child_compared_through_its_parent_is_not_called_uncompared() -> None:
    Path("parent.csv").write_text("id\n1\n2\n3\n", encoding="utf-8")
    config = yaml.safe_load(Path("p.yaml").read_text(encoding="utf-8"))
    parent = {"type": "file", "format": "csv", "has_header": True, "path": "parent.csv"}
    config["sources"]["p"] = parent
    config["tables"].append({"name": "p", "columns": [{"name": "id", "strategy": "redact"}]})
    config["targets"]["p"] = {"type": "file", "format": "csv", "path": "pm.csv"}
    edge = {
        "parent": {"table": "p", "columns": ["id"]},
        "children": [{"table": "t", "columns": ["amount"]}],
        "orphan_policy": "preserve",
        "namespace": "ns",
    }
    _config(sources=config["sources"], tables=config["tables"], targets=config["targets"])
    _config(relationships=[edge])

    result = _check(MASKED, "--config", "p.yaml")

    assert result.exit_code == 0, result.output
    assert "not compared" not in result.stdout, result.output
    report = json.loads(_check(MASKED, "--config", "p.yaml", "--json").stdout)["report"]
    (finding,) = [f for f in report["policy_validation"] if f["column"] == "amount"]
    assert "compared with the source by another check" in finding["message"]


def test_another_row_count_keeps_the_passthrough_label_and_warning() -> None:
    result = _check("k,amount\nREDACTED,1\n", "--config", "p.yaml")
    assert "1 passthrough column not compared with the source." in result.stdout, result.output
    report = json.loads(_check("k,amount\nREDACTED,1\n", "--config", "p.yaml", "--json").stdout)
    (finding,) = [f for f in report["report"]["policy_validation"] if f["column"] == "amount"]
    assert finding["severity"] == "warning" and "row count mismatch" in finding["message"]
    assert "not compared" in finding["message"]


def test_both_row_counts_stand_beside_another_failure() -> None:
    result = _check("k,amount\nqamark1,1\n", "--config", "p.yaml")
    assert result.exit_code == EXIT_FINDINGS, result.output
    last = _last(result)
    assert last.startswith("FINDINGS") and "source has 3 rows, output has 1" in last, last


def test_an_empty_output_of_a_subset_pipeline_warns() -> None:
    subset = {"seeds": [{"table": "t", "mode": "sample", "key_columns": ["k"], "fraction": 0.25}]}
    _config(subset=subset)
    result = _check("k,amount\n", "--config", "p.yaml")
    assert result.exit_code == 0, result.output
    assert "an empty selection can be meant" in result.stdout, result.output
    assert _last(result).startswith("WARNING")


def test_a_child_with_no_value_to_compare_is_not_compared() -> None:
    Path("in.csv").write_text("k,amount\nqamark1,\nqamark2,\nqamark3,\n", encoding="utf-8")
    Path("parent.csv").write_text("id\n1\n2\n3\n", encoding="utf-8")
    config = yaml.safe_load(Path("p.yaml").read_text(encoding="utf-8"))
    config["sources"]["p"] = {
        "type": "file",
        "format": "csv",
        "has_header": True,
        "path": "parent.csv",
    }
    config["tables"].append({"name": "p", "columns": [{"name": "id", "strategy": "redact"}]})
    config["targets"]["p"] = {"type": "file", "format": "csv", "path": "pm.csv"}
    edge = {
        "parent": {"table": "p", "columns": ["id"]},
        "children": [{"table": "t", "columns": ["amount"]}],
        "orphan_policy": "preserve",
        "namespace": "ns",
    }
    _config(sources=config["sources"], tables=config["tables"], targets=config["targets"])
    _config(relationships=[edge])

    result = _check("k,amount\nREDACTED,\nREDACTED,\nREDACTED,\n", "--config", "p.yaml")

    assert result.exit_code == 0, result.output
    assert "1 passthrough column not compared with the source." in result.stdout, result.output


def test_a_column_the_detectors_compared_is_not_called_uncompared() -> None:
    """A passthrough child of a passthrough parent: identity compares nothing, but the run may
    write the column, so the detectors compare it with the source."""
    emails = "".join(f"person{i}@example.com\n" for i in range(3))
    Path("in.csv").write_text(
        "k,amount\n" + "".join(f"qamark{i},person{i}@example.com\n" for i in range(3)), "utf-8"
    )
    Path("parent.csv").write_text("id\n" + emails, encoding="utf-8")
    config = yaml.safe_load(Path("p.yaml").read_text(encoding="utf-8"))
    config["sources"]["p"] = {
        "type": "file",
        "format": "csv",
        "has_header": True,
        "path": "parent.csv",
    }
    config["tables"].append({"name": "p", "columns": [{"name": "id", "strategy": "passthrough"}]})
    config["targets"]["p"] = {"type": "file", "format": "csv", "path": "pm.csv"}
    edge = {
        "parent": {"table": "p", "columns": ["id"]},
        "children": [{"table": "t", "columns": ["amount"]}],
        "orphan_policy": "preserve",
        "namespace": "ns",
    }
    _config(sources=config["sources"], tables=config["tables"], targets=config["targets"])
    _config(relationships=[edge])
    masked = "k,amount\n" + "".join(f"REDACTED,person{i}@example.com\n" for i in range(3))

    report = json.loads(_check(masked, "--config", "p.yaml", "--json").stdout)["report"]

    assert any(f["column"] == "amount" and f["source_compared"] for f in report["residual_pii"])
    (finding,) = [f for f in report["policy_validation"] if f["column"] == "amount"]
    assert "compared with the source by another check" in finding["message"], finding


def _recount(report: dict) -> dict[str, int]:
    """The four totals from the findings alone. A passthrough finding that says nothing was
    compared is not a pass."""
    found = [f for b in ("residual_pii", "fk_preservation", "policy_validation") for f in report[b]]

    def passed(f: dict) -> bool:
        uncompared = f.get("strategy") == "passthrough" and f["message"].endswith(
            "not compared with the source."
        )
        return f["severity"] == "info" and not uncompared

    return {
        "pass_count": sum(map(passed, found)),
        "warning_count": sum(f["severity"] == "warning" for f in found),
        "fail_count": sum(f["severity"] == "fail" for f in found),
        "error_count": sum(f["severity"] == "error" for f in found),
    }


@pytest.mark.parametrize("config", [[], ["--config", "p.yaml"]], ids=["bare", "config"])
@pytest.mark.parametrize(
    "output",
    [
        MASKED,
        "k,amount\nREDACTED,999\nREDACTED,999\nREDACTED,999\n",
        "k,amount\nqamark1,1\nqamark2,2\nqamark3,3\n",
        "k,amount\nREDACTED,1\n",
        "k,amount\n",
    ],
    ids=["masked", "passthrough-changed", "unmasked", "fewer-rows", "no-rows"],
)
def test_the_totals_are_the_findings_counted_once(config: list[str], output: str) -> None:
    report = json.loads(_check(output, *config, "--json").stdout)["report"]
    assert {key: report[key] for key in _recount(report)} == _recount(report)


def test_the_totals_of_an_empty_subset_are_the_findings_counted_once() -> None:
    subset = {"seeds": [{"table": "t", "mode": "sample", "key_columns": ["k"], "fraction": 0.25}]}
    _config(subset=subset)
    report = json.loads(_check("k,amount\n", "--config", "p.yaml", "--json").stdout)["report"]
    assert {key: report[key] for key in _recount(report)} == _recount(report)
