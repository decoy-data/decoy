"""KEY-ONE C3: a default `faker` rule is keyed by value and needs a mask secret.

AT-C2b (no reference gives the keyed refusal), AT-C7 (row order does not change values) and
AT-C9 (every command reads the same config the same way).
"""

from __future__ import annotations

import builtins
import json
import os
from pathlib import Path

import pandas as pd
import pytest
from typer.testing import CliRunner

from decoy.__main__ import app
from decoy._mask_secret_guidance import CODE
from tests.e2e.key_one._support import config_k, write_config, write_people
from tests.keyed_secret import TEST_MASK_SECRET, TEST_MASK_SECRET_ENV

runner = CliRunner()


def _read(path: Path) -> pd.DataFrame:
    return pd.read_csv(path, dtype=str, keep_default_na=False).set_index("id")


def test_no_reference_gives_the_keyed_refusal(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """AT-C2b: `K` with no `mask_secret_ref` and no variable refuses, opens no source, writes nothing."""
    monkeypatch.delenv(TEST_MASK_SECRET_ENV, raising=False)
    out = tmp_path / "out.csv"
    src = write_people(tmp_path / "people.csv")
    cfg = write_config(tmp_path / "k.yaml", config_k(src, out, secret_ref=None))

    opened: list[str] = []
    watched = {str(src), str(src.resolve())}
    real_open, real_os_open = builtins.open, os.open

    def spy_open(file, *args, **kwargs):
        if os.fspath(file) in watched:
            opened.append(os.fspath(file))
        return real_open(file, *args, **kwargs)

    def spy_os_open(path, *args, **kwargs):
        if os.fspath(path) in watched:
            opened.append(os.fspath(path))
        return real_os_open(path, *args, **kwargs)

    # The header read is the first source access; record that entry point too, since the engine
    # can read through a C-level reader that the two patches above do not see.
    reads: list[str] = []
    import decoy.cli._sources as sources

    real_prepared = sources.prepared_sources

    def spy_prepared(*args, **kwargs):
        reads.append("prepared_sources")
        return real_prepared(*args, **kwargs)

    monkeypatch.setattr(builtins, "open", spy_open)
    monkeypatch.setattr(os, "open", spy_os_open)
    monkeypatch.setattr(sources, "prepared_sources", spy_prepared)
    monkeypatch.setattr("decoy.cli.run._execute.prepared_sources", spy_prepared)

    refused = runner.invoke(app, ["run", str(cfg)])

    assert refused.exit_code != 0
    assert CODE in refused.output, refused.output
    assert "no mask secret was supplied" in " ".join(refused.output.split()), refused.output
    assert opened == []
    assert reads == []
    assert not out.exists()


def test_mask_secret_flag_counts_as_the_reference(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The early check takes `--mask-secret` into account: the flag alone lets `K` run."""
    monkeypatch.setenv(TEST_MASK_SECRET_ENV, TEST_MASK_SECRET)
    out = tmp_path / "out.csv"
    cfg = write_config(
        tmp_path / "k.yaml", config_k(write_people(tmp_path / "people.csv"), out, secret_ref=None)
    )
    ran = runner.invoke(app, ["run", str(cfg), "--mask-secret", f"env:{TEST_MASK_SECRET_ENV}"])
    assert ran.exit_code == 0, ran.output
    assert out.exists()


def test_reordered_file_keeps_values(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """AT-C7: the same rows in another order give each `id` the same masked values."""
    monkeypatch.setenv(TEST_MASK_SECRET_ENV, TEST_MASK_SECRET)
    frames = {}
    for label, order in (("in_order", None), ("shuffled", [5, 3, 1, 4, 2])):
        src = write_people(tmp_path / f"{label}_in.csv", order)
        out = tmp_path / f"{label}_out.csv"
        cfg = write_config(tmp_path / f"{label}.yaml", config_k(src, out))
        ran = runner.invoke(app, ["run", str(cfg)])
        assert ran.exit_code == 0, ran.output
        frames[label] = _read(out)

    base = frames["in_order"]
    assert base.loc["1", "first_name"] == base.loc["3", "first_name"]  # equal inputs, equal fakes
    for ident in base.index:
        assert frames["shuffled"].loc[ident, "first_name"] == base.loc[ident, "first_name"]
        assert frames["shuffled"].loc[ident, "city"] == base.loc[ident, "city"]


@pytest.mark.parametrize("explicit", [False, True], ids=["default", "explicit_true_no_namespace"])
def test_commands_agree_on_the_draw(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, explicit: bool
) -> None:
    """AT-C9 (C3 half): four commands accept `K`; the explain hash equals the run's recorded hash."""
    monkeypatch.setenv(TEST_MASK_SECRET_ENV, TEST_MASK_SECRET)
    src = write_people(tmp_path / "people.csv")
    out = tmp_path / "out.csv"
    extra = {"deterministic": True} if explicit else None
    cfg = write_config(tmp_path / "k.yaml", config_k(src, out, first_name_extra=extra))
    result_file = tmp_path / "result.json"

    for args in (["validate", str(cfg)], ["validate", "preflight", str(cfg)]):
        done = runner.invoke(app, args)
        assert done.exit_code == 0, (args, done.output)

    explained = runner.invoke(app, ["validate", "compile", str(cfg), "--explain", "--json"])
    assert explained.exit_code == 0, explained.output
    doc = json.loads(explained.stdout)

    ran = runner.invoke(app, ["run", str(cfg), "--result", str(result_file)])
    assert ran.exit_code == 0, ran.output
    recorded = json.loads(result_file.read_text(encoding="utf-8"))

    columns = {c["name"]: c for t in doc["tables"] for c in t["columns"]}
    assert columns["first_name"]["deterministic"] is True
    assert doc["pipeline_config_hash"] == recorded["config"]["semantic_hash"]
