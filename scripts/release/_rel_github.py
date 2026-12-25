"""The GitHub release of the CLI repository as a `HostAdapter`, over `gh` (build host only).

`gh` owns uploads and media types. It cannot say whether a release is missing or a lookup failed,
because its output on a failure is dropped. So a release counts as missing only when the release
listing, read to its end by the shared network reader, does not hold the tag and `gh release view`
does not find it either (the listing can lag behind a create). The token needs write access:
GitHub leaves drafts out of what a read-only caller sees, and refuses that caller's create.
"""

from __future__ import annotations

import hashlib
import json
import re
import shutil
import tempfile
from contextlib import suppress
from pathlib import Path
from typing import NamedTuple

import _rel_inputs  # noqa: F401  (puts the repo root on sys.path)
from _rel_chain import version_from_tag
from _rel_gh import run_gh
from _rel_host import HostAdapter, refuse_conflict
from packaging_tools import release_net
from packaging_tools.verified_install import StepFailed

from decoy.distribution import release_identity

_REPO = release_identity.CLI_REPO
# A release file name: it can be neither an option, a path, a label (`#`) nor a glob, and GitHub
# keeps it as it is (it rewrites a doubled or trailing period).
_NAME = r"[A-Za-z0-9](?:\.?[A-Za-z0-9_-])*"
_DIGEST = re.compile(r"sha256:([0-9a-f]{64})")


def allowed_commands(tag: str) -> tuple[re.Pattern[str], ...]:
    """Every command this module may run for `tag`. None deletes, overwrites, calls the API or
    picks a commit."""
    exact = re.escape(tag)
    return tuple(
        re.compile(f"{command} --repo {re.escape(_REPO)}")
        for command in (
            rf"release view {exact} --json isDraft,assets",
            rf"release create {exact} --verify-tag --draft --title {exact} --notes ",
            rf"release upload {exact} {_NAME}",
            rf"release download {exact} --pattern {_NAME} --dir \.",
            rf"release edit {exact} --tag {exact} --verify-tag --draft=false",
        )
    )


class _Release(NamedTuple):
    draft: bool
    assets: dict[str, dict[str, object]]


def _failed() -> StepFailed:
    return StepFailed("release_tool_failed")


def _tag(version: str) -> str:
    tag = f"v{version}"
    version_from_tag(tag)  # refuses any other form before it reaches a command
    return tag


def _checked_name(name: str) -> str:
    if not re.fullmatch(_NAME, name):
        raise StepFailed("release_tool_refused")
    return name


def _parsed(answer: str) -> _Release:
    """The release `gh release view` describes. Any other shape is a failed command."""
    try:
        value = json.loads(answer)
        draft, listed = value["isDraft"], value["assets"]
        names = [asset["name"] for asset in listed]
    except (ValueError, KeyError, TypeError, RecursionError):
        draft, listed, names = None, None, []
    if (
        type(draft) is not bool
        or type(listed) is not list
        or not all(type(n) is str for n in names)
    ):
        raise _failed()
    if len(set(names)) != len(names):
        refuse_conflict()
    return _Release(draft, dict(zip(names, listed)))


class GitHubHost(HostAdapter):
    """One release per version, under the tag `v<version>` of the CLI repository."""

    def __init__(self, *, token: str) -> None:
        self._token = token
        # Tags created or viewed here. A failed view of one of these never means "no release".
        self._present: set[str] = set()

    def list(self, version: str) -> dict[str, str]:
        tag = _tag(version)
        release = self._find(tag)
        if release is None:
            return {}
        return {name: self._sha256(tag, name, asset) for name, asset in release.assets.items()}

    def put_new(self, version: str, name: str, path: Path) -> None:
        tag = _tag(version)
        _checked_name(name)
        release = self._find(tag)
        if release is None:
            self._gh("create", tag, "--verify-tag", "--draft", "--title", tag, "--notes", "")
            self._present.add(tag)
        elif not release.draft:
            refuse_conflict()  # GitHub takes an upload to a release that is not immutable
        # `gh` names the asset after the file.
        with tempfile.TemporaryDirectory(prefix="decoy-upload-") as folder:
            shutil.copyfile(path, Path(folder) / name)
            with suppress(StepFailed):
                self._gh("upload", tag, name, cwd=Path(folder))
                return
        held = self._find(tag)
        if held is not None and name in held.assets:
            refuse_conflict()
        raise _failed()

    def read_origin(self, version: str, name: str) -> bytes:
        return self._download(_tag(version), _checked_name(name))

    def seal(self, version: str) -> None:
        tag = _tag(version)
        release = self._find(tag)
        if release is None:
            raise _failed()
        if not release.draft:
            refuse_conflict()
        # GitHub makes a missing tag again when it publishes, on a commit nobody checked. `gh`
        # looks for the tag only when it is also given as an option.
        self._gh("edit", tag, "--tag", tag, "--verify-tag", "--draft=false")

    def sealed(self, version: str) -> bool:
        release = self._find(_tag(version))
        return release is not None and not release.draft

    def _gh(self, verb: str, tag: str, *options: str, cwd: Path | None = None) -> str:
        args = ["release", verb, tag, *options, "--repo", _REPO]
        return run_gh(args, token=self._token, allowed=allowed_commands(tag), cwd=cwd)

    def _listed(self, tag: str) -> bool:
        """Whether the release listing, drafts included, holds `tag`."""
        releases = release_net.get_pages(f"/repos/{_REPO}/releases", token=self._token)
        if not all(isinstance(r, dict) and isinstance(r.get("tag_name"), str) for r in releases):
            raise _failed()
        found = sum(release["tag_name"] == tag for release in releases)
        if found > 1:
            refuse_conflict()
        return found == 1

    def _find(self, tag: str) -> _Release | None:
        """The release or draft under `tag`, or None when neither lookup finds one."""
        known = self._listed(tag) or tag in self._present
        try:
            answer = self._gh("view", tag, "--json", "isDraft,assets")
        except StepFailed:
            if known:
                raise
            return None
        self._present.add(tag)
        return _parsed(answer)

    def _sha256(self, tag: str, name: str, asset: dict[str, object]) -> str:
        """The host's own digest of a finished upload, else the digest of a download."""
        digest = asset.get("digest")
        if asset.get("state") == "uploaded" and isinstance(digest, str):
            if found := _DIGEST.fullmatch(digest):
                return found[1]
        return hashlib.sha256(self._download(tag, _checked_name(name))).hexdigest()

    def _download(self, tag: str, name: str) -> bytes:
        with tempfile.TemporaryDirectory(prefix="decoy-download-") as folder:
            self._gh("download", tag, "--pattern", name, "--dir", ".", cwd=Path(folder))
            try:
                return (Path(folder) / name).read_bytes()
            except OSError:
                pass  # refused below
        raise _failed()
