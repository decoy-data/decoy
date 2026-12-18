"""KEY-ONE C4: the run card and `validate compile --explain` say how each column draws.

AT-C6 (`by value` or `by position` per column, on the card, in `run --json` and in the explain
JSON) and AT-C8 (`decoy explain keys` states the model and the seed note).
"""

from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path
from typing import Any

import pandas as pd
import pytest
from typer.testing import CliRunner

from decoy.__main__ import app
from tests.csv_sources import csv_source
from tests.e2e.key_one._support import write_config
from tests.keyed_secret import TEST_MASK_SECRET, TEST_MASK_SECRET_ENV, TEST_MASK_SECRET_REF

runner = CliRunner()

# One default `faker`, one `unique` `faker` and one default `categorical`.
BY_VALUE = ("people", "first_name")
BY_POSITION = (("people", "email"), ("people", "tier"))


def _config(source: Path, target: Path) -> dict[str, Any]:
    return {
        "version": 2,
        "sources": {"people": csv_source(source)},
        "tables": [
            {
                "name": "people",
                "columns": [
                    {"name": "id", "strategy": "passthrough"},
                    {
                        "name": "group",
                        "strategy": "shuffle",
                        "deterministic": True,
                        "namespace": "grp",
                    },
                    {"name": "first_name", "strategy": "faker", "provider": "person_first_name"},
                    {
                        "name": "email",
                        "strategy": "faker",
                        "provider": "person_email",
                        "cardinality_mode": "unique",
                    },
                    {
                        "name": "tier",
                        "strategy": "categorical",
                        "namespace": "tiers",
                        "provider_config": {"categories": ["gold", "silver", "bronze"]},
                    },
                ],
            }
        ],
        "targets": {"people": {"type": "file", "format": "csv", "path": str(target)}},
        "global_settings": {"mask_secret_ref": TEST_MASK_SECRET_REF},
    }


@pytest.fixture
def pipeline(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setenv(TEST_MASK_SECRET_ENV, TEST_MASK_SECRET)
    source = tmp_path / "people.csv"
    pd.DataFrame(
        {
            "id": [1, 2, 3, 4, 5],
            "group": ["a", "a", "b", "c", "c"],
            "first_name": ["Ann", "Bob", "Ann", "Cy", "Dee"],
            "email": [f"u{i}@example.com" for i in range(5)],
            "tier": ["a", "b", "a", "b", "c"],
        }
    ).to_csv(source, index=False)
    return write_config(tmp_path / "p.yaml", _config(source, tmp_path / "out.csv"))


def _profile(config: Path, dest: Path) -> Path:
    """A real source profile for the config, so `compile` runs the profile checks."""
    import yaml
    from decoy_engine.profile import profile_source, profile_to_json

    from decoy.cli._sources import resolved_source_config
    from decoy.cli.gate import validated_dump

    dump = validated_dump(yaml.safe_load(config.read_text(encoding="utf-8")))
    profile = profile_source(resolved_source_config(dump, config.parent), seed=None)
    dest.write_text(profile_to_json(profile), encoding="utf-8")
    return dest


def _as_shown(namespace: str | None) -> str | None:
    """What output shows: the engine's own `kind/...` default as it is, a written name as its
    fingerprint."""
    if namespace is None or namespace.startswith("kind/"):
        return namespace
    return "explicit#" + hashlib.sha256(namespace.encode()).hexdigest()[:8]


def _stamped(config: Path) -> dict[str, str | None]:
    """Each drawing column's namespace as the engine's parsed config states it."""
    import yaml
    from decoy_engine import parse_pipeline_config

    dump = parse_pipeline_config(yaml.safe_load(config.read_text(encoding="utf-8"))).model_dump()
    return {
        c["name"]: _as_shown(c["namespace"])
        for t in dump["tables"]
        for c in t["columns"]
        if c["strategy"] in ("faker", "categorical")
    }


def _draws(records: list[dict[str, Any]]) -> dict[tuple[str, str], str]:
    return {(r["table"], r["column"]): r["draw"] for r in records}


def test_run_json_names_the_draw_of_each_column(pipeline: Path) -> None:
    ran = runner.invoke(app, ["run", str(pipeline), "--json"])
    assert ran.exit_code == 0, ran.output
    doc = json.loads(ran.stdout)
    assert _draws(doc["draws"]) == {
        BY_VALUE: "by value",
        BY_POSITION[0]: "by position",
        BY_POSITION[1]: "by position",
    }
    namespaces = {r["column"]: r.get("namespace") for r in doc["draws"]}
    assert namespaces == _stamped(pipeline)


def test_run_card_names_the_draw_of_each_column(pipeline: Path) -> None:
    """AT-C6, card half: the card's fact and one line per column."""
    ran = runner.invoke(app, ["run", str(pipeline)])
    assert ran.exit_code == 0, ran.output
    text = ran.output
    assert "1 by value, 2 by position" in " ".join(text.split())
    lines = {ln.split()[0]: " ".join(ln.split()[1:]) for ln in text.splitlines() if "." in ln[:20]}
    assert lines["people.first_name"] == "by value"
    assert lines["people.email"] == "by position"
    assert lines["people.tier"] == "by position"


def test_compile_explain_names_the_draw_of_each_column(pipeline: Path, tmp_path: Path) -> None:
    """AT-C6, explain half: the same labels in `--json` and in the human table."""
    profile = _profile(pipeline, tmp_path / "profile.json")
    explained = runner.invoke(
        app,
        ["validate", "compile", str(pipeline), "--explain", "--json", "--profile", str(profile)],
    )
    assert explained.exit_code == 0, explained.output
    columns = {c["name"]: c for t in json.loads(explained.stdout)["tables"] for c in t["columns"]}
    assert columns["first_name"]["draw"] == "by value"
    assert {n: c["namespace"] for n, c in columns.items() if c["draw"]} == _stamped(pipeline)
    assert columns["email"]["draw"] == "by position"
    assert columns["tier"]["draw"] == "by position"
    assert columns["id"]["draw"] is None
    assert columns["group"]["draw"] is None

    human = runner.invoke(
        app,
        ["validate", "compile", str(pipeline), "--explain", "--profile", str(profile)],
        env={"COLUMNS": "200"},
    )
    assert human.exit_code == 0, human.output
    assert "by value" in human.output and "by position" in human.output


def test_deterministic_false_is_by_position(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The opt-out the `positional` word lowers to shows as by position."""
    monkeypatch.setenv(TEST_MASK_SECRET_ENV, TEST_MASK_SECRET)
    source = tmp_path / "people.csv"
    pd.DataFrame({"id": [1, 2], "first_name": ["Ann", "Bob"]}).to_csv(source, index=False)
    cfg = {
        "version": 2,
        "sources": {"people": csv_source(source)},
        "tables": [
            {
                "name": "people",
                "columns": [
                    {"name": "id", "strategy": "passthrough"},
                    {
                        "name": "first_name",
                        "strategy": "faker",
                        "provider": "person_first_name",
                        "deterministic": False,
                    },
                ],
            }
        ],
        "targets": {"people": {"type": "file", "format": "csv", "path": str(tmp_path / "o.csv")}},
        "global_settings": {},
    }
    path = write_config(tmp_path / "p.yaml", cfg)
    ran = runner.invoke(app, ["run", str(path), "--json"])
    assert ran.exit_code == 0, ran.output
    assert _draws(json.loads(ran.stdout)["draws"]) == {("people", "first_name"): "by position"}


def test_explain_keys_states_the_model() -> None:
    """AT-C8: the one-sentence model and the seed note."""
    done = runner.invoke(app, ["explain", "keys", "--json"])
    assert done.exit_code == 0, done.output
    body = " ".join(json.loads(done.stdout)["body"].split())
    assert (
        "the mask key controls every value that is masked by its source value; namespaces "
        "control which columns agree; random draws repeat on their own." in body
    )
    assert "`seed` is optional (default 0)" in body
    assert "drives only `by position` draws" in body


def _two_faker_config(tmp_path: Path, namespaces: tuple[str | None, str | None]) -> Path:
    source = tmp_path / "people.csv"
    pd.DataFrame({"id": [1, 2], "a": ["Ann", "Bob"], "b": ["Cy", "Dee"]}).to_csv(
        source, index=False
    )
    cols = [{"name": "id", "strategy": "passthrough"}]
    for name, ns in zip(("a", "b"), namespaces):
        col: dict[str, Any] = {"name": name, "strategy": "faker", "provider": "person_first_name"}
        if ns is not None:
            col["namespace"] = ns
        cols.append(col)
    cfg = {
        "version": 2,
        "sources": {"people": csv_source(source)},
        "tables": [{"name": "people", "columns": cols}],
        "targets": {"people": {"type": "file", "format": "csv", "path": str(tmp_path / "o.csv")}},
        "global_settings": {"mask_secret_ref": TEST_MASK_SECRET_REF},
    }
    return write_config(tmp_path / "p.yaml", cfg)


def _explain_json(path: Path) -> dict[str, dict[str, Any]]:
    done = runner.invoke(
        app, ["validate", "compile", str(path), "--explain", "--json", "--no-profile"]
    )
    assert done.exit_code == 0, done.output
    return {c["name"]: c for t in json.loads(done.stdout)["tables"] for c in t["columns"]}


def test_columns_that_share_an_explicit_namespace_show_one_fingerprint(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv(TEST_MASK_SECRET_ENV, TEST_MASK_SECRET)
    path = _two_faker_config(tmp_path, ("shared_ns", "shared_ns"))
    ran = runner.invoke(app, ["run", str(path), "--json"])
    assert ran.exit_code == 0, ran.output
    run_ns = {r["column"]: r["namespace"] for r in json.loads(ran.stdout)["draws"]}
    explain = _explain_json(path)
    explain_ns = {n: explain[n]["namespace"] for n in ("a", "b")}
    assert run_ns["a"] == run_ns["b"] == explain_ns["a"] == explain_ns["b"]
    assert re.fullmatch(r"explicit#[0-9a-f]{8}", run_ns["a"])
    assert "shared_ns" not in ran.output


def test_an_explicit_namespace_never_prints_its_text(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """An identifier-shaped namespace (64 hex characters) is the case a plain-word rule misses."""
    monkeypatch.setenv(TEST_MASK_SECRET_ENV, TEST_MASK_SECRET)
    canary = "9f2c" * 16
    path = _two_faker_config(tmp_path, (canary, None))
    run_json = runner.invoke(app, ["run", str(path), "--json"])
    assert run_json.exit_code == 0, run_json.output
    explain_json = runner.invoke(
        app, ["validate", "compile", str(path), "--explain", "--json", "--no-profile"]
    )
    explain_human = runner.invoke(
        app,
        ["validate", "compile", str(path), "--explain", "--no-profile"],
        env={"COLUMNS": "200"},
    )
    run_human = runner.invoke(app, ["run", str(path)])
    for result in (run_json, explain_json, explain_human, run_human):
        assert result.exit_code == 0, result.output
        assert canary not in result.output
    shown = {r["column"]: r["namespace"] for r in json.loads(run_json.stdout)["draws"]}
    assert re.fullmatch(r"explicit#[0-9a-f]{8}", shown["a"])
    # The default one the engine wrote still shows as it is.
    assert shown["b"] == _stamped(path)["b"]
    assert shown["b"].startswith("kind/")
