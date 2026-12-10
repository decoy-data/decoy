"""The F31 canary harness: plant markers, run a command in a subprocess, search every surface.

A cell runs ``python -m decoy`` in a fresh project folder. ``HOME``, ``DECOY_HOME`` and
``XDG_CONFIG_HOME`` point at folders inside the observed root, so a file the command writes to a
home or config folder is seen and no cell touches the real ones. ``observe`` returns every
surface that holds a marker: stdout, stderr, each member of a JSON stdout, each file the command
created or changed, and each request body a listener received. The search is case-insensitive
and also runs on a copy with whitespace removed, so a marker that a console wrapped is found.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from collections.abc import Iterable
from dataclasses import dataclass, field
from pathlib import Path

from tests.child_env import child_env
from tests.e2e.f31_canary._tables import TABLES, load_tables, table_reasons

__all__ = ["TABLES", "load_tables", "table_reasons"]

ROOT = Path(__file__).resolve().parents[3]

MARKERS: dict[str, str] = {
    "CELL": "DECOY_CANARY_F31_7Q4Z_CELL",  # a source cell
    "CFG": "DECOY_CANARY_F31_7Q4Z_CFG",  # a config default or literal
    "EXPR": "DECOY_CANARY_F31_7Q4Z_EXPR",  # an expression literal
    "PW": "DECOY_CANARY_F31_7Q4Z_PW",  # a password in a URL or DSN
    "SECRET": "DECOY_CANARY_F31_7Q4Z_SECRET",  # the mask secret's value
}
_BARE = re.compile(rb"\s+")


def found_kinds(data: bytes) -> set[str]:
    """The marker kinds present in `data`, case-insensitive, also across wrapped lines."""
    low = data.lower()
    squeezed = _BARE.sub(b"", low)
    return {
        k for k, m in MARKERS.items() if m.lower().encode() in low or m.lower().encode() in squeezed
    }


@dataclass
class Run:
    """One finished child process and the folder it ran in."""

    argv: list[str]
    returncode: int
    stdout: bytes
    stderr: bytes
    root: Path
    before: dict[str, bytes]
    bodies: list[bytes] = field(default_factory=list)


def make_root(tmp: Path) -> Path:
    """A fresh observed root with the project folder and the three home-like folders in it."""
    for sub in ("proj", "home", "decoy_home", "xdg"):
        (tmp / sub).mkdir(parents=True, exist_ok=True)
    return tmp


def child_environment(root: Path, extra: dict[str, str] | None = None) -> dict[str, str]:
    env = child_env()
    for k in ("DECOY_DEBUG", "DECOY_UNSAFE_DEBUG_LOG", "DECOY_PROJECT", "DECOY_LIBRARY"):
        env.pop(k, None)
    env["HOME"] = str(root / "home")
    env["DECOY_HOME"] = str(root / "decoy_home")
    env["XDG_CONFIG_HOME"] = str(root / "xdg")
    env["PYTHONPATH"] = str(ROOT / "src") + os.pathsep + env.get("PYTHONPATH", "")
    env["NO_COLOR"] = "1"
    env["COLUMNS"] = "200"
    env.update(extra or {})
    return env


def _files(root: Path) -> dict[str, bytes]:
    out: dict[str, bytes] = {}
    for p in sorted(root.rglob("*")):
        if p.is_file() and not p.is_symlink():
            out[p.relative_to(root).as_posix()] = p.read_bytes()
    return out


def run_command(
    argv: list[str],
    root: Path,
    env: dict[str, str] | None = None,
    stdin: bytes | None = None,
    cwd: Path | None = None,
    script: bool = False,
) -> Run:
    """Run `python -m decoy <argv>` (or `python <argv>` when `script`) in `root/proj`."""
    before = _files(root)
    full = [sys.executable, *(argv if script else ("-m", "decoy", *argv))]
    proc = subprocess.run(
        full,
        input=stdin if stdin is not None else b"",
        capture_output=True,
        timeout=120,
        cwd=cwd or root / "proj",
        env=child_environment(root, env),
    )
    return Run(argv, proc.returncode, proc.stdout, proc.stderr, root, before)


def _json_members(doc: object, path: str = "") -> Iterable[tuple[str, str]]:
    """(member path, text) for every key and scalar of a parsed JSON document."""
    if isinstance(doc, dict):
        for k, v in doc.items():
            yield (f"{path}.{k}" if path else str(k)), str(k)
            yield from _json_members(v, f"{path}.{k}" if path else str(k))
    elif isinstance(doc, list):
        for v in doc:
            yield from _json_members(v, f"{path}[]")
    else:
        yield path, json.dumps(doc)


def parse_json(data: bytes) -> object | None:
    try:
        return json.loads(data.decode("utf-8"))
    except ValueError:
        return None


def observe(run: Run) -> dict[str, set[str]]:
    """{surface: marker kinds found there}. Surfaces with no marker are left out."""
    seen: dict[str, set[str]] = {}

    def add(surface: str, data: bytes) -> None:
        if kinds := found_kinds(data):
            seen.setdefault(surface, set()).update(kinds)

    doc = parse_json(run.stdout)
    if doc is not None and found_kinds(run.stdout):
        members = {p: found_kinds(t.encode()) for p, t in _json_members(doc)}
        hit = {p: k for p, k in members.items() if k}
        for p, k in hit.items():
            seen.setdefault(f"stdout.json:{p or '$'}", set()).update(k)
        if not hit:
            add("stdout", run.stdout)
    else:
        add("stdout", run.stdout)
    add("stderr", run.stderr)
    for rel, data in _files(run.root).items():
        if run.before.get(rel) != data:
            add(f"file:{rel}", data)
    for n, body in enumerate(run.bodies):
        add(f"body:{n}", body)
    return seen


# -- the tables ---------------------------------------------------------------------------------


def _place_matches(surface: str, place: str) -> bool:
    """`place` names a surface; `*` stands for any text, every other character is literal."""
    return (
        re.fullmatch(".*".join(re.escape(part) for part in place.split("*")), surface) is not None
    )


def allowed(command: str, surface: str, kind: str, rows: list[dict[str, str]]) -> bool:
    """True when `deliberate` lists `kind` for `command` at a place that matches `surface`."""
    return any(
        r["command"] == command and r["marker"] == kind and _place_matches(surface, r["place"])
        for r in rows
    )


def leaks(
    seen: dict[str, set[str]], command: str, rows: list[dict[str, str]]
) -> dict[str, set[str]]:
    """The observed (surface, kind) pairs that no `deliberate` row permits."""
    out: dict[str, set[str]] = {}
    for surface, kinds in seen.items():
        bad = {k for k in kinds if not allowed(command, surface, k, rows)}
        if bad:
            out[surface] = bad
    return out


def assert_no_marker(
    seen: dict[str, set[str]], command: str = "", rows: list[dict[str, str]] | None = None
) -> None:
    """Fail naming every surface that holds a marker its command may not show."""
    bad = leaks(seen, command, rows or [])
    assert not bad, "marker on surface(s): " + "; ".join(
        f"{s} ({', '.join(sorted(k))})" for s, k in sorted(bad.items())
    )


def assert_path_ran(run: Run, exit_code: int, code: str | None = None) -> None:
    """Fail with ``pytest.fail`` when the command did not reach the outcome the row names.

    ``pytest.fail`` is not an ``AssertionError``, so a known-leak cell cannot swallow it.
    """
    import pytest

    if run.returncode != exit_code:
        pytest.fail(
            f"path did not run: exit {run.returncode}, row says {exit_code}\n"
            f"{run.stdout[-400:]!r}\n{run.stderr[-400:]!r}"
        )
    if code is not None and code.encode() not in run.stdout + run.stderr:
        pytest.fail(f"path did not run: code {code!r} not in the output")


def assert_known_leaks(seen: dict[str, set[str]], cell: str, command: str, tables: dict) -> None:
    """A known-leak cell: the leaking surfaces are exactly the rows named for it."""
    rows = [r for r in tables["known_leak"] if r["cell"] == cell]
    want = {r["surface"]: {r["marker"]} for r in rows}
    got = leaks(seen, command, tables["deliberate"])
    assert got == want, f"known leaks of {cell} changed: observed {got}, rows say {want}"
