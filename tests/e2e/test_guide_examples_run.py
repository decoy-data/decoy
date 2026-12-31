"""Each command a documented example shows runs as it is printed.

The language guides: each `decoy run` works on that page's program.

Compiling a guide program proves the syntax only. The engine can still refuse a run, for example a
`faker` rule with no mask secret, so each published command runs here against the program above it
with synthetic input. The mask secret is unset unless the command's own block sets it.

The README, `decoy explain generation` and `explain vault`, the shape guides, the project
layout page and the vaulted columns of the language guides and the QA checklist: the
commands of each example run in their order, in one folder, so a later command finds only the
files that the earlier ones wrote.
"""

from __future__ import annotations

import csv
import json
import os
import re
import shlex
import subprocess
import sys
import uuid
from pathlib import Path

import pytest
import yaml
from typer.testing import CliRunner

from decoy.__main__ import app
from decoy.lang import compile_text

_ROOT = Path(__file__).resolve().parents[2]
_GUIDES = _ROOT / "docs" / "guides" / "decoy-language"
_SHAPE = _ROOT / "docs" / "guides" / "shape-and-privacy"
_WORD = re.compile(r"[A-Za-z_]\w*")
# Words are one space apart; two spaces start the cheat sheet's description of the command.
_RUN = re.compile(r"^decoy run \S+(?: \S+)*", re.MULTILINE)
_SECRET_VARS = ("DECOY_MASK_SECRET", "DECOY_TEST_MASK_SECRET")


def _fences(text: str) -> list[tuple[str, str]]:
    """Every fenced block as (info string, body), read in order so an opening and a closing fence
    are never mixed up."""
    blocks: list[tuple[str, str]] = []
    info: str | None = None
    body: list[str] = []
    for line in text.splitlines():
        if line.startswith("```"):
            if info is None:
                info, body = line[3:].strip(), []
            else:
                blocks.append((info, "\n".join(body) + "\n"))
                info = None
        elif info is not None:
            body.append(line)
    return blocks


def _cases() -> list[tuple[str, str, str, bool]]:
    """(page, program, argument text after `decoy`, whether the block exports a secret).

    A command runs the nearest `decoy` program above it on the page that names no secret itself."""
    cases = []
    for page in sorted(_GUIDES.glob("*.md")):
        program = None
        for info, body in _fences(page.read_text(encoding="utf-8")):
            if info == "decoy" and "secret ref(" not in body:
                program = body
            elif info == "" and program is not None:
                exports = "export DECOY_MASK_SECRET=" in body
                for found in _RUN.finditer(body):
                    cases.append((page.name, program, found.group(0)[len("decoy ") :], exports))
    return cases


_CASES = _cases()


def _input_columns(config: dict) -> list[str]:
    """The columns the source file needs: the table's rules, minus derived ones, plus the names its
    shaping steps read."""
    table = config["tables"][0]
    derived = {t["column"] for t in table.get("transforms", []) if t["op"] == "derive"}
    names = {c["name"] for c in table["columns"]} - derived
    for step in table.get("transforms", []):
        names |= set(step.get("columns", [])) | set(step.get("by", []))
        names |= set(_WORD.findall(step.get("expression", "")))
    return sorted(n for n in names if n not in {"and", "or", "not", "TEST"})


def test_the_guides_show_run_commands() -> None:
    assert {c[0] for c in _CASES} >= {"README.md", "01-first-pipeline.md", "cheat-sheet.md"}


@pytest.mark.parametrize(("page", "program", "args", "exports"), _CASES, ids=lambda x: str(x)[:20])
def test_a_guide_run_command_works_on_the_page_program(
    page: str,
    program: str,
    args: str,
    exports: bool,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    for var in _SECRET_VARS:
        monkeypatch.delenv(var, raising=False)
    if exports:
        monkeypatch.setenv("DECOY_MASK_SECRET", uuid.uuid4().hex + uuid.uuid4().hex)
    monkeypatch.chdir(tmp_path)
    config = compile_text(program).config
    source = next(iter(config["sources"].values()))
    columns = _input_columns(config)
    row = ["a@example.invalid" if c == "email" else "30" for c in columns]
    Path(source["path"]).parent.mkdir(parents=True, exist_ok=True)
    Path(source["path"]).write_text(",".join(columns) + "\n" + ",".join(row) + "\n", "utf-8")
    argv = shlex.split(args)
    Path(argv[1]).write_text(program, encoding="utf-8")

    result = CliRunner().invoke(app, argv)

    assert result.exit_code == 0, f"{page}: `decoy {args}` failed:\n{result.output}"
    assert "keyed_strategy_requires_secret" not in result.output


def _section(path: Path, heading: str) -> str:
    text = path.read_text(encoding="utf-8")
    assert heading in text, heading
    return text.split(heading, 1)[1].split("\n## ", 1)[0]


def _lines(blocks: list[tuple[str, str]]) -> list[str]:
    """The command lines of the shell blocks, without the `$ ` prompt of a console block."""
    lines = []
    for info, body in blocks:
        if info in ("bash", "console"):
            lines += [line.removeprefix("$ ") for line in body.splitlines()]
    return [line for line in lines if line.startswith(("decoy ", "cd ", "export ", "# "))]


def _block(blocks: list[tuple[str, str]], info: str, start: str) -> str:
    return next(body for kind, body in blocks if kind == info and body.startswith(start))


def _remove_review_marks(pipeline: Path) -> None:
    """What the reader does by hand: check each rule that ends with `?`, then delete the `?`."""
    text = pipeline.read_text(encoding="utf-8")
    reviewed = re.sub(r"[ \t]*\?(?=[ \t]*(#|$))", "", text, flags=re.MULTILINE)
    assert reviewed != text, "init wrote no rule to review"
    pipeline.write_text(reviewed, encoding="utf-8")


def _exported(line: str) -> dict[str, str]:
    """What the printed `export` sets, taken from a shell that ran the line. The shell gets only
    a `PATH`, where `python` is the python of this test."""
    path = os.pathsep.join([str(Path(sys.executable).parent), os.defpath])
    done = subprocess.run(
        ["bash", "-c", f"set -e\n{line}\nenv -0"],
        env={"PATH": path},
        capture_output=True,
        text=True,
        check=True,
    )
    set_by_shell = {"PATH", "PWD", "SHLVL", "_", "OLDPWD"}
    pairs = (entry.split("=", 1) for entry in done.stdout.split("\0") if entry)
    exported = {name: value for name, value in pairs if name not in set_by_shell}
    assert exported and all(exported.values()), f"`{line}` exported nothing"
    return exported


def _allow_categories(pipeline: Path) -> None:
    """What the reader does by hand: add `allow_real_categories: true` to the columns that
    `init` named in the file."""
    text = pipeline.read_text(encoding="utf-8")
    header = " ".join(line.lstrip("# ") for line in text.splitlines() if line.startswith("#"))
    named = re.search(r"column\(s\) (.+?) hold category values", header)
    assert named, "init named no category column"
    columns = re.findall(r'"([^"]+)"', named.group(1))
    config = yaml.safe_load(text)
    for column in config["tables"][0]["generate_columns"]:
        if column["name"] in columns:
            column["allow_real_categories"] = True
    pipeline.write_text(yaml.safe_dump(config, sort_keys=False), encoding="utf-8")


def _follow(lines: list[str], monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """Run the printed lines in order; return the `decoy` commands that ran.

    A command that gates on a score (`--mode fail`, `--policy`) is shown with a violation, so
    it ends with 4. A comment line is the step that the reader does by hand."""
    ran = []
    for line in lines:
        if line.startswith("# "):
            for named in re.findall(r"\S+\.decoy\b", line):
                _remove_review_marks(Path(named.strip("`")))
            if "allow_real_categories: true" in line:
                _allow_categories(Path("pipeline.yaml"))
            continue
        if line.startswith("export "):
            assert line.startswith("export DECOY_MASK_SECRET="), line
            for name, value in _exported(line).items():
                monkeypatch.setenv(name, value)
            continue
        words = [
            str(Path(w).expanduser()) if w[:1] == "~" else w
            for w in shlex.split(line, comments=True)
        ]
        if words[0] == "cd":
            monkeypatch.chdir(words[1])
            continue
        result = CliRunner().invoke(app, words[1:])
        expected = 4 if {"--policy", "fail"} & set(words) else 0
        assert result.exit_code == expected, f"`{line}` ended {result.exit_code}:\n{result.output}"
        ran.append(line)
    return ran


def _published_customers(folder: Path) -> None:
    """`customers.csv` as a reader makes it: the script on the shape guides' first page."""
    sample = _section(_SHAPE / "README.md", "## Sample data used on these pages")
    script = folder / "make_customers.py"
    script.write_text(_block(_fences(sample), "python", "import csv"), encoding="utf-8")
    subprocess.run([sys.executable, str(script)], cwd=folder, check=True)
    made = (folder / "customers.csv").read_text(encoding="utf-8").splitlines()
    assert made[: len(_block(_fences(sample), "text", "customer_id,").splitlines())] == (
        _block(_fences(sample), "text", "customer_id,").splitlines()
    )
    assert len(made) == 501


@pytest.fixture
def folder(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    for var in _SECRET_VARS:
        monkeypatch.delenv(var, raising=False)
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    monkeypatch.setenv("USERPROFILE", str(tmp_path / "home"))
    monkeypatch.chdir(tmp_path)
    return tmp_path


def _source(folder: Path) -> None:
    """A source with a category column, the case that needs the reader's review."""
    states = ("CA", "TX", "NY")
    rows = "".join(f"{i},{i * 3},{states[i % 3]}\n" for i in range(1, 301))
    (folder / "source.csv").write_text("id,amount,state\n" + rows, encoding="utf-8")


def test_the_readme_generate_example_runs_as_printed(
    folder: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _source(folder)
    section = _section(_ROOT / "README.md", "## Generate synthetic data")
    ran = _follow(_lines(_fences(section)), monkeypatch)
    assert any(line.startswith("decoy report fidelity") for line in ran)


def test_the_explain_generation_workflow_runs_as_printed(
    folder: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _source(folder)
    said = CliRunner().invoke(app, ["explain", "generation", "--json"])
    text = json.loads(said.stdout)["body"]
    workflow = text.split("Workflow:", 1)[1].split("Paths:", 1)[0]
    # The review step is prose between the commands: it becomes the hand step at its place.
    lines = [
        s if s.startswith("decoy ") else f"# {s}"
        for s in (line.strip() for line in workflow.splitlines())
        if s.startswith("decoy ") or "allow_real_categories: true" in s
    ]
    ran = _follow(lines, monkeypatch)
    assert any(line.startswith("decoy report fidelity") for line in ran)


def test_the_shape_check_guide_runs_as_printed(
    folder: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    blocks = _fences((_SHAPE / "02-check-shape-after-masking.md").read_text(encoding="utf-8"))
    _published_customers(folder)
    (folder / "mask.yaml").write_text(_block(blocks, "yaml", "version: 2"), encoding="utf-8")
    (folder / "policy.yaml").write_text(_block(blocks, "yaml", "mode: fail"), encoding="utf-8")
    ran = _follow(_lines(blocks), monkeypatch)
    assert len([line for line in ran if line.startswith("decoy report fidelity")]) == 4


def _page(name: str) -> list[tuple[str, str]]:
    return _fences((_SHAPE / name).read_text(encoding="utf-8"))


def test_the_fit_and_generate_guide_runs_as_printed(
    folder: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Every command of the page, in its order: a later one reads what the earlier ones wrote."""
    blocks = _page("03-fit-and-generate.md")
    _published_customers(folder)
    ends = "".join(
        f"{'9999-12-31' if i % 10 == 0 else '2023-0%d-11' % (1 + i % 9)}\n" for i in range(200)
    )
    (folder / "visits.csv").write_text("end\n" + ends, encoding="utf-8")
    (folder / "gen.yaml").write_text(_block(blocks, "yaml", "version: 2"), encoding="utf-8")
    ran = _follow(_lines(blocks), monkeypatch)
    assert sum(line.startswith("decoy fit") for line in ran) == 4
    assert ran[-1].startswith("decoy report fidelity")
    with (folder / "output" / "synthetic.csv").open(encoding="utf-8", newline="") as handle:
        rows = list(csv.DictReader(handle))
    assert len(rows) == 500
    assert not [r for r in rows if r["state"] == "FL" and r["tier"] == "gold"]
    amounts = [float(r["amount"]) for r in rows]
    assert min(amounts) >= 0 and max(amounts) <= 500


def test_the_fit_guide_says_what_a_plain_fit_withholds(folder: Path) -> None:
    blocks = _page("03-fit-and-generate.md")
    _published_customers(folder)
    first = next(body for info, body in blocks if info == "bash")
    said = CliRunner().invoke(app, shlex.split(first.strip())[1:]).output
    printed = next(body for info, body in blocks if info == "text" and "withheld" in body)
    named = re.search(r"withheld: ([^(]+)\(", " ".join(printed.split())).group(1)
    assert f"withheld: {named.strip()} (" in " ".join(said.split())


def _formula_rows() -> list[tuple[str, bool]]:
    """(formula, accepted) of each cell of the page's "Before | After" table."""
    text = (_SHAPE / "03-fit-and-generate.md").read_text(encoding="utf-8")
    table = text.split("| Before | After |", 1)[1].split("\n\n", 1)[0]
    rows = [line.strip("| ").split(" | ") for line in table.splitlines()[2:]]
    return [
        (formula, column == 1)
        for cells in rows
        for column, cell in enumerate(cells)
        for formula in re.findall(r"`([^`]+)`", cell)
    ]


@pytest.mark.parametrize(("formula", "accepted"), _formula_rows(), ids=lambda x: str(x))
def test_the_formula_table_is_what_validate_says(
    formula: str, accepted: bool, folder: Path
) -> None:
    columns = [
        {"name": "id", "type": "sequence", "start": 1, "step": 1},
        {"name": "out", "type": "formula", "formula": formula, "references": ["id"]},
    ]
    config = {
        "version": 2,
        "global_settings": {"seed": 1},
        "sources": {},
        "tables": [{"name": "t", "row_count": 3, "generate_columns": columns}],
        "targets": {"t": {"type": "file", "format": "csv", "path": "t.csv"}},
    }
    (folder / "f.yaml").write_text(yaml.safe_dump(config), encoding="utf-8")
    result = CliRunner().invoke(app, ["validate", "f.yaml", "--json"])
    assert (result.exit_code == 0) is accepted, result.output
    assert accepted or "generate_formula_number_used_as_text" in result.output


def test_the_differential_privacy_fit_refuses_as_the_page_says(folder: Path) -> None:
    blocks = _page("04-differential-privacy.md")
    _published_customers(folder)
    refusal = next(body for info, body in blocks if info == "text" and "DP fit" in body)
    [command] = [b for i, b in blocks if i == "bash" and b.startswith("decoy fit")]
    argv = shlex.split(command.replace("\\\n", " "))[1:]
    result = CliRunner().invoke(app, argv)
    assert result.exit_code == 3, result.output
    assert refusal.splitlines()[0] in result.stderr
    assert not (folder / "customers.dp.json").exists()


def test_the_project_layout_example_runs_as_printed(
    folder: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    data = folder / "home" / "data"
    data.mkdir(parents=True)
    rows = "".join(f"{i},person{i}@example.invalid\n" for i in range(1, 21))
    (data / "members.csv").write_text("id,email\n" + rows, encoding="utf-8")
    section = _section(_ROOT / "docs" / "project-layout.md", "## Make a project and a pipeline")
    lines = _lines(_fences(section.split("`decoy project new DIR`", 1)[0]))
    ran = _follow(lines, monkeypatch)
    assert ran[-1] == "decoy run members-mask"


def test_the_project_layout_generate_case_writes_yaml(
    folder: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    data = folder / "home" / "data"
    data.mkdir(parents=True)
    rows = "".join(f"{i},{i * 3}\n" for i in range(1, 301))
    (data / "members.csv").write_text("id,amount\n" + rows, encoding="utf-8")
    page = _ROOT / "docs" / "project-layout.md"
    lines = _lines(_fences(_section(page, "## Make a project and a pipeline")))
    generate = [line for line in lines if "--preset generate" in line]
    assert len(generate) == 1
    _follow(["decoy project new acme", "cd acme", *generate], monkeypatch)
    made = Path("pipelines") / "members-gen"
    assert (made / "pipeline.yaml").is_file() and (made / "members.snapshot.json").is_file()
    assert not (made / "pipeline.decoy").exists()


def _vault_pipeline(folder: Path, columns: list[dict]) -> None:
    config = {
        "version": 2,
        "global_settings": {"seed": 1, "mask_secret_ref": "env:DECOY_MASK_SECRET"},
        "sources": {
            "customers": {
                "type": "file",
                "format": "csv",
                "has_header": True,
                "path": "customers.csv",
            }
        },
        "tables": [{"name": "customers", "columns": columns}],
        "targets": {"customers": {"type": "file", "format": "csv", "path": "masked.csv"}},
    }
    (folder / "pipeline.yaml").write_text(yaml.safe_dump(config), encoding="utf-8")
    rows = "".join(f"{i},{100000000 + i},qamark{i}@example.invalid,n{i},{i}\n" for i in range(1, 9))
    (folder / "customers.csv").write_text("id,code,contact,note,amount\n" + rows, "utf-8")


def _rows(path: Path) -> list[list[str]]:
    with path.open(encoding="utf-8", newline="") as handle:
        return list(csv.reader(handle))


def test_the_explain_vault_commands_run_as_printed(
    folder: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("DECOY_MASK_SECRET", uuid.uuid4().hex * 2)
    columns = [{"name": "id", "strategy": "hash", "namespace": "ids", "vault": True}]
    columns += [{"name": n, "strategy": "passthrough"} for n in ("code", "contact", "note")]
    _vault_pipeline(folder, [*columns, {"name": "amount", "strategy": "passthrough"}])
    said = CliRunner().invoke(app, ["explain", "vault", "--json"])
    body = json.loads(said.stdout)["body"]
    lines = [s for s in (line.strip() for line in body.splitlines()) if s.startswith("decoy ")]
    before = body.split("  decoy ", 1)[0]
    for assumed in ("one table", "masked.csv", "mask_secret_ref"):
        assert assumed in before, assumed
    ran = _follow(lines, monkeypatch)
    assert [line.split()[1] for line in ran] == ["run", "unmask", "report"]
    [recovered] = folder.rglob("*.unmasked.csv")
    assert _rows(recovered) == _rows(folder / "customers.csv")


def _vaulted_programs() -> list[tuple[str, str]]:
    return [
        (page.name, body)
        for page in sorted(_GUIDES.glob("*.md"))
        for info, body in _fences(page.read_text(encoding="utf-8"))
        if info == "decoy" and " vaulted" in body
    ]


_CELLS = {
    "dob": "1990-05-04",
    "admitted": "2024-01-05",
    "card_number": "4111111111111111",
    "ssn": "123-45-6789",
    "zip": "94110",
    "age": "44",
    "country": "US",
    "email": "a@example.invalid",
}


@pytest.mark.parametrize(("page", "program"), _vaulted_programs(), ids=lambda x: str(x)[:20])
def test_a_guide_program_with_a_vaulted_column_runs_with_a_vault(
    page: str, program: str, folder: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    config = compile_text(program).config
    ref = config.get("global_settings", {}).get("mask_secret_ref")
    named = ref.removeprefix("env:") if ref else "DECOY_MASK_SECRET"
    monkeypatch.setenv(named, uuid.uuid4().hex * 2)
    source = next(iter(config["sources"].values()))
    columns = _input_columns(config)
    row = [_CELLS.get(c, "text") for c in columns]
    delimiter = source.get("delimiter", ",")
    text = delimiter.join(columns) + "\n" + delimiter.join(row) + "\n"
    (folder / source["path"]).write_text(text, encoding="utf-8")
    (folder / "p.decoy").write_text(program, encoding="utf-8")
    argv = ["run", "p.decoy", "--vault", "v.bin"]
    argv += [] if ref else ["--mask-secret", f"env:{named}"]
    result = CliRunner().invoke(app, argv)
    assert result.exit_code == 0, f"{page}:\n{result.output}"


def test_the_checklist_vault_fixture_runs_with_a_vault(
    folder: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """`mask-basic` as the checklist describes it, with `vault: true` where `mask-vault` says."""
    monkeypatch.setenv("DECOY_MASK_SECRET", uuid.uuid4().hex * 2)
    checklist = (_ROOT / "docs" / "qa" / "cli-v1-checklist.md").read_text(encoding="utf-8")
    vaulted = re.findall(
        r"^\| `mask-vault` \| `mask-basic` with `vault: true` on `(\w+)`", checklist, re.MULTILINE
    )
    assert len(vaulted) == 1
    columns = [
        {"name": "id", "strategy": "hash", "namespace": "ids"},
        {"name": "code", "strategy": "fpe", "namespace": "codes"},
        {"name": "contact", "strategy": "redact"},
        {"name": "note", "strategy": "redact"},
        {"name": "amount", "strategy": "passthrough"},
    ]
    for column in columns:
        if column["name"] == vaulted[0]:
            column["vault"] = True
    _vault_pipeline(folder, columns)
    result = CliRunner().invoke(app, ["run", "pipeline.yaml", "--vault", "v.bin"])
    assert result.exit_code == 0, result.output
