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
from tests.e2e.first_mistakes.test_quarantine_policy import BLOCK, CODE, MESSAGE, _job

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
    line = 'error_policy: "null"'
    assert f"`{line}`" in MESSAGE
    text = yaml.safe_dump(_job("fail"), sort_keys=False)
    assert "error_policy: fail" in text
    both(tmp_path, monkeypatch, caplog, _job("fail"), data="email,age\na,old\n")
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
    codes = [
        m["code"] for m in json.loads(result.stdout)["messages"] if m.get("severity") == "error"
    ]
    assert codes == [CODE]


def test_tokenize_refuses_it_before_the_vault(tmp_path: Path) -> None:
    vault = tmp_path / "v.db"
    result = runner.invoke(
        app, ["tokenize", str(_write(tmp_path)), "--vault", str(vault), "--json"]
    )
    assert result.exit_code == 1 and CODE in result.stdout
    assert not vault.exists()


def test_mask_refuses_it_before_anything_is_staged(tmp_path: Path) -> None:
    with pytest.raises(decoy.ConfigValidationError) as refused:
        decoy.mask(None, str(_write(tmp_path)))
    assert CODE in str(refused.value)
