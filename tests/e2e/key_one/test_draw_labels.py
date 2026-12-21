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

# One default `faker`, one `unique` `faker` and one default `categorical`. Engine 0.28.18 keys all
# three by source value; only a rule inside a composite group still draws by position.
BY_VALUE = (("people", "first_name"), ("people", "email"), ("people", "tier"))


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
    """What output shows: `ns#` and eight hex characters of the SHA-256 of the full text."""
    if namespace is None:
        return None
    return "ns#" + hashlib.sha256(namespace.encode()).hexdigest()[:8]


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
    assert _draws(doc["draws"]) == {key: "by value" for key in BY_VALUE}
    namespaces = {r["column"]: r.get("namespace") for r in doc["draws"]}
    assert namespaces == _stamped(pipeline)


def test_run_card_names_the_draw_of_each_column(pipeline: Path) -> None:
    """AT-C6, card half: the card's fact and one line per column."""
    ran = runner.invoke(app, ["run", str(pipeline)])
    assert ran.exit_code == 0, ran.output
    text = ran.output
    assert "3 by value, 0 by position" in " ".join(text.split())
    lines = {ln.split()[0]: " ".join(ln.split()[1:]) for ln in text.splitlines() if "." in ln[:20]}
    assert lines["people.first_name"] == "by value"
    assert lines["people.email"] == "by value"
    assert lines["people.tier"] == "by value"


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
    assert columns["email"]["draw"] == "by value"
    assert columns["tier"]["draw"] == "by value"
    assert columns["id"]["draw"] is None
    assert columns["group"]["draw"] is None

    human = runner.invoke(
        app,
        ["validate", "compile", str(pipeline), "--explain", "--profile", str(profile)],
        env={"COLUMNS": "200"},
    )
    assert human.exit_code == 0, human.output
    assert "by value" in human.output


_COMPOSITE = """decoy 1

pipeline demo {
  seed 42

  mask people from csv("%s", header: true) to csv("%s") {
    {first_name, last_name, email} : faker(composite_name_email) in n
  }
}
"""


@pytest.fixture
def composite_pipeline(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A valid composite group, compiled from `.decoy` text by the real compiler."""
    from decoy.lang import compile_text

    monkeypatch.setenv(TEST_MASK_SECRET_ENV, TEST_MASK_SECRET)
    source = tmp_path / "people.csv"
    pd.DataFrame(
        {
            "first_name": ["Ann", "Bob", "Cy"],
            "last_name": ["Lee", "Roe", "Poe"],
            "email": ["a@example.com", "b@example.com", "c@example.com"],
        }
    ).to_csv(source, index=False)
    config = compile_text(_COMPOSITE % (source, tmp_path / "out.csv")).config
    config["global_settings"] = {
        **config.get("global_settings", {}),
        "mask_secret_ref": TEST_MASK_SECRET_REF,
    }
    return write_config(tmp_path / "composite.yaml", config)


_COMPOSITE_KEYS = {("people", c): "by value" for c in ("first_name", "last_name", "email")}


def test_a_composite_is_by_value_on_every_surface(composite_pipeline: Path, tmp_path: Path) -> None:
    """Engine 0.28.19 keys a composite group on the tuple of its members: no group is by position."""
    ran = runner.invoke(app, ["run", str(composite_pipeline), "--json"])
    assert ran.exit_code == 0, ran.output
    assert _draws(json.loads(ran.stdout)["draws"]) == _COMPOSITE_KEYS

    card = runner.invoke(app, ["run", str(composite_pipeline)], env={"COLUMNS": "200"})
    assert card.exit_code == 0, card.output
    assert "3 by value, 0 by position" in " ".join(card.output.split())
    lines = {
        ln.split()[0]: " ".join(ln.split()[1:]) for ln in card.output.splitlines() if "." in ln[:20]
    }
    for column in ("first_name", "last_name", "email"):
        assert lines[f"people.{column}"] == "by value"

    profile = _profile(composite_pipeline, tmp_path / "profile.json")
    explained = runner.invoke(
        app,
        [
            "validate",
            "compile",
            str(composite_pipeline),
            "--explain",
            "--json",
            "--profile",
            str(profile),
        ],
    )
    assert explained.exit_code == 0, explained.output
    columns = {c["name"]: c for t in json.loads(explained.stdout)["tables"] for c in t["columns"]}
    assert {n: c["draw"] for n, c in columns.items()} == {
        c: "by value" for c in ("first_name", "last_name", "email")
    }


def test_a_written_deterministic_false_on_a_plain_faker_is_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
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
    ran = runner.invoke(app, ["run", str(write_config(tmp_path / "p.yaml", cfg)), "--json"])
    assert ran.exit_code == 1
    assert "Remove `deterministic: false`" in ran.output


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


SHAPE = re.compile(r"ns#[0-9a-f]{8}")
CANARY_LETTER = "a" + "9f2c" * 15 + "bcd"  # 64 hex characters, starts with a letter


def _two_faker_config(
    tmp_path: Path, namespaces: tuple[str | None, str | None], locale: str | None = None
) -> Path:
    source = tmp_path / "people.csv"
    pd.DataFrame({"id": [1, 2], "a": ["Ann", "Bob"], "b": ["Cy", "Dee"]}).to_csv(
        source, index=False
    )
    cols: list[dict[str, Any]] = [{"name": "id", "strategy": "passthrough"}]
    for name, ns in zip(("a", "b"), namespaces):
        col: dict[str, Any] = {"name": name, "strategy": "faker", "provider": "person_first_name"}
        if ns is not None:
            col["namespace"] = ns
        if locale is not None:
            col["provider_config"] = {"locale": locale}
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


def _run_ns(path: Path) -> dict[str, str | None]:
    ran = runner.invoke(app, ["run", str(path), "--json"])
    assert ran.exit_code == 0, ran.output
    return {r["column"]: r.get("namespace") for r in json.loads(ran.stdout)["draws"]}


def test_every_shown_namespace_has_the_fingerprint_shape(pipeline: Path, tmp_path: Path) -> None:
    """By construction: a namespace on any branch is `ns#` and 8 hex characters, or null."""
    shown = _run_ns(pipeline)
    profile = _profile(pipeline, tmp_path / "profile.json")
    done = runner.invoke(
        app,
        ["validate", "compile", str(pipeline), "--explain", "--json", "--profile", str(profile)],
    )
    assert done.exit_code == 0, done.output
    explained = [c for t in json.loads(done.stdout)["tables"] for c in t["columns"]]
    values = [*shown.values(), *(c["namespace"] for c in explained)]
    assert any(ns is not None for ns in values)
    for ns in values:
        assert ns is None or SHAPE.fullmatch(ns), ns
    # A default column too: its engine-written `kind/...` text is fingerprinted as well.
    for ns in _run_ns(_two_faker_config(tmp_path, (None, None))).values():
        assert ns is not None and SHAPE.fullmatch(ns), ns


def test_columns_that_share_a_namespace_show_one_fingerprint(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv(TEST_MASK_SECRET_ENV, TEST_MASK_SECRET)
    path = _two_faker_config(tmp_path, ("shared_ns", "shared_ns"))
    run_ns = _run_ns(path)
    explain = _explain_json(path)
    explain_ns = {n: explain[n]["namespace"] for n in ("a", "b")}
    assert run_ns["a"] == run_ns["b"] == explain_ns["a"] == explain_ns["b"]
    assert SHAPE.fullmatch(run_ns["a"] or "")


def test_two_default_columns_of_one_kind_show_one_fingerprint(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv(TEST_MASK_SECRET_ENV, TEST_MASK_SECRET)
    run_ns = _run_ns(_two_faker_config(tmp_path, (None, None)))
    assert run_ns["a"] == run_ns["b"]


def test_different_namespaces_show_different_fingerprints(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv(TEST_MASK_SECRET_ENV, TEST_MASK_SECRET)
    run_ns = _run_ns(_two_faker_config(tmp_path, ("one_ns", "two_ns")))
    assert run_ns["a"] != run_ns["b"]


def _all_outputs(path: Path) -> list[Any]:
    return [
        runner.invoke(app, ["run", str(path), "--json"]),
        runner.invoke(app, ["run", str(path)]),
        runner.invoke(
            app, ["validate", "compile", str(path), "--explain", "--json", "--no-profile"]
        ),
        runner.invoke(
            app,
            ["validate", "compile", str(path), "--explain", "--no-profile"],
            env={"COLUMNS": "200"},
        ),
    ]


def test_a_namespace_never_prints_its_text(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A letter-leading 64-hex namespace is the case a plain-word rule misses."""
    monkeypatch.setenv(TEST_MASK_SECRET_ENV, TEST_MASK_SECRET)
    path = _two_faker_config(tmp_path, (CANARY_LETTER, None))
    for result in _all_outputs(path):
        assert result.exit_code == 0, result.output
        assert CANARY_LETTER not in result.output


def test_a_locale_in_the_default_namespace_never_prints(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The engine stamps the locale into a default namespace; the stamp must not print it."""
    monkeypatch.setenv(TEST_MASK_SECRET_ENV, TEST_MASK_SECRET)
    path = _two_faker_config(tmp_path, (None, None), locale=CANARY_LETTER)
    for result in _all_outputs(path):
        assert CANARY_LETTER not in result.output


def _value_keyed_pipeline(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """One column per case the `deterministic` option does not cover (engine 0.28.19)."""
    monkeypatch.setenv(TEST_MASK_SECRET_ENV, TEST_MASK_SECRET)
    source = tmp_path / "codes.csv"
    pd.DataFrame(
        {
            "id": [1, 2, 3],
            "gen_code": ["A00", "B20", "C34"],
            "mask_code": ["A00", "B20", "C34"],
            "drawn": ["x", "y", "z"],
            "plain": ["x", "y", "z"],
        }
    ).to_csv(source, index=False)
    code = {"code_set": "icd10", "chapter_preserve": False}
    cfg = {
        "version": 2,
        "global_settings": {"mask_secret_ref": TEST_MASK_SECRET_REF},
        "sources": {"codes": csv_source(source)},
        "tables": [
            {
                "name": "codes",
                "columns": [
                    {"name": "id", "strategy": "passthrough"},
                    {
                        "name": "gen_code",
                        "strategy": "code_set",
                        "namespace": "cs_gen",
                        "provider_config": {**code, "mode": "gen"},
                    },
                    {
                        "name": "mask_code",
                        "strategy": "code_set",
                        "namespace": "cs_mask",
                        "provider_config": {**code, "mode": "mask"},
                    },
                    {
                        "name": "drawn",
                        "strategy": "formula",
                        "provider_config": {"formula": "value + str(randint(0, 9))"},
                    },
                    {
                        "name": "plain",
                        "strategy": "formula",
                        "provider_config": {"formula": "value + '!'"},
                    },
                ],
            }
        ],
        "targets": {"codes": {"type": "file", "format": "csv", "path": str(tmp_path / "o.csv")}},
    }
    return write_config(tmp_path / "vk.yaml", cfg)


def test_code_set_gen_and_a_drawing_formula_draw_by_value_on_every_surface(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """`code_set` in `gen` mode and a formula that names a draw function key on the source value;
    `code_set` in `mask` mode and a formula with no draw give no draw. Neither has a
    `deterministic` option, so a classifier that reads the option misses both."""
    cfg = _value_keyed_pipeline(tmp_path, monkeypatch)
    expected = {("codes", "gen_code"): "by value", ("codes", "drawn"): "by value"}

    ran = runner.invoke(app, ["run", str(cfg), "--json"])
    assert ran.exit_code == 0, ran.output
    assert _draws(json.loads(ran.stdout)["draws"]) == expected

    card = runner.invoke(app, ["run", str(cfg)], env={"COLUMNS": "200"})
    assert card.exit_code == 0, card.output
    assert "2 by value, 0 by position" in " ".join(card.output.split())
    lines = {
        ln.split()[0]: " ".join(ln.split()[1:]) for ln in card.output.splitlines() if "." in ln[:20]
    }
    assert lines["codes.gen_code"] == lines["codes.drawn"] == "by value"
    assert "codes.mask_code" not in lines and "codes.plain" not in lines

    profile = _profile(cfg, tmp_path / "profile.json")
    explained = runner.invoke(
        app,
        ["validate", "compile", str(cfg), "--explain", "--json", "--profile", str(profile)],
    )
    assert explained.exit_code == 0, explained.output
    columns = {c["name"]: c for t in json.loads(explained.stdout)["tables"] for c in t["columns"]}
    assert {n: c["draw"] for n, c in columns.items()} == {
        "id": None,
        "gen_code": "by value",
        "mask_code": None,
        "drawn": "by value",
        "plain": None,
    }
