"""The packaging README names only `_rel_inputs` functions that exist.

The build pipeline section lists the release functions in order. A rename or removal in
`scripts/release/_rel_inputs.py` that leaves the README behind fails here.
"""

from __future__ import annotations

import ast
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
README = ROOT / "packaging_tools" / "README.md"
MODULE = ROOT / "scripts" / "release" / "_rel_inputs.py"
_NAMED = re.compile(r"`_rel_inputs\.([A-Za-z_][A-Za-z0-9_]*)`")
PIPELINE = (
    "download_closure",
    "fetch_native_wheel",
    "fetch_ner_model",
    "fetch_engine_source",
    "build_wheels",
    "stage",
)


def _functions() -> set[str]:
    tree = ast.parse(MODULE.read_text(encoding="utf-8"))
    return {n.name for n in tree.body if isinstance(n, ast.FunctionDef)}


def test_every_named_rel_inputs_function_exists() -> None:
    named = _NAMED.findall(README.read_text(encoding="utf-8"))
    assert named
    assert sorted(set(named) - _functions()) == []


def test_the_pipeline_list_names_the_six_functions_in_order() -> None:
    text = README.read_text(encoding="utf-8")
    section = text[text.index("The functions run in this order") :]
    assert _NAMED.findall(section)[: len(PIPELINE)] == list(PIPELINE)


def test_the_readme_states_the_one_signing_path_and_what_the_licence_check_is() -> None:
    text = README.read_text(encoding="utf-8")
    section = text[text.index("## Build pipeline") : text.index("## Acceptance smoke")]
    flat = " ".join(section.split())
    assert "```" not in section  # no command block to copy
    assert "review record with drift checks, not a detector" in flat
    assert "has no `--sign` flag" in flat
    assert "`_rel_inputs.stage`, then `finish_bundle`" in flat
    assert "The approval rule" in flat
    assert "LICENCE_REVIEW.json" in flat
    assert "`make_version_document.release_document_bytes()`" in flat
    # `stage` is what adds the SBOM, and the README must say the same about the code.
    assert "add_sbom" in MODULE.read_text(encoding="utf-8").split("def stage(")[1]
