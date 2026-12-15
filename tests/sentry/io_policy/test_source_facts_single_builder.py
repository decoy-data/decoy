"""G-ONE-SOURCE-FACTS: every CLI compile gets its `sources=` from `pipeline_source_facts`.

`compile_plan` requires `sources=`, so a compile site cannot forget the keyword; it can only pass
the wrong value. Three sites once passed the empty constant `NO_SOURCES`, so a typed Parquet
column was refused as if it were text. The one builder is `pipeline_source_facts` in
`src/decoy/cli/io/_source_facts.py`. This sentry walks every module under `src/decoy/` and, outside
that module, fails on:

- the name `NO_SOURCES`, as an import (with or without an alias), a bare name or an attribute;
- a call of `SourceFacts`, `build_source_facts`, `source_facts_of` or `table_source_facts`.

An exemption is the exact `<file>::<name>` of a site, with a reason, in the shrink-only baseline
`tests/sentry/baselines/source-facts-allow.json`. It starts empty. A stale exemption is red.

Named limits of a syntax walk: a name reached through `getattr(mod, "NO_SOURCES")`, a `from x
import *`, and a builder call through a name bound to another spelling by assignment.
"""

from __future__ import annotations

import ast
from pathlib import Path

import pytest
from tests.sentry._ratchet import load_allowlist

ROOT = Path(__file__).resolve().parents[3]
SRC = ROOT / "src" / "decoy"
OWNER = "cli/io/_source_facts.py"
EMPTY_CONSTANT = "NO_SOURCES"
BUILDERS = frozenset({"SourceFacts", "build_source_facts", "source_facts_of", "table_source_facts"})

ALLOWED_KEYS = frozenset(load_allowlist("source-facts-allow"))


def violations(source: str, rel: str) -> list[tuple[int, str]]:
    """The (line, key) of each banned reference in one module's source."""
    found: list[tuple[int, str]] = []
    for node in ast.walk(ast.parse(source)):
        name: str | None = None
        if isinstance(node, ast.alias) and node.name.rpartition(".")[2] == EMPTY_CONSTANT:
            name = EMPTY_CONSTANT
        elif isinstance(node, ast.Name) and node.id == EMPTY_CONSTANT:
            name = EMPTY_CONSTANT
        elif isinstance(node, ast.Attribute) and node.attr == EMPTY_CONSTANT:
            name = EMPTY_CONSTANT
        elif isinstance(node, ast.Call):
            func = node.func
            callee = func.id if isinstance(func, ast.Name) else getattr(func, "attr", None)
            if callee in BUILDERS:
                name = callee
        if name is not None:
            found.append((getattr(node, "lineno", 0), f"{rel}::{name}"))
    return sorted(found)


def scan() -> list[tuple[int, str]]:
    found: list[tuple[int, str]] = []
    for path in sorted(SRC.rglob("*.py")):
        rel = path.relative_to(SRC).as_posix()
        if rel == OWNER:
            continue
        found += violations(path.read_text(encoding="utf-8"), rel)
    return found


def test_no_second_builder_of_source_facts() -> None:
    bad = [f"{key} (line {line})" for line, key in scan() if key not in ALLOWED_KEYS]
    assert bad == [], "build source facts with pipeline_source_facts only:\n" + "\n".join(bad)


def test_allowlist_has_no_stale_entry() -> None:
    live = {key for _line, key in scan()}
    assert sorted(ALLOWED_KEYS - live) == [], "shrink the baseline: these sites are gone"


def test_the_owner_module_exists_and_builds() -> None:
    text = (SRC / OWNER).read_text(encoding="utf-8")
    assert "build_source_facts" in text


@pytest.mark.parametrize(
    "snippet",
    [
        "from decoy_engine.contracts.column_shape import NO_SOURCES\n",
        "from decoy_engine.contracts.column_shape import NO_SOURCES as EMPTY\n",
        "import decoy_engine.contracts.column_shape as cs\nx = cs.NO_SOURCES\n",
        "x = NO_SOURCES\n",
        "from m import SourceFacts\nx = SourceFacts()\n",
        "from m import build_source_facts\nx = build_source_facts(caller={})\n",
        "import m\nx = m.source_facts_of({})\n",
        "import m\nx = m.table_source_facts('t', None, m.y)\n",
    ],
)
def test_each_banned_form_is_seen(snippet: str) -> None:
    assert violations(snippet, "x.py") != []


def test_a_clean_module_is_not_flagged() -> None:
    clean = (
        "from decoy.cli.io import pipeline_source_facts\n"
        "facts = pipeline_source_facts({}, base_dir)\n"
        "other = SourceFactsReport()\n"
    )
    assert violations(clean, "x.py") == []
