"""End-to-end tests for `decoy demo`.

CLI.3 commit 3 (2026-06-02): rewritten against the V2 demo body.
Pre-rewrite the file exercised the V1 demo flow (scan -> FORECAST ->
hash-based mask via the deleted Masker class) + the multi-table
FK-via-hash flow. Both are dead since the V1 scan rework and the
V1 graph runner removal. The new cells verify (a) help text renders, (b) the
single-table demo runs end-to-end and produces customers_masked.csv,
(c) the retired --ref and --rows flags are unknown options (exit 2).
"""

from __future__ import annotations

import json as _json
import os
from pathlib import Path

import pandas as pd
import pytest
from typer.testing import CliRunner

from decoy.__main__ import app

runner = CliRunner()


# --------------------------------------------------------------------------
# Help text
# --------------------------------------------------------------------------


def test_demo_help_includes_examples():
    result = runner.invoke(app, ["demo", "--help"])
    assert result.exit_code == 0
    assert "Examples:" in result.stdout
    assert "See also:" in result.stdout


def test_demo_help_lists_no_ref_or_rows_flag():
    """--ref and --rows are removed, so --help never names them."""
    result = runner.invoke(app, ["demo", "--help"])
    assert result.exit_code == 0
    assert "--ref" not in result.stdout
    assert "--rows" not in result.stdout


# --------------------------------------------------------------------------
# Single-table flow (V2 spine)
# --------------------------------------------------------------------------


def test_demo_runs_end_to_end(tmp_path: Path):
    """The new single-table demo: write customers.csv -> scan ->
    V2 mask -> customers_masked.csv. The FORECAST step is dropped (no
    V2 successor); the sample CSV name changed from patients to
    customers to match the V2 demo body."""
    out_dir = tmp_path / "demo"
    result = runner.invoke(app, ["demo", "--dir", str(out_dir)])
    assert result.exit_code == 0, result.output

    assert (out_dir / "customers.csv").exists()
    assert (out_dir / "customers_masked.csv").exists()
    assert (out_dir / "scan.json").exists()
    assert (out_dir / "pipeline.yaml").exists()
    # FORECAST step deleted in the V1 scan rework; no forecast.json.
    assert not (out_dir / "forecast.json").exists()

    masked = (out_dir / "customers_masked.csv").read_text()
    # PII columns are either faker-replaced or redacted.
    assert "alice@example.com" not in masked
    assert "111-22-3333" not in masked
    assert "REDACTED" in masked


def test_demo_scan_is_a_value_free_scan_set_that_the_readers_open(tmp_path: Path):
    """AT-D6b: the saved scan the demo writes is `scan-set/v1`, holds no cell value, and
    `scan show` and `scan fields` read it."""
    out_dir = tmp_path / "demo"
    assert runner.invoke(app, ["demo", "--dir", str(out_dir)]).exit_code == 0
    scan_json = out_dir / "scan.json"

    text = scan_json.read_text()
    assert _json.loads(text)["scan_schema"] == "scan-set/v1"
    for cell in ("alice@example.com", "111-22-3333", "Alice", "Anderson"):
        assert cell not in text

    fields = runner.invoke(app, ["scan", "fields", str(scan_json)])
    assert fields.exit_code == 0, fields.output
    show = runner.invoke(app, ["scan", "show", str(scan_json), "ssn"])
    assert show.exit_code == 0, show.output


def test_demo_json_envelope(tmp_path: Path):
    """JSON envelope shape: V2 demo carries `pii_columns` but no
    `top_disguise` (FORECAST step deleted)."""
    out_dir = tmp_path / "demo"
    result = runner.invoke(app, ["demo", "--dir", str(out_dir), "--json"])
    assert result.exit_code == 0
    payload = _json.loads(result.stdout)
    assert payload["command"] == "demo"
    assert payload["variant"] == "single"
    assert payload["status"] == "ok"
    assert payload["pii_columns"] >= 3
    assert "top_disguise" not in payload


def test_demo_quiet_produces_empty_stdout(tmp_path: Path):
    out_dir = tmp_path / "demo"
    result = runner.invoke(app, ["demo", "--dir", str(out_dir), "--quiet"])
    assert result.exit_code == 0
    assert result.stdout == ""
    assert (out_dir / "customers_masked.csv").exists()


def test_demo_writes_masked_csv_with_same_row_count_as_sample(tmp_path: Path):
    """Sample CSV is 10 rows (constant; see demo._write_sample_csv).
    Masked output preserves the row count."""
    out_dir = tmp_path / "demo"
    result = runner.invoke(app, ["demo", "--dir", str(out_dir), "--quiet"])
    assert result.exit_code == 0
    source = pd.read_csv(out_dir / "customers.csv")
    masked = pd.read_csv(out_dir / "customers_masked.csv")
    assert len(masked) == len(source)


def test_demo_masked_pipeline_yaml_is_v2_shape(tmp_path: Path):
    """The pipeline.yaml the demo writes is a valid V2 PipelineConfig:
    version: 2, sources/tables/targets blocks. FC-1 (2026-06-02): the
    top-level `mode:` field is gone; per-table kind is inferred from
    `columns` vs `generate_columns` presence. The demo's single table
    declares `columns`, making it mask-kind."""
    import yaml as _yaml

    out_dir = tmp_path / "demo"
    result = runner.invoke(app, ["demo", "--dir", str(out_dir), "--quiet"])
    assert result.exit_code == 0
    cfg = _yaml.safe_load((out_dir / "pipeline.yaml").read_text(encoding="utf-8"))
    assert cfg.get("version") == 2
    assert "sources" in cfg
    assert "tables" in cfg
    assert "targets" in cfg
    # Per-table kind: demo's single table is mask-kind.
    assert all(t.get("columns") for t in cfg["tables"])


def test_demo_keyed_faker_rules_run_with_a_demo_secret_that_is_never_printed(tmp_path: Path):
    """The faker rules are keyed (deterministic): the demo makes a secret, supplies it through
    `mask_secret_ref`, keeps the file owner-only, and never prints its value."""
    out = tmp_path / "one"
    outputs = []
    for _ in range(2):  # a rerun in the same folder reuses the secret
        result = runner.invoke(app, ["demo", "--dir", str(out), "--json"])
        assert result.exit_code == 0, result.output
        secret = (out / "demo.secret").read_text(encoding="ascii")
        assert secret not in result.output
        outputs.append((out / "customers_masked.csv").read_text(encoding="utf-8"))
    assert outputs[0] != (out / "customers.csv").read_text(encoding="utf-8")
    assert outputs[0] == outputs[1]  # deterministic: same secret, same output
    if os.name != "nt":
        assert ((out / "demo.secret").stat().st_mode & 0o077) == 0


def test_demo_secret_is_random_per_folder_and_flagged_in_the_pipeline(tmp_path: Path):
    """No fixed secret ships in the source: two folders get two different secrets, and the
    demo pipeline.yaml says the secret is for the demo only."""
    secrets_seen = []
    for name in ("a", "b"):
        out = tmp_path / name
        assert runner.invoke(app, ["demo", "--dir", str(out), "--json"]).exit_code == 0
        secrets_seen.append((out / "demo.secret").read_text(encoding="ascii"))
        head = (out / "pipeline.yaml").read_text(encoding="utf-8").splitlines()[0]
        assert head.startswith("# demo-only secret;")
        assert "decoy explain keys" in head
    assert secrets_seen[0] != secrets_seen[1]
    assert all(len(s) == 64 for s in secrets_seen)


def test_demo_with_relative_out_dir_does_not_double_resolve(tmp_path: Path):
    """Dennis launch-readiness audit (2026-06-02) BLOCKER regression pin.

    Pre-fix: `decoy demo --dir decoy_demo` left `out_dir` as a relative
    Path. `_build_pipeline_yaml` wrote `decoy_demo/customers.csv` into
    the YAML; `_run_v2_mask` then re-resolved that against
    `pipeline_yaml.parent` (which is `decoy_demo` again), producing
    `decoy_demo/decoy_demo/customers.csv` and crashing with
    FileNotFoundError. The README quickstart is `pip install decoy &&
    decoy demo`; this bug would have killed every first-run experience.

    Fix: `demo` resolves `out_dir` to absolute up front so all derived
    paths in the YAML are absolute too. This test invokes the demo with
    a relative `--dir` from a working directory we control via chdir,
    then asserts the masked output file actually exists at the
    declared path."""
    import os

    cwd = os.getcwd()
    try:
        os.chdir(tmp_path)
        # Invoke with a RELATIVE --dir (the default invocation shape).
        result = runner.invoke(app, ["demo", "--dir", "demo_out", "--quiet"])
        assert result.exit_code == 0, result.stdout + result.stderr
        # Expected output file at the relative-to-cwd path. If the
        # double-resolve regression returns, this path is empty and the
        # actual file is at demo_out/demo_out/customers_masked.csv.
        masked = tmp_path / "demo_out" / "customers_masked.csv"
        assert masked.exists() and masked.stat().st_size > 0, (
            f"masked output missing at {masked}; the double-resolve regression may have returned"
        )
        # And the WRONG path must NOT exist.
        wrong = tmp_path / "demo_out" / "demo_out" / "customers_masked.csv"
        assert not wrong.exists(), (
            f"masked output landed at the double-resolved path "
            f"{wrong}; demo is re-resolving relative paths twice"
        )
    finally:
        os.chdir(cwd)


# --------------------------------------------------------------------------
# AT-S2a: the retired --ref and --rows flags are gone (FREEZE-SURFACE S2)
# --------------------------------------------------------------------------


@pytest.mark.parametrize("flag_args", [["--ref"], ["--rows", "50"], ["--ref", "--rows", "50"]])
def test_demo_ref_and_rows_are_unknown_options(tmp_path: Path, flag_args: list[str]):
    """AT-S2a: `demo --ref` and `demo --rows` exit 2 as unknown options and
    write nothing; the deferral exit 1 is gone."""
    out_dir = tmp_path / "demo_ref"
    result = runner.invoke(app, ["demo", *flag_args, "--dir", str(out_dir)])
    assert result.exit_code == 2
    assert "no such option" in result.output.lower()
    assert not out_dir.exists()


def test_demo_ref_helpers_are_gone():
    """AT-S2a: the never-called FK dataset builder and the deferral runner
    are deleted, not just unreachable."""
    import decoy.cli.demo as demo_module

    assert not hasattr(demo_module, "_generate_ref_datasets")
    assert not hasattr(demo_module, "_run_ref_demo")


def test_demo_secret_is_created_once_and_an_existing_file_wins(tmp_path: Path):
    """Two first runs must share one secret: the second finds the first's file and keeps it."""
    from decoy.cli.demo import _write_demo_secret

    first = _write_demo_secret(tmp_path)
    kept = first.read_bytes()
    assert _write_demo_secret(tmp_path) == first
    assert first.read_bytes() == kept
