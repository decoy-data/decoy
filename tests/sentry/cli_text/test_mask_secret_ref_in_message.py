"""Two mask-secret refusals name what the user needs, and still print no secret.

QA-MASK-3: the short-secret refusal (`weak_mask_secret`) names the `env:NAME` reference the
user typed, never the value read from it. A `file:` reference is not printed, because a path
is not a name and the sibling sentries pin that no path rides along.
QA-MASK-4: a reference with a scheme the CLI has no provider for (`vault://x`, `ftp:x`) gets
the engine's reason code `secret_provider_unknown`, in plain text and in `--json`, not the
generic "Invalid ... mask_secret_ref" text.
"""

from __future__ import annotations

import json
from pathlib import Path

import pandas as pd
import pytest
import yaml
from tests.csv_sources import csv_source
from typer.testing import CliRunner

from decoy import _mask_secret
from decoy import _mask_secret_guidance as guidance
from decoy.__main__ import app
from decoy.cli.exit_codes import EXIT_USAGE

runner = CliRunner()

SHORT_VALUE = "00112233445566778899aabbccddeeff"  # 16 bytes as hex
SHORT_REF = "env:QA_SHORT"
UNKNOWN_PROVIDER = guidance.SECRET_REMEDIES["secret_provider_unknown"]


def _cfg(d: Path, ref: str | None = None, *, tokenize: bool = False) -> Path:
    d.mkdir(parents=True, exist_ok=True)
    src = d / "in.csv"
    pd.DataFrame({"email": ["a@x.com", "b@y.com", "a@x.com"]}).to_csv(src, index=False)
    col = (
        {"name": "email", "strategy": "tokenize", "namespace": "em"}
        if tokenize
        else {"name": "email", "strategy": "hash", "namespace": "em", "vault": True}
    )
    settings: dict = {"seed": 42}
    if ref is not None:
        settings["mask_secret_ref"] = ref
    cfg = {
        "version": 2,
        "global_settings": settings,
        "sources": {"t": csv_source(src)},
        "tables": [{"name": "t", "columns": [col]}],
        "targets": {"t": {"type": "file", "format": "csv", "path": str(d / "out.csv")}},
    }
    path = d / "pipeline.yaml"
    path.write_text(yaml.safe_dump(cfg), encoding="utf-8")
    return path


def _argv(surface: str, cfg: Path, d: Path) -> list[str]:
    stub = d / "stub.bin"
    stub.write_bytes(b"not a real vault or masked file\n")
    return {
        "run": ["run", str(cfg)],
        "tokenize": ["tokenize", str(cfg), "--vault", str(d / "tokens.db")],
        "unmask": ["unmask", str(cfg), str(d / "out.csv"), "--vault", str(stub)],
        "report vault": ["report", "vault", str(stub), "--config", str(cfg)],
    }[surface]


_SURFACES = ["run", "tokenize", "unmask", "report vault"]


@pytest.mark.parametrize("surface", _SURFACES)
@pytest.mark.parametrize("mode", ["text", "json"])
def test_weak_secret_refusal_names_the_ref_and_not_the_value(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, surface: str, mode: str
) -> None:
    monkeypatch.setenv("QA_SHORT", SHORT_VALUE)
    cfg = _cfg(tmp_path, tokenize=surface == "tokenize")
    (tmp_path / "out.csv").write_text("email\nx\n", encoding="utf-8")
    argv = [*_argv(surface, cfg, tmp_path), "--mask-secret", SHORT_REF]
    result = runner.invoke(app, [*argv, *(["--json"] if mode == "json" else [])])
    assert result.exit_code == EXIT_USAGE, result.output
    text = json.loads(result.stdout)["error"] if mode == "json" else result.output
    flat = " ".join(text.split())
    assert flat.startswith("weak_mask_secret:") or "weak_mask_secret:" in flat, result.output
    assert flat.endswith(f"Reference: {SHORT_REF}.") or f"Reference: {SHORT_REF}." in flat, flat
    assert SHORT_VALUE not in result.output


def test_weak_secret_refusal_names_a_yaml_ref_too(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("QA_SHORT", SHORT_VALUE)
    result = runner.invoke(app, ["run", str(_cfg(tmp_path, SHORT_REF)), "--json"])
    assert result.exit_code == EXIT_USAGE, result.output
    assert SHORT_REF in json.loads(result.stdout)["error"]
    assert SHORT_VALUE not in result.output


@pytest.mark.parametrize("mode", ["text", "json"])
def test_weak_secret_in_a_file_does_not_print_the_path(tmp_path: Path, mode: str) -> None:
    key = tmp_path / "canary-path-7f3e.key"
    key.write_text(SHORT_VALUE, encoding="utf-8")
    key.chmod(0o600)
    argv = [*_argv("run", _cfg(tmp_path / "p"), tmp_path), "--mask-secret", f"file:{key}"]
    result = runner.invoke(app, [*argv, *(["--json"] if mode == "json" else [])])
    assert result.exit_code == EXIT_USAGE, result.output
    assert "weak_mask_secret:" in result.output
    assert "Reference:" not in result.output
    assert "canary-path-7f3e" not in result.output
    assert SHORT_VALUE not in result.output


_UNKNOWN_REFS = ["vault://qa/secret", "ftp:x", "VAULT://qa/secret"]


@pytest.mark.parametrize("ref", _UNKNOWN_REFS)
def test_the_shape_rule_gives_the_provider_code_for_an_unregistered_scheme(ref: str) -> None:
    assert _mask_secret.mask_secret_ref_problem(ref) == UNKNOWN_PROVIDER


@pytest.mark.parametrize("surface", ["run", "tokenize"])
@pytest.mark.parametrize("ref", _UNKNOWN_REFS)
def test_an_unregistered_scheme_flag_prints_secret_provider_unknown(
    tmp_path: Path, surface: str, ref: str
) -> None:
    cfg = _cfg(tmp_path, tokenize=surface == "tokenize")
    argv = [*_argv(surface, cfg, tmp_path), "--mask-secret", ref]
    text = runner.invoke(app, argv)
    assert text.exit_code == EXIT_USAGE, text.output
    assert " ".join(UNKNOWN_PROVIDER.split()) in " ".join(text.output.split())
    as_json = runner.invoke(app, [*argv, "--json"])
    assert as_json.exit_code == EXIT_USAGE, as_json.output
    assert json.loads(as_json.stdout)["error"] == UNKNOWN_PROVIDER
    for out in (text.output, as_json.output):
        assert "qa/secret" not in out and "ftp:x" not in out
        assert _mask_secret.INVALID not in out


def test_an_unregistered_scheme_in_yaml_prints_secret_provider_unknown(tmp_path: Path) -> None:
    result = runner.invoke(app, ["run", str(_cfg(tmp_path, "vault://qa/secret")), "--json"])
    assert result.exit_code == EXIT_USAGE, result.output
    assert json.loads(result.stdout)["error"] == UNKNOWN_PROVIDER


def test_a_malformed_ref_keeps_the_generic_text() -> None:
    for bad in ("", "env:", "not a ref", "nocolon"):
        assert _mask_secret.mask_secret_ref_problem(bad) == _mask_secret.INVALID


def test_the_shape_rule_text_equals_the_guidance_text() -> None:
    # `_mask_secret` cannot import `_mask_secret_guidance` (tier contract), so it repeats the text.
    assert _mask_secret.UNKNOWN_PROVIDER == UNKNOWN_PROVIDER
