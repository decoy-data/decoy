"""A table identity is admitted once, where it enters the CLI.

Rules consulted: universal, testing, cross-cutting-concerns, recurring-defects.

The policy is `decoy_engine.reasons.approve_name`. Every admission point (the pipeline loader, the
Python API, a positional source file) refuses a name with `/ \\ ; = @`, `://`, a trailing newline
or 129 characters, with a registered code and fixed text. Each case plants a password inside the
name and scans every stream and every new file for the password substring, not the whole key.
Dotted, spaced, Unicode and 128-character names stay legal.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pandas as pd
import pytest
import yaml
from typer.testing import CliRunner, Result

from decoy.__main__ import app
from decoy._config_file import ConfigFileError, load_pipeline
from decoy.cli.exit_codes import EXIT_INPUT
from tests.csv_sources import csv_source

PW = "DECOY_CANARY_R11_9Q2M"
CODE = "config.table_name_refused"
WITHHELD = "<withheld>"
runner = CliRunner()

# One name per forbidden mark; each holds the password.
MARKS: dict[str, str] = {
    "slash": f"a/{PW}",
    "backslash": f"a\\{PW}",
    "semicolon": f"a;{PW}",
    "equals": f"a={PW}",
    "at": f"u:{PW}@h",
    "scheme": f"s3://u:{PW}",
    "newline": f"ok_{PW}\n",
    "long": PW + "x" * (129 - len(PW)),
}


def _base(root: Path) -> dict[str, Any]:
    src = root / "in.csv"
    pd.DataFrame({"code": ["a1", "b2"]}).to_csv(src, index=False)
    return {
        "version": 2,
        "global_settings": {"seed": 7},
        "sources": {"t": csv_source(src)},
        "tables": [{"name": "t", "columns": [{"name": "code", "strategy": "redact"}]}],
        "targets": {"t": {"type": "file", "format": "csv", "path": "masked.csv"}},
    }


def _tables_name(cfg: dict, n: str) -> None:
    cfg["tables"][0]["name"] = n


def _sources_key(cfg: dict, n: str) -> None:
    cfg["sources"][n] = cfg["sources"]["t"]


def _targets_key(cfg: dict, n: str) -> None:
    cfg["targets"][n] = cfg["targets"]["t"]


def _validator_key(cfg: dict, n: str) -> None:
    # The seed case: every declaration is printable, the table only appears as a validator key.
    cfg["validators"] = [{"name": "luhn", "columns": {n: ["code"]}}]


def _relationship(side: str) -> Callable[[dict, str], None]:
    def mutate(cfg: dict, n: str) -> None:
        end = {"table": n, "columns": ["code"]}
        ok = {"table": "t", "columns": ["code"]}
        parent, child = (end, ok) if side == "parent" else (ok, end)
        cfg["relationships"] = [{"parent": parent, "children": [child], "orphan_policy": "fail"}]

    return mutate


def _reference_table(cfg: dict, n: str) -> None:
    column = {"name": "c", "type": "reference", "reference_table": n, "reference_column": "code"}
    cfg["tables"].append({"name": "g", "row_count": 1, "generate_columns": [column]})


def _from_table(cfg: dict, n: str) -> None:
    """A generated aggregate names its child table in `from_table`; the engine checks it late."""
    column = {
        "name": "c",
        "type": "derived_aggregate",
        "op": "count",
        "column": "x",
        "from_table": n,
    }
    cfg["tables"].append({"name": "g", "row_count": 1, "generate_columns": [column]})


def _subset_seed(cfg: dict, n: str) -> None:
    seed = {"table": n, "mode": "sample", "key_columns": ["code"], "count": 1}
    cfg["subset"] = {"seeds": [seed]}


def _dismissed(cfg: dict, n: str) -> None:
    item = {"table": n, "column": "c", "detector_id": "d", "source": "regex", "strategy": None}
    cfg["post_scan"] = {"integrity": True, "dismissed": [item]}


ROLES: dict[str, Callable[[dict, str], None]] = {
    "tables.name": _tables_name,
    "sources.key": _sources_key,
    "targets.key": _targets_key,
    "validators.columns.key": _validator_key,
    "relationships.parent.table": _relationship("parent"),
    "relationships.children.table": _relationship("child"),
    "generate_columns.reference_table": _reference_table,
    "generate_columns.from_table": _from_table,
    "subset.seeds.table": _subset_seed,
    "post_scan.dismissed.table": _dismissed,
}


def _write(root: Path, role: str, name: str) -> Path:
    cfg = _base(root)
    ROLES[role](cfg, name)
    path = root / "pipeline.yaml"
    path.write_text(yaml.dump(cfg), encoding="utf-8")
    return path


def _files(root: Path) -> set[Path]:
    return set(root.rglob("*"))


def _text_of(result: Result, root: Path, before: set[Path]) -> str:
    """Both streams and the name and content of every file that appeared since `before`."""
    parts = [result.stdout, result.stderr]
    for path in _files(root) - before:
        parts.append(path.name)
        if path.is_file():
            parts.append(path.read_text(encoding="utf-8", errors="replace"))
    return "\n".join(parts)


# -- the loader: every role, every mark --------------------------------------------------------


@pytest.mark.parametrize("mark", sorted(MARKS))
@pytest.mark.parametrize("role", sorted(ROLES))
def test_the_loader_refuses_a_table_identity_in_every_role(
    tmp_path: Path, role: str, mark: str
) -> None:
    """Mutation: drop that role's walk in `decoy._table_identity._roles`."""
    path = _write(tmp_path, role, MARKS[mark])
    with pytest.raises(ConfigFileError) as caught:
        load_pipeline(path)
    exc = caught.value
    assert exc.code == CODE
    assert PW not in str(exc) and PW not in exc.message
    assert exc.__cause__ is None and exc.__context__ is None


@pytest.mark.parametrize(
    "name",
    ["sales.eu", "Sales Data", "Café données", "n" * 128],
    ids=["dot", "space", "uni", "128"],
)
@pytest.mark.parametrize("role", sorted(ROLES))
def test_the_loader_admits_dotted_spaced_unicode_and_long_names(
    tmp_path: Path, role: str, name: str
) -> None:
    assert load_pipeline(_write(tmp_path, role, name)).config


def test_regexes_paths_and_literals_are_left_alone(tmp_path: Path) -> None:
    cfg = _base(tmp_path)
    cfg["tables"][0]["columns"][0]["strategy"] = "regex_replace"
    cfg["tables"][0]["columns"][0]["provider_config"] = {"pattern": "a/b;c=d@e", "replacement": "@"}
    cfg["targets"]["t"]["path"] = "dir/with;odd=name@here.csv"
    path = tmp_path / "pipeline.yaml"
    path.write_text(yaml.dump(cfg), encoding="utf-8")
    assert load_pipeline(path).config["targets"]["t"]["path"].endswith("here.csv")


# -- the commands: coded refusal in JSON and human mode, nothing written ------------------------


@pytest.mark.parametrize("mark", sorted(MARKS))
@pytest.mark.parametrize("role", ["validators.columns.key", "tables.name", "sources.key"])
@pytest.mark.parametrize("head", [["run"], ["validate"]], ids=["run", "validate"])
def test_a_refused_table_identity_stops_a_command_in_both_modes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, head: list[str], role: str, mark: str
) -> None:
    monkeypatch.chdir(tmp_path)
    cfg = _write(tmp_path, role, MARKS[mark])
    before = _files(tmp_path)

    flags = ["--out-dir", "outd"] if head == ["run"] else []
    as_json = runner.invoke(app, [*head, cfg.name, "--json", *flags])
    assert as_json.exit_code == EXIT_INPUT, as_json.output
    assert CODE in json.dumps(json.loads(as_json.stdout))
    assert PW not in _text_of(as_json, tmp_path, before)

    human = runner.invoke(app, [*head, cfg.name, *flags])
    assert human.exit_code == EXIT_INPUT, human.output
    assert "A table name is not allowed" in human.stderr
    assert PW not in _text_of(human, tmp_path, before)
    # No success publication, pointer, evidence or notification file.
    assert _files(tmp_path) == before


def test_a_refusal_shows_the_place_of_the_name_not_the_name(tmp_path: Path) -> None:
    from decoy._config_file import config_refusal

    path = _write(tmp_path, "tables.name", MARKS["at"])
    with pytest.raises(ConfigFileError) as caught:
        load_pipeline(path)
    shown = str(config_refusal(caught.value)["message"])
    assert shown.startswith("line ") and PW not in shown


@pytest.mark.parametrize(
    "name",
    ["sales.eu", "Sales Data", "Café données", "n" * 128],
    ids=["dot", "space", "uni", "128"],
)
def test_an_admitted_name_runs(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, name: str) -> None:
    monkeypatch.chdir(tmp_path)
    cfg = _base(tmp_path)
    cfg["sources"] = {name: cfg["sources"]["t"]}
    cfg["tables"][0]["name"] = name
    cfg["targets"] = {name: cfg["targets"]["t"]}
    path = tmp_path / "pipeline.yaml"
    path.write_text(yaml.dump(cfg), encoding="utf-8")
    result = runner.invoke(app, ["run", path.name, "--json", "--out-dir", "outd"])
    assert result.exit_code == 0, result.output
    assert (tmp_path / "outd" / "masked.csv").is_file()


# -- restricted display of an admitted name: lookups resolve to the real files -----------------


def _failing_table(root: Path, name: str, stem: str) -> tuple[dict, dict]:
    """A table with an enforced failing check, its source and its target."""
    src = root / f"{stem}.csv"
    pd.DataFrame({"code": ["AAAAA", "AAA", "BBBBB"]}).to_csv(src, index=False)
    column = {
        "name": "code",
        "strategy": "truncate",
        "provider": "person_email",
        "namespace": f"ns_{stem}",
        "provider_config": {"length": 3},
    }
    return (
        {"name": name, "columns": [column]},
        {
            "source": csv_source(src),
            "target": {"type": "file", "format": "csv", "path": f"{stem}.csv"},
        },
    )


def test_a_restricted_target_resolves_by_its_position(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)
    first, a = _failing_table(tmp_path, "plain", "plain_out")
    second, b = _failing_table(tmp_path, "Sales Data", "sales_out")
    cfg = {
        "version": 2,
        "global_settings": {"seed": 7},
        "sources": {"plain": a["source"], "Sales Data": b["source"]},
        "tables": [first, second],
        "targets": {"plain": a["target"], "Sales Data": b["target"]},
    }
    (tmp_path / "pipeline.yaml").write_text(yaml.dump(cfg, sort_keys=False), encoding="utf-8")
    result = runner.invoke(
        app, ["run", "pipeline.yaml", "--check-output-enforce", "--out-dir", "outd", "--json"]
    )
    assert result.exit_code == 4, result.output
    outputs = json.loads(result.stdout)["outputs"]
    (entry,) = [o for o in outputs if o["table"] == WITHHELD]
    assert entry["location"] == {
        "kind": "target",
        "table": WITHHELD,
        "index": "1",
        "root": "out_dir",
    }
    # Position 1 of `targets` is the second declared target, and its file is there.
    assert (tmp_path / "outd" / "sales_out.csv").is_file()


def test_a_restricted_implicit_report_resolves_by_its_position(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)
    table, parts = _failing_table(tmp_path, "Sales Data", "sales_out")
    cfg = {
        "version": 2,
        "global_settings": {"seed": 7},
        "sources": {"Sales Data": parts["source"]},
        "tables": [table],
        "targets": {"Sales Data": parts["target"]},
        "post_scan": {"integrity": True},
    }
    (tmp_path / "pipeline.yaml").write_text(yaml.dump(cfg), encoding="utf-8")
    result = runner.invoke(
        app, ["run", "pipeline.yaml", "--check-output-enforce", "--out-dir", "outd", "--json"]
    )
    assert result.exit_code == 4, result.output
    where = json.loads(result.stdout)["post_scan"]["report_location"]
    assert where == {
        "kind": "default_report",
        "table": WITHHELD,
        "index": "0",
        "root": "out_dir",
    }
    # `<first target's parent>/<config stem>.post-scan.json`.
    assert (tmp_path / "outd" / "pipeline.post-scan.json").is_file()


# -- the Python API ---------------------------------------------------------------------------


def _df() -> pd.DataFrame:
    return pd.DataFrame({"code": ["a1", "b2"]})


@pytest.mark.parametrize("mark", sorted(MARKS))
def test_the_api_refuses_a_dict_config_data_key_and_out_key(tmp_path: Path, mark: str) -> None:
    import decoy

    name = MARKS[mark]
    cfg = _base(tmp_path)
    bad_config = _base(tmp_path)
    _validator_key(bad_config, name)
    cases = [
        lambda: decoy.mask(None, bad_config),
        lambda: decoy.mask({name: _df()}, cfg, out=str(tmp_path / "o.csv")),
        lambda: decoy.mask(None, cfg, out={name: str(tmp_path / "o.csv")}),
    ]
    before = _files(tmp_path)
    for call in cases:
        with pytest.raises(decoy.ConfigValidationError) as caught:
            call()
        exc = caught.value
        assert CODE in str(exc) and PW not in str(exc)
        assert exc.__cause__ is None and exc.__context__ is None
    assert _files(tmp_path) == before


@pytest.mark.parametrize("mark", sorted(MARKS))
def test_scan_refuses_a_source_label(mark: str) -> None:
    import decoy
    from decoy.cli.scanning import ScanUsageError

    with pytest.raises(ScanUsageError) as caught:
        decoy.scan(_df(), source_label=MARKS[mark])
    assert PW not in str(caught.value) and caught.value.code == CODE


def test_scan_admits_a_dotted_spaced_label() -> None:
    import decoy

    core = decoy.scan(_df(), source_label="Sales Data.eu")
    assert core["tables"][0]["name"] == "Sales Data.eu"


# -- positional source files --------------------------------------------------------------------

FILE_MARKS = {k: v for k, v in MARKS.items() if k not in ("slash", "scheme")}


def _operand(root: Path, mark: str) -> Path:
    path = root / f"{FILE_MARKS[mark]}.csv"
    pd.DataFrame({"id": [1, 2], "name": ["a", "b"]}).to_csv(path, index=False)
    return path


def _assert_refused(result: Result, root: Path, before: set[Path], *, code: bool = True) -> None:
    assert result.exit_code == EXIT_INPUT, result.output
    assert PW not in _text_of(result, root, before)
    assert _files(root) == before
    if code:
        assert json.loads(result.stdout)["code"] == CODE


@pytest.mark.parametrize("mark", sorted(FILE_MARKS))
@pytest.mark.parametrize("command", ["scan", "init"])
def test_scan_and_init_refuse_a_credential_file_name(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, mark: str, command: str
) -> None:
    monkeypatch.chdir(tmp_path)
    src = _operand(tmp_path, mark)
    before = _files(tmp_path)
    args = [command, str(src), "--has-header"]
    if command == "init":
        args += ["--output", str(tmp_path / "pipeline.yaml")]
    # A line break in an init file name meets init's own unsafe-name refusal first.
    coded = not (command == "init" and mark == "newline")
    _assert_refused(runner.invoke(app, [*args, "--json"]), tmp_path, before, code=coded)
    human = runner.invoke(app, args)
    assert human.exit_code == EXIT_INPUT, human.output
    assert PW not in _text_of(human, tmp_path, before)
    if coded:
        assert f"[{CODE}]" in human.stderr


@pytest.mark.parametrize("mark", sorted(FILE_MARKS))
def test_the_generate_scaffold_refuses_a_credential_file_name(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, mark: str
) -> None:
    monkeypatch.chdir(tmp_path)
    src = _operand(tmp_path, mark)
    before = _files(tmp_path)
    args = [
        "init",
        str(src),
        "--preset",
        "generate",
        "--has-header",
        "--output",
        str(tmp_path / "gen.yaml"),
    ]
    # A line break in the name meets the control-character refusal first, which is also coded.
    _assert_refused(runner.invoke(app, [*args, "--json"]), tmp_path, before, code=mark != "newline")
    human = runner.invoke(app, args)
    assert human.exit_code == EXIT_INPUT, human.output
    assert PW not in _text_of(human, tmp_path, before)


@pytest.mark.parametrize("mark", sorted(FILE_MARKS))
def test_a_configless_integrity_report_refuses_a_credential_masked_name(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, mark: str
) -> None:
    monkeypatch.chdir(tmp_path)
    masked = _operand(tmp_path, mark)
    src = tmp_path / "src.csv"
    pd.DataFrame({"id": [1, 2], "name": ["a", "b"]}).to_csv(src, index=False)
    before = _files(tmp_path)
    args = ["report", "integrity", str(masked), "--source", str(src)]
    _assert_refused(runner.invoke(app, [*args, "--json"]), tmp_path, before)
    human = runner.invoke(app, args)
    assert human.exit_code == EXIT_INPUT, human.output
    assert PW not in _text_of(human, tmp_path, before)


def test_a_dotted_spaced_file_name_is_still_scanned(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)
    path = tmp_path / "Sales Data.eu.csv"
    pd.DataFrame({"id": [1, 2]}).to_csv(path, index=False)
    result = runner.invoke(app, ["scan", str(path), "--has-header", "--json"])
    assert result.exit_code == 0, result.output


# -- the library label --------------------------------------------------------------------------


def test_result_labels_keep_only_present_approved_names() -> None:
    from decoy.cli.library._run_records import approved_table_names

    mixed = [{"name": "b"}, {"name": None}, {"name": f"a;{PW}"}, {"name": "a"}, {}]
    assert approved_table_names(mixed) == ["a", "b"]
    assert approved_table_names([{"name": None}]) == []


def test_the_typed_and_plain_sentences_agree() -> None:
    from decoy.operands import config_plain_text, config_text

    assert str(config_text()) == config_plain_text()
