"""The shared docstring helper tells a docstring from executable code."""

from __future__ import annotations

import ast

from tests.sentry._docstrings import docstring_ids


def _constants(source: str) -> dict[str, tuple[ast.Constant, set[int]]]:
    tree = ast.parse(source)
    ids = docstring_ids(tree)
    return {
        n.value: (n, ids) for n in ast.walk(tree) if isinstance(n, ast.Constant) and n.value != 0
    }


def test_module_class_and_function_docstrings_are_found() -> None:
    source = (
        '"""mod doc"""\n'
        'class C:\n    """class doc"""\n'
        'def f():\n    """fn doc"""\n'
        'async def g():\n    """async doc"""\n'
    )
    found = _constants(source)
    for text in ("mod doc", "class doc", "fn doc", "async doc"):
        node, ids = found[text]
        assert id(node) in ids, text


def test_executable_strings_are_not_docstrings() -> None:
    source = 'def f():\n    """doc"""\n    x = "code"\n    return "code2"\n'
    found = _constants(source)
    assert id(found["doc"][0]) in found["doc"][1]
    for text in ("code", "code2"):
        node, ids = found[text]
        assert id(node) not in ids, text


def test_a_string_statement_after_the_first_is_code() -> None:
    found = _constants('def f():\n    pass\n    "not a docstring"\n')
    node, ids = found["not a docstring"]
    assert id(node) not in ids
