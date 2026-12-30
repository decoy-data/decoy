"""Safe components of a URL, for anything that prints, logs or records one.

A URL can carry `user:password@` and a query string, and an incoming-webhook URL carries its
token in the path. This module is the one parser: it returns scheme, host, port and path and
never the user, the password or the query. Callers pick what they may show; a log line or a
recorded path takes `host`, `netloc` or `redacted_location`; `netloc` keeps the port, and the
notify result takes `host` alone.

Report output goes through one display boundary (`display_text`, `display_location`,
`display_copy`). A span scanner finds each location in a string and shows it as
`scheme://host[:port]`, `//host` or `(remote location)`. Parsers disagree on where a pasted
password ends: RFC parsers (CPython `urllib.parse`, urllib3, yarl, pip `redact_auth_from_url`,
sentry-python `sanitize_url`) split on the last `@` before the first `/ ? #`; DSN parsers (libpq,
git `transport_anonymize_url`, SQLAlchemy) split on the first `@`, and SQLAlchemy lets `/ ? #`
and spaces into the password. The scanner takes the widest reading: everything from the
authority start to the last `@` on the line is userinfo, and a host is shown only when that
userinfo holds no whitespace, `/ ? # @` or backslash. The shown form is built from parsed parts,
as pip, Sentry and yarl `URL.origin()` do, never by deleting from the raw text. The rules and
their table: `docs/plans/2026-11-28-d6-manifest-display-boundary.md`, section 1.

A user's name or path inside a printed command also goes through here (`path_arg`, `name_arg`
and the command builders): a reader copies the line into a shell, so each value must arrive
there as one argument with its own text.

Parsing is `urllib.parse.urlsplit`; a bad port or an unparseable URL gives `None`, not an
error carrying the text.
"""

from __future__ import annotations

import os
import re
import shlex
import unicodedata
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Final, overload
from urllib.parse import urlsplit

_UNKNOWN_LOCATION = "(remote location)"
FILE_PLACEHOLDER = "<your-file>"
# A Windows argument that needs no quotes.
_PLAIN_WINDOWS = re.compile(r"[A-Za-z0-9._\\/:~-]+")
# What double quotes hold as text in both PowerShell and cmd.exe, beside letters and digits of
# any script. Everything else gets a placeholder.
_QUOTABLE_WINDOWS = frozenset("._\\/:~- ()+=,@#[]{}'")
# Letters, combining marks (a macOS name is often decomposed) and decimal digits.
_NAME_CATEGORIES = frozenset({"Lu", "Ll", "Lt", "Lm", "Lo", "Mn", "Mc", "Nd"})
_WINDOWS = os.name == "nt"


@dataclass(frozen=True)
class SafeUrl:
    """The parts of a URL that hold no credential. `host` has its IPv6 brackets."""

    scheme: str
    host: str
    port: int | None
    path: str

    @property
    def netloc(self) -> str:
        """`host` or `host:port`."""
        return self.host if self.port is None else f"{self.host}:{self.port}"


def safe_url_parts(url: str) -> SafeUrl | None:
    """The scheme, host, port and path of `url`; None when it has no host or a bad port."""
    try:
        parts = urlsplit(url)
        host = parts.hostname
        port = parts.port  # raises ValueError for a bad port
    except ValueError:
        return None
    if not host or parts.netloc.count("@") > 1:
        return None
    if ":" in host:  # an IPv6 literal loses its brackets in `hostname`
        host = f"[{host}]"
    return SafeUrl(scheme=parts.scheme, host=host, port=port, path=parts.path)


# Span starts. S1: `://` after a run of scheme characters, or a collapsed `scheme:/` whose run is
# at least two characters with a letter (so `C:/` stays a drive). The lookbehind makes a span take
# in the whole run, so a second pass meets the same run and the scan is idempotent. S2: a bare
# `//` after a character that cannot be part of a path.
_RUN = r"[A-Za-z0-9+.\-]"
_START = re.compile(
    rf"(?<!{_RUN})(?P<s1a>{_RUN}*)://"
    rf"|(?<!{_RUN})(?P<s1b>{_RUN}*[A-Za-z]{_RUN}+):/(?!/)"
    r"|(?<![A-Za-z0-9._~/\-])(?P<s2>//)(?=[^\s/])"
)
_SCHEME_MARK = re.compile(rf"{_RUN}*://|{_RUN}*[A-Za-z]{_RUN}+:/")
_WHITESPACE = re.compile(r"\s")
_SEGMENT = re.compile(r"[^/?#\s]*")
_PREFIX = re.compile(r"[^/?#\r\n]*")
# A userinfo holding one of these cannot be told apart from a host, a path or a second password.
_BAD_USERINFO = re.compile(r"[\s/?#@\\]")
_AUTHORITY = re.compile(r"//([^/?#\s][^/?#]*)")
_CLOSERS = {">": "<", ")": "(", "]": "[", "}": "{", '"': '"', "'": "'", "`": "`"}
_LINE_BREAK = re.compile(r"(\r\n|\r|\n)")


def _line_end(text: str, pos: int) -> int:
    ends = [i for i in (text.find("\r", pos), text.find("\n", pos)) if i >= 0]
    return min(ends, default=len(text))


def _netloc(body: str, at: int) -> str | None:
    """The `host[:port]` to show for the authority that starts `body`, or None (fail closed).

    `at` is the index of the userinfo `@` in `body`, or -1 when there is no userinfo.
    """
    if at >= 0 and _BAD_USERINFO.search(body, 0, at):
        return None
    host = _SEGMENT.match(body, at + 1)
    assert host is not None  # the segment pattern also matches the empty string
    if "\\" in host.group():
        return None
    parts = safe_url_parts(f"x://{host.group()}")
    return None if parts is None else parts.netloc


def _end(text: str, start: int, a: int, at: int, whole: bool) -> int:
    """Where a span ends: the next whitespace after its host; a closer matching the opener
    just before the span stays outside it."""
    if whole:
        return len(text)
    found = _WHITESPACE.search(text, a if at < 0 else at + 1)
    end = len(text) if found is None else found.start()
    if end > a and start > 0 and _CLOSERS.get(text[end - 1]) == text[start - 1]:
        return end - 1
    return end


def _last_at(text: str, a: int) -> int:
    """The last `@` on the line from `a`, or -1: the widest reading of where userinfo ends."""
    return text.rfind("@", a, _line_end(text, a))


def _userinfo_at(text: str, a: int, share: bool) -> int:
    """The userinfo `@` of the span whose authority starts at `a`, or -1 for none.

    The one place that decides where userinfo ends, for every span kind. A scheme span always
    owns the last `@` on the line. A bare `//` span owns it when its prefix (up to `/ ? #` or the
    line end, spaces included) holds an `@`, or a `:` with an `@` later, or when its first token
    holds another authority start (a scheme mark or an inner `//`); else it is an ordinary share.
    """
    at = _last_at(text, a)
    if at < 0 or not share:
        return at
    line_end = _line_end(text, a)
    prefix = _PREFIX.match(text, a, line_end)
    assert prefix is not None
    colon = prefix.group().find(":")
    if "@" in prefix.group() or (colon >= 0 and at > a + colon):
        return at
    blank = _WHITESPACE.search(text, a, line_end)
    token = text[a : line_end if blank is None else blank.start()]
    return at if "//" in token or _SCHEME_MARK.search(token) else -1


def _scheme_span(text: str, start: int, a: int, run: str, whole: bool) -> tuple[int, str]:
    at = _userinfo_at(text, a, share=False)
    end = _end(text, start, a, at, whole)
    netloc = _netloc(text[a:end], at - a if at >= 0 else -1)
    if netloc is None or not run[:1].isalpha():
        return end, _UNKNOWN_LOCATION
    return end, f"{run.lower()}://{netloc}"


def _share_span(text: str, start: int, a: int, whole: bool) -> tuple[int, str | None]:
    """A bare `//` span: (end, shown), shown None for an ordinary share left unchanged."""
    at = _userinfo_at(text, a, share=True)
    end = _end(text, start, a, at, whole)
    body = text[a:end]
    if at >= 0:
        netloc = _netloc(body, at - a)
    else:
        segment = _SEGMENT.match(body)
        assert segment is not None
        if "\\" in segment.group():
            return end, _UNKNOWN_LOCATION
        # Two authorities in one token have no single display host.
        if any("@" in m[1] for m in _AUTHORITY.finditer(body, segment.end())):
            return end, _UNKNOWN_LOCATION
        if "?" not in body and "#" not in body:
            return end, None
        # An `@` on the line would make the shown `//host` suspect on a second pass.
        if _last_at(text, a) >= 0:
            return end, _UNKNOWN_LOCATION
        netloc = _netloc(body, -1)
    return end, _UNKNOWN_LOCATION if netloc is None else f"//{netloc}"


def _span(text: str, found: re.Match[str], whole: bool) -> tuple[int, str | None]:
    if found["s2"] is not None:
        return _share_span(text, found.start(), found.end(), whole)
    run = found["s1a"] if found["s1a"] is not None else found["s1b"]
    return _scheme_span(text, found.start(), found.end(), run, whole)


def _scan(text: str, pos: int) -> str:
    pieces: list[str] = []
    copied = 0
    while (found := _START.search(text, pos)) is not None:
        end, shown = _span(text, found, whole=False)
        if shown is None:
            pos = found.end()  # an unchanged share is rescanned from its authority
            continue
        pieces.extend((text[copied : found.start()], shown))
        copied = pos = end
    pieces.append(text[copied:])
    return "".join(pieces)


def display_text(text: str) -> str:
    """`text` with every location span in it shown by its safe form."""
    if ":/" not in text and "//" not in text:
        return text
    return _scan(text, 0)


def _location_line(value: str) -> str:
    found = _START.match(value)
    if found is not None and found["s2"] is None:  # the value is a scheme URL
        return _span(value, found, whole=True)[1] or _UNKNOWN_LOCATION
    if _SCHEME_MARK.search(value):  # a path that holds a URL has no single display host
        return _UNKNOWN_LOCATION
    if found is not None:  # the value is a bare `//` reference
        shown = _span(value, found, whole=True)[1]
        return _scan(value, found.end()) if shown is None else shown
    return display_text(value)


def display_location(value: str) -> str:
    """A location field or an echoed path argument as it may be shown, line by line."""
    parts = _LINE_BREAK.split(value)
    return "".join(p if i % 2 else _location_line(p) for i, p in enumerate(parts))


NOT_SHOWN = "(a location, not shown)"
_ECHO_EXTRA = frozenset(" ._-/\\:~+,=[]")
# A scheme of two or more characters before a colon, anywhere (`https:/h/x`, the form `Path` makes
# of `https://h/x`, `s3:bucket/x`). A single letter is a Windows drive and passes.
_ECHO_SCHEME = re.compile(rf"(?<!{_RUN})[A-Za-z]{_RUN}+:")


def echoable_operand(raw: str) -> str:
    """A command-line operand as it may be echoed in a message: unchanged, or `NOT_SHOWN`.

    The operand is shown only when it names something that exists on the local filesystem,
    checked on the raw text as given, before any resolve or normalize (`Path.resolve` erases a
    leading `//`). A character allowlist cannot tell a credential from a file name, so it is
    only the second condition: every character is a letter, a digit or one of ` ._-/\\:~+,=`,
    and there is no `@`, no `//` after the first character, no leading `//` (a UNC path; a
    backslash counts as `/`), and no scheme of two or more characters before a `:`. A text that
    names nothing local, such as a connection string or a URL, is never echoed.
    """
    norm = raw.replace("\\", "/")  # a backslash is a separator too: `\/h`, `/\h`, `a/\b`
    if (
        raw
        and not norm.startswith("//")
        and "@" not in raw
        and "//" not in norm[1:]
        and _ECHO_SCHEME.search(raw) is None
        and all(ch.isalnum() or ch in _ECHO_EXTRA for ch in raw)
        and os.path.lexists(raw)
    ):
        return raw
    return NOT_SHOWN


@dataclass(frozen=True)
class Locator:
    """A scan locator that prints safely and is opened only through `.raw` or `.path`.

    `str`, `repr` and f-strings show `display_location(raw)`. It is not a `str` and has no
    `__fspath__`, so `open(loc)`, `Path(loc)` and `json.dumps(loc)` raise `TypeError`: a print
    site cannot reach the raw text by accident, and a reader must say `.raw` or `.path`.
    """

    raw: str

    @property
    def path(self) -> Path:
        return Path(self.raw)

    @property
    def name(self) -> str:
        """The last part of the shown form, so a credential never rides in on it."""
        return Path(str(self)).name

    @property
    def is_stdin(self) -> bool:
        return self.raw == "-"

    def __str__(self) -> str:
        return display_location(self.raw)

    def __repr__(self) -> str:
        return display_location(self.raw)

    def __format__(self, format_spec: str) -> str:
        return format(display_location(self.raw), format_spec)


def display_file_name(path: Path) -> str:
    """The name of `path` to show: its safe location when that differs, else its base name.

    Display comes first: a base name cut from a URL-shaped path is a bare token no scanner finds.
    """
    shown = display_location(str(path))
    return shown if shown != str(path) else path.name


def redacted_location(raw: str) -> str:
    """A recorded path or argument as it may be printed or stored.

    A URL keeps its scheme and authority only. A double-slash filesystem path
    can contain literal punctuation in its filename. On display, userinfo,
    a query delimiter or a fragment delimiter identifies a remote reference.
    """
    return remote_location(raw) or raw


def remote_location(raw: str, local_file: Callable[[Path], bool] | None = None) -> str | None:
    """Return the safe remote location, or None for a file path.

    A URL and a `//` reference with userinfo follow the display rules, so the writer never
    records a host the display would refuse. A writer can identify an existing file whose name
    resembles a query; a display reader has only the text and hides ambiguous query values.
    """
    if "://" in raw:
        found = _START.match(raw)
        if found is None or found["s1a"] is None:
            return _UNKNOWN_LOCATION
        return _span(raw, found, whole=True)[1]
    if _AUTHORITY.match(raw) is None:
        return None
    at = _userinfo_at(raw, 2, share=True)
    if at < 0 and local_file is not None and ("?" in raw or "#" in raw) and local_file(Path(raw)):
        return None
    return _share_span(raw, 0, 2, whole=True)[1]


class DisplayCopy(dict[str, Any]):
    """A display copy: every string and key in it went through the display boundary.

    Built only by `display_copy` (sentry R4). It is a `dict`, so it serializes as JSON as is.
    Renderers take one, never the recorded value.
    """


LocationFields = frozenset[tuple[str, ...]]


def location_fields(pointers: Iterable[str], prefix: str) -> LocationFields:
    """JSON-pointer patterns under `prefix` as key paths; `*` matches every key or index."""
    return frozenset(
        tuple(part.replace("~1", "/").replace("~0", "~") for part in p[len(prefix) :].split("/"))
        for p in pointers
        if p.startswith(prefix)
    )


def _is_location(path: tuple[str, ...], fields: LocationFields) -> bool:
    return any(
        len(f) == len(path) and all(c in ("*", k) for c, k in zip(f, path, strict=True))
        for f in fields
    )


def _free_key(name: str, taken: Mapping[str, object]) -> str:
    """`name`, or the smallest free `name (n)` with n >= 2: an earlier key is never displaced."""
    if name not in taken:
        return name
    n = 2
    while f"{name} ({n})" in taken:
        n += 1
    return f"{name} ({n})"


# What a `leaf` hook returns for a value it leaves to the default rule.
LEAF_UNHANDLED: Final = object()
LeafHook = Callable[[object], object]
# What a `key` hook returns for an entry it refuses: the entry is left out of the copy.
ENTRY_WITHHELD: Final = object()
# `key(mapping, raw_key)` returns the key text to display, or `ENTRY_WITHHELD`.
KeyHook = Callable[[Mapping[Any, Any], object], object]


def _copy(
    value: object,
    path: tuple[str, ...],
    fields: LocationFields,
    leaf: LeafHook | None = None,
    key: KeyHook | None = None,
) -> object:
    if leaf is not None:
        handled = leaf(value)
        if handled is not LEAF_UNHANDLED:
            return handled
    if isinstance(value, str):
        return display_location(value) if _is_location(path, fields) else display_text(value)
    if isinstance(value, Mapping):
        shown = DisplayCopy()
        for member, item in value.items():
            name: object = str(member)
            if key is not None:
                name = key(value, member)
                if name is ENTRY_WITHHELD:
                    continue
            shown[_free_key(display_text(str(name)), shown)] = _copy(
                item, (*path, str(member)), fields, leaf, key
            )
        return shown
    if isinstance(value, (list, tuple)):
        return [_copy(item, (*path, str(i)), fields, leaf, key) for i, item in enumerate(value)]
    return value


@overload
def display_copy(
    value: str, fields: LocationFields = ..., leaf: LeafHook | None = ..., key: KeyHook | None = ...
) -> str: ...


@overload
def display_copy(
    value: Mapping[str, Any],
    fields: LocationFields = ...,
    leaf: LeafHook | None = ...,
    key: KeyHook | None = ...,
) -> DisplayCopy: ...


@overload
def display_copy(
    value: list[Any] | tuple[Any, ...],
    fields: LocationFields = ...,
    leaf: LeafHook | None = ...,
    key: KeyHook | None = ...,
) -> list[Any]: ...


@overload
def display_copy(
    value: object,
    fields: LocationFields = ...,
    leaf: LeafHook | None = ...,
    key: KeyHook | None = ...,
) -> object: ...


def display_copy(
    value: object,
    fields: LocationFields = frozenset(),
    leaf: LeafHook | None = None,
    key: KeyHook | None = None,
) -> object:
    """A display copy of `value`: str to str, a list or tuple to a list, a dict to `DisplayCopy`.

    A string at a key path in `fields` is a location (`display_location`); every other string
    and every key is text (`display_text`). Two keys that display alike stay apart. `leaf`, when
    given, sees every value first (the top one, each member and each item); it returns the value
    to use, or `LEAF_UNHANDLED` to leave that value to the rules above. `key`, when given, sees
    each mapping and the raw key of each entry before it is displayed; it returns the key text
    to use, or `ENTRY_WITHHELD` to leave the entry out. The defaults keep every other caller as is.
    """
    return _copy(value, (), fields, leaf, key)


@overload
def display_safe(value: Mapping[str, Any]) -> DisplayCopy: ...


@overload
def display_safe(value: list[Any] | tuple[Any, ...]) -> list[Any]: ...


@overload
def display_safe(value: object) -> object: ...


def display_safe(value: object) -> object:
    """`display_copy` with no location fields: every string and key is shown as text."""
    return display_copy(value, frozenset())


def display_path(path: Path | str) -> str:
    """A user-supplied path argument as it may be echoed.

    `Path` folds `https://u:p@h/x` into `https:/u:p@h/x`; the collapsed scheme is read back as
    `https://`.
    """
    return display_location(str(path))


def breaks_a_line(text: str) -> bool:
    """Whether `text` holds a control character or a line separator, so it is not one line."""
    return any(unicodedata.category(c) in {"Cc", "Cs", "Zl", "Zp"} for c in text)


def path_arg(path: str, *, windows: bool | None = None) -> str:
    """A file or folder as one argument of a printed command. A leading dash gets `./` so it is
    not read as an option."""
    if path.startswith("-"):
        path = f"./{path}"
    return _argument(path, FILE_PLACEHOLDER, windows)


def name_arg(name: str, placeholder: str, *, windows: bool | None = None) -> str:
    """A table, column or model name as one argument. No spelling keeps a leading dash from being
    read as an option, so such a name gets `placeholder`."""
    if name.startswith("-"):
        return placeholder
    return _argument(name, placeholder, windows)


def detokenize_command(config: str, vault: str) -> str:
    """The `decoy detokenize` line that reverses a run; the reader fills in `<output>`."""
    return f"decoy detokenize {path_arg(config)} <output> --vault {path_arg(vault)}"


def scan_fields_command(scan: str, table: str | None = None) -> str:
    """The `decoy scan fields` line for a saved scan, for one of its tables when given."""
    line = f"decoy scan fields {path_arg(scan)}"
    return line if table is None else f"{line} --table {name_arg(table, '<table>')}"


def scan_show_command(scan: str, field: str, table: str | None = None) -> str:
    """The `decoy scan show` line for one field of a saved scan, in one table when given."""
    line = f"decoy scan show {path_arg(scan)} {name_arg(field, '<field>')}"
    return line if table is None else f"{line} --table {name_arg(table, '<table>')}"


def scan_again_command(
    source: str,
    has_header: bool | None,
    column_names: str | None,
    fmt: str | None,
    layout: Path | None,
) -> str:
    """The `decoy scan` line that repeats a scan and saves it, with every option it needs to run."""
    parts = ["decoy scan", path_arg(source)]
    if has_header is not None:
        parts.append("--has-header" if has_header else "--no-header")
    if column_names is not None:
        parts += ["--column-names", name_arg(column_names, "<names>")]
    if fmt is not None:
        parts += ["--format", fmt]
    if layout is not None:
        parts += ["--layout", path_arg(str(layout))]
    return " ".join([*parts, "--output scan.json"])


def scan_diff_latest_command(project: Path | None, library: str | None) -> str:
    """The `decoy scan diff --latest` line that reads the library a scan was saved in."""
    head = "decoy" if project is None else f"decoy --project {path_arg(str(project))}"
    tail = "" if library is None else f" --library {path_arg(library)}"
    return f"{head} scan diff --latest{tail}"


def _argument(text: str, placeholder: str, windows: bool | None) -> str:
    if breaks_a_line(text):
        return placeholder
    if _WINDOWS if windows is None else windows:
        return _windows_argument(text, placeholder)
    return shlex.quote(text)


def _windows_argument(text: str, placeholder: str) -> str:
    """PowerShell and cmd.exe share no escape, so a name is printed only when both read it as
    text. A closing backslash would take the closing quote with it."""
    if text.endswith("\\") or not all(_is_text_in_quotes(c) for c in text):
        return placeholder
    return text if _PLAIN_WINDOWS.fullmatch(text) else f'"{text}"'


def _is_text_in_quotes(char: str) -> bool:
    return char in _QUOTABLE_WINDOWS or unicodedata.category(char) in _NAME_CATEGORIES
