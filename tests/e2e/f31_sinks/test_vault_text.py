"""F31 AC1g1: the vault commands show typed text for a token-vault refusal."""

from __future__ import annotations

import errno
import json
from pathlib import Path

import pandas as pd
import pytest
import yaml
from typer.testing import CliRunner

from decoy.__main__ import app
from decoy._atomic import ATOMIC_WRITE_FAILED, AtomicWriteError
from decoy._safe_messages import coded_failure, message_of
from decoy.cli._token_vault import LocalTokenVault, TokenVaultError
from decoy.cli.exit_codes import EXIT_INPUT, EXIT_RUNTIME
from tests.csv_sources import csv_source
from tests.e2e.test_tokenize_cli import _TOKENIZE_COLS, _pipeline
from tests.e2e.test_unmask_command import _run_mask


def test_token_vault_error_carries_typed_text(tmp_path) -> None:
    missing = tmp_path / "gone.db"
    with pytest.raises(TokenVaultError) as raised:
        LocalTokenVault(missing, create=False)
    assert raised.value.code == "vault_not_found"
    assert str(raised.value).startswith("token vault ")
    assert "does not exist" in str(raised.value)


def test_a_plain_string_cannot_build_a_token_vault_error() -> None:

    error = TokenVaultError("vault_busy", "plain text")  # type: ignore[arg-type]
    assert message_of(error) is None
    assert "plain text" not in str(error)


def test_coded_failure_leads_with_the_code_and_reads_no_exception_text(tmp_path) -> None:
    with pytest.raises(TokenVaultError) as raised:
        LocalTokenVault(tmp_path / "gone.db", create=False)
    line = str(coded_failure(raised.value))
    assert line.startswith("vault_not_found: token vault ")
    plain = ValueError("DECOY_CANARY_F31_G1_8K2M")
    assert "DECOY_CANARY_F31_G1_8K2M" not in str(coded_failure(plain))


# --- AC1h S3: every refusal of tokenize, detokenize, unmask and report vault is typed text ------

pytestmark = pytest.mark.usefixtures("mask_secret")

CANARY = "DECOY_CANARY_F31_S3_4N7Q"
runner = CliRunner()
WRITE_FAILED = "could not write the output: atomic_write_failed (No space left on device)"


def _disk_full(*_a, **_k):
    raise AtomicWriteError(ATOMIC_WRITE_FAILED, errno.ENOSPC)


def _boom(*_a, **_k):
    raise RuntimeError(f"cell {CANARY}")


def _check(args, exit_code, error, *, hint=None, canary=True):
    """Run `args` in both modes. The JSON `error` is exactly `error`; the human line carries it."""
    as_json = runner.invoke(app, [*args, "--json"])
    human = runner.invoke(app, args)
    assert as_json.exit_code == human.exit_code == exit_code, (as_json.output, human.output)
    body = json.loads(as_json.stdout)
    assert body["error"] == error
    assert body.get("hint") == hint
    assert f"error: {error}" in " ".join(human.stderr.split())
    if hint is not None:
        assert hint in " ".join(human.stderr.split())
    if canary:
        for text in (as_json.stdout, as_json.stderr, human.stdout, human.stderr):
            assert CANARY not in text
    return body


def _vault_for(tmp_path: Path) -> tuple[Path, Path]:
    cfg = _pipeline(tmp_path, _TOKENIZE_COLS)
    vault = tmp_path / "tokens.db"
    res = runner.invoke(app, ["tokenize", str(cfg), "--vault", str(vault)])
    assert res.exit_code == 0, res.output
    return cfg, vault


def test_tokenize_mask_secret_set_twice(tmp_path: Path) -> None:
    cfg = _pipeline(tmp_path, _TOKENIZE_COLS)
    _check(
        ["tokenize", str(cfg), "--vault", str(tmp_path / "t.db"), "--mask-secret", "env:X_Y_Z"],
        EXIT_INPUT,
        "--mask-secret was passed but the YAML already sets global_settings.mask_secret_ref. "
        "Set the masking secret in exactly one place.",
    )


def test_tokenize_no_tokenize_column(tmp_path: Path) -> None:
    cfg = _pipeline(tmp_path, [{"name": "id", "strategy": "passthrough"}])
    _check(
        ["tokenize", str(cfg), "--vault", str(tmp_path / "t.db")],
        EXIT_INPUT,
        "no column declares `strategy: tokenize` in this config; tokenize has nothing to "
        "write to the vault.",
        hint="add `strategy: tokenize` (with a `namespace:`) to a column.",
    )


def test_tokenize_missing_namespace_names_the_column(tmp_path: Path) -> None:
    cfg = _pipeline(tmp_path, [{"name": "email", "strategy": "tokenize"}])
    _check(
        ["tokenize", str(cfg), "--vault", str(tmp_path / "t.db")],
        EXIT_INPUT,
        "these tokenize columns have no `namespace:` (the token is keyed on it, so it is "
        "required): people.email.",
    )


def test_tokenize_requires_a_secret(tmp_path: Path) -> None:
    cfg = _pipeline(tmp_path, _TOKENIZE_COLS, with_secret=False)
    _check(
        ["tokenize", str(cfg), "--vault", str(tmp_path / "t.db")],
        EXIT_INPUT,
        "tokenize_requires_secret: tokenize needs a mask secret so tokens are not derivable "
        "from the public pipeline seed. Pass --mask-secret env:NAME (or file:/PATH to a "
        ">=32-byte secret), or set global_settings.mask_secret_ref in the config.",
        hint="decoy tokenize pipeline.yaml --vault tokens.db --mask-secret env:DECOY_MASK_SECRET",
    )


def test_tokenize_layout_refusal_is_typed(tmp_path: Path) -> None:
    cfg = _pipeline(tmp_path, _TOKENIZE_COLS)
    target = tmp_path / "tokenized.csv"
    result = runner.invoke(app, ["tokenize", str(cfg), "--vault", str(target), "--json"])
    assert result.exit_code == EXIT_INPUT, result.output
    assert json.loads(result.stdout)["status"] == "error"
    assert str(tmp_path) not in json.loads(result.stdout)["error"]


def test_tokenize_write_failure_shows_the_code_and_reason(tmp_path: Path, monkeypatch) -> None:
    from decoy.cli.io import DeliverySink

    monkeypatch.setattr(DeliverySink, "deliver_outputs", _disk_full)
    cfg = _pipeline(tmp_path, _TOKENIZE_COLS)
    _check(["tokenize", str(cfg), "--vault", str(tmp_path / "t.db")], EXIT_RUNTIME, WRITE_FAILED)


def test_tokenize_unexpected_failure_before_commit_shows_a_label(
    tmp_path: Path, monkeypatch
) -> None:
    monkeypatch.setattr("decoy_engine.run_pipeline", _boom)
    cfg = _pipeline(tmp_path, _TOKENIZE_COLS)
    result = runner.invoke(app, ["tokenize", str(cfg), "--vault", str(tmp_path / "t.db"), "--json"])
    assert result.exit_code == EXIT_RUNTIME
    error = json.loads(result.stdout)["error"]
    assert error.startswith("tokenize failed with an unexpected ")
    assert error.endswith(
        "; the run was aborted before the vault was committed, so it holds no mappings from this run. No output was written."
    )
    assert CANARY not in result.stdout + result.stderr


def test_tokenize_unexpected_failure_after_commit_shows_a_label(
    tmp_path: Path, monkeypatch
) -> None:
    from decoy.cli.io import DeliverySink

    monkeypatch.setattr(DeliverySink, "deliver_outputs", _boom)
    cfg = _pipeline(tmp_path, _TOKENIZE_COLS)
    result = runner.invoke(app, ["tokenize", str(cfg), "--vault", str(tmp_path / "t.db"), "--json"])
    assert result.exit_code == EXIT_RUNTIME
    error = json.loads(result.stdout)["error"]
    assert error.startswith("tokenize failed with an unexpected ")
    assert " while writing the output; the vault was committed first" in error
    assert CANARY not in result.stdout + result.stderr


def test_detokenize_no_tokenize_column(tmp_path: Path) -> None:
    cfg = _pipeline(tmp_path, [{"name": "id", "strategy": "passthrough"}])
    tokenized = tmp_path / "in.csv"
    _check(
        ["detokenize", str(cfg), str(tokenized), "--vault", str(tmp_path / "v.db")],
        EXIT_INPUT,
        "no column declares `strategy: tokenize` in this config; nothing to reverse.",
    )


def test_detokenize_unknown_table(tmp_path: Path) -> None:
    cfg, vault = _vault_for(tmp_path)
    _check(
        [
            "detokenize",
            str(cfg),
            str(tmp_path / "tokenized.csv"),
            "--vault",
            str(vault),
            "--table",
            "nope",
        ],
        EXIT_INPUT,
        "the table given with --table has no tokenize column in this config (tokenize tables: people).",
    )


def test_detokenize_needs_a_table_when_two_tokenize(tmp_path: Path) -> None:
    cfg, vault = _vault_for(tmp_path)
    raw = yaml.safe_load(cfg.read_text())
    raw["tables"].append({"name": "orders", "columns": [dict(_TOKENIZE_COLS[1])]})
    raw["sources"]["orders"] = csv_source(tmp_path / "in.csv")
    raw["targets"]["orders"] = {"type": "file", "format": "csv", "path": str(tmp_path / "o.csv")}
    two = tmp_path / "two.yaml"
    two.write_text(yaml.safe_dump(raw))
    _check(
        ["detokenize", str(two), str(tmp_path / "tokenized.csv"), "--vault", str(vault)],
        EXIT_INPUT,
        "config has 2 tokenize tables; pass --table to pick the one this file belongs to "
        "(people, orders).",
        hint="decoy detokenize pipeline.yaml tokenized.csv --vault tokens.db --table <name>",
    )


def test_detokenize_output_exists_describes_the_default_output(tmp_path: Path) -> None:
    cfg, vault = _vault_for(tmp_path)
    (tmp_path / "tokenized.detokenized.csv").write_text("x")
    _check(
        ["detokenize", str(cfg), str(tmp_path / "tokenized.csv"), "--vault", str(vault)],
        EXIT_INPUT,
        "detokenize_output_exists: the default output (the input's name with `.detokenized` "
        "before the extension) already exists; refusing to overwrite it. Move it aside or "
        "pass --output.",
    )


def test_detokenize_missing_namespace(tmp_path: Path) -> None:
    cfg, vault = _vault_for(tmp_path)
    raw = yaml.safe_load(cfg.read_text())
    del raw["tables"][0]["columns"][1]["namespace"]
    bare = tmp_path / "bare.yaml"
    bare.write_text(yaml.safe_dump(raw))
    _check(
        [
            "detokenize",
            str(bare),
            str(tmp_path / "tokenized.csv"),
            "--vault",
            str(vault),
            "-o",
            str(tmp_path / "o.csv"),
        ],
        EXIT_INPUT,
        "these tokenize columns have no `namespace:` (required to reverse): email.",
    )


def test_detokenize_unreadable_target(tmp_path: Path) -> None:
    cfg, vault = _vault_for(tmp_path)
    bad = tmp_path / "corrupt.parquet"
    bad.write_bytes(b"not a parquet file")
    _check(
        ["detokenize", str(cfg), str(bad), "--vault", str(vault)],
        EXIT_INPUT,
        "detokenize_unreadable_target: could not read <withheld> as Parquet. detokenize reads the "
        "file in the format tokenize wrote it (the target's declared format, otherwise by "
        "extension: .parquet or .pq, else CSV).",
    )


def test_detokenize_absent_column(tmp_path: Path) -> None:
    cfg, vault = _vault_for(tmp_path)
    partial = tmp_path / "partial.csv"
    pd.read_csv(tmp_path / "tokenized.csv", dtype=str).drop(columns=["email"]).to_csv(
        partial, index=False
    )
    _check(
        ["detokenize", str(cfg), str(partial), "--vault", str(vault)],
        EXIT_INPUT,
        "detokenize_column_missing: the input does not contain these configured tokenize "
        "columns: email; no output written. Check that the file and --table match the "
        "tokenize run.",
    )


def test_detokenize_token_misses_name_column_count_and_namespace(tmp_path: Path) -> None:
    cfg, vault = _vault_for(tmp_path)
    raw = yaml.safe_load(cfg.read_text())
    raw["tables"][0]["columns"][1]["namespace"] = "people.WRONG"
    wrong = tmp_path / "wrong.yaml"
    wrong.write_text(yaml.safe_dump(raw))
    _check(
        ["detokenize", str(wrong), str(tmp_path / "tokenized.csv"), "--vault", str(vault)],
        EXIT_INPUT,
        "fail-closed: some tokens could not be reversed from this vault (email (3 token(s) "
        "not in vault under namespace <withheld>)); no output written. Check that --vault "
        "and the config namespaces match the tokenize run.",
    )


def test_detokenize_write_failures(tmp_path: Path, monkeypatch) -> None:
    cfg, vault = _vault_for(tmp_path)
    args = [
        "detokenize",
        str(cfg),
        str(tmp_path / "tokenized.csv"),
        "--vault",
        str(vault),
        "-o",
        str(tmp_path / "out.csv"),
    ]
    monkeypatch.setattr("decoy.cli.tokenize.write_private_table", _disk_full)
    _check(args, EXIT_RUNTIME, WRITE_FAILED)
    monkeypatch.setattr("decoy.cli.tokenize.write_private_table", _boom)
    _check(args, EXIT_RUNTIME, "could not write <withheld>.")


def test_unmask_unknown_table_and_needs_table(tmp_path: Path) -> None:
    cfg = _run_mask(tmp_path)
    masked = str(tmp_path / "masked.csv")
    _check(
        ["unmask", str(cfg), masked, "--table", "nope"],
        EXIT_INPUT,
        "the table given with --table is not a mask table in this config (mask tables: accounts).",
    )
    raw = yaml.safe_load(cfg.read_text())
    raw["tables"] = []
    empty = tmp_path / "empty.yaml"
    empty.write_text(yaml.safe_dump(raw))
    _check(
        ["unmask", str(empty), masked],
        EXIT_INPUT,
        "config has 0 mask tables; pass --table to pick the one this file belongs to (none).",
        hint="decoy unmask pipeline.yaml masked.csv --table <name>",
    )


def test_unmask_unreadable_input_shows_a_label(tmp_path: Path, monkeypatch) -> None:
    cfg = _run_mask(tmp_path)
    monkeypatch.setattr("decoy.cli.unmask.read_file", _boom)
    result = runner.invoke(app, ["unmask", str(cfg), str(tmp_path / "masked.csv"), "--json"])
    assert result.exit_code == EXIT_INPUT
    assert json.loads(result.stdout)["error"].startswith("could not read the masked file: ")
    assert CANARY not in result.stdout + result.stderr


def test_unmask_columns_missing(tmp_path: Path) -> None:
    cfg = _run_mask(tmp_path)
    other = tmp_path / "other.csv"
    pd.DataFrame({"zzz": ["1"]}).to_csv(other, index=False)
    _check(
        ["unmask", str(cfg), str(other)],
        EXIT_INPUT,
        "unmask_columns_missing: the input holds none of the configured columns for this "
        "table; check that the file and --table match the run and that the file is in the "
        "format the target declares.",
    )


def test_unmask_failure_shows_a_label(tmp_path: Path, monkeypatch) -> None:
    cfg = _run_mask(tmp_path)
    masked = str(tmp_path / "masked.csv")
    monkeypatch.setattr("decoy_engine.unmask_pipeline", _boom)
    result = runner.invoke(app, ["unmask", str(cfg), masked, "--json"])
    assert result.exit_code == EXIT_RUNTIME
    assert json.loads(result.stdout)["error"].startswith("unmask failed: ")
    assert CANARY not in result.stdout + result.stderr


def test_unmask_write_failure_shows_the_code_and_reason(tmp_path: Path, monkeypatch) -> None:
    cfg = _run_mask(tmp_path)
    masked = str(tmp_path / "masked.csv")
    monkeypatch.setattr("decoy.cli.unmask.write_private_table", _disk_full)
    _check(["unmask", str(cfg), masked], EXIT_RUNTIME, WRITE_FAILED)


def test_unmask_and_report_vault_flag_refusal_uses_the_typed_text(tmp_path: Path) -> None:
    cfg = _run_mask(tmp_path)
    expected = (
        "--mask-secret was passed but the YAML already sets global_settings.mask_secret_ref. "
        "Set the masking secret in exactly one place: drop --mask-secret, or remove "
        "mask_secret_ref from the config."
    )
    _check(
        ["unmask", str(cfg), str(tmp_path / "masked.csv"), "--mask-secret", "env:X_Y"],
        EXIT_INPUT,
        expected,
    )
    vault = tmp_path / "v.bin"
    vault.write_bytes(b"x")
    _check(
        ["report", "vault", str(vault), "--config", str(cfg), "--mask-secret", "env:X_Y"],
        EXIT_INPUT,
        expected,
    )


def test_report_vault_without_a_secret_shows_the_typed_remedy(tmp_path: Path) -> None:
    from decoy._mask_secret_guidance import REPORT_VAULT

    cfg = _run_mask(tmp_path)
    raw = yaml.safe_load(cfg.read_text())
    raw["global_settings"].pop("mask_secret_ref")
    bare = tmp_path / "bare.yaml"
    bare.write_text(yaml.safe_dump(raw))
    vault = tmp_path / "v.bin"
    vault.write_bytes(b"x")
    _check(["report", "vault", str(vault), "--config", str(bare)], EXIT_INPUT, REPORT_VAULT)
