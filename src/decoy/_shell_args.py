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


def _argument(text: str, placeholder: str, windows: bool | None) -> str:
    if breaks_a_line(text):
        return placeholder
    if _WINDOWS if windows is None else windows:
        return text if _PLAIN_WINDOWS.fullmatch(text) else f'"{text}"'
    return shlex.quote(text)
