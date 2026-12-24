"""The public docs scanner: rule matching, the baseline ratchet, archive members and the modes.

This file holds marker text on purpose (it is exempt in `ci/hygiene.toml`), so the cases read as
written. The sentry that walks the real tree is `tests/sentry/release/test_hygiene.py`.
"""

from __future__ import annotations

import hashlib
import importlib.util
import io
import json
import os
import shutil
import subprocess
import sys
import tarfile
import tomllib
import zipfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
SCRIPT = ROOT / "scripts" / "release" / "hygiene_check.py"
_spec = importlib.util.spec_from_file_location("hygiene_check_under_test", SCRIPT)
assert _spec is not None and _spec.loader is not None
hc = importlib.util.module_from_spec(_spec)
sys.modules[_spec.name] = hc
_spec.loader.exec_module(hc)

RULES = hc.load_rules(ROOT / "ci" / "hygiene.toml")


def scan(files: dict[str, str]):
    return hc.scan(sorted(files), files.get, RULES)


def hits(files: dict[str, str]) -> set[tuple[str, str]]:
    return {(f.path, f.marker) for f in scan(files)}


@pytest.mark.parametrize(
    "files",
    [
        {"docs/a.md": "an aggregate of rows"},
        {"tests/fixtures/people.csv": "name\nConnor Dennis\n"},
        {"docs/a.md": "born mode with the owner bits forced"},
        {"src/x.py": "round 3 of the cipher, round = 2"},
        {"docs/a.md": "(decided 2026-12-10) a plain decision"},
        {"docs/a.md": "the route owner calls it, and the owner calls `close()`"},
    ],
)
def test_known_false_hits_stay_green(files):
    assert scan(files) == []


@pytest.mark.parametrize(
    ("text", "marker"),
    [
        ("Codex reviewed it", "agent-name"),
        ("see CLAUDE.md", "agent-name"),
        ("Codex R2 GO", "agent-name"),
        ("R2 NO-GO", "verdict"),
        ("a plan gate result", "gate-round"),
        ("review round 2", "gate-round"),
        ("a slice runner", "agent-role"),
        ("(owner 2026-12-10)", "owner-tag"),
        ("Owner: me", "owner-tag"),
        ("the owner decision is open", "owner-addressed"),
        ("the owner call is open", "owner-addressed"),
        ("ask for the owner", "owner-addressed"),
        ("Cam said so", "owner-name"),
        ("/home/cam/x", "owner-name"),
    ],
)
def test_each_marker_fires(text, marker):
    assert ("docs/a.md", marker) in hits({"docs/a.md": text})


def test_golden_python_and_jsonl_record_report_agent_name():
    got = hits(
        {
            "tests/integration/golden/example.py": "# Codex wrote this\n",
            "docs/records/example.jsonl": '{"note": "Codex"}\n',
        }
    )
    assert got == {
        ("tests/integration/golden/example.py", "agent-name"),
        ("docs/records/example.jsonl", "agent-name"),
    }


@pytest.mark.parametrize(
    "path",
    [
        "CLAUDE.md",
        "sub/AGENTS.md",
        ".claude/x",
        "a/.codex/y",
        "docs/handoffs/x.md",
        "docs/plans/codex-phase2-plangate.md",
        "docs/x-brief.md",
        "deep/dir/y-prompt.md",
        ".aider.conf.yml",
        ".github/copilot-instructions.md",
        ".mcp.json",
    ],
)
def test_deny_paths(path):
    assert hc.denied_by(path, RULES.deny)


@pytest.mark.parametrize(
    "path",
    ["README.md", "docs/handoffs.md", "src/docs/handoffs/x.md", "docs/briefing.md", "my.claude"],
)
def test_other_paths_are_not_denied(path):
    assert not hc.denied_by(path, RULES.deny)


def test_exempt_files_are_skipped_whole():
    assert scan({"docs/roadmap/branch-register.md": "Codex\nCam\n"}) == []


def test_data_files_get_the_path_check_only_outside_docs():
    assert scan({"data/x.csv": "Codex\n"}) == []
    assert hits({"docs/x.csv": "Codex\n"}) == {("docs/x.csv", "agent-name")}
    assert hits({"data/CLAUDE.md": "x"}) == {("data/CLAUDE.md", "deny-path")}


def test_binary_files_are_checked_by_name_only():
    assert hc.scan(["a/CLAUDE.md"], lambda _n: None, RULES)[0].marker == "deny-path"
    assert hc.scan(["a/b.bin"], lambda _n: None, RULES) == []


def test_gitignore_skips_a_line_equal_to_a_deny_row_only():
    assert scan({".gitignore": "CLAUDE.md\n.claude/\n"}) == []
    assert hits({".gitignore": "# Codex notes\n"}) == {(".gitignore", "agent-name")}
    assert hits({".gitignore": "CLAUDE.md # Codex\n"}) == {(".gitignore", "agent-name")}


def test_gitignore_findings_name_each_missing_row():
    have = "\n".join(RULES.deny[1:]) + "\n"
    missing = hc.gitignore_findings(have, RULES)
    assert [f.line for f in missing] == [1]
    assert hc.gitignore_findings("\n".join(RULES.deny), RULES) == []


def test_ratchet_allows_equal_flags_rise_and_demands_write_back_on_fall():
    found = scan({"docs/a.md": "Codex\nCodex again\n"})
    base = {"docs/a.md::agent-name": {"count": 2}}
    assert hc.compare(found, base, lambda _k: True) == []
    assert hc.compare(found, {"docs/a.md::agent-name": {"count": 1}}, lambda _k: True)[0].endswith(
        "on 2 lines, the baseline allows 1"
    )
    fell = hc.compare(found[:1], base, lambda _k: True)
    assert "fell from 2 to 1" in fell[0] and "hygiene_check.py shrink" in fell[0]


def test_a_new_file_must_be_clean_and_a_gone_file_is_a_fall():
    found = scan({"docs/new.md": "Codex"})
    assert hc.compare(found, {}, lambda _k: True)
    assert (
        "fell from 1 to 0"
        in hc.compare([], {"docs/gone.md::agent-name": {"count": 1}}, lambda _k: True)[0]
    )


def test_an_old_form_decision_row_gets_the_merge_main_hint():
    found = scan({"docs/a.md": "(owner 2026-12-10) x"})
    assert hc.OLD_FORM_HINT in hc.compare(found, {}, lambda _k: True)


def test_the_hint_is_not_shown_for_a_problem_in_another_marker():
    found = scan({"docs/a.md": "(owner 2026-12-10) x", "docs/b.md": "Codex"})
    base = {"docs/a.md::owner-tag": {"count": 1}}
    assert hc.OLD_FORM_HINT not in hc.compare(found, base, lambda _k: True)


def test_a_line_with_two_hits_of_one_marker_counts_once():
    found = scan({"docs/a.md": "Codex and Claude"})
    assert hc.counts(found) == {"docs/a.md::agent-name": 1}


def test_findings_never_carry_line_text():
    secret = "Codex PASSWORD-hunter2"
    found = scan({"docs/a.md": secret})
    text = " ".join(f.render() for f in found) + " ".join(hc.compare(found, {}, lambda _k: True))
    assert "hunter2" not in text and "PASSWORD" not in text


def test_digest_ignores_exempt_rows_and_sees_a_pattern_change(tmp_path):
    base = (ROOT / "ci" / "hygiene.toml").read_text(encoding="utf-8")
    a, b, c = (tmp_path / n for n in "abc")
    a.write_text(base, encoding="utf-8")
    b.write_text(
        base.replace('  "ci/hygiene.toml",\n', '  "ci/hygiene.toml",\n  "x/y.md",\n'), "utf-8"
    )
    c.write_text(base.replace("Haiku|", "Haiku|Gemma|"), encoding="utf-8")
    assert hc.digest(a) == hc.digest(b) != hc.digest(c)


def _sdist(path: Path, members: list[str]) -> None:
    with tarfile.open(path, "w:gz") as t:
        for name in members:
            info = tarfile.TarInfo(f"decoy-1.0/{name}")
            t.addfile(info, io.BytesIO(b""))


def test_archive_checks_paths_below_the_sdist_root_and_in_a_wheel(tmp_path):
    clean, bad, whl = tmp_path / "a.tar.gz", tmp_path / "b.tar.gz", tmp_path / "c.whl"
    _sdist(clean, ["README.md", "src/x.py"])
    _sdist(bad, ["README.md", "docs/handoffs/x.md"])
    with zipfile.ZipFile(whl, "w") as z:
        z.writestr("decoy/.claude/x", "")
    assert hc.archive_findings([clean], RULES) == []
    assert [f.path for f in hc.archive_findings([bad], RULES)] == ["docs/handoffs/x.md"]
    assert [f.path for f in hc.archive_findings([whl], RULES)] == ["decoy/.claude/x"]


def _git(repo: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", "-c", "user.name=t", "-c", "user.email=t@example.com", *args],
        cwd=repo,
        check=False,
        capture_output=True,
        text=True,
    )


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    (tmp_path / "ci").mkdir()
    shutil.copy(ROOT / "ci" / "hygiene.toml", tmp_path / "ci" / "hygiene.toml")
    (tmp_path / "docs").mkdir()
    (tmp_path / ".hidden").mkdir()
    (tmp_path / "docs/a.md").write_text("Codex\n", encoding="utf-8")
    (tmp_path / ".gitignore").write_text("\n".join(RULES.deny) + "\n", encoding="utf-8")
    _git(tmp_path, "init", "-q", "-b", "main")
    _git(tmp_path, "add", "-A")
    return tmp_path


def run(repo: Path, *args: str) -> subprocess.CompletedProcess[str]:
    """The script as CI runs it: a subprocess whose working folder is the repo."""
    return subprocess.run(
        [sys.executable, str(SCRIPT), "--root", str(repo), *args],
        capture_output=True,
        text=True,
        check=False,
        cwd=repo,
    )


def test_the_walk_sees_a_tracked_file_under_a_dot_directory(repo):
    (repo / ".hidden/n.md").write_text("Codex\n", encoding="utf-8")
    _git(repo, "add", "-A")
    assert (".hidden/n.md", "agent-name") in {
        (f.path, f.marker) for f in hc.tree_findings(repo, RULES)
    }


def test_file_mode_reports_named_files_without_a_baseline(repo):
    assert run(repo, "file", "docs/a.md").returncode == 1
    (repo / "docs/b.md").write_text("plain\n", encoding="utf-8")
    assert run(repo, "file", "docs/b.md").returncode == 0


# Cells for the first build's review findings, each red against that build.


def test_the_digest_is_canonical_json_and_keeps_the_marker_class(tmp_path):
    text = (ROOT / "ci" / "hygiene.toml").read_text(encoding="utf-8")
    doc = tomllib.loads(text)
    doc["scan"].pop("exempt")
    canonical = json.dumps(doc, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    path = tmp_path / "a.toml"
    path.write_text(text, encoding="utf-8")
    assert hc.digest(path) == hashlib.sha256(canonical.encode("utf-8")).hexdigest()
    assert all("class" in m for m in doc["marker"])


def test_a_one_sided_rule_change_makes_the_peer_digest_differ(tmp_path):
    text = (ROOT / "ci" / "hygiene.toml").read_text(encoding="utf-8")
    peer = tmp_path / "peer.toml"
    peer.write_text(text.replace('class = "C"', 'class = "B"', 1), encoding="utf-8")
    assert hc.digest(peer) != hc.digest(ROOT / "ci" / "hygiene.toml")
    peer.write_text(text.replace("Haiku|", "Haiku|Gemma|"), encoding="utf-8")
    assert hc.digest(peer) != hc.digest(ROOT / "ci" / "hygiene.toml")


@pytest.mark.parametrize("count", ["1", True, 1.0, -1, None])
def test_a_count_must_be_a_whole_number(count):
    with pytest.raises(hc.InputError):
        hc.entry_count("docs/a.md::agent-name", {"count": count})


def test_a_key_is_split_at_the_final_delimiter():
    found = [hc.Finding("docs/a::b.md", "B", "agent-name", 1)]
    problems = hc.compare(found, {}, lambda _k: True)
    assert problems[0] == "docs/a::b.md: agent-name on 1 lines, the baseline allows 0"


@pytest.mark.parametrize(
    "spelling", ["docs/a.md", "./docs/a.md", "docs/../docs/a.md", "docs//a.md"]
)
def test_a_named_file_is_normalized_to_a_repo_relative_path(repo, spelling):
    assert run(repo, "file", spelling).returncode == 1
    assert hc.repo_relative(repo, str(repo / "docs/a.md")) == "docs/a.md"


def test_a_missing_or_outside_named_file_is_an_error_not_a_clean_pass(repo):
    gone = run(repo, "file", "docs/missing.md")
    assert gone.returncode == 2 and "docs/missing.md" in gone.stderr
    assert run(repo, "file", "../outside.md").returncode == 2
    assert run(repo, "file", "docs").returncode == 2


def test_a_missing_gitignore_is_an_error(repo):
    (repo / ".gitignore").unlink()
    with pytest.raises(hc.InputError):
        hc.gitignore_state(repo, RULES)


def test_a_binary_or_non_utf8_named_file_is_checked_by_name_only(repo):
    (repo / "docs/b.bin").write_bytes(b"\xff\xfe Codex")
    assert run(repo, "file", "docs/b.bin").returncode == 0
    (repo / "docs/x-brief.md").write_bytes(b"\xff\xfe")
    assert run(repo, "file", "docs/x-brief.md").returncode == 1


def test_an_unreadable_file_is_an_error(repo):
    (repo / "docs/a.md").chmod(0)
    if os.access(repo / "docs/a.md", os.R_OK):
        pytest.skip("the user can read a mode 0 file (running as root)")
    with pytest.raises(hc.InputError):
        hc.disk_reader(repo)("docs/a.md")


def test_an_indented_gitignore_row_does_not_count_and_git_agrees(repo):
    """Git reads leading spaces as part of the pattern, so `  .claude/` ignores nothing."""
    exact = "\n".join(RULES.deny) + "\n"
    assert hc.gitignore_findings(exact, RULES) == []
    (repo / ".gitignore").write_text(exact, encoding="utf-8")
    assert _git(repo, "check-ignore", "-q", ".claude/x").returncode == 0
    indented = exact.replace(".claude/\n", "  .claude/\n")
    assert [f.line for f in hc.gitignore_findings(indented, RULES)] == [
        RULES.deny.index(".claude/") + 1
    ]
    (repo / ".gitignore").write_text(indented, encoding="utf-8")
    assert _git(repo, "check-ignore", "-q", ".claude/x").returncode == 1


def test_a_trailing_space_on_a_row_is_what_git_ignores(repo):
    text = "\n".join(RULES.deny) + "\n"
    assert hc.gitignore_findings(text.replace(".claude/\n", ".claude/  \n"), RULES) == []


def test_archive_members_are_checked_by_name_whatever_their_type(tmp_path):
    bad = tmp_path / "a.tar.gz"
    with tarfile.open(bad, "w:gz") as t:
        link = tarfile.TarInfo("decoy-1.0/docs/handoffs/x.md")
        link.type, link.linkname = tarfile.SYMTYPE, "/nonexistent/target"
        t.addfile(link)
        folder = tarfile.TarInfo("decoy-1.0/.claude")
        folder.type = tarfile.DIRTYPE
        t.addfile(folder)
        hard = tarfile.TarInfo("decoy-1.0/CLAUDE.md")
        hard.type, hard.linkname = tarfile.LNKTYPE, "decoy-1.0/README.md"
        t.addfile(hard)
    names = {f.path for f in hc.archive_findings([bad], RULES)}
    assert names == {"docs/handoffs/x.md", ".claude", "CLAUDE.md"}
    whl = tmp_path / "a.whl"
    with zipfile.ZipFile(whl, "w") as z:
        z.writestr("decoy/.codex/", "")
    assert [f.path for f in hc.archive_findings([whl], RULES)] == ["decoy/.codex"]


def test_a_tracked_dangling_symlink_is_checked_by_name_and_not_followed(repo):
    link = repo / "docs/handoffs/x.md"
    link.parent.mkdir()
    link.symlink_to("/nonexistent/target-with-Codex")
    _git(repo, "add", "-f", "-A")  # the repo's own `.gitignore` hides the denied folder
    got = {(f.path, f.marker) for f in hc.tree_findings(repo, RULES)}
    assert ("docs/handoffs/x.md", "deny-path") in got
    assert not any(m != "deny-path" for p, m in got if p == "docs/handoffs/x.md")


# Cells for the second review of the first build's findings.


def run_from(cwd: Path, repo: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(SCRIPT), "--root", str(repo), *args],
        capture_output=True,
        text=True,
        check=False,
        cwd=cwd,
    )


@pytest.mark.parametrize("spelling", ["docs/a.md", "./docs/a.md", "docs/../docs/a.md"])
def test_a_relative_name_is_resolved_from_the_root_not_the_working_folder(repo, tmp_path, spelling):
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    done = run_from(elsewhere, repo, "file", spelling)
    assert done.returncode == 1 and "docs/a.md:1: class B agent-name" in done.stderr
    assert run_from(elsewhere, repo, "file", "docs/missing.md").returncode == 2


def test_a_name_that_exists_only_below_the_working_folder_is_not_found(repo, tmp_path):
    (tmp_path / "docs").mkdir()
    (tmp_path / "docs/a.md").write_text("plain\n", encoding="utf-8")
    assert (
        run_from(tmp_path, repo, "file", "docs/a.md").returncode == 1
    )  # the repo's file, with its hit


GITIGNORE_ROWS = "\n".join(RULES.deny) + "\n"


def test_a_crlf_gitignore_counts_its_rows_and_git_agrees(repo):
    crlf = GITIGNORE_ROWS.replace("\n", "\r\n")
    (repo / ".gitignore").write_bytes(crlf.encode("utf-8"))
    assert _git(repo, "check-ignore", "-q", ".claude/x").returncode == 0
    assert hc.gitignore_findings(crlf, RULES) == []
    assert scan({".gitignore": crlf}) == []  # a CRLF row is still a row, not a marker


def test_a_lone_cr_is_not_a_line_end_for_git_and_not_for_the_scanner(repo):
    glued = GITIGNORE_ROWS.replace(
        ".claude/\n", ".claude/\r"
    )  # CR, then `.codex/` on the same line
    (repo / ".gitignore").write_bytes(glued.encode("utf-8"))
    assert _git(repo, "check-ignore", "-q", ".claude/x").returncode == 1
    assert [f.line for f in hc.gitignore_findings(glued, RULES)] == [
        RULES.deny.index(".claude/") + 1
    ]


def test_growth_is_decided_from_counts_whatever_the_file_name_says():
    name = "docs/Why throughput fell from peak.md"
    found = [hc.Finding(name, "B", "agent-name", 1)]
    d = hc.diff(hc.counts(found), {}, lambda _k: True)
    assert d.grown == {f"{name}::agent-name": (1, 0)} and d.fell == {}
    base = {f"{name}::agent-name": {"count": 2}}
    d = hc.diff(hc.counts(found), base, lambda _k: True)
    assert d.grown == {} and d.fell == {f"{name}::agent-name": (1, 2)}
