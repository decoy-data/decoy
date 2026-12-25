"""`check-settings`: are the live repository settings the ones a release relies on?

The workflow file cannot show them, so an operator runs this with their own `gh` token:
`GH_TOKEN=$(gh auth token) python scripts/release/release_pipeline.py check-settings`.
It prints one line per unsafe setting and refuses when there is any. A setting that cannot be
read, a 403, a 404 or an absent field included, is unsafe. It changes nothing.
"""

from __future__ import annotations

import argparse
import os
from collections.abc import Callable
from typing import Any

from packaging_tools import release_net
from packaging_tools.verified_install import StepFailed

from decoy.distribution import release_identity

ENVIRONMENT = "native-release"
SECRET = "DECOY_RELEASE_KEY_PEM"
TAG_PATTERN = "refs/tags/v*"
_ENV = f"/environments/{ENVIRONMENT}"
_Read = Callable[[str], Any]


def add_arguments(parser: argparse.ArgumentParser) -> None:
    """No options: the repository is the CLI repository and the token is `GH_TOKEN`."""


def _reviewer(read: _Read) -> bool:
    rules = read(_ENV)["protection_rules"]
    return any(r["type"] == "required_reviewers" and r["reviewers"] for r in rules)


def _no_admin_bypass(read: _Read) -> bool:
    return read(_ENV)["can_admins_bypass"] is False


def _refs(read: _Read) -> bool:
    """Exactly the branch `main` and the tags `v*` may deploy."""
    if read(_ENV)["deployment_branch_policy"]["custom_branch_policies"] is not True:
        return False
    listed = read(f"{_ENV}/deployment-branch-policies?per_page=100")
    found = sorted((p["name"], p["type"]) for p in listed["branch_policies"])
    return listed["total_count"] == 2 and found == [("main", "branch"), ("v*", "tag")]


def _environment_key(read: _Read) -> bool:
    return read(f"{_ENV}/secrets/{SECRET}")["name"] == SECRET


def _absent_from(path: str) -> Callable[[_Read], bool]:
    def check(read: _Read) -> bool:
        listed = read(f"{path}?per_page=100")
        # GitHub secret names do not differ by case.
        names = [s["name"].upper() for s in listed["secrets"]]
        # One page only, so a list that was cut off proves nothing.
        return listed["total_count"] == len(names) and SECRET not in names

    return check


def _protects_tags(rule: Any) -> bool:
    ref = rule["conditions"]["ref_name"]
    actors = rule["bypass_actors"]
    return (
        rule["target"] == "tag"
        and rule["enforcement"] == "active"
        and TAG_PATTERN in ref["include"]
        and ref["exclude"] == []
        and {r["type"] for r in rule["rules"]} >= {"creation", "update", "deletion"}
        and [a["actor_type"] for a in actors] == ["User"]
        and type(actors[0]["actor_id"]) is int
    )


def _tag_ruleset(read: _Read) -> bool:
    """One active ruleset on `v*` blocks creation, update and deletion for all but one user."""
    listed = read("/rulesets?per_page=100&includes_parents=true&targets=tag")
    return any(
        _protects_tags(read(f"/rulesets/{int(entry['id'])}"))
        for entry in listed
        if entry["target"] == "tag" and entry["enforcement"] == "active"
    )


def _immutable(read: _Read) -> bool:
    return read("/immutable-releases")["enabled"] is True


CHECKS: tuple[tuple[str, Callable[[_Read], bool]], ...] = (
    ("environment_reviewer", _reviewer),
    ("environment_admin_bypass", _no_admin_bypass),
    ("environment_refs", _refs),
    ("environment_key", _environment_key),
    ("repository_secret", _absent_from("/actions/secrets")),
    ("organization_secret", _absent_from("/actions/organization-secrets")),
    ("tag_ruleset", _tag_ruleset),
    ("immutable_releases", _immutable),
)


def _safe(check: Callable[[_Read], bool], read: _Read) -> bool:
    try:
        return check(read)
    except (StepFailed, KeyError, TypeError, ValueError, AttributeError, IndexError):
        return False


def run(args: argparse.Namespace) -> int:
    token = os.environ.get("GH_TOKEN", "")
    if not token:
        raise StepFailed("release_settings_unsafe")

    def read(path: str) -> Any:
        # A 404 is None, which every check fails on.
        return release_net.get_json(f"/repos/{release_identity.CLI_REPO}{path}", token=token)

    unsafe = [name for name, check in CHECKS if not _safe(check, read)]
    for name in unsafe:
        print(f"unsafe setting: {name}")
    if unsafe:
        raise StepFailed("release_settings_unsafe")
    return 0
