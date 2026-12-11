"""The subscription token file: checked before every use (plan 10a.4).

The master file sits at `~/.config/decoy-qa/agent-token`, a regular file with mode exactly 0600 in
a directory with mode exactly 0700, both owned by the effective user. `read_token` `lstat`s the
directory and the file, refuses a link at either, opens with `O_NOFOLLOW`, and compares an `fstat`
of the open file with the `lstat`, so a file swapped or changed between the check and the open is
refused. Every refusal is a fixed message that holds no path and no value.

The token is a pass secret held in memory only. The caller hands it to `findings.with_token` as one
more needle and never writes it anywhere.
"""

from __future__ import annotations

import os
import stat
from collections.abc import Callable
from pathlib import Path

from scripts.qa import io
from scripts.qa.sandbox import Run, SandboxError, argv

TOKEN_PATH = Path("~/.config/decoy-qa/agent-token").expanduser()
MAX_BYTES = 4096  # a real token is far smaller; a bigger file is not one

Opener = Callable[[Path], int]


def _identity(info: os.stat_result) -> tuple[int, int, int, int]:
    return info.st_dev, info.st_ino, info.st_mode, info.st_uid


def _check_dir(path: Path) -> None:
    info = os.lstat(path)
    if stat.S_ISLNK(info.st_mode):
        raise SandboxError("the token directory is a link")
    if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.geteuid():
        raise SandboxError("the token directory is not a directory owned by this user")
    if stat.S_IMODE(info.st_mode) != 0o700:
        raise SandboxError("the token directory mode is not 0700")


def _lstat_file(path: Path) -> os.stat_result:
    info = os.lstat(path)
    if stat.S_ISLNK(info.st_mode):
        raise SandboxError("the token file is a link")
    if not stat.S_ISREG(info.st_mode) or info.st_uid != os.geteuid():
        raise SandboxError("the token file is not a regular file owned by this user")
    if stat.S_IMODE(info.st_mode) != 0o600:
        raise SandboxError("the token file mode is not 0600")
    return info


def read_token(path: Path = TOKEN_PATH, *, opener: Opener = io.open_read_nofollow) -> str:
    """The token text, after every check. `opener` is the seam a test uses to swap the file."""
    path = Path(path)
    failed = None
    try:
        _check_dir(path.parent)
        before = _lstat_file(path)
        fd = opener(path)
        try:
            after = os.fstat(fd)
            if _identity(after) != _identity(before):
                failed = "the token file changed between the check and the open"
            else:
                data = os.read(fd, MAX_BYTES + 1)
        finally:
            os.close(fd)
    except OSError:
        failed = failed or "the token file cannot be read"
    if failed is None and (len(data) > MAX_BYTES or not data.strip()):
        failed = "the token file is empty or too large"
    if failed is not None:
        raise SandboxError(failed)  # outside the handler: no __context__ that could hold a path
    return data.decode("utf-8", errors="replace").strip()


def copy_to_node(run: Run, node: str, token: str) -> None:
    """K1: send the token to a node over `ssh` on stdin, never in an argument."""
    if run(argv.ssh_token_copy(node), stdin=token.encode("utf-8"), timeout=60).code != 0:
        raise SandboxError("the token could not be sent to the node")


def remove_from_node(run: Run, node: str) -> None:
    """K2: remove the token file from the node. Run at pass end and in recovery."""
    if run(argv.ssh_token_remove(node), timeout=60).code != 0:
        raise SandboxError("the token could not be removed on the node")
