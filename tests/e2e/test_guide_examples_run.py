"""Each command a documented example shows runs as it is printed.

The language guides: each `decoy run` works on that page's program.

Compiling a guide program proves the syntax only. The engine can still refuse a run, for example a
`faker` rule with no mask secret, so each published command runs here against the program above it
with synthetic input. The mask secret is unset unless the command's own block sets it.

The README, `decoy explain generation`, the shape guides and the project layout page: the
commands of each example run in their order, in one folder, so a later command finds only the
files that the earlier ones wrote.
"""

from __future__ import annotations

import json
import re
import shlex
import uuid
from pathlib import Path

import pytest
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


def _follow(lines: list[str], monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """Run the printed lines in order; return the `decoy` commands that ran.

    A command that gates on a score (`--mode fail`, `--policy`) may also end with 4."""
    ran = []
    for line in lines:
        if line.startswith("# "):
            for named in re.findall(r"\S+\.decoy\b", line):
                _remove_review_marks(Path(named.strip("`")))
            continue
        if line.startswith("export "):
            assert line.startswith("export DECOY_MASK_SECRET="), line
            monkeypatch.setenv("DECOY_MASK_SECRET", uuid.uuid4().hex * 2)
            continue
        words = [
            str(Path(w).expanduser()) if w[:1] == "~" else w
            for w in shlex.split(line, comments=True)
        ]
        if words[0] == "cd":
            monkeypatch.chdir(words[1])
            continue
        result = CliRunner().invoke(app, words[1:])
        allowed = (0, 4) if {"--policy", "fail"} & set(words) else (0,)
        assert result.exit_code in allowed, f"`{line}` ended {result.exit_code}:\n{result.output}"
        ran.append(line)
    return ran


def _customers(path: Path, rows: int = 500) -> None:
    states = ("CA", "TX", "NY", "FL", "WA")
    tiers = ("gold", "silver", "bronze")
    lines = ["customer_id,full_name,email,state,tier,amount,signup_date,is_active"]
    for i in range(rows):
        lines.append(
            f"{i + 1},Person {i % 80},person{i}@example.invalid,{states[i % 5]},{tiers[i % 3]},"
            f"{(i * 7) % 900 + 10},20{20 + i % 5}-0{1 + i % 9}-1{i % 9},{str(i % 2 == 0).lower()}"
        )
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


@pytest.fixture
def folder(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    for var in _SECRET_VARS:
        monkeypatch.delenv(var, raising=False)
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    monkeypatch.setenv("USERPROFILE", str(tmp_path / "home"))
    monkeypatch.chdir(tmp_path)
    return tmp_path


def _source(folder: Path) -> None:
    rows = "".join(f"{i},{i * 3}\n" for i in range(1, 301))
    (folder / "source.csv").write_text("id,amount\n" + rows, encoding="utf-8")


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
    lines = [s for s in (line.strip() for line in workflow.splitlines()) if s.startswith("decoy ")]
    ran = _follow(lines, monkeypatch)
    assert any(line.startswith("decoy report fidelity") for line in ran)


def test_the_shape_check_guide_runs_as_printed(
    folder: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    blocks = _fences((_SHAPE / "02-check-shape-after-masking.md").read_text(encoding="utf-8"))
    _customers(folder / "customers.csv")
    (folder / "mask.yaml").write_text(_block(blocks, "yaml", "version: 2"), encoding="utf-8")
    (folder / "policy.yaml").write_text(_block(blocks, "yaml", "mode: fail"), encoding="utf-8")
    ran = _follow(_lines(blocks), monkeypatch)
    assert len([line for line in ran if line.startswith("decoy report fidelity")]) == 4


def test_the_fit_and_generate_guide_runs_as_printed(
    folder: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    page = _SHAPE / "03-fit-and-generate.md"
    fit, gen, check = (_fences(_section(page, f"## Step {n}: ")) for n in (1, 2, 3))
    _customers(folder / "customers.csv")
    (folder / "gen.yaml").write_text(_block(gen, "yaml", "version: 2"), encoding="utf-8")
    # Step 1 also shows variants on other files and row limits; its first block is the example.
    first = [b for b in fit if b[0] == "bash"][:1]
    ran = _follow(_lines(first + gen + check), monkeypatch)
    assert ran[-1].startswith("decoy report fidelity")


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
