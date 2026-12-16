"""INIT-SCAN-SCAFFOLD C5b (the rest of DECOY-LANG S6): presets and templates write `.decoy`.

Acceptance test AT-C5e of the plan, the S6 preset cells: `init --preset` and `show template`
give the `.decoy` body, `--yaml` gives the YAML body, the `-o` name picks the kind, and a preset
with adjusted paths compiles from the adjusted mapping. Each M-S6x in a docstring names the
change that must turn that test red.
"""

from __future__ import annotations

import json
import shlex
from pathlib import Path

import pandas as pd
import pytest
import yaml
from typer.testing import CliRunner

from decoy import _mask_secret_guidance
from decoy.__main__ import app
from decoy._config_file import load_pipeline
from decoy.cli.exit_codes import EXIT_USAGE
from decoy.cli.io import PipelineToken, resolve_token, token_kind
from decoy.templates import get_template, template_names
from tests.keyed_secret import TEST_MASK_SECRET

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


def _outside_run_line(text: str) -> str:
    """The text with its printed `decoy run` line dropped: the one line a file name changes."""
    return "".join(
        ln for ln in text.splitlines(keepends=True) if not ln.startswith("#   decoy run ")
    )


def _printed_run_argv(text: str) -> list[str]:
    """The one `decoy run` line of a keyed header, as argv without the leading `decoy`."""
    lines = [ln[1:].strip() for ln in text.splitlines() if ln.startswith("#   decoy run ")]
    assert len(lines) == 1, text
    argv = shlex.split(lines[0])
    assert argv[0] == "decoy", lines
    return argv[1:]


_CARDS = ["4111111111111111", "5500005555555559", "340000000000009"] * 4


def _transactions(folder: Path) -> None:
    """A synthetic input with the PCI columns and valid test card numbers."""
    n = len(_CARDS)
    pd.DataFrame(
        {
            "cardholder_name": [f"Person {i}" for i in range(n)],
            "card_number": _CARDS,
            "card_expiry": ["12/30"] * n,
            "cvv": ["123"] * n,
            "billing_zip": ["55401"] * n,
            "email": [f"p{i}@example.com" for i in range(n)],
            "transaction_id": [f"t{i}" for i in range(n)],
            "transaction_date": ["2026-01-15"] * n,
        }
    ).to_csv(folder / "transactions.csv", index=False)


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
    assert "usage.show_yaml_template" in result.output + result.stderr


# --- the bodies ---------------------------------------------------------------------------------


@pytest.mark.parametrize("name", template_names())
def test_the_decoy_body_compiles_to_the_yaml_config_the_loader_reads(
    name: str, workdir: Path
) -> None:
    path = workdir / "t.decoy"
    path.write_text(_template(name).decoy_body, encoding="utf-8")
    assert _config(path) == yaml.safe_load(_template(name).body)


def test_minimal_declares_its_secret_and_does_not_offer_the_flag_too() -> None:
    """`minimal` is keyed (faker) but sets the reference itself: the CLI refuses a flag as well."""
    template = _template("minimal")
    assert template.decoy_body.startswith(_mask_secret_guidance.DECOY_COMMENT_DECLARED)
    assert "mask_secret_ref" in template.body
    assert "--mask-secret" not in template.decoy_body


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
    text = (member / "pipeline.decoy").read_text(encoding="utf-8")
    assert _outside_run_line(text) == _outside_run_line(_template("hipaa").decoy_body)
    assert _printed_run_argv(text)[1] == "orders"  # the name `decoy run` takes in a project


def _run_printed(text: str, monkeypatch: pytest.MonkeyPatch) -> None:
    """Execute the header's run line unchanged from the current folder, as a user would."""
    monkeypatch.setenv("DECOY_MASK_SECRET", TEST_MASK_SECRET)
    ran = runner.invoke(app, _printed_run_argv(text))
    assert ran.exit_code == 0, ran.output


def _masked_outputs(root: Path) -> list[Path]:
    return [p for p in root.rglob("*.csv") if p.name != "transactions.csv"]


def _assert_masked(outputs: list[Path]) -> None:
    assert len(outputs) == 1, outputs
    masked = pd.read_csv(outputs[0], dtype=str)
    assert len(masked) == len(_CARDS)
    assert not set(masked["card_number"]) & set(_CARDS)


def test_the_run_line_reaches_the_member_of_an_explicitly_selected_project(
    workdir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """M-B8c: print the short name though `run` would pick the current folder's project."""
    here, there = workdir / "a", workdir / "b"
    for folder in (here, there):
        assert runner.invoke(app, ["project", "new", str(folder)]).exit_code == 0
    _transactions(workdir)
    monkeypatch.chdir(here)
    result = runner.invoke(
        app,
        [
            *("--project", str(there), "init", "orders", "--preset", "pci", "--quiet"),
            *("--source", str(workdir / "transactions.csv")),
        ],
    )
    assert result.exit_code == 0, result.output
    written = there / "pipelines" / "orders" / "pipeline.decoy"
    text = written.read_text(encoding="utf-8")
    assert _printed_run_argv(text)[1] == str(written)  # not `orders`: `run` would read project a
    _run_printed(text, monkeypatch)
    _assert_masked(_masked_outputs(there))
    assert _masked_outputs(here) == []


def test_the_run_line_reaches_a_member_whose_name_ends_in_a_pipeline_suffix(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """M-B8c: print `orders.yaml`, which `run` reads as a file path, not a member name."""
    _transactions(project)
    result = _init(
        "orders.yaml", "--preset", "pci", "--quiet", "--source", str(project / "transactions.csv")
    )
    assert result.exit_code == 0, result.output
    members = [p for p in (project / "pipelines").rglob("pipeline.*")]
    assert len(members) == 1, members
    text = members[0].read_text(encoding="utf-8")
    assert _printed_run_argv(text)[1] == str(members[0])
    _run_printed(text, monkeypatch)
    _assert_masked(_masked_outputs(project))


def _assert_printed_token_resolves_to(written: Path, text: str) -> None:
    """The printed token, read by the resolver `run` uses, reaches exactly the written file."""
    token = _printed_run_argv(text)[1]
    ref = resolve_token(PipelineToken(token, token_kind(token)))  # the file exists: no `planned`
    assert ref.yaml.resolve() == written.resolve()


def _projects(workdir: Path, *names: str) -> list[Path]:
    folders = [workdir / n for n in names]
    for folder in folders:
        assert runner.invoke(app, ["project", "new", str(folder)]).exit_code == 0
    return folders


_PCI = ("--preset", "pci", "--quiet", "--source")
# case id -> (token is the short name, where the masked output lands, where it must not)
_RUN_LINE_CASES = {
    "other-project-flag": (False, "b", ["a"]),
    "member-named-with-suffix": (False, "a", []),
    "nested-project": (False, "a/pipelines/orders", ["a/out"]),
    "plain-member-from-root": (True, "a", []),
    "plain-member-from-subfolder": (True, "a", []),
    "env-project-from-another": (True, "b", ["a"]),
    "file-named-like-member": (False, "a", []),
    "output-file": (False, "a", []),
    "linked-member-folder": (False, "b", ["a"]),
}


@pytest.mark.parametrize("case", list(_RUN_LINE_CASES))
def test_the_printed_run_line_selects_the_written_file_and_runs_unchanged(
    case: str, workdir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """RDOC-B4: the token comes from the run resolver, so it runs unchanged from the caller's folder."""
    is_name, lands, elsewhere = _RUN_LINE_CASES[case]
    a, b = _projects(workdir, "a", "b")
    _transactions(workdir)
    source = str(workdir / "transactions.csv")
    monkeypatch.chdir(a)
    argv = ["init", "orders", *_PCI, source]
    written = a / "pipelines" / "orders" / "pipeline.decoy"
    if case == "other-project-flag":
        argv = ["--project", str(b), *argv]
        written = b / "pipelines" / "orders" / "pipeline.decoy"
    elif case == "member-named-with-suffix":
        argv[1] = "orders.yaml"
        written = a / "pipelines" / "orders.yaml" / "pipeline.decoy"
    elif case == "nested-project":
        assert runner.invoke(app, ["project", "new", "pipelines/orders"]).exit_code == 0
    elif case == "plain-member-from-subfolder":
        (a / "sub").mkdir()
        monkeypatch.chdir(a / "sub")
    elif case == "env-project-from-another":
        monkeypatch.setenv("DECOY_PROJECT", str(b))
        written = b / "pipelines" / "orders" / "pipeline.decoy"
    elif case == "file-named-like-member":
        (a / "orders").write_text("not a pipeline\n", encoding="utf-8")
    elif case == "linked-member-folder":
        (b / "pipelines" / "orders").mkdir(parents=True)
        (a / "pipelines").mkdir(exist_ok=True)
        (a / "pipelines" / "orders").symlink_to(b / "pipelines" / "orders")
        argv = ["--project", str(b), *argv]
        written = b / "pipelines" / "orders" / "pipeline.decoy"
    elif case == "output-file":
        argv = ["init", "-o", "p.decoy", *_PCI, source]
        written = a / "p.decoy"
    result = runner.invoke(app, argv)
    assert result.exit_code == 0, result.output
    text = written.read_text(encoding="utf-8")
    printed = _printed_run_argv(text)[1]
    assert (printed == "orders") is is_name, printed
    _assert_printed_token_resolves_to(written, text)
    _run_printed(text, monkeypatch)
    _assert_masked(_masked_outputs(workdir / lands))
    for other in elsewhere:
        assert _masked_outputs(workdir / other) == [], other


def test_the_yaml_flag_writes_the_yaml_member_byte_for_byte(project: Path) -> None:
    result = _init("orders", "--preset", "minimal", "--yaml", "--quiet")
    assert result.exit_code == 0, result.output
    member = project / "pipelines" / "orders"
    assert [p.name for p in member.iterdir()] == ["pipeline.yaml"]
    assert (member / "pipeline.yaml").read_text(encoding="utf-8") == _template("minimal").body


@pytest.mark.companion_requirement
@pytest.mark.parametrize(
    ("output", "kind"),
    [("p.decoy", "decoy"), ("p.yaml", "yaml"), ("p.yml", "yaml"), ("P.YAML", "yaml")],
)
def test_the_output_name_picks_the_kind_of_a_preset(
    workdir: Path, monkeypatch: pytest.MonkeyPatch, output: str, kind: str
) -> None:
    """M-S6d: the kind ignores the `-o` name. AT-B8: the header's run line names the written
    file, and it runs as printed on a node with no companion (M-B8a: a default file name in the
    line; M-B8b: no `--no-native`)."""
    _transactions(workdir)
    result = _init("--preset", "pci", "-o", output, "--quiet")
    assert result.exit_code == 0, result.output
    template = _template("pci")
    text = (workdir / output).read_text(encoding="utf-8")
    bundled = template.decoy_body if kind == "decoy" else template.body
    assert _outside_run_line(text) == _outside_run_line(bundled)
    argv = _printed_run_argv(text)
    assert argv[0] == "run" and argv[1] == output, argv
    assert "--no-native" in argv, argv
    monkeypatch.setenv("DECOY_MASK_SECRET", TEST_MASK_SECRET)
    ran = runner.invoke(app, argv)
    assert ran.exit_code == 0, ran.output
    written = list(workdir.rglob("transactions_masked.csv"))
    assert len(written) == 1, sorted(str(p) for p in workdir.rglob("*"))
    masked = pd.read_csv(written[0], dtype=str)
    assert len(masked) == len(_CARDS)
    assert not set(masked["card_number"]) & set(_CARDS)


@pytest.mark.parametrize("kind", ["decoy", "yaml"])
def test_the_stdout_preset_keeps_the_packaged_run_line(workdir: Path, kind: str) -> None:
    flags = ["--yaml"] if kind == "yaml" else []
    result = _init("--preset", "pci", "-o", "-", *flags)
    assert result.exit_code == 0, result.output
    assert _printed_run_argv(result.stdout)[1] == f"pipeline.{kind}"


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
    text = out.read_text(encoding="utf-8")
    assert _outside_run_line(text) == _outside_run_line(_template("hipaa").decoy_body)
    assert _printed_run_argv(text)[1] == str(out)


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
    if preset in KEYED:  # the printed run line names each written file, after the path edits too
        assert _printed_run_argv(as_yaml.read_text(encoding="utf-8"))[1] == str(as_yaml)
        assert _printed_run_argv(as_decoy.read_text(encoding="utf-8"))[1] == str(as_decoy)


@pytest.mark.parametrize("preset", PATHED)
def test_an_adjusted_decoy_keeps_the_keyed_guidance_exactly_when_keyed(
    workdir: Path, data: Path, preset: str
) -> None:
    out = workdir / "p.decoy"
    result = _init("--preset", preset, "--source", str(data), "-o", str(out), "--quiet")
    assert result.exit_code == 0, result.output
    text = out.read_text(encoding="utf-8")
    assert (_mask_secret_guidance.decoy_comment(str(out)) in text) == (preset in KEYED)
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
@pytest.mark.parametrize(
    ("preset", "hinted"), [("hipaa", True), ("minimal", True), ("generate", False)]
)
def test_the_keyed_hint_follows_the_config_not_the_kind(
    preset: str, hinted: bool, kind_flags: list[str]
) -> None:
    result = _init("--preset", preset, "-o", "-", *kind_flags)
    assert result.exit_code == 0, result.output
    declared = preset == "minimal"  # sets its own `mask_secret_ref`: the flag would be refused
    wanted = (
        _mask_secret_guidance.INIT_HINT_DECLARED if declared else _mask_secret_guidance.INIT_HINT
    )
    other = (
        _mask_secret_guidance.INIT_HINT if declared else _mask_secret_guidance.INIT_HINT_DECLARED
    )
    assert (wanted in result.stderr) == hinted
    assert other not in result.stderr
    assert wanted not in result.stdout
    if declared:
        assert "--mask-secret" not in result.stderr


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
