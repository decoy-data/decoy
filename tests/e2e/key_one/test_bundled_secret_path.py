"""KEY-ONE C1: the bundled mask files carry a secret path, and the refusal shows the fix.

`mask_example.yaml` declares the reference. A declared reference is always preflighted, so the run
refuses when the variable is unset. `minimal` stays unkeyed and undeclared until the keyed flip
(C3), which derives this list from the classifier.
"""

from __future__ import annotations

import re
from pathlib import Path

import pandas as pd
import pytest
import yaml
from typer.testing import CliRunner

from decoy.__main__ import app
from decoy._config_file import load_pipeline
from decoy._mask_secret_guidance import SECRET_REMEDIES, config_is_keyed
from decoy.cli.exit_codes import exit_code_for
from tests.e2e.test_bundled_templates_e2e import _SAMPLE_VALUES
from tests.keyed_secret import TEST_MASK_SECRET

runner = CliRunner()

ENV = "DECOY_MASK_SECRET"
ROOT = Path(__file__).resolve().parents[3]
EXAMPLE = "examples/mask_example.yaml"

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
    config = load_pipeline(src, text=text).config
    cols = [c["name"] for t in config["tables"] for c in t["columns"]]
    pd.DataFrame({c: _SAMPLE_VALUES.get(c) or [_COLUMNS[c]] * 3 for c in cols}).to_csv(
        tmp_path / "input.csv", index=False
    )
    for descriptor in config["sources"].values():
        descriptor["path"] = str(tmp_path / "input.csv")
    for descriptor in config["targets"].values():
        descriptor["path"] = str(tmp_path / "masked.csv")
    cfg_path.write_text(yaml.safe_dump(config, sort_keys=False), encoding="utf-8")
    return cfg_path


def _outputs(folder: Path) -> list[Path]:
    """Every CSV under the folder except the input the test wrote."""
    return sorted(p for p in folder.rglob("*.csv") if p.name != "input.csv")


def _keyed_bundled_files() -> list[str]:
    """Every bundled mask file the engine classifies as keyed, found by walking the folders."""
    found = []
    for folder, pattern in (("examples", "*.yaml"), ("src/decoy/templates", "*.yaml")):
        for path in sorted((ROOT / folder).glob(pattern)):
            config = yaml.safe_load(path.read_text(encoding="utf-8"))
            if config_is_keyed(config):
                found.append(str(path.relative_to(ROOT)))
    return found


@pytest.mark.parametrize("rel", _keyed_bundled_files())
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


def test_the_keyed_set_is_the_three_templates_and_the_example() -> None:
    """The folder walk finds the compliance templates and the example; `minimal` is outside it."""
    assert _keyed_bundled_files() == [
        "examples/mask_example.yaml",
        "src/decoy/templates/gdpr.yaml",
        "src/decoy/templates/hipaa.yaml",
        "src/decoy/templates/pci.yaml",
    ]


@pytest.mark.parametrize("name", ["hipaa", "pci", "gdpr"])
def test_the_decoy_twin_declares_the_same_reference(name: str) -> None:
    text = (ROOT / "src/decoy/templates" / f"{name}.decoy").read_text(encoding="utf-8")
    assert 'secret ref("env:DECOY_MASK_SECRET")' in text


def test_missing_secret_remedy_shows_the_export_line() -> None:
    """The text a fresh user meets names the one-line fix, not only 'check the reference'."""
    text = SECRET_REMEDIES["missing_mask_secret"]
    assert f"export {ENV}=$(openssl rand -hex 32)" in text
    assert "decoy explain keys" in text


def test_missing_secret_remedy_keeps_the_original_key_for_reversal() -> None:
    """`unmask` and vault reports show this text too: a fresh key there reverses to wrong plaintext."""
    text = SECRET_REMEDIES["missing_mask_secret"]
    assert "same secret the mask run used" in text
    assert text.index("same secret the mask run used") < text.index("export ")
    assert "For a new key only" in text


def _indented(block: str) -> str:
    return "".join(f"  {line}\n" for line in block.splitlines())


def test_the_shipped_copy_matches_the_guidance_constant() -> None:
    """The example's declared-reference comment is the constant, so the wording cannot drift."""
    from decoy import _mask_secret_guidance as g

    example = (ROOT / EXAMPLE).read_text(encoding="utf-8")
    assert _indented(g.YAML_COMMENT_DECLARED) in example


def test_the_example_header_does_not_pair_the_flag_with_the_declared_ref() -> None:
    """The CLI refuses `--mask-secret` and a declared ref together, so the header must say so."""
    header = (ROOT / EXAMPLE).read_text(encoding="utf-8").split("version: 2")[0]
    assert "remove the ref" in header
    assert "or pass the\n# equivalent" not in header
