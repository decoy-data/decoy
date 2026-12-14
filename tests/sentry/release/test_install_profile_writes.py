"""The installer edits a user's shell startup file in one function only, and only by appending.

`rc_append` in `packaging_tools/install/install.sh` is the single writer. Any other redirect in the
PATH setup section may only target a temp file, /dev/null or stderr, and nothing there may rename,
copy, rewrite in place or change a mode on a startup file.
"""

from __future__ import annotations

import re
from pathlib import Path

INSTALL_SH = Path(__file__).resolve().parents[3] / "packaging_tools" / "install" / "install.sh"
REDIRECT = re.compile(r"(?<![0-9&<])(>>?)\s*(\"[^\"]*\"|\S+)")
ALLOWED_TARGETS = ('"$_t"', "/dev/null", "&2")
FORBIDDEN = re.compile(r"\b(mv|cp|install|truncate|tee)\b|sed\s+-[a-z]*i|\bchmod\b[^\n]*\$1")


def _section() -> str:
    text = INSTALL_SH.read_text(encoding="utf-8")
    start = text.index("# --- PATH setup through our own env files")
    return text[start : text.index("\nACTION=install", start)]


def _functions(section: str) -> dict[str, str]:
    return {
        m.group(1): m.group(2)
        for m in re.finditer(r"^(\w+)\(\) \{\n(.*?)^\}", section, re.M | re.S)
    }


def _code(body: str) -> str:
    return "\n".join(line for line in body.splitlines() if not line.lstrip().startswith("#"))


def test_rc_append_exists_and_only_appends():
    body = _code(_functions(_section())["rc_append"])
    redirects = [m.group(1) for m in REDIRECT.finditer(body) if "/dev/null" not in m.group(2)]
    assert redirects == [">>"] and body.count(">>") == 1
    assert not FORBIDDEN.search(body)


def test_no_other_function_writes_a_startup_file():
    for name, body in _functions(_section()).items():
        if name == "rc_append":
            continue
        code = _code(body)
        for match in REDIRECT.finditer(code):
            assert match.group(2) in ALLOWED_TARGETS, f"{name} redirects to {match.group(2)}"
        assert not FORBIDDEN.search(code), name


def test_the_section_has_no_exit_and_no_remove_function():
    functions = _functions(_section())
    assert "profile_remove" not in functions
    assert not [
        n for n, b in functions.items() if n != "uninstall" and re.search(r"\bexit\b", _code(b))
    ]
