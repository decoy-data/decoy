"""End-to-end tests for `decoy unmask` (capability-gaps WS1, 2026-06-12).

The detokenization verb: `decoy run` masks, `decoy unmask` recovers the
fpe columns from the masked file using the SAME config (which carries
the seed -- the secret -- plus namespace/charset per column). Hash and
other one-way columns stay as-is and are reported irreversible.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from unittest.mock import patch

import pandas as pd
import pytest
import yaml
from typer.testing import CliRunner

from decoy.__main__ import app
from decoy.cli.exit_codes import EXIT_INPUT
from tests.csv_sources import csv_source
from tests.keyed_secret import TEST_MASK_SECRET_REF, with_mask_secret

# Keyed strategies need an admitted mask secret (engine 0.17.0); see tests/keyed_secret.py.
pytestmark = pytest.mark.usefixtures("mask_secret")

runner = CliRunner()


def _flatten(output: str) -> str:
    """Collapse all whitespace (incl. Rich line-wraps) to single spaces, so
    substring/regex matches on the summary don't depend on terminal width."""
    return " ".join(output.split())


# One regex per surfaced bucket. Each label is distinctive enough that it
# never collides with a note's detail text, so parsing the flattened output
# recovers the exact number the summary DISPLAYED for that bucket.
_BUCKET_PATTERNS = {
    "reversed": r"(\d+) column\(s\) reversed",
    "reversed_unverified": r"(\d+) reversed \(unverified\)",
    "vault_reversed": r"(\d+) vault-reversed",
    "vault_miss": r"(\d+) vault-miss",
    "irreversible": r"(\d+) irreversible",
    "not_reversed_mixed": r"(\d+) not reversed \(mixed\)",
    "kept": r"(\d+) kept \(source values\)",
    "untouched": r"(\d+) untouched",
    "table_missing": r"(\d+) configured table\(s\) not in this input",
}

# The eight statuses a PRESENT column can carry, enumerated from
# decoy_engine/unmask.py (reversed | reversed_unverified | vault_reversed |
# vault_miss | irreversible | not_reversed_mixed | kept | untouched). `table_missing` is deliberately
# excluded: it is a pseudo-entry for an absent configured table, not a column.
_COLUMN_BUCKETS = (
    "reversed",
    "reversed_unverified",
    "vault_reversed",
    "vault_miss",
    "irreversible",
    "not_reversed_mixed",
    "kept",
    "untouched",
)


def _displayed_counts(output: str) -> dict[str, int]:
    """Parse the numbers the console summary actually showed, defaulting an
    un-surfaced bucket to 0 (its clause is omitted only when the count is 0)."""
    flat = _flatten(output)
    counts: dict[str, int] = {}
    for name, pattern in _BUCKET_PATTERNS.items():
        m = re.search(pattern, flat)
        counts[name] = int(m.group(1)) if m else 0
    return counts


def _assert_census_complete(config: Path, masked: Path, out: Path, *args: str) -> str:
    """Drive `decoy unmask` twice (JSON for ground truth, plain for display)
    and assert the summary is a COMPLETE census: every real column entry
    falls into exactly one surfaced bucket, and absent tables are reported
    apart from columns. Returns the plain output for further assertions.

    This is the class-level invariant -- it fails if ANY status silently
    vanishes from the arithmetic, not just the one that prompted the fix.
    """
    json_res = runner.invoke(
        app, ["unmask", str(config), str(masked), "-o", str(out), *args, "--json"]
    )
    assert json_res.exit_code == 0, json_res.output
    entries = json.loads(json_res.output)["columns"]
    real = [e for e in entries if e["status"] != "table_missing"]
    missing = [e for e in entries if e["status"] == "table_missing"]

    plain_res = runner.invoke(app, ["unmask", str(config), str(masked), "-o", str(out), *args])
    assert plain_res.exit_code == 0, plain_res.output
    counts = _displayed_counts(plain_res.output)

    displayed_columns = sum(counts[b] for b in _COLUMN_BUCKETS)
    assert displayed_columns == len(real), (
        f"census incomplete: summary accounts for {displayed_columns} column(s) "
        f"but the engine returned {len(real)} real column entr(ies). "
        f"counts={counts} statuses={[e['status'] for e in real]}"
    )
    assert counts["table_missing"] == len(missing), (
        f"table_missing miscount: displayed {counts['table_missing']}, "
        f"engine returned {len(missing)}"
    )
    return plain_res.output


def _pipeline(tmp_path: Path, *, seed: int = 42) -> Path:
    src = tmp_path / "accounts.csv"
    pd.DataFrame(
        {
            "ssn": ["123-45-6789", "987-65-4321", "111-22-3333"],
            "email": ["a@x.com", "b@x.com", "c@x.com"],
        }
    ).to_csv(src, index=False)
    cfg = {
        "version": 2,
        "global_settings": {"seed": seed, "mask_secret_ref": TEST_MASK_SECRET_REF},
        "sources": {"accounts": csv_source(src)},
        "tables": [
            {
                "name": "accounts",
                "columns": [
                    {
                        "name": "ssn",
                        "strategy": "fpe",
                        "namespace": "ssn_identity",
                        "provider_config": {"charset": "digits"},
                    },
                    {
                        "name": "email",
                        "strategy": "hash",
                        "namespace": "email_identity",
                    },
                ],
            }
        ],
        "targets": {
            "accounts": {
                "type": "file",
                "format": "csv",
                "path": str(tmp_path / "masked.csv"),
            }
        },
    }
    cfg_path = tmp_path / "pipeline.yaml"
    cfg_path.write_text(yaml.safe_dump(cfg), encoding="utf-8")
    return cfg_path


def _run_mask(tmp_path: Path) -> Path:
    cfg_path = _pipeline(tmp_path)
    result = runner.invoke(app, ["run", str(cfg_path)])
    assert result.exit_code == 0, result.output
    masked = tmp_path / "masked.csv"
    assert masked.exists()
    return cfg_path


class TestUnmaskRoundTrip:
    def test_recovers_fpe_column_exactly(self, tmp_path: Path) -> None:
        cfg_path = _run_mask(tmp_path)
        masked = pd.read_csv(tmp_path / "masked.csv", dtype=str)
        assert masked["ssn"].tolist() != ["123-45-6789", "987-65-4321", "111-22-3333"]

        out = tmp_path / "recovered.csv"
        result = runner.invoke(
            app,
            ["unmask", str(cfg_path), str(tmp_path / "masked.csv"), "--output", str(out)],
        )
        assert result.exit_code == 0, result.output
        recovered = pd.read_csv(out, dtype=str)
        assert recovered["ssn"].tolist() == ["123-45-6789", "987-65-4321", "111-22-3333"]
        # Hash column is one-way: unchanged from the masked file.
        assert recovered["email"].tolist() == masked["email"].tolist()

    def test_keeps_a_large_integer_beside_a_null_exact(self, tmp_path: Path) -> None:
        """An unrelated nullable int64 column in a Parquet input is written back unchanged:
        reading it through pandas would round 2**53 + 1 to 2**53."""
        import pyarrow as pa
        import pyarrow.parquet as pq

        big = 2**53 + 1
        cfg_path = _run_mask(tmp_path)
        masked = pd.read_csv(tmp_path / "masked.csv", dtype=str)
        table = pa.Table.from_pandas(masked, preserve_index=False).append_column(
            "big", pa.array([big, None, 3], type=pa.int64())
        )
        source = tmp_path / "masked_in.parquet"
        pq.write_table(table, source)

        out = tmp_path / "recovered.parquet"
        result = runner.invoke(app, ["unmask", str(cfg_path), str(source), "--output", str(out)])
        assert result.exit_code == 0, result.output
        restored = pq.ParquetFile(out).read()
        assert restored.column("big").to_pylist() == [big, None, 3]
        assert restored.column("big").type == pa.int64()

    def test_passes_the_engine_refusal_code_through(self, tmp_path: Path) -> None:
        """A footer the exact read cannot check (here pandas metadata that is not JSON) exits as
        an input error with the engine's own code, and writes no restored file."""
        import pyarrow as pa
        import pyarrow.parquet as pq

        cfg_path = _run_mask(tmp_path)
        masked = pa.Table.from_pandas(
            pd.read_csv(tmp_path / "masked.csv", dtype=str), preserve_index=False
        )
        broken = masked.replace_schema_metadata({b"pandas": b"not json"})
        source = tmp_path / "masked_in.parquet"
        pq.write_table(broken, source)

        out = tmp_path / "recovered.parquet"
        result = runner.invoke(
            app, ["unmask", str(cfg_path), str(source), "--output", str(out), "--json"]
        )
        assert result.exit_code == EXIT_INPUT, result.output
        body = json.loads(result.output.strip().splitlines()[-1])
        assert body.get("code") == "source_column_unrepresentable", result.output
        assert not out.exists()

    def test_json_report(self, tmp_path: Path) -> None:
        cfg_path = _run_mask(tmp_path)
        out = tmp_path / "recovered.csv"
        result = runner.invoke(
            app,
            [
                "unmask",
                str(cfg_path),
                str(tmp_path / "masked.csv"),
                "--output",
                str(out),
                "--json",
            ],
        )
        assert result.exit_code == 0, result.output
        payload = json.loads(result.output)
        assert payload["command"] == "unmask"
        assert payload["status"] == "ok"
        by_col = {c["column"]: c for c in payload["columns"]}
        # FF1 is unauthenticated, so the engine reports an FPE reversal as
        # `reversed_unverified` (recovered, but not cryptographically
        # authenticated) even under a real mask secret, never plain `reversed`.
        assert by_col["ssn"]["status"] == "reversed_unverified"
        assert by_col["email"]["status"] == "irreversible"

    def test_default_output_path(self, tmp_path: Path) -> None:
        cfg_path = _run_mask(tmp_path)
        result = runner.invoke(app, ["unmask", str(cfg_path), str(tmp_path / "masked.csv")])
        assert result.exit_code == 0, result.output
        assert (tmp_path / "masked.unmasked.csv").exists()


class TestUnmaskErrors:
    def test_missing_config_exits_usage(self, tmp_path: Path) -> None:
        masked = tmp_path / "masked.csv"
        masked.write_text("a\n1\n", encoding="utf-8")
        result = runner.invoke(app, ["unmask", str(tmp_path / "nope.yaml"), str(masked)])
        assert result.exit_code != 0

    def test_invalid_yaml_exits_usage(self, tmp_path: Path) -> None:
        bad = tmp_path / "bad.yaml"
        bad.write_text("not: [valid", encoding="utf-8")
        masked = tmp_path / "masked.csv"
        masked.write_text("a\n1\n", encoding="utf-8")
        result = runner.invoke(app, ["unmask", str(bad), str(masked)])
        assert result.exit_code == EXIT_INPUT

    def test_a_table_that_validation_refuses_exits_usage(self, tmp_path: Path) -> None:
        cfg_path = _run_mask(tmp_path)
        cfg = yaml.safe_load(cfg_path.read_text(encoding="utf-8"))
        cfg["tables"][0]["columns"][0]["charset"] = "digits"
        cfg_path.write_text(yaml.safe_dump(cfg), encoding="utf-8")
        args = [
            "unmask",
            str(cfg_path),
            str(tmp_path / "masked.csv"),
            "-o",
            str(tmp_path / "o.csv"),
        ]
        res = runner.invoke(app, args)
        assert res.exit_code == EXIT_INPUT, res.output
        assert "extra_forbidden" in res.output
        assert not (tmp_path / "o.csv").exists()

    @pytest.mark.parametrize("flags", [[], ["--json"]], ids=["terminal", "json"])
    @pytest.mark.parametrize("broken", ["tables", "columns", "name"])
    def test_a_shape_that_cannot_be_read_exits_usage(
        self, tmp_path: Path, broken: str, flags: list[str]
    ) -> None:
        cfg_path = _run_mask(tmp_path)
        cfg = yaml.safe_load(cfg_path.read_text(encoding="utf-8"))
        if broken == "tables":
            cfg["tables"] = 1
        elif broken == "name":
            cfg["tables"][0]["columns"][0]["name"] = ["id"]
        else:
            cfg["tables"][0]["columns"] = 1
        cfg_path.write_text(yaml.safe_dump(cfg), encoding="utf-8")
        args = ["unmask", str(cfg_path), str(tmp_path / "masked.csv"), "-o", str(tmp_path / "o")]
        res = runner.invoke(app, [*args, *flags])
        assert res.exit_code == EXIT_INPUT, res.output
        if flags:
            assert json.loads(res.output)["error"]
        else:
            assert res.output.strip().removeprefix("error:").strip()

    @pytest.mark.parametrize("flags", [[], ["--json"]], ids=["terminal", "json"])
    def test_a_refusal_with_no_listed_problem_still_says_something(
        self, tmp_path: Path, flags: list[str]
    ) -> None:
        cfg_path = _run_mask(tmp_path)
        cfg = yaml.safe_load(cfg_path.read_text(encoding="utf-8"))
        cfg["tables"][0]["columns"][1] = {
            "name": "email",
            "strategy": "faker",
            "provider": "person_email",
            "provider_config": {"pool_size": "many"},
        }
        cfg_path.write_text(yaml.safe_dump(cfg), encoding="utf-8")
        args = ["unmask", str(cfg_path), str(tmp_path / "masked.csv"), "-o", str(tmp_path / "o")]
        res = runner.invoke(app, [*args, *flags])
        assert res.exit_code == EXIT_INPUT, res.output
        if flags:
            assert "pipeline was refused" in json.loads(res.output)["error"]
        else:
            assert "pipeline was refused" in _flatten(res.output)

    def test_ambiguous_table_requires_flag(self, tmp_path: Path) -> None:
        cfg_path = _run_mask(tmp_path)
        cfg = yaml.safe_load(cfg_path.read_text(encoding="utf-8"))
        cfg["tables"].append(
            {
                "name": "orders",
                "columns": [
                    {
                        "name": "order_id",
                        "strategy": "fpe",
                        "namespace": "order_identity",
                        "provider_config": {"charset": "digits"},
                    }
                ],
            }
        )
        cfg["sources"]["orders"] = csv_source(tmp_path / "orders.csv")
        cfg["targets"]["orders"] = {
            "type": "file",
            "format": "csv",
            "path": str(tmp_path / "orders_out.csv"),
        }
        two_tables = tmp_path / "two.yaml"
        two_tables.write_text(yaml.safe_dump(cfg), encoding="utf-8")
        result = runner.invoke(app, ["unmask", str(two_tables), str(tmp_path / "masked.csv")])
        assert result.exit_code == EXIT_INPUT
        assert "--table" in result.output

    def test_explicit_table_flag_resolves_ambiguity(self, tmp_path: Path) -> None:
        cfg_path = _run_mask(tmp_path)
        out = tmp_path / "recovered.csv"
        result = runner.invoke(
            app,
            [
                "unmask",
                str(cfg_path),
                str(tmp_path / "masked.csv"),
                "--table",
                "accounts",
                "--output",
                str(out),
            ],
        )
        assert result.exit_code == 0, result.output

    def test_unknown_table_exits_usage(self, tmp_path: Path) -> None:
        cfg_path = _run_mask(tmp_path)
        result = runner.invoke(
            app,
            ["unmask", str(cfg_path), str(tmp_path / "masked.csv"), "--table", "nope"],
        )
        assert result.exit_code == EXIT_INPUT


class TestUnmaskVaultError:
    """The CLI must map typed VaultError to EXIT_INPUT, not EXIT_RUNTIME."""

    def _minimal_setup(self, tmp_path: Path) -> tuple[Path, Path, Path]:
        """Return (cfg_path, masked_path, vault_path) with minimum valid inputs."""
        src = tmp_path / "accounts.csv"
        pd.DataFrame({"ssn": ["123-45-6789"]}).to_csv(src, index=False)
        cfg = {
            "version": 2,
            "global_settings": {"seed": 42, "mask_secret_ref": TEST_MASK_SECRET_REF},
            "sources": {"accounts": csv_source(src)},
            "tables": [
                {
                    "name": "accounts",
                    "columns": [
                        {
                            "name": "ssn",
                            "strategy": "fpe",
                            "namespace": "ssn_identity",
                            "provider_config": {"charset": "digits"},
                        }
                    ],
                }
            ],
            "targets": {
                "accounts": {
                    "type": "file",
                    "format": "csv",
                    "path": str(tmp_path / "masked.csv"),
                }
            },
        }
        cfg_path = tmp_path / "pipeline.yaml"
        cfg_path.write_text(yaml.safe_dump(cfg), encoding="utf-8")

        masked = tmp_path / "masked.csv"
        masked.write_text("ssn\n999-00-1234\n", encoding="utf-8")

        # dummy vault file -- just needs to exist for Typer's exists=True check
        vault_path = tmp_path / "vault.bin"
        vault_path.write_bytes(b"dummy")

        return cfg_path, masked, vault_path

    def test_vault_protocol_version_mismatch_exits_usage(self, tmp_path: Path) -> None:
        from decoy_engine import VaultError

        cfg_path, masked, vault_path = self._minimal_setup(tmp_path)

        def _raise(*_args: object, **_kwargs: object) -> None:
            raise VaultError(
                code="vault_protocol_version_mismatch",
                message="vault seed_protocol_version=5 does not match engine version=6",
            )

        with patch("decoy_engine.unmask_pipeline", side_effect=_raise):
            result = runner.invoke(
                app,
                [
                    "unmask",
                    str(cfg_path),
                    str(masked),
                    "--vault",
                    str(vault_path),
                ],
            )

        assert result.exit_code == EXIT_INPUT, (
            f"Expected EXIT_INPUT ({EXIT_INPUT}), got {result.exit_code}. output={result.output!r}"
        )
        combined = (result.output or "") + (result.stderr if hasattr(result, "stderr") else "")
        assert "version" in combined.lower() or "mismatch" in combined.lower(), (
            f"Expected version/mismatch wording in output, got: {combined!r}"
        )
        assert "re-mask" in combined.lower() or "engine" in combined.lower(), (
            f"Expected migration hint in output, got: {combined!r}"
        )

    def test_vault_protocol_version_mismatch_json_exits_usage(self, tmp_path: Path) -> None:
        from decoy_engine import VaultError

        cfg_path, masked, vault_path = self._minimal_setup(tmp_path)

        def _raise(*_args: object, **_kwargs: object) -> None:
            raise VaultError(
                code="vault_protocol_version_mismatch",
                message="vault seed_protocol_version=5 does not match engine version=6",
            )

        with patch("decoy_engine.unmask_pipeline", side_effect=_raise):
            result = runner.invoke(
                app,
                [
                    "unmask",
                    str(cfg_path),
                    str(masked),
                    "--vault",
                    str(vault_path),
                    "--json",
                ],
            )

        assert result.exit_code == EXIT_INPUT, (
            f"Expected EXIT_INPUT ({EXIT_INPUT}), got {result.exit_code}. output={result.output!r}"
        )
        payload = json.loads(result.output)
        assert payload["status"] == "error"
        assert "version" in payload["error"].lower() or "mismatch" in payload["error"].lower(), (
            f"Expected version/mismatch in JSON error, got: {payload['error']!r}"
        )

    def test_engine_install_line_keeps_its_bracketed_extra(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        # A vault_crypto_not_installed message that ends in `pip install 'decoy-engine[vault]'`.
        # The error print must not hand that to Rich's markup parser, which drops `[vault]` as a
        # tag. Engine 0.28.5 no longer words its own message that way (the vault uses PyNaCl, a
        # base dependency), so the engine call is patched to raise the old text.
        from decoy_engine import VaultError

        def _raise(*_args: object, **_kwargs: object) -> None:
            raise VaultError(
                code="vault_crypto_not_installed",
                message="the vault needs a package; run pip install 'decoy-engine[vault]'",
            )

        cfg_path, masked, vault_path = self._minimal_setup(tmp_path)
        monkeypatch.setattr("decoy_engine.unmask_pipeline", _raise)
        result = runner.invoke(
            app, ["unmask", str(cfg_path), str(masked), "--vault", str(vault_path)]
        )
        assert result.exit_code == EXIT_INPUT, result.output
        flat = _flatten(result.output)
        assert "vault_crypto_not_installed" in flat, flat
        assert "decoy-engine[vault]" in flat, flat

    def test_other_vault_error_code_exits_usage(self, tmp_path: Path) -> None:
        from decoy_engine import VaultError

        cfg_path, masked, vault_path = self._minimal_setup(tmp_path)

        def _raise(*_args: object, **_kwargs: object) -> None:
            raise VaultError(
                code="vault_decrypt_failed",
                message="AEAD decryption failed; wrong seed or corrupted vault",
            )

        with patch("decoy_engine.unmask_pipeline", side_effect=_raise):
            result = runner.invoke(
                app,
                [
                    "unmask",
                    str(cfg_path),
                    str(masked),
                    "--vault",
                    str(vault_path),
                ],
            )

        assert result.exit_code == EXIT_INPUT, (
            f"Expected EXIT_INPUT ({EXIT_INPUT}) for vault_decrypt_failed, "
            f"got {result.exit_code}. output={result.output!r}"
        )


@pytest.fixture
def csv_with_pan(tmp_path: Path) -> Path:
    """Luhn-valid PAN column -- `decoy init` scaffolds it to `strategy: fpe`
    (`_INFERENCE_TABLE` -> pan detector), matching the shape of
    `csv_with_date_zip_pan_id` in test_init_command.py."""
    csv = tmp_path / "accounts.csv"
    pd.DataFrame(
        {
            "card_number": [
                "4111111111111111",
                "4012888888881881",
                "5500005555555559",
                "4000000000000002",
            ],
        }
    ).to_csv(csv, index=False)
    return csv


class TestUnmaskConsoleSurfacesReversedUnverified:
    """Real-world reproduction: `decoy init` scaffolds an fpe column for a
    PAN, `decoy run` masks it under the mask secret, and `decoy unmask`
    decrypts it back with status `reversed_unverified` (FF1 is
    unauthenticated, so the engine never reports it as plain `reversed`).
    The console summary must count that column in its own term and print the
    "may be WRONG plaintext" caveat, not only `--json`.
    """

    def test_console_summary_reports_reversed_unverified_under_a_secret(
        self, csv_with_pan: Path, tmp_path: Path
    ) -> None:
        out_cfg = tmp_path / "pipeline.yaml"
        init_result = runner.invoke(
            app, ["init", str(csv_with_pan), "--has-header", "--output", str(out_cfg), "--quiet"]
        )
        assert init_result.exit_code == 0, init_result.output
        # `decoy unmask` reads the secret from the YAML ref, so the run uses it too.
        scaffold = yaml.safe_load(out_cfg.read_text(encoding="utf-8"))
        out_cfg.write_text(yaml.safe_dump(with_mask_secret(scaffold)), encoding="utf-8")

        run_result = runner.invoke(app, ["run", str(out_cfg)])
        assert run_result.exit_code == 0, run_result.output

        # The scaffold's bare target lands in the run folder under `out/`.
        (masked,) = (tmp_path / "out").rglob("accounts.masked.csv")

        out = tmp_path / "recovered.csv"
        unmask_result = runner.invoke(
            app,
            ["unmask", str(out_cfg), str(masked), "--output", str(out)],
        )
        assert unmask_result.exit_code == 0, unmask_result.output
        # Rich wraps the summary across physical lines under a narrow width
        # (the CliRunner default is 80), so collapse ALL whitespace before
        # matching -- a substring check on a single physical line would give a
        # false pass/fail purely from the terminal width.
        flat = _flatten(unmask_result.output)

        # Pin the EXACT contract, not just "some 4th term exists": ordinary
        # `reversed` MUST stay 0 (this fpe reversal is NOT authenticated), and
        # the unverified reversal MUST be its own count of 1. A future impl
        # that wrongly folds unverified into `reversed` fails both halves.
        assert "0 column(s) reversed" in flat, flat
        assert "1 reversed (unverified)" in flat, flat
        # The authentication caveat must reach the console, not just --json.
        assert "wrong plaintext" in flat.lower() or "unauthenticated" in flat.lower(), (
            f"missing authentication warning note: {flat!r}"
        )
        # And the round trip is real: the scaffolded PAN column comes back exactly.
        original = pd.read_csv(csv_with_pan, dtype=str)
        recovered = pd.read_csv(out, dtype=str)
        pan = next(
            c
            for c in original.columns
            if c in recovered.columns and original[c].str.isdigit().all()
        )
        assert list(recovered[pan]) == list(original[pan])

    def test_no_secret_unmask_of_the_scaffold_refuses_with_the_registered_code(
        self, csv_with_pan: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """The job_seed reversal this class used to exercise no longer exists:
        without a secret the scaffold's keyed run is refused before any output."""
        out_cfg = tmp_path / "pipeline.yaml"
        assert (
            runner.invoke(
                app,
                ["init", str(csv_with_pan), "--has-header", "--output", str(out_cfg), "--quiet"],
            ).exit_code
            == 0
        )
        monkeypatch.delenv("DECOY_MASK_SECRET", raising=False)
        run_result = runner.invoke(app, ["run", str(out_cfg)])
        assert run_result.exit_code == EXIT_INPUT, run_result.output
        assert "missing_mask_secret" in run_result.output
        assert not list(tmp_path.rglob("accounts.masked.csv"))


def _multitable_cfg(tmp_path: Path) -> tuple[Path, Path]:
    """A two-table mask config where only `accounts` is present in the input.
    `accounts.card` is fpe (an unauthenticated reversal ->
    reversed_unverified); `orders` is configured but never masked to a file,
    so unmasking the accounts file alone yields a `table_missing` pseudo-entry
    for orders. Returns (config_path, masked_accounts_path)."""
    src = tmp_path / "acc.csv"
    pd.DataFrame({"card": ["4111111111111111", "4012888888881881", "5500005555555559"]}).to_csv(
        src, index=False
    )
    masked = tmp_path / "acc.masked.csv"
    cfg = {
        "version": 2,
        "global_settings": {"seed": 42, "mask_secret_ref": TEST_MASK_SECRET_REF},
        "sources": {"accounts": csv_source(src)},
        "tables": [
            {
                "name": "accounts",
                "columns": [
                    {
                        "name": "card",
                        "strategy": "fpe",
                        "namespace": "pan_ns",
                        "provider_config": {"charset": "digits"},
                    }
                ],
            },
            {
                "name": "orders",
                "columns": [
                    {
                        "name": "order_id",
                        "strategy": "fpe",
                        "namespace": "ord_ns",
                        "provider_config": {"charset": "digits"},
                    }
                ],
            },
        ],
        "targets": {"accounts": {"type": "file", "format": "csv", "path": str(masked)}},
    }
    cfg_path = tmp_path / "pipeline.yaml"
    cfg_path.write_text(yaml.safe_dump(cfg), encoding="utf-8")
    result = runner.invoke(app, ["run", str(cfg_path)])
    assert result.exit_code == 0, result.output
    assert masked.exists()
    return cfg_path, masked


class TestUnmaskSummaryIsCompleteCensus:
    """Class-level guard: the human summary
    must be a COMPLETE census -- every real column entry lands in exactly one
    surfaced bucket, and absent tables are reported apart from columns. The
    original fix closed only `reversed_unverified`; `vault_miss` and
    `table_missing` were still un-surfaced, so the arithmetic still lied.
    """

    def test_census_invariant_holds_with_reversed_unverified_and_table_missing(
        self, tmp_path: Path
    ) -> None:
        cfg_path, masked = _multitable_cfg(tmp_path)
        out = tmp_path / "recovered.csv"
        plain = _assert_census_complete(cfg_path, masked, out, "--table", "accounts")
        flat = _flatten(plain)
        # The absent table is surfaced as its OWN clause, never counted as a
        # column, and its note names the table (not the "*" placeholder).
        assert "0 column(s) reversed" in flat, flat
        assert "1 reversed (unverified)" in flat, flat
        assert "1 configured table(s) not in this input" in flat, flat
        assert "note: orders:" in flat, flat

    def test_vault_miss_is_counted_and_census_holds(self, tmp_path: Path) -> None:
        # vault_miss arises when a vault is present but reverses NO value of a
        # requested column. Build two vaults under the SAME seed from DIFFERENT
        # data, then unmask dataset-1's output with dataset-2's vault: the seed
        # matches (so no key-mismatch error) but no masked value is a key in it.
        def _cfg(src: Path, out: Path) -> dict:
            return {
                "version": 2,
                "global_settings": {"seed": 42, "mask_secret_ref": TEST_MASK_SECRET_REF},
                "sources": {"accounts": csv_source(src)},
                "tables": [
                    {
                        "name": "accounts",
                        "columns": [
                            {
                                "name": "email",
                                "strategy": "hash",
                                "namespace": "email_ns",
                                "vault": True,
                            }
                        ],
                    }
                ],
                "targets": {"accounts": {"type": "file", "format": "csv", "path": str(out)}},
            }

        src1 = tmp_path / "in1.csv"
        pd.DataFrame({"email": [f"user{i}@x.com" for i in range(10)]}).to_csv(src1, index=False)
        out1 = tmp_path / "out1.csv"
        cfg1 = tmp_path / "cfg1.yaml"
        cfg1.write_text(yaml.safe_dump(_cfg(src1, out1)), encoding="utf-8")
        vault_a = tmp_path / "vaultA.bin"
        assert runner.invoke(app, ["run", str(cfg1), "--vault", str(vault_a)]).exit_code == 0

        src2 = tmp_path / "in2.csv"
        pd.DataFrame({"email": [f"alt{i}@x.com" for i in range(10)]}).to_csv(src2, index=False)
        out2 = tmp_path / "out2.csv"
        cfg2 = tmp_path / "cfg2.yaml"
        cfg2.write_text(yaml.safe_dump(_cfg(src2, out2)), encoding="utf-8")
        vault_b = tmp_path / "vaultB.bin"
        assert runner.invoke(app, ["run", str(cfg2), "--vault", str(vault_b)]).exit_code == 0

        out = tmp_path / "recovered.csv"
        plain = _assert_census_complete(cfg1, out1, out, "--vault", str(vault_b))
        flat = _flatten(plain)
        # The vault_miss column is counted (not dropped to nowhere) and noted.
        assert "1 vault-miss" in flat, flat
        assert "0 column(s) reversed" in flat, flat
        assert "note: email:" in flat, flat

    def test_a_gated_column_is_left_masked_and_reported(self, tmp_path: Path) -> None:
        cfg_path = _pipeline(tmp_path)
        cfg = yaml.safe_load(cfg_path.read_text(encoding="utf-8"))
        cfg["tables"][0]["columns"][0]["when"] = "email == 'a@x.com'"
        cfg_path.write_text(yaml.safe_dump(cfg), encoding="utf-8")
        assert runner.invoke(app, ["run", str(cfg_path)]).exit_code == 0
        masked, out = tmp_path / "masked.csv", tmp_path / "recovered.csv"
        flat = _flatten(_assert_census_complete(cfg_path, masked, out))
        assert "1 not reversed (mixed)" in flat, flat
        assert "warning: column 'ssn'" in flat, flat
        assert flat.count("a `when:` gate masked some rows only") == 1, flat
        before = pd.read_csv(masked, dtype=str)["ssn"].tolist()
        assert pd.read_csv(out, dtype=str)["ssn"].tolist() == before
        res = runner.invoke(app, ["unmask", str(cfg_path), str(masked), "-o", str(out), "--json"])
        payload = json.loads(res.output)
        entry = next(e for e in payload["columns"] if e["column"] == "ssn")
        assert (entry["status"], entry["cause"]) == ("not_reversed_mixed", "when_gate")
        assert len(payload["warnings"]) == 1

    def test_a_passthrough_column_is_counted_by_its_status(self, tmp_path: Path) -> None:
        cfg_path = _pipeline(tmp_path)
        cfg = yaml.safe_load(cfg_path.read_text(encoding="utf-8"))
        cfg["tables"][0]["columns"][1] = {"name": "email", "strategy": "passthrough"}
        cfg_path.write_text(yaml.safe_dump(cfg), encoding="utf-8")
        assert runner.invoke(app, ["run", str(cfg_path)]).exit_code == 0
        masked, out = tmp_path / "masked.csv", tmp_path / "recovered.csv"
        plain = _assert_census_complete(cfg_path, masked, out)
        res = runner.invoke(app, ["unmask", str(cfg_path), str(masked), "-o", str(out), "--json"])
        entry = next(e for e in json.loads(res.output)["columns"] if e["column"] == "email")
        assert entry["status"] in ("kept", "irreversible")  # the engine version decides
        assert _displayed_counts(plain)[entry["status"]] == 1

    def test_a_vaulted_faker_with_no_namespace_round_trips(self, tmp_path: Path) -> None:
        cfg_path = _pipeline(tmp_path)
        cfg = yaml.safe_load(cfg_path.read_text(encoding="utf-8"))
        cfg["tables"][0]["columns"][1] = {
            "name": "email",
            "strategy": "faker",
            "provider": "person_email",
            "vault": True,
        }
        cfg_path.write_text(yaml.safe_dump(cfg), encoding="utf-8")
        vault, out = tmp_path / "v.bin", tmp_path / "recovered.csv"
        assert runner.invoke(app, ["run", str(cfg_path), "--vault", str(vault)]).exit_code == 0
        args = ["unmask", str(cfg_path), str(tmp_path / "masked.csv"), "-o", str(out)]
        res = runner.invoke(app, [*args, "--vault", str(vault)])
        assert res.exit_code == 0, res.output
        source = pd.read_csv(tmp_path / "accounts.csv", dtype=str)
        assert pd.read_csv(out, dtype=str)["email"].tolist() == source["email"].tolist()


class TestUnmaskShowsTheEngineWarnings:
    def test_lost_composite_keys_show_in_both_modes(self, tmp_path: Path) -> None:
        """A key with one empty part is masked to empty in both parts: unmask counts the rows."""
        keys = pd.DataFrame(
            {"a": ["100000001", "100000002", "100000003"], "b": ["200000001", "", "200000003"]}
        )
        keys.to_csv(tmp_path / "p.csv", index=False)
        keys.to_csv(tmp_path / "c.csv", index=False)
        rule = {"strategy": "fpe", "namespace": "k", "provider_config": {"charset": "digits"}}
        columns = [{"name": "a", **rule}, {"name": "b", **rule}]
        cfg = {
            "version": 2,
            "global_settings": {"mask_secret_ref": TEST_MASK_SECRET_REF},
            "sources": {t: csv_source(tmp_path / f"{t}.csv") for t in ("p", "c")},
            "tables": [{"name": t, "columns": columns} for t in ("p", "c")],
            "relationships": [
                {
                    "parent": {"table": "p", "columns": ["a", "b"]},
                    "namespace": "k",
                    "children": [{"table": "c", "columns": ["a", "b"]}],
                    "orphan_policy": "fail",
                }
            ],
            "targets": {
                t: {"type": "file", "format": "csv", "path": str(tmp_path / f"{t}.masked.csv")}
                for t in ("p", "c")
            },
        }
        cfg_path = tmp_path / "composite.yaml"
        cfg_path.write_text(yaml.safe_dump(cfg), encoding="utf-8")
        run = runner.invoke(app, ["run", str(cfg_path)])
        assert run.exit_code == 0, run.output
        args = ["unmask", str(cfg_path), str(tmp_path / "c.masked.csv"), "--table", "c"]
        args += ["-o", str(tmp_path / "back.csv")]
        payload = json.loads(runner.invoke(app, [*args, "--json"]).output)
        assert len(payload["warnings"]) == 2, payload
        flat = _flatten(runner.invoke(app, args).output)
        for warning in payload["warnings"]:
            assert "1 row(s) have a null key" in warning
            assert flat.count(_flatten(warning)) == 1, flat
        assert flat.count("1 row(s) have a null key") == 2, flat


class TestUnmaskUnlistedForeignKey:
    @pytest.mark.parametrize("child", ["customer", "customer[/bold]"])
    def test_a_column_that_may_hold_the_parent_value_gets_one_note(
        self, tmp_path: Path, child: str
    ) -> None:
        """The unmask pipeline does not list the child key, which holds its parent's masked key. (`run` asks for every source column, so the column is dropped after the run.)"""
        ids = ["100000001", "100000002", "100000003"]
        pd.DataFrame({"id": ids}).to_csv(tmp_path / "customers.csv", index=False)
        pd.DataFrame({child: ids, "note": ["x", "y", "z"]}).to_csv(
            tmp_path / "orders.csv", index=False
        )
        fpe = {"strategy": "fpe", "namespace": "k", "provider_config": {"charset": "digits"}}
        cfg = {
            "version": 2,
            "global_settings": {"mask_secret_ref": TEST_MASK_SECRET_REF},
            "sources": {t: csv_source(tmp_path / f"{t}.csv") for t in ("customers", "orders")},
            "tables": [
                {"name": "customers", "columns": [{"name": "id", **fpe}]},
                {
                    "name": "orders",
                    "columns": [
                        {"name": child, **fpe},
                        {"name": "note", "strategy": "redact"},
                    ],
                },
            ],
            "relationships": [
                {
                    "parent": {"table": "customers", "columns": ["id"]},
                    "namespace": "k",
                    "children": [{"table": "orders", "columns": [child]}],
                    "orphan_policy": "fail",
                }
            ],
            "targets": {
                t: {"type": "file", "format": "csv", "path": str(tmp_path / f"{t}.masked.csv")}
                for t in ("customers", "orders")
            },
        }
        cfg_path = tmp_path / "fk.yaml"
        cfg_path.write_text(yaml.safe_dump(cfg), encoding="utf-8")
        run = runner.invoke(app, ["run", str(cfg_path)])
        assert run.exit_code == 0, run.output
        del cfg["tables"][1]["columns"][0]
        cfg_path.write_text(yaml.safe_dump(cfg), encoding="utf-8")
        masked = tmp_path / "orders.masked.csv"
        args = ["unmask", str(cfg_path), str(masked), "--table", "orders"]
        res = runner.invoke(app, [*args, "-o", str(tmp_path / "back.csv")])
        assert res.exit_code == 0, res.output
        flat = _flatten(res.output)
        assert flat.count("may still hold its parent's masked value") == 1, flat
        assert f"note: {child}:" in flat, flat
        held = pd.read_csv(masked, dtype=str)[child].tolist()
        assert not any(value in flat for value in [*ids, *held]), flat


class TestUnmaskArchiveTarget:
    def test_zip_member_is_owner_only(self, tmp_path: Path) -> None:
        import zipfile

        cfg_path = _run_mask(tmp_path)
        out = tmp_path / "recovered.csv.zip"
        result = runner.invoke(
            app, ["unmask", str(cfg_path), str(tmp_path / "masked.csv"), "--output", str(out)]
        )
        assert result.exit_code == 0, result.output
        with zipfile.ZipFile(out) as archive:
            (info,) = archive.infolist()
            assert info.filename == "recovered.csv"
            assert (info.external_attr >> 16) & 0o777 == 0o600
