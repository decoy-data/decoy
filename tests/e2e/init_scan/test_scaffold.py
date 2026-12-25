"""INIT-SCAN-SCAFFOLD C3a: `decoy init SOURCES...` scans once and writes a reviewable scaffold.

Acceptance tests AT-C3a, e, f, h, i, k, l, m, o, p, q, r, s, u, v of the plan. Mutations are
named in each docstring (M-C3x) and were run by hand: each turns the named test red.
"""

from __future__ import annotations

import json
import os
import re
from pathlib import Path
from unittest import mock

import pandas as pd
import pytest
import yaml
from typer.testing import CliRunner

from decoy.__main__ import app
from decoy.cli.io import Phrase
from tests.e2e.conftest import FakeModels

runner = CliRunner()
MARKER = "MARKER-7f3a"


def _init(*args: str, input: str | None = None):
    return runner.invoke(app, ["init", *args], input=input)


@pytest.fixture
def workdir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.chdir(tmp_path)
    return tmp_path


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
def three(workdir: Path, people: Path) -> list[Path]:
    orders = workdir / "orders.csv"
    orders.write_text(
        "order_id,customer_id,amount\n" + "\n".join(f"{i},{i % 7},{i}.5" for i in range(50)) + "\n"
    )
    customers = workdir / "customers.parquet"
    pd.DataFrame(
        {"id": range(30), "full_name": [f"n{i}" for i in range(30)], "phone": ["555"] * 30}
    ).to_parquet(customers)
    return [people, orders, customers]


def _no_scan(monkeypatch: pytest.MonkeyPatch) -> mock.Mock:
    spy = mock.Mock(side_effect=AssertionError("scan_descriptors must not run"))
    monkeypatch.setattr("decoy.cli.project._scan_scaffold.scan_descriptors", spy)
    return spy


# --- AT-C3a ------------------------------------------------------------------------------------


def test_three_sources_make_one_pipeline_and_write_only_the_scaffold(three, workdir) -> None:
    """M-C3a keeps the table name `data`; M-C3a2 saves a scan core beside the scaffold."""
    before = {p.name for p in workdir.iterdir()}
    result = _init("people.csv", "orders.csv", "customers.parquet", "--has-header", "-o", "p.yaml")

    assert result.exit_code == 0, result.output
    assert {p.name for p in workdir.iterdir()} == before | {"p.yaml"}
    doc = yaml.safe_load((workdir / "p.yaml").read_text())
    assert [t["name"] for t in doc["tables"]] == ["people", "orders", "customers"]
    assert [c["name"] for c in doc["tables"][0]["columns"]] == ["id", "email", "dob", "notes"]
    body = (workdir / "p.yaml").read_text()
    assert "REVIEW:" not in body
    assert len(re.findall(r"^\s+- name: .*  # \S", body, flags=re.MULTILINE)) >= 10
    assert runner.invoke(app, ["validate", "config", "p.yaml", "--quiet"]).exit_code == 0


# --- AT-C3e ------------------------------------------------------------------------------------


def test_iso_dates_use_the_engine_rule_with_no_fixed_day_range(workdir) -> None:
    """M-C3e keeps the old CLI date rule (min_days/max_days)."""
    (workdir / "d.csv").write_text("dob\n" + "\n".join(f"1990-01-{i:02d}" for i in range(1, 29)))
    mixed = ["1990-01-02", "02/03/1991", "March 4 1992", "1993.05.06"] * 7
    (workdir / "m.csv").write_text("seen\n" + "\n".join(mixed))
    result = _init("d.csv", "m.csv", "--has-header", "-o", "-", "--yaml")

    assert result.exit_code == 0, result.output
    doc = yaml.safe_load(result.stdout)
    iso = doc["tables"][0]["columns"][0]
    assert iso["strategy"] == "date_shift"
    assert iso["provider_config"]["date_format"] == "%Y-%m-%d"
    assert not {"min_days", "max_days"} & set(iso["provider_config"])
    assert doc["tables"][1]["columns"][0]["strategy"] == "redact"


# --- AT-C3f ------------------------------------------------------------------------------------


def test_existing_output_is_refused_without_a_prompt_or_a_scan(
    people, workdir, monkeypatch
) -> None:
    """M-C3f calls `_confirm_overwrite` on this path, or drops the early check."""
    out = workdir / "p.yaml"
    out.write_text("keep me")
    spy = _no_scan(monkeypatch)

    result = _init("people.csv", "--has-header", "-o", "p.yaml", input="")

    assert result.exit_code == 1
    assert "init.output_exists" in result.stderr and "--yes" in result.stderr
    assert out.read_text() == "keep me"
    spy.assert_not_called()
    assert "Overwrite?" not in result.output


# --- AT-C3g ------------------------------------------------------------------------------------


def test_a_failed_write_leaves_no_partial_output_and_no_temp_file(people, workdir) -> None:
    """M-C3g writes with `Path.write_text` (the old bytes are lost on a failure)."""
    out = workdir / "p.yaml"
    out.write_text("old bytes")
    before = {p.name for p in workdir.iterdir()}
    with mock.patch("os.replace", side_effect=OSError("boom")):
        result = _init("people.csv", "--has-header", "-o", "p.yaml", "--yes")

    assert result.exit_code == 3, result.output
    assert out.read_text() == "old bytes"
    assert {p.name for p in workdir.iterdir()} == before


# --- AT-C3h ------------------------------------------------------------------------------------


def test_marker_never_reaches_any_output(workdir) -> None:
    """M-C3h relays the exception text."""
    (workdir / "m.csv").write_text("a,b\n" + f"{MARKER},{MARKER}\n" * 50)
    result = _init("m.csv", "--has-header", "-o", "-")
    assert result.exit_code == 0, result.output
    assert MARKER not in result.stdout + result.stderr
    as_json = _init("m.csv", "--has-header", "-o", "p.yaml", "--json", "-v")
    assert as_json.exit_code == 0, as_json.output
    assert MARKER not in as_json.stdout + as_json.stderr + (workdir / "p.yaml").read_text()


@pytest.mark.parametrize("stage", ["scan", "starter"])
@pytest.mark.parametrize("flags", [[], ["-v"], ["-v", "--json"]])
def test_an_engine_failure_is_value_free_exit_3(people, workdir, stage, flags) -> None:
    reached: list[str] = []

    def boom(*_a, **_k):
        reached.append(stage)
        try:
            raise ValueError(f"cell {MARKER}")
        except ValueError as inner:
            raise RuntimeError(f"wrapped {MARKER}") from inner

    target = {
        "scan": "decoy.cli.project._scan_scaffold.scan_descriptors",
        "starter": "decoy_engine.profiling.starter_config",
    }[stage]
    with mock.patch(target, side_effect=boom):
        result = _init("people.csv", "--has-header", "-o", "p.yaml", *flags)

    assert reached == [stage]
    assert result.exit_code == 3, result.output
    text = result.stdout + result.stderr
    assert MARKER not in text and "Traceback" not in text
    assert "RuntimeError" in text
    assert result.exception is None or isinstance(result.exception, SystemExit)
    assert not (workdir / "p.yaml").exists()


def test_hostile_names_round_trip(workdir) -> None:
    (workdir / "h.csv").write_text('"a: b # c",-x,"""q"""\n1,2,3\n4,5,6\n')
    result = _init("h.csv", "--has-header", "-o", "h.yaml")
    assert result.exit_code == 0, result.output
    from decoy_engine import parse_pipeline_config

    doc = yaml.safe_load((workdir / "h.yaml").read_text())
    parse_pipeline_config(doc)
    assert [c["name"] for c in doc["tables"][0]["columns"]] == ["a: b # c", "-x", '"q"']


# --- AT-C3i, AT-C3u, AT-C3v --------------------------------------------------------------------


def test_detectors_run_through_the_real_preflight(people, workdir, fake_models: FakeModels) -> None:
    """M-C3i writes `pre_scan.detectors` into the scaffold; M-C3i2 skips the init preflight."""
    result = _init("people.csv", "--has-header", "--detectors", "ner,classifier", "-o", "p.yaml")

    assert result.exit_code == 0, result.output
    assert fake_models.loads and set(fake_models.loads[0][0]) >= {"ner", "classifier"}
    body = (workdir / "p.yaml").read_text()
    assert "classifier lgbm-v1 0.1.0" in body and "ner en_core_web_sm 3.8.0" in body
    assert "Detectors that ran: regex; classifier lgbm-v1 0.1.0; ner en_core_web_sm 3.8.0" in body
    assert "pre_scan" not in yaml.safe_load(body)


def test_a_model_that_cannot_run_refuses_as_init(people, monkeypatch) -> None:
    """M-C3u keeps `"scan"` fixed in `preflight`."""
    monkeypatch.setenv("DECOY_ML_DISABLED", "1")
    spy = _no_scan(monkeypatch)

    result = _init(
        "people.csv", "--has-header", "--detectors", "classifier", "-o", "p.yaml", "--json"
    )

    assert result.exit_code == 1, result.output
    payload = json.loads(result.stdout)
    assert payload["command"] == "init" and payload["code"] == "provider.classifier_unavailable"
    spy.assert_not_called()


def test_model_evidence_is_one_json_note(people, workdir, fake_models: FakeModels) -> None:
    """M-C3v joins the evidence parts with a newline; a model id in a note fails the last line."""
    result = _init(
        "people.csv", "--has-header", "--detectors", "ner,classifier", "-o", "p.yaml", "--json"
    )
    assert result.exit_code == 0, result.output
    both = [
        n
        for n in json.loads(result.stdout)["notes"]
        if "classifier lgbm-v1" in n["note"] and "ner en_core_web_sm" in n["note"]
    ]
    assert len(both) == 1 and "\n" not in both[0]["note"]
    for line in (workdir / "p.yaml").read_text().splitlines():
        if not line.startswith("# Detectors that ran:"):
            assert "lgbm-v1" not in line and "en_core_web_sm" not in line, line


# --- AT-C3k, AT-C3l ----------------------------------------------------------------------------


def test_a_header_flag_is_required_and_nothing_is_read_without_it(workdir, monkeypatch) -> None:
    """M-C3k defaults to a header row when no flag is given."""
    (workdir / "names.csv").write_text("Alice Smith,London\nBob Jones,Paris\n" * 5)
    spy = _no_scan(monkeypatch)

    result = _init("names.csv", "-o", "p.yaml")

    assert result.exit_code == 1
    assert "--has-header" in result.stderr and "--no-header" in result.stderr
    assert "Alice" not in result.output
    spy.assert_not_called()
    assert not (workdir / "p.yaml").exists()


def test_a_headerless_file_with_the_wrong_flag_is_refused(workdir) -> None:
    """M-C3l maps the engine refusal to the generic starter error."""
    rows = [f"user{i}@example.invalid,{100 + i}-22-3333,19{70 + i % 30}-01-02" for i in range(40)]
    (workdir / "raw.csv").write_text("\n".join(rows) + "\n")

    for extra in (["-o", "p.yaml"], ["-o", "p.yaml", "--json"], ["-o", "-"]):
        result = _init("raw.csv", "--has-header", *extra)
        assert result.exit_code == 1, result.output
        assert "init.header_suspect" in result.output
        assert "--no-header" in result.output
        assert "user0@example" not in result.output and "100-22" not in result.output
    assert not (workdir / "p.yaml").exists()
    assert not (workdir / "pipelines").exists()

    ok = _init("raw.csv", "--no-header", "--column-names", "email,ssn,dob", "-o", "ok.yaml")
    assert ok.exit_code == 0, ok.output
    cols = yaml.safe_load((workdir / "ok.yaml").read_text())["tables"][0]["columns"]
    assert [c["name"] for c in cols] == ["email", "ssn", "dob"]


# --- AT-C3m, AT-C3p ----------------------------------------------------------------------------


def test_paths_are_relative_to_the_scaffold_and_targets_stay_bare(people, workdir) -> None:
    """M-C3m skips the `source_text` rewrite; M-C3m2 passes the resolved descriptor path."""
    (workdir / "sub").mkdir()
    result = _init("people.csv", "--has-header", "-o", "sub/p.yaml")
    assert result.exit_code == 0, result.output
    doc = yaml.safe_load((workdir / "sub" / "p.yaml").read_text())
    assert doc["sources"]["people"]["path"] == "../people.csv"
    assert doc["targets"]["people"]["path"] == "people.masked.csv"

    stdout = _init("people.csv", "--has-header", "-o", "-", "--yaml")
    assert yaml.safe_load(stdout.stdout)["sources"]["people"]["path"] == "people.csv"


def test_target_format_follows_the_source(workdir) -> None:
    """M-C3p gives a TSV source a target in its own format."""
    (workdir / "t.tsv").write_text("a\tb\n1\t2\n3\t4\n")
    pd.DataFrame({"x": [1, 2, 3]}).to_parquet(workdir / "q.parquet")
    result = _init("t.tsv", "q.parquet", "--has-header", "-o", "-", "--yaml")
    assert result.exit_code == 0, result.output
    targets = yaml.safe_load(result.stdout)["targets"]
    assert targets["t"]["path"] == "t.masked.csv"
    assert targets["q"]["path"] == "q.masked.parquet"


# --- AT-C3o ------------------------------------------------------------------------------------


def test_an_output_created_during_the_scan_is_not_replaced(people, workdir) -> None:
    """M-C3o writes with REPLACE when `--yes` is absent."""
    from decoy.cli.scanning import scan_descriptors as real

    def late(*a, **k):
        (workdir / "p.yaml").write_text("someone else")
        return real(*a, **k)

    with mock.patch("decoy.cli.project._scan_scaffold.scan_descriptors", late):
        result = _init("people.csv", "--has-header", "-o", "p.yaml")

    assert result.exit_code == 1
    assert "init.output_exists" in result.stderr
    assert (workdir / "p.yaml").read_text() == "someone else"


# --- AT-C3q ------------------------------------------------------------------------------------


def test_a_control_character_in_a_name_is_refused(workdir) -> None:
    """M-C3q writes a name into a comment without the helper."""
    (workdir / "n.csv").write_text('"a\nb",c\n1,2\n3,4\n')
    result = _init("n.csv", "--has-header", "-o", "p.yaml")
    assert result.exit_code == 1
    assert "init.unsafe_name" in result.output
    assert not (workdir / "p.yaml").exists()
    assert "a\nb" not in result.output and "a\\nb" not in result.output


# --- AT-C3r ------------------------------------------------------------------------------------


@pytest.mark.skipif(os.name != "posix", reason="links")
@pytest.mark.parametrize("yes", [[], ["--yes"]])
def test_an_output_that_is_an_input_is_refused(people, workdir, yes, monkeypatch) -> None:
    """M-C3r drops the scaffold kind from `_SIDE_KINDS`; M-C3r2 sets `replaces_final=True`."""
    (workdir / "b.csv").write_text("id,v\n1,2\n3,4\n")
    (workdir / "L").symlink_to("b.csv")
    (workdir / "d").symlink_to(workdir)
    os.link(workdir / "b.csv", workdir / "H")
    (workdir / "lay.yaml").write_text("columns: []\n")
    seen = []
    from decoy.cli.io import resolved_output_collisions as real

    def spy(outputs, protected=(), library=None):
        seen.append((outputs, protected))
        return real(outputs, protected, library)

    monkeypatch.setattr("decoy.cli.project._init_writes.resolved_output_collisions", spy)
    original = (workdir / "b.csv").read_bytes()
    for target in ("b.csv", "L", "d/b.csv", "H"):
        result = _init("b.csv", "--has-header", "-o", target, *yes)
        assert result.exit_code == 1, (target, result.output)
        assert "init.output_is_input" in result.stderr
        assert (workdir / "b.csv").read_bytes() == original
    layout = _init(
        "people.csv", "--format", "fixed-width", "--layout", "lay.yaml", "-o", "lay.yaml", *yes
    )
    assert layout.exit_code == 1 and "init.output_is_input" in layout.stderr
    first_outputs, protected = seen[0]
    assert [(o.label, o.kind.value, o.replaces_final) for o in first_outputs] == [
        (Phrase.SCAFFOLD_OUT, "scaffold", False)
    ]
    assert protected

    other = workdir / "other.yaml"
    other.write_text("old")
    assert _init("b.csv", "--has-header", "-o", "other.yaml", "--yes").exit_code == 0
    assert other.read_text() != "old"


# --- AT-C3s ------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "args",
    [
        ["s3://u:MARKERPW@bucket/k.csv", "--has-header"],
        ["--source", "https://u:MARKERPW@h/x.csv"],
        ["people.csv", "s3://u:MARKERPW@bucket/k.csv", "--has-header"],
    ],
)
def test_a_url_source_is_refused_before_placement(people, args, monkeypatch) -> None:
    """M-C3s checks after placement; M-C3s2 uses a local copy of the URL regex."""
    place = mock.Mock(side_effect=AssertionError("placement must not run"))
    monkeypatch.setattr("decoy.cli.init.resolve_destination", place)
    monkeypatch.setattr("decoy.cli.project._scan_scaffold.resolve_sources", place)
    raw: list[str] = []
    from decoy.cli.io import is_uri as real

    def spy(value: str) -> bool:
        raw.append(value)
        return real(value)

    monkeypatch.setattr("decoy.cli.project._scan_scaffold.is_uri", spy)

    for extra in ([], ["--json"]):
        result = _init(*args, "-o", "p.yaml", *extra)
        assert result.exit_code == 1, result.output
        assert "init.remote_source" in result.output
        assert "MARKERPW" not in result.output
    place.assert_not_called()
    assert any("MARKERPW" in r for r in raw)


def test_the_url_predicate_reads_offset_zero_only() -> None:
    from decoy.cli.io import is_uri

    assert is_uri("s3://b/k") and is_uri("https://h/x")
    assert not is_uri("dir/s3://part") and not is_uri("people.csv")


# --- regressions ---------------------------------------------------------------------------------


def _all_text(result) -> str:
    return result.output + result.stderr


def test_a_preset_cannot_overwrite_a_source(people, workdir) -> None:
    """Every init branch that writes runs the output-is-input refusal, with or without --yes."""
    other = workdir / "b.csv"
    other.write_text("id,v\n1,2\n")
    before = other.read_bytes(), people.read_bytes()
    for extra in ([], ["--yes"], ["--yes", "--json"]):
        result = _init("people.csv", "b.csv", "--preset", "minimal", "-o", "b.csv", *extra)
        assert result.exit_code == 1, result.output
        assert "init.output_is_input" in _all_text(result)
        assert (other.read_bytes(), people.read_bytes()) == before


@pytest.mark.parametrize("extra", [[], ["--json"]])
def test_a_layout_url_credential_never_prints(people, extra) -> None:
    result = _init(
        "people.csv",
        "--format",
        "fixed-width",
        "--layout",
        f"https://user:{MARKER}@host/layout.yaml",
        "-o",
        "out.yaml",
        *extra,
    )
    assert result.exit_code == 1
    assert "init.remote_source" in _all_text(result)
    assert MARKER not in _all_text(result)


@pytest.mark.parametrize("extra", [[], ["--json"]])
@pytest.mark.parametrize("flag", [True, False])
def test_a_scheme_relative_source_never_prints(people, extra, flag) -> None:
    ref = f"//user:{MARKER}@host/x.csv"
    args = ["--source", ref] if flag else [ref]
    result = _init(*args, "--has-header", "-o", "p.yaml", *extra)
    assert result.exit_code == 1
    assert "init.remote_source" in _all_text(result)
    assert MARKER not in _all_text(result)


def test_a_symlinked_output_is_refused_and_the_target_is_untouched(people, workdir) -> None:
    (workdir / "configs").mkdir()
    real = workdir / "configs" / "pipeline.yaml"
    real.write_text("old")
    (workdir / "current.yaml").symlink_to("configs/pipeline.yaml")
    before = people.read_bytes()
    for extra in ([], ["--json"]):
        result = _init("people.csv", "--has-header", "--yes", "-o", "current.yaml", *extra)
        assert result.exit_code == 1, result.output
        assert "init.output_symlink" in _all_text(result)
        assert real.read_text() == "old" and people.read_bytes() == before
        assert (workdir / "current.yaml").is_symlink()
