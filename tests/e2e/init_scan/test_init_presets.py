"""INIT-SCAN-SCAFFOLD C5b (the rest of DECOY-LANG S6): presets and templates write `.decoy`.

Acceptance test AT-C5e of the plan, the S6 preset cells: `init --preset` and `show template`
give the `.decoy` body, `--yaml` gives the YAML body, the `-o` name picks the kind, and a preset
with adjusted paths compiles from the adjusted mapping. Mutations are named in each docstring
(M-S6x) and were run by hand: each turns the named test red.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest
import yaml
from typer.testing import CliRunner

from decoy import _mask_secret_guidance
from decoy.__main__ import app
from decoy._config_file import load_pipeline
from decoy.cli.exit_codes import EXIT_USAGE
from decoy.templates import get_template, template_names

runner = CliRunner()
KEYED = ("gdpr", "hipaa", "pci")
UNKEYED = ("minimal", "generate", "generate-banking")
PATHED = ("minimal", "hipaa", "pci", "gdpr")


def _init(*args: str, input: str | None = None):
    return runner.invoke(app, ["init", *args], input=input)


def _show(*args: str):
    return runner.invoke(app, ["show", "template", *args])


def _template(name: str):
    template = get_template(name)
    assert template is not None
    return template


def _config(path: Path) -> dict:
    return load_pipeline(path).config


@pytest.fixture
def workdir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.chdir(tmp_path)
    return tmp_path


@pytest.fixture
def project(workdir: Path) -> Path:
    result = runner.invoke(app, ["project", "new", "."])
    assert result.exit_code == 0, result.output
    return workdir


@pytest.fixture
def data(workdir: Path) -> Path:
    path = workdir / "data.csv"
    path.write_text("first_name,ssn\nAda,000-00-0000\n", encoding="utf-8")
    return path


# --- show template -----------------------------------------------------------------------------


@pytest.mark.parametrize("name", template_names())
def test_show_template_prints_the_decoy_body(name: str) -> None:
    """M-S6a: `show template` prints the YAML body again."""
    result = _show(name)
    assert result.exit_code == 0, result.output
    assert result.stdout == _template(name).decoy_body


@pytest.mark.parametrize("name", template_names())
def test_show_template_yaml_prints_the_yaml_body(name: str) -> None:
    """M-S6b: `--yaml` is ignored."""
    result = _show(name, "--yaml")
    assert result.exit_code == 0, result.output
    assert result.stdout == _template(name).body


def test_show_template_json_follows_the_same_choice() -> None:
    plain = json.loads(_show("hipaa", "--json").stdout)
    as_yaml = json.loads(_show("hipaa", "--json", "--yaml").stdout)
    assert plain["body"] == _template("hipaa").decoy_body
    assert as_yaml["body"] == _template("hipaa").body


@pytest.mark.parametrize("kind", ["strategy", "provider", "schema"])
def test_yaml_is_a_usage_error_outside_show_template(kind: str) -> None:
    name = {"strategy": ["fpe"], "provider": ["person_name"], "schema": []}[kind]
    result = runner.invoke(app, ["show", kind, *name, "--yaml"])
    assert result.exit_code == EXIT_USAGE
    assert "show template" in result.output + result.stderr


# --- the bodies ---------------------------------------------------------------------------------


@pytest.mark.parametrize("name", template_names())
def test_the_decoy_body_compiles_to_the_yaml_config_the_loader_reads(
    name: str, workdir: Path
) -> None:
    path = workdir / "t.decoy"
    path.write_text(_template(name).decoy_body, encoding="utf-8")
    assert _config(path) == yaml.safe_load(_template(name).body)


@pytest.mark.parametrize("name", KEYED)
def test_a_keyed_decoy_body_carries_the_guidance_and_an_unkeyed_one_does_not(name: str) -> None:
    assert _template(name).decoy_body.startswith(_mask_secret_guidance.DECOY_COMMENT)
    for other in UNKEYED:
        assert "Keyed:" not in _template(other).decoy_body


# --- init --preset: the output kind -------------------------------------------------------------


def test_a_preset_in_a_project_writes_a_decoy_member(project: Path) -> None:
    """M-S6c: the preset member is written as YAML again."""
    result = _init("orders", "--preset", "hipaa", "--quiet")
    assert result.exit_code == 0, result.output
    member = project / "pipelines" / "orders"
    assert [p.name for p in member.iterdir()] == ["pipeline.decoy"]
    assert (member / "pipeline.decoy").read_text(encoding="utf-8") == _template("hipaa").decoy_body


def test_the_yaml_flag_writes_the_yaml_member_byte_for_byte(project: Path) -> None:
    result = _init("orders", "--preset", "minimal", "--yaml", "--quiet")
    assert result.exit_code == 0, result.output
    member = project / "pipelines" / "orders"
    assert [p.name for p in member.iterdir()] == ["pipeline.yaml"]
    assert (member / "pipeline.yaml").read_text(encoding="utf-8") == _template("minimal").body


@pytest.mark.parametrize(
    ("output", "kind"),
    [("p.decoy", "decoy"), ("p.yaml", "yaml"), ("p.yml", "yaml"), ("P.YAML", "yaml")],
)
def test_the_output_name_picks_the_kind_of_a_preset(workdir: Path, output: str, kind: str) -> None:
    """M-S6d: the kind ignores the `-o` name."""
    result = _init("--preset", "pci", "-o", output, "--quiet")
    assert result.exit_code == 0, result.output
    template = _template("pci")
    assert (workdir / output).read_text(encoding="utf-8") == (
        template.decoy_body if kind == "decoy" else template.body
    )


@pytest.mark.parametrize("flags", [[], ["--json"]])
def test_another_suffix_exits_1_and_writes_nothing(workdir: Path, flags: list[str]) -> None:
    result = _init("--preset", "minimal", "-o", "p.txt", *flags)
    assert result.exit_code == 1
    assert "init.output_kind" in result.output + result.stderr
    assert list(workdir.iterdir()) == []


def test_yaml_with_a_decoy_name_exits_1_and_writes_nothing(workdir: Path) -> None:
    result = _init("--preset", "minimal", "--yaml", "-o", "p.decoy")
    assert result.exit_code == 1
    assert "init.output_kind_conflict" in result.output + result.stderr
    assert list(workdir.iterdir()) == []


def test_stdout_is_decoy_unless_yaml(workdir: Path) -> None:
    decoy = _init("--preset", "pci", "-o", "-")
    as_yaml = _init("--preset", "pci", "-o", "-", "--yaml")
    assert decoy.exit_code == as_yaml.exit_code == 0
    assert decoy.stdout == _template("pci").decoy_body
    assert as_yaml.stdout == _template("pci").body
    assert list(workdir.iterdir()) == []


def test_the_wizard_writes_the_kind_of_its_member(project: Path) -> None:
    result = _init("orders", input="gdpr\n\n\n")
    assert result.exit_code == 0, result.output
    path = project / "pipelines" / "orders" / "pipeline.decoy"
    assert _config(path) == yaml.safe_load(_template("gdpr").body)


def test_accepting_the_default_paths_keeps_the_bundled_text(workdir: Path) -> None:
    """The paths did not change, so the bundled body is written, not a recompiled one."""
    out = workdir / "p.decoy"
    result = _init("--preset", "hipaa", "-o", str(out), input="\n\n")
    assert result.exit_code == 0, result.output
    assert out.read_text(encoding="utf-8") == _template("hipaa").decoy_body


# --- init --preset: adjusted paths --------------------------------------------------------------


@pytest.mark.parametrize("preset", PATHED)
def test_adjusted_paths_compile_from_the_adjusted_mapping(
    workdir: Path, data: Path, preset: str
) -> None:
    """M-S6e: the `.decoy` text keeps the bundled paths, or the YAML and `.decoy` configs differ."""
    as_yaml = workdir / "p.yaml"
    as_decoy = workdir / "p.decoy"
    for out in (as_yaml, as_decoy):
        result = _init("--preset", preset, "--source", str(data), "-o", str(out), "--quiet")
        assert result.exit_code == 0, result.output
    adjusted = yaml.safe_load(as_yaml.read_text(encoding="utf-8"))
    assert _config(as_decoy) == adjusted
    assert adjusted != yaml.safe_load(_template(preset).body)
    # The bundled `.decoy` text is not kept: it holds the bundled paths.
    assert as_decoy.read_text(encoding="utf-8") != _template(preset).decoy_body


@pytest.mark.parametrize("preset", PATHED)
def test_an_adjusted_decoy_keeps_the_keyed_guidance_exactly_when_keyed(
    workdir: Path, data: Path, preset: str
) -> None:
    out = workdir / "p.decoy"
    result = _init("--preset", preset, "--source", str(data), "-o", str(out), "--quiet")
    assert result.exit_code == 0, result.output
    text = out.read_text(encoding="utf-8")
    assert (_mask_secret_guidance.DECOY_COMMENT in text) == (preset in KEYED)
    assert text.count("Keyed:") == (1 if preset in KEYED else 0)


def test_typed_paths_reach_a_decoy_pipeline_exactly(workdir: Path) -> None:
    typed_in = "in #1/o'brien: x.csv"
    typed_out = "out dir/masked.csv"
    out = workdir / "p.decoy"
    result = _init("--preset", "minimal", "-o", str(out), input=f"{typed_in}\n{typed_out}\n")
    assert result.exit_code == 0, result.output
    config = _config(out)
    assert [s["path"] for s in config["sources"].values()] == [typed_in]
    assert [t["path"] for t in config["targets"].values()] == [typed_out]


# --- init --preset: the hint, the record, the input guard ---------------------------------------


@pytest.mark.parametrize("kind_flags", [[], ["--yaml"]])
@pytest.mark.parametrize(("preset", "hinted"), [("hipaa", True), ("minimal", False)])
def test_the_keyed_hint_follows_the_config_not_the_kind(
    preset: str, hinted: bool, kind_flags: list[str]
) -> None:
    result = _init("--preset", preset, "-o", "-", *kind_flags)
    assert result.exit_code == 0, result.output
    assert (_mask_secret_guidance.INIT_HINT in result.stderr) == hinted
    assert _mask_secret_guidance.INIT_HINT not in result.stdout


def test_the_wizard_says_the_keyed_hint_for_a_decoy_preset(workdir: Path) -> None:
    result = _init("--preset", "hipaa", "-o", str(workdir / "p.decoy"), input="\n\n")
    assert result.exit_code == 0, result.output
    assert _mask_secret_guidance.INIT_HINT in result.output


@pytest.mark.parametrize("preset", ["minimal", "hipaa", "generate"])
def test_the_json_record_has_the_same_counts_for_both_kinds(workdir: Path, preset: str) -> None:
    records = []
    for name in ("p.decoy", "p.yaml"):
        result = _init("--preset", preset, "-o", name, "--json")
        assert result.exit_code == 0, result.output
        records.append(json.loads(result.stdout))
    assert records[0]["preset"] == records[1]["preset"] == preset
    assert records[0]["rule_count"] == records[1]["rule_count"] > 0


def test_a_preset_source_is_still_protected_from_the_output(workdir: Path, data: Path) -> None:
    """A `.decoy` preset output must not overwrite the data file it names as its source."""
    result = _init("--preset", "minimal", "--source", str(data), "-o", "data.csv", "--yes")
    assert result.exit_code == 1
    assert data.read_text(encoding="utf-8").startswith("first_name,ssn")


# --- init FILE --preset generate ----------------------------------------------------------------


def test_generate_with_a_file_has_no_decoy_form(workdir: Path, data: Path) -> None:
    """The snapshot pair is YAML only: a `.decoy` name is refused before any read or write."""
    result = _init(str(data), "--preset", "generate", "-o", "p.decoy")
    assert result.exit_code == 1
    assert "writes YAML" in result.output + result.stderr
    assert sorted(p.name for p in workdir.iterdir()) == ["data.csv"]


def test_generate_with_a_file_in_a_project_stays_a_yaml_member(project: Path) -> None:
    numbers = project / "numbers.csv"
    numbers.write_text("id,amount\n" + "\n".join(f"{i},{i * 3}" for i in range(50)) + "\n")
    result = _init("people", "--source", str(numbers), "--preset", "generate", "--yes")
    assert result.exit_code == 0, result.output
    names = sorted(p.name for p in (project / "pipelines" / "people").iterdir())
    assert "pipeline.yaml" in names
    assert "pipeline.decoy" not in names


# --- text that tells a user to pipe a template into a YAML file ---------------------------------


def test_no_shipped_recipe_pipes_the_decoy_body_into_a_yaml_file() -> None:
    """M-S6f: drop `--yaml` from the `explain yaml` recipe. The default body is `.decoy`."""
    import re

    root = Path(__file__).resolve().parents[3] / "src" / "decoy"
    bad = re.compile(r"show template \S+ > \S*\.ya?ml")
    found = [
        str(path.relative_to(root))
        for path in root.rglob("*.py")
        if bad.search(path.read_text(encoding="utf-8"))
    ]
    assert found == []
