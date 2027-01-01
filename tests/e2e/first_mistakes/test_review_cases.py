"""What a message may repeat, when a hint is left out, and the other ways into a job."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
import yaml
from typer.testing import CliRunner

import decoy
from decoy.__main__ import app
from tests.e2e.first_mistakes._jobs import both, job, messages, redact
from tests.e2e.first_mistakes.test_quarantine_policy import BLOCK, CODE, _job
from tests.keyed_secret import secret_env

runner = CliRunner()


@pytest.mark.parametrize("key", ("customer.privateword", "privateword"))
def test_a_key_of_a_free_mapping_is_not_repeated(
    key: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    found = both(tmp_path, monkeypatch, caplog, job(namespaces={key: []}))
    shown = " ".join([*found.values(), caplog.text])
    assert "Wrong kind of value" not in shown or "privateword" not in str(messages(found))
    for text in messages(found):
        assert "privateword" not in text


def test_no_spelling_hint_when_the_job_calculates_a_column(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    made = {"op": "derive", "column": "computed", "expression": "email + 'x'"}
    config = job([redact("email"), redact("computed")], table={"transforms": [made]})
    found = both(tmp_path, monkeypatch, caplog, config, data="email,other\na,b\n")
    (message,) = messages(found)
    assert "column 2 of 2" in message and "computed" not in message


def test_the_line_the_refusal_shows_works_pasted_into_a_job(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    refused = both(tmp_path, monkeypatch, caplog, _job("quarantine"), data="email,age\na,old\n")
    (message,) = messages(refused)
    # The fragment is cut from the refusal as printed and pasted as it is.
    (line,) = [part for part in message.split("`") if part.startswith('error_policy: "')]
    text = yaml.safe_dump(_job("fail"), sort_keys=False)
    assert "error_policy: fail" in text
    path = tmp_path / "job.yaml"
    path.write_text(text.replace("error_policy: fail", line), encoding="utf-8")
    result = runner.invoke(app, ["run", str(path), "--no-native", "--json"])
    assert result.exit_code == 0, result.output
    (out,) = tmp_path.glob("**/out.csv")
    assert out.read_text(encoding="utf-8").splitlines()[1].split(",")[1] in ("", '""')


def _write(tmp_path: Path) -> Path:
    config = _job("quarantine", protected_quarantine=BLOCK)
    config["sources"]["t"]["path"] = "not_there.csv"
    path = tmp_path / "job.yaml"
    path.write_text(yaml.safe_dump(config, sort_keys=False), encoding="utf-8")
    return path


def test_preflight_refuses_it_before_the_sources(tmp_path: Path) -> None:
    result = runner.invoke(app, ["validate", "preflight", str(_write(tmp_path)), "--json"])
    assert result.exit_code == 1
    checks = json.loads(result.stdout)["checks"]
    assert [c["code"] for c in checks if c["status"] == "fail"] == [CODE]


def test_tokenize_refuses_it_before_a_read_or_a_vault(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The job has a valid `protected_quarantine` block, a tokenize column and a secret, so the
    engine schema accepts it: only the shared admission stops it before the source."""
    import decoy.cli.run as run_pkg

    for name, value in secret_env().items():
        monkeypatch.setenv(name, value)
    reads: list[object] = []
    monkeypatch.setattr(run_pkg, "_load_sources_from_config", lambda *a, **k: reads.append(a))
    config = _job("quarantine", protected_quarantine=BLOCK)
    config["tables"][0]["columns"][0] = {"name": "email", "strategy": "tokenize", "namespace": "n"}
    (tmp_path / "in.csv").write_text("email,age\na@x.com,41\n", encoding="utf-8")
    path = tmp_path / "job.yaml"
    path.write_text(yaml.safe_dump(config, sort_keys=False), encoding="utf-8")
    vault = tmp_path / "v.db"
    result = runner.invoke(app, ["tokenize", str(path), "--vault", str(vault), "--json"])
    assert result.exit_code == 1 and CODE in result.stdout, result.output
    assert reads == [] and not vault.exists()


@pytest.mark.parametrize("sequence", (list, tuple))
def test_mask_refuses_it_before_the_data_is_staged(
    sequence: type, monkeypatch: pytest.MonkeyPatch
) -> None:
    import pandas as pd

    import decoy.api as api

    staged: list[object] = []
    monkeypatch.setattr(api, "_stage_source_entry", lambda *a, **k: staged.append(a))
    config = _job("quarantine", protected_quarantine=BLOCK)
    for table in config["tables"]:
        table["columns"] = sequence(table["columns"])
    config["tables"] = sequence(config["tables"])
    frame = pd.DataFrame({"email": ["a@x.com"], "age": ["41"]})
    with pytest.raises(decoy.ConfigValidationError) as refused:
        decoy.mask({"t": frame}, config)
    assert CODE in str(refused.value)
    assert staged == []


@pytest.mark.parametrize("strategy", ("group_key", "grouped_series", "windowed_date"))
def test_no_spelling_hint_beside_a_column_the_engine_creates(
    strategy: str,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    from decoy.cli.gate._source_text import source_file_text

    class _Refusal(Exception):
        code = "source_file.undeclared_column"
        table = "t"

    (tmp_path / "in.csv").write_text("g,other\na,b\n", encoding="utf-8")
    made = {"name": "k", "strategy": strategy, "provider_config": {"group_by": "g"}}
    config = job([{"name": "g", "strategy": "passthrough"}, made])
    said = str(source_file_text(_Refusal(), config, tmp_path))
    assert "column 2 of 2" in said and "'k'" not in said
