"""AT-W1: what `.github/workflows/release.yml` may do, read from the file itself.

A `v*` tag push builds three bundles and signs one set after approval. The run publishes nothing:
no write scope, no App token, no release. One step reads the signing key. `findings` checks the
real file, and each seeded copy must fail with its own rule.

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

from decoy.distribution import release_identity

ROOT = Path(__file__).resolve().parents[4]
WORKFLOW = ROOT / ".github" / "workflows" / "release.yml"
PIPELINE = "python scripts/release/release_pipeline.py"
LOCK_ENV = "./.github/actions/lock-env"
ALLOWED_ACTIONS = ("actions/checkout", "actions/upload-artifact", "actions/download-artifact")
PINNED = re.compile(r"([A-Za-z0-9_.-]+/[A-Za-z0-9_./-]+)@[0-9a-f]{40}")
KEY_ENV = {"DECOY_RELEASE_KEY_PEM": "${{ secrets.DECOY_RELEASE_KEY_PEM }}"}
TOKEN_ENV = {"GH_TOKEN": "${{ github.token }}"}
ADMIT = (
    f"github.repository == '{release_identity.CLI_REPO}' && !github.event.repository.fork && "
    "github.event_name == 'push' && startsWith(github.ref, 'refs/tags/v')"
)
FETCH_TAG = 'git fetch --no-tags --force origin "+refs/tags/${GITHUB_REF_NAME}:refs/tags/${GITHUB_REF_NAME}"'
LEGS = [
    {"target": "linux-x86_64", "runner": "ubuntu-24.04"},
    {"target": "linux-aarch64", "runner": "ubuntu-24.04-arm"},
    {"target": "macos-arm64", "runner": "macos-15"},
]
RUNS = {
    "preflight": [FETCH_TAG, f"{PIPELINE} preflight"],
    "build": [
        'uv pip install --python "$DECOY_VENV/bin/python" --require-hashes --only-binary :all: '
        "--no-deps -r packaging_tools/locks/build.lock",
        f'{PIPELINE} fetch-inputs --target "$TARGET" --out "$RUNNER_TEMP/inputs"',
        f'{PIPELINE} build-stage --target "$TARGET" --inputs "$RUNNER_TEMP/inputs" '
        '--out "$RUNNER_TEMP/built"',
    ],
    "sign": [
        f'{PIPELINE} sign-inputs --out "$RUNNER_TEMP/sign-inputs"',
        f'{PIPELINE} sign-set --stages "$RUNNER_TEMP/stages" --wheels "$RUNNER_TEMP/wheels" '
        '--inputs "$RUNNER_TEMP/sign-inputs" --out "$RUNNER_TEMP/release-set"',
    ],
}
CHECKOUT, UP, DOWN = (
    "actions/checkout",
    "actions/upload-artifact",
    "actions/download-artifact",
)
# Every step of every job, in order: its name, or for an unnamed step its action.
ORDER = {
    "preflight": [CHECKOUT, LOCK_ENV, "Fetch the tag again from origin", "preflight"],
    "build": [
        CHECKOUT,
        LOCK_ENV,
        "Install the build tools from their lock",
        "fetch-inputs",
        "build-stage",
        UP,
        UP,
        UP,
    ],
    "sign": [CHECKOUT, LOCK_ENV, DOWN, DOWN, "sign-inputs", "sign-set", UP, UP],
}
TEMP = "${{ runner.temp }}"
UPLOADS = {
    ("build", "stage-${{ matrix.target }}", f"{TEMP}/built/stage-${{{{ matrix.target }}}}.tar"),
    ("build", "wheel-${{ matrix.target }}", f"{TEMP}/built/*.whl"),
    (
        "build",
        "evidence-${{ matrix.target }}",
        f"{TEMP}/built/manifest.json\n{TEMP}/built/sbom.cdx.json",
    ),
    ("sign", "release-set", f"{TEMP}/release-set"),
    ("sign", "evidence-channel", f"{TEMP}/sign-inputs"),
}
DOWNLOADS = [
    {"pattern": "stage-*", "path": f"{TEMP}/stages"},
    {"pattern": "wheel-*", "path": f"{TEMP}/wheels"},
]


def load() -> dict[str, Any]:
    assert WORKFLOW.is_file(), "release.yml does not exist"
    return yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))


def _steps(doc: dict[str, Any]) -> list[tuple[str, dict[str, Any]]]:
    return [(job, step) for job, body in doc["jobs"].items() for step in body["steps"]]


def _head(doc: dict[str, Any]) -> list[str]:
    found = []
    # YAML 1.1 reads the key `on` as True.
    if doc.get(True) != {"push": {"tags": ["v*"]}}:
        found.append("trigger")
    if doc.get("permissions") != {"contents": "read"}:
        found.append("top permissions")
    if doc.get("concurrency") != {"group": "release", "cancel-in-progress": False}:
        found.append("concurrency")
    if set(doc) - {"name", True, "permissions", "concurrency", "jobs"}:
        found.append("extra top-level key")
    return found


def _jobs(doc: dict[str, Any]) -> list[str]:
    jobs = doc["jobs"]
    if list(jobs) != ["preflight", "build", "sign"]:
        return ["job ids"]
    preflight, build, sign = jobs["preflight"], jobs["build"], jobs["sign"]
    found = []
    edges = (preflight.get("needs"), build.get("needs"), sign.get("needs"))
    if edges != (None, ["preflight"], ["build"]):
        found.append("edges")
    if " ".join(str(preflight.get("if", "")).split()) != ADMIT:
        found.append("admission")
    if "if" in build or "if" in sign or any("if" in step for _, step in _steps(doc)):
        found.append("condition")
    if build.get("strategy") != {"fail-fast": False, "matrix": {"include": LEGS}}:
        found.append("matrix")
    runners = (preflight.get("runs-on"), build.get("runs-on"), sign.get("runs-on"))
    if runners != ("ubuntu-24.04", "${{ matrix.runner }}", "ubuntu-24.04"):
        found.append("runner")
    if [jobs[j].get("timeout-minutes") for j in jobs] != [10, 60, 45]:
        found.append("timeout")
    scopes = (preflight.get("permissions"), build.get("permissions"), sign.get("permissions"))
    if scopes != (None, {"contents": "read"}, {"contents": "read", "actions": "read"}):
        found.append("scope")
    environments = [jobs[j].get("environment") for j in jobs]
    if environments != [None, None, "native-release"]:
        found.append("environment")
    allowed = {"needs", "if", "strategy", "runs-on", "timeout-minutes", "permissions"}
    if any(set(body) - allowed - {"environment", "steps", "env"} for body in jobs.values()):
        found.append("extra job key")
    if "continue-on-error" in json.dumps(doc, default=str):
        found.append("continue-on-error")
    if [jobs[j].get("env") for j in jobs] != [None, {"TARGET": "${{ matrix.target }}"}, None]:
        found.append("job env")
    # A `shell`, `if` or `working-directory` on a step could hide or move a command.
    if any(set(step) - {"name", "uses", "run", "with", "env"} for _, step in _steps(doc)):
        found.append("extra step key")
    holders = [(job, s.get("name"), s["env"]) for job, s in _steps(doc) if "env" in s]
    if holders != [("sign", "sign-inputs", TOKEN_ENV), ("sign", "sign-set", KEY_ENV)]:
        found.append("step env")
    for job, body in jobs.items():
        labels = [s.get("name") or str(s.get("uses", "")).split("@")[0] for s in body["steps"]]
        if labels != ORDER[job]:
            found.append("step order")
    return found


def _actions(doc: dict[str, Any]) -> list[str]:
    found = []
    for job, step in _steps(doc):
        uses = step.get("uses")
        if uses is None or uses == LOCK_ENV:
            continue
        pinned = PINNED.fullmatch(uses)
        if pinned is None:
            found.append("unpinned action")
        elif pinned.group(1) not in ALLOWED_ACTIONS:
            found.append("unlisted action")
        elif pinned.group(1) == "actions/checkout":
            wanted = {"persist-credentials": False}
            if job in ("preflight", "sign"):
                wanted["fetch-depth"] = 0
            if step.get("with") != wanted:
                found.append("checkout")
    return found


def _secrets(doc: dict[str, Any]) -> list[str]:
    """The key is named once, in the env of the `sign-set` step, and the token once."""
    found = []
    rest = copy.deepcopy(doc)
    for job, step in _steps(rest):
        env = step.get("env")
        if (job, step.get("name"), env) == ("sign", "sign-set", KEY_ENV):
            del step["env"]
        elif (job, step.get("name"), env) == ("sign", "sign-inputs", TOKEN_ENV):
            del step["env"]
    text = json.dumps({str(k): v for k, v in rest.items()})
    if re.search(r"\bsecrets\b", text):
        found.append("secret outside the sign-set step")
    if re.search(r"github\.token|GITHUB_TOKEN", text):
        found.append("token outside the sign-inputs step")
    return found


def _work(doc: dict[str, Any]) -> list[str]:
    found = []
    for job, body in doc["jobs"].items():
        if [s["run"].strip() for s in body["steps"] if "run" in s] != RUNS.get(job):
            found.append("run commands")
    uploads = set()
    downloads = []
    for job, step in _steps(doc):
        uses, args = str(step.get("uses", "")), step.get("with") or {}
        if uses.startswith("actions/upload-artifact@"):
            uploads.add((job, args.get("name"), str(args.get("path", "")).strip()))
            if args.get("retention-days") != 90 or args.get("if-no-files-found") != "error":
                found.append("upload settings")
            if set(args) - {"name", "path", "retention-days", "if-no-files-found"}:
                found.append("upload settings")
        if uses.startswith("actions/download-artifact@"):
            downloads.append(args)
            if job != "sign":
                found.append("download")
    if uploads != UPLOADS:
        found.append("upload set")
    if downloads != DOWNLOADS:
        found.append("download")
    return found


def findings(doc: dict[str, Any]) -> list[str]:
    head = _head(doc)
    jobs = _jobs(doc)
    if "job ids" in jobs:
        return head + jobs
    return head + jobs + _actions(doc) + _secrets(doc) + _work(doc)


def test_the_real_workflow_has_no_finding() -> None:
    assert findings(load()) == []


def test_the_tag_is_fetched_from_origin_again_before_preflight() -> None:
    runs = [s["run"].strip() for s in load()["jobs"]["preflight"]["steps"] if "run" in s]
    assert runs.index(FETCH_TAG) < runs.index(f"{PIPELINE} preflight")


def _step(doc: dict[str, Any], job: str, key: str, value: str) -> dict[str, Any]:
    return next(s for s in doc["jobs"][job]["steps"] if str(s.get(key, "")).startswith(value))


def _add_step(doc: dict[str, Any], job: str, uses: str) -> None:
    doc["jobs"][job]["steps"].append({"uses": f"{uses}@{'a' * 40}"})


SEEDS = {
    "trigger": lambda d: d[True].update({"pull_request": None}),
    "secret at workflow level": lambda d: d.update({"env": dict(KEY_ENV)}),
    "secret at job level": lambda d: d["jobs"]["sign"].update({"env": dict(KEY_ENV)}),
    "secret on another step": lambda d: _step(d, "sign", "name", "sign-inputs")["env"].update(
        KEY_ENV
    ),
    "all secrets": lambda d: _step(d, "build", "run", PIPELINE).update(
        {"env": {"X": "${{ toJSON(secrets) }}"}}
    ),
    "inherited secrets": lambda d: d["jobs"]["build"].update({"secrets": "inherit"}),
    "no environment": lambda d: d["jobs"]["sign"].pop("environment"),
    "dropped edge": lambda d: d["jobs"]["sign"].pop("needs"),
    "always": lambda d: d["jobs"]["sign"].update({"if": "always()"}),
    "write scope": lambda d: d["jobs"]["sign"]["permissions"].update({"contents": "write"}),
    "app token": lambda d: _add_step(d, "sign", "actions/create-github-app-token"),
    "release action": lambda d: _add_step(d, "sign", "softprops/action-gh-release"),
    "wider upload": lambda d: _step(d, "sign", "uses", "actions/upload-artifact")["with"].update(
        {"path": TEMP}
    ),
    "moving tag": lambda d: _step(d, "build", "uses", "actions/checkout").update(
        {"uses": "actions/checkout@v7"}
    ),
    "continue on error": lambda d: d["jobs"]["build"].update({"continue-on-error": True}),
    "job environment variable": lambda d: d["jobs"]["build"]["env"].update({"BASH_ENV": "x"}),
    "shell override": lambda d: _step(d, "build", "run", PIPELINE).update({"shell": "bash {0}"}),
    "extra step variable": lambda d: _step(d, "build", "run", PIPELINE).update({"env": {"X": "1"}}),
    "no key on the key step": lambda d: _step(d, "sign", "name", "sign-set").update({"env": {}}),
    "downloads after signing": lambda d: d["jobs"]["sign"]["steps"].sort(
        key=lambda s: str(s.get("uses", "")).startswith("actions/download-artifact")
    ),
    "release command": lambda d: _step(d, "sign", "name", "sign-set").update(
        {"run": "gh release create v1.0.0"}
    ),
}
RULES = {
    "trigger": "trigger",
    "secret at workflow level": "secret outside the sign-set step",
    "secret at job level": "secret outside the sign-set step",
    "secret on another step": "secret outside the sign-set step",
    "all secrets": "secret outside the sign-set step",
    "inherited secrets": "secret outside the sign-set step",
    "no environment": "environment",
    "dropped edge": "edges",
    "always": "condition",
    "write scope": "scope",
    "app token": "unlisted action",
    "release action": "unlisted action",
    "wider upload": "upload set",
    "moving tag": "unpinned action",
    "continue on error": "continue-on-error",
    "job environment variable": "job env",
    "shell override": "extra step key",
    "extra step variable": "step env",
    "no key on the key step": "step env",
    "downloads after signing": "step order",
    "release command": "run commands",
}


@pytest.mark.parametrize("seed", sorted(SEEDS))
def test_each_seeded_copy_fails_its_own_rule(seed: str) -> None:
    doc = load()
    SEEDS[seed](doc)
    assert RULES[seed] in findings(doc), seed
