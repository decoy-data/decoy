"""INIT-SCAN-SCAFFOLD C3b: the `--json` envelope, member naming, format enum and fixed width.

Acceptance tests AT-C3j, AT-C3n, AT-C3p2, AT-C3t of the plan, plus the raw `--layout` check on
`decoy init` and `decoy scan`. Mutations are named in each docstring and were run by hand.
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

import pandas as pd
import pytest
from decoy_engine.profiling import DECIDED_BY
from typer.testing import CliRunner

from decoy.__main__ import app
from tests.e2e.conftest import FakeModels

runner = CliRunner()
MARKER = "MARKER-7f3a"
GOLDEN = Path(__file__).parents[2] / "fixtures" / "init_scaffold" / "three-sources.yaml"


def _init(*args: str, input: str | None = None):
    return runner.invoke(app, ["init", *args], input=input)


def _in_project(root: Path, *args: str):
    return runner.invoke(app, ["--project", str(root), "init", *args], input="")


def _text(result) -> str:
    return result.output + result.stderr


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
def three(workdir: Path) -> list[str]:
    rows = ["id,email,dob,notes"]
    rows += [
        f"{i},user{i}@example.invalid,19{70 + i % 30}-0{1 + i % 9}-1{i % 9},free text {i}"
        for i in range(200)
    ]
    (workdir / "people.csv").write_text("\n".join(rows) + "\n", encoding="utf-8")
    (workdir / "orders.csv").write_text(
        "order_id,customer_id,amount\n" + "\n".join(f"{i},{i % 7},{i}.5" for i in range(50)) + "\n"
    )
    pd.DataFrame(
        {"id": range(30), "full_name": [f"n{i}" for i in range(30)], "phone": ["555"] * 30}
    ).to_parquet(workdir / "customers.parquet")
    return ["people.csv", "orders.csv", "customers.parquet"]


def _project(workdir: Path) -> Path:
    root = workdir / "acme"
    for folder in ("pipelines", "out"):
        (root / folder).mkdir(parents=True)
    (root / "decoy.yaml").write_text("kind: decoy-project/v1\n", encoding="utf-8")
    return root


def _csv(path: Path) -> Path:
    path.write_text("city,note\n" + "\n".join(f"c{i},n{i}" for i in range(20)) + "\n")
    return path


# --- AT-C3j ------------------------------------------------------------------------------------


def test_json_envelope_keys_and_types(three, workdir, fake_models: FakeModels) -> None:
    """M-C3j keeps today's `source` key and `mode: scaffold-from-file`."""
    result = _init(
        *three, "--has-header", "--detectors", "classifier,ner", "-o", "p.yaml", "--json"
    )
    assert result.exit_code == 0, _text(result)
    doc = json.loads(result.stdout)
    body = (workdir / "p.yaml").read_text()

    assert doc["command"] == "init" and doc["status"] == "ok"
    assert doc["mode"] == "scaffold-from-sources"
    assert doc["out"] == "p.yaml"
    assert doc["sources"] == three
    assert "source" not in doc
    assert doc["table_count"] == 3
    counts = doc["suggestion_counts"]
    assert tuple(counts) == DECIDED_BY
    assert all(isinstance(v, int) for v in counts.values())
    assert sum(counts.values()) == doc["column_count"] == 10
    assert counts["regex"] >= 1 and counts["fallback"] >= 1
    reviews = re.findall(r"^\s*# REVIEW:", body, flags=re.MULTILINE)  # the header names it once
    assert doc["review_count"] == len(reviews) > 0
    assert doc["link_candidate_count"] == 0
    assert doc["detectors"] == [
        {"source": "regex", "model_id": None, "model_version": None},
        {"source": "classifier", "model_id": "lgbm-v1", "model_version": "0.1.0"},
        {"source": "ner", "model_id": "en_core_web_sm", "model_version": "3.8.0"},
    ]


def test_json_envelope_names_the_member_in_a_project(three, workdir) -> None:
    root = _project(workdir)
    result = runner.invoke(
        app, ["--project", str(root), "init", *three, "--has-header", "--json"], input=""
    )
    assert result.exit_code == 0, _text(result)
    doc = json.loads(result.stdout)
    assert doc["name"] == "people" and doc["project"] == str(root)
    assert (root / "pipelines" / "people" / "pipeline.decoy").is_file()


# --- AT-C3n ------------------------------------------------------------------------------------


def test_three_source_scaffold_matches_the_golden(three, workdir, fake_models: FakeModels) -> None:
    """Any byte change fails; a deliberate change regenerates the fixture and names it in CHANGELOG."""
    result = _init(*three, "--has-header", "--detectors", "classifier,ner", "-o", "p.yaml")
    assert result.exit_code == 0, _text(result)
    assert (workdir / "p.yaml").read_text() == GOLDEN.read_text()


# --- AT-C3p2 -----------------------------------------------------------------------------------


def _fixed_width(workdir: Path) -> None:
    (workdir / "w.txt").write_text("".join(f"{i:03d}name{i:02d}\n" for i in range(30)))
    (workdir / "w.layout.yaml").write_text(
        "columns:\n  - {name: id, start: 0, width: 3}\n  - {name: label, start: 3, width: 6}\n"
    )


def test_fixed_width_with_a_layout_scaffolds(workdir) -> None:
    """M-C3p2 keeps the old suffix precheck, which refuses `.txt`."""
    _fixed_width(workdir)
    result = _init(
        "w.txt", "--format", "fixed-width", "--layout", "w.layout.yaml", "-o", "p.yaml", "--json"
    )
    assert result.exit_code == 0, _text(result)
    doc = json.loads(result.stdout)
    assert doc["sources"] == ["w.txt"] and doc["column_count"] == 2
    assert "w.masked.csv" in (workdir / "p.yaml").read_text()
    assert runner.invoke(app, ["validate", "config", "p.yaml", "--quiet"]).exit_code == 0


def test_a_fixed_width_suffix_needs_no_format_flag(workdir) -> None:
    _fixed_width(workdir)
    (workdir / "w.txt").rename(workdir / "w.fwf")
    result = _init("w.fwf", "--layout", "w.layout.yaml", "-o", "p.yaml")
    assert result.exit_code == 0, _text(result)
    assert "w.masked.csv" in (workdir / "p.yaml").read_text()


def test_fixed_width_without_a_layout_is_refused(workdir) -> None:
    _fixed_width(workdir)
    result = _init("w.txt", "--format", "fixed-width", "-o", "p.yaml")
    assert result.exit_code == 1 and "--layout" in _text(result)
    assert not (workdir / "p.yaml").exists()


def test_format_is_an_enum(three) -> None:
    """M-C3p3 declares `--format` as free text, so the bad value reaches the scan."""
    bad = _init("people.csv", "--format", "xml", "--has-header", "-o", "-")
    assert bad.exit_code == 2
    ok = _init("people.csv", "--format", "delimited", "--has-header", "-o", "-")
    assert ok.exit_code == 0, _text(ok)


def test_an_unknown_suffix_is_still_refused_without_a_format(workdir) -> None:
    (workdir / "data.xlsx").write_bytes(b"not a table")
    result = _init("data.xlsx", "--has-header", "-o", "-")
    assert result.exit_code == 1
    assert "unsupported file extension; expected" in _text(result)


# --- AT-C3t ------------------------------------------------------------------------------------


def test_several_sources_name_the_member_after_the_first(workdir) -> None:
    """M-C3t names the member from the last source; M-C3t2 opens a name prompt."""
    root = _project(workdir)
    for name in ("a.csv", "b.csv"):
        _csv(workdir / name)
    result = _in_project(root, "a.csv", "b.csv", "--has-header", "--yaml")
    assert result.exit_code == 0, _text(result)
    assert (root / "pipelines" / "a" / "pipeline.yaml").is_file()
    assert "Pipeline name" not in _text(result)


def test_a_leading_underscore_gives_the_cleaned_member_name(workdir) -> None:
    root = _project(workdir)
    _csv(workdir / "_people.csv")
    _csv(workdir / "b.csv")
    result = _in_project(root, "_people.csv", "b.csv", "--has-header", "--yaml")
    assert result.exit_code == 0, _text(result)
    assert (root / "pipelines" / "people" / "pipeline.yaml").is_file()


def test_a_long_stem_gives_a_valid_56_character_member(workdir) -> None:
    from decoy.cli.io import is_valid_name

    root = _project(workdir)
    stem = "x" * 65
    _csv(workdir / f"{stem}.csv")
    result = _in_project(root, f"{stem}.csv", "--has-header", "--yaml")
    assert result.exit_code == 0, _text(result)
    (member,) = (p.name for p in (root / "pipelines").iterdir())
    assert len(member) == 56 and is_valid_name(member)


@pytest.mark.skipif(sys.platform == "win32", reason="CON is a device name on Windows")
def test_a_reserved_stem_falls_back_to_pipeline(workdir) -> None:
    """M-C3t3 raises the invalid-name refusal for a derived name too."""
    root = _project(workdir)
    _csv(workdir / "CON.csv")
    _csv(workdir / "b.csv")
    result = _in_project(root, "CON.csv", "b.csv", "--has-header", "--yaml")
    assert result.exit_code == 0, _text(result)
    assert (root / "pipelines" / "pipeline" / "pipeline.yaml").is_file()


@pytest.mark.skipif(sys.platform == "win32", reason="CON is a device name on Windows")
def test_an_explicit_invalid_name_is_still_refused(workdir) -> None:
    root = _project(workdir)
    _csv(workdir / "a.csv")
    result = _in_project(root, "CON", "--source", "a.csv", "--has-header", "--yaml")
    assert result.exit_code == 1
    assert "layout.pipeline_name_invalid" in _text(result)
    assert list((root / "pipelines").iterdir()) == []


def test_a_name_with_one_source_keeps_the_name(workdir) -> None:
    root = _project(workdir)
    _csv(workdir / "a.csv")
    result = _in_project(root, "NAME", "--source", "a.csv", "--has-header", "--yaml")
    assert result.exit_code == 0, _text(result)
    assert (root / "pipelines" / "NAME" / "pipeline.yaml").is_file()


# --- scan flags with a preset ------------------------------------------------------------------


@pytest.mark.parametrize(
    "flags",
    [
        ["--detectors", "ner"],
        ["--has-header"],
        ["--no-header"],
        ["--column-names", "a,b"],
        ["--format", "delimited"],
        ["--layout", "l.yaml"],
        ["--rows", "5"],
        ["--ner-model", "m"],
    ],
)
def test_scan_flags_with_a_preset_exit_2(workdir, flags) -> None:
    """A scan flag beside `--preset` is a usage error from the flag table (an explicit
    `--no-header` counts as given)."""
    result = _init("--preset", "minimal", "-o", "p.yaml", *flags)
    assert result.exit_code == 2, _text(result)
    assert "usage.init_preset_scan_flag" in _text(result)
    assert not (workdir / "p.yaml").exists()


def test_a_preset_alone_is_not_refused(workdir) -> None:
    result = _init("--preset", "minimal", "-o", "p.yaml", "--json")
    assert result.exit_code == 0, _text(result)


# --- the raw --layout value ---------------------------------------------------------------------


@pytest.mark.parametrize("extra", [[], ["--json"]])
def test_scan_refuses_a_layout_url_before_any_path_is_built(workdir, extra) -> None:
    """M-C3s3 leaves `--layout` as a `Path`, so the mangled URL reaches the not-found error."""
    (workdir / "w.txt").write_text("001abc\n")
    layout = f"s3://u:{MARKER}@h/l.yaml"
    result = runner.invoke(
        app, ["scan", "w.txt", "--format", "fixed-width", "--layout", layout, *extra]
    )
    assert result.exit_code == 1, _text(result)
    assert "scan.remote_layout" in _text(result)
    assert MARKER not in _text(result)


def test_scan_still_reads_a_local_layout(workdir) -> None:
    _fixed_width(workdir)
    result = runner.invoke(
        app, ["scan", "w.txt", "--format", "fixed-width", "--layout", "w.layout.yaml", "--json"]
    )
    assert result.exit_code == 0, _text(result)


# --- Codex R1 regressions ----------------------------------------------------------------------


def test_an_explicit_format_makes_a_bare_token_an_input_not_a_name(workdir) -> None:
    """M-R1a classifies `ledger` as a pipeline name, so `-o ledger --yes` replaces the CSV."""
    (workdir / "ledger").write_text("id,city\n1,Oslo\n2,Lima\n")
    before = (workdir / "ledger").read_bytes()
    result = _init(
        "ledger", "--format", "delimited", "--has-header", "-o", "ledger", "--yes", "--json"
    )
    assert result.exit_code == 1, _text(result)
    assert "init.output_is_input" in _text(result)
    assert (workdir / "ledger").read_bytes() == before


def test_a_missing_fixed_width_source_is_refused(workdir) -> None:
    (workdir / "layout.yaml").write_text("columns:\n  - {name: a, start: 0, width: 1}\n")
    result = _init("missing.fwf", "--layout", "layout.yaml", "-o", "p.yaml", "--json")
    assert result.exit_code == 1, _text(result)
    assert "does not exist" in _text(result)
    assert not (workdir / "p.yaml").exists()


def test_preset_with_scan_flags_is_refused_before_placement_in_a_project(workdir) -> None:
    """M-R1b runs the flag check after placement, which asks for a pipeline name first."""
    root = _project(workdir)
    result = _in_project(root, "--preset", "minimal", "--detectors", "ner", "--json")
    assert result.exit_code == 2, _text(result)
    assert "usage.init_preset_scan_flag" in _text(result)
    assert "Pipeline name" not in _text(result)
    assert list((root / "pipelines").iterdir()) == []


def test_scaffold_to_stdout_refuses_json_before_the_scan(three) -> None:
    """`-o - --json` is a usage error from the flag table, before anything is read."""
    result = _init("people.csv", "--has-header", "-o", "-", "--json")
    assert result.exit_code == 2, _text(result)
    doc = json.loads(result.stdout)
    assert "--json" in doc["error"] and "version: 2" not in result.stdout


@pytest.mark.parametrize("extra", [[], ["--json"]])
def test_scan_refuses_a_source_url_without_printing_it(workdir, extra) -> None:
    """M-R1d restores Typer's `exists=True`, which prints the mangled URL."""
    result = runner.invoke(app, ["scan", f"s3://u:{MARKER}@host/x.csv", "--has-header", *extra])
    assert result.exit_code == 1, _text(result)
    assert "scan.remote_source" in _text(result)
    assert MARKER not in _text(result)


def test_scan_reports_a_missing_local_source(workdir) -> None:
    result = runner.invoke(app, ["scan", "nope.csv", "--has-header"])
    # The operand is never echoed in a refusal, so the file name is not in the text.
    assert result.exit_code != 0 and "nope.csv" not in _text(result)


# --- Dennis R2 regressions ---------------------------------------------------------------------


def test_any_scan_flag_makes_a_bare_token_an_input(workdir) -> None:
    """M-R2a keeps the old rule, where only `--format` or a suffix says "scan"."""
    (workdir / "ledger").write_text("id,city\n1,Oslo\n2,Lima\n")
    before = (workdir / "ledger").read_bytes()
    result = _init("ledger", "--has-header", "-o", "ledger", "--yes", "--json")
    assert result.exit_code == 1, _text(result)
    assert (workdir / "ledger").read_bytes() == before


def test_a_scan_flag_beside_a_missing_token_makes_no_pipeline(workdir) -> None:
    root = _project(workdir)
    (workdir / "l.yaml").write_text("columns: []\n")
    result = _in_project(root, "EXTRACT", "--layout", "l.yaml", "--json")
    assert result.exit_code == 1, _text(result)
    assert list((root / "pipelines").iterdir()) == []


def test_a_scan_flag_with_nothing_to_scan_is_refused_without_a_prompt(workdir) -> None:
    result = _init("--format", "delimited", "--json")
    assert result.exit_code == 1, _text(result)
    assert "init.scan_flag_without_source" in _text(result)
    assert "Preset" not in _text(result)


def test_scan_will_not_overwrite_its_input_or_layout(workdir) -> None:
    """M-R2b drops the collision check, so `-o` replaces the file with the scan JSON."""
    _fixed_width(workdir)
    (workdir / "p.csv").write_text("a,b\n1,2\n3,4\n")
    for args, victim in (
        (["p.csv", "--has-header", "-o", "p.csv"], "p.csv"),
        (["w.txt", "--format", "fixed-width", "--layout", "w.layout.yaml", "-o", "w.layout.yaml"],
         "w.layout.yaml"),
    ):  # fmt: skip
        before = (workdir / victim).read_bytes()
        result = runner.invoke(app, ["scan", *args])
        assert result.exit_code == 1, _text(result)
        assert "scan.output_is_input" in _text(result)
        assert (workdir / victim).read_bytes() == before


@pytest.mark.parametrize(
    "command", [["scan", "p.csv", "--has-header"], ["init", "p.csv", "--has-header"]]
)
@pytest.mark.parametrize("extra", [[], ["--json"]])
def test_an_output_url_is_refused_and_never_printed(workdir, command, extra) -> None:
    """M-R2c leaves `-o` a Path, so `s3://u:pw@h/p` becomes a local `s3:` folder."""
    (workdir / "p.csv").write_text("a,b\n1,2\n3,4\n")
    result = runner.invoke(app, [*command, "-o", f"s3://u:{MARKER}@h/out.json", *extra])
    assert result.exit_code == 1, _text(result)
    assert MARKER not in _text(result)
    assert not (workdir / "s3:").exists() and not (workdir / "s3").exists()


def test_an_empty_source_is_refused_not_dropped(workdir) -> None:
    """M-R3a treats `--source ""` as absent, so `ledger` becomes a name and is replaced."""
    (workdir / "ledger").write_text("id,city\n1,Oslo\n2,Lima\n")
    before = (workdir / "ledger").read_bytes()
    result = _init("ledger", "--source", "", "--has-header", "-o", "ledger", "--yes", "--json")
    assert result.exit_code == 1, _text(result)
    assert "init.source_empty" in _text(result)
    assert (workdir / "ledger").read_bytes() == before


def test_an_empty_source_with_no_token_is_refused_without_a_prompt(workdir) -> None:
    result = _init("--source=", "--rows", "0", "--yes", "--json")
    assert result.exit_code == 1, _text(result)
    assert "init.source_empty" in _text(result)
    assert "Preset" not in _text(result)
    assert list(workdir.iterdir()) == []
