"""The public docs scanner: rule matching, the baseline ratchet, archive members and the modes.

This file holds marker text on purpose (it is exempt in `ci/hygiene.toml`), so the cases read as
written. The sentry that walks the real tree is `tests/sentry/release/test_hygiene.py`.
"""

from __future__ import annotations

import importlib.util
import io
import json
import shutil
import subprocess
import sys
import tarfile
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
    assert "fell from 2 to 1" in fell[0] and "hygiene_check.py baseline" in fell[0]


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


def _git(repo: Path, *args: str) -> None:
    subprocess.run(
        ["git", "-c", "user.name=t", "-c", "user.email=t@example.com", *args],
        cwd=repo,
        check=True,
        capture_output=True,
    )


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    (tmp_path / "ci").mkdir()
    shutil.copy(ROOT / "ci" / "hygiene.toml", tmp_path / "ci" / "hygiene.toml")
    (tmp_path / "tests/sentry/baselines").mkdir(parents=True)
    (tmp_path / "docs").mkdir()
    (tmp_path / ".hidden").mkdir()
    (tmp_path / "docs/a.md").write_text("Codex\n", encoding="utf-8")
    (tmp_path / ".gitignore").write_text("\n".join(RULES.deny) + "\n", encoding="utf-8")
    _git(tmp_path, "init", "-q", "-b", "main")
    _git(tmp_path, "add", "-A")
    return tmp_path


def run(repo: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(SCRIPT), "--root", str(repo), *args],
        capture_output=True,
        text=True,
        check=False,
    )


def test_baseline_then_tree_and_gitignore_are_green_and_a_new_line_is_red(repo):
    done = run(repo, "baseline")
    assert done.returncode == 0
    doc = json.loads((repo / hc.BASELINE).read_text(encoding="utf-8"))
    assert doc["sentry_id"] == "hygiene"
    assert doc["entries"]["docs/a.md::agent-name"]["count"] == 1
    assert run(repo, "tree").returncode == 0 and run(repo, "gitignore").returncode == 0
    (repo / "docs/a.md").write_text("Codex\nCodex\n", encoding="utf-8")
    red = run(repo, "tree")
    assert red.returncode == 1 and "docs/a.md:2: class B agent-name" in red.stderr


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
