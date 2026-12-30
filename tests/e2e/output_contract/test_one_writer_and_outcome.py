"""One document on stdout, one word per outcome, and a sample file that is private from birth."""

from __future__ import annotations

import json
import os
import stat
from pathlib import Path

import pytest
import yaml

from tests.e2e.output_contract._project import decoy, decoy_process, document, pipeline

_KEPT = {"strategy": "truncate", "namespace": "n", "provider_config": {"length": 3}}


@pytest.mark.skipif(os.name != "posix", reason="descriptor paths are POSIX")
@pytest.mark.parametrize("alias", ["/dev/stdout", "/dev/fd/1"])
def test_a_schema_to_stdout_by_name_is_one_document(alias: str, project: Path) -> None:
    done = decoy_process("schema", "-o", alias, "--json")
    assert done.returncode == 0, done.stderr
    assert json.loads(done.stdout)["command"] == "schema", done.stdout[:200]


def test_memory_after_stdout_was_written_goes_to_stderr(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from decoy.cli import reference
    from decoy.ui import output

    real = output.emit_json

    def then_full(*args: object) -> None:
        real(*args)
        raise MemoryError

    monkeypatch.setattr(reference, "emit_json", then_full)
    result = decoy("list", "disguises", "--json")
    assert result.exit_code == 5, (result.output, result.exception)
    assert document(result)["status"] == "ok"
    assert "out of memory" in result.stderr, result.stderr


@pytest.mark.parametrize("error", [MemoryError(), OSError(12, "Cannot allocate memory")])
def test_memory_is_exit_5_with_the_existing_code(
    error: BaseException, project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import decoy_engine.disguises

    def full() -> None:
        raise error

    monkeypatch.setattr(decoy_engine.disguises, "load_disguises", full)
    result = decoy("list", "disguises", "--json")
    assert result.exit_code == 5, (result.output, result.exception)
    assert document(result)["code"] == "process_out_of_memory", result.stdout


def _outcome(project: Path, *args: str) -> tuple[int, dict, dict]:
    result = decoy("run", *args, "--json", "--result", "r.json")
    written = json.loads((project / "r.json").read_text("utf-8"))
    return result.exit_code, document(result), written


def test_a_block_before_the_run_is_findings_everywhere(project: Path) -> None:
    path = pipeline(project, "blocked", {"strategy": "passthrough"}, "a@example.com\n" * 20)
    config = yaml.safe_load(path.read_text("utf-8"))
    config["pre_scan"] = {"on_findings": "fail"}
    path.write_text(yaml.safe_dump(config), "utf-8")
    code, shown, written = _outcome(project, "blocked")
    assert code == 4, shown
    assert shown["status"] == written["status"] == "findings", (shown["status"], written["status"])


def test_the_card_of_a_run_with_findings_does_not_say_ok(project: Path) -> None:
    pipeline(project, "lk", _KEPT)
    result = decoy("run", "lk", "--check-output-enforce")
    assert result.exit_code == 4, result.output
    title = next(line for line in result.stdout.splitlines() if "decoy run" in line)
    assert "! decoy run" in title, title


def test_run_all_with_only_findings_says_findings(project: Path) -> None:
    path = pipeline(project, "blocked", {"strategy": "passthrough"}, "a@example.com\n" * 20)
    config = yaml.safe_load(path.read_text("utf-8"))
    config["pre_scan"] = {"on_findings": "fail"}
    path.write_text(yaml.safe_dump(config), "utf-8")
    result = decoy("run", "--all", "--json", "--no-native")
    assert result.exit_code == 4, result.output
    found = document(result)
    assert found["status"] == "findings", found
    assert {r["status"] for r in found["pipelines"]} == {"ok", "findings"}, found
    assert "failed" not in found["error"], found


def test_a_stopped_run_is_cancelled_with_its_code(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import decoy_engine

    def stop(*args: object, **kwargs: object) -> None:
        raise KeyboardInterrupt

    monkeypatch.setattr(decoy_engine, "run_pipeline", stop)
    result = decoy("run", "p", "--json", "--no-native")
    found = document(result)
    assert found["status"] == "cancelled" and found["code"] == "run_cancelled", found


@pytest.mark.parametrize("name", ["bad.yaml", "nope.csv"])
def test_a_refusal_before_the_run_has_the_code_of_its_first_finding(
    name: str, project: Path
) -> None:
    path = project / "pipelines" / "p" / "pipeline.yaml"
    config = yaml.safe_load(path.read_text("utf-8"))
    config["sources"]["t"]["path"] = str(project / "nope.csv")
    if name == "bad.yaml":
        config["tables"][0]["columns"][0]["strategy"] = "nope"
    path.write_text(yaml.safe_dump(config), "utf-8")
    result = decoy("run", "p", "--json", "--no-native")
    assert result.exit_code == 1, result.output
    found = document(result)
    assert found["code"] == found["messages"][0]["code"], found


def test_past_the_warning_cap_the_result_document_is_still_read(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from decoy_engine.run_result import RunResultRead

    from decoy.cli.run import _result

    many = [
        {"code": "delivery_pointer_moved", "table": None, "column": f"c{i}", "count": 1}
        for i in range(300)
    ]
    monkeypatch.setattr(_result, "_own_warnings", lambda ctx, restricted: many)
    result = decoy("run", "p", "--result", "r.json", "--no-native")
    assert result.exit_code == 0, result.output
    written = json.loads((project / "r.json").read_text("utf-8"))
    read = RunResultRead.model_validate(written)
    assert sum(w.count for w in read.warnings) == 300


def test_json_as_the_value_of_an_option_is_not_a_switch(project: Path) -> None:
    result = decoy("schema", "-o", "--json", "--zzz")
    assert result.exit_code == 2, result.output
    assert result.stdout == "", result.stdout
    assert "No such option" in result.stderr


@pytest.mark.parametrize(
    "args",
    [
        ("schema", "--zzz", "--json"),
        ("schema", "--json", "--zzz"),
        ("validate", "--zzz", "--json"),
        ("run", "p", "--zzz", "--json"),
    ],
)
def test_both_orders_with_an_unknown_flag_give_one_document(
    args: tuple[str, ...], project: Path
) -> None:
    result = decoy(*args)
    assert result.exit_code == 2, result.output
    assert document(result)["code"] == "cli.usage"


@pytest.mark.skipif(os.name != "posix", reason="POSIX file modes")
def test_a_sample_file_is_private_when_it_is_written(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from decoy.cli.run import _sample

    modes: list[int] = []
    real = _sample.settle

    def look(ctx: object) -> None:
        modes.extend(
            stat.S_IMODE(p.stat().st_mode)
            for p in ctx._sample_dir.rglob("*.csv")  # type: ignore[attr-defined]
        )
        real(ctx)  # type: ignore[arg-type]

    monkeypatch.setattr(_sample, "settle", look)
    before = os.umask(0o022)
    try:
        result = decoy("run", "p", "--sample", "2")
        after = os.umask(0o022)
    finally:
        os.umask(before)
    assert result.exit_code == 0, result.output
    assert modes and set(modes) == {0o600}, modes
    assert after == 0o022


def test_run_all_under_quiet_counts_as_the_json_summary_does(project: Path) -> None:
    path = pipeline(project, "blocked", {"strategy": "passthrough"}, "a@example.com\n" * 20)
    config = yaml.safe_load(path.read_text("utf-8"))
    config["pre_scan"] = {"on_findings": "fail"}
    path.write_text(yaml.safe_dump(config), "utf-8")
    said = document(decoy("run", "--all", "--json", "--no-native"))["error"]
    result = decoy("run", "--all", "--quiet", "--no-native")
    assert result.exit_code == 4, result.output
    assert result.stdout == "" and "failed" not in result.stderr, result.stderr
    assert result.stderr.splitlines() == [f"error: {said}"], result.stderr
