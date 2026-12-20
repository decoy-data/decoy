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

import os
from pathlib import Path
from typing import Final

from decoy.operands import Owned, owned

__all__ = [
    "PublicLocation",
    "RunScope",
    "config_dir",
    "default_report",
    "integrity_out",
    "out_dir",
    "result_file",
    "run_folder",
    "run_scope",
    "strict_report",
    "target",
]

_KEY: Final = object()
# What a lookup shows for a table key the display rule withholds; the entry's `table` says the same.
_WITHHELD_TABLE: Final = "<withheld>"
# Where a published target file sits: under the typed `--out-dir`, under the run folder, beside
# the config for a plain fixed base, or at the absolute path its target declares. A default report
# sits beside its first target, so it shares the vocabulary.
_TARGET_ROOTS: Final = frozenset({"out_dir", "run_folder", "config_dir", "declared_target"})
# How the project of a run was chosen, and where a walk for it began. A flag or the environment
# names the root outright; otherwise a walk from the working folder or from the config's folder
# found a marker or fell back to its own start.
_ORIGINS: Final = frozenset({"flag", "env", "marker", "fallback"})
_STARTS: Final = frozenset({"cwd", "config_dir"})
# Which rule named `out/<pipeline>/`: a member folder (given by name or by path, or the project's
# only member picked because the command named none), a declared
# `name:`, the unchanged file stem, or the hashed fallback. Only a declared name is the config's own
# word; the others carry the config path.
_BRANCHES: Final = frozenset(
    {"member_name", "member_path", "member_only", "declared", "stem", "hash"}
)


class RunScope:
    """Where one run folder sits, and how its project and pipeline folder were chosen.

    It holds facts, never a claim of safety: the project root with the way it was chosen
    (`origin`, and for a walk the `start`), which rule named the pipeline folder (`branch`) and
    the run id the run allocated. Whether a folder can be named outright follows from those
    facts alone (`exact_folder`). Build it with `run_scope`.
    """

    __slots__ = ("_branch", "_folder", "_name", "_origin", "_run_id", "_start")

    def __init__(
        self,
        folder: Path,
        origin: str,
        start: str,
        branch: str,
        name: Owned | None,
        run_id: Owned,
        key: object = None,
    ) -> None:
        if key is not _KEY:
            raise TypeError("build a RunScope with operands.run_scope")
        if not isinstance(run_id, Owned) or not (name is None or isinstance(name, Owned)):
            raise TypeError("a run scope takes source-owned words for the name and the run id")
        if origin not in _ORIGINS or start not in _STARTS or branch not in _BRANCHES:
            raise ValueError("a run scope is built from the closed origin, start and branch words")
        if branch == "member_only" and name is None:
            # The folder under `pipelines/` is the one fact that finds the run folder.
            raise ValueError("a member_only scope carries the member the discovery picked")
        self._folder, self._origin, self._start = folder, origin, start
        self._branch, self._name, self._run_id = branch, name, run_id

    @property
    def project(self) -> Owned:
        """The tag of the project choice: `flag`, `env`, or `<start>_<marker|fallback>`."""
        if self._origin in ("flag", "env"):
            return owned(self._origin)
        return owned(f"{self._start}_{self._origin}")

    @property
    def pipeline(self) -> Owned:
        return owned(self._branch)

    @property
    def run_id(self) -> Owned:
        return self._run_id

    @property
    def member(self) -> Owned | None:
        """The member folder the layout picked for a command that named none (`member_only`).

        The caller never typed it, so the lookup carries it; any other branch has none."""
        return self._name if self._branch == "member_only" else None

    def __repr__(self) -> str:
        return f"<run scope {self._branch}>"

    __str__ = __repr__

    def exact_pipeline_folder(self) -> Path | None:
        """The pipeline folder `<root>/out/<name>`, only when no part of it came from an operand:
        a project found by a walk from the working folder, and a name the config declared (the
        reader's own word). The layout chose the folder; this only says whether it may be shown."""
        ambient = self._start == "cwd" and self._origin in ("marker", "fallback")
        if not ambient or self._branch != "declared" or self._name is None:
            return None
        return self._folder if self._folder.name == str(self._name) else None


class PublicLocation:
    """A closed lookup recipe for one file or folder of a run. Build it with a factory."""

    __slots__ = ("_exact", "_kind", "_parts")

    def __init__(
        self,
        kind: str,
        parts: dict[str, str],
        key: object = None,
        *,
        exact: Owned | None = None,
    ) -> None:
        if key is not _KEY:
            raise TypeError("build a PublicLocation with a factory of decoy.operands")
        self._kind = kind
        self._parts = dict(parts)
        self._exact = exact

    @property
    def exact(self) -> Owned | None:
        """The absolute path of the file or folder, composed from the parts of its recipe, when
        every part is the run's own (a root found from the working folder, a declared pipeline
        name, an allocated id). `None` for any lookup that has an operand in it."""
        return self._exact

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


def _index_part(index: int) -> str:
    """The position of a declared target, as text: a count, never a name from the operands."""
    if type(index) is not int or index < 0:
        raise TypeError("a location index is a non-negative count")
    return str(index)


def _scope_parts(scope: RunScope) -> dict[str, str]:
    """The lookup fields that find a run folder: the allocated id, how the project was chosen and
    which rule named the pipeline folder (with the member, when the command named none)."""
    parts = {
        "run_id": _owned_part(scope.run_id),
        "project": _owned_part(scope.project),
        "pipeline": _owned_part(scope.pipeline),
    }
    if scope.member is not None:
        parts["member"] = _owned_part(scope.member)
    return parts


def integrity_out() -> PublicLocation:
    """The whole file of `--integrity-out`; the caller resolves the flag it passed."""
    return PublicLocation("integrity_out", {}, _KEY)


def result_file() -> PublicLocation:
    """The whole file of `--result`; the caller resolves the flag it passed."""
    return PublicLocation("result_file", {}, _KEY)


def default_report(first_target: PublicLocation, scope: RunScope | None = None) -> PublicLocation:
    """The report beside the first target: `<that target's parent>/<config stem>.post-scan.json`.

    `first_target` is that target's own lookup (`target`): the layout's one selector chose its
    `table`, or its `index` when the key is withheld, and the `root` it was placed under. The stem
    and the nested parent are never in the lookup: the caller derives them from the config it
    passed.

    A report under a run folder also carries that folder's scope (`run_folder`'s `run_id`,
    `project` and `pipeline`): the folder is allocated per run, so the target alone cannot find
    it, and a run that delivered no target still wrote the report there.
    """
    if not isinstance(first_target, PublicLocation) or first_target.kind != "target":
        raise TypeError("a default report is placed beside a target lookup")
    parts = {k: v for k, v in first_target.lookup().items() if k != "kind"}
    if parts["root"] == "run_folder":
        if scope is None:
            raise ValueError("a default report under a run folder needs the run's scope")
        parts |= _scope_parts(scope)
    return PublicLocation("default_report", parts, _KEY)


def run_scope(
    folder: Path,
    origin: str,
    start: str,
    branch: str,
    name: Owned | None,
    run_id: Owned,
) -> RunScope:
    """The scope of a run folder: the facts the layout recorded where it chose each part.

    `folder` is the pipeline folder `out/<pipeline>` the layout placed.

    `name` is the declared pipeline name as a source-owned word, given for the `declared` branch
    once the name rule accepted it, and always for `member_only` (the member the discovery picked,
    which no operand chose); any other branch passes `None`.
    """
    return RunScope(folder, origin, start, branch, name, run_id, _KEY)


def strict_report(scope: RunScope, file: Owned) -> PublicLocation:
    """The not-delivered report of a strict run: `out/<pipeline>/<run id>.post-scan.json`.

    `file` is that name as the run-output registry spells it (`not_delivered_report_name`); the
    run id in it is the one the run allocated, suffix included.
    """
    folder = scope.exact_pipeline_folder()
    exact = None if folder is None else owned(os.fspath(folder / _owned_part(file)))
    return PublicLocation(
        "strict_report",
        _scope_parts(scope),
        _KEY,
        exact=exact,
    )


def out_dir() -> PublicLocation:
    """The folder of `--out-dir`; the caller resolves the flag it passed."""
    return PublicLocation("out_dir", {}, _KEY)


def config_dir() -> PublicLocation:
    """The folder of the config file, where a plain relative target is placed."""
    return PublicLocation("config_dir", {}, _KEY)


def run_folder(scope: RunScope) -> PublicLocation:
    """The run folder `out/<pipeline>/<run id>` under the project the scope names."""
    folder = scope.exact_pipeline_folder()
    exact = None if folder is None else owned(os.fspath(folder / _owned_part(scope.run_id)))
    return PublicLocation(
        "run_folder",
        _scope_parts(scope),
        _KEY,
        exact=exact,
    )


def target(table: Owned | int, root: str) -> PublicLocation:
    """One published target file: the target `table` and the `root` its path was placed under.

    A key the display rule refuses (a credential URL) is named by its position in the config's
    `targets` mapping instead (`table` is then that count). The lookup shows `table` as `<withheld>`
    and carries the decimal-string `index`.

    `declared_target` resolves straight to `targets[table].path` of the caller's config. The other
    roots join the declared relative path to the folder that `root` names.
    """
    if root not in _TARGET_ROOTS:
        raise ValueError("a target root is out_dir, run_folder, config_dir or declared_target")
    if isinstance(table, int):
        parts = {"table": _WITHHELD_TABLE, "index": _index_part(table), "root": root}
        return PublicLocation("target", parts, _KEY)
    return PublicLocation("target", {"table": _owned_part(table), "root": root}, _KEY)
