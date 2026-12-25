"""AT-W1: what `.github/workflows/release.yml` may do, read from the file itself.

A `v*` tag push builds three bundles and signs one set after approval, and publishes nothing. A
dispatch on main signs an update document and publishes. `findings` compares the real file with
`_release_spec.py`, job by job and step by step, and each seeded copy must fail with its own rule.
`test_dispatch_workflow.py` holds the rules that say which job runs when.

The preflight job fetches the tag from origin again before `preflight`. `actions/checkout` can
re-point a local tag, and `preflight` compares local refs only, so without that fetch a moved tag
would pass.

YAML cannot show GitHub settings. `check-settings` reads those from the live repository.
"""

from __future__ import annotations

import copy
import json
import re
from pathlib import Path
from typing import Any

import pytest
import yaml
from tests.sentry.release.workflow import _release_spec as spec

ROOT = Path(__file__).resolve().parents[4]
WORKFLOW = ROOT / ".github" / "workflows" / "release.yml"
PINNED = re.compile(r"([A-Za-z0-9_.-]+/[A-Za-z0-9_./-]+)@[0-9a-f]{40}")
# The rule each job key belongs to. Any key not named here is "job keys".
RULES_BY_KEY = {
    "if": "condition",
    "needs": "edges",
    "runs-on": "runner",
    "timeout-minutes": "timeout",
    "permissions": "scope",
    "environment": "environment",
    "env": "job env",
    "strategy": "matrix",
    "outputs": "outputs",
}
STEP_KEYS = {"name", "uses", "run", "with", "env", "id", "if"}


def load() -> dict[str, Any]:
    assert WORKFLOW.is_file(), "release.yml does not exist"
    return yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))


def _words(text: object) -> str:
    return " ".join(str(text).split())


def _triggers(doc: dict[str, Any]) -> object:
    """The `on` block with the free text of the inputs left out."""
    found = copy.deepcopy(doc.get(True))  # YAML 1.1 reads the key `on` as True
    dispatch = found.get("workflow_dispatch") if isinstance(found, dict) else None
    if isinstance(dispatch, dict) and set(dispatch) == {"inputs"}:
        found["workflow_dispatch"] = {
            name: {k: v for k, v in body.items() if k != "description"}
            for name, body in dispatch["inputs"].items()
        }
    return found


def _head(doc: dict[str, Any]) -> list[str]:
    found = []
    if _triggers(doc) != spec.TRIGGERS:
        found.append("trigger")
    if doc.get("permissions") != {"contents": "read"}:
        found.append("top permissions")
    # One group for the tag run and every dispatch: one release run at a time.
    if doc.get("concurrency") != {"group": "release", "cancel-in-progress": False}:
        found.append("concurrency")
    if set(doc) - {"name", True, "permissions", "concurrency", "jobs"}:
        found.append("extra top-level key")
    return found


def _job(body: dict[str, Any], wanted: dict[str, Any]) -> list[str]:
    found = []
    for key in sorted((set(body) | set(wanted)) - {"steps"}):
        have, want = body.get(key), wanted.get(key)
        if key == "if" and have is not None:
            have = _words(have)
        if have != want:
            found.append(RULES_BY_KEY.get(key, "job keys"))
    return found


def _label(step: dict[str, Any]) -> str:
    return str(step.get("name") or str(step.get("uses", "")).split("@")[0])


def _step(step: dict[str, Any], wanted: spec.Step) -> list[str]:
    found = []
    if set(step) - STEP_KEYS:  # `shell` or `working-directory` could hide or move a command
        found.append("extra step key")
    if "name" in step and "uses" in step:
        found.append("named action")
    if "uses" in step and step["uses"] != spec.LOCK_ENV and not PINNED.fullmatch(step["uses"]):
        found.append("unpinned action")
    if _words(step.get("run", "")) != wanted.run:
        found.append("run commands")
    if _words(step.get("if", "")) != wanted.condition:
        found.append("step condition")
    if step.get("env", {}) != wanted.env:
        found.append("step env")
    if step.get("id", "") != wanted.id:
        found.append("step id")
    args = {k: v.strip() if isinstance(v, str) else v for k, v in step.get("with", {}).items()}
    if args != wanted.args:
        kind = wanted.label.rsplit("/", 1)[-1].removesuffix("-artifact")
        found.append(f"{kind} settings")
    return found


def _secrets(doc: dict[str, Any]) -> list[str]:
    """Each secret is named once, on its own step, whatever the rest of the file says."""
    found = []
    text = json.dumps({str(k): v for k, v in doc.items()})
    holders = {
        "DECOY_RELEASE_KEY_PEM": {("sign", "sign-set"), ("sign-doc", "sign-doc")},
        "DECOY_WEB_APP_KEY": {("publish", spec.APP_TOKEN)},
    }
    count = 0
    for name, places in holders.items():
        reads = {
            (job, _label(step))
            for job, body in doc["jobs"].items()
            for step in body["steps"]
            if f"secrets.{name}" in json.dumps(step)
        }
        count += len(places)
        if reads != places:
            found.append("secret outside its step")
    if len(re.findall(r"\bsecrets\b", text)) != count:
        found.append("secret outside its step")
    return found


def findings(doc: dict[str, Any]) -> list[str]:
    found = _head(doc)
    if list(doc["jobs"]) != list(spec.JOBS):
        return [*found, "job ids"]
    if "continue-on-error" in json.dumps(doc, default=str):
        found.append("continue-on-error")
    for job, body in doc["jobs"].items():
        found += _job(body, spec.JOBS[job])
        steps, wanted = body["steps"], spec.STEPS[job]
        if [_label(step) for step in steps] != [w.label for w in wanted]:
            found.append("step order")
        for step, want in zip(steps, wanted, strict=False):
            found += _step(step, want)
    return found + _secrets(doc)


def test_the_real_workflow_has_no_finding() -> None:
    assert findings(load()) == []


def test_the_tag_is_fetched_from_origin_again_before_preflight() -> None:
    runs = [_words(s["run"]) for s in load()["jobs"]["preflight"]["steps"] if "run" in s]
    assert runs.index(spec.FETCH_TAG) < runs.index(f"{spec.PIPELINE} preflight")


def _named(doc: dict[str, Any], job: str, label: str) -> dict[str, Any]:
    return next(s for s in doc["jobs"][job]["steps"] if _label(s) == label)


def _add_step(doc: dict[str, Any], job: str, uses: str) -> None:
    doc["jobs"][job]["steps"].append({"uses": f"{uses}@{'a' * 40}"})


def _move_first(doc: dict[str, Any], job: str, label: str) -> None:
    steps = doc["jobs"][job]["steps"]
    steps.insert(0, steps.pop(steps.index(_named(doc, job, label))))


APP = {"private-key": spec.APP_KEY}
SECRET = "secret outside its step"
# Seed name: (the rule it must break, the change).
SEEDS = {
    "pull request trigger": ("trigger", lambda d: d[True].update({"pull_request": None})),
    "schedule": ("trigger", lambda d: d[True].update({"schedule": [{"cron": "0 0 * * 1"}]})),
    "one more input": (
        "trigger",
        lambda d: d[True]["workflow_dispatch"]["inputs"].update({"force": {"type": "boolean"}}),
    ),
    "cancelled runs": ("concurrency", lambda d: d["concurrency"].update({"group": "x"})),
    "secret at workflow level": (SECRET, lambda d: d.update({"env": dict(spec.KEY_ENV)})),
    "secret at job level": (
        SECRET,
        lambda d: d["jobs"]["sign"].update({"env": dict(spec.KEY_ENV)}),
    ),
    "secret on another step": (
        SECRET,
        lambda d: _named(d, "sign", "sign-inputs")["env"].update(spec.KEY_ENV),
    ),
    "App key at job level": (SECRET, lambda d: d["jobs"]["publish"].update({"env": APP})),
    "App key on another step": (
        SECRET,
        lambda d: _named(d, "publish", "open-web-pr")["env"].update(APP),
    ),
    "release key in the publish job": (
        SECRET,
        lambda d: _named(d, "publish", "publish-assets")["env"].update(spec.KEY_ENV),
    ),
    "all secrets": (
        SECRET,
        lambda d: _named(d, "build", "fetch-inputs").update(
            {"env": {"X": "${{ toJSON(secrets) }}"}}
        ),
    ),
    "inherited secrets": (SECRET, lambda d: d["jobs"]["build"].update({"secrets": "inherit"})),
    "no environment": ("environment", lambda d: d["jobs"]["sign"].pop("environment")),
    "no environment on sign-doc": (
        "environment",
        lambda d: d["jobs"]["sign-doc"].pop("environment"),
    ),
    "dropped edge": ("edges", lambda d: d["jobs"]["sign"].pop("needs")),
    "always": ("condition", lambda d: d["jobs"]["sign"].update({"if": "always()"})),
    "write scope": (
        "scope",
        lambda d: d["jobs"]["sign"]["permissions"].update({"contents": "write"}),
    ),
    "write scope on sign-doc": (
        "scope",
        lambda d: d["jobs"]["sign-doc"]["permissions"].update({"contents": "write"}),
    ),
    "app token": ("step order", lambda d: _add_step(d, "sign", spec.APP_TOKEN)),
    "release action": ("step order", lambda d: _add_step(d, "sign", "softprops/action-gh-release")),
    "token before the public check": (
        "step order",
        lambda d: _move_first(d, "publish", spec.APP_TOKEN),
    ),
    "wider App token": (
        "create-github-app-token settings",
        lambda d: _named(d, "publish", spec.APP_TOKEN)["with"].pop("repositories"),
    ),
    "wider upload": (
        "upload settings",
        lambda d: _named(d, "sign", spec.UP)["with"].update({"path": spec.TEMP}),
    ),
    "stored credentials": (
        "checkout settings",
        lambda d: _named(d, "publish", spec.CHECKOUT)["with"].pop("persist-credentials"),
    ),
    "moving tag": (
        "unpinned action",
        lambda d: _named(d, "build", spec.CHECKOUT).update({"uses": "actions/checkout@v7"}),
    ),
    "continue on error": (
        "continue-on-error",
        lambda d: d["jobs"]["build"].update({"continue-on-error": True}),
    ),
    "job environment variable": (
        "job env",
        lambda d: d["jobs"]["build"]["env"].update({"BASH_ENV": "x"}),
    ),
    "shell override": (
        "extra step key",
        lambda d: _named(d, "build", "fetch-inputs").update({"shell": "bash {0}"}),
    ),
    "extra step variable": (
        "step env",
        lambda d: _named(d, "build", "fetch-inputs").update({"env": {"X": "1"}}),
    ),
    "no key on the key step": (
        "step env",
        lambda d: _named(d, "sign", "sign-set").update({"env": {}}),
    ),
    "downloads after signing": ("step order", lambda d: _move_first(d, "sign", "sign-set")),
    "action on a command step": (
        "named action",
        lambda d: _named(d, "sign", "sign-set").update(
            {"uses": f"softprops/action-gh-release@{'a' * 40}"}
        ),
    ),
    "extra job key": ("job keys", lambda d: d["jobs"]["sign"].update({"container": "x"})),
    "release command": (
        "run commands",
        lambda d: _named(d, "sign", "sign-set").update({"run": "gh release create v1.0.0"}),
    ),
    "public check skipped": (
        "step condition",
        lambda d: _named(d, "publish", "check-published").update({"if": "false"}),
    ),
}


@pytest.mark.parametrize("seed", sorted(SEEDS))
def test_each_seeded_copy_fails_its_own_rule(seed: str) -> None:
    rule, change = SEEDS[seed]
    doc = load()
    change(doc)
    assert rule in findings(doc), seed
