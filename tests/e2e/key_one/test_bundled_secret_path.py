"""KEY-ONE C1: the bundled mask files carry a secret path, and the refusal shows the fix.

On the current engine pin `config_is_keyed` is false for `mask_example.yaml` and `minimal`
(their `faker` rules draw from the seed), so they are named here by hand. A declared reference is
always preflighted, so both refuse when the variable is unset. After the pin moves (C3) the
classifier finds them and this list is derived.
"""

from __future__ import annotations

import re
from pathlib import Path

import pandas as pd
import pytest
from typer.testing import CliRunner

from decoy.__main__ import app
from decoy._config_file import load_pipeline
from decoy._mask_secret_guidance import SECRET_REMEDIES
from decoy.cli.exit_codes import exit_code_for
from tests.keyed_secret import TEST_MASK_SECRET

runner = CliRunner()

ENV = "DECOY_MASK_SECRET"
ROOT = Path(__file__).resolve().parents[3]
BY_HAND = ("examples/mask_example.yaml", "src/decoy/templates/minimal.yaml")
TWIN = "src/decoy/templates/minimal.decoy"

_COLUMNS = {
    "first_name": "Alice",
    "last_name": "Anderson",
    "email": "a@example.com",
    "phone": "212-555-0101",
    "ssn": "111-22-3333",
    "account_number": "AC10001",
    "account_status": "active",
}


def _stage(rel: str, tmp_path: Path) -> Path:
    """Copy the bundled file next to a 3-row CSV, with the source and target paths local."""
    src = ROOT / rel
    cfg_path = tmp_path / src.name
    text = src.read_text(encoding="utf-8")
    cfg_path.write_text(text, encoding="utf-8")
    config = load_pipeline(cfg_path, text=text).config
    cols = [c["name"] for t in config["tables"] for c in t["columns"]]
    pd.DataFrame({c: [_COLUMNS[c]] * 3 for c in cols}).to_csv(tmp_path / "input.csv", index=False)
    return cfg_path


def _outputs(folder: Path) -> list[Path]:
    """Every CSV under the folder except the input the test wrote."""
    return sorted(p for p in folder.rglob("*.csv") if p.name != "input.csv")


@pytest.mark.parametrize("rel", [*BY_HAND, TWIN])
def test_every_bundled_mask_file_has_a_secret_path(
    rel: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """AT-C2: the file declares the reference; set, `decoy run` passes; unset, it refuses."""
    cfg_path = _stage(rel, tmp_path)
    monkeypatch.chdir(tmp_path)
    config = load_pipeline(cfg_path, text=cfg_path.read_text(encoding="utf-8")).config
    assert config["global_settings"]["mask_secret_ref"] == f"env:{ENV}"

    monkeypatch.delenv(ENV, raising=False)
    refused = runner.invoke(app, ["run", cfg_path.name])
    from decoy_engine.keyprovider import MissingMaskSecret

    assert refused.exit_code == exit_code_for(MissingMaskSecret()), refused.output
    flat = re.sub(r"\s+", " ", refused.output)
    assert "missing_mask_secret" in flat, refused.output
    assert f"export {ENV}=" in flat, refused.output
    assert _outputs(tmp_path) == []

    monkeypatch.setenv(ENV, TEST_MASK_SECRET)
    ok = runner.invoke(app, ["run", cfg_path.name])
    assert ok.exit_code == 0, ok.output
    assert _outputs(tmp_path) != []


def test_missing_secret_remedy_shows_the_export_line() -> None:
    """The text a fresh user meets names the one-line fix, not only 'check the reference'."""
    text = SECRET_REMEDIES["missing_mask_secret"]
    assert f"export {ENV}=$(openssl rand -hex 32)" in text
    assert "decoy explain keys" in text


def _indented(block: str) -> str:
    return "".join(f"  {line}\n" for line in block.splitlines())


def test_the_shipped_copies_match_the_guidance_constants() -> None:
    """Each shipped declared-reference comment is its constant, so the wording cannot drift."""
    from decoy import _mask_secret_guidance as g

    example = (ROOT / BY_HAND[0]).read_text(encoding="utf-8")
    minimal_yaml = (ROOT / BY_HAND[1]).read_text(encoding="utf-8")
    minimal_decoy = (ROOT / TWIN).read_text(encoding="utf-8")
    assert _indented(g.YAML_COMMENT_DECLARED) in example
    assert _indented(g.YAML_COMMENT_DECLARED) in minimal_yaml
    assert minimal_decoy.startswith(g.DECOY_COMMENT_DECLARED)


def test_the_example_header_does_not_pair_the_flag_with_the_declared_ref() -> None:
    """The CLI refuses `--mask-secret` and a declared ref together, so the header must say so."""
    header = (ROOT / BY_HAND[0]).read_text(encoding="utf-8").split("version: 2")[0]
    assert "remove the ref" in header
    assert "or pass the\n# equivalent" not in header
