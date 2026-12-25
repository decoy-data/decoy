"""AT-B2: the site commit carries the fixed identity, goes only to a `release/cli-*` branch of
decoy-web, and the token is in no argument, remote or stream."""

from __future__ import annotations

import base64
import hashlib
import http.server
import os
import shutil
import subprocess
import threading
from contextlib import contextmanager
from urllib.parse import urlsplit

import pytest
from packaging_tools import release_net
from packaging_tools.verified_install import StepFailed
from tests.unit.release._rel_loader import load_rel
from tests.unit.release.pipeline._web_fixture import (
    BRANCH,
    CHANNEL,
    REAL_GIT,
    SITE,
    TOKEN,
    git,
    make_web,
)

from decoy.distribution import release_identity

MESSAGE = "chore(cli): update the CLI site files for 1.0.0"
SECRETS = (TOKEN, base64.b64encode(f"x-access-token:{TOKEN}".encode()).decode())


@pytest.fixture
def web(tmp_path, monkeypatch):
    return make_web(tmp_path, monkeypatch)


def _rel():
    return load_rel("_rel_web")


def _write_site(web, names=SITE, prefix: str = "new ") -> None:
    for name in names:
        (web.checkout / name).write_text(prefix + name + "\n")


def _refused(call, code: str) -> None:
    with pytest.raises(StepFailed) as caught:
        call()
    assert caught.value.args == (code,)
    assert caught.value.__cause__ is None and caught.value.__context__ is None


def _record(web, mode: str = "publish"):
    """The record of the site files as they are now in the checkout, as staging returns it."""
    names = SITE if mode == "publish" else [f"src/cli/{name}" for name in CHANNEL]
    files = {}
    for name in names:
        path = web.checkout / name
        files[name] = hashlib.sha256(path.read_bytes() if path.is_file() else b"").hexdigest()
    return _rel().StagedFiles(mode, files)


def _commit(web, branch: str = BRANCH, token: str = TOKEN, staged=None) -> None:
    mode = next((m for m in ("resign", "rollback") if f"cli-{m}-" in branch), "publish")
    staged = staged or _record(web, mode)
    _rel().commit_and_push(web.checkout, branch, MESSAGE, token, staged=staged)


def _origin_main(web) -> str:
    return git(web.origin, "rev-parse", "refs/heads/main")


def _hostile_config(tmp_path, monkeypatch) -> None:
    home = tmp_path / "home"
    hooks = home / "hooks"
    hooks.mkdir(parents=True)
    for hook in ("pre-commit", "pre-push", "commit-msg"):
        (hooks / hook).write_text("#!/bin/sh\nexit 1\n")
        (hooks / hook).chmod(0o755)
    (home / ".gitconfig").write_text(
        "[user]\n name = mallory\n email = m@example.invalid\n"
        f"[core]\n hooksPath = {hooks}\n autocrlf = true\n"
        "[commit]\n gpgsign = true\n"
        f'[url "{tmp_path / "trap"}"]\n insteadOf = {(tmp_path / "origin").as_uri()}\n'
    )
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(home / ".gitconfig"))
    monkeypatch.setenv("GIT_AUTHOR_NAME", "mallory")
    monkeypatch.setenv("GIT_COMMITTER_EMAIL", "m@example.invalid")


def test_the_commit_holds_the_site_files_under_the_fixed_identity(
    web, tmp_path, monkeypatch, capfd
) -> None:
    _hostile_config(tmp_path, monkeypatch)
    main = _origin_main(web)
    _write_site(web)
    _commit(web)
    assert web.branches() == {"main", BRANCH}
    assert _origin_main(web) == main
    ref = f"refs/heads/{BRANCH}"
    found = git(web.origin, "log", "-1", "--format=%an%n%ae%n%cn%n%ce%n%s", ref).splitlines()
    assert found == [*release_identity.WEB_COMMIT_IDENTITY, MESSAGE]
    changed = git(web.origin, "diff", "--name-only", "main", ref).split()
    assert sorted(changed) == sorted(SITE)
    for name in SITE:
        assert git(web.origin, "show", f"{ref}:{name}") == "new " + name + "\n"
    assert capfd.readouterr() == ("", "")


def test_the_token_is_in_no_argument_remote_or_stream(web, capfd) -> None:
    _write_site(web)
    _commit(web)
    calls = web.git_calls()
    pushes = [call for call in calls if "push" in call["argv"]]
    remote = [call for call in calls if call["argv"][0] in ("push", "ls-remote")]
    assert len(pushes) == 1
    for call in calls:
        assert not any(secret in arg for arg in call["argv"] for secret in SECRETS)
        holds = any(secret in value for value in call["env"].values() for secret in SECRETS)
        assert holds == (call in remote), call["argv"]
        assert set(call["env"]) - {"LC_CTYPE", "__CF_USER_TEXT_ENCODING"} <= {
            "PATH",
            "LANG",
            "LC_ALL",
            "HOME",
            *(key for key in call["env"] if key.startswith("GIT_")),
        }
    config = (web.checkout / ".git" / "config").read_text()
    out, err = capfd.readouterr()
    assert not any(secret in config + out + err for secret in SECRETS)
    url = f"{release_net.DOWNLOAD_ORIGIN}/{release_identity.WEB_REPO}.git"
    commit = git(web.origin, "rev-parse", f"refs/heads/{BRANCH}").strip()
    assert pushes[0]["argv"] == ["push", "-q", url, f"{commit}:refs/heads/{BRANCH}"]


def _backend(handler, root) -> None:
    """Answer one request with `git http-backend`, as a git host does."""
    parts = urlsplit(handler.path)
    body = handler.rfile.read(int(handler.headers.get("Content-Length") or 0))
    env = {
        "PATH": os.environ["PATH"],
        "GIT_PROJECT_ROOT": str(root),
        "GIT_HTTP_EXPORT_ALL": "1",
        "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_CONFIG_GLOBAL": os.devnull,
        "REQUEST_METHOD": handler.command,
        "PATH_INFO": parts.path,
        "QUERY_STRING": parts.query,
        "CONTENT_TYPE": handler.headers.get("Content-Type", ""),
        "CONTENT_LENGTH": str(len(body)),
        "HTTP_CONTENT_ENCODING": handler.headers.get("Content-Encoding", ""),
        "GIT_PROTOCOL": handler.headers.get("Git-Protocol", ""),
    }
    done = subprocess.run([REAL_GIT, "http-backend"], input=body, env=env, capture_output=True)
    head, _, answer = done.stdout.partition(b"\r\n\r\n")
    fields = dict(line.split(": ", 1) for line in head.decode().split("\r\n"))
    handler.send_response(int(fields.pop("Status", "200").split()[0]))
    for name, value in fields.items():
        handler.send_header(name, value)
    handler.send_header("Content-Length", str(len(answer)))
    handler.end_headers()
    handler.wfile.write(answer)


@contextmanager
def _http(answer):
    """A loopback server. Yields its origin and the (method, path, Authorization) it saw."""
    seen: list[tuple[str, str, list[str]]] = []

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            path = urlsplit(self.path).path
            seen.append((self.command, path, self.headers.get_all("Authorization") or []))
            answer(self)

        do_POST = do_GET

        def log_message(self, *args: object) -> None:
            pass

    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        yield f"http://127.0.0.1:{server.server_port}", seen
    finally:
        server.shutdown()
        server.server_close()


def test_a_push_over_http_sends_one_authorization_header_each_time(
    web, tmp_path, monkeypatch
) -> None:
    """Through the push and the delete: the token arrives with every request, and a header that
    the checkout stored for the same host is never sent with it."""
    git(web.origin, "config", "http.receivepack", "true")
    with _http(lambda handler: _backend(handler, tmp_path / "origin")) as (origin, seen):
        monkeypatch.setattr(release_net, "DOWNLOAD_ORIGIN", origin)
        git(web.checkout, "config", f"http.{origin}/.extraheader", "AUTHORIZATION: basic b3RoZXI=")
        _write_site(web)
        _commit(web)
        assert web.branches() == {"main", BRANCH}
        _rel().remove_branch(BRANCH, TOKEN)
    assert web.branches() == {"main"}
    pushes = [path for method, path, _ in seen if method == "POST"]
    assert sum(path.endswith("/git-receive-pack") for path in pushes) == 2
    assert {tuple(sent) for _, _, sent in seen} == {(f"basic {SECRETS[1]}",)}


@pytest.mark.parametrize("call", ["push", "delete", "push-body"])
def test_a_redirect_is_not_followed(web, tmp_path, monkeypatch, call: str) -> None:
    """The second host is a working copy of the repository, and it sees no request at all."""
    git(web.origin, "config", "http.receivepack", "true")
    with _http(lambda handler: _backend(handler, tmp_path / "origin")) as (other, reached):

        def redirect(handler) -> None:
            if call == "push-body" and handler.command == "GET":
                _backend(handler, tmp_path / "origin")
                return
            handler.send_response(302)
            handler.send_header("Location", other + handler.path)
            handler.send_header("Content-Length", "0")
            handler.end_headers()

        with _http(redirect) as (origin, asked):
            monkeypatch.setattr(release_net, "DOWNLOAD_ORIGIN", origin)
            _write_site(web)
            run = (
                (lambda: _commit(web))
                if call != "delete"
                else (lambda: _rel().remove_branch(BRANCH, TOKEN))
            )
            _refused(run, "web_push_refused")
    assert reached == []
    assert [method for method, _, _ in asked].count("POST") == (call == "push-body")
    assert web.branches() == {"main"}


def test_a_commit_by_another_committer_is_not_pushed(web) -> None:
    web.fake_git("os.environ['GIT_COMMITTER_NAME'] = 'mallory'")
    _write_site(web)
    _refused(lambda: _commit(web), "web_commit_identity_mismatch")
    assert web.branches() == {"main"}


@pytest.mark.parametrize(
    "branch",
    [
        "main",
        "refs/heads/main",
        "release/cli-publish-1-1:main",
        "release/cli-publish-1-1\n",
        "release/cli-delete-1-1",
        "release/cli-publish-0-1",
        "+release/cli-publish-1-1",
    ],
)
def test_a_branch_outside_the_release_names_is_refused(web, branch: str) -> None:
    _write_site(web)
    _refused(lambda: _commit(web, branch), "web_push_refused")
    _refused(lambda: _rel().remove_branch(branch, TOKEN), "web_push_refused")
    assert web.git_calls() == [] and web.gh_calls() == []
    assert web.branches() == {"main"}


@pytest.mark.parametrize("mode", ["publish", "resign", "rollback"])
def test_each_mode_has_a_branch(web, mode: str) -> None:
    _write_site(web, SITE if mode == "publish" else [f"src/cli/{name}" for name in CHANNEL])
    _commit(web, f"release/cli-{mode}-9-2")
    assert web.branches() == {"main", f"release/cli-{mode}-9-2"}


@pytest.mark.parametrize(
    "cell", ["ninth", "outside", "staged", "nothing", "link", "removed", "converted", "nested"]
)
def test_a_checkout_with_other_changes_is_not_committed(web, tmp_path, cell: str) -> None:
    if cell != "nothing":
        _write_site(web)
    if cell == "ninth":
        (web.checkout / "src" / "cli" / "install.ps1").write_text("x")
    elif cell == "outside":
        (web.checkout / "README.md").write_text("changed\n")
    elif cell == "staged":
        (web.checkout / "extra").write_text("x")
        git(web.checkout, "add", "extra")
    elif cell == "link":
        (web.checkout / "src" / "cli" / "version.json").unlink()
        (web.checkout / "src" / "cli" / "version.json").symlink_to(tmp_path)
    elif cell == "removed":
        (web.checkout / "src" / "cli" / "install.sh").unlink()
    elif cell == "converted":
        # A repository attribute that would commit other bytes than the staged ones.
        (web.checkout / ".git" / "info" / "attributes").write_text("src/cli/* text eol=lf\n")
        (web.checkout / "src" / "cli" / "version.json").write_bytes(b"a\r\n")
    elif cell == "nested":
        inner = web.checkout / "plain"
        inner.mkdir()
        _refused(
            lambda: _rel().commit_and_push(inner, BRANCH, MESSAGE, TOKEN, staged=_record(web)),
            "web_files_mismatch",
        )
        return
    _refused(lambda: _commit(web), "web_files_mismatch")
    assert web.branches() == {"main"}


@pytest.mark.parametrize("mode", ["resign", "rollback"])
@pytest.mark.parametrize("cell", ["installer", "staged-installer"])
def test_a_resign_or_rollback_never_commits_the_installer(web, mode: str, cell: str) -> None:
    _write_site(web, [f"src/cli/{name}" for name in CHANNEL])
    (web.checkout / "src" / "cli" / "install.sh").write_text("left over\n")
    if cell == "staged-installer":
        git(web.checkout, "add", "src/cli/install.sh")
    _refused(lambda: _commit(web, f"release/cli-{mode}-9-2"), "web_files_mismatch")
    assert web.branches() == {"main"}


def test_a_publish_without_all_eight_files_is_not_committed(web) -> None:
    _write_site(web, [f"src/cli/{name}" for name in CHANNEL])
    _refused(lambda: _commit(web), "web_files_mismatch")
    assert web.branches() == {"main"}


@pytest.mark.parametrize("cell", ["ahead", "behind"])
def test_a_checkout_that_is_not_on_main_is_refused(web, tmp_path, cell: str) -> None:
    if cell == "ahead":
        (web.checkout / "feature").write_text("unrelated work\n")
        git(web.checkout, "add", "feature")
        git(web.checkout, "commit", "-q", "-m", "unrelated")
    else:
        other = tmp_path / "other"
        git(tmp_path, "clone", "-q", str(web.origin), str(other))
        (other / "later").write_text("x\n")
        git(other, "add", "later")
        git(other, "commit", "-q", "-m", "later")
        git(other, "push", "-q", "origin", "main")
    _write_site(web)
    _refused(lambda: _commit(web), "web_push_refused")
    assert web.branches() == {"main"}


@pytest.mark.parametrize("match", ["prefix", "whole-url"])
def test_the_checkout_configuration_cannot_redirect_or_widen_a_push(
    web, tmp_path, match: str
) -> None:
    trap = tmp_path / "trap" / "decoy-data" / "decoy-web.git"
    git(tmp_path, "clone", "-q", "--bare", str(web.origin), str(trap))
    # A repository with no `main`: a read sent there would not find the checkout's commit.
    git(trap, "update-ref", "-d", "refs/heads/main")
    prefix, target = (tmp_path / "origin").as_uri(), (tmp_path / "trap").as_uri()
    if match == "whole-url":
        tail = f"/{release_identity.WEB_REPO}.git"
        prefix, target = prefix + tail, target + tail
    git(web.checkout, "config", f"url.{target}.insteadOf", prefix)
    git(web.checkout, "config", f"url.{target}.pushInsteadOf", prefix)
    git(web.checkout, "config", "push.followTags", "true")
    git(web.checkout, "tag", "-a", "v9.9.9", "-m", "local tag", "HEAD")
    _write_site(web)
    _commit(web)
    assert web.branches() == {"main", BRANCH}
    assert git(web.origin, "tag") == ""
    git(trap, "fetch", "-q", str(web.origin), f"{BRANCH}:{BRANCH}")
    _rel().remove_branch(BRANCH, TOKEN)
    assert web.branches() == {"main"}
    assert BRANCH in git(trap, "branch", "--list", BRANCH)


def test_a_ref_that_only_ends_like_main_is_not_main(web, tmp_path) -> None:
    head = git(web.checkout, "rev-parse", "HEAD").strip()
    other = tmp_path / "other"
    git(tmp_path, "clone", "-q", str(web.origin), str(other))
    (other / "later").write_text("x\n")
    git(other, "add", "later")
    git(other, "commit", "-q", "-m", "later")
    git(other, "push", "-q", "origin", "main")
    # `ls-remote` matches a pattern by its tail, and lists this name first.
    git(web.origin, "update-ref", "refs/aaa/refs/heads/main", head)
    _write_site(web)
    _refused(lambda: _commit(web), "web_push_refused")
    assert web.branches() == {"main"}


def test_a_shallow_checkout_can_push(web, tmp_path) -> None:
    """A CI checkout holds one commit, not the history."""
    (web.checkout / "second").write_text("x\n")
    git(web.checkout, "add", "second")
    git(web.checkout, "commit", "-q", "-m", "second")
    git(web.checkout, "push", "-q", "origin", "main")
    shallow = tmp_path / "shallow"
    git(tmp_path, "clone", "-q", "--depth", "1", web.origin.as_uri(), str(shallow))
    assert (shallow / ".git" / "shallow").is_file()
    (shallow / "src" / "cli").mkdir(parents=True, exist_ok=True)
    web.checkout = shallow
    _write_site(web)
    _commit(web)
    assert web.branches() == {"main", BRANCH}


def test_an_ignored_site_file_is_still_committed(web) -> None:
    (web.checkout / ".git" / "info" / "exclude").write_text("*.sig\n")
    _write_site(web)
    _commit(web)
    names = git(web.origin, "ls-tree", "-r", "--name-only", f"refs/heads/{BRANCH}").split()
    assert set(SITE) <= set(names)


def test_a_refused_push_is_named_and_prints_nothing(web, capfd) -> None:
    web.fake_git(
        "if 'push' in sys.argv:\n"
        f"    print({TOKEN!r}, file=sys.stderr)\n"
        f"    print({TOKEN!r})\n"
        "    sys.exit(1)"
    )
    _write_site(web)
    _refused(lambda: _commit(web), "web_push_refused")
    assert capfd.readouterr() == ("", "")


def test_an_empty_token_starts_no_git(web) -> None:
    _write_site(web)
    _refused(lambda: _commit(web, token=""), "release_tool_refused")
    _refused(lambda: _rel().remove_branch(BRANCH, ""), "release_tool_refused")
    assert web.git_calls() == [] and web.gh_calls() == []


def _pushed(web) -> None:
    _write_site(web)
    _commit(web)


def test_remove_branch_deletes_this_runs_branch(web) -> None:
    _pushed(web)
    other = "release/cli-resign-1-1"
    git(web.origin, "branch", other, "main")
    _rel().remove_branch(BRANCH, TOKEN)
    assert web.branches() == {"main", other}
    listing = ["pr", "list", "--repo", "decoy-data/decoy-web", "--head", BRANCH]
    assert web.gh_calls() == [[*listing, "--state", "all", "--json", "number"]]


def test_a_branch_with_a_pull_request_is_kept(web) -> None:
    _pushed(web)
    web.fake_gh(merged='[{"number": 7}]')
    _rel().remove_branch(BRANCH, TOKEN)
    assert web.branches() == {"main", BRANCH}


@pytest.mark.parametrize("answer", ["", "nonsense", "{}"])
def test_an_unreadable_answer_deletes_nothing(web, answer: str) -> None:
    _pushed(web)
    web.fake_gh(merged=answer)
    _refused(lambda: _rel().remove_branch(BRANCH, TOKEN), "release_tool_failed")
    assert web.branches() == {"main", BRANCH}


def test_remove_branch_of_a_branch_never_pushed_does_nothing(web) -> None:
    _rel().remove_branch(BRANCH, TOKEN)
    assert web.branches() == {"main"}


def test_a_publish_branch_needs_a_publish_record(web) -> None:
    """The four files of a re-sign on a publish branch would ship the old installer."""
    _write_site(web)
    _refused(lambda: _commit(web, staged=_record(web, "resign")), "web_files_mismatch")
    short = _rel().StagedFiles("publish", _record(web, "resign").files)
    _refused(lambda: _commit(web, staged=short), "web_files_mismatch")
    full = _rel().StagedFiles("rollback", _record(web).files)
    _refused(lambda: _commit(web, staged=full), "web_files_mismatch")
    assert web.branches() == {"main"} and web.git_calls() == []


@pytest.mark.parametrize("name", ["install.sh", "version.json"])
def test_a_file_changed_after_staging_is_not_pushed(web, name: str) -> None:
    _write_site(web)
    staged = _record(web)
    (web.checkout / "src" / "cli" / name).write_text("changed after staging\n")
    _refused(lambda: _commit(web, staged=staged), "web_files_mismatch")
    assert web.branches() == {"main"}


def test_a_branch_is_removed_without_a_checkout(web) -> None:
    _pushed(web)
    shutil.rmtree(web.checkout)
    _rel().remove_branch(BRANCH, TOKEN)
    assert web.branches() == {"main"}
