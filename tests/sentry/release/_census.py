"""The CLI's stability census: the tier of every name in the Python surface.

The surface is the root `decoy` names (`_LAZY_API` and `__version__`), `decoy.api.__all__` and
`decoy.cli.exit_codes.__all__`. `classify` applies the order in `src/decoy/_stability.py` and
returns the tier of each export plus the findings (E2a to E4, E9). It decides no engine tier:
`is_experimental_export` and `tier_key` come from the engine seam, and `read_source` below is
the one reader the seam asks the caller for.
"""

from __future__ import annotations

import functools
import importlib
import inspect
from collections.abc import Callable, Iterable, Mapping, Sequence
from types import ModuleType, SimpleNamespace
from typing import Any, NamedTuple

from decoy._stability import (
    EXPERIMENTAL,
    FROZEN,
    ROOT_MODULE,
    SURFACE_MODULES,
    TIER_EXCEPTIONS,
    is_experimental_export,
    tier_key,
)

LAZY_TARGET = "decoy.api"


class Export(NamedTuple):
    module: str
    name: str
    obj: Any


@functools.cache
def read_source(module: str) -> str:
    """Source text of `module`. Raises `OSError` when the `.py` file is missing: fail closed."""
    return inspect.getsource(importlib.import_module(module))


def collect(
    root: ModuleType | SimpleNamespace,
    surface: Mapping[str, Any],
    *,
    root_name: str = ROOT_MODULE,
    target: str = LAZY_TARGET,
) -> tuple[list[Export], list[str]]:
    """Every export of the surface, and E2a findings for lazy names with no target.

    `root` has `_LAZY_API` and `__version__`; `surface` maps a module name to its module. A lazy
    name resolves through `surface[target]`, so the lookup never raises `AttributeError`.
    """
    found: list[str] = []
    exports: list[Export] = []
    for mod_name, mod in surface.items():
        exports += [Export(mod_name, n, getattr(mod, n)) for n in mod.__all__]
    api = surface[target]
    for name in sorted(root._LAZY_API):
        if not hasattr(api, name):
            found.append(f"{root_name}.{name}: lazy name has no target")
        else:
            exports.append(Export(root_name, name, getattr(api, name)))
    exports.append(Export(root_name, "__version__", root.__version__))
    return exports, found


def classify(
    exports: Sequence[Export],
    *,
    surface: Mapping[str, str] = SURFACE_MODULES,
    exceptions: Iterable[tuple[str, str, str]] = TIER_EXCEPTIONS,
    root_name: str = ROOT_MODULE,
    read: Callable[[str], str] = read_source,
) -> tuple[dict[tuple[str, str], str], list[str]]:
    """The final tier of each `(module, name)` and the findings, empty when the surface is true."""
    rows = {(m, n): t for m, n, t in exceptions}
    found = [
        f"{m}.{n}: stale row"
        for (m, n) in rows
        if not any(e.module == m and e.name == n for e in exports)
    ]
    tiers: dict[tuple[str, str], str] = {}
    by_key: dict[object, str] = {}
    for e in exports:
        if e.module == root_name:
            continue
        tiers[(e.module, e.name)] = rows.get((e.module, e.name), surface[e.module])
        by_key.setdefault(tier_key(e.name, e.obj), tiers[(e.module, e.name)])
    for e in exports:
        if e.module != root_name:
            continue
        tier = rows.get((e.module, e.name)) or by_key.get(tier_key(e.name, e.obj))
        if tier is None:
            found.append(f"{e.module}.{e.name}: no tier")
        else:
            tiers[(e.module, e.name)] = tier
    groups: dict[object, set[str]] = {}
    spelled: dict[object, list[str]] = {}
    for e in exports:
        if (e.module, e.name) in tiers:
            key = tier_key(e.name, e.obj)
            groups.setdefault(key, set()).add(tiers[(e.module, e.name)])
            spelled.setdefault(key, []).append(f"{e.module}.{e.name}={tiers[(e.module, e.name)]}")
    found += [
        "one object, two tiers: " + ", ".join(sorted(spelled[k]))
        for k, tier_set in groups.items()
        if len(tier_set) > 1
    ]
    for e in exports:
        if tiers.get((e.module, e.name)) == FROZEN and is_experimental_export(e.name, e.obj, read):
            found.append(f"{e.module}.{e.name}: frozen CLI name over an engine experimental object")
    return tiers, found


def live() -> tuple[list[Export], list[str]]:
    """The exports of the real surface and the E2a findings."""
    import decoy

    surface: dict[str, ModuleType] = {n: importlib.import_module(n) for n in SURFACE_MODULES}
    return collect(decoy, surface)


def experimental_names(tiers: Mapping[tuple[str, str], str]) -> set[str]:
    """The distinct names that have the experimental tier, in any module."""
    return {n for (_, n), t in tiers.items() if t == EXPERIMENTAL}


def command_findings(listed: Sequence[str], cmds: Sequence[Any], marker: str) -> list[str]:
    """Findings for `EXPERIMENTAL_COMMANDS` against a command tree (`tests.command_tree.Cmd`).

    A listed command must exist and its help text must start with `marker`. A visible command
    whose help starts with `marker` must be listed.
    """
    paths = {" ".join(c.path): c for c in cmds if c.path}
    found = []
    for name in listed:
        cmd = paths.get(name)
        if cmd is None:
            found.append(f"{name}: stale row")
        elif not (cmd.command.help or "").lstrip().startswith(marker):
            found.append(f"{name}: help text lacks the marker")
    found += [
        f"{name}: marked but not listed"
        for name, cmd in sorted(paths.items())
        if not cmd.hidden
        and (cmd.command.help or "").lstrip().startswith(marker)
        and name not in listed
    ]
    return found
