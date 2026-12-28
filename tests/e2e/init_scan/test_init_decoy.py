"""INIT-SCAN-SCAFFOLD C5a: `decoy init` writes the reviewed scan scaffold as `.decoy` text.

Acceptance tests AT-C5a, b, c, d, f, h, i, k and u of the plan. Mutations are named in each
docstring (M-C5x) and were run by hand: each turns the named test red.
"""

from __future__ import annotations

import copy
import json
import os
import re
import stat
from pathlib import Path
from unittest import mock

import pandas as pd
import pytest
import yaml
from typer.testing import CliRunner

from decoy import _mask_secret_guidance
from decoy.__main__ import app
from decoy._config_file import load_pipeline
from tests.e2e.conftest import FakeModels
from tests.e2e.init_scan.conftest import clear_marks
from tests.keyed_secret import TEST_MASK_SECRET

runner = CliRunner()
MARKER = "MARKER-7f3a"
GOLDEN = Path(__file__).parents[2] / "fixtures" / "init_scaffold" / "three-sources.decoy"
AMBIGUOUS = "layout.pipeline_file_ambiguous"


def _init(*args: str, input: str | None = None):
    return runner.invoke(app, ["init", *args], input=input)


def _in_project(root: Path, *args: str):
    return runner.invoke(app, ["--project", str(root), "init", *args], input="")


def _text(result) -> str:
    return result.output + result.stderr


def _marks(text: str, name: str = "scaffold.decoy") -> int:
    """The `?` marks the loader finds in the full text, header included."""
    return len(load_pipeline(Path(name), text=text).unreviewed)


def _statements(text: str) -> list[str]:
    """The column statement lines of the tables: no comment line, brace or table head, and no
    beside note."""
    out: list[str] = []
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith(
            ("#", "}", "mask ", "decoy ", "pipeline", "seed ", "secret ")
        ):
            continue
        out.append(re.sub(r"  # .*$", "", line))
    return out


@pytest.fixture
def workdir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("USERPROFILE", str(home))
    monkeypatch.delenv("DECOY_PROJECT", raising=False)
    work = tmp_path / "work"
    work.mkdir()
    monkeypatch.chdir(work)
    return work


@pytest.fixture
def people(workdir: Path) -> Path:
    path = workdir / "people.csv"
    rows = ["id,email,dob,notes"]
    rows += [
        f"{i},user{i}@example.invalid,19{70 + i % 30}-0{1 + i % 9}-1{i % 9},free text {i}"
        for i in range(200)
    ]
    path.write_text("\n".join(rows) + "\n", encoding="utf-8")
    return path


@pytest.fixture
def two(workdir: Path, people: Path) -> list[str]:
    (workdir / "orders.csv").write_text(
        "order_id,customer_id,amount\n" + "\n".join(f"{i},{i % 7},{i}.5" for i in range(50)) + "\n"
    )
    return ["people.csv", "orders.csv"]


@pytest.fixture
def three(workdir: Path, two: list[str]) -> list[str]:
    pd.DataFrame(
        {"id": range(30), "full_name": [f"n{i}" for i in range(30)], "phone": ["555"] * 30}
    ).to_parquet(workdir / "customers.parquet")
    return [*two, "customers.parquet"]


def _project(workdir: Path) -> Path:
    root = workdir / "acme"
    for folder in ("pipelines", "out"):
        (root / folder).mkdir(parents=True)
    (root / "decoy.yaml").write_text("kind: decoy-project/v1\n", encoding="utf-8")
    return root


def _no_scan(monkeypatch: pytest.MonkeyPatch) -> mock.Mock:
    spy = mock.Mock(side_effect=AssertionError("scan_descriptors must not run"))
    monkeypatch.setattr("decoy.cli.project._scan_scaffold.scan_descriptors", spy)
    return spy


# --- AT-C5a ------------------------------------------------------------------------------------


def test_every_column_statement_ends_with_a_mark_and_has_its_note_beside(
    two, workdir, mask_secret
) -> None:
    """M-C5a ignores `review` in `convert_config`; a note written above the line fails it."""
    result = _init(*two, "--has-header", "-o", "p.decoy", "--json")
    assert result.exit_code == 0, _text(result)
    review_count = json.loads(result.stdout)["review_count"]
    text = (workdir / "p.decoy").read_text(encoding="utf-8")

    statements = _statements(text)
    assert len(statements) == review_count == 7
    assert all(line.endswith(" ?") for line in statements), statements
    raw = [
        line
        for line in text.splitlines()
        if line.strip()
        and not line.lstrip().startswith(("#", "}", "mask ", "decoy ", "pipeline"))
        and not line.lstrip().startswith(("seed ", "secret "))
    ]
    assert len(raw) == review_count
    for line in raw:
        assert re.match(r"^ +.+ \?  # \S", line), line
    assert "REVIEW:" not in text
    assert _marks(text) == review_count

    shown = runner.invoke(app, ["validate", "config", "p.decoy", "--json"])
    assert shown.exit_code != 0
    doc = json.loads(shown.stdout)
    assert doc["status"] == "error" and "error" not in doc
    assert "has not been reviewed" in doc["messages"][0]["message"]
    assert len(doc["messages"]) == review_count  # one finding per mark, and nothing else


def test_with_every_mark_removed_the_scaffold_validates_and_runs(two, workdir, monkeypatch) -> None:
    assert _init(*two, "--has-header", "-o", "p.decoy").exit_code == 0
    cleared = clear_marks((workdir / "p.decoy").read_text(encoding="utf-8"))
    (workdir / "p.decoy").write_text(cleared, encoding="utf-8")

    assert runner.invoke(app, ["validate", "config", "p.decoy"]).exit_code == 0
    monkeypatch.setenv(
        "DECOY_MASK_SECRET", TEST_MASK_SECRET
    )  # the scaffold declares env:DECOY_MASK_SECRET
    ran = runner.invoke(app, ["run", "p.decoy"])

    assert ran.exit_code == 0, _text(ran)
    written = {p.name for p in workdir.rglob("*.masked.csv")}
    assert written == {"people.masked.csv", "orders.masked.csv"}


def test_stdout_is_decoy_text_that_passes_the_pre_write_check(people, workdir, mask_secret) -> None:
    result = _init("people.csv", "--has-header", "-o", "-")
    assert result.exit_code == 0, _text(result)

    text = result.stdout
    assert "\ndecoy 1\n" in text and not text.lstrip().startswith(("version:", "{"))
    assert _marks(text) == len(_statements(text)) == 4
    (workdir / "copy.decoy").write_text(text, encoding="utf-8")
    marked = runner.invoke(app, ["validate", "config", "copy.decoy"])
    assert marked.exit_code != 0 and "lang.unreviewed" in _text(marked)
    (workdir / "copy.decoy").write_text(clear_marks(text), encoding="utf-8")
    assert runner.invoke(app, ["validate", "config", "copy.decoy"]).exit_code == 0


def test_source_paths_resolve_from_the_files_folder(two, workdir, monkeypatch) -> None:
    (workdir / "sub").mkdir()
    result = _init(*two, "--has-header", "-o", "sub/p.decoy")
    assert result.exit_code == 0, _text(result)

    path = workdir / "sub" / "p.decoy"
    text = path.read_text(encoding="utf-8")
    assert 'csv("../people.csv"' in text and 'csv("../orders.csv"' in text
    path.write_text(clear_marks(text), encoding="utf-8")
    monkeypatch.setenv("DECOY_MASK_SECRET", TEST_MASK_SECRET)
    ran = runner.invoke(app, ["run", "sub/p.decoy"])
    assert ran.exit_code == 0, _text(ran)


# --- AT-C5b ------------------------------------------------------------------------------------


@pytest.mark.parametrize("name", ["p.yaml", "p.yml"])
def test_a_yaml_output_name_gives_yaml(people, workdir, name) -> None:
    assert _init("people.csv", "--has-header", "-o", name).exit_code == 0
    assert yaml.safe_load((workdir / name).read_text(encoding="utf-8"))["version"] == 2


def test_a_decoy_output_name_gives_decoy(people, workdir) -> None:
    assert _init("people.csv", "--has-header", "-o", "p.decoy").exit_code == 0
    assert "decoy 1" in (workdir / "p.decoy").read_text(encoding="utf-8")


def test_stdout_is_yaml_with_the_yaml_flag(people, workdir) -> None:
    result = _init("people.csv", "--has-header", "-o", "-", "--yaml")
    assert result.exit_code == 0, _text(result)
    assert yaml.safe_load(result.stdout)["version"] == 2


@pytest.mark.parametrize(
    ("args", "code"),
    [
        (["-o", "p.txt"], "init.output_kind"),
        (["-o", "noext"], "init.output_kind"),
        (["--yaml", "-o", "p.decoy"], "init.output_kind_conflict"),
    ],
)
def test_a_kind_refusal_exits_1_before_any_read_or_write(
    people, workdir, monkeypatch, args, code
) -> None:
    """M-C5b accepts `--yaml -o p.decoy`; M-C5b2 decides the kind after the scan."""
    spy = _no_scan(monkeypatch)
    before = {p.name for p in workdir.iterdir()}

    result = _init("people.csv", "--has-header", *args)

    assert result.exit_code == 1, _text(result)
    assert code in result.stderr
    assert {p.name for p in workdir.iterdir()} == before
    spy.assert_not_called()


def test_the_output_kind_text_names_the_suffixes(people, workdir) -> None:
    result = _init("people.csv", "--has-header", "-o", "p.txt")
    assert all(s in result.stderr for s in (".yaml", ".yml", ".decoy"))


def test_a_kind_refusal_in_a_project_makes_no_member_folder(people, workdir, monkeypatch) -> None:
    root = _project(workdir)
    spy = _no_scan(monkeypatch)

    result = _in_project(root, "people.csv", "--has-header", "--yaml", "-o", str(root / "x.decoy"))

    assert result.exit_code == 1
    assert "init.output_kind_conflict" in result.stderr
    assert list((root / "pipelines").iterdir()) == []
    spy.assert_not_called()


def test_an_input_with_a_wrong_suffix_is_an_output_collision_first(people, workdir) -> None:
    """M-C5b3 checks the suffix before the collision."""
    result = _init("people.csv", "--has-header", "-o", "people.csv")

    assert result.exit_code == 1
    assert "init.output_is_input" in result.stderr
    assert "init.output_kind" not in result.stderr


def test_a_kind_refusal_exits_1_with_json_too(people, workdir) -> None:
    result = _init("people.csv", "--has-header", "-o", "p.txt", "--json")
    assert result.exit_code == 1
    assert not (workdir / "p.txt").exists()


def test_an_existing_decoy_output_is_refused_without_a_prompt_or_a_scan(people, workdir) -> None:
    """The AT-C3f rule holds for the `.decoy` kind."""
    out = workdir / "p.decoy"
    out.write_text("keep me")
    spy = mock.Mock(side_effect=AssertionError("scan_descriptors must not run"))

    with mock.patch("decoy.cli.project._scan_scaffold.scan_descriptors", spy):
        result = _init("people.csv", "--has-header", "-o", "p.decoy", input="")

    assert result.exit_code == 1
    assert "init.output_exists" in result.stderr and "--yes" in result.stderr
    assert out.read_text() == "keep me"
    spy.assert_not_called()
    assert _init("people.csv", "--has-header", "-o", "p.decoy", "--yes").exit_code == 0
    assert "decoy 1" in out.read_text()


# --- AT-C5c ------------------------------------------------------------------------------------


def test_the_member_default_is_decoy_and_the_yaml_flag_gives_yaml(people, workdir) -> None:
    """M-C5c keeps `"yaml"` in `member_placement`."""
    root = _project(workdir)
    result = _in_project(root, "people.csv", "--has-header")
    assert result.exit_code == 0, _text(result)
    folder = root / "pipelines" / "people"
    assert [p.name for p in folder.iterdir()] == ["pipeline.decoy"]

    yaml_root = workdir / "acme2"
    (yaml_root / "pipelines").mkdir(parents=True)
    (yaml_root / "decoy.yaml").write_text("kind: decoy-project/v1\n", encoding="utf-8")
    assert _in_project(yaml_root, "people.csv", "--has-header", "--yaml").exit_code == 0
    assert [p.name for p in (yaml_root / "pipelines" / "people").iterdir()] == ["pipeline.yaml"]


@pytest.mark.parametrize(("held", "flags"), [("pipeline.yaml", []), ("pipeline.decoy", ["--yaml"])])
@pytest.mark.parametrize("yes", [False, True])
def test_a_folder_holding_the_other_kind_is_ambiguous(people, workdir, held, flags, yes) -> None:
    root = _project(workdir)
    folder = root / "pipelines" / "people"
    folder.mkdir()
    (folder / held).write_text("keep me", encoding="utf-8")

    result = _in_project(root, "people.csv", "--has-header", *flags, *(["--yes"] if yes else []))

    assert result.exit_code == 1, _text(result)
    assert AMBIGUOUS in result.stderr
    assert [p.name for p in folder.iterdir()] == [held]
    assert (folder / held).read_text(encoding="utf-8") == "keep me"


# --- AT-C5d ------------------------------------------------------------------------------------


def test_init_calls_the_converter_once_with_the_starter_config_and_notes(
    two, workdir, monkeypatch
) -> None:
    """M-C5d builds the `.decoy` text from the scan directly, not from config plus notes."""
    import decoy.lang

    real = decoy.lang.convert_config
    calls: list[tuple[dict, dict, str]] = []

    def spy(config, *, review=None):
        returned = real(config, review=review)
        calls.append((copy.deepcopy(config), dict(review or {}), returned))
        return returned

    monkeypatch.setattr("decoy.lang.convert_config", spy)

    result = _init(*two, "--has-header", "-o", "p.decoy", "--json")

    assert result.exit_code == 0, _text(result)
    assert len(calls) == 1
    config, review, returned = calls[0]
    assert config["sources"]["people"]["path"] == "people.csv"  # after the path rewrite
    assert len(review) == json.loads(result.stdout)["review_count"] == 7
    assert all(isinstance(note, str) and "\n" not in note for note in review.values())
    text = (workdir / "p.decoy").read_text(encoding="utf-8")
    assert text.endswith(returned)
    header = text[: -len(returned)].splitlines()
    assert header and all(line.startswith("#") for line in header)
    joined = "\n".join(header)
    assert "decoy init" in joined and "decoy validate" in joined and "?" in joined


# --- AT-C5f ------------------------------------------------------------------------------------


def test_three_source_decoy_scaffold_matches_the_golden(
    three, workdir, fake_models: FakeModels
) -> None:
    """Any byte change fails; a deliberate change regenerates the fixture and names it in CHANGELOG."""
    result = _init(*three, "--has-header", "--detectors", "classifier,ner", "-o", "p.decoy")
    assert result.exit_code == 0, _text(result)

    text = (workdir / "p.decoy").read_text(encoding="utf-8")
    assert text == GOLDEN.read_text(encoding="utf-8")
    assert "scan before" not in text and "pre_scan" not in text


# --- AT-C5h ------------------------------------------------------------------------------------


@pytest.fixture
def cards(workdir: Path) -> Path:
    path = workdir / "cards.csv"
    pd.DataFrame(
        {"card_number": ["4111111111111111", "5500005555555559", "340000000000009"] * 10}
    ).to_csv(path, index=False)
    return path


def test_a_keyed_decoy_scaffold_carries_the_secret_guidance_and_the_hint(cards, workdir) -> None:
    """M-C5h drops the guidance from the `.decoy` header."""
    result = _init("cards.csv", "--has-header", "-y", "-o", "pipeline.decoy")
    assert result.exit_code == 0, _text(result)

    text = (workdir / "pipeline.decoy").read_text(encoding="utf-8")
    config = load_pipeline(Path("pipeline.decoy"), text=text).config
    from decoy_engine.secret_providers import secret_requirements_for_config

    assert secret_requirements_for_config(config)
    for needle in (
        "a mask secret is REQUIRED",
        _mask_secret_guidance.CODE,
        "DECOY_MASK_SECRET",
        "decoy explain keys",
    ):
        assert needle in text, needle
    assert "global_settings" not in text  # the `.decoy` remedy is a `secret` line, not YAML
    assert 'secret ref("env:DECOY_MASK_SECRET")' in text
    assert not [
        ln for ln in text.splitlines() if ln.startswith("#   decoy run ") and "--mask-secret" in ln
    ]
    assert _mask_secret_guidance.INIT_HINT in " ".join(result.output.split())


def test_the_yaml_twin_gives_the_same_hint(cards, workdir) -> None:
    result = _init("cards.csv", "--has-header", "-y", "--yaml", "-o", "pipeline.yaml")
    assert result.exit_code == 0, _text(result)
    assert _mask_secret_guidance.INIT_HINT in " ".join(result.output.split())


def test_an_unkeyed_decoy_scaffold_has_neither(people, workdir) -> None:
    # Not `c0`, `c1`: `init` reads those as diagnosis codes and writes a keyed `hash`.
    pd.DataFrame({"city": [f"town {i}" for i in range(30)]}).to_csv(workdir / "c.csv", index=False)
    result = _init("c.csv", "--has-header", "-o", "c.decoy")
    assert result.exit_code == 0, _text(result)
    assert "REQUIRED" not in (workdir / "c.decoy").read_text(encoding="utf-8")
    assert _mask_secret_guidance.INIT_HINT not in " ".join(result.output.split())


# --- AT-C5i ------------------------------------------------------------------------------------


def test_marker_never_reaches_any_decoy_output(workdir, fake_models: FakeModels) -> None:
    """M-C5i writes a note into the header or a note line without `comment_text`."""
    (workdir / "m.csv").write_text("a,b\n" + f"{MARKER},{MARKER}\n" * 50)
    flags = ["--has-header", "--detectors", "classifier,ner"]
    on_stdout = _init("m.csv", *flags, "-o", "-")
    assert on_stdout.exit_code == 0, _text(on_stdout)
    assert MARKER not in _text(on_stdout)

    as_json = _init("m.csv", *flags, "-o", "p.decoy", "--json", "-v")
    assert as_json.exit_code == 0, _text(as_json)
    assert MARKER not in _text(as_json) + (workdir / "p.decoy").read_text(encoding="utf-8")


def test_hostile_names_give_a_file_the_loader_reads_with_exactly_the_marks(workdir) -> None:
    (workdir / "x # y.csv").write_text(
        'a: b # c,-x,"""q"""\n' + "alpha,beta,gamma\n" * 30, encoding="utf-8"
    )
    result = _init("x # y.csv", "--has-header", "-o", "p.decoy", "--json")
    assert result.exit_code == 0, _text(result)
    review_count = json.loads(result.stdout)["review_count"]
    text = (workdir / "p.decoy").read_text(encoding="utf-8")

    assert _marks(text) == review_count == 3
    columns = [
        c["name"] for c in load_pipeline(Path("p.decoy"), text=text).config["tables"][0]["columns"]
    ]
    assert columns == ["a: b # c", "-x", '"q"']
    program = text[text.index("decoy 1") :]
    assert "REVIEW:" not in program
    marked = [line for line in program.splitlines() if " ?" in line]
    assert len(marked) == 3
    for line in marked:
        assert re.match(r"^ +.+ \?  # \S", line), line
    header = text[: text.index("decoy 1")]
    assert all(line.startswith("#") for line in header.splitlines() if line)


@pytest.mark.parametrize(("flags", "name"), [([], "p.decoy"), (["--yaml"], "p.yaml")])
def test_a_column_name_with_a_line_break_is_refused_for_both_kinds(workdir, flags, name) -> None:
    """M-C5i prints names without the control-character check."""
    (workdir / "n.csv").write_text('"a\nb",c\n' + "x,y\n" * 30, encoding="utf-8")

    result = _init("n.csv", "--has-header", *flags, "-o", name)

    assert result.exit_code == 1, _text(result)
    assert "init.unsafe_name" in result.stderr
    assert not (workdir / name).exists()


def test_a_header_with_an_apostrophe_scaffolds_and_reloads_exactly(workdir) -> None:
    """M-C5m / M-C5n: the default kind must not fail on an ordinary header like `Owner's email`."""
    (workdir / "o.csv").write_text("Owner's email\n" + "a@example.invalid\n" * 30, encoding="utf-8")

    result = _init("o.csv", "--has-header", "-o", "p.decoy", "--json")

    assert result.exit_code == 0, _text(result)
    text = (workdir / "p.decoy").read_text(encoding="utf-8")
    loaded = load_pipeline(Path("p.decoy"), text=text)
    assert [c["name"] for c in loaded.config["tables"][0]["columns"]] == ["Owner's email"]
    assert len(loaded.unreviewed) == json.loads(result.stdout)["review_count"] == 1


# --- AT-C5k ------------------------------------------------------------------------------------


@pytest.mark.skipif(os.name != "posix", reason="POSIX file modes")
def test_the_decoy_scaffold_is_owner_only(people, workdir) -> None:
    """M-C5k writes the `.decoy` text with `Path.write_text`."""
    previous = os.umask(0)
    try:
        assert _init("people.csv", "--has-header", "-o", "p.decoy").exit_code == 0
    finally:
        os.umask(previous)
    assert stat.S_IMODE((workdir / "p.decoy").stat().st_mode) == 0o600


def test_a_failed_decoy_write_leaves_no_partial_output_and_no_temp_file(people, workdir) -> None:
    out = workdir / "p.decoy"
    out.write_text("old bytes")
    before = {p.name for p in workdir.iterdir()}
    with mock.patch("os.replace", side_effect=OSError("boom")):
        result = _init("people.csv", "--has-header", "-o", "p.decoy", "--yes")

    assert result.exit_code == 3, _text(result)
    assert out.read_text() == "old bytes"
    assert {p.name for p in workdir.iterdir()} == before


# --- AT-C5u (init half) ------------------------------------------------------------------------


def test_the_marks_the_loader_finds_equal_the_marks_init_counted(three, workdir) -> None:
    """The pre-write check compares the loader's count with the mark-able review keys."""
    result = _init(*three, "--has-header", "-o", "p.decoy", "--json")
    assert result.exit_code == 0, _text(result)
    review_count = json.loads(result.stdout)["review_count"]
    assert _marks((workdir / "p.decoy").read_text(encoding="utf-8")) == review_count


def test_a_failed_pre_write_check_exits_3_and_writes_nothing(people, workdir, monkeypatch) -> None:
    """The text and the count disagree: nothing is written, the text names no value."""
    import decoy.lang

    real = decoy.lang.convert_config

    def drop_marks(config, *, review=None):
        return real(config)  # a converter that ignores `review`

    monkeypatch.setattr("decoy.lang.convert_config", drop_marks)
    result = _init("people.csv", "--has-header", "-o", "p.decoy")

    assert result.exit_code == 3, _text(result)
    assert not (workdir / "p.decoy").exists()
    assert "user1@example" not in _text(result)
