"""A place a failed command may point at without printing any operand text.

A failure must not repeat a path the user typed, or a path built from one (a config stem, an
`--out-dir`, a project root). The caller still has to find the files that survive, so the
output carries a lookup: a closed `kind` plus a few fixed parts that the caller resolves from
the invocation it made. `PublicLocation` is that lookup.

It is minted only by the factories below. Each factory takes a fixed kind and parts that are
either from the closed vocabulary here or marked source-owned (`operands.owned`). No generic
constructor takes a path text and a claim that it is safe. The string and debug forms show the
kind only, so a log line or a format call cannot carry more.
"""

from __future__ import annotations

from typing import Final

from decoy.operands import Owned

__all__ = [
    "PublicLocation",
    "config_dir",
    "default_report",
    "integrity_out",
    "out_dir",
    "result_file",
    "run_folder",
    "strict_report",
]

_KEY: Final = object()
# The folders a default report can sit beside: the typed `--out-dir`, or the run's own layout base
# (the run folder, or the config folder for a plain fixed target).
_ROOTS: Final = frozenset({"out_dir", "layout"})


class PublicLocation:
    """A closed lookup recipe for one file or folder of a run. Build it with a factory."""

    __slots__ = ("_kind", "_parts")

    def __init__(self, kind: str, parts: dict[str, str], key: object = None) -> None:
        if key is not _KEY:
            raise TypeError("build a PublicLocation with a factory of decoy.operands")
        self._kind = kind
        self._parts = dict(parts)

    @property
    def kind(self) -> str:
        return self._kind

    def lookup(self) -> dict[str, str]:
        """The tagged fields a document carries: `kind` first, then the fixed parts."""
        return {"kind": self._kind, **self._parts}

    def __repr__(self) -> str:
        return f"<location {self._kind}>"

    __str__ = __repr__

    def __reduce__(self) -> tuple[object, tuple[str]]:
        return (str, (repr(self),))


def _owned_part(value: Owned) -> str:
    if not isinstance(value, Owned):
        raise TypeError("a location part is a source-owned word (operands.owned)")
    return str(value)


def integrity_out() -> PublicLocation:
    """The whole file of `--integrity-out`; the caller resolves the flag it passed."""
    return PublicLocation("integrity_out", {}, _KEY)


def result_file() -> PublicLocation:
    """The whole file of `--result`; the caller resolves the flag it passed."""
    return PublicLocation("result_file", {}, _KEY)


def default_report(table: Owned, root: str) -> PublicLocation:
    """The report beside the first target: `<that target's parent>/<config stem>.post-scan.json`.

    `table` names the first target; `root` is `out_dir` or `layout`. The stem and the nested
    parent are never in the lookup: the caller derives them from the config it passed.
    """
    if root not in _ROOTS:
        raise ValueError("a default report root is out_dir or layout")
    return PublicLocation("default_report", {"table": _owned_part(table), "root": root}, _KEY)


def strict_report(run_id: Owned) -> PublicLocation:
    """The not-delivered report of a strict run: `out/<pipeline>/<run id>.post-scan.json`.

    `run_id` is the id the run allocated, suffix included. The pipeline is the one the caller
    selected.
    """
    return PublicLocation("strict_report", {"run_id": _owned_part(run_id)}, _KEY)


def out_dir() -> PublicLocation:
    """The folder of `--out-dir`; the caller resolves the flag it passed."""
    return PublicLocation("out_dir", {}, _KEY)


def config_dir() -> PublicLocation:
    """The folder of the config file, where a plain relative target is placed."""
    return PublicLocation("config_dir", {}, _KEY)


def run_folder(run_id: Owned) -> PublicLocation:
    """The run folder `out/<pipeline>/<run id>` of the project and pipeline the caller selected."""
    return PublicLocation("run_folder", {"run_id": _owned_part(run_id)}, _KEY)
