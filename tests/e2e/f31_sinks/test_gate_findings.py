"""AC1c: compile and gate findings carry typed text, never the engine exception's message.

The canary rides in `PlanCompileError.message`, `SubsetError.message` and the message of an
unclassified exception. Each case asserts the exact rendered text, the code, the location and the
exit code, so a pass cannot come from the command failing at another layer.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path
from typing import Any, NoReturn

import pandas as pd
import pytest
import yaml
from click.testing import Result
from typer.testing import CliRunner

from decoy.__main__ import app
from decoy._display import Loc
from decoy._safe_messages import render
from decoy.cli.exit_codes import EXIT_INPUT
from decoy.cli.extras import install_line, plan_compile_error_fields
from decoy.cli.gate import GateFinding, GateResult, PreRunCheckError
from tests.csv_sources import csv_source
from tests.keyed_secret import TEST_MASK_SECRET_REF, secret_env

CANARY = "DECOY_CANARY_F31_5R8C"
CODE = "orphan_fk_policy_missing"  # a registered code: the catalog summary is its text
SUMMARY = "Orphan FK policy missing."
PATH = "tables.customers"
runner = CliRunner()


def _config(tmp_path: Path) -> Path:
    src = tmp_path / "in.csv"
    pd.DataFrame({"email": ["a@b.com", "c@d.com"]}).to_csv(src, index=False)
    cfg = {
        "version": 2,
        "global_settings": {"seed": 42},
        "sources": {"customers": csv_source(src)},
        "tables": [
            {
                "name": "customers",
                "columns": [
                    {
                        "name": "email",
                        "strategy": "faker",
                        "provider": "person_email",
                        "deterministic": True,
                        "namespace": "cust_ns",
                    }
                ],
            }
        ],
        "targets": {
            "customers": {"type": "file", "format": "csv", "path": str(tmp_path / "out.csv")}
        },
    }
    path = tmp_path / "pipeline.yaml"
    path.write_text(yaml.dump(cfg), encoding="utf-8")
    return path


def _raise_plan_error(monkeypatch: pytest.MonkeyPatch, target: str = "compile_plan") -> None:
    import decoy_engine.plan as engine_plan

    def boom(*_a: object, **_k: object) -> NoReturn:
        raise engine_plan.PlanCompileError(CODE, PATH, CANARY)

    monkeypatch.setattr(engine_plan, target, boom)


def _json(result: Result) -> dict[str, Any]:
    return json.loads(result.output)


def _no_canary(result: Result) -> None:
    assert CANARY not in result.output


# G1: run and validate, human and --json --------------------------------------------------------


def test_g1_validate_json_shows_the_catalog_text(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _raise_plan_error(monkeypatch)
    result = runner.invoke(app, ["validate", str(_config(tmp_path)), "--json"])
    assert result.exit_code == EXIT_INPUT, result.output
    _no_canary(result)
    hits = [m for m in _json(result)["messages"] if m["layer"] == "compile"]
    assert hits == [
        {
            "layer": "compile",
            "severity": "error",
            "code": CODE,
            "message": SUMMARY,
            "location": PATH,
        }
    ]


def test_g1_validate_human_shows_the_catalog_text(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _raise_plan_error(monkeypatch)
    result = runner.invoke(app, ["validate", str(_config(tmp_path))])
    assert result.exit_code == EXIT_INPUT, result.output
    _no_canary(result)
    assert f"fail: {SUMMARY} ({PATH})" in " ".join(result.output.split())


def test_g1_run_json_summary_and_messages(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _raise_plan_error(monkeypatch)
    result = runner.invoke(
        app,
        ["run", str(_config(tmp_path)), "--mask-secret", TEST_MASK_SECRET_REF, "--json"],
        env=secret_env(),
    )
    assert result.exit_code == EXIT_INPUT, result.output
    _no_canary(result)
    doc = _json(result)
    assert doc["error"] == (
        f"1 error(s) found before the run; first: {SUMMARY} (at {PATH}). "
        "Run `decoy validate CONFIG` for the full report."
    )
    compile_rows = [m for m in doc["messages"] if m["layer"] == "compile"]
    assert [(m["code"], m["message"], m["location"]) for m in compile_rows] == [
        (CODE, SUMMARY, PATH)
    ]


def test_g1_run_human_summary(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _raise_plan_error(monkeypatch)
    result = runner.invoke(
        app,
        ["run", str(_config(tmp_path)), "--mask-secret", TEST_MASK_SECRET_REF],
        env=secret_env(),
    )
    assert result.exit_code == EXIT_INPUT, result.output
    _no_canary(result)
    assert f"first: {SUMMARY} (at {PATH})." in " ".join(result.output.split())


# G2: validate preflight ------------------------------------------------------------------------


def test_g2_preflight_json_and_human(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _raise_plan_error(monkeypatch, "compile_plan")
    import decoy_engine

    def boom(*_a: object, **_k: object) -> NoReturn:
        from decoy_engine.plan import PlanCompileError

        raise PlanCompileError(CODE, PATH, CANARY)

    monkeypatch.setattr(decoy_engine, "run_config_only_checks", boom)
    config = _config(tmp_path)
    as_json = runner.invoke(app, ["validate", "preflight", str(config), "--json"])
    assert as_json.exit_code == EXIT_INPUT, as_json.output
    _no_canary(as_json)
    row = next(c for c in _json(as_json)["checks"] if c["name"] == f"config.{CODE}")
    assert row["message"] == SUMMARY
    human = runner.invoke(app, ["validate", "preflight", str(config)])
    assert human.exit_code == EXIT_INPUT, human.output
    _no_canary(human)
    assert f"fail: {SUMMARY}" in " ".join(human.output.split())


# G3: the missing extra keeps its install line --------------------------------------------------


def test_g3_ner_missing_extra_text_and_code() -> None:
    from decoy_engine import reasons
    from decoy_engine.plan import PlanCompileError

    code, text = plan_compile_error_fields(
        PlanCompileError(reasons.provider.NER_SPACY_NOT_INSTALLED, "", CANARY), None
    )
    assert code == "missing_extra"
    assert render(text) == (
        f"PII autodetect (NER) isn't installed. Add it with:  {install_line('ner')}"
    )


def test_g3_other_codes_do_not_show_the_message() -> None:
    from decoy_engine.plan import PlanCompileError

    code, text = plan_compile_error_fields(PlanCompileError(CODE, PATH, CANARY), None)
    assert (code, render(text)) == (CODE, SUMMARY)


# G4: SubsetError in the gate --------------------------------------------------------------------


def test_g4_a_subset_error_in_the_gate_shows_no_message(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import decoy_engine.subset as engine_subset

    def boom(*_a: object, **_k: object) -> NoReturn:
        raise engine_subset.SubsetError(code="subset_unknown_edge", message=CANARY)

    monkeypatch.setattr(engine_subset, "split_subset_config", boom)
    result = runner.invoke(app, ["validate", str(_config(tmp_path)), "--json"])
    assert result.exit_code == EXIT_INPUT, result.output
    _no_canary(result)
    row = _json(result)["messages"][0]
    assert row["code"] == "subset_unknown_edge"
    assert row["message"] == "SubsetError"  # the class label: no catalog text for this error


# G5: compile, subset and unmask ---------------------------------------------------------------


def test_g5_compile_command_shows_the_catalog_text(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _raise_plan_error(monkeypatch)
    result = runner.invoke(app, ["validate", "compile", str(_config(tmp_path)), "--json"])
    assert result.exit_code == EXIT_INPUT, result.output
    _no_canary(result)
    doc = _json(result)
    assert doc["code"] == CODE
    assert doc["error"] == f"[{CODE}] {PATH}: {SUMMARY}"


def test_g5_unmask_shows_the_catalog_text(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    import decoy_engine

    def boom(*_a: object, **_k: object) -> NoReturn:
        from decoy_engine.plan import PlanCompileError

        raise PlanCompileError(CODE, PATH, CANARY)

    monkeypatch.setattr(decoy_engine, "unmask_pipeline", boom)
    config = _config(tmp_path)
    data = tmp_path / "masked.csv"
    data.write_text("email\nx@y.com\n", encoding="utf-8")
    result = runner.invoke(
        app,
        ["unmask", str(config), str(data), "--mask-secret", TEST_MASK_SECRET_REF],
        env=secret_env(),
    )
    _no_canary(result)
    assert result.exit_code == EXIT_INPUT, result.output
    assert f"{CODE}: {SUMMARY}" in " ".join(result.output.split())


def test_g5_subset_shows_the_catalog_text(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    import decoy_engine.subset as engine_subset

    from tests.e2e.test_subset_command import _sample_subset_config

    def boom(*_a: object, **_k: object) -> NoReturn:
        from decoy_engine.plan import PlanCompileError

        raise PlanCompileError(CODE, PATH, CANARY)

    monkeypatch.setattr(engine_subset, "subset_inputs_from_config", boom)
    config = _sample_subset_config(tmp_path)
    result = runner.invoke(app, ["subset", str(config), "--dry-run", "--json"])
    assert result.exit_code == EXIT_INPUT, result.output
    _no_canary(result)
    assert SUMMARY in _json(result)["error"]


# G7: a plan warning is one fixed message ----------------------------------------------------------


def test_g7_a_plan_warning_shows_one_fixed_message(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from types import SimpleNamespace

    import decoy_engine.plan as engine_plan

    def with_warning(*_a: object, **_k: object) -> SimpleNamespace:
        # The gate reads only the warnings of the compiled plan.
        return SimpleNamespace(plan_compile=SimpleNamespace(warnings=[CANARY]))

    monkeypatch.setattr(engine_plan, "compile_plan", with_warning)
    result = runner.invoke(app, ["validate", str(_config(tmp_path)), "--json"])
    _no_canary(result)
    warned = [m for m in _json(result)["messages"] if m["code"] == "compile_warning"]
    assert [(m["severity"], m["message"]) for m in warned] == [
        ("warning", "The plan compiled with a warning.")
    ]


def test_g8_an_unexpected_compile_error_shows_its_label_only(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import decoy_engine.plan as engine_plan

    def boom(*_a: object, **_k: object) -> NoReturn:
        raise ValueError(CANARY)

    monkeypatch.setattr(engine_plan, "compile_plan", boom)
    result = runner.invoke(app, ["validate", str(_config(tmp_path)), "--json"])
    assert result.exit_code == EXIT_INPUT, result.output
    _no_canary(result)
    rows = [m for m in _json(result)["messages"] if m["layer"] == "compile"]
    assert [(m["code"], m["message"]) for m in rows] == [
        ("compile_error", "compile failed (ValueError).")
    ]


# G9: a schema failure at the root keeps the document contract ---------------------------------


def _no_sources(tmp_path: Path) -> Path:
    config = _config(tmp_path)
    raw = yaml.safe_load(config.read_text(encoding="utf-8"))
    del raw["sources"]
    config.write_text(yaml.dump(raw), encoding="utf-8")
    return config


def test_g9_validate_compile_schema_failure_at_the_root_json(tmp_path: Path) -> None:
    result = runner.invoke(app, ["validate", "compile", str(_no_sources(tmp_path)), "--json"])
    assert result.exit_code == EXIT_INPUT, result.output
    doc = _json(result)
    assert set(doc) == {"command", "status", "error"}  # no top-level `code`
    assert "(root): " in doc["error"]
    assert "None" not in doc["error"]


def test_g9_validate_compile_schema_failure_at_the_root_human(tmp_path: Path) -> None:
    result = runner.invoke(app, ["validate", "compile", str(_no_sources(tmp_path))])
    assert result.exit_code == EXIT_INPUT, result.output
    assert "(root): " in result.output
    assert "None" not in result.output


# G6: the else arm of the compile error handler -------------------------------------------------


@pytest.mark.parametrize(
    ("make", "shown"),
    [
        (lambda: ValueError(CANARY), "ValueError"),
        (
            lambda: __import__("decoy_engine.subset", fromlist=["x"]).SubsetError(
                code="subset_unknown_edge", message=CANARY
            ),
            None,
        ),
    ],
    ids=["foreign-class", "engine-error"],
)
@pytest.mark.parametrize("flags", [[], ["--json"]], ids=["human", "json"])
def test_g6_validate_compile_else_arm_shows_no_exception_text(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    make: Callable[[], Exception],
    shown: str | None,
    flags: list[str],
) -> None:
    import decoy_engine.plan as engine_plan

    def boom(*_a: object, **_k: object) -> NoReturn:
        raise make()

    monkeypatch.setattr(engine_plan, "compile_plan", boom)
    out = tmp_path / "plan.json"
    result = runner.invoke(
        app, ["validate", "compile", str(_config(tmp_path)), "--output", str(out), *flags]
    )
    assert result.exit_code == EXIT_INPUT, result.output
    _no_canary(result)
    assert not out.exists()
    if shown is not None:
        assert shown in result.output
    if "--json" in flags:
        assert CANARY not in _json(result)["error"]


# K3: the typed half of the run summary ---------------------------------------------------------


def test_k3_a_typed_first_finding_builds_a_typed_summary() -> None:
    from decoy_engine.safe_output import SafeText

    from decoy._safe_messages import message_of

    text = SafeText.const("a fixed refusal.")
    finding = GateFinding("compile", "error", "some_code", text, Loc.of("tables", "t"))  # type: ignore[arg-type]
    exc = PreRunCheckError.from_result(GateResult([finding], frozenset({"compile"}), False))
    assert str(exc) == (
        "1 error(s) found before the run; first: a fixed refusal. (at tables.t). "
        "Run `decoy validate CONFIG` for the full report."
    )
    assert message_of(exc) is not None
    assert str(exc.messages[0]["message"]) == "a fixed refusal."


def test_k3_a_typed_first_finding_gives_a_typed_summary() -> None:
    from decoy_engine.safe_output import SafeText

    from decoy._safe_messages import message_of

    finding = GateFinding("config", "error", "some_code", SafeText.const("bad field"))
    exc = PreRunCheckError.from_result(GateResult([finding], frozenset({"config"}), False))
    assert str(exc).startswith("1 error(s) found before the run; first: bad field.")
    assert message_of(exc) is not None


# R4: a path never carries a config value, and a dotted name stays whole ------------------------

_JOIN_GROUP = "DECOY_CANARY_F31_6W3P"


def _join_group_config(tmp_path: Path) -> Path:
    """Two fpe columns share a join group but not a namespace: the engine appends the group
    value to the end of the error path."""
    src = tmp_path / "in.csv"
    pd.DataFrame({"a": ["1111", "2222"], "b": ["1111", "2222"]}).to_csv(src, index=False)
    group = {"charset": "digits", "fpe_join_group": _JOIN_GROUP}
    cols = [
        {"name": n, "strategy": "fpe", "namespace": f"ns_{n}", "provider_config": group}
        for n in ("a", "b")
    ]
    cfg = {
        "version": 2,
        "global_settings": {"seed": 1, "mask_secret_ref": TEST_MASK_SECRET_REF},
        "sources": {"people": csv_source(src)},
        "tables": [{"name": "people", "columns": cols}],
        "targets": {"people": {"type": "file", "format": "csv", "path": str(tmp_path / "o.csv")}},
    }
    path = tmp_path / "join.yaml"
    path.write_text(yaml.dump(cfg), encoding="utf-8")
    return path


@pytest.mark.parametrize(
    ("words", "flags"),
    [
        (["validate", "compile"], []),
        (["validate", "compile"], ["--json"]),
        (["validate"], ["--json"]),
        (["validate"], []),
        (["run"], ["--json"]),
        (["run"], []),
    ],
    ids=lambda v: " ".join(v) or "text",
)
def test_r4_a_join_group_value_is_not_in_the_error_path(
    tmp_path: Path, words: list[str], flags: list[str]
) -> None:
    config = _join_group_config(tmp_path)
    result = runner.invoke(app, [*words, str(config), *flags], env=secret_env())
    assert result.exit_code == EXIT_INPUT, result.output
    assert _JOIN_GROUP.lower() not in result.output.lower()
    assert "fpe_join_group_namespace_mismatch" in result.output or not flags


def test_r4_validate_compile_location_ends_at_the_last_declared_key(tmp_path: Path) -> None:
    result = runner.invoke(
        app, ["validate", "compile", str(_join_group_config(tmp_path)), "--json"], env=secret_env()
    )
    error = _json(result)["error"]
    assert "tables[*].columns[*].provider_config" in error
    assert error.count(_JOIN_GROUP) == 0


def _dotted_config(tmp_path: Path, names: list[str]) -> Path:
    columns = [{"name": n, "type": "sequence", "start": 1} for n in names[:-1]]
    columns.append({"name": names[-1], "type": "faker", "faker_type": f"{CANARY}_provider"})
    cfg = {
        "version": 2,
        "global_settings": {"seed": 42},
        "tables": [{"name": "people", "row_count": 5, "generate_columns": columns}],
        "targets": {"people": {"type": "file", "format": "csv", "path": str(tmp_path / "p.csv")}},
    }
    path = tmp_path / "dotted.yaml"
    path.write_text(yaml.safe_dump(cfg, sort_keys=False), encoding="utf-8")
    return path


@pytest.mark.parametrize(
    "names", [["person.email"], ["person", "person.email"]], ids=["alone", "both"]
)
def test_r4_a_dotted_column_name_is_never_misnamed(tmp_path: Path, names: list[str]) -> None:
    result = runner.invoke(app, ["validate", str(_dotted_config(tmp_path, names)), "--json"])
    assert result.exit_code == EXIT_INPUT, result.output
    _no_canary(result)
    hit = [m for m in _json(result)["messages"] if m["code"] == "generate_faker_type_unknown"]
    assert hit, result.output
    # `person.email` is not a bare word, so it is never printed; no column is guessed either.
    assert "column '" not in hit[0]["message"]


_URL_KEY = "postgres://dbuser:S3cretPassword@db.example.com/prod"


@pytest.mark.parametrize("words", [["validate"], ["validate", "compile"]], ids=" ".join)
@pytest.mark.parametrize("flags", [[], ["--json"]], ids=lambda f: "json" if f else "text")
def test_r6_a_source_key_that_is_a_credential_url_is_never_printed(
    tmp_path: Path, words: list[str], flags: list[str]
) -> None:
    src = tmp_path / "in.csv"
    pd.DataFrame({"a": ["1"]}).to_csv(src, index=False)
    cfg = {
        "version": 2,
        "global_settings": {"seed": 1},
        "sources": {_URL_KEY: {**csv_source(src), "not_a_real_field": 1}},
        "tables": [{"name": "people", "columns": [{"name": "a", "strategy": "passthrough"}]}],
    }
    path = tmp_path / "url.yaml"
    path.write_text(yaml.safe_dump(cfg), encoding="utf-8")
    result = runner.invoke(app, [*words, str(path), *flags], env=secret_env())
    assert result.exit_code != 0, result.output
    assert "S3cretPassword" not in result.output
    assert "dbuser" not in result.output
