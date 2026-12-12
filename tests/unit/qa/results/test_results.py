"""AT-21: the results sheet. One check function, closed keys and states, no free text.

`results.check_sheet` is the only sheet check; these cases drive it with a hand-built `Scope` and,
for the stored sheet, through the real `results.write`.
"""

from __future__ import annotations

import ast
import inspect
from pathlib import Path

import pytest
from scripts.qa import checklist, results, submission
from scripts.qa.textio import Refused
from tests.unit.qa._paths import QA_SCRIPTS, REPO
from tests.unit.qa.results._world import NEEDLE, TOKEN, toml_text

try:
    import tomllib
except ModuleNotFoundError:  # Python 3.10
    import tomli as tomllib

OWN = "l1-lib-0000000000ff"
LINK = "l1-lib-000000000001"
NEEDLES = (NEEDLE.encode(), TOKEN.encode())
SCOPE = results.Scope(
    OWN, "l1-lib", "L1", "library", "LIB", frozenset(checklist.checks_of("LIB")), frozenset({LINK})
)
LIMIT = 64 * 1024


def check(blob: bytes, scope: results.Scope = SCOPE, **kw: bool) -> dict[str, tuple[str, str]]:
    return results.check_sheet(blob, scope, NEEDLES, **kw)


def test_a_good_sheet_reads_back_as_key_state_and_link() -> None:
    blob = toml_text({"LIB-01": "pass", "LIB-02": ("fail", LINK), "LIB-04": "blocked"})
    assert check(blob) == {
        "LIB-01": ("pass", ""),
        "LIB-02": ("fail", LINK),
        "LIB-04": ("blocked", ""),
    }


def _entry(body: str) -> bytes:
    return f'schema_version = 1\n[results]\n"LIB-01" = {{ {body} }}\n'.encode()


REFUSED = {
    "a check id of another checklist group": toml_text({"SCAN-01": "pass"}),
    "an unknown check id": toml_text({"LIB-99": "pass"}),
    "a docs path for an L1 tester": toml_text({"docs/cli-reference.md": "pass"}),
    "an unknown state": _entry('state = "ok"'),
    "a state of the wrong type": _entry("state = 1"),
    "an unknown member of an entry": _entry('state = "pass", note = "x"'),
    "a missing state": _entry(f'finding_id = "{LINK}"'),
    "an unknown top-level member": toml_text({"LIB-01": "pass"}, extra="x"),
    "a stamp the tester sent": toml_text({"LIB-01": "pass"}, tester="l1-lib"),
    "a next-major version": toml_text({"LIB-01": "pass"}, schema_version=2),
    "a missing version": b'[results]\n"LIB-01" = { state = "pass" }\n',
    "a version that is a string": toml_text({"LIB-01": "pass"}, schema_version='"1"'),
    "an unlinked fail": toml_text({"LIB-01": "fail"}),
    "a link on a pass": toml_text({"LIB-01": ("pass", LINK)}),
    "a link on a blocked check": toml_text({"LIB-01": ("blocked", LINK)}),
    "an unissued or unused id": toml_text({"LIB-01": ("fail", "l1-lib-000000000002")}),
    "the sheet's own id": toml_text({"LIB-01": ("fail", OWN)}),
    "a needle in a comment": toml_text({"LIB-01": "pass"}) + f"# {NEEDLE}\n".encode(),
    "the token in a comment": toml_text({"LIB-01": "pass"}) + f"# {TOKEN}\n".encode(),
    "text that is not TOML": b"results = [",
    "bytes that are not UTF-8": b"\xff\xfe\x00",
}


@pytest.mark.parametrize("why", sorted(REFUSED))
def test_a_sheet_that_breaks_a_rule_is_refused_with_a_clean_error(why: str) -> None:
    with pytest.raises(Refused) as caught:
        check(REFUSED[why])
    assert caught.value.__cause__ is None and caught.value.__context__ is None
    assert NEEDLE not in str(caught.value) and TOKEN not in str(caught.value)


def test_the_closed_set_check_of_keys_is_what_refuses_a_foreign_check() -> None:
    """A key outside the assignment is the one thing standing between a tester and a wrong group."""
    assert check(toml_text({"LIB-01": "pass"}))
    with pytest.raises(Refused, match="not assigned"):
        check(toml_text({"SCAN-01": "pass"}))


def test_l2_keys_are_the_assigned_pages_and_l4_keys_are_the_run_list_cells() -> None:
    page = "docs/cli-reference.md"
    l2 = results.Scope(OWN, "l2-docs", "L2", "run", "", frozenset({page}), frozenset())
    assert check(toml_text({page: "pass"}), l2)
    other = results.Scope(OWN, "l2-b", "L2", "run", "", frozenset({"docs/install.md"}), frozenset())
    with pytest.raises(Refused):
        check(toml_text({page: "pass"}), other)  # a page only another tester was given
    l4 = results.Scope(OWN, "l4", "L4", "mask", "", frozenset({"mask-007"}), frozenset())
    assert check(toml_text({"mask-007": "pass"}), l4)
    with pytest.raises(Refused):
        check(toml_text({"mask-008": "pass"}), l4)


def _padded(size: int) -> bytes:
    base = toml_text({"LIB-01": "pass"})
    return base + b"#" * (size - len(base) - 1) + b"\n"


def test_a_sheet_of_exactly_64_kib_is_accepted_and_one_byte_more_is_refused() -> None:
    assert check(_padded(LIMIT)) and len(_padded(LIMIT)) == LIMIT
    with pytest.raises(Refused, match="size limit"):
        check(_padded(LIMIT + 1))
    # the sandbox path: the submission descriptor holds the same limit
    ident = "l1-lib-000000000003"
    name = f"{ident}.results.toml"
    assert submission.check_files(ident, {name: LIMIT}).name == "check-results"
    with pytest.raises(submission.SubmissionError, match="size limit"):
        submission.check_files(ident, {name: LIMIT + 1})


def test_a_stored_sheet_is_rendered_fresh_from_checked_fields(tmp_path: Path) -> None:
    blob = toml_text({"LIB-02": ("fail", LINK), "LIB-01": "pass"}) + b"# a note nobody checked\n"
    path = results.write(tmp_path, "pass-1", blob, SCOPE, NEEDLES)
    assert path == tmp_path / "pass-1" / "results" / f"{OWN}.results.toml"
    stored = path.read_bytes()
    assert b"nobody" not in stored and (path.stat().st_mode & 0o777) == 0o600
    assert tomllib.loads(stored.decode())["tester"] == "l1-lib"
    assert results.read_stored(stored, SCOPE, NEEDLES) == check(blob)
    with pytest.raises(FileExistsError):
        results.write(tmp_path, "pass-1", blob, SCOPE, NEEDLES)  # one issued id, one sheet


def test_a_stored_sheet_must_carry_the_stamps_of_its_session() -> None:
    stored = results.render({"LIB-01": ("pass", "")}, SCOPE)
    assert results.read_stored(stored, SCOPE, NEEDLES)
    swapped = stored.replace(b'"l1-lib"', b'"l1-other"')
    with pytest.raises(Refused, match="stamps"):
        results.read_stored(swapped, SCOPE, NEEDLES)
    with pytest.raises(Refused):
        results.read_stored(toml_text({"LIB-01": "pass"}), SCOPE, NEEDLES)  # no stamps at all


def test_the_sheet_check_has_no_refusal_set_so_a_corpus_scalar_never_refuses_it() -> None:
    """`schema_version = 1` and a state are whole tokens a corpus scalar `1` could match. The
    check never takes a refusal set, so there is nothing to match them against."""
    assert "refusal" not in inspect.signature(results.check_sheet).parameters
    assert check(toml_text({"LIB-01": "pass"}))  # schema_version = 1


def test_results_py_imports_neither_findings_nor_the_sandbox() -> None:
    tree = ast.parse((QA_SCRIPTS / "results.py").read_text())
    names = {
        a.name
        for n in ast.walk(tree)
        if isinstance(n, ast.Import | ast.ImportFrom)
        for a in (n.names if isinstance(n, ast.Import) else [*n.names])
    } | {n.module or "" for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)}
    assert "findings" not in names and not any("sandbox" in n for n in names)
    assert "scripts.qa.findings" not in names


# The template ---------------------------------------------------------------------------------

TEMPLATE = tomllib.loads((REPO / "docs" / "qa" / "results-template.toml").read_text())


def test_the_template_lists_exactly_the_states_in_results_py() -> None:
    assert tuple(TEMPLATE["states"]) == results.STATES


def test_the_template_examples_load_through_the_candidate_and_the_stored_reader() -> None:
    pages = frozenset(TEMPLATE["candidate"]["results"])
    link = "l2-docs-000000000002"
    scope = results.Scope(
        "l2-docs-000000000001", "l2-docs", "L2", "run", "", pages, frozenset({link})
    )
    candidate = TEMPLATE["candidate"]
    lines = [f"schema_version = {candidate['schema_version']}", "[results]"]
    for key, entry in candidate["results"].items():
        lines.append(f"{key!r} = {{ " + ", ".join(f'{k} = "{v}"' for k, v in entry.items()) + " }")
    sent = "\n".join(lines).replace("'", '"') + "\n"
    assert results.check_sheet(sent.encode(), scope, NEEDLES)["docs/cli-reference.md"] == (
        "fail",
        link,
    )
    stored = TEMPLATE["stored"]
    assert {k: stored[k] for k in ("tester", "layer", "group")} == {
        "tester": scope.tester, "layer": scope.layer, "group": scope.group,
    }  # fmt: skip
    rendered = results.render(results.check_sheet(sent.encode(), scope, NEEDLES), scope)
    assert tomllib.loads(rendered.decode()) == stored
