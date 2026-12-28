"""The one writer of a user's name or path inside a command Decoy prints.

A reader copies the printed line into a shell, so each such value must arrive there as one
argument with its own text.
"""

from __future__ import annotations

import os
import re
import shlex
import unicodedata

FILE_PLACEHOLDER = "<your-file>"
# A Windows argument that needs no quotes.
_PLAIN_WINDOWS = re.compile(r"[A-Za-z0-9._\\/:~-]+")
# What double quotes hold as text in both PowerShell and cmd.exe, beside letters and digits of
# any script. Everything else gets a placeholder.
_QUOTABLE_WINDOWS = frozenset("._\\/:~- ()+=,@#[]{}'")
# Letters, combining marks (a macOS name is often decomposed) and decimal digits.
_NAME_CATEGORIES = frozenset({"Lu", "Ll", "Lt", "Lm", "Lo", "Mn", "Mc", "Nd"})
_WINDOWS = os.name == "nt"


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


def scan_fields_command(scan: str, table: str | None = None) -> str:
    """The `decoy scan fields` line for a saved scan, for one of its tables when given."""
    line = f"decoy scan fields {path_arg(scan)}"
    return line if table is None else f"{line} --table {name_arg(table, '<table>')}"


def scan_show_command(scan: str, field: str) -> str:
    """The `decoy scan show` line for one field of a saved scan."""
    return f"decoy scan show {path_arg(scan)} {name_arg(field, '<field>')}"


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
