"""A CI smoke step that runs a bundled template must set the secret the template names.

The minimal template declares `mask_secret_ref: "env:DECOY_MASK_SECRET"` and refuses to
run without it. Both smoke workflows run it from the installed wheel, so each such step
has to set that variable before `decoy run`. The variable name is read from the template,
not hard-coded here.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest
import yaml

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
