"""KEY-ONE C3: a `decoy init` scaffold with a name column is keyed and has no `seed`."""

from __future__ import annotations

import re
from pathlib import Path

import pandas as pd
import pytest
import yaml
from typer.testing import CliRunner

from decoy import _mask_secret_guidance
from decoy.__main__ import app
from decoy._config_file import load_pipeline

runner = CliRunner()


@pytest.fixture
def names(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.chdir(tmp_path)
    pd.DataFrame(
        {
            "id": range(40),
            "first_name": ["Ann", "Bob", "Cy", "Dee"] * 10,
            "last_name": ["Lee", "Roe", "Poe", "Doe"] * 10,
        }
    ).to_csv("names.csv", index=False)
    return tmp_path


@pytest.mark.parametrize("kind", ["yaml", "decoy"])
def test_init_scaffold_is_keyed_and_has_no_seed(names: Path, kind: str) -> None:
    """AT-C5: the secret guidance is there, no `seed` line is, and `decoy validate` passes."""
    target = f"pipeline.{kind}"
    made = runner.invoke(app, ["init", "names.csv", "--has-header", "-y", "-o", target])
    assert made.exit_code == 0, made.output

    text = (names / target).read_text(encoding="utf-8")
    config = load_pipeline(Path(target), text=text).config
    from decoy_engine.secret_providers import secret_requirements_for_config

    assert secret_requirements_for_config(config)
    assert "mask secret is REQUIRED" in text
    assert _mask_secret_guidance.CODE in text
    assert "seed" not in (config.get("global_settings") or {})
    # Both formats carry the exact reference, so exporting the variable alone is enough.
    assert config["global_settings"]["mask_secret_ref"] == "env:DECOY_MASK_SECRET"
    run_lines = [ln for ln in text.splitlines() if ln.startswith("#   decoy run ")]
    assert run_lines
    assert not any("--mask-secret" in ln for ln in run_lines)
    assert "--mask-secret" not in made.output
    assert not any(line.strip().startswith("seed") for line in text.splitlines())
    if kind == "yaml":
        assert "seed" not in yaml.safe_load(text).get("global_settings", {})

    if kind == "decoy":  # the scaffold marks inferred rules `?` until a person reviews them
        (names / target).write_text(
            "\n".join(
                line if line.lstrip().startswith("#") else re.sub(r" \?$", "", line)
                for line in text.splitlines()
            )
            + "\n",
            encoding="utf-8",
        )
    checked = runner.invoke(app, ["validate", "config", target])
    assert checked.exit_code == 0, checked.output
