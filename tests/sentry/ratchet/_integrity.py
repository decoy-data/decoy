"""Registry integrity rules for the shrink-only ratchet (stdlib only).

``tests/sentry/_ratchet.py`` loads this file by path (``_integrity()`` there), so a copy of the
checker extracted from a base commit loads only its own helper. Every rule returns finding
strings that carry ids, paths, keys and numbers from the repo's own files, never file content
or exception text. A read of the base tree that fails raises ``BaseReadError``; the caller turns
it into one finding, because treating an unreadable file as an empty one would let a guard
vanish silently.
"""

from __future__ import annotations

import importlib.util
import os
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path, PurePosixPath
from stat import S_ISDIR, S_ISLNK, S_ISREG
from typing import Any

if sys.version_info >= (3, 11):
    import tomllib
else:
    import tomli as tomllib

DECISION_TABLES = ("retired", "retired_files", "checker_change")
# The registry row schema of this repo: ``kind`` says where a sentry's allowlist comes from, and a
# key outside ``ROW_KEYS`` fails (``closed_keys``).
KINDS = frozenset({"json", "from_scan", "from_file"})
ROW_KEYS = frozenset({"id", "baseline", "kind", "consumer", "approved_growth", "split"})
MIN_REASON = 15
PLACEHOLDERS = frozenset({"todo", "tbd", "fixme", "xxx", "n/a", "none"})
_DECISION_TEXT = "not a dated owner decision"
_RELEASE_IDENTITY = "src/decoy/distribution/release_identity.py"


class BaseReadError(Exception):
    """A file or list of the base commit could not be read; ``what`` names it."""

    def __init__(self, what: str, side: str = "base") -> None:
        super().__init__(what)
        self.what, self.side = what, side


def _git(root: Path, what: str, *args: str, side: str = "base") -> bytes:
    res = subprocess.run(
        ["git", "-C", str(root), *args],
        capture_output=True,
    )
    if res.returncode != 0:
        raise BaseReadError(what, side)
    return res.stdout


def resolve_commit(root: Path, ref: str) -> str | None:
    """The commit sha ``ref`` names, or ``None`` when no such commit exists."""
    res = subprocess.run(
        ["git", "-C", str(root), "rev-parse", "--verify", "--quiet", f"{ref}^{{commit}}"],
        capture_output=True,
        text=True,
    )
    return res.stdout.strip() if res.returncode == 0 and res.stdout.strip() else None


class BaseTree:
    """One checked listing of the base commit, so "absent" is proven and never a read failure."""

    def __init__(self, root: Path, sha: str, side: str = "base") -> None:
        self.root, self.sha, self.side = root, sha, side
        raw = _git(
            root,
            f"the {side} tree listing",
            "ls-tree",
            "-r",
            "-t",
            "-z",
            "--full-tree",
            sha,
            side=side,
        )
        self.types: dict[str, str] = {}
        self.modes: dict[str, str] = {}
        for entry in raw.split(b"\0"):
            if not entry:
                continue
            meta, _, path = entry.partition(b"\t")
            name = path.decode("utf-8", "surrogateescape")
            self.types[name] = meta.split(b" ")[1].decode()
            self.modes[name] = meta.split(b" ")[0].decode()

    def blob(self, path: str) -> bytes:
        """Raw bytes of a listed blob; the caller has already checked its kind and mode."""
        return _git(self.root, path, "cat-file", "blob", f"{self.sha}:{path}", side=self.side)


class InputReadError(Exception):
    """An input could not be read the one allowed way; ``side`` is ``head`` or ``base``."""

    def __init__(self, what: str, side: str) -> None:
        super().__init__(what)
        self.what, self.side = what, side


class Side:
    """Where inputs come from: the checkout (``tree`` is ``None``) or a commit's tree.

    HEAD and BASE use the same ``kind_of``, ``open_input`` and ``list_entries`` below, so a mode
    or link policy cannot differ between them.
    """

    def __init__(self, name: str, root: Path, tree: BaseTree | None = None) -> None:
        self.name, self.root, self.tree = name, root, tree


def _probe(side: Side, rel: str) -> str | None:
    """The one guarded stat of a single path: ``dir``, ``file``, ``link``, ``other``, or ``None``
    when the path is proven absent. Any other stat error propagates to the caller's guard."""
    if side.tree is None:
        try:
            mode = os.lstat(side.root / rel).st_mode
        except FileNotFoundError:
            return None
        if S_ISLNK(mode):
            return "link"
        return "dir" if S_ISDIR(mode) else "file" if S_ISREG(mode) else "other"
    kind = side.tree.types.get(rel)
    if kind is None:
        return None
    if kind == "tree":
        return "dir"
    mode_text = side.tree.modes[rel]
    if kind == "blob" and mode_text in {"100644", "100755"}:
        return "file"
    return "link" if mode_text == "120000" else "other"


def kind_of(side: Side, path: str) -> str | None:
    """``dir`` or ``file`` for a path whose every ancestor is a plain directory, ``None`` when it
    is proven absent. A link or special file at any depth, a bad path or a stat error raises
    ``InputReadError``."""
    try:
        pure = PurePosixPath(path)
        if (
            not path
            or "\\" in path
            or str(pure) != path
            or pure.is_absolute()
            or ".." in pure.parts
        ):
            raise ValueError("not a plain relative path")
        for n in range(1, len(pure.parts) + 1):
            kind = _probe(side, "/".join(pure.parts[:n]))
            if kind is None:
                return None
            if kind not in {"dir", "file"} or (kind == "file" and n < len(pure.parts)):
                raise ValueError("a link, a special file or a file used as a directory")
        return kind
    except (ValueError, OSError):
        raise InputReadError(path, side.name) from None


def open_input(side: Side, path: str) -> str | None:
    """UTF-8 text of a regular file, ``None`` when proven absent; any other failure raises."""
    kind = kind_of(side, path)
    if kind is None:
        return None
    try:
        if kind != "file":
            raise ValueError("not a regular file")
        if side.tree is not None:
            data = side.tree.blob(path)
        else:
            fd = os.open(side.root / path, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0))
            with os.fdopen(fd, "rb") as handle:
                data = handle.read()
        return data.decode("utf-8")
    except (ValueError, OSError, BaseReadError):
        raise InputReadError(path, side.name) from None


def safe_path(path: object, baseline_dir: str) -> bool:
    """A plain relative path with at least one component below ``baseline_dir``."""
    if not isinstance(path, str) or not path or "\\" in path:
        return False
    pure = PurePosixPath(path)
    prefix = PurePosixPath(baseline_dir).parts
    return (
        str(pure) == path
        and not pure.is_absolute()
        and ".." not in pure.parts
        and pure.parts[: len(prefix)] == prefix
        and len(pure.parts) > len(prefix)
    )


def registry_present(base_rows: int, head_rows: int) -> list[str]:
    """A HEAD registry keeps at least one row when the base had rows."""
    if base_rows and not head_rows:
        return ["registry has no [[sentry]] rows; the base registry listed sentries"]
    return []


def _row_problem(row: dict[str, Any]) -> str | None:
    """Why one ``[[sentry]]`` row with a string ``id`` breaks the row schema, or ``None``."""
    sid, kind = row["id"], row.get("kind")
    if not isinstance(row.get("baseline"), str):
        return f"{sid}: baseline must be a string path"
    if kind not in KINDS:
        return f"{sid}: kind must be one of {', '.join(sorted(KINDS))}"
    consumer = row.get("consumer")
    if kind == "json" and not (isinstance(consumer, str) and consumer):
        return f"{sid}: a json row needs a consumer file"
    if kind != "json" and "consumer" in row:
        return f"{sid}: consumer is only for json rows"
    if not isinstance(row.get("approved_growth", []), list):
        return f"{sid}: approved_growth must be a list"
    if not isinstance(row.get("split", False), bool):
        return f"{sid}: split must be true or false"
    return None


def validate_registry(text: str) -> tuple[dict[str, Any], list[str]]:
    """The one shape check for a registry, run on HEAD and on the base before anyone reads it.

    Returns the parsed document and the problems that make it unusable (no file content, no TOML
    text). Past this point every ``[[sentry]]`` row is a table with a non-empty string ``id``, a
    string ``baseline``, a known ``kind`` (a ``json`` row names its ``consumer`` file, no other
    kind may) and, when present, a list ``approved_growth`` and a bool ``split``.
    """
    try:
        doc = tomllib.loads(text)
    except (ValueError, RecursionError):  # bad TOML, an oversized integer, nesting too deep
        return {}, ["is not valid TOML"]
    rows = doc.get("sentry", [])
    if not isinstance(rows, list) or not all(isinstance(r, dict) for r in rows):
        return {}, ["must hold [[sentry]] as an array of tables"]
    problems: list[str] = []
    for n, row in enumerate(rows, 1):
        if not isinstance(row.get("id"), str) or not row["id"]:
            problems.append(f"[[sentry]] row {n}: id must be a non-empty string")
        elif (why := _row_problem(row)) is not None:
            problems.append(why)
    return doc, problems


def closed_keys(
    doc: dict[str, object],
    allowed: frozenset[str],
    problem: Callable[[object], str | None],
    waived: frozenset[tuple[str, str]] = frozenset(),
) -> tuple[list[str], list[str]]:
    """Unknown row keys and malformed decision tables, plus the waiver report lines.

    ``waived`` holds exact ``(id, field)`` pairs; only the unknown-key finding of that pair is
    omitted. Unknown top-level tables are ignored.
    """
    out: list[str] = []
    used: list[str] = []
    rows: Any = doc.get("sentry", [])  # shape was checked by ``validate_registry``
    for row in rows:
        sid = row["id"]
        for key in sorted(set(row) - allowed):
            if (sid, key) in waived:
                used.append(f"{sid}: registry key {key} waived by checker_change")
            else:
                out.append(f"{sid}: unknown registry key {key}")
    for table in DECISION_TABLES:
        rows_ = doc.get(table, {})
        if not isinstance(rows_, dict):
            out.append(f"registry: [{table}] must be a table of dated decision strings")
            continue
        for name, decision in sorted(rows_.items()):
            why = problem(decision)
            if why:
                out.append(f"{table} {name}: {why}")
    return out, used


def weak_reason(text: str) -> bool:
    """True when a reason is empty, a placeholder or under ``MIN_REASON`` chars (one predicate)."""
    text = text.strip()
    return len(text) < MIN_REASON or text.lower().strip(".!") in PLACEHOLDERS


def is_dated_owner_decision(text: object) -> bool:
    """The one dated-owner-decision grammar lives in shipped code; load it by path (stdlib only)."""
    path = Path(__file__).resolve().parents[3] / _RELEASE_IDENTITY
    spec = importlib.util.spec_from_file_location("_release_identity_for_integrity", path)
    if spec is None or spec.loader is None:
        raise ImportError(path.name)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return bool(mod.is_dated_owner_decision(text))


def decision_problem(text: object) -> str | None:
    """``None`` for an acceptable dated owner decision, else the fixed text.

    The CLI predicate answers True on success; the ``closed_keys`` callback answers ``None`` on
    success, so every callback site takes this adapter and never the predicate itself.
    """
    if not is_dated_owner_decision(text) or weak_reason(str(text).split(" ", 2)[2]):
        return _DECISION_TEXT
    return None
