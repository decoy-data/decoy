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
