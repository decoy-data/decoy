"""AT-UK2-8: one validator for the rotation statement (R1-M7, C-DESIGN).

The statement schema tag and the two payload field names that carry the rules (`revokes`,
`epoch`) are string constants that only `src/decoy/distribution/key_rotation.py` may hold. The
check is constant equality, never substring, so unrelated text that contains the word stays legal.
`packaging_tools/make_version_document.py` must reach the statement only through
`version_document.build_document`: it holds no `key_rotation` constant and no import of the module.
"""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

import decoy

SRC = Path(decoy.__file__).resolve().parent
REPO = SRC.parents[1]
PACKAGING = REPO / "packaging_tools"
OWNER = "distribution/key_rotation.py"
RULE_CONSTANTS = frozenset({"cli-key-rotation/v1", "revokes", "epoch"})
BUILDER = "make_version_document.py"


def _rule_constants(tree: ast.AST) -> list[tuple[int, str]]:
    return [
        (node.lineno, "rule constant")
        for node in ast.walk(tree)
        if isinstance(node, ast.Constant)
        and isinstance(node.value, str)
        and node.value in RULE_CONSTANTS
    ]


def _statement_reach(tree: ast.AST) -> list[tuple[int, str]]:
    """What the builder says about the statement: a `key_rotation` constant or import."""
    found: list[tuple[int, str]] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Constant) and node.value == "key_rotation":
            found.append((node.lineno, "key_rotation constant"))
        elif isinstance(node, ast.Import):
            found += [(node.lineno, "import") for a in node.names if "key_rotation" in a.name]
        elif isinstance(node, ast.ImportFrom):
            names = [a.name for a in node.names]
            if "key_rotation" in (node.module or "") or "key_rotation" in names:
                found.append((node.lineno, "import"))
    return found


def scan(src: Path, packaging: Path) -> list[str]:
    problems: list[str] = []
    for root in (src, packaging):
        for path in sorted(root.rglob("*.py")):
            rel = path.relative_to(root).as_posix()
            if root is src and rel == OWNER:
                continue
            tree = ast.parse(path.read_text(encoding="utf-8"))
            problems += [f"{rel}:{line}: {what}" for line, what in _rule_constants(tree)]
            if root is packaging and rel == BUILDER:
                problems += [f"{rel}:{line}: {what}" for line, what in _statement_reach(tree)]
    return problems


def _tree_copy(tmp_path: Path) -> tuple[Path, Path]:
    src, packaging = tmp_path / "src", tmp_path / "packaging_tools"
    src.mkdir()
    packaging.mkdir()
    for path in SRC.rglob("*.py"):
        target = src / path.relative_to(SRC)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(path.read_text(encoding="utf-8"), encoding="utf-8")
    for path in PACKAGING.glob("*.py"):
        (packaging / path.name).write_text(path.read_text(encoding="utf-8"), encoding="utf-8")
    return src, packaging


def test_the_tree_has_one_validator() -> None:
    assert scan(SRC, PACKAGING) == []


def test_the_builder_reaches_the_statement_only_through_build_document() -> None:
    tree = ast.parse((PACKAGING / BUILDER).read_text(encoding="utf-8"))
    calls = {ast.unparse(node.func) for node in ast.walk(tree) if isinstance(node, ast.Call)}
    assert "vd.build_document" in calls


SEEDS = {
    "epoch check in the signer": (
        "sign_release.py",
        '\ndef _seed(payload):\n    return payload["epoch"] < 2\n',
    ),
    "statement set by the builder": (
        "make_version_document.py",
        '\ndef _seed(doc, statement):\n    doc["key_rotation"] = statement\n',
    ),
    "key_rotation import in the builder": (
        "make_version_document.py",
        "\nfrom decoy.distribution import key_rotation\n",
    ),
    "schema tag in the CLI": ("cli/upgrade.py", '\nTAG = "cli-key-rotation/v1"\n'),
}


@pytest.mark.parametrize("name", SEEDS)
def test_a_seeded_second_validator_is_found(tmp_path: Path, name: str) -> None:
    src, packaging = _tree_copy(tmp_path)
    rel, extra = SEEDS[name]
    target = (
        packaging if rel.endswith(("sign_release.py", "make_version_document.py")) else src
    ) / rel
    target.write_text(target.read_text(encoding="utf-8") + extra, encoding="utf-8")

    assert scan(src, packaging), name


def test_an_unrelated_string_that_contains_the_word_is_not_a_hit(tmp_path: Path) -> None:
    src, packaging = _tree_copy(tmp_path)
    target = packaging / "sign_release.py"
    target.write_text(
        target.read_text(encoding="utf-8") + '\n_NOTE = "the epoch revokes nothing here"\n',
        encoding="utf-8",
    )

    assert scan(src, packaging) == []
