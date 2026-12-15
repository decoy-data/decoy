"""AT-10 (briefs): every brief carries the fields the plan requires, and the finding template
holds the finding record fields (plan 5.6 and 15.2.4)."""

from __future__ import annotations

import re

import pytest
from tests.unit.qa._paths import BRIEFS, REPO

try:
    import tomllib
except ModuleNotFoundError:  # Python 3.10
    import tomli as tomllib

CHARTERS = (
    "p1-solo-developer",
    "p2-data-engineer",
    "p3-ci-engineer",
    "p4-compliance-reviewer",
    "p5-careless-user",
)
OTHER_BRIEFS = ("checklist-pass", "doc-walk", "triager")
ALL_BRIEFS = CHARTERS + OTHER_BRIEFS

ALL_SECTIONS = ("Mission", "Time box", "Sandbox rule", "No-values rule", "Submit rule")
CHARTER_SECTIONS = ("Persona", "Corpus items", "Node", "Debrief questions")

KIND_NAMES = ("bug", "usability", "docs", "performance")
STEP_LIST = re.compile(r"^\s*(?:\d+[.)]|[a-z][.)]|step \d+)\s", re.IGNORECASE | re.MULTILINE)
ORDER_WORDS = re.compile(
    r"\b(?:first|then|next|finally|afterwards|after that|end with|begin with|start with)\b",
    re.IGNORECASE,
)


def _text(name: str) -> str:
    return (BRIEFS / f"{name}.md").read_text(encoding="utf-8")


def _sections(text: str) -> dict[str, str]:
    parts = re.split(r"^## (.+)$", text, flags=re.MULTILINE)
    return {parts[i].strip(): parts[i + 1].strip() for i in range(1, len(parts) - 1, 2)}


def test_the_brief_set_is_exactly_the_eight_the_plan_names() -> None:
    names = {p.stem for p in BRIEFS.glob("*.md")}
    assert names == set(ALL_BRIEFS)


@pytest.mark.parametrize("name", ALL_BRIEFS)
def test_every_brief_has_the_shared_sections_filled(name: str) -> None:
    sections = _sections(_text(name))
    for key in ALL_SECTIONS:
        assert sections.get(key), f"{name}: section '{key}' is missing or empty"


@pytest.mark.parametrize("name", CHARTERS)
def test_every_charter_has_the_charter_sections_filled(name: str) -> None:
    sections = _sections(_text(name))
    for key in CHARTER_SECTIONS:
        assert sections.get(key), f"{name}: section '{key}' is missing or empty"


@pytest.mark.parametrize("name", CHARTERS)
def test_a_charter_time_box_is_two_hours_and_names_the_node(name: str) -> None:
    sections = _sections(_text(name))
    assert "2 hours" in sections["Time box"]
    assert sections["Node"].strip()


@pytest.mark.parametrize("name", ALL_BRIEFS)
def test_the_rule_sections_name_their_mechanism(name: str) -> None:
    sections = _sections(_text(name))
    assert "docs" in sections["Sandbox rule"].lower()
    assert "never" in sections["No-values rule"].lower()
    submit = sections["Submit rule"]
    assert "findings.py" in submit or "qa-submit" in submit
    if name == "triager":
        assert "findings.py publish" in submit and "findings.py write" not in submit
    else:
        assert "`qa-submit`" in submit and "findings.py write" not in submit
        assert all(f"`{kind}`" in submit for kind in KIND_NAMES)
        assert "QA_FINDING_IDS" in submit and "QA_INBOX" in submit


@pytest.mark.parametrize("name", CHARTERS)
def test_no_l3_charter_has_a_numbered_or_ordered_step_list(name: str) -> None:
    """AT-10: a charter gives a persona, a mission, data and time, never steps or an order."""
    text = _text(name)
    assert STEP_LIST.search(text) is None
    mission = _sections(text)["Mission"]
    assert ORDER_WORDS.search(mission) is None
    assert "Pipeline source" in mission


def test_the_step_list_checks_can_go_red() -> None:
    assert STEP_LIST.search("Mission\n1. Install it\n2. Run it")
    assert STEP_LIST.search("do a)  thing") is None and STEP_LIST.search("a) one\nb) two")
    assert ORDER_WORDS.search("Install it. Then run it.") and ORDER_WORDS.search("End with x")


def test_p1_installs_offline_and_p3_submits_a_workflow_candidate() -> None:
    p1 = _sections(_text("p1-solo-developer"))["Mission"]
    assert "/qa/dist" in p1 and "offline" in p1
    p3 = _text("p3-ci-engineer")
    assert "workflow candidate" in p3 and ".workflow.yml" in p3


@pytest.mark.parametrize("name", ALL_BRIEFS)
def test_briefs_have_no_em_dash_and_no_marker_text(name: str) -> None:
    text = _text(name)
    assert "\u2014" not in text
    assert "qamark" not in text.lower()


def test_the_finding_template_is_version_one() -> None:
    """The per-kind field lists are checked against the registry in `test_kinds.py` (AT-16)."""
    record = tomllib.loads((REPO / "docs" / "qa" / "finding-template.toml").read_text("utf-8"))
    assert record["schema_version"] == 1
    assert set(record) - {"schema_version"} == set(KIND_NAMES)


def test_the_finding_template_holds_no_marker_text_or_secret_shape() -> None:
    text = (REPO / "docs" / "qa" / "finding-template.toml").read_text(encoding="utf-8")
    assert "qamark" not in text.lower()
    assert "\u2014" not in text


@pytest.mark.parametrize("name", [n for n in ALL_BRIEFS if n != "triager"])
def test_the_sandbox_rule_names_the_guest_bundle_and_docs_mounts(name: str) -> None:
    rule = _sections(_text(name))["Sandbox rule"]
    assert "`/opt/qa/bundle`" in rule and "`/opt/qa/docs`" in rule
    assert "home" not in rule


@pytest.mark.parametrize("name", ALL_BRIEFS)
def test_a_brief_ends_with_one_newline(name: str) -> None:
    text = _text(name)
    assert text.endswith("\n") and not text.endswith("\n\n")
