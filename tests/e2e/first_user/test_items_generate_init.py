"""`decoy init` for generation (GEN-CLI C2, AT-16 to AT-18 and AT-23).

`init --preset generate -o -` prints the YAML. `init <csv> --preset generate` fits a snapshot and
writes it with a config as one unit that rolls back whole.
"""

from __future__ import annotations

import errno
import json
import os
from pathlib import Path

import pandas as pd
import pytest
import yaml
from typer.testing import CliRunner

from decoy import _atomic
from decoy.__main__ import app
from decoy.cli.exit_codes import EXIT_INPUT, EXIT_USAGE
from tests.run_outputs import latest_output

runner = CliRunner()

posix = pytest.mark.skipif(os.name == "nt", reason="POSIX mode bits")


def _flat(text: str) -> str:
    return " ".join(text.split())


def _people(folder: Path) -> Path:
    path = folder / "people.csv"
    pd.DataFrame(
        {
            "age": [20 + (i % 40) for i in range(120)],
            "score": [round(i * 0.37, 2) for i in range(120)],
        }
    ).to_csv(path, index=False)
    return path


def _listing(folder: Path) -> list[str]:
    return sorted(str(p.relative_to(folder)) for p in folder.rglob("*"))


# --- AT-16 -------------------------------------------------------------------


def test_preset_to_stdout_is_yaml_the_validator_accepts(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)

    res = runner.invoke(app, ["init", "--preset", "generate", "--yaml", "-o", "-"])

    assert res.exit_code == 0, res.output
    assert not (tmp_path / "-").exists()
    cfg = tmp_path / "from_stdout.yaml"
    cfg.write_text(res.stdout, encoding="utf-8")
    assert isinstance(yaml.safe_load(res.stdout), dict)
    check = runner.invoke(app, ["validate", "config", str(cfg)])
    assert check.exit_code == 0, check.output


@pytest.mark.parametrize(("flags", "first"), [([], ("decoy 1",)), (["--yaml"], ("#", "version"))])
def test_stdout_carries_only_the_pipeline_text(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, flags: list[str], first: tuple[str, ...]
) -> None:
    monkeypatch.chdir(tmp_path)

    res = runner.invoke(app, ["init", "--preset", "generate", "-o", "-", *flags])

    assert res.stdout.startswith(first), res.stdout[:80]
    assert "wrote" not in res.stdout and "Next:" not in res.stdout


def test_stdout_with_json_is_refused(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.chdir(tmp_path)

    res = runner.invoke(app, ["init", "--preset", "generate", "-o", "-", "--json"])

    assert res.exit_code == EXIT_USAGE, res.output
    assert json.loads(res.stdout)["code"] == "usage.init_stdout_json"
    assert not (tmp_path / "-").exists()
    assert _listing(tmp_path) == []


# --- AT-17 -------------------------------------------------------------------


def test_csv_scaffold_writes_snapshot_and_config_that_run_from_the_parent(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    src = _people(tmp_path)
    monkeypatch.chdir(tmp_path)

    res = runner.invoke(
        app, ["init", str(src), "--preset", "generate", "--has-header", "-o", "gen/pipeline.yaml"]
    )

    assert res.exit_code == 0, res.output
    assert (tmp_path / "gen" / "people.snapshot.json").is_file()
    cfg = yaml.safe_load((tmp_path / "gen" / "pipeline.yaml").read_text(encoding="utf-8"))
    (table,) = cfg["tables"]
    assert table["row_count"] == 120
    assert [c["name"] for c in table["generate_columns"]] == ["age", "score"]
    columns = {c["name"]: c for c in table["generate_columns"]}
    assert columns["score"] == {"name": "score", "type": "constant", "value": "REDACTED"}
    assert columns["age"]["type"] == "statistical"
    assert columns["age"]["snapshot_file"] == "people.snapshot.json"
    (target,) = cfg["targets"].values()
    assert target["path"] == "people.synthetic.csv"

    run = runner.invoke(app, ["run", "gen/pipeline.yaml"])

    assert run.exit_code == 0, run.output
    out = pd.read_csv(latest_output(tmp_path / "gen", "people.synthetic.csv"))
    assert list(out.columns) == ["age", "score"] and len(out) == 120


@posix
def test_snapshot_is_private_and_config_is_not(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    src = _people(tmp_path)
    monkeypatch.chdir(tmp_path)

    res = runner.invoke(
        app, ["init", str(src), "--preset", "generate", "--has-header", "-o", "p.yaml"]
    )

    assert res.exit_code == 0, res.output
    assert (tmp_path / "people.snapshot.json").stat().st_mode & 0o777 == 0o600


def test_csv_scaffold_json_envelope(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    src = _people(tmp_path)
    monkeypatch.chdir(tmp_path)

    res = runner.invoke(
        app, ["init", str(src), "--preset", "generate", "--has-header", "-o", "p.yaml", "--json"]
    )

    assert res.exit_code == 0, res.output
    payload = json.loads(res.stdout)
    assert payload["command"] == "init" and payload["status"] == "ok"
    assert payload["out"] == "p.yaml" and payload["snapshot"].endswith("people.snapshot.json")


# --- AT-18 -------------------------------------------------------------------


def test_csv_scaffold_to_stdout_is_refused_and_writes_no_snapshot(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    src = _people(tmp_path)
    monkeypatch.chdir(tmp_path)
    before = _listing(tmp_path)

    res = runner.invoke(app, ["init", str(src), "--preset", "generate", "--has-header", "-o", "-"])

    assert res.exit_code == EXIT_INPUT, res.output
    assert _listing(tmp_path) == before


# --- AT-23 -------------------------------------------------------------------


def _scaffold(folder: Path, *extra: str, out: str = "p.yaml", input_text: str | None = None):
    return runner.invoke(
        app,
        [
            "init",
            str(folder / "people.csv"),
            "--preset",
            "generate",
            "--has-header",
            "-o",
            str(folder / out),
            *extra,
        ],
        input=input_text,
    )


def test_failed_validation_publishes_neither_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _people(tmp_path)
    from decoy.cli.gen import _scaffold as scaffold_module

    def refuse(*_a: object, **_k: object) -> None:
        raise scaffold_module.ScaffoldInvalid(["forced"])

    monkeypatch.setattr(scaffold_module, "_validate_pair", refuse)
    before = _listing(tmp_path)

    res = _scaffold(tmp_path)

    assert res.exit_code == EXIT_INPUT, res.output
    assert _listing(tmp_path) == before


def test_failed_validation_creates_no_new_folder(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _people(tmp_path)
    from decoy.cli.gen import _scaffold as scaffold_module

    def refuse(*_a: object, **_k: object) -> None:
        raise scaffold_module.ScaffoldInvalid(["forced"])

    monkeypatch.setattr(scaffold_module, "_validate_pair", refuse)
    before = _listing(tmp_path)

    res = _scaffold(tmp_path, out="new/deep/p.yaml")

    assert res.exit_code == EXIT_INPUT
    assert _listing(tmp_path) == before


def _fail_second_replace(monkeypatch: pytest.MonkeyPatch) -> None:
    real = _atomic._publish
    calls = {"n": 0}

    def flaky(*args: object, **kwargs: object) -> bool:
        calls["n"] += 1
        if calls["n"] == 2:
            raise OSError(errno.EIO, "disk fault")
        return real(*args, **kwargs)  # type: ignore[arg-type]

    monkeypatch.setattr(_atomic, "_publish", flaky)


@posix
def test_failure_on_the_second_replace_restores_both_old_files(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _people(tmp_path)
    snap, cfg = tmp_path / "people.snapshot.json", tmp_path / "p.yaml"
    snap.write_bytes(b"old snapshot")
    cfg.write_bytes(b"old config")
    snap.chmod(0o640)
    cfg.chmod(0o604)
    before = _listing(tmp_path)
    _fail_second_replace(monkeypatch)

    res = _scaffold(tmp_path, "--yes")

    assert res.exit_code == EXIT_INPUT, res.output
    assert (snap.read_bytes(), snap.stat().st_mode & 0o777) == (b"old snapshot", 0o640)
    assert (cfg.read_bytes(), cfg.stat().st_mode & 0o777) == (b"old config", 0o604)
    assert _listing(tmp_path) == before


def test_failure_on_the_second_replace_removes_new_files(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _people(tmp_path)
    before = _listing(tmp_path)
    _fail_second_replace(monkeypatch)

    res = _scaffold(tmp_path)

    assert res.exit_code == EXIT_INPUT, res.output
    assert _listing(tmp_path) == before


@pytest.mark.parametrize("existing", ["people.snapshot.json", "p.yaml"])
def test_an_existing_file_without_yes_is_refused_before_anything_is_staged(
    tmp_path: Path, existing: str
) -> None:
    _people(tmp_path)
    (tmp_path / existing).write_bytes(b"keep me")
    before = _listing(tmp_path)

    plain = _scaffold(tmp_path, "--json")
    declined = _scaffold(tmp_path, input_text="n\n")

    assert plain.exit_code == EXIT_INPUT and declined.exit_code == EXIT_INPUT
    assert _listing(tmp_path) == before
    assert (tmp_path / existing).read_bytes() == b"keep me"


def test_yes_overwrites_both_files(tmp_path: Path) -> None:
    _people(tmp_path)
    (tmp_path / "people.snapshot.json").write_bytes(b"old")
    (tmp_path / "p.yaml").write_bytes(b"old")

    res = _scaffold(tmp_path, "--yes")

    assert res.exit_code == 0, res.output
    assert json.loads((tmp_path / "people.snapshot.json").read_bytes())["columns"]
    assert yaml.safe_load((tmp_path / "p.yaml").read_bytes())["tables"]


def test_a_sensitive_categorical_column_is_written_as_a_placeholder(tmp_path: Path) -> None:
    pd.DataFrame(
        {
            "email": ["ann@example.com", "bo@example.com", "cy@example.com"] * 14,
            "age": list(range(42)),
        }
    ).to_csv(tmp_path / "people.csv", index=False)

    res = _scaffold(tmp_path)

    assert res.exit_code == 0, res.output
    columns = yaml.safe_load((tmp_path / "p.yaml").read_bytes())["tables"][0]["generate_columns"]
    assert columns[0] == {"name": "email", "type": "constant", "value": "REDACTED"}
    assert "ann@example.com" not in res.output
    assert "--include-values" not in res.output
    for name in ("p.yaml", "people.snapshot.json"):
        assert b"ann@example.com" not in (tmp_path / name).read_bytes()


def test_a_sync_failure_is_reported_as_written_and_removes_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _people(tmp_path)

    def no_sync(_directory: Path) -> None:
        raise OSError(errno.EIO, "sync fault")

    monkeypatch.setattr(_atomic, "fsync_directory", no_sync)

    res = _scaffold(tmp_path, out="new/p.yaml")

    assert res.exit_code == EXIT_INPUT, res.output
    text = _flat(res.output)
    assert "were written" in text and "Nothing was changed" not in text
    assert (tmp_path / "new" / "p.yaml").is_file()
    assert (tmp_path / "new" / "people.snapshot.json").is_file()


@posix
def test_an_unremovable_new_file_is_named_and_never_called_unchanged(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _people(tmp_path)
    _fail_second_replace(monkeypatch)
    real_unlink = os.unlink

    def unlink(path: str, *args: object, **kwargs: object) -> None:
        if str(path).endswith("people.snapshot.json"):
            raise OSError(errno.EIO, "cannot remove")
        real_unlink(path, *args, **kwargs)  # type: ignore[arg-type]

    monkeypatch.setattr(_atomic.os, "unlink", unlink)

    res = _scaffold(tmp_path, "--yes")

    assert res.exit_code == EXIT_INPUT, res.output
    text = _flat(res.output)
    assert "Nothing was changed" not in text
    assert "people.snapshot.json" in text
    assert (tmp_path / "people.snapshot.json").is_file()


@posix
def test_an_incomplete_rollback_names_the_kept_old_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _people(tmp_path)
    snap, cfg = tmp_path / "people.snapshot.json", tmp_path / "p.yaml"
    snap.write_bytes(b"old snapshot")
    cfg.write_bytes(b"old config")
    _fail_second_replace(monkeypatch)
    real_replace = os.replace

    def replace(src: str, dst: str) -> None:
        if str(src).endswith(".bak"):
            raise OSError(errno.EIO, "cannot restore")
        real_replace(src, dst)

    monkeypatch.setattr(_atomic.os, "replace", replace)

    res = _scaffold(tmp_path, "--yes")

    assert res.exit_code == EXIT_INPUT, res.output
    text = _flat(res.output)
    kept = [p.name for p in tmp_path.iterdir() if p.name.endswith(".bak")]
    assert "Nothing was changed" not in text
    assert len(kept) == 1 and f"The old file is kept at {kept[0]}" in text


@pytest.mark.parametrize("char", ["\n", "\x85", "\u2028", "\u2029"])
@pytest.mark.parametrize("where", ["csv", "out"])
def test_a_control_character_in_a_path_is_refused_before_any_write(
    tmp_path: Path, where: str, char: str
) -> None:
    people = _people(tmp_path)
    csv_path = tmp_path / f"evil{char}name.csv"
    csv_path.write_bytes(people.read_bytes())
    out = tmp_path / (f"p{char}.yaml" if where == "out" else "p.yaml")
    src = csv_path if where == "csv" else people
    before = _listing(tmp_path)

    res = runner.invoke(
        app, ["init", str(src), "--preset", "generate", "--has-header", "-o", str(out)]
    )

    assert res.exit_code == EXIT_INPUT, res.output
    assert "control character" in _flat(res.output)
    assert "evil" not in res.output
    assert _listing(tmp_path) == before


def test_a_categorical_column_publishes_with_a_notice_and_run_then_refuses(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    pd.DataFrame(
        {"age": list(range(60)), "city": ["Austin", "Boston", "Denver", "Eugene"] * 15}
    ).to_csv(tmp_path / "people.csv", index=False)
    monkeypatch.chdir(tmp_path)

    res = runner.invoke(
        app, ["init", "people.csv", "--preset", "generate", "--has-header", "-o", "p.yaml"]
    )

    assert res.exit_code == 0, res.output
    text = _flat(res.output)
    assert '"city"' in text and "allow_real_categories: true" in text and "p.yaml" in text
    cfg_text = (tmp_path / "p.yaml").read_text(encoding="utf-8")
    snap_text = (tmp_path / "people.snapshot.json").read_text(encoding="utf-8")
    assert "# NOTICE:" in cfg_text and '"city"' in cfg_text.split("tables:")[0]
    cols = {c["name"]: c for c in yaml.safe_load(cfg_text)["tables"][0]["generate_columns"]}
    assert "allow_real_categories" not in cols["city"]
    assert snap_text  # the snapshot is written too
    for value in ("Austin", "Boston", "Denver", "Eugene"):
        assert value not in res.output and value not in cfg_text.split("tables:")[0]

    run = runner.invoke(app, ["run", "p.yaml"])

    assert run.exit_code == EXIT_INPUT, run.output
    assert "Statistical real categories not allowed" in run.output


def test_a_categorical_column_notice_is_in_the_json_envelope(tmp_path: Path) -> None:
    pd.DataFrame(
        {"age": list(range(60)), "city": ["Austin", "Boston", "Denver", "Eugene"] * 15}
    ).to_csv(tmp_path / "people.csv", index=False)

    res = _scaffold(tmp_path, "--json")

    assert res.exit_code == 0, res.output
    payload = json.loads(res.stdout)
    assert payload["opt_in_columns"] == ["city"] and "allow_real_categories" in payload["notice"]


def test_a_column_name_with_a_line_break_cannot_leave_the_header_comment(tmp_path: Path) -> None:
    pd.DataFrame(
        {"age": list(range(60)), "a\nb: 1": ["Austin", "Boston", "Denver", "Eugene"] * 15}
    ).to_csv(tmp_path / "people.csv", index=False)

    res = _scaffold(tmp_path)

    assert res.exit_code == 0, res.output
    head = (tmp_path / "p.yaml").read_text(encoding="utf-8").split("\nversion:")[0]
    assert all(line.startswith("#") or not line for line in head.splitlines())


def _few_values(folder: Path) -> None:
    """A number column with three values on 40 rows each: a plain fit keeps them as they are."""
    pd.DataFrame({"qty": [1, 2, 3] * 40, "age": [20 + (i % 60) for i in range(120)]}).to_csv(
        folder / "people.csv", index=False
    )


def test_a_number_column_that_keeps_real_values_is_named_and_refused_until_it_opts_in(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _few_values(tmp_path)
    monkeypatch.chdir(tmp_path)

    res = _scaffold(tmp_path, "--json")

    assert res.exit_code == 0, res.output
    payload = json.loads(res.stdout)
    assert payload["opt_in_columns"] == ["qty"], payload
    assert "exact numbers" in payload["notice"] and "allow_real_categories" in payload["notice"]

    refused = runner.invoke(app, ["run", "p.yaml"])

    assert refused.exit_code == EXIT_INPUT, refused.output
    text = _flat(refused.output)
    assert "statistical_real_numbers_not_allowed" in text
    # The advice is followed as it is written: the key on the column, then the run works.
    assert "allow_real_categories: true" in text
    cfg = yaml.safe_load((tmp_path / "p.yaml").read_text(encoding="utf-8"))
    for column in cfg["tables"][0]["generate_columns"]:
        if column["name"] == "qty":
            column["allow_real_categories"] = True
    (tmp_path / "p.yaml").write_text(yaml.safe_dump(cfg, sort_keys=False), encoding="utf-8")
    assert runner.invoke(app, ["run", "p.yaml", "--rows", "5"]).exit_code == 0


def _fit(tmp_path: Path, *extra: str):
    return runner.invoke(
        app,
        [
            "fit",
            str(tmp_path / "people.csv"),
            "--has-header",
            "-o",
            str(tmp_path / "s.json"),
            *extra,
        ],
    )


def test_fit_lists_the_columns_that_keep_real_values(tmp_path: Path) -> None:
    _few_values(tmp_path)

    res = _fit(tmp_path)

    assert res.exit_code == 0, res.output
    text = _flat(res.output)
    assert "real values kept for: qty." in text
    assert "To generate from qty, add `allow_real_categories: true`" in text
    assert "age" not in text.split("real values kept for:")[1].split(".")[0]


def test_fit_json_holds_the_same_lists_as_the_text(tmp_path: Path) -> None:
    _few_values(tmp_path)

    payload = json.loads(_fit(tmp_path, "--json").stdout)

    assert payload["real_values_kept"] == ["qty"]
    assert payload["allow_real_categories_needed"] == ["qty"]


def test_a_kept_column_that_needs_no_consent_is_listed_without_the_advice(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Dates and cells of a joint are kept (the engine lists them) but `allow_real_categories`
    is for labels and exact numbers only: `age` here is listed, and the advice names `city`."""
    pd.DataFrame(
        {
            "city": ["Austin", "Boston", "Denver", "Eugene"] * 30,
            "age": [20 + (i % 60) for i in range(120)],
        }
    ).to_csv(tmp_path / "people.csv", index=False)
    import decoy_engine.generation.statistical as statistical

    real = statistical.snapshot_kept_value_columns
    monkeypatch.setattr(
        statistical, "snapshot_kept_value_columns", lambda snap: (*real(snap), "age")
    )

    payload = json.loads(_fit(tmp_path, "--json").stdout)

    assert payload["real_values_kept"] == ["city", "age"], payload
    assert payload["allow_real_categories_needed"] == ["city"], payload
    text = _flat(_fit(tmp_path).output)
    assert "real values kept for: city, age." in text
    assert "To generate from city, add" in text and "from city, age" not in text


def test_a_name_the_display_rule_refuses_is_not_printed_by_the_fit_lists(tmp_path: Path) -> None:
    pd.DataFrame({"unit price": [1, 2, 3] * 40, "age": [20 + (i % 60) for i in range(120)]}).to_csv(
        tmp_path / "people.csv", index=False
    )

    res = _fit(tmp_path)
    payload = json.loads(_fit(tmp_path, "--json").stdout)

    assert res.exit_code == 0, res.output
    assert "unit price" not in _flat(res.output), res.output
    assert "real values kept for: #1." in _flat(res.output)  # by position, as the scaffold does
    assert payload["real_values_kept"] == ["unit price"]  # a program matches the `columns` keys


def test_every_column_that_needs_consent_is_named_not_only_the_first(tmp_path: Path) -> None:
    """The engine refuses at the first column without consent; the scaffold asks it again with
    each one set, so the notice, the file header and `opt_in_columns` hold all of them."""
    pd.DataFrame(
        {
            "city": ["Austin", "Boston", "Denver", "Eugene"] * 30,
            "qty": [1, 2, 3] * 40,
            "size": [10, 20, 30] * 40,
            "age": [20 + (i % 60) for i in range(120)],
        }
    ).to_csv(tmp_path / "people.csv", index=False)

    res = _scaffold(tmp_path, "--json")

    assert res.exit_code == 0, res.output
    payload = json.loads(res.stdout)
    assert payload["opt_in_columns"] == ["city", "qty", "size"], payload
    head = (tmp_path / "p.yaml").read_text(encoding="utf-8").split("\nversion:")[0]
    assert '"city", "qty", "size"' in head
    cfg = yaml.safe_load((tmp_path / "p.yaml").read_text(encoding="utf-8"))
    assert not any("allow_real_categories" in c for c in cfg["tables"][0]["generate_columns"])
    # The file is written without the consent: the reader gives it, and then the run works.
    for column in cfg["tables"][0]["generate_columns"]:
        if column["name"] in payload["opt_in_columns"]:
            column["allow_real_categories"] = True
    (tmp_path / "p.yaml").write_text(yaml.safe_dump(cfg, sort_keys=False), encoding="utf-8")
    assert runner.invoke(app, ["run", str(tmp_path / "p.yaml"), "--rows", "5"]).exit_code == 0


def _sensitive_header(tmp_path: Path) -> None:
    pd.DataFrame(
        {
            "[/red]": [f"user{i}@example.test" for i in range(60)],
            "age": [20 + (i % 40) for i in range(60)],
        }
    ).to_csv(tmp_path / "people.csv", index=False)


@pytest.mark.parametrize("flags", [(), ("--include-values",)], ids=["withheld", "raw"])
def test_a_header_that_looks_like_markup_cannot_stop_fit(tmp_path: Path, flags: tuple) -> None:
    """The warning about sensitive columns and the summary of the withheld ones print each name
    through the display rule, as plain text."""
    _sensitive_header(tmp_path)

    human = _fit(tmp_path, *flags)
    machine = _fit(tmp_path, *flags, "--json")

    assert (human.exit_code, machine.exit_code) == (0, 0), human.output + machine.output
    text = _flat(human.output)
    assert "[/red]" not in text and "<withheld>" in text, text
    assert "sensitive column(s)" in text
    payload = json.loads(machine.stdout)
    assert payload["redacted_columns"] == ["[/red]"]  # the same name as the key of `columns`
    assert "[/red]" in payload["columns"]


def test_a_column_name_that_cannot_be_shown_is_named_by_its_position_in_the_notice(
    tmp_path: Path,
) -> None:
    pd.DataFrame({"age": [20 + (i % 60) for i in range(120)], "[/red]": [1, 2, 3] * 40}).to_csv(
        tmp_path / "people.csv", index=False
    )

    res = _scaffold(tmp_path, "--json")

    assert res.exit_code == 0, res.output
    payload = json.loads(res.stdout)
    assert payload["opt_in_columns"] == ["#2"], payload
    assert "[/red]" not in res.output and "#2" in payload["notice"]


def test_json_names_match_the_keys_of_columns_for_headers_that_cannot_be_shown(
    tmp_path: Path,
) -> None:
    """One sensitive and one plain header that the display rule refuses: the JSON lists keep the
    names as they are, so a program can match them with `columns`; only the text is for people."""
    pd.DataFrame(
        {
            "[/red]": [f"user{i}@example.test" for i in range(120)],
            "unit price": [1, 2, 3] * 40,
        }
    ).to_csv(tmp_path / "people.csv", index=False)

    payload = json.loads(_fit(tmp_path, "--json").stdout)
    text = _flat(_fit(tmp_path).output)

    assert set(payload["columns"]) == {"[/red]", "unit price"}
    assert payload["redacted_columns"] == ["[/red]"]
    assert payload["real_values_kept"] == ["unit price"]
    assert payload["allow_real_categories_needed"] == ["unit price"]
    assert "[/red]" not in text and "unit price" not in text, text
