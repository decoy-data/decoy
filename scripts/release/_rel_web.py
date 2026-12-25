"""The decoy-web commit of a release: the site files, one commit on a `release/cli-*` branch and
the pull request (build host only).

This is the only release module that writes to decoy-web. The token travels in a child's
environment: in the git configuration variables for the calls that reach the remote, and in
`GH_TOKEN` for the GitHub command line. It is never an argument, a stored remote or a file. Git
runs with no user or system configuration, no hooks and no child output passed on. Calls that
reach the remote also run outside the checkout, so its configuration cannot change them. A
refusal is one `ReleaseCode` raised as `StepFailed`.
"""

from __future__ import annotations

import base64
import hashlib
import json
import os
import re
import tempfile
from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

import _rel_gh
import _rel_inputs  # noqa: F401  (puts the repo root on sys.path)
from packaging_tools import candidate, release_net, sign_release
from packaging_tools.channel_document import ChannelFiles
from packaging_tools.release_inventory import Inventory
from packaging_tools.verified_install import StepFailed

from decoy.distribution import release_identity, signing

SITE_DIR = "src/cli"


# The names come from the one function that makes release file names. With no targets it lists
# only the files whose names carry no version.
_NAMES = candidate.expected_release_set("0.0.0", frozenset())


def _with_sidecars(primary: str) -> tuple[str, ...]:
    return tuple(n for n, rule in _NAMES.items() if primary in (n, rule.of))


_CHANNEL = _with_sidecars(candidate.VERSION_DOCUMENT)
_INSTALLER = _with_sidecars(candidate.INSTALLERS[0])


def _paths(names: tuple[str, ...]) -> frozenset[str]:
    return frozenset(f"{SITE_DIR}/{name}" for name in names)


# What a run of each mode commits: only a publish may change the installer.
_COMMITTED = {
    "publish": _paths(_CHANNEL + _INSTALLER),
    "resign": _paths(_CHANNEL),
    "rollback": _paths(_CHANNEL),
}

_BRANCH = r"release/cli-(publish|resign|rollback)-[1-9][0-9]*-[1-9][0-9]*"
_REPO = re.escape(release_identity.WEB_REPO)
_PR_URL = re.compile(rf"https://github\.com/{_REPO}/pull/[1-9][0-9]*")
_TITLE = "chore(cli): update the CLI site files for {version}"
_BODY = "Version: {version}\nSerial: {serial}\nRelease key fingerprint: {fingerprint}"
_VERSION = r"[0-9A-Za-z.]+"
# The only two shapes this module may give `_rel_gh.run_gh`.
_GH_SHAPES = (
    re.compile(
        rf"pr create --repo {_REPO} --base main --head {_BRANCH} --title "
        + re.escape(_TITLE).replace(re.escape("{version}"), _VERSION)
        + rf" --body Version: {_VERSION}\nSerial: [1-9][0-9]*\n"
        + rf"Release key fingerprint: {signing.FINGERPRINT.pattern}"
    ),
    re.compile(rf"pr list --repo {_REPO} --head {_BRANCH} --state all --json number"),
)

# Set for every git call, above whatever the checkout's own configuration says.
_GIT_CONFIG = (
    ("core.autocrlf", "false"),
    ("core.fsmonitor", "false"),
    ("core.hooksPath", os.devnull),
    ("commit.gpgSign", "false"),
)
_IDENTITY_NAMES = (
    "GIT_AUTHOR_NAME",
    "GIT_AUTHOR_EMAIL",
    "GIT_COMMITTER_NAME",
    "GIT_COMMITTER_EMAIL",
)


# ---------------------------------------------------------------- the site files


def _site_dir(checkout: Path) -> Path:
    """`src/cli` of ``checkout``, which must be the top of a git checkout: inside a plain folder
    git would act on whatever repository holds it. A link on the way is refused."""
    top = Path(checkout).resolve()
    source, target = top / "src", top / SITE_DIR
    if not (top / ".git").exists() or source.is_symlink() or target.is_symlink():
        raise StepFailed("web_files_mismatch")
    return target


def _installer_files(release_set: Path, inventory: Inventory) -> dict[str, bytes]:
    """`install.sh` and its sidecars from the release set, only with the inventory's bytes."""
    files: dict[str, bytes] = {}
    try:
        for name in _INSTALLER:
            data = (Path(release_set) / name).read_bytes()
            if hashlib.sha256(data).hexdigest() == inventory.files.get(name):
                files[name] = data
    except OSError:
        pass  # refused below
    if len(files) != len(_INSTALLER):
        raise StepFailed("web_files_mismatch")
    return files


def _write_and_compare(target: Path, files: Mapping[str, bytes]) -> bool:
    try:
        target.mkdir(parents=True, exist_ok=True)
        if any((target / name).is_symlink() for name in files):
            return False
        for name, data in files.items():
            sign_release.write_atomic(target / name, data)
        return all((target / name).read_bytes() == data for name, data in files.items())
    except OSError:
        return False


@dataclass(frozen=True)
class StagedFiles:
    """What `stage_site_files` checked: the mode and the SHA-256 of each file by its path in
    decoy-web. `commit_and_push` commits these bytes or nothing."""

    mode: str
    files: Mapping[str, str]


def stage_site_files(
    checkout: Path,
    *,
    mode: str,
    channel: ChannelFiles,
    installer: Path | None,
    inventory: Inventory,
) -> StagedFiles:
    """Write the site files into ``checkout``, compare them byte for byte and return their record.
    ``channel`` is what `channel_document.check_channel_files` returned. ``installer`` is the
    checked release set of a publish, and None for a re-sign or a rollback, which leave
    `install.sh` as it is."""
    files = dict(channel.files)
    if (
        set(files) != set(_CHANNEL)
        or mode not in _COMMITTED
        or (installer is not None) is not (mode == "publish")
    ):
        raise StepFailed("web_files_mismatch")
    if installer is not None:
        files |= _installer_files(installer, inventory)
    if not _write_and_compare(_site_dir(checkout), files):
        raise StepFailed("web_files_mismatch")
    digests = {f"{SITE_DIR}/{n}": hashlib.sha256(data).hexdigest() for n, data in files.items()}
    return StagedFiles(mode, digests)


# ---------------------------------------------------------------- git


def _check_branch(branch: str) -> str:
    """The one gate on a branch name: nothing but the `release/cli-*` shape of a run is ever
    created, pushed or deleted. Returns the mode the name carries."""
    found = re.fullmatch(_BRANCH, branch)
    if found is None:
        raise StepFailed("web_push_refused")
    return found.group(1)


def _check_token(token: str) -> None:
    if not token:
        raise StepFailed("release_tool_refused")


def _remote_url() -> str:
    return f"{release_net.DOWNLOAD_ORIGIN}/{release_identity.WEB_REPO}.git"


def _auth_config(token: str) -> tuple[tuple[str, str], ...]:
    """The token as one authorization header for the push host, which no redirect is followed
    with."""
    basic = base64.b64encode(f"x-access-token:{token}".encode()).decode("ascii")
    return (
        (f"http.{release_net.DOWNLOAD_ORIGIN}/.extraheader", f"AUTHORIZATION: basic {basic}"),
        ("http.followRedirects", "false"),
    )


def _git_bytes(
    checkout: Path, *args: str, code: str = "release_tool_failed", token: str | None = None
) -> bytes:
    """The output of one git command in ``checkout``. A failure is ``code``, with nothing from
    git. Only a call that is given ``token`` carries it."""
    config = _GIT_CONFIG + (_auth_config(token) if token is not None else ())
    env = {
        "GIT_CONFIG_GLOBAL": os.devnull,
        "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_TERMINAL_PROMPT": "0",
        "GIT_CONFIG_COUNT": str(len(config)),
    }
    env |= dict(zip(_IDENTITY_NAMES, release_identity.WEB_COMMIT_IDENTITY))
    for index, (key, value) in enumerate(config):
        env |= {f"GIT_CONFIG_KEY_{index}": key, f"GIT_CONFIG_VALUE_{index}": value}
    output = _rel_gh.run_with_token("git", args, env=env, cwd=checkout)
    if output is None:
        raise StepFailed(code)
    return output


def _git(
    checkout: Path, *args: str, code: str = "release_tool_failed", token: str | None = None
) -> str:
    return _git_bytes(checkout, *args, code=code, token=token).decode("utf-8", errors="replace")


def _nul_fields(text: str) -> list[str]:
    return [field for field in text.split("\0") if field]


def _changed_site_paths(checkout: Path, committed: frozenset[str]) -> list[str]:
    """``committed`` in order, after refusing every change outside it (untracked, staged or
    modified) and any of its paths that is gone or not a regular file."""
    target = _site_dir(checkout)
    status = _git(checkout, "status", "--porcelain", "--no-renames", "--untracked-files=all", "-z")
    if not {entry[3:] for entry in _nul_fields(status)} <= committed:
        raise StepFailed("web_files_mismatch")
    for path in committed:
        file = target / Path(path).name
        if file.is_symlink() or not file.is_file():
            raise StepFailed("web_files_mismatch")
    return sorted(committed)


@contextmanager
def _empty_repo() -> Iterator[Path]:
    """Where every call that reaches decoy-web runs: a new bare repository, so no rewrite rule or
    push setting stored in a checkout can redirect a call or add a ref to it."""
    with tempfile.TemporaryDirectory(prefix="decoy-push-") as tmp:
        _git(Path(tmp), "init", "-q", "--bare")
        yield Path(tmp)


@contextmanager
def _remote_repo(checkout: Path) -> Iterator[Path]:
    """An `_empty_repo` that borrows the objects of ``checkout`` and none of its configuration."""
    with _empty_repo() as repo:
        objects = Path(checkout) / _git(checkout, "rev-parse", "--git-path", "objects").strip()
        (repo / "objects" / "info" / "alternates").write_text(f"{objects.resolve()}\n", "utf-8")
        yield repo


def _remote_ref(repo: Path, ref: str, token: str) -> str | None:
    """The commit decoy-web holds under exactly ``ref``, or None. `ls-remote` also lists a ref
    whose name only ends like ``ref``."""
    listed = _git(repo, "ls-remote", _remote_url(), ref, code="web_push_refused", token=token)
    for line in listed.splitlines():
        commit, _, name = line.partition("\t")
        if name == ref:
            return commit
    return None


def _push(repo: Path, token: str, *what: str) -> None:
    _git(repo, "push", "-q", _remote_url(), *what, code="web_push_refused", token=token)


def commit_and_push(
    checkout: Path, branch: str, message: str, token: str, *, staged: StagedFiles
) -> None:
    """Commit the files of ``staged`` on the new branch ``branch`` under
    `release_identity.WEB_COMMIT_IDENTITY`, then push that one commit to decoy-web. The branch
    must be of the mode that was staged, and the commit must hold the staged bytes. ``checkout``
    must be on the current `main`."""
    mode = _check_branch(branch)
    _check_token(token)
    committed = _COMMITTED[mode]
    if staged.mode != mode or set(staged.files) != committed:
        raise StepFailed("web_files_mismatch")
    paths = _changed_site_paths(checkout, committed)
    # The commit goes on the current `main` of decoy-web and nothing else, so the pull request
    # holds the release commit alone.
    head = _git(checkout, "rev-parse", "--verify", "HEAD").strip()
    with _remote_repo(checkout) as repo:
        if _remote_ref(repo, "refs/heads/main", token) != head:
            raise StepFailed("web_push_refused")
    _git(checkout, "checkout", "-q", "-b", branch)
    # Forced, so that an ignore rule cannot leave a site file out of the commit.
    _git(checkout, "add", "-f", "--", *paths)
    if not _nul_fields(_git(checkout, "diff", "--cached", "--name-only", "-z")):
        raise StepFailed("web_files_mismatch")
    _git(checkout, "commit", "-q", "-m", message)
    identity = _git(checkout, "log", "-1", "--format=%an%x00%ae%x00%cn%x00%ce")
    if tuple(identity.removesuffix("\n").split("\0")) != release_identity.WEB_COMMIT_IDENTITY:
        raise StepFailed("web_commit_identity_mismatch")
    # The file can have changed since it was staged, and a repository attribute can convert it on
    # its way in. So the committed bytes are compared, not the file.
    for path in paths:
        blob = _git_bytes(checkout, "cat-file", "blob", f"HEAD:{path}")
        if hashlib.sha256(blob).hexdigest() != staged.files[path]:
            raise StepFailed("web_files_mismatch")
    commit = _git(checkout, "rev-parse", "--verify", "HEAD").strip()
    with _remote_repo(checkout) as repo:
        _push(repo, token, f"{commit}:refs/heads/{branch}")


def remove_branch(branch: str, token: str) -> None:
    """Delete this run's branch from decoy-web. A branch that has a pull request in any state is
    kept: GitHub can open one and lose the answer, and a delete would close it. A branch that was
    never pushed is nothing to do."""
    _check_branch(branch)
    _check_token(token)
    if _pull_requests(branch, token):
        return
    ref = f"refs/heads/{branch}"
    with _empty_repo() as repo:
        if _remote_ref(repo, ref, token) is not None:
            _push(repo, token, "--delete", ref)


# ---------------------------------------------------------------- the pull request


def _pull_requests(branch: str, token: str) -> list[object]:
    query = [*("pr", "list", "--repo", release_identity.WEB_REPO), "--head", branch]
    answer = _rel_gh.run_gh(
        [*query, "--state", "all", "--json", "number"], token=token, allowed=_GH_SHAPES
    )
    try:
        found = json.loads(answer)
    except (ValueError, RecursionError):
        found = None
    if not isinstance(found, list):
        raise StepFailed("release_tool_failed")
    return found


def open_pull_request(branch: str, *, version: str, serial: int, token: str) -> str:
    """Open the pull request of ``branch`` against decoy-web `main` and return its URL. The body
    is fixed: version, serial and the fingerprint of the committed release key."""
    _check_branch(branch)
    if not candidate.is_release_version(version) or type(serial) is not int or serial < 1:
        raise StepFailed("release_tool_refused")
    fingerprint = signing.fingerprint(candidate.committed_pins().main_pem)
    title = _TITLE.format(version=version)
    body = _BODY.format(version=version, serial=serial, fingerprint=fingerprint)
    target = ["--repo", release_identity.WEB_REPO, "--base", "main", "--head", branch]
    url = _rel_gh.run_gh(
        ["pr", "create", *target, "--title", title, "--body", body],
        token=token,
        allowed=_GH_SHAPES,
    ).strip()
    if not _PR_URL.fullmatch(url):
        raise StepFailed("release_tool_failed")
    return url
