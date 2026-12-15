"""Every name of the CLI's Python surface has exactly one tier, frozen or experimental.

The surface is `decoy.__init__` (the lazy names and `__version__`), `decoy.api.__all__` and
`decoy.cli.exit_codes.__all__`. The tiers come from `src/decoy/_stability.py`; the engine's
identity rule comes from the seam `decoy_engine.contracts.stability`. This file also holds the
guards that keep the CLI from growing a second copy of that rule (E12) and the provenance check
that the labels are imported, never retyped (AT-8).
"""

from __future__ import annotations

import ast
import subprocess
import sys
from pathlib import Path
from types import ModuleType, SimpleNamespace

import decoy_engine.contracts.stability as seam
import pytest
from decoy_engine import sdk
from tests.sentry.release import _census
from tests.sentry.release._census import Export, classify, collect, live

import decoy
import decoy._stability as registry
import decoy.api
import decoy.cli.exit_codes
import decoy.cli.extras
from decoy._stability import EXPERIMENTAL, FROZEN, SURFACE_MODULES

ROOT = Path(__file__).resolve().parents[3]
STABILITY = ROOT / "src" / "decoy" / "_stability.py"
CENSUS = ROOT / "tests" / "sentry" / "release" / "_census.py"

EXPERIMENTAL_NAMES = {
    "mask",
    "scan",
    "MaskSecretConfigError",
    "ConfigValidationError",
    "UnsupportedCloudEndpointError",
    "PreScanWarning",
    "PreScanBlockedError",
    "PreScanFailedError",
}
SEAM_NAMES = (
    "FROZEN",
    "EXPERIMENTAL",
    "INTERNAL",
    "TIERS",
    "EXPERIMENTAL_MARKER",
    "is_experimental_export",
    "tier_key",
)
SEAM_MODULE = "decoy_engine.contracts.stability"
# Names and attributes that mean "this code decides an engine tier itself" (E12).
BANNED = {"EXPERIMENTAL_MODULE", "EXPERIMENTAL_OBJECTS", "__module__", "__qualname__"}


def second_rule_findings(file: str, source: str) -> list[str]:
    """E12: a use of the engine tables, `__module__`, `__qualname__` or `id()`."""
    found = []
    for node in ast.walk(ast.parse(source)):
        # `from seam import EXPERIMENTAL_OBJECTS as rules`: the banned name is the alias's
        # original name, which no Name node carries, so check the import statement itself.
        if isinstance(node, ast.ImportFrom) and any(a.name in BANNED for a in node.names):
            found.append(f"second engine tier rule in {file}:{node.lineno}")
            continue
        hit = (
            (isinstance(node, ast.Name) and node.id in BANNED)
            or (isinstance(node, ast.Attribute) and node.attr in BANNED)
            or (isinstance(node, ast.Constant) and node.value in BANNED)
            or (
                isinstance(node, ast.Call)
                and isinstance(node.func, ast.Name)
                and node.func.id == "id"
            )
        )
        if hit:
            found.append(f"second engine tier rule in {file}:{node.lineno}")
    return found


def _bound_names(node: ast.AST) -> list[str]:
    if isinstance(node, ast.Assign):
        targets = node.targets
    elif isinstance(node, (ast.AnnAssign, ast.AugAssign, ast.NamedExpr)):
        targets = [node.target]
    elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
        return [node.name]
    else:
        return []
    return [n.id for t in targets for n in ast.walk(t) if isinstance(n, ast.Name)]


def _import_bindings(node: ast.AST) -> list[tuple[str, bool]]:
    """`(bound name, is the seam's own original name)` for each name an import binds."""
    if isinstance(node, ast.ImportFrom):
        from_seam = node.module == SEAM_MODULE and node.level == 0
        return [(a.asname or a.name, from_seam and a.asname in (None, a.name)) for a in node.names]
    if isinstance(node, ast.Import):
        return [((a.asname or a.name).split(".")[0], False) for a in node.names]
    return []


def provenance_findings(source: str) -> list[str]:
    """AT-8: each seam name has exactly one binding, a plain `from <seam> import <name>`.

    Every other binding of a protected name fails, whatever its spelling: an assignment, a
    `def` or `class`, an import from another module, or an alias. A star import fails too,
    because it can bind a protected name without writing it.
    """
    tree = ast.parse(source)
    found: list[str] = []
    seam_imports: dict[str, int] = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and any(a.name == "*" for a in node.names):
            found.append(f"star import (line {node.lineno})")
        for name, plain_seam in _import_bindings(node):
            if name not in SEAM_NAMES:
                continue
            if plain_seam:
                seam_imports[name] = seam_imports.get(name, 0) + 1
            else:
                found.append(f"{name}: bound here, not imported from seam (line {node.lineno})")
        found += [
            f"{n}: bound here, not imported (line {node.lineno})"
            for n in _bound_names(node)
            if n in SEAM_NAMES
        ]
    for n in SEAM_NAMES:
        if seam_imports.get(n, 0) == 0:
            found.append(f"{n}: not imported from {SEAM_MODULE}")
        elif seam_imports[n] > 1:
            found.append(f"{n}: imported from {SEAM_MODULE} {seam_imports[n]} times")
    return found


def _values(namespace: dict[str, object]) -> dict[str, object]:
    return {
        n: v
        for n, v in namespace.items()
        if not n.startswith("__") and not callable(v) and not isinstance(v, ModuleType)
    }


def copied_values(registry: dict[str, object], engine: dict[str, object]) -> list[str]:
    """Registry values that equal an engine value without being that same object (AT-8)."""
    return [
        f"{n} equals engine {m} but is a different object"
        for n, v in _values(registry).items()
        for m, e in _values(engine).items()
        if v == e and v is not e
    ]


def _mod(name: str, all_: list[str], **attrs: object) -> ModuleType:
    mod = ModuleType(name)
    mod.__dict__.update(attrs)
    mod.__all__ = all_  # type: ignore[attr-defined]
    return mod


def _fn() -> None:
    pass


def _seeded(lazy: set[str], api: ModuleType, *others: ModuleType) -> tuple[list[Export], list[str]]:
    root = SimpleNamespace(_LAZY_API=lazy, __version__="1.2.3")
    return collect(root, {"decoy.api": api, **{m.__name__: m for m in others}})


class TestLiveSurface:
    def test_every_name_has_one_tier_and_no_finding(self) -> None:
        exports, found = live()
        tiers, more = classify(exports)
        assert found + more == []
        assert len(tiers) == len(exports)

    def test_tiers_equal_the_plan_table(self) -> None:
        tiers, _ = classify(live()[0])
        expected = {("decoy", n): EXPERIMENTAL for n in EXPERIMENTAL_NAMES}
        expected |= {("decoy.api", n): EXPERIMENTAL for n in EXPERIMENTAL_NAMES}
        expected[("decoy", "__version__")] = FROZEN
        names = decoy.cli.exit_codes.__all__
        assert len(names) == 10
        expected |= {("decoy.cli.exit_codes", n): FROZEN for n in names}
        assert tiers == expected

    def test_the_surface_has_27_exports_and_19_objects(self) -> None:
        exports, _ = live()
        assert len(exports) == 27
        assert len({_census.tier_key(e.name, e.obj) for e in exports}) == 19

    def test_a_lazy_name_is_the_api_object(self) -> None:
        for name in decoy._LAZY_API:
            assert getattr(decoy, name) is getattr(decoy.api, name)
        assert (
            decoy.api.UnsupportedCloudEndpointError
            is decoy.cli.extras.UnsupportedCloudEndpointError
        )

    def test_a_bare_import_loads_no_api_module(self) -> None:
        code = "import sys, decoy; decoy.__version__; sys.exit('decoy.api' in sys.modules)"
        assert subprocess.run([sys.executable, "-c", code], check=False).returncode == 0


class TestSeededCells:
    def test_a_lazy_name_with_no_target(self) -> None:
        api = _mod("decoy.api", ["mask"], mask=_fn)
        exports, found = _seeded({"mask", "demo"}, api)
        assert found == ["decoy.demo: lazy name has no target"]
        assert classify(exports)[1] == []

    def test_a_root_object_no_surface_module_exports(self) -> None:
        api = _mod("decoy.api", ["mask"], mask=_fn, Path=Path)
        exports, found = _seeded({"mask", "Path"}, api)
        assert found == []
        assert classify(exports)[1] == ["decoy.Path: no tier"]

    def test_an_object_in_two_modules_under_one_name(self) -> None:
        api = _mod("decoy.api", ["mask"], mask=_fn)
        codes = _mod("seeded.codes", ["mask"], mask=_fn)
        exports, _ = _seeded({"mask"}, api, codes)
        surface = {"decoy.api": EXPERIMENTAL, "seeded.codes": FROZEN}
        assert classify(exports, surface=surface)[1] == [
            "one object, two tiers: decoy.api.mask=experimental, decoy.mask=experimental, "
            "seeded.codes.mask=frozen"
        ]

    def test_an_alias_under_another_name_is_found_by_identity(self) -> None:
        api = _mod("decoy.api", ["mask"], mask=_fn)
        codes = _mod("seeded.codes", ["apply_mask"], apply_mask=_fn)
        exports, _ = _seeded({"mask"}, api, codes)
        surface = {"decoy.api": EXPERIMENTAL, "seeded.codes": FROZEN}
        assert classify(exports, surface=surface)[1] == [
            "one object, two tiers: decoy.api.mask=experimental, decoy.mask=experimental, "
            "seeded.codes.apply_mask=frozen"
        ]

    def test_an_explicit_row_loses_to_the_tier_of_the_other_spelling(self) -> None:
        api = _mod("decoy.api", ["mask"], mask=_fn)
        exports, _ = _seeded({"mask"}, api)
        rows = (("decoy", "mask", FROZEN), ("decoy", "__version__", FROZEN))
        assert classify(exports, exceptions=rows)[1] == [
            "one object, two tiers: decoy.api.mask=experimental, decoy.mask=frozen"
        ]

    def test_a_stale_exception_row(self) -> None:
        api = _mod("decoy.api", ["mask"], mask=_fn)
        exports, _ = _seeded({"mask"}, api)
        rows = (("decoy", "__version__", FROZEN), ("decoy", "gone", FROZEN))
        assert classify(exports, exceptions=rows)[1] == ["decoy.gone: stale row"]


class TestEngineSeam:
    surface = {"seeded.frozen": FROZEN}

    def _frozen(self, name: str, obj: object) -> list[str]:
        return classify([Export("seeded.frozen", name, obj)], surface=self.surface, exceptions=())[
            1
        ]

    def test_a_frozen_constant_over_an_sdk_constant_fails(self) -> None:
        assert self._frozen("SDK_VERSION", sdk.SDK_VERSION) == [
            "seeded.frozen.SDK_VERSION: frozen CLI name over an engine experimental object"
        ]

    def test_a_frozen_class_over_an_sdk_class_fails(self) -> None:
        assert self._frozen("FileSource", sdk.FileSource) == [
            "seeded.frozen.FileSource: frozen CLI name over an engine experimental object"
        ]

    def test_a_frozen_engine_error_that_sdk_re_exports_passes(self) -> None:
        assert self._frozen("ConfigError", sdk.ConfigError) == []

    def test_an_empty_read_fails_closed(self) -> None:
        with pytest.raises(ValueError):
            classify(
                [Export("seeded.frozen", "X", 1)],
                surface=self.surface,
                exceptions=(),
                read=lambda _module: "",
            )

    def test_the_census_hands_the_seam_its_own_reader(self) -> None:
        assert classify.__kwdefaults__["read"] is _census.read_source
        calls = [
            n
            for n in ast.walk(ast.parse(CENSUS.read_text(encoding="utf-8")))
            if isinstance(n, ast.Call)
            and isinstance(n.func, ast.Name)
            and n.func.id == "is_experimental_export"
        ]
        assert calls
        for call in calls:
            assert len(call.args) == 3
            assert isinstance(call.args[2], ast.Name) and call.args[2].id == "read"


class TestProvenance:
    def test_the_registry_imports_every_engine_name(self) -> None:
        assert provenance_findings(STABILITY.read_text(encoding="utf-8")) == []

    def test_a_retyped_label_is_found(self) -> None:
        source = (
            f"from {SEAM_MODULE} import "
            "FROZEN, INTERNAL, TIERS, EXPERIMENTAL_MARKER, is_experimental_export, tier_key\n"
            'EXPERIMENTAL = "experimental"\n'
        )
        found = provenance_findings(source)
        assert any(f.startswith("EXPERIMENTAL: not imported") for f in found)
        assert any(f.startswith("EXPERIMENTAL: bound here") for f in found)

    @pytest.mark.parametrize("shape", ["def tier_key(n, o):\n    return n", "tier_key = id"])
    def test_a_redefined_function_is_found(self, shape: str) -> None:
        names = ", ".join(n for n in SEAM_NAMES if n != "tier_key")
        found = provenance_findings(f"from {SEAM_MODULE} import {names}, tier_key\n{shape}\n")
        assert any(f.startswith("tier_key: bound here") for f in found)

    def test_a_shadowing_import_from_another_module_is_found(self) -> None:
        source = (
            f"from {SEAM_MODULE} import {', '.join(SEAM_NAMES)}\n"
            "from another_module import tier_key\n"
        )
        found = provenance_findings(source)
        assert any(f.startswith("tier_key: bound here, not imported from seam") for f in found)

    def test_an_aliased_seam_import_is_not_the_name(self) -> None:
        names = ", ".join(n for n in SEAM_NAMES if n != "tier_key")
        source = f"from {SEAM_MODULE} import {names}, tier_key as other\n"
        found = provenance_findings(source)
        assert "tier_key: not imported from " + SEAM_MODULE in found

    def test_a_protected_name_aliased_over_another_seam_name_is_found(self) -> None:
        source = f"from {SEAM_MODULE} import {', '.join(SEAM_NAMES)}\nfrom {SEAM_MODULE} import FROZEN as TIERS\n"
        assert any(f.startswith("TIERS: bound here") for f in provenance_findings(source))

    def test_a_second_seam_import_is_found(self) -> None:
        names = ", ".join(SEAM_NAMES)
        found = provenance_findings(
            f"from {SEAM_MODULE} import {names}\nfrom {SEAM_MODULE} import tier_key\n"
        )
        assert f"tier_key: imported from {SEAM_MODULE} 2 times" in found

    def test_a_star_import_is_found(self) -> None:
        source = f"from {SEAM_MODULE} import {', '.join(SEAM_NAMES)}\nfrom other import *\n"
        assert provenance_findings(source) == ["star import (line 2)"]


class TestRuntimeIdentity:
    """The CLI registry hands out the engine's own objects, whatever the source spells."""

    def test_every_protected_name_is_the_engine_object(self) -> None:
        for name in SEAM_NAMES:
            assert getattr(registry, name) is getattr(seam, name), name

    def test_no_other_value_equals_an_engine_table_without_being_it(self) -> None:
        assert copied_values(vars(registry), vars(seam)) == []

    def test_a_retyped_engine_table_is_found(self) -> None:
        mine = {"MY_TIERS": dict(seam.PACKAGE_TIERS), "OWN": ("unrelated",)}
        assert copied_values(mine, vars(seam)) == [
            "MY_TIERS equals engine PACKAGE_TIERS but is a different object"
        ]

    def test_the_same_object_under_another_name_passes(self) -> None:
        assert copied_values({"RULES": seam.PACKAGE_TIERS}, vars(seam)) == []


class TestNoSecondRule:
    def test_the_census_and_the_registry_decide_no_engine_tier(self) -> None:
        for path in (CENSUS, STABILITY):
            source = path.read_text(encoding="utf-8")
            assert second_rule_findings(path.name, source) == []

    @pytest.mark.parametrize(
        "source",
        [
            "x = EXPERIMENTAL_MODULE\n",
            "ok = obj.__module__ == 'decoy_engine.sdk'\n",
            "q = getattr(obj, '__qualname__')\n",
            "k = id(obj)\n",
            f"from {SEAM_MODULE} import EXPERIMENTAL_OBJECTS as rules\nx = rules\n",
            f"from {SEAM_MODULE} import EXPERIMENTAL_MODULE as m\n",
        ],
    )
    def test_a_second_rule_is_found_with_file_and_line(self, source: str) -> None:
        assert second_rule_findings("seed.py", "pass\n" + source) == [
            "second engine tier rule in seed.py:2"
        ]


def test_the_surface_modules_are_the_two_the_plan_names() -> None:
    assert SURFACE_MODULES == {"decoy.api": EXPERIMENTAL, "decoy.cli.exit_codes": FROZEN}
