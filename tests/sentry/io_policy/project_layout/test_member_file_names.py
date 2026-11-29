"""AT-S4-6: the member file names are spelled in `cli/io/_member_file.py` only.

A path built from `"pipeline.yaml"` outside that leaf would miss a `.decoy` member on one
command. The walk flags a string constant that is exactly `pipeline.yaml` or `pipeline.decoy`
under `src/decoy/cli`, outside the leaf and two named (file, function) sites that write
CLI-made YAML. Help and epilog text that only contains the name is not a match.

Named limit: a name assembled at run time (`"pipeline." + "yaml"`).
"""

from __future__ import annotations

import ast
from pathlib import Path

CLI = Path(__file__).resolve().parents[4] / "src" / "decoy" / "cli"
NAMES = frozenset({"pipeline.yaml", "pipeline.decoy"})
LEAF = "io/_member_file.py"
ALLOWED = frozenset({("demo.py", "_run_single_demo"), ("gen/_scaffold.py", "_validate_pair")})


def name_sites(source: str) -> list[tuple[str, int]]:
    """(top-level function name or `<module>`, line) of each constant equal to a member name."""
    found: list[tuple[str, int]] = []
    tree = ast.parse(source)
    scopes: list[tuple[str, ast.AST]] = [
        (n.name, n) for n in tree.body if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))
    ]
    inside: set[int] = set()
    for scope, node in scopes:
        for sub in ast.walk(node):
            if isinstance(sub, ast.Constant) and sub.value in NAMES:
                found.append((scope, sub.lineno))
                inside.add(id(sub))
    for sub in ast.walk(tree):
        if isinstance(sub, ast.Constant) and sub.value in NAMES and id(sub) not in inside:
            found.append(("<module>", sub.lineno))
    return found


def test_no_cli_module_spells_a_member_file_name_outside_the_leaf() -> None:
    stray: dict[str, list[tuple[str, int]]] = {}
    for path in sorted(CLI.rglob("*.py")):
        rel = path.relative_to(CLI).as_posix()
        if rel == LEAF:
            continue
        hits = [
            (scope, line)
            for scope, line in name_sites(path.read_text(encoding="utf-8"))
            if (rel, scope) not in ALLOWED
        ]
        if hits:
            stray[rel] = hits
    assert stray == {}


def test_the_allowed_sites_still_exist() -> None:
    for rel, scope in sorted(ALLOWED):
        hits = name_sites((CLI / rel).read_text(encoding="utf-8"))
        assert any(s == scope for s, _ in hits), (rel, scope)


def test_a_seeded_spelling_is_seen() -> None:
    assert name_sites('p = root / "pipelines" / name / "pipeline.yaml"\n') == [("<module>", 1)]
    assert name_sites('def f(r):\n    return r / "pipeline.decoy"\n') == [("f", 2)]
    assert name_sites('HELP = "run pipeline.yaml here"\n') == []


# --- the second half of the class: naming the member folder or table outside the leaf ----------

LEAF_NAMES = frozenset({"PIPELINES_DIR", "PIPELINE_FILES"})
NAME_ALLOWED = frozenset(
    {
        ("project/_new.py", "create_project"),
        ("project/_scaffold.py", "check_folder"),
        ("io/_pipelines.py", "list_pipelines"),
    }
)


def leaf_name_sites(source: str) -> list[tuple[str, int]]:
    """(top-level function or `<module>`, line) of each use of a leaf-owned name.

    Import statements and `__all__` entries are not uses. A module that builds a member path from
    `PIPELINES_DIR` or `PIPELINE_FILES` itself skips the ambiguity and link rules of the leaf.
    """
    tree = ast.parse(source)
    found: list[tuple[str, int]] = []
    for node in tree.body:
        scope = (
            node.name if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) else "<module>"
        )
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            continue
        for sub in ast.walk(node):
            if isinstance(sub, ast.Name) and sub.id in LEAF_NAMES:
                found.append((scope, sub.lineno))
    return found


def test_no_cli_module_builds_a_member_path_outside_the_leaf() -> None:
    stray: dict[str, list[tuple[str, int]]] = {}
    for path in sorted(CLI.rglob("*.py")):
        rel = path.relative_to(CLI).as_posix()
        if rel in (LEAF, "io/__init__.py"):
            continue
        hits = [
            (scope, line)
            for scope, line in leaf_name_sites(path.read_text(encoding="utf-8"))
            if (rel, scope) not in NAME_ALLOWED
        ]
        if hits:
            stray[rel] = hits
    assert stray == {}


def test_the_allowed_name_sites_still_exist() -> None:
    for rel, scope in sorted(NAME_ALLOWED):
        hits = leaf_name_sites((CLI / rel).read_text(encoding="utf-8"))
        assert any(s == scope for s, _ in hits), (rel, scope)


def test_a_seeded_member_path_is_seen() -> None:
    assert leaf_name_sites("p = root / PIPELINES_DIR / name\n") == [("<module>", 1)]
    assert leaf_name_sites("def f():\n    return PIPELINE_FILES[0]\n") == [("f", 2)]
    assert leaf_name_sites("from x import PIPELINES_DIR\n") == []
