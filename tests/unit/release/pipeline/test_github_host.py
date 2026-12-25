"""AT-H1: the GitHub release adapter over a fake `gh` program and a fake releases listing.

No test starts the real `gh` or leaves the machine.
"""

from __future__ import annotations

import hashlib
import json
import os
import shlex
import sys
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import pytest
from packaging_tools import candidate, release_net
from packaging_tools.verified_install import StepFailed
from tests.unit.release._rel_loader import load_rel
from tests.unit.release.pipeline import _fake_gh
from tests.unit.release.pipeline._host_contract import VERSION, HostContract

from decoy.distribution import release_identity

TOKEN = "SENTINEL-token-do-not-print"
TAG = f"v{VERSION}"
REPO = ["--repo", release_identity.CLI_REPO]


class _Gh:
    """The state of the fake `gh`, and the fake releases listing of the REST API over it."""

    def __init__(self, root: Path) -> None:
        self.root = root
        # Forced listing answers, one per read and the last one repeating: an error or (status, body).
        self.answers: list[object] = []
        self.listing_lags = False
        self.requests: list[tuple[str, str | None]] = []
        _fake_gh.save(root, _fake_gh.new_state() | {"tags": [TAG, "v1.0.1"]})

    def set(self, **changes: object) -> None:
        _fake_gh.save(self.root, _fake_gh.load(self.root) | changes)

    def releases(self) -> list[dict]:
        return _fake_gh.load(self.root)["releases"]

    def seed(self, *assets: tuple[str, bytes], tag: str = TAG, draft: bool = True) -> None:
        releases = self.releases()
        for name, data in assets:
            _fake_gh.asset_path(self.root, len(releases), name).write_bytes(data)
        names = [{"name": name} for name, _ in assets]
        self.set(releases=[*releases, {"tag": tag, "draft": draft, "assets": names}])

    def log(self) -> list[dict]:
        path = self.root / "log.jsonl"
        if not path.exists():
            return []
        return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]

    def verbs(self) -> list[str]:
        return [entry["argv"][1] for entry in self.log()]

    def request(self, url: str, headers: dict[str, str], limit: int) -> tuple[int, str, bytes]:
        self.requests.append((url, headers.get("Authorization")))
        if self.answers:
            answer = self.answers.pop(0) if len(self.answers) > 1 else self.answers[0]
            if isinstance(answer, Exception):
                raise answer
            status, body = answer  # type: ignore[misc]
            return status, "", body
        parts = urlsplit(url)
        assert parts.path == f"/repos/{release_identity.CLI_REPO}/releases", url
        query = parse_qs(parts.query)
        size, page = int(query["per_page"][0]), int(query["page"][0])
        rows = [] if self.listing_lags else self.releases()
        listed = [{"tag_name": r["tag"], "draft": r["draft"]} for r in rows]
        return 200, "", json.dumps(listed[(page - 1) * size : page * size]).encode()


@pytest.fixture
def gh(tmp_path, monkeypatch) -> _Gh:
    state, bin_dir = tmp_path / "gh-state", tmp_path / "gh-bin"
    state.mkdir()
    bin_dir.mkdir()
    program = bin_dir / "gh"
    command = shlex.join([sys.executable, "-I", _fake_gh.__file__, str(state)])
    program.write_text(f'#!/bin/sh\nexec {command} "$@"\n', encoding="utf-8")
    program.chmod(0o755)
    monkeypatch.setenv("PATH", f"{bin_dir}{os.pathsep}{os.environ['PATH']}")
    box = _Gh(state)
    monkeypatch.setattr(release_net, "_request", box.request)
    monkeypatch.setattr(release_net, "_sleep", lambda seconds: None)
    return box


def _host(token: str = TOKEN):
    return load_rel("_rel_github").GitHubHost(token=token)


def _file(tmp_path: Path, name: str = "a", data: bytes = b"bytes") -> Path:
    path = tmp_path / name
    path.write_bytes(data)
    return path


def _code(call, *args: object) -> str:
    with pytest.raises(StepFailed) as caught:
        call(*args)
    assert caught.value.__cause__ is None and caught.value.__context__ is None
    return caught.value.args[0]


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


class TestGitHubHost(HostContract):
    @pytest.fixture
    def adapter(self, gh):
        return _host()


def test_no_release_is_empty_and_not_sealed_and_nothing_is_created(gh) -> None:
    host = _host()
    assert host.list(VERSION) == {}
    assert host.sealed(VERSION) is False
    assert set(gh.verbs()) == {"view"}
    assert gh.requests and all(sent == f"Bearer {TOKEN}" for _, sent in gh.requests)


def test_an_absent_release_is_created_as_a_draft(gh, tmp_path) -> None:
    _host().put_new(VERSION, "a", _file(tmp_path))
    assert [(r["tag"], r["draft"]) for r in gh.releases()] == [(TAG, True)]


def test_an_existing_empty_draft_is_reused(gh, tmp_path) -> None:
    gh.seed()
    host = _host()
    assert host.list(VERSION) == {}
    host.put_new(VERSION, "a", _file(tmp_path))
    assert "create" not in gh.verbs()
    assert len(gh.releases()) == 1


def test_a_draft_on_a_later_page_is_found(gh, tmp_path) -> None:
    for number in range(100):
        gh.seed(tag=f"v0.{number}.0", draft=False)
    gh.seed()
    _host().put_new(VERSION, "a", _file(tmp_path))
    assert "create" not in gh.verbs()


def test_a_listing_that_lags_does_not_give_a_second_draft(gh, tmp_path) -> None:
    gh.listing_lags = True
    _host().put_new(VERSION, "a", _file(tmp_path))
    _host().put_new(VERSION, "b", _file(tmp_path, "b"))  # a later run, with nothing remembered
    assert gh.verbs().count("create") == 1
    assert set(_host().list(VERSION)) == {"a", "b"}


def test_a_listed_release_that_cannot_be_viewed_is_not_created_again(gh, tmp_path) -> None:
    gh.seed()
    gh.set(fail=["view"])
    assert _code(_host().put_new, VERSION, "a", _file(tmp_path)) == "release_tool_failed"
    assert set(gh.verbs()) == {"view"}


def test_a_draft_created_here_is_not_created_again_after_a_failed_view(gh, tmp_path) -> None:
    gh.listing_lags = True
    host = _host()
    host.put_new(VERSION, "a", _file(tmp_path))
    gh.set(fail=["view"])
    assert _code(host.put_new, VERSION, "b", _file(tmp_path, "b")) == "release_tool_failed"
    assert gh.verbs().count("create") == 1


def test_a_token_that_cannot_write_creates_and_uploads_nothing(gh, tmp_path) -> None:
    # GitHub hides the draft from such a token in both lookups, and refuses its create.
    gh.seed(("a", b"bytes"))
    gh.listing_lags = True
    gh.set(fail=["view", "create"])
    assert _code(_host().put_new, VERSION, "b", _file(tmp_path, "b")) == "release_tool_failed"
    assert "upload" not in gh.verbs()
    assert len(gh.releases()) == 1


def test_two_releases_under_one_tag_are_a_conflict(gh, tmp_path) -> None:
    gh.seed()
    gh.seed()
    host = _host()
    assert _code(host.list, VERSION) == "publish_release_conflict"
    assert _code(host.put_new, VERSION, "a", _file(tmp_path)) == "publish_release_conflict"
    assert gh.log() == []


_FAILED_READS = {
    "unauthorized": (401, b""),
    "forbidden": (403, b""),
    "not-found": (404, b""),
    "server": (500, b""),
    "dropped": ConnectionResetError(),
    "not-json": (200, b"<html>"),
    "null": (200, b"null"),
    "not-a-list": (200, b'{"message": "no"}'),
    "no-tag-name": (200, b'[{"draft": true}]'),
    "not-an-object": (200, b'["v1.0.0"]'),
}


@pytest.mark.parametrize("answer", _FAILED_READS.values(), ids=_FAILED_READS)
def test_a_failed_read_creates_nothing(gh, tmp_path, answer) -> None:
    gh.answers = [answer]
    host = _host()
    path = _file(tmp_path)
    for call, args in (
        (host.put_new, (VERSION, "a", path)),
        (host.list, (VERSION,)),
        (host.sealed, (VERSION,)),
        (host.seal, (VERSION,)),
    ):
        assert _code(call, *args) in {"release_fetch_failed", "release_tool_failed"}
    assert gh.log() == []


_FULL_PAGE = (200, json.dumps([{"tag_name": "v0.0.1"}] * 100).encode())


@pytest.mark.parametrize(
    "answers",
    [[_FULL_PAGE], [_FULL_PAGE, (500, b"")], [_FULL_PAGE, (404, b"")]],
    ids=["no-last-page", "second-page-server", "second-page-not-found"],
)
def test_a_listing_not_read_to_its_end_creates_nothing(gh, tmp_path, answers) -> None:
    gh.answers = list(answers)
    assert _code(_host().put_new, VERSION, "a", _file(tmp_path)) == "release_fetch_failed"
    assert gh.log() == []


def test_an_empty_token_is_refused_and_creates_nothing(gh, tmp_path) -> None:
    assert _code(_host("").put_new, VERSION, "a", _file(tmp_path)) == "release_fetch_failed"
    assert gh.log() == [] and gh.requests == []


def test_a_missing_tag_stops_the_create(gh, tmp_path) -> None:
    gh.set(tags=[])
    assert _code(_host().put_new, VERSION, "a", _file(tmp_path)) == "release_tool_failed"
    assert gh.releases() == []
    assert "upload" not in gh.verbs()


def test_a_published_release_takes_no_upload(gh, tmp_path) -> None:
    gh.seed(("a", b"bytes"), draft=False)
    assert _code(_host().put_new, VERSION, "b", _file(tmp_path, "b")) == "publish_release_conflict"
    assert "upload" not in gh.verbs()


def test_a_duplicate_name_is_a_conflict_and_keeps_the_bytes(gh, tmp_path) -> None:
    gh.seed(("a", b"first"))
    host = _host()
    assert _code(host.put_new, VERSION, "a", _file(tmp_path)) == "publish_release_conflict"
    assert host.read_origin(VERSION, "a") == b"first"


def test_an_upload_that_fails_for_another_reason_is_a_tool_failure(gh, tmp_path) -> None:
    gh.seed()
    gh.set(fail=["upload"])
    assert _code(_host().put_new, VERSION, "a", _file(tmp_path)) == "release_tool_failed"


def test_an_uploaded_asset_with_a_digest_is_not_downloaded(gh) -> None:
    gh.seed(("a", b"bytes"))
    assert _host().list(VERSION) == {"a": _sha(b"bytes")}
    assert "download" not in gh.verbs()


@pytest.mark.parametrize(
    "change",
    [{"digests": False}, {"asset_state": "starter"}, {"asset_state": "open"}],
    ids=["no-digest", "starter", "open"],
)
def test_another_asset_is_downloaded_and_hashed(gh, change) -> None:
    gh.seed(("a", b"bytes"))
    gh.set(**change)
    assert _host().list(VERSION) == {"a": _sha(b"bytes")}
    assert gh.verbs().count("download") == 1


def test_an_asset_that_cannot_be_downloaded_fails_the_list(gh) -> None:
    gh.seed(("a", b"bytes"))
    gh.set(digests=False, fail=["download"])
    assert _code(_host().list, VERSION) == "release_tool_failed"


@pytest.mark.parametrize("verb", ["view", "edit"])
def test_a_failed_command_gives_the_code_and_no_output(gh, capfd, verb: str) -> None:
    gh.seed(("a", b"bytes"))
    gh.set(fail=[verb])
    assert _code(_host().seal, VERSION) == "release_tool_failed"
    assert "SENTINEL" not in "".join(capfd.readouterr())


def test_a_release_whose_tag_is_gone_is_not_published(gh) -> None:
    gh.seed(("a", b"bytes"))
    gh.set(tags=[])
    assert _code(_host().seal, VERSION) == "release_tool_failed"
    assert gh.releases()[0]["draft"] is True


_BAD_VIEWS = {
    "text": "SENTINEL",
    "list": "[]",
    "no-draft-flag": '{"assets": []}',
    "draft-as-text": '{"isDraft": "false", "assets": []}',
    "assets-as-object": '{"isDraft": true, "assets": {}}',
    "no-name": '{"isDraft": true, "assets": [{"state": "uploaded"}]}',
}


@pytest.mark.parametrize("view", _BAD_VIEWS.values(), ids=_BAD_VIEWS)
def test_an_answer_of_another_shape_is_a_tool_failure(gh, monkeypatch, view: str) -> None:
    gh.seed()
    host = _host()
    monkeypatch.setattr(sys.modules[type(host).__module__], "run_gh", lambda *a, **k: view)
    assert _code(host.list, VERSION) == "release_tool_failed"


def test_a_name_listed_twice_is_a_conflict(gh) -> None:
    gh.seed(("a", b"bytes"))
    releases = gh.releases()
    releases[0]["assets"] *= 2
    gh.set(releases=releases)
    assert _code(_host().list, VERSION) == "publish_release_conflict"


@pytest.mark.parametrize(
    "name", ["-x", "a b", "*", "a/b", "a#label", "", "a\n", "a.", "a..b", ".a"]
)
def test_a_name_that_could_change_a_command_is_refused(gh, tmp_path, name: str) -> None:
    host = _host()
    path = _file(tmp_path)
    assert _code(host.put_new, VERSION, name, path) == "release_tool_refused"
    assert _code(host.read_origin, VERSION, name) == "release_tool_refused"
    assert gh.log() == []


@pytest.mark.parametrize("version", ["1.0", "v1.0.0", "1.0.0 --clobber", ""])
def test_a_version_of_another_form_reaches_nothing(gh, version: str) -> None:
    host = _host()
    assert _code(host.list, version) == "version_chain_mismatch"
    assert gh.log() == [] and gh.requests == []


def test_every_name_of_a_release_set_round_trips(gh, tmp_path) -> None:
    names = sorted(candidate.expected_release_set("1.0.0rc1", candidate.release_targets()))
    gh.set(tags=["v1.0.0rc1"])
    host = _host()
    for name in names:
        host.put_new("1.0.0rc1", name, _file(tmp_path, "source", name.encode()))
    assert host.list("1.0.0rc1") == {name: _sha(name.encode()) for name in names}


def test_the_exact_argument_log(gh, tmp_path) -> None:
    gh.set(digests=False)
    host = _host()
    host.put_new(VERSION, "a", _file(tmp_path, "one"))
    host.list(VERSION)
    host.seal(VERSION)
    view = ["release", "view", TAG, "--json", "isDraft,assets", *REPO]
    assert [entry["argv"] for entry in gh.log()] == [
        view,
        ["release", "create", TAG, "--verify-tag", "--draft", "--title", TAG, "--notes", "", *REPO],
        ["release", "upload", TAG, "a", *REPO],
        view,
        ["release", "download", TAG, "--pattern", "a", "--dir", ".", *REPO],
        view,
        ["release", "edit", TAG, "--tag", TAG, "--verify-tag", "--draft=false", *REPO],
    ]
    for entry in gh.log():
        assert entry["token"] == TOKEN
        assert TOKEN not in " ".join(entry["argv"])


@pytest.mark.parametrize(
    "command",
    [
        "release delete v1.0.0",
        "release delete-asset v1.0.0 a",
        "release upload v1.0.0 a --clobber",
        "release upload v1.0.1 a",
        "release view v01.0.0 --json isDraft,assets",
        "release create v1.0.0 --verify-tag --draft --title v2.0.0 --notes ",
        "release create v1.0.0 --draft --title v1.0.0 --notes ",
        "release create v1.0.0 --verify-tag --draft --title v1.0.0 --notes  --target main",
        "release edit v1.0.0 --draft=true",
        "release edit v1.0.0 --draft=false",
        "release edit v1.0.0 --verify-tag --draft=false",
        "release edit v1.0.0 --tag v2.0.0 --verify-tag --draft=false",
        "api repos/decoy-data/decoy/releases",
    ],
)
def test_the_allowed_list_holds_no_other_command(command: str) -> None:
    allowed = load_rel("_rel_github").allowed_commands(TAG)
    line = f"{command} --repo {release_identity.CLI_REPO}"
    assert allowed
    assert not any(shape.fullmatch(line) for shape in allowed)
