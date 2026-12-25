"""The GitHub release of the CLI repository as a `HostAdapter`, over `gh` (build host only).

`gh` owns paging of assets, uploads and media types. It cannot say whether a release is missing or
the lookup failed, because its output on a failure is dropped. So the lookup reads the release
listing through the shared network reader, and only a listing read to its end without the tag
counts as "no release". The token needs write access: GitHub leaves drafts out of the listing of a
read-only caller.
"""

from __future__ import annotations

import hashlib
import json
import re
import shutil
import tempfile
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
_PAGE_SIZE = 100
_MAX_PAGES = 20
# A release file name: it can be neither an option, a path, a label (`#`) nor a glob.
_NAME = r"[A-Za-z0-9][A-Za-z0-9._-]*"
_TAG = r"v[0-9]+\.[0-9]+\.[0-9]+(rc[0-9]+)?"
_DIGEST = re.compile(r"sha256:([0-9a-f]{64})")
# Every command this module may run. None deletes, overwrites, calls the API or picks a commit.
ALLOWED = tuple(
    re.compile(f"{command} --repo {re.escape(_REPO)}")
    for command in (
        rf"release view {_TAG} --json isDraft,assets",
        rf"release create {_TAG} --verify-tag --draft --title {_TAG} --notes ",
        rf"release upload {_TAG} {_NAME}",
        rf"release download {_TAG} --pattern {_NAME} --dir \.",
        rf"release edit {_TAG} --draft=false",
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
        # Tags seen or created here. The listing can lag behind a create, and a second create
        # would give the tag a second draft.
        self._present: set[str] = set()

    def list(self, version: str) -> dict[str, str]:
        tag = _tag(version)
        if not self._exists(tag):
            return {}
        assets = self._view(tag).assets
        return {name: self._sha256(tag, name, asset) for name, asset in assets.items()}

    def put_new(self, version: str, name: str, path: Path) -> None:
        tag = _tag(version)
        _checked_name(name)
        if not self._exists(tag):
            self._gh("create", tag, "--verify-tag", "--draft", "--title", tag, "--notes", "")
            self._present.add(tag)
        elif not self._view(tag).draft:
            refuse_conflict()  # GitHub takes an upload to a release that is not immutable
        # `gh` names the asset after the file.
        with tempfile.TemporaryDirectory(prefix="decoy-upload-") as folder:
            shutil.copyfile(path, Path(folder) / name)
            try:
                self._gh("upload", tag, name, cwd=Path(folder))
                return
            except StepFailed:
                if name not in self._view(tag).assets:
                    raise
        refuse_conflict()

    def read_origin(self, version: str, name: str) -> bytes:
        return self._download(_tag(version), _checked_name(name))

    def seal(self, version: str) -> None:
        tag = _tag(version)
        if not self._exists(tag):
            raise _failed()
        if not self._view(tag).draft:
            refuse_conflict()
        self._gh("edit", tag, "--draft=false")

    def sealed(self, version: str) -> bool:
        tag = _tag(version)
        return self._exists(tag) and not self._view(tag).draft

    def _gh(self, verb: str, tag: str, *options: str, cwd: Path | None = None) -> str:
        args = ["release", verb, tag, *options, "--repo", _REPO]
        return run_gh(args, token=self._token, allowed=ALLOWED, cwd=cwd)

    def _exists(self, tag: str) -> bool:
        """Whether a release or draft holds `tag`. False only for a listing read to its end."""
        if tag in self._present:
            return True
        found = 0
        for page in range(1, _MAX_PAGES + 1):
            path = f"/repos/{_REPO}/releases?per_page={_PAGE_SIZE}&page={page}"
            listed = release_net.get_json(path, token=self._token)
            if not isinstance(listed, list) or not all(
                isinstance(release, dict) and isinstance(release.get("tag_name"), str)
                for release in listed
            ):
                break  # a 404 too: the repository is not visible to this token
            found += sum(release["tag_name"] == tag for release in listed)
            if len(listed) < _PAGE_SIZE:
                if found > 1:
                    refuse_conflict()
                if found:
                    self._present.add(tag)
                return bool(found)
        raise _failed()

    def _view(self, tag: str) -> _Release:
        return _parsed(self._gh("view", tag, "--json", "isDraft,assets"))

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
