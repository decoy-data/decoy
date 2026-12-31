"""The one first-party outbound function: `open_url(url, purpose)`.

Every urllib request the CLI opens goes through here, under a named purpose. A purpose fixes
the schemes it may open and what it does with a redirect, so a flag, a version document or a
redirect hop cannot move a request to a scheme the purpose never allowed (`file:` for a
webhook, `http:` for an installer download).

| purpose            | schemes     | redirects                                                |
| `upgrade_document` | https, file | https to https only                                      |
| `upgrade_artifact` | https, file | https to https only (release downloads redirect to a CDN)|
| `update_check`     | https       | none                                                     |
| `notify_webhook`   | https, http | none                                                     |
| `notify_slack`     | https       | none                                                     |
| `otel`             | http, https | not opened here; `otel_endpoint_problem` is its rule     |

The URL is read once: the scheme that is checked is the scheme urllib dispatches on. A refusal
names the purpose and a well-known scheme only, never the URL, its credentials or its query,
and is raised outside any `except`, so no exception context carries the value.

The SMTP channel of `decoy.notify` opens its own connection; `tls_context` is its TLS.
"""

from __future__ import annotations

import contextlib
import ipaddress
import re
import ssl
import urllib.request
from collections.abc import Callable, Iterator, Mapping
from dataclasses import dataclass
from typing import Any, Literal
from urllib.parse import urljoin, urlsplit

Purpose = Literal[
    "upgrade_document", "upgrade_artifact", "update_check", "notify_webhook", "notify_slack", "otel"
]


@dataclass(frozen=True)
class _Rule:
    schemes: frozenset[str]
    redirects: Literal["none", "https_only"]
    scheme_code: str


_UPGRADE = "url_scheme_refused"
_NOTIFY = "notify_url_scheme_refused"
_RULES: dict[str, _Rule] = {
    "upgrade_document": _Rule(frozenset({"https", "file"}), "https_only", _UPGRADE),
    "upgrade_artifact": _Rule(frozenset({"https", "file"}), "https_only", _UPGRADE),
    "update_check": _Rule(frozenset({"https"}), "none", _UPGRADE),
    "notify_webhook": _Rule(frozenset({"https", "http"}), "none", _NOTIFY),
    "notify_slack": _Rule(frozenset({"https"}), "none", _NOTIFY),
    "otel": _Rule(frozenset({"https", "http"}), "none", _UPGRADE),
}
# Schemes that may appear in a refusal. Any other scheme text could be user data.
_NAMEABLE = frozenset({"http", "https", "file", "ftp", "data", "gopher", "ws", "wss"})
# Every request through `open_url` names Decoy. The default agent of urllib gives away the Python
# version, and the host of the update document refuses it with a 403.
_USER_AGENT = "decoy"
_URL_CHARS = re.compile(r"[\x21-\x7e]+")


class OutboundRefused(Exception):
    """A purpose refused a scheme or a redirect hop. `code` is the `--json` error code."""

    def __init__(self, code: str, purpose: Purpose, scheme: str | None) -> None:
        shown = scheme if scheme in _NAMEABLE else "other"
        super().__init__(f"{purpose}: {code.removesuffix('_refused').replace('_', ' ')} ({shown})")
        self.code = code
        self.purpose = purpose


def allowed_schemes(purpose: Purpose) -> tuple[str, ...]:
    return tuple(sorted(_RULES[purpose].schemes))


def _scheme_of(url: str) -> str | None:
    # The Request is built with the same reader urllib dispatches on, so the checked scheme
    # is the opened scheme (leading whitespace, control characters and `<URL:...>` included).
    try:
        return urllib.request.Request(url).type.lower()
    except ValueError:
        return None


def check_scheme(url: str, purpose: Purpose) -> None:
    """Raise `OutboundRefused` unless `purpose` may open `url`'s scheme."""
    rule = _RULES[purpose]
    scheme = _scheme_of(url)
    if scheme is not None and scheme in rule.schemes:
        return
    raise OutboundRefused(rule.scheme_code, purpose, scheme)


class RefuseRedirects(urllib.request.HTTPRedirectHandler):
    # Returning None makes urllib raise HTTPError for the 3xx instead of following it, so a
    # redirect can never send the request (and the user's IP) to a second host.
    def redirect_request(self, req, fp, code, msg, headers, newurl):  # type: ignore[no-untyped-def]
        return None


class _PurposeRedirects(urllib.request.HTTPRedirectHandler):
    def __init__(self, purpose: Purpose) -> None:
        self._purpose = purpose

    def http_error_302(self, req, fp, code, msg, headers):  # type: ignore[no-untyped-def]
        # urllib refuses `file:` and unknown schemes itself, with an HTTPError that quotes the
        # target. Checking here, before it does, gives every refused hop the same value-free
        # error and re-checks each hop against this purpose before the next request is built.
        target = headers.get("location") or headers.get("uri")
        if target is not None:
            scheme = _scheme_of(urljoin(req.full_url, target))
            if scheme != "https" or req.type != "https":
                fp.close()
                raise OutboundRefused("url_redirect_refused", self._purpose, scheme)
        return super().http_error_302(req, fp, code, msg, headers)

    http_error_301 = http_error_303 = http_error_307 = http_error_308 = http_error_302


def redirect_handler(purpose: Purpose) -> urllib.request.HTTPRedirectHandler:
    if _RULES[purpose].redirects == "none":
        return RefuseRedirects()
    return _PurposeRedirects(purpose)


def _open(
    opener: urllib.request.OpenerDirector, req: urllib.request.Request, timeout: float | None
):
    return opener.open(req) if timeout is None else opener.open(req, timeout=timeout)


def open_url(
    url: str,
    purpose: Purpose,
    *,
    timeout: float | None = None,
    data: bytes | None = None,
    method: str | None = None,
    headers: Mapping[str, str] | None = None,
    user_agent: str = _USER_AGENT,
) -> Any:
    """Open `url` for `purpose` and return the response (a context manager).

    Raises `OutboundRefused` for a scheme or a redirect hop the purpose does not allow; any
    other failure is urllib's own (`URLError`, `HTTPError`, `OSError`).
    """
    if purpose == "otel":
        raise ValueError("the otel purpose is applied by the telemetry exporter, not opened here")
    check_scheme(url, purpose)
    req = urllib.request.Request(url, data=data, method=method, headers=dict(headers or {}))
    opener = urllib.request.build_opener(redirect_handler(purpose))
    opener.addheaders = [("User-Agent", user_agent)]  # replaces urllib's own entry
    return _open(opener, req, timeout)


def _is_loopback(host: str) -> bool:
    if host == "localhost":
        return True
    try:
        addr = ipaddress.ip_address(host)
    except ValueError:
        return False
    if addr.version == 4:
        return addr in ipaddress.ip_network("127.0.0.0/8")
    return addr == ipaddress.IPv6Address("::1")


class TlsStepFailed(Exception):
    """TLS was being set up and it failed, for another reason than the certificate."""


def tls_context(*, verify: bool) -> ssl.SSLContext:
    """A client context whose handshake, after STARTTLS or from the first byte, says that the
    TLS step is what failed: a reset or a timeout there looks like any other one outside it."""
    context = ssl.create_default_context()
    if not verify:  # nothing secret is sent: checked no more than `smtplib` does by itself
        context.check_hostname = False
        context.verify_mode = ssl.CERT_NONE
    handshake = context.wrap_socket

    def wrap(*args: object, **kwargs: object) -> ssl.SSLSocket:
        try:
            return handshake(*args, **kwargs)  # type: ignore[arg-type]
        except ssl.SSLCertVerificationError:
            raise
        except OSError:
            failed = TlsStepFailed()
        raise failed  # outside the handler, so it carries no context

    context.wrap_socket = wrap  # type: ignore[method-assign]
    return context


@contextlib.contextmanager
def closed_when_interrupted(close: Callable[[], None]) -> Iterator[None]:
    """Close a connection as it is when an interrupt cuts a command on it, and pass the interrupt
    on. A goodbye would read the answer to the cut command, take it for a bad one and replace
    the interrupt with that error."""
    try:
        yield
    except KeyboardInterrupt:
        close()
        raise


OtelFault = Literal["not_url", "scheme_host", "credentials", "query", "cleartext_headers"]


def otel_endpoint_fault(endpoint: str, *, has_headers: bool) -> OtelFault | None:
    """The `otel` purpose's rule: which closed rule refuses a collector URL, or None.

    A URL that is not plain `http(s)://host[:port]/path` is refused, and so are credential
    headers over cleartext to a non-loopback host. The answer is a rule name, never text from
    the URL."""
    if not _URL_CHARS.fullmatch(endpoint):
        return "not_url"
    try:
        parts = urlsplit(endpoint)
        host, _port = (parts.hostname or "").lower(), parts.port
    except ValueError:
        return "not_url"
    if parts.scheme not in _RULES["otel"].schemes or not host:
        return "scheme_host"
    if "@" in parts.netloc:
        return "credentials"
    if parts.query or parts.fragment or endpoint.endswith(("?", "#")):
        return "query"
    if has_headers and parts.scheme == "http" and not _is_loopback(host):
        return "cleartext_headers"
    return None


def otel_endpoint_problem(
    endpoint: str, *, has_headers: bool, setting: str, headers_setting: str
) -> str | None:
    """Why a collector URL is refused, or None. The text names the setting, never the value."""
    fault = otel_endpoint_fault(endpoint, has_headers=has_headers)
    if fault == "not_url":
        return f"{setting}: not a URL"
    if fault == "scheme_host":
        return f"{setting}: must be an http:// or https:// URL with a host"
    if fault == "credentials":
        return f"{setting}: must not carry credentials; use {headers_setting}"
    if fault == "query":
        return f"{setting}: must not carry a query string or fragment"
    if fault == "cleartext_headers":
        return f"{headers_setting} needs an https:// {setting} (http only for a loopback host)"
    return None
