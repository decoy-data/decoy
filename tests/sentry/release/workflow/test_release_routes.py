"""AT-W4: every job of `release.yml` installs through its registered route, and the one `uv pip
install` form the lock scanner accepts for the build tools is exact."""

from __future__ import annotations

import copy
from pathlib import Path
from typing import Any

import pytest
import yaml
from tests.sentry._ci_lock_scan import load_policy, scan_workflow

ROOT = Path(__file__).resolve().parents[4]
WORKFLOW = ROOT / ".github" / "workflows" / "release.yml"
POLICY = load_policy()
GATES = {
    "preflight": ["lock-env"],
    "build": ["lock-env", "release-locks"],
    "sign": ["lock-env"],
    "admit": ["lock-env"],
    "verify-set": ["lock-env"],
    "prepare": ["lock-env"],
    "sign-doc": ["lock-env"],
    "publish": ["lock-env"],
}
LOCK = "packaging_tools/locks/build.lock"
PYTHON = '"$DECOY_VENV/bin/python"'
INSTALL = (
    f"uv pip install --python {PYTHON} --require-hashes --only-binary :all: --no-deps -r {LOCK}"
)


def load() -> dict[str, Any]:
    assert WORKFLOW.is_file(), "release.yml does not exist"
    return yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))


def scan(doc: dict[str, Any], policy: dict[str, Any] = POLICY) -> list[str]:
    return scan_workflow(doc, policy=policy, name="release.yml")


def _routes(policy: dict[str, Any]) -> dict[str, list[str]]:
    return {r["job"]: r["gates"] for r in policy["route"] if r["workflow"] == "release.yml"}


def test_the_job_set_equals_the_route_set() -> None:
    assert _routes(POLICY) == GATES
    assert set(load()["jobs"]) == set(_routes(POLICY))
    assert "scripts/release/release_pipeline.py" in POLICY["consumers"]


def test_the_real_workflow_is_clean() -> None:
    assert scan(load()) == []


@pytest.mark.parametrize("job", sorted(GATES))
def test_a_job_without_its_route_is_found(job: str) -> None:
    policy = copy.deepcopy(POLICY)
    policy["route"] = [
        r for r in policy["route"] if (r["workflow"], r["job"]) != ("release.yml", job)
    ]
    assert any("no install route" in f for f in scan(load(), policy))


def test_the_build_lock_precedes_the_first_command() -> None:
    doc = load()
    steps = doc["jobs"]["build"]["steps"]
    install = next(i for i, s in enumerate(steps) if str(s.get("run", "")).startswith("uv pip"))
    steps.insert(install + 1, steps.pop(install))  # now after `fetch-inputs`
    assert any("before release-locks" in f for f in scan(doc))


def _job(run: str) -> dict[str, Any]:
    return {
        "jobs": {
            "build": {
                "steps": [
                    {"uses": "./.github/actions/lock-env"},
                    {"run": run},
                    {"run": "python scripts/release/release_pipeline.py fetch-inputs"},
                ]
            }
        }
    }


def test_the_exact_uv_form_earns_the_gate() -> None:
    assert scan(_job(INSTALL)) == []


@pytest.mark.parametrize(
    ("label", "run"),
    [
        ("another interpreter", INSTALL.replace(PYTHON, '"$RUNNER_TEMP/other/bin/python"')),
        ("a bare interpreter", INSTALL.replace(PYTHON, "python")),
        ("a single-quoted variable", INSTALL.replace(PYTHON, "'$DECOY_VENV/bin/python'")),
        ("no interpreter", INSTALL.replace(f"--python {PYTHON} ", "")),
        ("an extra flag", INSTALL + " --no-cache"),
        ("a global option", INSTALL.replace("uv pip", "uv -q pip")),
        ("a second interpreter", INSTALL + " --python /tmp/python"),
        ("a download", INSTALL.replace("pip install", "pip download")),
        ("a runtime lock", INSTALL.replace("build.lock", "runtime-linux-x86_64.lock")),
        ("masked", INSTALL + " || true"),
        ("an environment prefix", "DECOY_VENV=/tmp/v " + INSTALL),
    ],
)
def test_another_uv_form_earns_no_credit(label: str, run: str) -> None:
    assert any("before release-locks" in f for f in scan(_job(run))), label
