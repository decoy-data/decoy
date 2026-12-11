"""`decoy run` help text states what the code does (CLI-HELP-TRUTH S1)."""

from __future__ import annotations

import typer.main

from decoy.__main__ import app
from decoy.cli.run import _RUN_EPILOG


def _option_help(name: str) -> str:
    run = typer.main.get_command(app).commands["run"]  # type: ignore[attr-defined]
    opt = next(p for p in run.params if name in getattr(p, "opts", ()))
    return " ".join((opt.help or "").split())


def _run_doc() -> str:
    return " ".join(_RUN_EPILOG.split())


def test_vault_help_names_no_extra() -> None:
    text = _option_help("--vault")
    assert "extra" not in text
    assert "cryptography" not in text


def test_chunked_help_limits_identity_claim_to_csv_bytes() -> None:
    text = _option_help("--chunked")
    assert "identical to a plain run for CSV sources" not in text
    assert "rows and values match a plain run" in text
    assert "Parquet" in text and "file bytes can differ" in text
    assert "one row group per chunk" not in text


def test_enforce_help_states_the_withhold_rule() -> None:
    text = _option_help("--post-validate-enforce")
    assert "project run folder" in text and "withheld" in text
    assert "fixed output folder it is still written" in text
    assert "output is still written" not in text
    doc = _run_doc()
    assert "project run folder the masked output is withheld" in doc
