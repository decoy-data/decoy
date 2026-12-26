"""The one network reader of the release tooling (build host only).

HTTPS GET with a size limit and a timeout. A 404 is `None`. A 5xx or a dropped connection is
retried twice. Every other result is `release_fetch_failed`, with nothing of the underlying error:
its text can quote a header or a URL. A redirect is followed only to a host the caller lists, and
the token is never sent there.

It sits in `packaging_tools` so that the published smoke can import it.
"""

from __future__ import annotations

import http.client
import json
import re
import socket
import ssl
import time
import urllib.error
import urllib.request
from collections.abc import Callable
from pathlib import Path
from typing import IO, Any
from urllib.parse import urljoin, urlsplit

from decoy.distribution import release_identity
from packaging_tools.verified_install import StepFailed

API_ORIGIN = "https://api.github.com"
DOWNLOAD_ORIGIN = "https://github.com"
# Where GitHub sends a release asset download.
ASSET_HOSTS = frozenset({"release-assets.githubusercontent.com", "objects.githubusercontent.com"})
_INPUT_REPOS = frozenset({release_identity.ENGINE_REPO, release_identity.NER_MODEL_REPO})
TIMEOUT_SECONDS = 60
BACKOFF_SECONDS = (5.0, 15.0)
_REDIRECTS = frozenset({301, 302, 303, 307, 308})
_MAX_REDIRECTS = 5
_JSON_LIMIT = 16 * 1024 * 1024
ASSET_LIMIT = 1024 * 1024 * 1024  # the largest asset the release tooling reads
_PAGE_SIZE = 100
_MAX_PAGES = 20
_ASSET_PART = re.compile(r"[A-Za-z0-9][A-Za-z0-9._+-]*")
_API_PATH = re.compile(
    rf"/repos/{re.escape(release_identity.CLI_REPO)}/[A-Za-z0-9._~/-]*(\?[A-Za-z0-9._~=&-]*)?"
)
# The site refuses the default agent of urllib with a 403.
_AGENT = {"User-Agent": "decoy-release"}
_API_HEADERS = {"Accept": "application/vnd.github+json", "X-GitHub-Api-Version": "2022-11-28"}
_sleep = time.sleep


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """Redirects come back as errors, so `_read` decides each one."""

    def redirect_request(self, *args: object, **kwargs: object) -> None:
        return None


def _context() -> ssl.SSLContext:
    return ssl.create_default_context()


def _transient(err: Exception) -> bool:
    """The retry rule of `scripts/dev/fetch_ci_binary.py`, which this package cannot import. A test
    holds the two equal."""
    if isinstance(err, urllib.error.HTTPError):
        return err.code >= 500
    if isinstance(err, urllib.error.URLError):
        reason = err.reason
        return isinstance(reason, (TimeoutError, ConnectionError)) or (
            isinstance(reason, socket.gaierror) and reason.errno == socket.EAI_AGAIN
        )
    return isinstance(err, (TimeoutError, ConnectionError, http.client.IncompleteRead))


def _checked_host(url: str) -> str:
    """The host of a plain https URL that carries no credentials."""
    parts = urlsplit(url)
    if parts.scheme != "https" or not parts.hostname or parts.username or parts.password:
        raise ValueError
    return parts.hostname


def _once(url: str, headers: dict[str, str], limit: int) -> tuple[int, str, bytes]:
    """One request: (status, redirect target, body). The body is read for a 200 only."""
    opener = urllib.request.build_opener(
        urllib.request.HTTPSHandler(context=_context()), _NoRedirect()
    )
    request = urllib.request.Request(url, headers=_AGENT | headers, method="GET")
    try:
        response = opener.open(request, timeout=TIMEOUT_SECONDS)
    except urllib.error.HTTPError as err:
        if err.code >= 500:
            raise
        with err:
            return err.code, err.headers.get("Location", ""), b""
    with response:
        return response.status, "", _body(response, limit) if response.status == 200 else b""


def _body(response: IO[bytes], limit: int) -> bytes:
    chunks, size = [], 0
    while chunk := response.read(1 << 20):
        size += len(chunk)
        if size > limit:
            raise ValueError
        chunks.append(chunk)
    # `read(n)` returns quietly when the connection closes early; `length` is what is still owed.
    if getattr(response, "length", None):
        raise http.client.IncompleteRead(b"")
    return b"".join(chunks)


def _request(url: str, headers: dict[str, str], limit: int) -> tuple[int, str, bytes]:
    for attempt in range(len(BACKOFF_SECONDS) + 1):
        try:
            return _once(url, headers, limit)
        except (OSError, http.client.HTTPException) as err:
            if attempt == len(BACKOFF_SECONDS) or not _transient(err):
                raise
            _sleep(BACKOFF_SECONDS[attempt])
    raise AssertionError("unreachable")


def _read(
    url: str, hosts: frozenset[str], limit: int, headers: dict[str, str], token: str | None
) -> bytes | None:
    _checked_host(url)
    sent = headers | ({"Authorization": f"Bearer {token}"} if token else {})
    for _ in range(_MAX_REDIRECTS + 1):
        status, location, body = _request(url, sent, limit)
        if status == 200:
            return body
        if status == 404:
            return None
        if status not in _REDIRECTS or not location:
            break
        url = urljoin(url, location)
        if _checked_host(url) not in hosts:
            break
        sent = headers  # without the token, from here on
    raise ValueError


def _fetch(
    url: str,
    hosts: frozenset[str],
    limit: int,
    token: str | None,
    headers: dict[str, str],
) -> bytes | None:
    """`_read` with every failure as the one refusal. `headers` follow a redirect, so they are
    fixed values of this module and never a credential. An empty token is refused: it would become
    an anonymous read, and GitHub hides drafts from those."""
    if token == "":
        raise StepFailed("release_fetch_failed")
    try:
        return _read(url, hosts, limit, headers, token)
    except (OSError, ValueError, http.client.HTTPException):
        pass
    # Raised outside the `except` block, so the refusal keeps no cause or context.
    raise StepFailed("release_fetch_failed")


def get(url: str, *, hosts: frozenset[str], limit: int, token: str | None = None) -> bytes | None:
    """The bytes at `url`, or None for a 404. `hosts` are the hosts a redirect may name."""
    return _fetch(url, hosts, limit, token, {})


def public_asset(
    version: str,
    name: str,
    *,
    limit: int | None = None,
    read: Callable[..., bytes | None] | None = None,
) -> bytes | None:
    """One file of the public CLI release ``version``, or None for a 404. The one reader of a
    public CLI asset. ``read`` stands in for `get`."""
    return (read or get)(
        release_identity.artifact_url(version, name),
        hosts=ASSET_HOSTS,
        limit=ASSET_LIMIT if limit is None else limit,
    )


def get_json(path: str, *, token: str | None = None) -> Any | None:
    """The decoded answer of the GitHub API for a path under the CLI repository. None means a
    404 and nothing else: a body of JSON `null` is refused."""
    if not _API_PATH.fullmatch(path) or ".." in path:
        raise StepFailed("release_fetch_failed")
    data = _fetch(API_ORIGIN + path, frozenset(), _JSON_LIMIT, token, _API_HEADERS)
    if data is None:
        return None
    try:
        answer = json.loads(data)
    except (ValueError, RecursionError):
        answer = None
    if answer is not None:
        return answer
    raise StepFailed("release_fetch_failed")


def get_pages(path: str, *, token: str | None = None) -> list[Any]:
    """Every item of a paged listing under the CLI repository, read up to its first short page.
    Anything else, a 404 included, is refused."""
    items: list[Any] = []
    for page in range(1, _MAX_PAGES + 1):
        listed = get_json(f"{path}?per_page={_PAGE_SIZE}&page={page}", token=token)
        if not isinstance(listed, list):
            break
        items.extend(listed)
        if len(listed) < _PAGE_SIZE:
            return items
    raise StepFailed("release_fetch_failed")


def asset_names(version: str) -> frozenset[str]:
    """Every asset name of the public release `v<version>`, over all pages."""
    repo = f"/repos/{release_identity.CLI_REPO}"
    release = get_json(f"{repo}/releases/tags/v{version}")
    number = release.get("id") if isinstance(release, dict) else None
    if type(number) is not int:
        raise StepFailed("release_fetch_failed")
    listed = get_pages(f"{repo}/releases/{number}/assets")
    if not all(isinstance(asset, dict) and isinstance(asset.get("name"), str) for asset in listed):
        raise StepFailed("release_fetch_failed")
    return frozenset(asset["name"] for asset in listed)


class ReleaseAssets:
    """The release-input repositories as an `AssetSource` of `_rel_inputs`."""

    def fetch(self, repo: str, tag: str, name: str, dest: Path) -> None:
        """Write one release asset to `dest`. Raise FileNotFoundError when it does not exist."""
        if repo not in _INPUT_REPOS or not all(map(_ASSET_PART.fullmatch, (tag, name))):
            raise StepFailed("release_fetch_failed")
        url = f"{DOWNLOAD_ORIGIN}/{repo}/releases/download/{tag}/{name}"
        data = get(url, hosts=ASSET_HOSTS, limit=ASSET_LIMIT)
        if data is None:
            raise FileNotFoundError
        dest.write_bytes(data)
