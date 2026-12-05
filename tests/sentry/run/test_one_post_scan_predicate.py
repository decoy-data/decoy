"""G-ONE-POST-SCAN-PREDICATE: whether the post-scan gate applies is the engine's one answer.

The engine owns `post_scan_gate_applies(config)`: a relationship is declared or the integrity
suite is on. The CLI asks it at four sites, and a site that inspects the config itself would
drift from the engine's gate (DELIV row 7, slice CR, plan section 7):

* `_report_missing` in `cli/run/_deliver.py` (a gated run with no report delivers nothing),
* `_refuse_chunked_integrity_requested` and `_note_chunked_key_check_skipped` in
  `cli/run/_execute.py` (the chunked refusal and its relationship-only warning),
* `sink_unused_reason` in `cli/run/_sink_policy.py` (a gated run passes no sink).

This walks `src/decoy/cli/run/` and fails when a site stops calling the predicate, when any
code there reads `relationships` from a config itself, or when `post_scan_integrity_requested`
is named outside the two chunked sites, where it only picks the refusal from the two gate
outcomes.

Named limit of a syntax walk: a key built from parts at run time is invisible.
"""

from __future__ import annotations

import ast
from pathlib import Path

from tests.sentry.io_policy._calls import sites

ROOT = Path(__file__).resolve().parents[3]
RUN = ROOT / "src" / "decoy" / "cli" / "run"
PREDICATE = "post_scan_gate_applies"
REFUSAL_PICK = "post_scan_integrity_requested"
CALLERS = (
    ("_deliver.py", "_report_missing"),
    ("_execute.py", "_refuse_chunked_integrity_requested"),
    ("_execute.py", "_note_chunked_key_check_skipped"),
    ("_sink_policy.py", "sink_unused_reason"),
)
PICKERS = frozenset(CALLERS[1:3])


def _is_named(node: ast.AST, name: str) -> bool:
    return isinstance(node, ast.Constant) and node.value == name


def _reads_relationships(node: ast.AST) -> bool:
    """A `.get("relationships")` call or a `[...]` subscript on the literal key."""
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
        return node.func.attr == "get" and any(_is_named(a, "relationships") for a in node.args)
    return isinstance(node, ast.Subscript) and _is_named(node.slice, "relationships")


def _engine(dotted: str | None, name: str) -> bool:
    """Whether a resolved dotted name is `decoy_engine.config.<name>`, aliases included."""
    return dotted == f"decoy_engine.config.{name}"


def violations(source: str, rel: str) -> list[str]:
    """What `rel` (a file name under `cli/run/`) breaks: a site that does not call the predicate,
    a config read of `relationships`, or the refusal pick outside its two sites."""
    tree = ast.parse(source)
    found: list[str] = []
    seen = sites(tree)
    for path, name in CALLERS:
        called = any(
            isinstance(s.node, ast.Call) and s.scope == name and _engine(s.name, PREDICATE)
            for s in seen
        )
        if path == rel and not called:
            found.append(f"{rel}: {name} does not call {PREDICATE}")
    for node in ast.walk(tree):
        if _reads_relationships(node):
            found.append(f"{rel}:{node.lineno}: reads relationships itself, not via {PREDICATE}")
    for s in seen:
        if _engine(s.name, REFUSAL_PICK) and (rel, s.scope) not in PICKERS:
            found.append(f"{rel}:{s.lineno}: {s.scope} names {REFUSAL_PICK}")
    return sorted(set(found))


def _scan() -> list[str]:
    out: list[str] = []
    for path in sorted(RUN.glob("*.py")):
        out.extend(violations(path.read_text(encoding="utf-8"), path.name))
    return out


def test_every_site_asks_the_one_predicate() -> None:
    assert _scan() == []


def test_the_sentry_sees_every_named_site() -> None:
    for path, name in CALLERS:
        scopes = {s.scope for s in sites(ast.parse((RUN / path).read_text(encoding="utf-8")))}
        assert name in scopes, f"{path} has no {name}"


def test_seeded_local_inspection_in_place_of_the_call_is_caught() -> None:
    source = (
        "def _report_missing(ctx):\n"
        "    if not ctx.config_dict.get('relationships'):\n"
        "        return False\n"
    )
    found = violations(source, "_deliver.py")
    assert any("does not call" in f for f in found)
    assert any("reads relationships itself" in f for f in found)


def test_seeded_subscript_read_is_caught() -> None:
    source = "def f(config):\n    return config['relationships']\n"
    assert violations(source, "_prepare.py") == [
        "_prepare.py:2: reads relationships itself, not via post_scan_gate_applies"
    ]


def test_seeded_old_predicate_at_the_row_7_site_is_caught() -> None:
    source = (
        "def _report_missing(ctx):\n"
        "    from decoy_engine.config import post_scan_integrity_requested\n"
        "    return post_scan_integrity_requested(ctx.config_dict)\n"
    )
    found = violations(source, "_deliver.py")
    assert any("does not call" in f for f in found)
    assert any("names post_scan_integrity_requested" in f for f in found)


def test_seeded_alias_import_of_the_old_predicate_is_caught() -> None:
    source = (
        "def other(c):\n"
        "    from decoy_engine.config import post_scan_integrity_requested as asked\n"
        "    return asked(c)\n"
    )
    assert violations(source, "_flow.py")


def test_an_aliased_import_of_the_predicate_passes() -> None:
    source = (
        "def _report_missing(ctx):\n"
        "    from decoy_engine.config import post_scan_gate_applies as applies\n"
        "    return applies(ctx.config_dict)\n"
    )
    assert violations(source, "_deliver.py") == []


def test_seeded_same_named_function_from_another_module_is_caught() -> None:
    source = (
        "def _report_missing(ctx):\n"
        "    from elsewhere import post_scan_gate_applies\n"
        "    return post_scan_gate_applies(ctx.config_dict)\n"
    )
    assert violations(source, "_deliver.py") == [
        "_deliver.py: _report_missing does not call post_scan_gate_applies"
    ]


def test_seeded_same_name_from_another_engine_module_is_caught() -> None:
    source = (
        "def _report_missing(ctx):\n"
        "    from decoy_engine.other import post_scan_gate_applies\n"
        "    return post_scan_gate_applies(ctx.config_dict)\n"
    )
    assert violations(source, "_deliver.py") == [
        "_deliver.py: _report_missing does not call post_scan_gate_applies"
    ]


def test_the_predicate_call_passes() -> None:
    source = (
        "def _report_missing(ctx):\n"
        "    from decoy_engine.config import post_scan_gate_applies\n"
        "    return post_scan_gate_applies(ctx.config_dict)\n"
    )
    assert violations(source, "_deliver.py") == []


def test_a_chunked_site_may_pick_the_refusal() -> None:
    source = (
        "def _refuse_chunked_integrity_requested(v):\n"
        "    from decoy_engine.config import post_scan_gate_applies, post_scan_integrity_requested\n"
        "    return post_scan_gate_applies(v) and post_scan_integrity_requested(v)\n"
    )
    assert violations(source, "_execute.py") == [
        "_execute.py: _note_chunked_key_check_skipped does not call post_scan_gate_applies"
    ]
