"""Load a `scripts/release/_rel_*.py` module by path. The directory has no package name, and the
modules import `_rel_inputs` as a sibling, so `_rel_inputs` is loaded first and every module sees
the one object in `sys.modules`."""

from __future__ import annotations

import importlib.util
import sys
import types

from tests.unit.release._stage_fixture import ROOT, load_rel_inputs


def load_rel(name: str) -> types.ModuleType:
    load_rel_inputs()
    if name in sys.modules:
        return sys.modules[name]
    spec = importlib.util.spec_from_file_location(name, ROOT / "scripts" / "release" / f"{name}.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module
