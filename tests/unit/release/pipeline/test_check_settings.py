"""AT-ST1: `check-settings` over recorded answers of the GitHub API.

Each cell damages one setting of a safe repository. The command names that setting and refuses.
A 403, a 404 and an absent field are refusals too. No request leaves the process.
"""

from __future__ import annotations

import copy
from typing import Any

import pytest
from packaging_tools import release_net
from packaging_tools.verified_install import StepFailed
from tests.unit.release._rel_loader import load_rel

from decoy.distribution import release_identity

REPO = f"/repos/{release_identity.CLI_REPO}"
ENV = f"{REPO}/environments/native-release"
SECRET = "DECOY_RELEASE_KEY_PEM"
RULESETS = f"{REPO}/rulesets?per_page=100&includes_parents=true&targets=tag"
POLICIES = f"{ENV}/deployment-branch-policies?per_page=100"
REPO_SECRETS = f"{REPO}/actions/secrets?per_page=100"
ORG_SECRETS = f"{REPO}/actions/organization-secrets?per_page=100"
RULESET = f"{REPO}/rulesets/7"
FORBIDDEN = StepFailed("release_fetch_failed")


def safe() -> dict[str, Any]:
    return {
        ENV: {
            "name": "native-release",
            "can_admins_bypass": False,
            "protection_rules": [
                {
                    "type": "required_reviewers",
                    "reviewers": [{"type": "User", "reviewer": {"id": 5}}],
                },
                {"type": "branch_policy"},
            ],
            "deployment_branch_policy": {
                "protected_branches": False,
                "custom_branch_policies": True,
            },
        },
        POLICIES: {
            "total_count": 2,
            "branch_policies": [{"name": "main", "type": "branch"}, {"name": "v*", "type": "tag"}],
        },
        f"{ENV}/secrets/{SECRET}": {"name": SECRET},
        REPO_SECRETS: {"total_count": 1, "secrets": [{"name": "OTHER"}]},
        ORG_SECRETS: {"total_count": 0, "secrets": []},
        RULESETS: [{"id": 7, "target": "tag", "enforcement": "active"}],
        RULESET: {
            "id": 7,
            "target": "tag",
            "enforcement": "active",
            "conditions": {"ref_name": {"include": ["refs/tags/v*"], "exclude": []}},
            "rules": [{"type": "creation"}, {"type": "update"}, {"type": "deletion"}],
            "bypass_actors": [{"actor_id": 11, "actor_type": "User", "bypass_mode": "always"}],
        },
        f"{REPO}/immutable-releases": {"enabled": True, "enforced_by_owner": False},
    }


ARGV = ["check-settings", "--bypass-user-id", "11"]


def run(monkeypatch, capsys, answers: dict[str, Any], token: str = "t0ken") -> tuple[int, str, str]:
    asked: list[tuple[str, str | None]] = []

    def get_json(path: str, *, token: str | None = None) -> object:
        asked.append((path, token))
        found = answers.get(path)
        if isinstance(found, BaseException):
            raise found
        return copy.deepcopy(found)

    monkeypatch.setattr(release_net, "get_json", get_json)
    monkeypatch.setenv("GH_TOKEN", token)
    code = load_rel("release_pipeline").main(ARGV)
    seen = capsys.readouterr()
    assert all(sent == token and token for _, sent in asked)
    assert "t0ken" not in seen.out + seen.err
    return code, seen.out, seen.err


def test_a_safe_repository_passes(monkeypatch, capsys) -> None:
    assert run(monkeypatch, capsys, safe()) == (0, "", "")


def _set(path: str, *keys: object, value: object = None, drop: bool = False):
    def edit(answers: dict[str, Any]) -> None:
        node: Any = answers
        *walk, last = (path, *keys)
        for key in walk:
            node = node[key]
        if drop:
            del node[last]
        else:
            node[last] = value

    return edit


RULE = ("environment_reviewer", "environment_admin_bypass", "environment_refs")
CELLS = {
    "no reviewer": ("environment_reviewer", _set(ENV, "protection_rules", value=[])),
    "empty reviewers": (
        "environment_reviewer",
        _set(ENV, "protection_rules", 0, "reviewers", value=[]),
    ),
    "a reviewer without an identity": (
        "environment_reviewer",
        _set(ENV, "protection_rules", 0, "reviewers", 0, "reviewer", value={}),
    ),
    "protected branches too": (
        "environment_refs",
        _set(ENV, "deployment_branch_policy", "protected_branches", value=True),
    ),
    "a truth value as a count": (
        "organization_secret",
        _set(ORG_SECRETS, "total_count", value=False),
    ),
    "a bypass id that is not an integer": (
        "tag_ruleset",
        _set(RULESET, "bypass_actors", 0, "actor_id", value=11.0),
    ),
    "a ref count that is not an integer": (
        "environment_refs",
        _set(POLICIES, "total_count", value=2.0),
    ),
    "another bypass user": ("tag_ruleset", _set(RULESET, "bypass_actors", 0, "actor_id", value=12)),
    "bypass through pull requests": (
        "tag_ruleset",
        _set(RULESET, "bypass_actors", 0, "bypass_mode", value="pull_request"),
    ),
    "admin bypass on": ("environment_admin_bypass", _set(ENV, "can_admins_bypass", value=True)),
    "admin bypass absent": ("environment_admin_bypass", _set(ENV, "can_admins_bypass", drop=True)),
    "any ref": ("environment_refs", _set(ENV, "deployment_branch_policy", value=None)),
    "a wider ref": (
        "environment_refs",
        _set(POLICIES, "branch_policies", 0, "name", value="*"),
    ),
    "a third ref": (
        "environment_refs",
        _set(
            POLICIES,
            value={
                "total_count": 3,
                "branch_policies": [
                    {"name": "main", "type": "branch"},
                    {"name": "v*", "type": "tag"},
                    {"name": "dev", "type": "branch"},
                ],
            },
        ),
    ),
    "main as a tag": (
        "environment_refs",
        _set(POLICIES, "branch_policies", 0, "type", value="tag"),
    ),
    "no key in the environment": ("environment_key", _set(f"{ENV}/secrets/{SECRET}", value=None)),
    "a repository secret": (
        "repository_secret",
        _set(REPO_SECRETS, "secrets", 0, "name", value=SECRET),
    ),
    "a secret on a later page": (
        "repository_secret",
        _set(REPO_SECRETS, "total_count", value=101),
    ),
    "an organization secret": (
        "organization_secret",
        _set(ORG_SECRETS, value={"total_count": 1, "secrets": [{"name": SECRET.lower()}]}),
    ),
    "no ruleset": ("tag_ruleset", _set(RULESETS, value=[])),
    "ruleset disabled": ("tag_ruleset", _set(RULESET, "enforcement", value="disabled")),
    "ruleset on branches": ("tag_ruleset", _set(RULESET, "target", value="branch")),
    "another pattern": (
        "tag_ruleset",
        _set(RULESET, "conditions", "ref_name", "include", value=["refs/tags/v1*"]),
    ),
    "an excluded ref": (
        "tag_ruleset",
        _set(RULESET, "conditions", "ref_name", "exclude", value=["refs/tags/v9*"]),
    ),
    "without creation": ("tag_ruleset", _set(RULESET, "rules", 0, "type", value="deletion")),
    "without update": ("tag_ruleset", _set(RULESET, "rules", 1, "type", value="deletion")),
    "without deletion": ("tag_ruleset", _set(RULESET, "rules", 2, "type", value="update")),
    "a second bypass actor": (
        "tag_ruleset",
        _set(
            RULESET,
            "bypass_actors",
            value=[{"actor_id": 11, "actor_type": "User"}, {"actor_id": 12, "actor_type": "User"}],
        ),
    ),
    "a bypass role": ("tag_ruleset", _set(RULESET, "bypass_actors", 0, "actor_type", value="Team")),
    "nobody to bypass": ("tag_ruleset", _set(RULESET, "bypass_actors", value=[])),
    "bypass list hidden": ("tag_ruleset", _set(RULESET, "bypass_actors", drop=True)),
    "immutable releases off": (
        "immutable_releases",
        _set(f"{REPO}/immutable-releases", value=None),
    ),
    "immutable releases disabled": (
        "immutable_releases",
        _set(f"{REPO}/immutable-releases", "enabled", value=False),
    ),
}


@pytest.mark.parametrize("cell", sorted(CELLS))
def test_each_unsafe_setting_is_named_and_refused(monkeypatch, capsys, cell: str) -> None:
    name, edit = CELLS[cell]
    answers = safe()
    edit(answers)
    code, out, err = run(monkeypatch, capsys, answers)
    assert (code, out.splitlines()) == (1, [f"unsafe setting: {name}"])
    assert err.splitlines() == ["release_pipeline: release_settings_unsafe"]


NAMES_BY_PATH = {
    ENV: ["environment_reviewer", "environment_admin_bypass", "environment_refs"],
    POLICIES: ["environment_refs"],
    f"{ENV}/secrets/{SECRET}": ["environment_key"],
    REPO_SECRETS: ["repository_secret"],
    ORG_SECRETS: ["organization_secret"],
    RULESETS: ["tag_ruleset"],
    RULESET: ["tag_ruleset"],
    f"{REPO}/immutable-releases": ["immutable_releases"],
}


@pytest.mark.parametrize("answer", [FORBIDDEN, None], ids=["403", "404"])
@pytest.mark.parametrize("path", sorted(NAMES_BY_PATH))
def test_an_unreadable_setting_is_refused(monkeypatch, capsys, path: str, answer: object) -> None:
    answers = safe()
    answers[path] = answer
    code, out, _ = run(monkeypatch, capsys, answers)
    assert code == 1
    assert out.splitlines() == [f"unsafe setting: {n}" for n in NAMES_BY_PATH[path]]


def test_without_a_token_nothing_is_read(monkeypatch, capsys) -> None:
    code, out, err = run(monkeypatch, capsys, safe(), token="")
    assert (code, out) == (1, "")
    assert err.splitlines() == ["release_pipeline: release_settings_unsafe"]


def test_the_bypass_user_must_be_named(monkeypatch, capsys) -> None:
    monkeypatch.setenv("GH_TOKEN", "t0ken")
    assert load_rel("release_pipeline").main(["check-settings"]) == 2
