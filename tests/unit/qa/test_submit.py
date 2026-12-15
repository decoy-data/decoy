"""AT-17 and the sandbox side of AT-10: `qa-submit` and the image that carries it.

`qa-submit` has no rules of its own. Every structure check comes from `submission.py`, and every
write goes through `io.publish_private_once`, so these tests pin both seams and then run the client
against a real inbox folder.
"""

from __future__ import annotations

import ast
import importlib.util
import re
import stat
from pathlib import Path

import pytest
from tests.unit.qa._paths import QA_SCRIPTS

SUBMIT = QA_SCRIPTS / "image" / "qa-submit.py"
CONTAINERFILE = QA_SCRIPTS / "image" / "Containerfile"
FINDINGS = QA_SCRIPTS / "findings.py"
ID = "f-tester1-001"
ID2 = "f-tester1-002"
KIB = 1024  # literal on purpose: the boundary tests must not read the descriptor's constants


def _load():
    spec = importlib.util.spec_from_file_location("_qa_submit_client", SUBMIT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _tree(path: Path) -> ast.Module:
    return ast.parse(path.read_text(encoding="utf-8"))


def _env(inbox: Path, *ids: str) -> dict[str, str]:
    return {"QA_INBOX": str(inbox), "QA_FINDING_IDS": ",".join(ids or (ID,))}


@pytest.fixture
def inbox(tmp_path: Path) -> Path:
    folder = tmp_path / "inbox"
    folder.mkdir(mode=0o700)
    return folder


def _file(tmp_path: Path, name: str, size: int = 10) -> Path:
    path = tmp_path / "work" / name
    path.parent.mkdir(exist_ok=True)
    path.write_bytes(b"x" * size)
    return path


# --- AT-17: structure -------------------------------------------------------------------------


def test_qa_submit_and_findings_take_the_descriptor_from_submission() -> None:
    for path in (SUBMIT, FINDINGS):
        text = path.read_text(encoding="utf-8")
        assert "submission" in text, path.name
        assert "check_files" in text or "group_inbox" in text, path.name
    assert "submission.check_files" in SUBMIT.read_text(encoding="utf-8")
    assert "publish_private_once" in SUBMIT.read_text(encoding="utf-8")


def test_qa_submit_holds_no_regex_size_literal_or_writer_of_its_own() -> None:
    tree = _tree(SUBMIT)
    imported = {
        a.name.split(".")[0] for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names
    }
    imported |= {
        n.module.split(".")[0] for n in ast.walk(tree) if isinstance(n, ast.ImportFrom) and n.module
    }
    assert "re" not in imported
    assert "shutil" not in imported and "tempfile" not in imported
    for node in ast.walk(tree):
        if (
            isinstance(node, ast.Constant)
            and isinstance(node.value, int)
            and not isinstance(node.value, bool)
        ):
            assert node.value in {0, 1, 2}, f"size or other literal {node.value}"
        if isinstance(node, ast.Call):
            func = node.func
            name = func.attr if isinstance(func, ast.Attribute) else getattr(func, "id", "")
            assert name not in {
                "write_text",
                "write_bytes",
                "touch",
                "fdopen",
                "mkstemp",
                "copyfile",
                "compile",
            }
            if name == "open":
                modes = [a.value for a in node.args[1:2] if isinstance(a, ast.Constant)]
                modes += [
                    k.value.value
                    for k in node.keywords
                    if k.arg == "mode" and isinstance(k.value, ast.Constant)
                ]
                assert all(not re.search(r"[wax+]", str(m)) for m in modes)
                assert len(node.args) < 2 or modes
    assert "os.open" not in SUBMIT.read_text(encoding="utf-8")


def test_the_containerfile_copies_exactly_io_and_submission() -> None:
    copies = [
        line.split()
        for line in CONTAINERFILE.read_text(encoding="utf-8").splitlines()
        if line.startswith("COPY")
    ]
    sources = {tok for row in copies for tok in row[1:-1] if not tok.startswith("--")}
    assert sources == {
        "scripts/qa/io.py",
        "scripts/qa/submission.py",
        "scripts/qa/image/qa-submit.py",
        "scripts/qa/image/qa-entry.sh",
    }


def test_the_containerfile_pins_the_base_by_digest_and_the_cli_version() -> None:
    text = CONTAINERFILE.read_text(encoding="utf-8")
    assert re.search(r"^FROM ubuntu:22\.04@sha256:[0-9a-f]{64}$", text, re.M)
    assert re.search(r"^ARG \w+_VERSION=\d+\.\d+\.\d+$", text, re.M)
    assert not re.search(r"@latest|:latest", text)
    assert "ENTRYPOINT" in text and "/usr/local/bin/qa-entry" in text


# --- behaviour --------------------------------------------------------------------------------


def test_a_finding_and_its_repro_land_in_the_inbox_as_private_files(
    tmp_path: Path, inbox: Path
) -> None:
    client = _load()
    record = _file(tmp_path, f"{ID}.toml")
    repro = _file(tmp_path, f"{ID}.repro.sh")
    assert client.main([ID, str(record), str(repro)], _env(inbox)) == 0
    assert sorted(p.name for p in inbox.iterdir()) == [f"{ID}.repro.sh", f"{ID}.toml"]
    for item in inbox.iterdir():
        assert stat.S_IMODE(item.stat().st_mode) == 0o600


def test_a_results_sheet_is_one_sheet_file_and_qa_submit_has_no_new_literal_for_it(
    tmp_path: Path, inbox: Path
) -> None:
    client = _load()
    sheet = _file(tmp_path, f"{ID}.results.toml")
    assert client.main([ID, str(sheet)], _env(inbox)) == 0
    assert [p.name for p in inbox.iterdir()] == [f"{ID}.results.toml"]
    assert ".results" not in (QA_SCRIPTS / "image" / "qa-submit.py").read_text()


def test_a_workflow_candidate_is_one_workflow_file(tmp_path: Path, inbox: Path) -> None:
    client = _load()
    workflow = _file(tmp_path, f"{ID}.workflow.yml")
    assert client.main([ID, str(workflow)], _env(inbox)) == 0
    assert [p.name for p in inbox.iterdir()] == [f"{ID}.workflow.yml"]


def test_an_id_that_was_not_issued_is_refused_and_writes_nothing(
    tmp_path: Path, inbox: Path
) -> None:
    client = _load()
    other = _file(tmp_path, f"{ID2}.toml")
    assert client.main([ID2, str(other)], _env(inbox, ID)) == 1
    assert list(inbox.iterdir()) == []


@pytest.mark.parametrize(
    "name",
    [f"{ID}.txt", f"{ID}.toml.bak", "f-tester1-009.toml", f"{ID}.workflow.yml"],
)
def test_a_wrong_layout_name_is_refused(tmp_path: Path, inbox: Path, name: str) -> None:
    client = _load()
    candidate = _file(tmp_path, name)
    extra = [_file(tmp_path, f"{ID}.toml")] if name == f"{ID}.workflow.yml" else []
    assert client.main([ID, str(candidate), *map(str, extra)], _env(inbox)) == 1
    assert list(inbox.iterdir()) == []


def test_a_second_write_of_the_same_name_is_refused(tmp_path: Path, inbox: Path) -> None:
    client = _load()
    record = _file(tmp_path, f"{ID}.toml")
    assert client.main([ID, str(record)], _env(inbox)) == 0
    first = (inbox / f"{ID}.toml").read_bytes()
    record.write_bytes(b"y" * 10)
    assert client.main([ID, str(record)], _env(inbox)) == 1
    assert (inbox / f"{ID}.toml").read_bytes() == first


def test_the_repro_boundary_is_exactly_32_kib(tmp_path: Path, inbox: Path) -> None:
    client = _load()
    record = _file(tmp_path, f"{ID}.toml")
    exact = _file(tmp_path, f"{ID}.repro.sh", 32 * KIB)
    assert client.main([ID, str(record), str(exact)], _env(inbox)) == 0
    assert (inbox / f"{ID}.repro.sh").stat().st_size == 32768


def test_one_byte_over_the_repro_limit_is_refused_and_writes_nothing(
    tmp_path: Path, inbox: Path
) -> None:
    client = _load()
    record = _file(tmp_path, f"{ID}.toml")
    over = _file(tmp_path, f"{ID}.repro.sh", 32 * KIB + 1)
    assert client.main([ID, str(record), str(over)], _env(inbox)) == 1
    assert list(inbox.iterdir()) == []


def test_the_record_boundary_is_exactly_64_kib(tmp_path: Path, inbox: Path) -> None:
    client = _load()
    assert client.main([ID, str(_file(tmp_path, f"{ID}.toml", 64 * KIB))], _env(inbox)) == 0
    other = _file(tmp_path, f"{ID2}.toml", 64 * KIB + 1)
    assert client.main([ID2, str(other)], _env(inbox, ID, ID2)) == 1


def test_the_host_path_has_the_same_32_kib_boundary() -> None:
    from scripts.qa import submission

    ok = {f"{ID}.toml": 1, f"{ID}.repro.sh": 32 * KIB}
    assert set(submission.group_inbox(ok, {ID})) == {ID}
    with pytest.raises(submission.SubmissionError):
        submission.group_inbox({f"{ID}.toml": 1, f"{ID}.repro.sh": 32 * KIB + 1}, {ID})


def test_a_missing_inbox_is_refused_not_created(tmp_path: Path) -> None:
    client = _load()
    record = _file(tmp_path, f"{ID}.toml")
    missing = tmp_path / "nope"
    assert client.main([ID, str(record)], _env(missing)) == 1
    assert not missing.exists()


def test_a_usage_error_exits_2(inbox: Path) -> None:
    client = _load()
    assert client.main([], _env(inbox)) == 2
    assert client.main([ID], _env(inbox)) == 2


def test_the_issued_ids_must_be_set(tmp_path: Path, inbox: Path) -> None:
    client = _load()
    record = _file(tmp_path, f"{ID}.toml")
    assert client.main([ID, str(record)], {"QA_INBOX": str(inbox)}) == 1


def test_the_check_ids_mode_uses_the_descriptor_grammar(capsys: pytest.CaptureFixture[str]) -> None:
    client = _load()
    assert client.main(["--check-ids", ID, ID2], {}) == 0
    assert client.main(["--check-ids", "Bad Id"], {}) == 1
    assert client.main(["--check-ids", "../x"], {}) == 1
    assert capsys.readouterr().out == ""


def test_refusals_print_a_fixed_message_without_the_file_name(
    tmp_path: Path, inbox: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    client = _load()
    secret = _file(tmp_path, f"{ID}.secret-name.toml")
    assert client.main([ID, str(secret)], _env(inbox)) == 1
    err = capsys.readouterr().err
    assert "secret-name" not in err and str(tmp_path) not in err and err.strip()


def test_qa_submit_never_reads_a_needle_file_or_token() -> None:
    text = SUBMIT.read_text(encoding="utf-8").lower()
    for word in ("needle", "refusal", "token"):
        assert word not in text.replace("no needle", "")
