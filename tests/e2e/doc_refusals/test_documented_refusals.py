"""RDOC-B1: every refusal the docs name is pinned by a test that runs it, and its reason
code is in the generated CLI reference.

`docs/cli-reference.md` is the `decoy run --help` text (generated, see `test_cli_surface.py`).
The keys page on the website quotes these refusals from that reference, so each reason code
must be there. AT-B1 runs each refusal and records today's exit code, code and message part.
AT-B2 reads the reference and checks the codes sit in the text of the flag that triggers them.

Tests that need a compiled companion (`--native` after the run) skip without one, as the
other native tests do. The two `--native` cases that refuse before the run use the shared
companion waiver, so they run everywhere.
"""

from __future__ import annotations

import importlib.util
import json
import re
from pathlib import Path
from typing import Any

import pandas as pd
import pytest
import yaml
from typer.testing import CliRunner, Result

from decoy.__main__ import app
from decoy.cli.exit_codes import EXIT_RUNTIME, EXIT_USAGE
from tests.keyed_secret import TEST_MASK_SECRET_REF

pytestmark = pytest.mark.usefixtures("mask_secret")

runner = CliRunner()
REFERENCE = Path(__file__).resolve().parents[3] / "docs" / "cli-reference.md"
_COMPANION = importlib.util.find_spec("decoy_engine_native") is not None

KEYED = "keyed_strategy_requires_secret"
VAULT_ACTIVE = "native_require_vault_active"
NO_EVIDENCE = "native_require_no_evidence"
TOKENIZE = "tokenize_requires_vault"
NO_VAULT_COLUMN = "no column declares vault: true"


def _column(name: str, strategy: str, **extra: str | bool) -> dict[str, Any]:
    return {"name": name, "strategy": strategy, **extra}


def _pipeline(
    root: Path,
    *,
    email: dict[str, Any],
    secret: bool = True,
    subset: dict[str, Any] | None = None,
) -> Path:
    """One parquet table of synthetic rows with a passthrough id and the given email column."""
    root.mkdir(parents=True, exist_ok=True)
    src = root / "in.parquet"
    pd.DataFrame({"id": ["a", "b"], "email": ["a@x.test", "b@x.test"]}).to_parquet(src, index=False)
    cfg: dict[str, Any] = {
        "version": 2,
        "global_settings": {"seed": 42},
        "sources": {"customers": {"type": "file", "format": "parquet", "path": str(src)}},
        "tables": [{"name": "customers", "columns": [_column("id", "passthrough"), email]}],
        "targets": {"customers": {"type": "file", "format": "csv", "path": str(root / "out.csv")}},
    }
    if secret:
        cfg["global_settings"]["mask_secret_ref"] = TEST_MASK_SECRET_REF
    if subset is not None:
        cfg["subset"] = subset
    path = root / "pipeline.yaml"
    path.write_text(yaml.safe_dump(cfg), encoding="utf-8")
    return path


def _hash(**extra: str | bool) -> dict[str, Any]:
    return _column("email", "hash", namespace="email_ns", **extra)


def _run(path: Path, *flags: str) -> tuple[Result, dict[str, Any]]:
    result = runner.invoke(app, ["run", str(path), *flags, "--json"])
    return result, json.loads(result.stdout)


def _no_output(root: Path) -> None:
    assert not (root / "out.csv").exists()


# ---- AT-B1: run each documented refusal ---------------------------------------------------


def test_keyed_strategy_without_a_mask_secret_is_refused_before_output(tmp_path: Path) -> None:
    path = _pipeline(tmp_path, email=_hash(), secret=False)
    result, payload = _run(path)
    assert result.exit_code == EXIT_USAGE, result.output
    assert payload["error"].startswith(f"{KEYED}:"), payload["error"]
    assert payload["reason"]["code"] == KEYED
    _no_output(tmp_path)


def test_vault_flag_without_a_vault_column_is_refused_and_has_no_reason_code(
    tmp_path: Path,
) -> None:
    path = _pipeline(tmp_path, email=_hash())
    vault = tmp_path / "vault.bin"
    result, payload = _run(path, "--vault", str(vault))
    assert result.exit_code == EXIT_USAGE, result.output
    assert NO_VAULT_COLUMN in payload["error"], payload["error"]
    assert "code" not in payload and "reason" not in payload, payload
    _no_output(tmp_path)
    assert not vault.exists()


def test_native_with_a_live_vault_writer_is_refused_before_execution(tmp_path: Path) -> None:
    pytest.importorskip("cryptography")
    path = _pipeline(tmp_path, email=_hash(vault=True))
    vault = tmp_path / "vault.bin"
    result, payload = _run(path, "--native", "--vault", str(vault))
    assert result.exit_code == EXIT_USAGE, result.output
    assert payload["code"] == VAULT_ACTIVE, payload
    _no_output(tmp_path)
    assert not vault.exists()


def test_native_with_a_vault_column_and_no_companion_is_refused_before_execution(
    tmp_path: Path, force_absent_companion: None
) -> None:
    path = _pipeline(tmp_path, email=_hash(vault=True))
    result, payload = _run(path, "--native")
    assert result.exit_code == EXIT_USAGE, result.output
    assert payload["code"] == "native_require_absent", payload
    _no_output(tmp_path)


def test_vault_flag_without_a_vault_column_wins_over_the_native_gate(tmp_path: Path) -> None:
    path = _pipeline(tmp_path, email=_hash())
    result, payload = _run(path, "--native", "--vault", str(tmp_path / "vault.bin"))
    assert result.exit_code == EXIT_USAGE, result.output
    assert NO_VAULT_COLUMN in payload["error"], payload["error"]
    assert "code" not in payload and "reason" not in payload, payload
    _no_output(tmp_path)


@pytest.mark.skipif(not _COMPANION, reason="needs a real compiled decoy-engine-native companion")
def test_native_with_a_vault_column_and_no_vault_flag_is_refused_after_the_run(
    tmp_path: Path,
) -> None:
    path = _pipeline(tmp_path, email=_hash(vault=True))
    result, payload = _run(path, "--native")
    assert result.exit_code == EXIT_USAGE, result.output
    assert payload["code"] == NO_EVIDENCE, payload
    _no_output(tmp_path)


@pytest.mark.parametrize("with_vault", [False, True])
def test_run_refuses_tokenize_even_with_a_vault_and_a_secret(
    tmp_path: Path, with_vault: bool
) -> None:
    path = _pipeline(tmp_path, email=_column("email", "tokenize", namespace="n", vault=True))
    flags = ["--vault", str(tmp_path / "vault.bin")] if with_vault else []
    result, payload = _run(path, *flags)
    assert result.exit_code == EXIT_RUNTIME, result.output
    assert payload["error"].startswith(f"{TOKENIZE}:"), payload["error"]
    assert payload["reason"]["code"] == TOKENIZE
    _no_output(tmp_path)


@pytest.mark.skipif(not _COMPANION, reason="needs a real compiled decoy-engine-native companion")
def test_native_with_a_subset_has_a_pinned_result(tmp_path: Path) -> None:
    subset = {
        "seeds": [{"table": "customers", "mode": "sample", "key_columns": ["id"], "fraction": 0.5}]
    }
    path = _pipeline(tmp_path, email=_hash(), subset=subset)
    result, payload = _run(path, "--native")
    # Characterization, not a refusal: the CLI accepts --native with a subset today, so the help
    # says nothing about it. If this starts refusing, the help text needs the new code.
    assert result.exit_code == 0, result.output
    assert payload["status"] == "ok", payload
    assert (tmp_path / "out.csv").exists()


# ---- AT-B2: the generated reference states each code beside the flag that triggers it ------


def _option_text(flag: str) -> str:
    """The `docs/cli-reference.md` bullet of one `decoy run` option, as one string."""
    text = REFERENCE.read_text(encoding="utf-8")
    run = text.split("## `decoy run`", 1)[1].split("\n## ", 1)[0]
    bullets = re.split(r"\n(?=\* `)", run)
    for bullet in bullets:
        if bullet.startswith(f"* `{flag}"):
            return " ".join(bullet.split())
    raise AssertionError(f"no bullet for {flag} under `decoy run`")


def test_reference_names_the_keyed_secret_code_beside_mask_secret() -> None:
    text = _option_text("--mask-secret")
    assert KEYED in text
    assert "exit 1" in text


def test_reference_says_vault_needs_a_vault_column_and_gives_its_exit_code() -> None:
    text = _option_text("--vault")
    assert "vault: true" in text
    assert "no reason code" in text
    assert "exit 1" in text


def test_reference_pairs_each_native_condition_with_its_code_timing_and_exit() -> None:
    text = _option_text("--native")
    for clause in (
        f"With --vault and a vault: true column it is refused before the run: {VAULT_ACTIVE} (exit 1)",
        "(With --vault and no vault: true column the run is refused first, exit 1, no reason code.)",
        "with no companion it is refused before the run with native_require_absent (exit 1)",
        f"with a healthy companion it is refused after the run with {NO_EVIDENCE} (exit 1)",
    ):
        assert clause in text, clause
    assert "No output is written" in text


def test_reference_points_tokenize_users_to_the_tokenize_command() -> None:
    text = " ".join(
        (_option_text("--vault"), _option_text("--mask-secret"), _option_text("--native"))
    )
    assert TOKENIZE in text
    assert "decoy tokenize" in text
    assert "exit 3" in text


# ---- the install guide's run commands against the shipped example --------------------------

EXAMPLE = Path(__file__).resolve().parents[3] / "examples" / "mask_example.yaml"
_EXAMPLE_COLUMNS = (
    "first_name,last_name,email,phone,ssn,account_number,account_status\n"
    "Ada,Lovelace,ada@x.test,555-0100,123-45-6789,AC1001,open\n"
)


def _example_in(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    (tmp_path / "pipeline.yaml").write_text(EXAMPLE.read_text(encoding="utf-8"), encoding="utf-8")
    (tmp_path / "input.csv").write_text(_EXAMPLE_COLUMNS, encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    return tmp_path / "pipeline.yaml"


def test_guide_command_for_a_pipeline_with_a_secret_reference_runs_without_mask_secret(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    guide = (Path(__file__).resolve().parents[3] / "docs" / "install.md").read_text("utf-8")
    assert "decoy run examples/mask_example.yaml --no-native\n" in guide
    path = _example_in(tmp_path, monkeypatch)
    monkeypatch.setenv("DECOY_MASK_SECRET", "ab" * 32)
    result = runner.invoke(app, ["run", str(path), "--no-native", "--json"])
    assert result.exit_code == 0, result.output
    assert [f for f in tmp_path.rglob("*.csv") if f.name != "input.csv"], "no output written"


def test_passing_mask_secret_beside_a_configured_reference_is_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = _example_in(tmp_path, monkeypatch)
    monkeypatch.setenv("DECOY_MASK_SECRET", "ab" * 32)
    result = runner.invoke(
        app, ["run", str(path), "--no-native", "--mask-secret", "env:DECOY_MASK_SECRET", "--json"]
    )
    assert result.exit_code == EXIT_USAGE, result.output
    assert not [f for f in tmp_path.rglob("*.csv") if f.name != "input.csv"]
