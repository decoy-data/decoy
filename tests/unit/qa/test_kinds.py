"""AT-16: the kind and event registries are the one source of every kind rule.

The registry lives in `scripts/qa/findings.py`. The template, the triage destinations and the
AT-7 kind cases all derive from it, and no other QA module holds a kind name or a field list.
"""

from __future__ import annotations

import ast
from pathlib import Path

import pytest
from scripts.qa import findings
from tests.unit.qa._paths import QA_SCRIPTS, REPO

try:
    import tomllib
except ModuleNotFoundError:  # Python 3.10
    import tomli as tomllib

TEMPLATE = REPO / "docs" / "qa" / "finding-template.toml"
METRICS = {"wall_seconds", "peak_rss_mib", "felt_slow"}
COMMON = {
    "id", "kind", "layer", "persona", "group", "platform", "cli_version", "engine_version",
    "bundle_digest", "command",
}  # fmt: skip

# The plan's 5.6 table, written out so a change to the registry has to change this too.
TABLE = {
    "bug": {
        "required": {"corpus_item", "config", "expected", "actual", "exit", "signature"},
        "optional": {"coordinate", "route", "tier"},
        "forbidden": METRICS,
        "repro": "required",
    },
    "usability": {
        "required": {"actual", "expected"},
        "optional": {"corpus_item", "config", "exit", "route", "tier"},
        "forbidden": {"signature"} | METRICS,
        "repro": "none",
    },
    "docs": {
        "required": {"doc", "actual"},
        "optional": {"corpus_item", "config"},
        "forbidden": {"signature", "exit"} | METRICS,
        "repro": "none",
    },
    "performance": {
        "required": {"route", "tier", "wall_seconds", "peak_rss_mib", "felt_slow"},
        "optional": {"corpus_item", "config", "actual"},
        "forbidden": {"signature", "expected"},
        "repro": "none",
    },
}


def test_the_registry_holds_exactly_the_four_kinds() -> None:
    assert set(findings.KINDS) == set(TABLE)
    assert all(spec.name == name for name, spec in findings.KINDS.items())


@pytest.mark.parametrize("kind", sorted(TABLE))
def test_each_kind_matches_the_plan_table(kind: str) -> None:
    spec, want = findings.KINDS[kind], TABLE[kind]
    assert set(spec.required) == want["required"]
    assert set(spec.optional) == want["optional"]
    assert set(spec.forbidden) == want["forbidden"]
    assert spec.repro == want["repro"]


@pytest.mark.parametrize("kind", sorted(TABLE))
def test_a_kinds_field_sets_do_not_overlap_and_are_known_fields(kind: str) -> None:
    spec = findings.KINDS[kind]
    assert COMMON.isdisjoint(findings.COMMON_OPTIONAL)
    sets = (set(spec.required), set(spec.optional), set(spec.forbidden))
    assert sum(len(x) for x in sets) == len(set().union(*sets))
    assert set().union(*sets) <= set(findings.FIELDS)
    assert COMMON <= set(findings.FIELDS) and not COMMON & set().union(*sets)


def test_the_metric_fields_have_a_type_and_a_range_in_one_place() -> None:
    assert {n: findings.FIELDS[n] for n in METRICS} == {
        "wall_seconds": float,
        "peak_rss_mib": int,
        "felt_slow": bool,
    }
    assert findings.RANGES["wall_seconds"] == (0, 86400, True)
    assert findings.RANGES["peak_rss_mib"] == (1, 1048576, False)
    assert findings.RANGES["exit"] == (0, 255, False)


def test_every_kind_has_a_triage_destination_from_one_vocabulary() -> None:
    destinations = {k: spec.triage for k, spec in findings.KINDS.items()}
    assert destinations == {
        "bug": "group-row",
        "usability": "group-row",
        "docs": "docs-row",
        "performance": "timing-table",
    }
    assert set(destinations.values()) == findings.TRIAGE_DESTINATIONS


# Template guard ---------------------------------------------------------------------------------
def _template() -> dict[str, dict[str, object]]:
    doc = tomllib.loads(TEMPLATE.read_text(encoding="utf-8"))
    assert doc.pop("schema_version") == 1
    return doc  # type: ignore[return-value]


def test_the_template_lists_exactly_the_kinds_and_their_fields() -> None:
    template = _template()
    assert set(template) == set(findings.KINDS)
    for kind, spec in findings.KINDS.items():
        fields = set(template[kind])
        # `checklist_group` is stamped for layer L1 only; the template examples are layer L3.
        extras = set(findings.COMMON_OPTIONAL) - {"checklist_group"}
        assert template[kind]["layer"] == "L3" and "checklist_group" in findings.COMMON_OPTIONAL
        assert fields == COMMON | set(spec.required) | set(spec.optional) | extras, kind
        assert not fields & set(spec.forbidden), kind
        assert template[kind]["kind"] == kind


@pytest.mark.parametrize("kind", sorted(TABLE))
def test_each_template_example_is_a_valid_record(kind: str) -> None:
    example = _template()[kind]
    text = findings._render(example).decode()
    assert findings.read_record(text)["kind"] == kind
    tester = str(example["id"]).split("-")[0]
    findings._check_record(example, tester)


def test_the_template_names_the_submit_tool_and_holds_no_secret_shape() -> None:
    text = TEMPLATE.read_text(encoding="utf-8")
    assert "qa-submit" in text and "findings.py write" not in text
    assert "qamark" not in text.lower() and "\u2014" not in text


# No second copy of the registry --------------------------------------------------------------------
def _other_modules() -> list[Path]:
    return [p for p in sorted(QA_SCRIPTS.rglob("*.py")) if p.name != "findings.py"]


# `docs` is also an ordinary word (a path part, a dict key), so it counts only beside another kind
# name or when compared with a `kind` value. The other three names count anywhere.
DISTINCT = {"bug", "usability", "performance"}


def _copies_of_the_registry(
    tree: ast.AST, names: set[str], fields: set[str]
) -> list[tuple[int, str]]:
    found = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Constant) and node.value in DISTINCT:
            found.append((node.lineno, "kind name"))
        if isinstance(node, ast.Tuple | ast.List | ast.Set):
            strs = {e.value for e in node.elts if isinstance(e, ast.Constant)}
            if len(strs & names) >= 2:
                found.append((node.lineno, "kind list"))
            if len(strs & fields) >= 3:
                found.append((node.lineno, "field list"))
        if isinstance(node, ast.Compare) and any(
            isinstance(c, ast.Constant) and c.value == "docs"
            for c in [node.left, *node.comparators]
        ):
            found.append((node.lineno, "kind compare"))
    return found


def test_no_other_module_holds_a_kind_name_or_a_field_list() -> None:
    names = set(findings.KINDS)
    fields = set(findings.FIELDS) - {"id", "kind", "exit", "doc"}
    offenders = []
    for path in _other_modules():
        tree = ast.parse(path.read_text(encoding="utf-8"))
        offenders += [
            (path.name, line, what) for line, what in _copies_of_the_registry(tree, names, fields)
        ]
    assert offenders == []


def test_the_scan_sees_a_copy_in_a_synthetic_module() -> None:
    """The guard above can go red: the same scan finds a planted kind name and field list."""
    names, fields = set(findings.KINDS), set(findings.FIELDS)
    planted = {
        "kind name": 'x = "bug"',
        "kind list": 'KINDS = ("docs", "usability")',
        "field list": 'FIELDS = ["layer", "persona", "group"]',
        "kind compare": 'ok = kind == "docs"',
    }
    for what, source in planted.items():
        assert [w for _, w in _copies_of_the_registry(ast.parse(source), names, fields)][:1] == [
            what
        ]
    assert _copies_of_the_registry(ast.parse('p = root / "docs" / "qa"'), names, fields) == []


# Events ---------------------------------------------------------------------------------------
def test_the_event_registry_names_the_emitted_events_and_the_read_only_ones() -> None:
    assert set(findings.EVENTS) == {"stall", "paused", "failed", "candidate-refused", "publish-hit"}
    assert findings.READ_ONLY_EVENTS == {"export-failed", "recovery-blocked"}
    assert not set(findings.EVENTS) & set(findings.KINDS | dict.fromkeys(findings.READ_ONLY_EVENTS))


def test_an_event_has_no_kind_and_no_narrative_field() -> None:
    assert set(findings.EVENT_FIELDS) == {"event", "tester", "step", "count"}
    assert findings.EVENT_FIELDS["count"] is int
    assert all(t in (str, int) for t in findings.EVENT_FIELDS.values())
