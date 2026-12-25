"""AT-UK1-14: every pick of a release key goes through `key_rotation`.

The guard walks the syntax tree of every module under `src/decoy`. Outside `key_rotation.py` and
`release_key.py` it refuses any reference to the pin loaders (the two runtime ones and the two ceremony ones) (a call, a bare name or attribute,
an import, an alias) and any string constant that holds a pin file name. No module is excepted:
`__main__._key_unresolved` asks `key_rotation.require_pinned_key()`.

Covered spellings: the habits a person or tool would write. Deliberate evasion (`getattr` with a
built string, `importlib`) is out of scope.
"""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

import decoy

SRC = Path(decoy.__file__).resolve().parent
OWNERS = frozenset({"distribution/key_rotation.py", "distribution/release_key.py"})
LOADERS = frozenset(
    {"pinned_public_pem", "pinned_backup_pem", "committed_main_pem", "committed_backup_pem"}
)
FILE_NAMES = ("release_key.pub.pem", "release_backup_key.pub.pem", "key_rotation.json")


def _violations_at(node: ast.AST) -> list[tuple[int, str]]:
    """What this one node says that only the owners may say."""
    line = getattr(node, "lineno", 0)
    if isinstance(node, ast.Name) and node.id in LOADERS:
        return [(line, f"name {node.id}")]
    if isinstance(node, ast.Attribute) and node.attr in LOADERS:
        return [(line, f"attribute {node.attr}")]
    if isinstance(node, ast.alias) and node.name.split(".")[-1] in LOADERS:
        return [(line, f"import {node.name}")]
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        if any(name in node.value for name in FILE_NAMES):
            return [(line, "pin file name")]
    return []


def scan(root: Path) -> list[str]:
    """Every bypass under ``root`` as `path:line: what`, the two owner modules skipped."""
    problems: list[str] = []
    for path in sorted(root.rglob("*.py")):
        rel = path.relative_to(root).as_posix()
        if rel in OWNERS:
            continue
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            problems += [f"{rel}:{line}: {what}" for line, what in _violations_at(node)]
    return problems


def test_the_tree_has_no_bypass() -> None:
    assert scan(SRC) == []


SEEDS = {
    "call in the CLI": (
        "cli/upgrade.py",
        "from decoy.distribution import release_key\nrelease_key.pinned_public_pem()\n",
    ),
    "aliased module": (
        "distribution/installer.py",
        "import decoy.distribution.release_key as rk\nrk.pinned_backup_pem()\n",
    ),
    "aliased import": (
        "distribution/installer.py",
        "from decoy.distribution.release_key import pinned_backup_pem as p\n",
    ),
    "bare reference": (
        "cli/upgrade.py",
        "from decoy.distribution import release_key\nf = release_key.pinned_public_pem\n",
    ),
    "file name": ("distribution/layout.py", 'NAME = "release_backup_key.pub.pem"\n'),
    "statement file name": ("distribution/layout.py", 'NAME = "key_rotation.json"\n'),
    "committed main loader": (
        "cli/upgrade.py",
        "from decoy.distribution import release_key\nrelease_key.committed_main_pem()\n",
    ),
    "committed backup loader": (
        "distribution/installer.py",
        "from decoy.distribution.release_key import committed_backup_pem\n",
    ),
    "the entry module": (
        "__main__.py",
        "def _key_unresolved():\n    release_key.pinned_public_pem()\n",
    ),
}


@pytest.mark.parametrize("name", SEEDS)
def test_a_seeded_bypass_is_found(tmp_path: Path, name: str) -> None:
    rel, source = SEEDS[name]
    target = tmp_path / rel
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(source, encoding="utf-8")

    assert scan(tmp_path), name


def test_the_owners_are_not_scanned(tmp_path: Path) -> None:
    owner = tmp_path / "distribution" / "key_rotation.py"
    owner.parent.mkdir()
    owner.write_text("release_key.pinned_public_pem()\n", encoding="utf-8")

    assert scan(tmp_path) == []
