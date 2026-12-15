"""`decoy run --chunked` (capability-gaps WS4, 2026-06-12).

Streams the source CSV through the engine chunk-by-chunk for inputs too
large for memory. The contract is byte parity with a plain run: chunked
mode only admits value-keyed strategies, so the output file must be
IDENTICAL bytes either way.
"""

from __future__ import annotations

from pathlib import Path

import pandas as pd
import pytest
from typer.testing import CliRunner

from decoy.__main__ import app
from decoy.cli.exit_codes import EXIT_INPUT, EXIT_USAGE
from tests.chunked_fixtures import (
    FAKER_NO_POOL_COLUMNS,
    FAKER_POOL_COLUMNS,
    SAFE_COLUMNS,
    csv_pipeline,
)

# Keyed strategies need an admitted mask secret (engine 0.17.0); see tests/keyed_secret.py.
pytestmark = pytest.mark.usefixtures("mask_secret")

runner = CliRunner()


class TestRunChunked:
    def test_chunked_output_is_byte_identical_to_plain_run(self, tmp_path: Path) -> None:
        cfg = csv_pipeline(tmp_path, SAFE_COLUMNS)
        assert runner.invoke(app, ["run", str(cfg)]).exit_code == 0
        plain = (tmp_path / "out.csv").read_bytes()
        (tmp_path / "out.csv").unlink()

        result = runner.invoke(app, ["run", str(cfg), "--chunked", "--chunk-size", "33"])
        assert result.exit_code == 0, result.output
        assert (tmp_path / "out.csv").read_bytes() == plain

    def test_chunk_size_one(self, tmp_path: Path) -> None:
        cfg = csv_pipeline(tmp_path, SAFE_COLUMNS, rows=7)
        result = runner.invoke(app, ["run", str(cfg), "--chunked", "--chunk-size", "1"])
        assert result.exit_code == 0, result.output
        out = pd.read_csv(tmp_path / "out.csv", dtype=str)
        assert len(out) == 7
        assert out["ssn"].tolist() != [f"{i:09d}" for i in range(7)]

    def test_unsafe_strategy_exits_usage(self, tmp_path: Path) -> None:
        cfg = csv_pipeline(tmp_path, [{"name": "ssn", "strategy": "shuffle"}])
        result = runner.invoke(app, ["run", str(cfg), "--chunked"])
        assert result.exit_code == EXIT_INPUT
        assert "strategy_not_chunk_safe: Strategy not chunk safe." in result.output

    def test_chunk_size_must_be_positive(self, tmp_path: Path) -> None:
        cfg = csv_pipeline(tmp_path, SAFE_COLUMNS)
        result = runner.invoke(app, ["run", str(cfg), "--chunked", "--chunk-size", "0"])
        assert result.exit_code != 0

    def test_deterministic_faker_chunked_matches_plain_run(self, tmp_path: Path) -> None:
        """Deferred follow-up 2: deterministic faker with an explicit
        pool_size is admitted in chunked mode with byte parity."""
        cfg = csv_pipeline(tmp_path, FAKER_POOL_COLUMNS)
        assert runner.invoke(app, ["run", str(cfg)]).exit_code == 0
        plain = (tmp_path / "out.csv").read_bytes()
        (tmp_path / "out.csv").unlink()

        result = runner.invoke(app, ["run", str(cfg), "--chunked", "--chunk-size", "33"])
        assert result.exit_code == 0, result.output
        assert (tmp_path / "out.csv").read_bytes() == plain

    def test_faker_without_pool_size_runs_chunked(self, tmp_path: Path) -> None:
        """Engine 0.28.4 runs a faker column with no `pool_size` on the chunked route (it refused
        it before), and the bytes match the plain run."""
        cfg = csv_pipeline(tmp_path, FAKER_NO_POOL_COLUMNS)
        assert runner.invoke(app, ["run", str(cfg)]).exit_code == 0
        plain = (tmp_path / "out.csv").read_bytes()
        (tmp_path / "out.csv").unlink()

        result = runner.invoke(app, ["run", str(cfg), "--chunked", "--chunk-size", "33"])
        assert result.exit_code == 0, result.output
        assert (tmp_path / "out.csv").read_bytes() == plain

    def test_nondeterministic_categorical_with_numeric_categories_is_refused(
        self, tmp_path: Path
    ) -> None:
        """Engine 0.28.4 admits a categorical column to --chunked only when it has a namespace
        (both the deterministic and the non-deterministic branch need one) and, if it is
        non-deterministic, string categories. The help, `decoy explain
        chunked` and the reference say so; this pins the refused case they describe."""
        columns = [
            {
                "name": "email",
                "strategy": "categorical",
                "namespace": "cat_ns",
                "provider_config": {"categories": [1, 2]},
            }
        ]
        cfg = csv_pipeline(tmp_path, columns)
        result = runner.invoke(app, ["run", str(cfg), "--chunked", "--chunk-size", "33"])
        assert result.exit_code == EXIT_INPUT, result.output
        assert "categorical_nondeterministic_not_chunk_safe" in result.output
        assert not (tmp_path / "out.csv").exists()


_CHUNKED_VAULT_REFUSAL = "--chunked and --vault are mutually exclusive."


@pytest.mark.parametrize("mode", ["text", "json"])
def test_chunked_with_vault_is_refused_before_any_output(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, mode: str
) -> None:
    """The engine (B-6) refuses a chunked entry with a vault writer: a chunked stream
    publishes output before the vault it re-identifies by exists. The flag-rule table says so
    first (exit 2), before admission, the vault writer or any engine entry runs."""
    import decoy_engine
    import decoy_engine.secret_providers

    calls: list[str] = []

    def _spy(name: str):
        def _called(*args, **kwargs):
            calls.append(name)
            raise AssertionError(f"{name} must not run")

        return _called

    for name in ("run_pipeline", "vault_writer_for_config"):
        monkeypatch.setattr(decoy_engine, name, _spy(name))
    monkeypatch.setattr(decoy_engine.secret_providers, "admit_mask_key", _spy("admit_mask_key"))

    cfg = csv_pipeline(
        tmp_path, [{"name": "email", "strategy": "hash", "namespace": "e", "vault": True}]
    )
    vault = tmp_path / "vault.bin"
    argv = ["run", str(cfg), "--chunked", "--vault", str(vault)]
    result = runner.invoke(app, [*argv, "--json"] if mode == "json" else argv)

    assert result.exit_code == EXIT_USAGE, result.output
    assert calls == []
    assert not (tmp_path / "out.csv").exists()
    assert not vault.exists()
    if mode == "json":
        import json

        document = json.loads(result.stdout)
        assert document["error"] == _CHUNKED_VAULT_REFUSAL
        assert document["code"] == "usage.chunked_vault"
    else:
        assert _CHUNKED_VAULT_REFUSAL in " ".join(result.output.split())
