"""The one place the release tooling starts `gh` (build host only).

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
from collections.abc import Sequence
from pathlib import Path

import _rel_inputs  # noqa: F401  (puts the repo root on sys.path)
from packaging_tools.sign_release import child_env
from packaging_tools.verified_install import StepFailed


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
    gh = shutil.which("gh")
    if gh is None:
        raise StepFailed("release_tool_failed")
    gh = os.path.abspath(gh)  # not resolved: a package shim picks its program by its own name
    with tempfile.TemporaryDirectory(prefix="decoy-gh-") as home:
        env = child_env(Path(gh).parent) | {"HOME": home, "GH_TOKEN": token}
        try:
            done = subprocess.run(
                [gh, *args],
                env=env,
                cwd=cwd,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                text=True,
                encoding="utf-8",
                errors="replace",
            )
        except (OSError, ValueError):
            done = None
    if done is None or done.returncode != 0:
        raise StepFailed("release_tool_failed")
    return done.stdout
