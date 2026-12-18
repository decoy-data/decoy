"""AT-F2a: every surface that freezes at 1.0.0 has a row in `docs/release/frozen-surfaces.md`.

The map is the one place that says what is frozen and which test pins it. This sentry reads it with
the CODEMAP path grammar, checks that every test path a row names exists, and enumerates each
completeness source from the code or the source document, so a surface with no row turns it red.
A row may carry `accepted-known-limit: <id>` instead of a test; the readiness instance lists it.
"""

from __future__ import annotations

import ast
import json
import re
from pathlib import Path

from tests.command_tree import json_leaf_commands
from tests.e2e.release_freeze.write_shapes import SNAPSHOT
from tests.sentry.layout import map_paths, section
from tests.sentry.release import _tags
from tests.sentry.release._census import classify, experimental_names, live

from decoy._stability import EXPERIMENTAL_COMMANDS

ROOT = Path(__file__).resolve().parents[3]
MAP = ROOT / "docs" / "release" / "frozen-surfaces.md"
VERSIONING = ROOT / "docs" / "release" / "versioning.md"
HEADER = ("Surface", "Completeness source", "Owning code", "Pinning test or snapshot")
SURFACE, SOURCE, OWNER, TEST = range(4)
KNOWN_LIMIT = re.compile(r"accepted-known-limit: \S+")
FROZEN_HEADING = "## Frozen surfaces table"
EXPERIMENTAL_HEADING = "## Experimental surfaces"
TIERS_HEADING = "## Stability tiers"
ENGINE_ROW = "Engine experimental surfaces"


def rows(text: str) -> list[list[str]]:
    lines = [ln for ln in text.splitlines() if ln.startswith("|")]
    return [[c.strip() for c in ln.strip().strip("|").split("|")] for ln in lines][2:]


def public_surface_items(text: str) -> list[int]:
    """The numbers of the stable items listed under "Public surface" in versioning.md."""
    body = section(text, "## Public surface (the contract MAJOR protects)")
    stable = body.split("These are NOT stable")[0]
    return [int(n) for n in re.findall(r"^(\d+)\. ", stable, flags=re.M)]


def registry_experimental() -> set[str]:
    """The experimental names the registry gives the live surface."""
    return experimental_names(classify(live()[0])[0])


def experimental_table_names(table: list[list[str]]) -> list[str]:
    """The code spans of each `Python API:` row's surface cell, one entry per occurrence."""
    return [
        n
        for r in table
        if r[SURFACE].startswith("Python API:")
        for n in re.findall(r"`([^`]+)`", r[SURFACE])
    ]


def tier_list(versioning: str) -> set[str]:
    """The lines of the code block under "Stability tiers" in versioning.md."""
    block = re.search(r"```\n(.*?)```", section(versioning, TIERS_HEADING), flags=re.S)
    return set(block.group(1).split()) if block else set()


def exit_code_names() -> list[str]:
    tree = ast.parse((ROOT / "src" / "decoy" / "cli" / "exit_codes.py").read_text(encoding="utf-8"))
    for node in tree.body:
        if isinstance(node, ast.Assign) and getattr(node.targets[0], "id", "") == "__all__":
            return [e.value for e in node.value.elts]  # type: ignore[attr-defined]
    raise AssertionError("exit_codes.py lost __all__")


def findings(text: str, versioning: str | None = None) -> list[str]:
    """Why ``text`` is not a true frozen-surface map; empty when it is."""
    if versioning is None:
        versioning = VERSIONING.read_text(encoding="utf-8")
    table = rows(section(text, FROZEN_HEADING))
    experimental = rows(section(text, EXPERIMENTAL_HEADING))
    found = [f"missing path: {m}" for m in map_paths(text, ROOT, (OWNER, TEST))]
    found += [
        f"row without a test: {r[SURFACE]}"
        for r in table + experimental
        if "/" not in r[TEST] and not KNOWN_LIMIT.search(r[TEST])
    ]
    sources = " ".join(r[SOURCE] for r in table)
    found += [
        f"no row for versioning.md item {n}"
        for n in public_surface_items(versioning)
        if f"item {n}" not in sources
    ]
    exit_row = " ".join(" ".join(r) for r in table if "exit_codes" in r[SOURCE])
    found += [
        f"no row for exit_codes.__all__ name {n}"
        for n in exit_code_names()
        if (n not in exit_row if not n.startswith("EXIT_") else "`EXIT_*`" not in exit_row)
    ]
    names = registry_experimental()
    listed = experimental_table_names(experimental)
    found += [f"experimental table: missing {n}" for n in sorted(names - set(listed))]
    found += [f"experimental table: stray {n}" for n in sorted(set(listed) - names)]
    found += [
        f"experimental table: {n} listed {listed.count(n)} times"
        for n in sorted(names)
        if listed.count(n) > 1
    ]
    found += [
        f"experimental table: missing command {c}"
        for c in EXPERIMENTAL_COMMANDS
        if f"`decoy {c}`" not in "\n".join(" ".join(r) for r in experimental)
    ]
    if not any(r[SURFACE].startswith(ENGINE_ROW) for r in experimental):
        found.append("experimental table: no engine row")
    frozen_text = " ".join(" ".join(r) for r in table)
    found += [
        f"frozen table names experimental {n}" for n in sorted(names) if f"`{n}`" in frozen_text
    ]
    tiers = tier_list(versioning)
    found += [f"versioning.md: missing {n}" for n in sorted(names - tiers)]
    found += [f"versioning.md: stray {n}" for n in sorted(tiers - names)]
    for schema in sorted((ROOT / "docs" / "schemas").glob("*.json")):
        if schema.name not in text:
            found.append(f"no row for docs/schemas/{schema.name}")
    snapshot = SNAPSHOT.relative_to(ROOT).as_posix()
    tagged = _tags.map_tags(text)
    found += [f"no row for tag {tag}" for tag in sorted(_tags.source_tags()) if tag not in tagged]
    needles = ("src/decoy/distribution/", "cli-local-1", "src/decoy/_version.py", snapshot)
    needles += ("S7B-KL-1", "docs/release/public-renames.md")
    needles += ("tests/sentry/release/test_hidden_names.py",)
    needles += ("src/decoy/cli/io/_member_file.py",)
    for needle in needles:
        if needle not in text:
            found.append(f"no row for {needle}")
    return found


def test_the_map_has_its_four_columns() -> None:
    first = next(ln for ln in MAP.read_text(encoding="utf-8").splitlines() if ln.startswith("|"))
    assert tuple(c.strip() for c in first.strip().strip("|").split("|")) == HEADER


def test_every_row_names_an_existing_test() -> None:
    text = MAP.read_text(encoding="utf-8")
    assert [f for f in findings(text) if f.startswith(("missing path", "row without"))] == []


def test_every_source_item_has_a_row() -> None:
    text = MAP.read_text(encoding="utf-8")
    assert [f for f in findings(text) if f.startswith("no row")] == []


def test_the_evidence_row_names_the_tags_the_engine_registers() -> None:
    """The engine owns the tags; the map row names its `payload_schema` and each read alias.

    That a written manifest carries `payload_schema` is proved on emitted evidence in
    `tests/e2e/test_evidence_read_set.py`.
    """
    from decoy_engine.records import kind_spec

    spec = kind_spec("evidence")
    row = next(
        ln for ln in MAP.read_text(encoding="utf-8").splitlines() if "evidence payload" in ln
    )
    for tag in (spec.payload_schema, *spec.read_aliases):
        assert f"`{tag}`" in row, tag


def test_the_json_row_is_backed_by_a_snapshot_with_every_json_command() -> None:
    snapshot = json.loads(SNAPSHOT.read_text(encoding="utf-8"))
    assert set(snapshot) == json_leaf_commands()


def test_the_real_map_is_clean() -> None:
    assert findings(MAP.read_text(encoding="utf-8")) == []


def test_a_dropped_row_is_found() -> None:
    lines = MAP.read_text(encoding="utf-8").splitlines()
    for i, line in enumerate(lines[2:], start=2):
        if line.startswith("|"):
            seeded = "\n".join(lines[:i] + lines[i + 1 :])
            assert findings(seeded) != [], f"dropping row {i} went unnoticed: {line[:60]}"


def test_a_row_pointing_at_a_missing_test_is_found() -> None:
    text = MAP.read_text(encoding="utf-8").replace(
        "tests/unit/test_exit_codes.py", "tests/unit/test_exit_codes_gone.py", 1
    )
    assert any("test_exit_codes_gone.py" in f for f in findings(text))


def test_a_row_with_no_test_cell_is_found() -> None:
    lines = MAP.read_text(encoding="utf-8").splitlines()
    first = next(i for i, ln in enumerate(lines) if ln.startswith("|"))
    cells = lines[first + 2].strip().strip("|").split("|")
    cells[TEST] = " none "
    lines[first + 2] = "|" + "|".join(cells) + "|"
    assert any(f.startswith("row without a test") for f in findings("\n".join(lines)))


def _without(text: str, marker: str) -> str:
    kept = [ln for ln in text.splitlines() if not ln.startswith(marker)]
    assert len(kept) < len(text.splitlines()), f"no row starts with {marker}"
    return "\n".join(kept)


def test_a_dropped_frozen_row_is_named() -> None:
    seeded = _without(MAP.read_text(encoding="utf-8"), "| Exit-code integers")
    assert any(f.startswith("no row for exit_codes.__all__ name") for f in findings(seeded))


def test_a_dropped_experimental_row_is_named() -> None:
    seeded = _without(MAP.read_text(encoding="utf-8"), "| Python API: `mask` |")
    assert "experimental table: missing mask" in findings(seeded)


def test_the_engine_row_is_required() -> None:
    seeded = _without(MAP.read_text(encoding="utf-8"), "| Engine experimental surfaces")
    assert "experimental table: no engine row" in findings(seeded)


def test_a_stray_experimental_row_is_named() -> None:
    text = MAP.read_text(encoding="utf-8")
    row = next(ln for ln in text.splitlines() if ln.startswith("| Python API: `mask` |"))
    seeded = text.replace(row, row + "\n" + row.replace("`mask`", "`demo`"))
    assert "experimental table: stray demo" in findings(seeded)


def test_a_duplicated_experimental_name_is_named() -> None:
    text = MAP.read_text(encoding="utf-8")
    row = next(
        ln for ln in text.splitlines() if ln.startswith("| Python API: `ConfigValidationError`")
    )
    seeded = text.replace(
        row, row.replace("`ConfigValidationError`", "`ConfigValidationError`, `scan`", 1), 1
    )
    assert "experimental table: scan listed 2 times" in findings(seeded)


def test_an_experimental_name_in_the_frozen_table_is_named() -> None:
    text = MAP.read_text(encoding="utf-8")
    row = "| Python API: `mask` | `_LAZY_API` | `src/decoy/api.py` | `tests/unit/test_api.py` |"
    seeded = text.replace("## Experimental surfaces", row + "\n\n## Experimental surfaces", 1)
    assert "frozen table names experimental mask" in findings(seeded)


def test_without_the_frozen_heading_every_row_is_missing() -> None:
    seeded = MAP.read_text(encoding="utf-8").replace(FROZEN_HEADING, "## Table", 1)
    assert any(f.startswith("no row for exit_codes.__all__ name") for f in findings(seeded))


def test_a_dropped_tier_list_line_is_named() -> None:
    text = VERSIONING.read_text(encoding="utf-8")
    seeded = text.replace("\nmask\n", "\n", 1)
    assert "versioning.md: missing mask" in findings(MAP.read_text(encoding="utf-8"), seeded)
