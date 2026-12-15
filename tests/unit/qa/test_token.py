"""AT-10 (token file): real temporary files and real modes, no mocks of the checks.

The refusals are fixed messages. A test that compares messages also proves none holds the path or
the token.
"""

from __future__ import annotations

import os
from pathlib import Path

import pytest
from scripts.qa import io, tokenfile
from scripts.qa.sandbox import SandboxError, token

SECRET = "tok-9f2c4e7a1b"


def make(
    tmp_path: Path, *, dir_mode: int = 0o700, file_mode: int = 0o600, text: str = SECRET
) -> Path:
    folder = tmp_path / "decoy-qa"
    folder.mkdir()
    path = folder / "agent-token"
    path.write_text(text)
    path.chmod(file_mode)
    folder.chmod(dir_mode)  # last: a 0500 folder could not take the file
    return path


def refusal(path: Path, **kw: object) -> str:
    with pytest.raises(tokenfile.TokenError) as info:
        tokenfile.read_token(path, **kw)  # type: ignore[arg-type]
    assert SECRET not in str(info.value) and str(path) not in str(info.value)
    assert info.value.__cause__ is None and info.value.__context__ is None
    return str(info.value)


def test_a_private_token_file_in_a_private_directory_is_read(tmp_path: Path) -> None:
    assert tokenfile.read_token(make(tmp_path, text=f"{SECRET}\n")) == SECRET


@pytest.mark.parametrize("mode", [0o644, 0o640, 0o660, 0o400, 0o700, 0o601])
def test_the_file_mode_must_be_exactly_0600(tmp_path: Path, mode: int) -> None:
    assert "0600" in refusal(make(tmp_path, file_mode=mode))


@pytest.mark.parametrize("mode", [0o755, 0o750, 0o770, 0o500, 0o701])
def test_the_directory_mode_must_be_exactly_0700(tmp_path: Path, mode: int) -> None:
    path = make(tmp_path, dir_mode=mode)
    try:
        assert "0700" in refusal(path)
    finally:
        path.parent.chmod(0o700)


def test_the_owner_must_be_the_effective_user(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = make(tmp_path)
    monkeypatch.setattr(os, "geteuid", lambda: path.stat().st_uid + 1)
    assert "owned" in refusal(path)


def test_the_file_must_be_regular(tmp_path: Path) -> None:
    folder = tmp_path / "decoy-qa"
    folder.mkdir(mode=0o700)
    folder.chmod(0o700)
    os.mkfifo(folder / "agent-token", 0o600)
    assert "regular" in refusal(folder / "agent-token")


def test_a_link_at_the_file_is_refused(tmp_path: Path) -> None:
    path = make(tmp_path)
    real = path.with_name("real")
    path.rename(real)
    path.symlink_to(real)
    assert "link" in refusal(path)


def test_a_link_at_the_directory_is_refused(tmp_path: Path) -> None:
    path = make(tmp_path)
    link = tmp_path / "linked"
    link.symlink_to(path.parent)
    assert "link" in refusal(link / "agent-token")


def test_a_mode_change_between_the_check_and_the_open_is_refused(tmp_path: Path) -> None:
    path = make(tmp_path)

    def late_chmod(p: Path) -> int:
        p.chmod(0o640)  # after the lstat check, before the open
        return io.open_read_nofollow(p)

    assert "changed" in refusal(path, opener=late_chmod)


def test_a_file_swapped_between_the_check_and_the_open_is_refused(tmp_path: Path) -> None:
    path = make(tmp_path)

    def swap(p: Path) -> int:
        other = p.with_name("other")
        other.write_text("another secret")
        other.chmod(0o600)
        other.replace(p)  # a different file, same mode and owner
        return io.open_read_nofollow(p)

    assert "changed" in refusal(path, opener=swap)


def test_an_empty_or_oversize_file_is_refused(tmp_path: Path) -> None:
    assert "empty" in refusal(make(tmp_path, text="  \n"))
    folder = tmp_path / "big"
    folder.mkdir()
    assert "empty or too large" in refusal(make(folder, text="x" * (tokenfile.MAX_BYTES + 1)))


def test_a_missing_file_is_a_fixed_message(tmp_path: Path) -> None:
    folder = tmp_path / "decoy-qa"
    folder.mkdir(mode=0o700)
    folder.chmod(0o700)
    assert "cannot be read" in refusal(folder / "agent-token")


def test_the_node_copy_and_removal_use_the_ssh_rows_and_send_the_token_on_stdin() -> None:
    seen: list[tuple[list[str], bytes | None]] = []

    def run(cmd: list[str], *, stdin: bytes | None = None, timeout: float | None = None):
        seen.append((cmd, stdin))
        return token.Result(0) if hasattr(token, "Result") else type("R", (), {"code": 0})()

    token.copy_to_node(run, "qa-node", SECRET)
    token.remove_from_node(run, "qa-node")
    assert seen[0][1] == SECRET.encode() and SECRET not in " ".join(seen[0][0])
    assert seen[1][0][-1] == "rm -f ~/.config/decoy-qa/agent-token" and seen[1][1] is None


def test_a_failed_node_copy_is_a_fixed_message() -> None:
    def run(cmd, **kw):
        return type("R", (), {"code": 255})()

    with pytest.raises(SandboxError, match="sent"):
        token.copy_to_node(run, "qa-node", SECRET)
    with pytest.raises(SandboxError, match="removed"):
        token.remove_from_node(run, "qa-node")
