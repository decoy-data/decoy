"""AT-B3: the dispatch jobs of `release.yml`, end to end, one mode at a time."""

from __future__ import annotations

import datetime as dt
import json
from pathlib import Path

import pytest
from packaging_tools import candidate, channel_document
from tests.unit.release._rel_loader import load_rel
from tests.unit.release._sign_fixture import private_pem
from tests.unit.release.pipeline._channel_fixture import NOW, write_channel
from tests.unit.release.pipeline._web_fixture import CHANNEL, INSTALLER
from tests.unit.release.pipeline.dispatch import _runner as runner
from tests.unit.release.pipeline.documents import _doc_fixture as fix

BRANCH = "release/cli-{mode}-777-{attempt}"


@pytest.fixture
def key_loads(monkeypatch) -> list[int]:
    loads: list[int] = []
    real = fix.rel_key.release_key

    def counted():
        loads.append(1)
        return real()

    monkeypatch.setattr(fix.rel_key, "release_key", counted)
    return loads


def _world(release_pins, tmp_path, monkeypatch, *, run_age: dt.timedelta = dt.timedelta(hours=1)):
    """1.0.0 is published and live. The tag run of 1.0.1 has ended and is not published."""
    created = NOW - run_age
    head = fix.make_checkout(tmp_path, monkeypatch, tags=("v1.0.0", "v1.0.1"))
    fix.git(tmp_path / "checkout", "update-ref", "refs/remotes/origin/main", "HEAD")
    old = fix.make_release(tmp_path / "old", release_pins, version="1.0.0")
    live = fix.live_bytes(fix.sealed_of(old), age_days=20)
    prior = fix.live_of(live, release_pins.k1)
    new = fix.make_release(
        tmp_path / "new", release_pins, version="1.0.1", prior=prior.prior, created=created
    )
    host = runner.Host(tmp_path, monkeypatch, release_pins.k1)
    host.tag("1.0.0")
    host.tag("1.0.1")
    host.publish(old)
    host.live = live
    host.answer = fix.run_answer(head, version="1.0.1", created=created)
    fix.write_artifacts(new, tmp_path / "art", live=prior, created=created)
    run = runner.Run(tmp_path, monkeypatch, host, private_pem(release_pins.k1))
    run.head = head
    return run, old, new


@pytest.fixture
def world(release_pins, tmp_path, monkeypatch, key_loads):
    return _world(release_pins, tmp_path, monkeypatch)


def _publish(run, new, **over: str) -> dict[str, str]:
    given = {"version": "1.0.1", "run_id": str(fix.RUN_ID), "sums_sha256": runner.sums(new)}
    return run.dispatch("publish", **(given | over))


def _succeeded(run) -> set[str]:
    return {job for job, result in run.results.items() if result == "success"}


def _no_secret(run) -> None:
    """No key and no token is in the output of a command or in an artifact."""
    text = run.stdout + run.stderr
    for folder in run.tmp.glob("artifacts-*"):
        text += fix.tree_text(folder)
    for secret in (runner.WEB_TOKEN, runner.JOB_TOKEN, "PRIVATE KEY"):
        assert secret not in text


def _served(run, mode: str, sealed: bytes) -> dict:
    """The channel files on the branch of this run, checked as a set against ``sealed``."""
    files = run.site_files(BRANCH.format(mode=mode, attempt=run.attempt))
    folder = run.tmp / f"served-{run.attempt}"
    folder.mkdir()
    for name in CHANNEL:
        (folder / name).write_bytes(files[name])
    channel_document.check_channel_files(folder, sealed=sealed)
    return json.loads(files["version.json"])


def test_publish_goes_from_the_tag_run_to_a_pull_request(world, key_loads) -> None:
    run, _old, new = world
    before = runner.serial(run.host.live)
    _publish(run, new)
    assert _succeeded(run) == {"admit", "verify-set", "prepare", "sign-doc", "publish"}, run.stderr
    release = run.host.releases()[-1]
    assert (release["tag"], release["draft"], len(release["assets"])) == ("v1.0.1", False, 36)
    document = _served(run, "publish", fix.sealed_of(new))
    assert document["latest"] == "1.0.1" and document["serial"] > before
    files = run.site_files(BRANCH.format(mode="publish", attempt=1))
    assert {n: files[n] for n in INSTALLER} == {n: new.path(n).read_bytes() for n in INSTALLER}
    (call,) = run.pull_requests()
    assert f"Version: 1.0.1\nSerial: {document['serial']}\n" in call[call.index("--body") + 1]
    assert key_loads == [1]
    assert set(run.artifacts) == {
        "verified-inventory",
        "release-evidence",
        "doc-inputs",
        "channel-files",
    }
    _no_secret(run)


def test_the_order_of_a_publish(world) -> None:
    run, _old, new = world
    _publish(run, new)
    events = run.host.events
    token = events.index("actions/create-github-app-token")
    public = [i for i, event in enumerate(events) if event == "public"]
    assert len(public) == 36 and max(public) < token, "the public check comes before the App token"
    assert "live" in events[events.index("open-web-pr") :], "the live document is read again"
    # decoy-web is cloned just before the command that needs its current main.
    assert run.steps[-2:] == [("publish", "actions/checkout"), ("publish", "open-web-pr")]


@pytest.mark.parametrize("mode", ["resign", "rollback"])
def test_the_other_modes_change_four_files(world, key_loads, mode: str) -> None:
    run, old, new = world
    run.host.publish(new)
    run.host.live = fix.live_bytes(fix.sealed_of(new), age_days=20)
    run.dispatch(mode, **({"version": "1.0.0"} if mode == "rollback" else {}))
    assert _succeeded(run) == {"admit", "prepare", "sign-doc", "publish"}, run.stderr
    target = old if mode == "rollback" else new
    document = _served(run, mode, fix.sealed_of(target))
    assert document["yanked"] == (["1.0.1"] if mode == "rollback" else [])
    files = run.site_files(BRANCH.format(mode=mode, attempt=1))
    assert files["install.sh"] == b"old installer\n"
    assert run.commands["check-published"][2] == target.version
    ran = [name for job, name in run.steps if job == "publish"]
    assert "publish-assets" not in ran and "check-published" in ran
    assert key_loads == [1] and len(run.pull_requests()) == 1
    _no_secret(run)


def test_a_resign_that_is_not_due_ends_green_with_no_approval(world, key_loads) -> None:
    run, _old, _new = world
    run.host.live = fix.live_bytes(fix.sealed_of(_old), age_days=5)
    run.dispatch("resign")
    assert run.results["prepare"] == "success"
    assert run.results["sign-doc"] == run.results["publish"] == "skipped"
    assert key_loads == [] and run.branches() == set() and run.pull_requests() == []


def _advance(run, old) -> None:
    """The website pull request of another run is merged: a newer document is live."""
    run.host.live = fix.live_bytes(
        fix.sealed_of(old), age_days=1, serial=runner.serial(run.host.live) + 1
    )


def _is_refused_as_moved(run) -> None:
    assert run.results["publish"] == "failure"
    assert run.stderr == "release_pipeline: publish_version_refused\n"
    assert run.branches() == set() and run.pull_requests() == []


def test_a_live_document_that_moved_opens_nothing(world) -> None:
    run, old, new = world
    run.before["open-web-pr"] = lambda: _advance(run, old)
    _publish(run, new)
    _is_refused_as_moved(run)


def test_a_document_that_moved_during_the_approval_gets_no_write(world) -> None:
    run, old, new = world
    run.before["publish-assets"] = lambda: _advance(run, old)
    _publish(run, new)
    _is_refused_as_moved(run)
    assert [r["tag"] for r in run.host.releases()] == ["v1.0.0"]
    assert "actions/create-github-app-token" not in run.host.events


def test_a_document_that_moved_during_the_read_back_seals_nothing(world, monkeypatch) -> None:
    run, old, new = world
    adapter = load_rel("_rel_github").GitHubHost
    read, moved = adapter.read_origin, []

    def read_origin(self, version: str, name: str) -> bytes:
        if not moved:
            moved.append(name)
            _advance(run, old)
        return read(self, version, name)

    monkeypatch.setattr(adapter, "read_origin", read_origin)
    _publish(run, new)
    _is_refused_as_moved(run)
    release = run.host.releases()[-1]
    assert (release["tag"], release["draft"], len(release["assets"])) == ("v1.0.1", True, 36)


@pytest.mark.parametrize(("extra", "passes"), [(-600, True), (600, False)], ids=["under", "over"])
def test_a_tag_run_older_than_sixty_days_gets_no_write(
    release_pins, tmp_path, monkeypatch, key_loads, extra: int, passes: bool
) -> None:
    """GitHub keeps the files of the run for 90 days, so 30 are left for a second attempt."""
    age = dt.timedelta(days=60, seconds=extra)
    run, _old, new = _world(release_pins, tmp_path, monkeypatch, run_age=age)
    _publish(run, new)
    if passes:
        assert run.results["publish"] == "success", run.stderr
        return
    assert run.results["publish"] == "failure"
    assert run.stderr == "release_pipeline: publish_run_too_old\n"
    assert [r["tag"] for r in run.host.releases()] == ["v1.0.0"]
    assert "actions/create-github-app-token" not in run.host.events


def test_a_sealed_release_is_finished_at_any_age(
    release_pins, tmp_path, monkeypatch, key_loads
) -> None:
    age = dt.timedelta(days=80)
    run, _old, new = _world(release_pins, tmp_path, monkeypatch, run_age=age)
    run.host.publish(new)
    _publish(run, new)
    assert run.results["publish"] == "success", run.stderr
    assert len(run.pull_requests()) == 1


def test_a_failed_pull_request_removes_the_branch_and_a_second_run_completes(world) -> None:
    run, _old, new = world
    good = (run.web.bin / "gh-pr").read_text(encoding="utf-8")
    failing = good.replace("sys.exit(0)", "sys.exit(sys.argv[2] == 'create')")
    assert failing != good
    (run.web.bin / "gh-pr").write_text(failing, encoding="utf-8")
    _publish(run, new)
    assert run.results["publish"] == "failure"
    assert run.steps[-1] == ("publish", "web-cleanup")
    assert run.branches() == set()
    (run.web.bin / "gh-pr").write_text(good, encoding="utf-8")
    run.host.events.clear()
    _publish(run, new)
    assert run.results["publish"] == "success", run.stderr
    assert run.branches() == {BRANCH.format(mode="publish", attempt=2)}


def test_no_cleanup_runs_when_nothing_was_pushed(world) -> None:
    run, _old, new = world
    run.tamper["publish"] = lambda temp: (temp / "release-set" / "install.sh").write_bytes(b"x")
    _publish(run, new)
    assert run.results["publish"] == "failure"
    assert ("publish", "web-cleanup") not in run.steps


def _other_inventory(temp: Path) -> None:
    path = next(temp.rglob("inventory.json"))
    data = json.loads(path.read_bytes())
    data["files"]["install.sh"] = "0" * 64
    path.write_text(json.dumps(data, sort_keys=True, separators=(",", ":")), encoding="utf-8")


def _no_sshsig(temp: Path) -> None:
    (temp / "channel-files" / "version.json.sshsig").unlink()


def test_another_genuine_document_of_the_release_is_not_published(world, release_pins) -> None:
    """Signed with the real key and right for the sealed set, but not the one this run signed: a
    rollback could lose its new yank that way."""
    run, _old, new = world

    def other(temp: Path) -> None:
        folder = temp / "channel-files"
        write_channel(folder, fix.live_bytes(fix.sealed_of(new)), release_pins.k1)
        channel_document.check_channel_files(folder, sealed=fix.sealed_of(new))

    run.tamper["publish"] = other
    _publish(run, new)
    assert run.results["publish"] == "failure"
    assert run.stderr == "release_pipeline: channel_document_mismatch\n"
    assert [r["tag"] for r in run.host.releases()] == ["v1.0.0"]


def test_a_missing_channel_file_stops_before_the_first_write(world) -> None:
    run, _old, new = world
    run.tamper["publish"] = _no_sshsig
    _publish(run, new)
    assert run.results["publish"] == "failure"
    assert [r["tag"] for r in run.host.releases()] == ["v1.0.0"]
    assert "actions/create-github-app-token" not in run.host.events


def test_a_pull_request_whose_answer_was_lost_keeps_its_branch(world) -> None:
    """GitHub opened it, and `gh` failed after that. A delete of the branch would close it."""
    run, _old, new = world
    program = run.web.bin / "gh-pr"
    text = program.read_text(encoding="utf-8")
    lost = text.replace("'[]'", "'[{\"number\": 7}]'").replace(
        "sys.exit(0)", "sys.exit(sys.argv[2] == 'create')"
    )
    assert "number" in lost.split("if sys.argv")[0]
    program.write_text(lost, encoding="utf-8")
    _publish(run, new)
    assert run.results["publish"] == "failure"
    assert run.steps[-1] == ("publish", "web-cleanup")
    assert run.branches() == {BRANCH.format(mode="publish", attempt=1)}


def _no_sealed_document(temp: Path) -> None:
    next(
        p for p in temp.rglob("version.json") if p.parent.name in ("verified", "doc-inputs")
    ).unlink()


@pytest.mark.parametrize("change", [_other_inventory, _no_sealed_document])
@pytest.mark.parametrize("job", ["prepare", "sign-doc", "publish"])
def test_a_substituted_or_missing_input_stops_the_job_it_reaches(
    world, key_loads, job: str, change
) -> None:
    """Before the key, before an upload or the seal, and before the App token or a branch."""
    run, _old, new = world
    run.tamper[job] = change
    _publish(run, new)
    assert run.results[job] == "failure"
    assert key_loads == ([1] if job == "publish" else [])
    assert run.branches() == set() and run.pull_requests() == []
    assert [r["tag"] for r in run.host.releases()] == ["v1.0.0"]
    assert "actions/create-github-app-token" not in run.host.events


@pytest.mark.parametrize("change", [_other_inventory, _no_sealed_document])
def test_a_rollback_checks_its_inputs_before_the_app_token(world, change) -> None:
    run, _old, new = world
    run.host.publish(new)
    run.host.live = fix.live_bytes(fix.sealed_of(new), age_days=20)
    run.tamper["publish"] = change
    run.dispatch("rollback", version="1.0.0")
    assert run.results["publish"] == "failure"
    assert run.steps[-1] == ("publish", "check-published")


def test_a_release_set_that_changed_reaches_no_host(world) -> None:
    run, _old, new = world
    run.tamper["publish"] = lambda temp: (temp / "release-set" / "install.sh").write_bytes(b"x")
    _publish(run, new)
    assert run.results["publish"] == "failure"
    assert [r["tag"] for r in run.host.releases()] == ["v1.0.0"]


def test_another_digest_than_the_approved_one_stops_at_the_check(world, key_loads) -> None:
    run, _old, new = world
    _publish(run, new, sums_sha256="0" * 64)
    assert run.results["verify-set"] == "failure"
    assert run.results["prepare"] == "skipped"
    assert run.stderr == "release_pipeline: run_identity_mismatch\n"
    assert key_loads == [] and [r["tag"] for r in run.host.releases()] == ["v1.0.0"]


def test_an_input_that_is_shell_text_is_one_argument(world, tmp_path) -> None:
    """The value reaches the command as it was typed, and the command refuses it."""
    run, _old, _new = world
    marker = tmp_path / "ran"
    run.dispatch("rollback", version=f'1.0.0"; touch {marker}; "$(touch {marker})')
    assert run.results["admit"] == "failure" and not marker.exists()
    assert set(run.results.values()) == {"failure", "skipped"}


def test_a_prerelease_is_never_published(release_pins, tmp_path, monkeypatch, key_loads) -> None:
    head = fix.make_checkout(tmp_path, monkeypatch, tags=("v1.0.0rc1",))
    fix.git(tmp_path / "checkout", "update-ref", "refs/remotes/origin/main", "HEAD")
    rc = fix.make_release(tmp_path / "rc", release_pins, version="1.0.0rc1")
    host = runner.Host(tmp_path, monkeypatch, release_pins.k1)
    host.answer = fix.run_answer(head, version="1.0.0rc1")
    fix.write_artifacts(rc, tmp_path / "art")
    run = runner.Run(tmp_path, monkeypatch, host, private_pem(release_pins.k1))
    run.head = head
    _publish(run, rc, version="1.0.0rc1")
    assert run.results["verify-set"] == "success", run.stderr
    assert run.results["prepare"] == "failure"
    assert run.stderr == "release_pipeline: publish_prerelease_refused\n"
    assert key_loads == [] and host.releases() == []


def _first(release_pins, tmp_path, monkeypatch, version: str):
    """No release and no live document, and the signed set of ``version``."""
    head = fix.make_checkout(tmp_path, monkeypatch, tags=(f"v{version}",))
    fix.git(tmp_path / "checkout", "update-ref", "refs/remotes/origin/main", "HEAD")
    first = fix.make_release(tmp_path / "first", release_pins, version=version)
    host = runner.Host(tmp_path, monkeypatch, release_pins.k1)
    host.tag(version)
    host.answer = fix.run_answer(head, version=version)
    run = runner.Run(tmp_path, monkeypatch, host, private_pem(release_pins.k1))
    run.head = head
    return run, first


@pytest.mark.parametrize("version", ["1.0.0", "1.0.1"])
def test_the_first_release_needs_no_live_document(
    release_pins, tmp_path, monkeypatch, key_loads, version: str
) -> None:
    """1.0.1 is the replacement of a 1.0.0 that never went live. Its release commit names it as
    `first_release`, and nothing else changes."""
    if version != "1.0.0":
        text = channel_document.RELEASE_INPUTS.read_text(encoding="utf-8")
        changed = text.replace('first_release = "1.0.0"', f'first_release = "{version}"')
        assert changed != text
        path = tmp_path / "release_inputs.toml"
        path.write_text(changed, encoding="utf-8")
        monkeypatch.setattr(channel_document, "RELEASE_INPUTS", path)
    run, first = _first(release_pins, tmp_path, monkeypatch, version)
    fix.write_artifacts(first, tmp_path / "art")
    _publish(run, first, version=version)
    assert run.results["publish"] == "success", run.stderr
    assert candidate.SUMS_NAME in [a["name"] for a in run.host.releases()[0]["assets"]]
    assert key_loads == [1] and len(run.pull_requests()) == 1


def test_a_replacement_that_is_not_named_first_release_is_refused(
    release_pins, tmp_path, monkeypatch, key_loads
) -> None:
    """The tag run refuses it before it signs, and so does the dispatch."""
    _run, first = _first(release_pins, tmp_path, monkeypatch, "1.0.1")
    with pytest.raises(ValueError, match="channel_unreadable"):
        fix.write_artifacts(first, tmp_path / "art")
    inventory, digest = fix.inventory_of(first, tmp_path / "verified.json")
    argv = ["sign-doc-inputs", "--mode", "publish", "--version", "1.0.1"]
    argv += ["--out", str(tmp_path / "in"), "--inventory", str(tmp_path / "verified.json")]
    argv += ["--inventory-sha256", digest, "--sealed", str(first.path("version.json"))]
    argv += ["--signer", fix.rel_version.current_signer()]
    assert inventory.version == "1.0.1"
    assert fix.pipeline.main(argv) == 1
    assert key_loads == [] and not (tmp_path / "in").exists()
