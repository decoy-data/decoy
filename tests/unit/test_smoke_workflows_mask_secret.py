"""A CI smoke step that runs a bundled template must set the secret the template names.

The minimal template declares `mask_secret_ref: "env:DECOY_MASK_SECRET"` and refuses to
run without it. Both smoke workflows run it from the installed wheel, so each such step
has to set that variable before `decoy run`. The variable name is read from the template,
not hard-coded here.
"""

from __future__ import annotations

import ast
import re
import subprocess
from pathlib import Path

import pytest
import yaml
from packaging_tools import smoke_extras, smoke_install
from packaging_tools._verified_install import pipeline_secret_env

from decoy.templates import get_template

ROOT = Path(__file__).resolve().parents[2]
WORKFLOWS = [
    ROOT / ".github" / "workflows" / "ci.yml",
    ROOT / ".github" / "workflows" / "release-smoke.yml",
]
_SHOW = re.compile(r"decoy\s+show\s+template\s+([\w-]+)")
_RUN = re.compile(r"decoy\s+run\b")


def _env_name_declared_by(template_name: str) -> str | None:
    template = get_template(template_name)
    assert template is not None, f"workflow names an unknown template {template_name!r}"
    ref = (yaml.safe_load(template.body).get("global_settings") or {}).get("mask_secret_ref")
    if isinstance(ref, str) and ref.startswith("env:"):
        return ref[len("env:") :]
    return None


def _sets_before(run_text: str, name: str, end: int) -> bool:
    """True when `name` is assigned or exported ahead of offset `end` of the step body."""
    pattern = re.compile(rf"^\s*(?:export\s+)?{re.escape(name)}=", re.MULTILINE)
    return any(m.start() < end for m in pattern.finditer(run_text))


def _template_run_steps(path: Path) -> list[tuple[str, str, str]]:
    found = []
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    for job_name, job in data["jobs"].items():
        for step in job.get("steps", []):
            body = step.get("run", "")
            show, run = _SHOW.search(body), _RUN.search(body)
            if show and run:
                found.append((f"{job_name}/{step.get('name', '?')}", show.group(1), body))
    return found


@pytest.mark.parametrize("path", WORKFLOWS, ids=lambda p: p.name)
def test_template_run_steps_set_the_declared_mask_secret(path: Path) -> None:
    steps = _template_run_steps(path)
    assert steps, f"{path.name} has no step that runs a bundled template; the guard sees nothing"
    for label, template_name, body in steps:
        env_name = _env_name_declared_by(template_name)
        if env_name is None:
            continue
        run = _RUN.search(body)
        assert run is not None
        assert _sets_before(body, env_name, run.start()), (
            f"{path.name} step {label!r} runs template {template_name!r}, which needs "
            f"{env_name}, but never sets it before `decoy run`"
        )


def test_guard_helper_rejects_a_step_without_the_secret() -> None:
    body = "decoy show template minimal --yaml > p.yaml\ndecoy run p.yaml\n"
    run = _RUN.search(body)
    assert run is not None
    assert not _sets_before(body, "DECOY_MASK_SECRET", run.start())
    ok = "export DECOY_MASK_SECRET=abc\n" + body
    run = _RUN.search(ok)
    assert run is not None
    assert _sets_before(ok, "DECOY_MASK_SECRET", run.start())


# --- Python smoke runners (packaging_tools) -------------------------------------------------
# The signed-candidate smoke strips every inherited DECOY_* variable, so a template that names
# its secret by environment variable fails unless the runner supplies one. These tests cover the
# one helper and pin that no runner bypasses it.

_PACKAGING = ROOT / "packaging_tools"


def _template_text(name: str = "minimal") -> str:
    template = get_template(name)
    assert template is not None
    return template.body


def test_helper_supplies_the_declared_env_secret_only() -> None:
    name = _env_name_declared_by("minimal")
    assert name is not None, "the minimal template no longer declares an env secret"
    first = pipeline_secret_env(_template_text())
    second = pipeline_secret_env(_template_text())
    assert set(first) == {name}
    assert re.fullmatch(r"[0-9a-f]{64}", first[name])
    assert first[name] != second[name], "the secret must be fresh per call"


@pytest.mark.parametrize(
    "text",
    [
        "version: 2\n",
        "global_settings: null\n",
        "global_settings:\n  mask_secret_ref: file:/tmp/x\n",
        "global_settings:\n  mask_secret_ref: 'env:'\n",
    ],
)
def test_helper_adds_nothing_without_an_env_ref(text: str) -> None:
    assert pipeline_secret_env(text) == {}


class _FakeRunner(smoke_extras.ExtraChecks):
    def __init__(self, root: Path) -> None:
        self.root = root
        self.calls: list[tuple[tuple[str, ...], dict[str, str] | None]] = []

    def _decoy(self, *args: str, cwd=None, extra_env=None):
        self.calls.append((args, extra_env))
        if args[:2] == ("show", "template"):
            return subprocess.CompletedProcess(args, 0, _template_text(), "")
        return subprocess.CompletedProcess(args, 1, "{}", "")


def test_runner_run_pipeline_carries_the_secret_in_the_child_env(tmp_path: Path) -> None:
    (tmp_path / "p.yaml").write_text(_template_text(), encoding="utf-8")
    runner = _FakeRunner(tmp_path)
    runner._run_pipeline(tmp_path / "p.yaml", "--json")
    args, env = runner.calls[0]
    assert args == ("run", "p.yaml", "--json")
    assert env is not None and _env_name_declared_by("minimal") in env


def test_candidate_template_step_runs_with_the_declared_secret(tmp_path: Path) -> None:
    runner = object.__new__(smoke_install._Candidate)
    runner.root = tmp_path
    runner.calls = []
    runner._decoy = _FakeRunner._decoy.__get__(runner)  # type: ignore[method-assign]
    with pytest.raises(Exception):  # the fake run exits 1; only the call matters here
        runner.template()
    run_calls = [c for c in runner.calls if c[0][0] == "run"]
    assert len(run_calls) == 1
    _, env = run_calls[0]
    assert env is not None and _env_name_declared_by("minimal") in env


def _runs_a_pipeline_directly(node: ast.AST) -> bool:
    """A `_decoy("run", ...)` call, or a subprocess argv list that holds the word "run"."""
    if not isinstance(node, ast.Call):
        return False
    func = node.func
    if isinstance(func, ast.Attribute) and func.attr == "_decoy":
        first = node.args[0] if node.args else None
        return isinstance(first, ast.Constant) and first.value == "run"
    if isinstance(func, ast.Attribute) and func.attr in {"run", "Popen", "check_output", "call"}:
        argv = node.args[0] if node.args else None
        if isinstance(argv, ast.List):
            return any(isinstance(e, ast.Constant) and e.value == "run" for e in argv.elts)
    return False


def _bypassing_functions(tree: ast.AST) -> list[str]:
    bad = []
    for fn in ast.walk(tree):
        if isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)) and fn.name != "_run_pipeline":
            if any(_runs_a_pipeline_directly(n) for n in ast.walk(fn)):
                bad.append(fn.name)
    return bad


def test_no_smoke_runner_runs_a_pipeline_outside_the_helper() -> None:
    offenders = {}
    for path in sorted(_PACKAGING.glob("*.py")):
        bad = _bypassing_functions(ast.parse(path.read_text(encoding="utf-8")))
        if bad:
            offenders[path.name] = bad
    # The build smoke launches the bundled example through its own launcher; the next test
    # pins that the example declares no env secret.
    assert offenders == {"smoke_install.py": ["main"]}, offenders


def test_bypass_detector_flags_a_direct_run() -> None:
    tree = ast.parse("def step(self):\n    self._decoy('run', 'p.yaml')\n")
    assert _bypassing_functions(tree) == ["step"]


def test_build_smoke_example_needs_no_env_secret() -> None:
    example = (ROOT / "examples" / "generate_example.yaml").read_text(encoding="utf-8")
    assert pipeline_secret_env(example) == {}, (
        "smoke_install.main runs this example with no secret; route it through the helper"
    )
