"""Operand text stays out of every output of a failed command, and ordinary names still show.

Rules consulted: universal, development-loop, testing, cross-cutting-concerns.

Each case names an operand after a marker (a config file, a `--result` file, an `--out-dir`, a
notify host, an `init` input CSV, a scanned file) and checks stdout, stderr, the `--json` document,
the `--result` file and a captured notification event. A control beside each case keeps the
ordinary result: a status word, a channel kind, a template default.
"""

from __future__ import annotations

import json
from pathlib import Path
from unittest import mock

import pandas as pd
import pytest
import yaml
from typer.testing import CliRunner

from decoy.__main__ import app
from tests.csv_sources import csv_source

MARKER = "f31marker"
runner = CliRunner()


def _config(tmp_path: Path, name: str = "pipeline.yaml", target: str | None = None) -> Path:
    src = tmp_path / "in.csv"
    pd.DataFrame({"code": ["a1", "b2"]}).to_csv(src, index=False)
    cfg = {
        "version": 2,
        "global_settings": {"seed": 7},
        "sources": {"t": csv_source(src)},
        "tables": [{"name": "t", "columns": [{"name": "code", "strategy": "redact"}]}],
        "targets": {
            "t": {"type": "file", "format": "csv", "path": target or str(tmp_path / "out.csv")}
        },
    }
    path = tmp_path / name
    path.write_text(yaml.dump(cfg), encoding="utf-8")
    return path


def _body(result) -> dict:
    return json.loads(result.stdout)


def _absent(*texts: str) -> None:
    for text in texts:
        assert MARKER not in text.lower()


def _runtime_failure():
    return mock.patch("decoy_engine.run_pipeline", side_effect=RuntimeError("boom"))


# -- one failure document for the library, the --result file and the envelope ------------------


def test_a_failed_run_writes_one_document_that_names_no_config_operand(tmp_path: Path) -> None:
    cfg = _config(tmp_path, name=f"{MARKER}_pipeline.yaml")
    out = tmp_path / "res.json"
    with _runtime_failure():
        result = runner.invoke(app, ["run", str(cfg), "--json", "--result", str(out)])
    assert result.exit_code == 3, result.output
    written = out.read_text(encoding="utf-8")
    _absent(result.stdout, result.stderr, written)
    assert _body(result)["result"] == json.loads(written)


def test_a_failed_human_run_announces_the_result_file_by_its_role(
    tmp_path: Path, monkeypatch
) -> None:
    cfg = _config(tmp_path)
    monkeypatch.chdir(tmp_path)
    with _runtime_failure():
        result = runner.invoke(app, ["run", str(cfg), "--result", f"{MARKER}.json"])
    assert result.exit_code == 3, result.output
    _absent(result.stdout, result.stderr)
    assert "Result: written to the --result file" in result.stdout
    assert json.loads((tmp_path / f"{MARKER}.json").read_text())["status"] == "failed"


def test_a_successful_human_run_still_names_the_result_file(tmp_path: Path, monkeypatch) -> None:
    cfg = _config(tmp_path)
    monkeypatch.chdir(tmp_path)
    result = runner.invoke(app, ["run", str(cfg), "--result", "human.json"])
    assert result.exit_code == 0, result.output
    assert "Result: human.json" in result.stdout


# -- an ordinary file name never changes a status word ----------------------------------------


def test_an_ordinary_result_name_keeps_the_written_status(tmp_path: Path) -> None:
    cfg = _config(tmp_path)
    out = tmp_path / "written.json"
    with _runtime_failure():
        result = runner.invoke(app, ["run", str(cfg), "--json", "--result", str(out)])
    assert result.exit_code == 3, result.output
    assert _body(result)["result_status"]["file"] == "written"


# -- a failure envelope names published outputs relative to their folder --------------------------


def test_a_failure_after_publication_names_outputs_relative_to_the_run_folder(
    tmp_path: Path, monkeypatch
) -> None:
    import errno

    from decoy import _atomic
    from decoy.cli.io import _pointer

    # A fixed `--out-dir` is delivered whole or not at all, so a failure after the first file
    # publishes nothing there. A project run folder on a host without the engine's lock keeps
    # what it published, so that is where a failure envelope lists outputs.
    monkeypatch.setattr(_pointer, "_pointer_supported", lambda: False)
    root = tmp_path / f"{MARKER}_proj"
    root.mkdir()
    (root / "decoy.yaml").write_text("kind: decoy-project/v1\n", encoding="utf-8")
    cfg = root / "pipelines" / "orders" / "pipeline.yaml"
    cfg.parent.mkdir(parents=True)
    cfg.write_text(_config(tmp_path, target="masked.csv").read_text(), encoding="utf-8")
    real = _atomic.fsync_directory

    def sync(directory: Path) -> None:
        if (directory / "masked.csv").exists():
            raise OSError(errno.EIO, "sync went away")
        real(directory)

    monkeypatch.setattr(_atomic, "fsync_directory", sync)
    result = runner.invoke(app, ["run", str(cfg), "--json"])
    assert result.exit_code != 0, result.output
    body = _body(result)
    assert body["outputs"] == [{"table": "t", "path": "masked.csv"}], json.dumps(body)
    where = body["output_location"]
    assert where["kind"] == "run_folder"
    # The lookup resolves to the folder that holds the published file.
    (folder,) = (root / "out").rglob(where["run_id"])
    assert (folder / "masked.csv").read_text(encoding="utf-8").splitlines()[0] == '"code"'
    _absent(result.stderr, json.dumps(body["outputs"]), json.dumps(body["result"]))
    # The config path chose the root and the folder, so no absolute folder is shown.
    assert "output_dir" not in body
    assert (where["project"], where["pipeline"]) == ("config_dir_marker", "member_path")


# -- a notify host and the config path stay out of streams and the event -----------------------


@pytest.mark.parametrize("mode", [["--json"], []], ids=["json", "human"])
def test_a_failed_notification_names_no_host_or_config(
    tmp_path: Path, monkeypatch, mode: list[str]
) -> None:
    cfg = _config(tmp_path, name=f"{MARKER}_pipeline.yaml")
    (tmp_path / "in.csv").unlink()  # the run fails: its source is gone
    sent: list[dict] = []

    def send(url: str, event: dict, **_: object) -> tuple[bool, str | None]:
        sent.append(event)
        return False, "http 500"

    monkeypatch.setattr("decoy.notify.send_webhook", send)
    hook = f"webhook:https://{MARKER}.example.com/hook"
    result = runner.invoke(app, ["run", str(cfg), "--notify", hook, "--notify-on", "always", *mode])
    assert result.exit_code != 0, result.output
    assert len(sent) == 1
    _absent(result.stdout, result.stderr, json.dumps(sent[0]))
    assert sent[0]["status"] == "failure" and sent[0]["config"] is None
    assert "notify webhook did not deliver: http 500" in result.stderr
    if mode:
        assert _body(result)["notify"] == [{"kind": "webhook", "delivered": False}]


def test_a_successful_notification_keeps_the_config(tmp_path: Path, monkeypatch) -> None:
    cfg = _config(tmp_path)
    sent: list[dict] = []
    monkeypatch.setattr(
        "decoy.notify.send_webhook", lambda url, event, **_: (sent.append(event), (True, None))[1]
    )
    result = runner.invoke(
        app, ["run", str(cfg), "--notify", "webhook:https://hooks.example.com/x", "--json"]
    )
    assert result.exit_code == 0, result.output
    assert sent[0]["config"] == str(cfg)


# -- init hides a default made from the input file the user named ------------------------------


def _init(tmp_path: Path, monkeypatch, csv: str | None):
    monkeypatch.chdir(tmp_path)
    argv = ["init", "--preset", "minimal", "-o", "pipe.yaml"]
    if csv is not None:
        (tmp_path / csv).write_text("code\na1\n", encoding="utf-8")
        argv.insert(1, csv)
    return runner.invoke(app, argv, input="\n\n")


def test_init_hides_an_input_derived_default_and_enter_keeps_it(
    tmp_path: Path, monkeypatch
) -> None:
    result = _init(tmp_path, monkeypatch, f"{MARKER}.csv")
    assert result.exit_code == 0, result.output
    _absent(result.stdout, result.stderr)
    assert "press Enter to keep the value you gave" in result.stdout
    assert f"{MARKER}.csv" in (tmp_path / "pipe.yaml").read_text(encoding="utf-8")


def test_init_still_shows_a_template_default(tmp_path: Path, monkeypatch) -> None:
    result = _init(tmp_path, monkeypatch, None)
    assert result.exit_code == 0, result.output
    assert "Input CSV path [" in result.stdout
    assert "press Enter to keep the value you gave" not in result.stdout


# -- a positional file that would not read is named by its role --------------------------------


@pytest.mark.parametrize("mode", [["--json"], []], ids=["json", "human"])
def test_an_unreadable_marker_file_is_named_by_its_role(tmp_path: Path, mode: list[str]) -> None:
    good = tmp_path / "good.csv"
    good.write_text("code\na1\n", encoding="utf-8")
    bad = tmp_path / f"1{MARKER}.parquet"
    bad.write_bytes(b"not parquet")
    result = runner.invoke(app, ["scan", str(good), str(bad), "--has-header", *mode])
    assert result.exit_code == 3, result.output
    _absent(result.stdout, result.stderr)
    assert "scan failed: a source file could not be read (" in result.output
