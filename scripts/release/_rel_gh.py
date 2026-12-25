"""The one place the release tooling starts `gh`, and the one runner of a child that carries a
token (build host only).

The caller lists the argument shapes it may run. The child gets the fixed release environment
(`sign_release.child_env`), a temporary home and the token, and nothing of the caller's environment. Its output is captured: stdout is returned on
success, and a failure carries nothing from the child, which can quote a token or a URL.
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import tempfile
from collections.abc import Mapping, Sequence
from pathlib import Path

import _rel_inputs  # noqa: F401  (puts the repo root on sys.path)
from packaging_tools.sign_release import child_env
from packaging_tools.verified_install import StepFailed


def run_with_token(
    program: str, args: Sequence[str], *, env: Mapping[str, str], cwd: Path | None = None
) -> bytes | None:
    """The stdout of one child, or None when it is missing or fails. ``env`` holds the token and
    is added to the fixed release environment and a temporary home. Nothing the child writes to
    stderr is kept."""
    found = shutil.which(program)
    if found is None:
        return None
    path = os.path.abspath(found)  # not resolved: a package shim picks its program by its own name
    with tempfile.TemporaryDirectory(prefix="decoy-child-") as home:
        try:
            done = subprocess.run(
                [path, *args],
                env=child_env(Path(path).parent) | {"HOME": home} | dict(env),
                cwd=cwd,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
            )
        except (OSError, ValueError):
            return None
    return done.stdout if done.returncode == 0 else None


def run_gh(
    args: Sequence[str],
    *,
    token: str,
    allowed: Sequence[re.Pattern[str]],
    cwd: Path | None = None,
) -> str:
    """Run `gh` with `args` when one pattern of `allowed` matches them, joined by spaces, in full."""
    # An empty token would run `gh` without one, and GitHub hides drafts from such a call.
    if not token or not any(shape.fullmatch(" ".join(args)) for shape in allowed):
        raise StepFailed("release_tool_refused")
    output = run_with_token("gh", args, env={"GH_TOKEN": token}, cwd=cwd)
    if output is None:
        raise StepFailed("release_tool_failed")
    return output.decode("utf-8", errors="replace")
