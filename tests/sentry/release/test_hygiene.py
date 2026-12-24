"""Public docs hygiene sentry: the real tree holds no marker above the recorded baseline.

The choke point is `ci/hygiene.toml`, read by `scan()` in `scripts/release/hygiene_check.py`.
This guard walks `git ls-files` through that script, so it needs no list of files kept by hand.
The baseline may shrink and never grow. The rest of the file proves the guard goes red for each
class of change: every mutation runs the real script against a small scratch repo.

Marker text is built from parts, so this file stays clean under the rules it tests.
"""

from __future__ import annotations

import importlib.util
import json
import os
import shutil
import subprocess
import sys
import tarfile
from pathlib import Path

import pytest
from tests.sentry._ratchet import load_allowlist

ROOT = Path(__file__).resolve().parents[3]
SCRIPT = ROOT / "scripts" / "release" / "hygiene_check.py"
_spec = importlib.util.spec_from_file_location("hygiene_check_sentry", SCRIPT)
assert _spec is not None and _spec.loader is not None
hc = importlib.util.module_from_spec(_spec)
sys.modules[_spec.name] = hc
_spec.loader.exec_module(hc)

RULES = hc.load_rules(ROOT / hc.RULES)
# The digest of the rule file without `scan.exempt`. The engine repo pins the same value, so a
# pattern changed on one side only turns this red until the other side follows.
RULE_DIGEST = "f5532b5c15bb976e3ca256f6cbf9b65da526646897acb97a792416e0c26c79ab"

AGENT = "Co" + "dex"
OWNER_TAG = "(ow" + "ner 2026-12-10)"
CLAUDE_FILE = "CLAUDE" + ".md"
HANDOFFS = "docs/hand" + "offs/x.md"


def _not_gitignore(key: str) -> bool:
    return not key.endswith(f"::{hc.GITIGNORE_ROW}")


def test_tree_holds_no_marker_above_the_baseline():
    found = hc.tree_findings(ROOT, RULES)
    entries = load_allowlist("hygiene")
    assert hc.compare(found, entries, _not_gitignore) == []


def test_gitignore_lacks_no_more_deny_rows_than_the_baseline():
    found = hc.gitignore_state(ROOT, RULES)
    assert hc.compare(found, load_allowlist("hygiene"), lambda k: not _not_gitignore(k)) == []


def test_rule_file_digest_matches_the_pin():
    assert hc.digest(ROOT / hc.RULES) == RULE_DIGEST


def test_every_baseline_reason_names_a_real_class():
    reasons = {e["reason"] for e in load_allowlist("hygiene").values()}
    assert reasons <= set(hc.REASONS.values())


# The files the registered baseline reader loads by path; a scratch repo needs its own copy.
READER_FILES = (
    "tests/sentry/_ratchet.py",
    "tests/sentry/ratchet/_integrity.py",
    "tests/sentry/ratchet/_bounds.py",
    "tests/sentry/ratchet/_identity.py",
    "tests/sentry/ratchet/_move_check.py",
    "tests/sentry/layout/_moves.py",
    "src/decoy/distribution/release_identity.py",
    "scripts/dev/sentry_registry.toml",
    hc.RULES,
)


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    """A scratch repo with the real rule file, a clean doc, a full `.gitignore` and its baseline."""
    for rel in READER_FILES:
        (tmp_path / rel).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(ROOT / rel, tmp_path / rel)
    (tmp_path / "tests/sentry/baselines").mkdir(parents=True, exist_ok=True)
    (tmp_path / "docs").mkdir()
    (tmp_path / "docs/clean.md").write_text("A clean page.\n", encoding="utf-8")
    (tmp_path / ".gitignore").write_text("\n".join(RULES.deny) + "\n", encoding="utf-8")
    git(tmp_path, "init", "-q", "-b", "main")
    git(tmp_path, "add", "-A")
    assert run(tmp_path, "init").returncode == 0
    return tmp_path


def git(repo: Path, *args: str) -> None:
    subprocess.run(
        ["git", "-c", "user.name=t", "-c", "user.email=t@example.com", *args],
        cwd=repo,
        check=True,
        capture_output=True,
    )


def run(repo: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(SCRIPT), "--root", str(repo), *args],
        capture_output=True,
        text=True,
        check=False,
        cwd=repo,
    )


def checks(repo: Path) -> subprocess.CompletedProcess[str]:
    """Both CI steps in one result: the first red one, else the green `tree` run."""
    for mode in ("tree", "gitignore"):
        done = run(repo, mode)
        if done.returncode != 0:
            return done
    return done


def test_the_scratch_repo_starts_green(repo):
    assert checks(repo).returncode == 0


def test_mutation_1_a_root_instruction_file(repo):
    (repo / CLAUDE_FILE).write_text("", encoding="utf-8")
    git(repo, "add", "-f", CLAUDE_FILE)  # the full `.gitignore` hides it until it is forced in
    done = run(repo, "tree")
    assert done.returncode == 1
    assert f"{CLAUDE_FILE}:0: class A deny-path" in done.stderr


def test_mutation_2_a_review_verdict_line_in_a_clean_doc(repo):
    (repo / "docs/clean.md").write_text(f"{AGENT} R2 G" + "O\n", encoding="utf-8")
    done = run(repo, "tree")
    assert done.returncode == 1
    assert "docs/clean.md:1: class B agent-name" in done.stderr
    assert "docs/clean.md:1: class B verdict" in done.stderr


def test_mutation_3_an_owner_tag_in_a_clean_doc(repo):
    (repo / "docs/clean.md").write_text(f"A decision {OWNER_TAG}\n", encoding="utf-8")
    done = run(repo, "tree")
    assert done.returncode == 1
    assert "docs/clean.md:1: class C owner-tag" in done.stderr


def test_mutation_4_a_deny_row_deleted_from_gitignore(repo):
    rows = [r for r in RULES.deny if r != ".claude/"]
    (repo / ".gitignore").write_text("\n".join(rows) + "\n", encoding="utf-8")
    done = run(repo, "gitignore")
    assert done.returncode == 1
    assert ".gitignore:" in done.stderr and "gitignore-row" in done.stderr


def test_mutation_5_a_denied_path_in_a_built_sdist(repo, tmp_path):
    sdist = tmp_path / "decoy-1.0.tar.gz"
    with tarfile.open(sdist, "w:gz") as t:
        t.add(repo / "docs/clean.md", arcname="decoy-1.0/docs/clean.md")
        t.add(repo / "docs/clean.md", arcname=f"decoy-1.0/{HANDOFFS}")
    done = run(repo, "archive", str(sdist))
    assert done.returncode == 1
    assert f"{HANDOFFS}:0: class A deny-path" in done.stderr


def test_mutation_6_a_baseline_count_raised_by_hand(repo):
    (repo / "docs/clean.md").write_text(f"{AGENT}\n", encoding="utf-8")
    path = repo / hc.BASELINE
    doc = json.loads(path.read_text(encoding="utf-8"))
    doc["entries"]["docs/clean.md::agent-name"] = {"reason": "raised by hand, no line", "count": 2}
    path.write_text(json.dumps(doc), encoding="utf-8")
    done = run(repo, "tree")
    assert done.returncode == 1
    assert "fell from 2 to 1" in done.stderr


def test_mutation_7_a_comment_line_in_gitignore_is_a_marker(repo):
    text = (repo / ".gitignore").read_text(encoding="utf-8")
    (repo / ".gitignore").write_text(f"# {AGENT} notes\n{text}", encoding="utf-8")
    done = run(repo, "tree")
    assert done.returncode == 1
    assert ".gitignore:1: class B agent-name" in done.stderr


def test_a_gitignore_of_exactly_the_deny_rows_is_green(repo):
    assert run(repo, "tree").returncode == 0 and run(repo, "gitignore").returncode == 0


def test_seed_the_walk_sees_a_tracked_file_under_a_dot_directory(repo):
    (repo / ".notes").mkdir()
    (repo / ".notes/n.md").write_text(f"{AGENT}\n", encoding="utf-8")
    git(repo, "add", "-A")
    assert ".notes/n.md:1: class B agent-name" in run(repo, "tree").stderr


# Cells for the first build's review findings, each red against that build.


def test_init_writes_once_and_is_refused_when_the_baseline_exists(repo):
    done = run(repo, "init")
    assert done.returncode == 2 and "exists" in done.stderr


def test_shrink_refuses_growth_and_leaves_the_baseline_alone(repo):
    before = (repo / hc.BASELINE).read_text(encoding="utf-8")
    (repo / "docs/clean.md").write_text(f"{AGENT}\n", encoding="utf-8")
    done = run(repo, "shrink")
    assert done.returncode == 1 and "never grows" in done.stderr
    assert (repo / hc.BASELINE).read_text(encoding="utf-8") == before


def test_shrink_refuses_growth_hidden_behind_a_fall(repo):
    (repo / "docs/a.md").write_text(f"{AGENT}\n{AGENT}\n", encoding="utf-8")
    git(repo, "add", "-A")
    assert run(repo, "shrink").returncode == 1  # a.md is new and not in the baseline
    path = repo / hc.BASELINE
    doc = json.loads(path.read_text(encoding="utf-8"))
    doc["entries"]["docs/a.md::agent-name"] = {"reason": "recorded for the test", "count": 2}
    path.write_text(json.dumps(doc), encoding="utf-8")
    (repo / "docs/a.md").write_text(f"{AGENT}\n", encoding="utf-8")
    (repo / "docs/clean.md").write_text(f"{AGENT}\n", encoding="utf-8")  # a new key in the same run
    before = path.read_text(encoding="utf-8")
    assert run(repo, "shrink").returncode == 1
    assert path.read_text(encoding="utf-8") == before


def test_shrink_writes_back_a_fall_and_the_tree_is_green_again(repo):
    (repo / "docs/a.md").write_text(f"{AGENT}\n", encoding="utf-8")
    git(repo, "add", "-A")
    path = repo / hc.BASELINE
    doc = json.loads(path.read_text(encoding="utf-8"))
    doc["entries"]["docs/a.md::agent-name"] = {"reason": "recorded for the test", "count": 3}
    path.write_text(json.dumps(doc), encoding="utf-8")
    assert run(repo, "tree").returncode == 1  # the fall must be written back
    assert run(repo, "shrink").returncode == 0
    assert run(repo, "tree").returncode == 0
    kept = json.loads(path.read_text(encoding="utf-8"))["entries"]["docs/a.md::agent-name"]
    assert kept == {"reason": "recorded for the test", "count": 1}


@pytest.mark.parametrize("count", ['"1"', "true", "1.5"])
def test_a_baseline_count_that_is_not_a_whole_number_is_an_input_error(repo, count):
    path = repo / hc.BASELINE
    key = "docs/a.md::agent-name"
    body = '{"sentry_id": "hygiene", "created_in": "X", "entries": '
    body += f'{{"{key}": {{"reason": "a reason of enough length", "count": {count}}}}}}}'
    path.write_text(body, encoding="utf-8")
    assert run(repo, "tree").returncode == 2


def test_a_file_whose_name_says_fell_from_cannot_slip_growth_into_the_baseline(repo):
    name = "docs/Why throughput fell from peak.md"
    (repo / name).write_text("A page.\n", encoding="utf-8")
    git(repo, "add", "-A")
    assert run(repo, "shrink").returncode == 0  # a clean new file adds no key
    before = (repo / hc.BASELINE).read_bytes()
    (repo / name).write_text(f"{AGENT}\n", encoding="utf-8")
    for mode in ("shrink", "tree"):
        done = run(repo, mode)
        assert done.returncode == 1, mode
        assert f"{name}: agent-name on 1 lines, the baseline allows 0" in done.stderr
    assert (repo / hc.BASELINE).read_bytes() == before


def test_both_modes_accept_a_crlf_gitignore_that_git_honors(repo):
    crlf = ("\n".join(RULES.deny) + "\n").replace("\n", "\r\n")
    (repo / ".gitignore").write_bytes(crlf.encode("utf-8"))
    probe = subprocess.run(["git", "check-ignore", "-q", ".cl" + "aude/x"], cwd=repo, check=False)
    assert probe.returncode == 0
    assert run(repo, "tree").returncode == 0 and run(repo, "gitignore").returncode == 0


def test_tree_mode_works_from_outside_the_checkout(repo, tmp_path):
    outside = tmp_path / "outside"
    outside.mkdir()
    done = subprocess.run(
        [sys.executable, str(SCRIPT), "--root", str(repo), "tree"],
        cwd=outside,
        capture_output=True,
        text=True,
        check=False,
    )
    assert done.returncode == 0


def test_a_missing_gitignore_is_an_input_error_not_an_empty_one(repo):
    (repo / ".gitignore").unlink()
    done = run(repo, "gitignore")
    assert done.returncode == 2 and ".gitignore" in done.stderr


def test_the_peer_rule_file_has_the_same_digest():
    """Set `HYGIENE_PEER_RULES` to the engine checkout's `ci/hygiene.toml`; one side changed alone is red."""
    peer = os.environ.get("HYGIENE_PEER_RULES")
    if not peer:
        pytest.skip(
            "HYGIENE_PEER_RULES is not set; the cross-repo drift check runs from the release checklist"
        )
    assert hc.digest(Path(peer)) == hc.digest(ROOT / hc.RULES)


def _build_sdist(tmp_path: Path) -> Path:
    """An sdist of a scratch project that holds ignored files under a denied folder and path."""
    project = tmp_path / "proj"
    (project / "src/x").mkdir(parents=True)
    (project / "src/x/__init__.py").write_text("", encoding="utf-8")
    (project / "pyproject.toml").write_text(
        '[build-system]\nrequires = ["hatchling"]\nbuild-backend = "hatchling.build"\n'
        '[project]\nname = "x"\nversion = "1"\n'
        '[tool.hatch.build.targets.wheel]\npackages = ["src/x"]\n',
        encoding="utf-8",
    )
    (project / ".gitignore").write_text("\n".join(RULES.deny) + "\n", encoding="utf-8")
    (project / (".cl" + "aude")).mkdir()
    (project / (".cl" + "aude") / "x").write_text("", encoding="utf-8")
    (project / HANDOFFS).parent.mkdir(parents=True)
    (project / HANDOFFS).write_text("", encoding="utf-8")
    out = tmp_path / "out"
    subprocess.run(
        [sys.executable, "-m", "hatchling", "build", "-t", "sdist", "-d", str(out)],
        cwd=project,
        check=True,
        capture_output=True,
    )
    (sdist,) = out.glob("*.tar.gz")
    return sdist


def _with_member(sdist: Path, name: str, target: Path) -> Path:
    """A copy of `sdist` with one more member under its root folder."""
    with tarfile.open(sdist) as src, tarfile.open(target, "w:gz") as dst:
        members = src.getmembers()
        for m in members:
            dst.addfile(m, src.extractfile(m) if m.isfile() else None)
        root = members[0].name.split("/")[0]
        dst.addfile(tarfile.TarInfo(f"{root}/{name}"))
    return target


def test_at6_a_built_sdist_is_green_and_each_injected_member_turns_it_red(tmp_path):
    """AT-6: hatchling leaves ignored files out; a hand-added denied member fails and is named."""
    if importlib.util.find_spec("hatchling") is None:
        if os.environ.get("HYGIENE_REQUIRE_SDIST"):
            pytest.fail("HYGIENE_REQUIRE_SDIST is set and hatchling is not installed")
        pytest.skip("hatchling is not installed; set HYGIENE_REQUIRE_SDIST to make this a failure")
    sdist = _build_sdist(tmp_path)
    members = hc.archive_members(sdist)
    assert not any(n.startswith((".cl" + "aude", "docs/hand" + "offs")) for n, _ in members)
    green = run(ROOT, "archive", str(sdist))
    assert green.returncode == 0 and green.stderr == ""
    for i, injected in enumerate((".cl" + "aude/x", HANDOFFS)):
        red = run(ROOT, "archive", str(_with_member(sdist, injected, tmp_path / f"bad{i}.tar.gz")))
        assert red.returncode == 1
        assert f"{injected}:0: class A deny-path" in red.stderr
