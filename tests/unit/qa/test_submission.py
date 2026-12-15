"""AT-17 (host half): one descriptor of the id grammar, types, suffixes and limits.

Boundary cases use literal sizes, not the descriptor's constants, so a changed limit fails here.
"""

from __future__ import annotations

import ast

import pytest
from scripts.qa import findings, submission
from tests.unit.qa._paths import QA_SCRIPTS

ID = "t1-0123456789ab"
FINDING = {f"{ID}.toml": 100, f"{ID}.repro.sh": 100}


def test_the_types_and_their_files_are_the_ones_the_plan_names() -> None:
    assert set(submission.TYPES) == {"finding", "workflow-candidate", "check-results"}
    sheet = submission.TYPES["check-results"]
    assert (sheet.required, dict(sheet.limits)) == (".results.toml", {".results.toml": 65536})
    finding = submission.TYPES["finding"]
    assert (finding.required, dict(finding.limits)) == (
        ".toml",
        {".toml": 65536, ".repro.sh": 32768},
    )
    workflow = submission.TYPES["workflow-candidate"]
    assert (workflow.required, dict(workflow.limits)) == (".workflow.yml", {".workflow.yml": 32768})


def test_a_finding_is_a_record_with_or_without_a_repro() -> None:
    assert submission.check_files(ID, {f"{ID}.toml": 1}).name == "finding"
    assert submission.check_files(ID, FINDING).name == "finding"


def test_a_workflow_candidate_is_one_workflow_file_and_nothing_else() -> None:
    assert submission.check_files(ID, {f"{ID}.workflow.yml": 1}).name == "workflow-candidate"
    for extra in (".toml", ".repro.sh"):
        with pytest.raises(submission.SubmissionError):
            submission.check_files(ID, {f"{ID}.workflow.yml": 1, f"{ID}{extra}": 1})


def test_a_results_sheet_is_one_sheet_file_and_nothing_else() -> None:
    assert submission.check_files(ID, {f"{ID}.results.toml": 1}).name == "check-results"
    for extra in (".toml", ".repro.sh", ".workflow.yml"):  # an id carries one submission only
        with pytest.raises(submission.SubmissionError):
            submission.check_files(ID, {f"{ID}.results.toml": 1, f"{ID}{extra}": 1})


@pytest.mark.parametrize(
    ("files", "name", "limit"),
    [
        ({f"{ID}.toml": 1}, f"{ID}.repro.sh", 32768),
        ({}, f"{ID}.workflow.yml", 32768),
        ({}, f"{ID}.toml", 65536),
    ],
)
def test_a_file_of_exactly_the_limit_is_accepted_and_one_byte_more_is_refused(
    files: dict[str, int], name: str, limit: int
) -> None:
    submission.check_files(ID, {**files, name: limit})
    with pytest.raises(submission.SubmissionError, match="size limit"):
        submission.check_files(ID, {**files, name: limit + 1})


@pytest.mark.parametrize(
    "files",
    [
        {f"{ID}.repro.sh": 1},  # no record
        {f"{ID}.toml": 1, f"{ID}.notes.txt": 1},  # a suffix no type allows
        {f"{ID}.toml": 1, f"{ID}.triage.toml": 1},  # a verdict is not a submission
        {f"{ID}.toml": 1, "t1-other0000000.repro.sh": 1},  # another id
        {f"{ID}.toml": 1, f"{ID}.REPRO.SH": 1},  # case
        {f"{ID}.toml": -1},
        {f"{ID}.toml": True},
        {},
    ],
)
def test_a_group_that_is_not_one_complete_submission_is_refused(files: dict[str, int]) -> None:
    with pytest.raises(submission.SubmissionError) as err:
        submission.check_files(ID, files)
    assert err.value.__cause__ is None


def test_refusals_never_name_a_file() -> None:
    with pytest.raises(submission.SubmissionError) as err:
        submission.check_files(ID, {f"{ID}.toml": 1, f"{ID}.secret-name.txt": 1})
    assert "secret-name" not in str(err.value) and ID not in str(err.value)


@pytest.mark.parametrize(
    "ident", ["", "ab", "-abc", "Abc-123", "a" * 65, "a.b-c", "t1/../x", "t1-001 "]
)
def test_the_id_grammar_refuses_what_it_does_not_fit(ident: str) -> None:
    assert submission.ID.fullmatch(ident) is None
    with pytest.raises(submission.SubmissionError):
        submission.check_files(ident, {f"{ident}.toml": 1})


def test_the_id_grammar_accepts_three_to_sixty_four_characters() -> None:
    assert submission.ID.fullmatch("a" * 3) and submission.ID.fullmatch("a" * 64)
    assert submission.split_name(f"{ID}.repro.sh") == (ID, ".repro.sh")
    assert submission.split_name("noextension") is None
    assert submission.split_name(".toml") is None


def test_an_inbox_is_grouped_by_issued_id() -> None:
    other = "t1-aaaaaaaaaaaa"
    inbox = {**FINDING, f"{other}.workflow.yml": 5}
    got = submission.group_inbox(inbox, {ID, other})
    assert {i: t.name for i, t in got.items()} == {ID: "finding", other: "workflow-candidate"}


@pytest.mark.parametrize(
    "inbox",
    [
        {"t1-bbbbbbbbbbbb.toml": 1},  # an id nobody issued
        {"notes.txt": 1},  # outside the grammar
        {f"{ID}.toml": 1, f"{ID}.workflow.yml": 1},  # a workflow id that also carries a record
    ],
)
def test_an_inbox_with_a_stray_or_mixed_group_is_refused(inbox: dict[str, int]) -> None:
    with pytest.raises(submission.SubmissionError):
        submission.group_inbox(inbox, {ID})


def test_the_host_reads_the_grammar_limits_and_suffixes_from_the_descriptor() -> None:
    assert findings.ID is submission.ID
    assert findings.ID_PATTERN == submission.ID_PATTERN
    assert findings.submission is submission


def _imports(path: str) -> set[str]:
    tree = ast.parse((QA_SCRIPTS / path).read_text(encoding="utf-8"))
    names: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names |= {a.name.split(".")[0] for a in node.names}
        elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
            names.add(node.module.split(".")[0])
    return names


def test_submission_and_io_import_only_the_standard_library() -> None:
    """The image holds a copy of these two files and nothing else (AT-17)."""
    import sys

    stdlib = set(sys.stdlib_module_names) | {"__future__"}
    for path in ("submission.py", "io.py"):
        extra = _imports(path) - stdlib
        assert extra == set(), f"{path} imports {sorted(extra)}"
