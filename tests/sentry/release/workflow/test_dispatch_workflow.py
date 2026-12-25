"""AT-W5: which job of `release.yml` runs, for every trigger and outcome.

The `needs` and `if` of the real file go through `_expressions.simulate`, which follows the GitHub
rule that a plain condition is false when any job above it was skipped. `verify-set` is skipped in
two of the three modes, so that rule decides whether a re-sign or a rollback can finish.
"""

from __future__ import annotations

import copy
import json
import re
from typing import Any

import pytest
import yaml
from tests.sentry.release.workflow import _expressions as ex
from tests.sentry.release.workflow import _release_spec as spec
from tests.sentry.release.workflow.test_release_workflow import ROOT, load

from decoy.distribution import release_identity

MODES = ("publish", "resign", "rollback")
TAG_JOBS = {"preflight", "build", "sign"}
ALL_MODES = {"admit", "prepare", "sign-doc", "publish"}
CHANGED = {"prepare": {"changed": "true"}}
UNCHANGED = {"prepare": {"changed": "false"}}


def _context(event: str, ref: str, mode: str = "", repo: str = release_identity.CLI_REPO) -> dict:
    fork = repo != release_identity.CLI_REPO
    github = {
        "repository": repo,
        "event_name": event,
        "ref": ref,
        "event": {"repository": {"fork": fork}},
    }
    return {"github": github, "inputs": {"mode": mode}}


def _dispatch(mode: str) -> dict:
    return _context("workflow_dispatch", "refs/heads/main", mode)


def _ran(doc: dict[str, Any], context: dict, **over: object) -> set[str]:
    over.setdefault("outputs", CHANGED)
    return {job for job, result in ex.simulate(doc, context, **over).items() if result != "skipped"}


EXPECTED = {
    "tag": (_context("push", "refs/tags/v1.0.0"), TAG_JOBS),
    "publish": (_dispatch("publish"), ALL_MODES | {"verify-set"}),
    "resign": (_dispatch("resign"), ALL_MODES),
    "rollback": (_dispatch("rollback"), ALL_MODES),
}


@pytest.mark.parametrize("trigger", sorted(EXPECTED))
def test_each_trigger_runs_its_own_jobs(trigger: str) -> None:
    context, wanted = EXPECTED[trigger]
    assert _ran(load(), context) == wanted


def test_a_resign_that_is_not_due_ends_at_prepare() -> None:
    results = ex.simulate(load(), _dispatch("resign"), outputs=UNCHANGED)
    assert {j for j, r in results.items() if r == "success"} == {"admit", "prepare"}
    assert "failure" not in results.values()


@pytest.mark.parametrize(
    "context",
    [
        _context("pull_request", "refs/pull/7/merge"),
        _context("schedule", "refs/heads/main"),
        _context("push", "refs/heads/main"),
        _context("workflow_dispatch", "refs/heads/side", "publish"),
        _context("workflow_dispatch", "refs/tags/v1.0.0", "publish"),
        _context("push", "refs/tags/v1.0.0", repo="someone/decoy"),
        _context("workflow_dispatch", "refs/heads/main", "publish", repo="someone/decoy"),
    ],
    ids=["pr", "schedule", "main", "side-branch", "dispatch-tag", "fork-tag", "fork-dispatch"],
)
def test_no_other_event_admits_a_job(context: dict) -> None:
    assert _ran(load(), context) == set()


@pytest.mark.parametrize("mode", MODES)
@pytest.mark.parametrize("state", ["failure", "cancelled"])
@pytest.mark.parametrize("job", ["admit", "verify-set", "prepare", "sign-doc"])
def test_a_job_that_did_not_succeed_stops_every_later_job(mode: str, state: str, job: str) -> None:
    ran = _ran(load(), _dispatch(mode), outcomes={job: state})
    if job not in EXPECTED[mode][1]:
        assert ran == EXPECTED[mode][1]
        return
    order = list(spec.JOBS)
    assert ran == {j for j in EXPECTED[mode][1] if order.index(j) <= order.index(job)}


@pytest.mark.parametrize("mode", MODES)
def test_a_cancelled_run_starts_nothing_past_admission(mode: str) -> None:
    assert _ran(load(), _dispatch(mode), cancelled=True) <= {"admit"}


# Each seed changes one condition of the real file, and the table above must notice.
SEEDS = {
    "no skipped branch": (
        "prepare",
        " || (inputs.mode != 'publish' && needs.verify-set.result == 'skipped')",
        "",
    ),
    "failure accepted": (
        "prepare",
        "needs.verify-set.result == 'success'",
        "needs.verify-set.result != 'skipped'",
    ),
    "plain condition": ("sign-doc", "!cancelled() && ", ""),
    "no-op is signed": ("sign-doc", " && needs.prepare.outputs.changed == 'true'", ""),
    "unsigned document": ("publish", " && needs.sign-doc.result == 'success'", ""),
}


def _table(doc: dict[str, Any]) -> list[set[str]]:
    rows = [_ran(doc, context) for context, _ in EXPECTED.values()]
    rows.append(_ran(doc, _dispatch("resign"), outputs=UNCHANGED))
    for mode in MODES:
        for job in ("admit", "verify-set", "prepare", "sign-doc"):
            rows.append(_ran(doc, _dispatch(mode), outcomes={job: "failure"}))
    return rows


@pytest.mark.parametrize("seed", sorted(SEEDS))
def test_a_weaker_condition_changes_the_table(seed: str) -> None:
    job, old, new = SEEDS[seed]
    doc = load()
    condition = " ".join(doc["jobs"][job]["if"].split())
    assert old in condition
    weaker = copy.deepcopy(doc)
    weaker["jobs"][job]["if"] = condition.replace(old, new)
    assert _table(weaker) != _table(doc)


def test_one_job_can_write_and_it_needs_an_approval() -> None:
    jobs = load()["jobs"]
    writers = {j for j, body in jobs.items() if "write" in json.dumps(body.get("permissions", {}))}
    assert writers == {"publish"}
    assert jobs["publish"]["permissions"] == {"contents": "write", "actions": "read"}
    held = {job for job, body in jobs.items() if body.get("environment") == "native-release"}
    assert held == {"sign", "sign-doc", "publish"}


def test_no_command_holds_an_expression() -> None:
    """An input inside `run:` would be shell text. Inputs arrive as environment variables."""
    for job, body in load()["jobs"].items():
        for step in body["steps"]:
            assert "${{" not in step.get("run", ""), job


def test_every_action_is_pinned_to_a_commit() -> None:
    for name in ("release.yml", "channel-watch.yml"):
        text = (ROOT / ".github" / "workflows" / name).read_text(encoding="utf-8")
        for uses in re.findall(r"uses: (\S+)", text):
            assert uses == spec.LOCK_ENV or re.fullmatch(r"[\w./-]+@[0-9a-f]{40}", uses), uses


def test_the_channel_watch_only_reads() -> None:
    path = ROOT / ".github" / "workflows" / "channel-watch.yml"
    assert path.is_file(), "channel-watch.yml does not exist"
    text = path.read_text(encoding="utf-8")
    doc = yaml.safe_load(text)
    assert set(doc[True]) == {"schedule"}
    (entry,) = doc[True]["schedule"]
    assert entry["cron"].split()[2:] == ["*", "*", "*"], "the watch is daily"
    assert doc["permissions"] == {"contents": "read"}
    assert "secrets" not in text and "continue-on-error" not in text
    limits = {}
    for job, body in doc["jobs"].items():
        assert set(body) == {"runs-on", "timeout-minutes", "steps"}, job
        checkout, lock, watch = body["steps"]
        assert checkout["with"] == {"fetch-depth": 0, "persist-credentials": False}
        assert lock == {"uses": spec.LOCK_ENV}
        assert watch["env"] == spec.TOKEN_ENV
        limits[job] = watch["run"]
    command = f"{spec.PIPELINE} check-channel --fail-below"
    # Less than 17 days is due. Ten days or less is an alarm: less than 10 days and one second.
    assert limits == {"due": f"{command} 17d", "alarm": f"{command} 10d1s"}


@pytest.mark.parametrize(
    ("text", "value"),
    [
        ("'a' == 'A'", True),
        ("!cancelled() && x.y == 'v'", True),
        ("x.none || 'other'", "other"),
        ("(x.y != 'v' || true_()) && 'end'", "end"),
        ("startsWith(x.y, 'V')", True),
    ],
)
def test_the_reader_follows_the_github_rules(text: str, value: object) -> None:
    functions = {"cancelled": lambda: False, "true_": lambda: True}
    assert ex.evaluate(text, {"x": {"y": "v"}}, functions) == value


@pytest.mark.parametrize("text", ["x.y =~ 'v'", "'a' 'b'", "(x.y", "nope.y"])
def test_the_reader_refuses_what_it_does_not_know(text: str) -> None:
    with pytest.raises((ValueError, KeyError, IndexError)):
        ex.evaluate(text, {"x": {"y": "v"}})
