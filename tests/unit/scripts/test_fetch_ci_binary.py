"""The CI binary fetcher retries a transient network failure and nothing else."""

from __future__ import annotations

import hashlib
import http.client
import importlib.util
import io
import socket
import ssl
import tarfile
import urllib.error
from collections.abc import Sequence
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[3] / "scripts" / "dev" / "fetch_ci_binary.py"
_spec = importlib.util.spec_from_file_location("fetch_ci_binary", SCRIPT)
assert _spec and _spec.loader
fcb = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(fcb)

CUT = b"<cut off mid-read>"


class _Response(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    def read(self, *args: object) -> bytes:  # type: ignore[override]
        if self.getvalue() == CUT:
            raise http.client.IncompleteRead(b"partial", 100)
        return super().read()


def _patch(monkeypatch: pytest.MonkeyPatch, outcomes: list[object]) -> list[str]:
    calls: list[str] = []

    def fake_urlopen(url: str, timeout: float):
        calls.append(url)
        outcome = outcomes.pop(0)
        if isinstance(outcome, BaseException):
            raise outcome
        return _Response(outcome)

    monkeypatch.setattr(fcb.urllib.request, "urlopen", fake_urlopen)
    return calls


def _http(code: int) -> urllib.error.HTTPError:
    return urllib.error.HTTPError("https://x", code, "x", {}, None)  # type: ignore[arg-type]


@pytest.mark.parametrize(
    "first",
    [
        TimeoutError("read timed out"),
        ConnectionResetError(),
        urllib.error.URLError(TimeoutError("timed out")),
        urllib.error.URLError(ConnectionResetError()),
        urllib.error.URLError(socket.gaierror(socket.EAI_AGAIN, "try again")),
        _http(500),
        _http(503),
        _http(504),
        CUT,
    ],
    ids=[
        "timeout",
        "reset",
        "url-timeout",
        "url-reset",
        "dns-again",
        "http500",
        "http503",
        "http504",
        "cut-mid-read",
    ],
)
def test_a_transient_failure_is_retried(monkeypatch: pytest.MonkeyPatch, first: object) -> None:
    calls = _patch(monkeypatch, [first, b"ok"])
    waits: list[float] = []
    assert fcb.download("https://x", sleep=waits.append) == b"ok"
    assert len(calls) == 2 and waits == [fcb.BACKOFF_SECONDS[0]]


def test_the_last_failure_is_raised_after_every_attempt(monkeypatch: pytest.MonkeyPatch) -> None:
    calls = _patch(monkeypatch, [TimeoutError()] * fcb.ATTEMPTS)
    waits: list[float] = []
    with pytest.raises(TimeoutError):
        fcb.download("https://x", sleep=waits.append)
    assert len(calls) == fcb.ATTEMPTS and len(waits) == fcb.ATTEMPTS - 1


@pytest.mark.parametrize(
    "err",
    [
        _http(403),
        _http(404),
        _http(429),
        _http(499),
        urllib.error.URLError(ssl.SSLCertVerificationError("bad cert")),
        urllib.error.URLError(socket.gaierror(socket.EAI_NONAME, "no such host")),
        urllib.error.URLError(FileNotFoundError("missing")),
        urllib.error.URLError("unknown url type"),
    ],
    ids=[
        "http403",
        "http404",
        "http429",
        "http499",
        "cert",
        "dns-noname",
        "file-missing",
        "scheme",
    ],
)
def test_a_permanent_failure_is_not_retried(monkeypatch: pytest.MonkeyPatch, err: OSError) -> None:
    calls = _patch(monkeypatch, [err])
    with pytest.raises(type(err)):
        fcb.download("https://x", sleep=lambda _s: pytest.fail("no wait on a permanent failure"))
    assert len(calls) == 1


def test_main_reports_a_cut_off_body_as_a_clean_failure(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _patch(monkeypatch, [CUT] * fcb.ATTEMPTS)
    monkeypatch.setattr(fcb.time, "sleep", lambda _s: None)
    policy = tmp_path / "policy.toml"
    policy.write_text('[[binary_tool]]\nname = "tool"\nurl = "https://x"\nsha256 = "0"\n')
    assert fcb.main(["tool", "--dest", str(tmp_path / "bin"), "--policy", str(policy)]) == 1
    assert "IncompleteRead" in capsys.readouterr().err


# AT-P4: whole-archive mode, for an interpreter that is a tree and not one file.


def _interpreter_archive(tmp_path: Path, extra: Sequence[tuple[str, bytes | str]] = ()) -> Path:
    """A python-build-standalone shaped archive: one `python/` tree with an executable and a lib."""
    archive = tmp_path / "py.tar.gz"
    with tarfile.open(archive, "w:gz") as tar:
        for name, body, mode in (
            ("python/bin/python3", b"#!/bin/sh\n", 0o755),
            ("python/lib/stdlib.txt", b"stdlib\n", 0o644),
            ("README", b"outside the tree\n", 0o644),
        ):
            info = tarfile.TarInfo(name)
            info.size, info.mode = len(body), mode
            tar.addfile(info, io.BytesIO(body))
        for name, target in extra:
            info = tarfile.TarInfo(name)
            if isinstance(target, str):
                info.type, info.linkname = tarfile.SYMTYPE, target
                tar.addfile(info)
            else:
                info.size = len(target)
                tar.addfile(info, io.BytesIO(target))
    return archive


def _policy(
    tmp_path: Path, archive: Path, *, sha: str | None = None, member: str = "python/"
) -> Path:
    digest = sha or hashlib.sha256(archive.read_bytes()).hexdigest()
    policy = tmp_path / "policy.toml"
    policy.write_text(
        f'[[binary_tool]]\nname = "py"\nurl = "{archive.as_uri()}"\nsha256 = "{digest}"\n'
        f'member = "{member}"\n'
    )
    return policy


def _run(policy: Path, *args: str) -> int:
    return fcb.main(["py", *args, "--policy", str(policy)])


def test_whole_archive_mode_extracts_the_tree_and_keeps_the_exec_bit(tmp_path: Path) -> None:
    policy = _policy(tmp_path, _interpreter_archive(tmp_path))
    out = tmp_path / "out"
    assert _run(policy, "--extract-to", str(out)) == 0
    assert (out / "python" / "lib" / "stdlib.txt").read_text() == "stdlib\n"
    assert (out / "python" / "bin" / "python3").stat().st_mode & 0o111
    assert not (out / "README").exists(), "only the named tree is extracted"


def test_whole_archive_mode_refuses_a_wrong_digest_before_it_extracts(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    policy = _policy(tmp_path, _interpreter_archive(tmp_path), sha="0" * 64)
    out = tmp_path / "out"
    assert _run(policy, "--extract-to", str(out)) == 1
    assert "sha256 mismatch" in capsys.readouterr().err
    assert not out.exists(), "nothing is written on a digest mismatch"


@pytest.mark.parametrize(
    "extra",
    [
        [("python/../evil", b"x")],
        [("/abs/evil", b"x")],
        [("python/link", "../../outside")],
        [("python/link", "/etc/passwd")],
    ],
    ids=["dotdot", "absolute", "relative-symlink-escape", "absolute-symlink"],
)
def test_whole_archive_mode_refuses_a_member_that_escapes_the_tree(
    tmp_path: Path, extra: list[tuple[str, bytes | str]]
) -> None:
    policy = _policy(tmp_path, _interpreter_archive(tmp_path, extra))
    out = tmp_path / "out"
    assert _run(policy, "--extract-to", str(out)) == 1
    assert not out.exists() or not any(out.rglob("*")), "an unsafe archive extracts nothing"
    assert not (tmp_path / "evil").exists() and not (tmp_path.parent / "evil").exists()


def test_whole_archive_mode_refuses_a_symlinked_destination(tmp_path: Path) -> None:
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "python").mkdir()
    link = tmp_path / "out"
    link.symlink_to(outside)
    policy = _policy(tmp_path, _interpreter_archive(tmp_path))
    assert _run(policy, "--extract-to", str(link)) == 1
    assert not any(outside.rglob("*.txt")) and not (outside / "python" / "bin").exists()


def test_whole_archive_mode_refuses_a_destination_holding_a_directory_symlink(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A reused destination with `python -> outside` must not be written through, with or
    without the stdlib extraction filter."""
    monkeypatch.delattr(tarfile, "data_filter", raising=False)
    outside = tmp_path / "outside"
    outside.mkdir()
    out = tmp_path / "out"
    out.mkdir()
    (out / "python").symlink_to(outside)
    policy = _policy(tmp_path, _interpreter_archive(tmp_path))
    assert _run(policy, "--extract-to", str(out)) == 1
    assert not any(outside.rglob("*")), "nothing was written outside the destination"


def test_whole_archive_mode_refuses_an_archive_without_the_named_tree(tmp_path: Path) -> None:
    policy = _policy(tmp_path, _interpreter_archive(tmp_path), member="nothing/")
    assert _run(policy, "--extract-to", str(tmp_path / "out")) == 1


def test_the_two_modes_each_need_their_own_destination_flag(tmp_path: Path) -> None:
    tree = _policy(tmp_path, _interpreter_archive(tmp_path))
    assert _run(tree, "--dest", str(tmp_path / "bin")) == 2, "a tree entry needs --extract-to"
    one = tmp_path / "one.toml"
    one.write_text('[[binary_tool]]\nname = "py"\nurl = "https://x"\nsha256 = "0"\nmember = "py"\n')
    assert _run(one, "--extract-to", str(tmp_path / "out")) == 2, "a file entry needs --dest"
    assert _run(tree) == 2, "no destination at all is a usage error"
