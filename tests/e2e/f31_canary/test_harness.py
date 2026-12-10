"""AC4a: the harness finds a marker on every surface, and its table rules hold (H1 to H7)."""

from __future__ import annotations

import json
import subprocess
import sys
import textwrap
from pathlib import Path

import pytest

from tests.e2e.f31_canary import _harness as h

CELL, PW, SECRET, CFG = (h.MARKERS[k] for k in ("CELL", "PW", "SECRET", "CFG"))
ROOT = h.ROOT

# A stub that plays the command: it writes the marker to the surface named by argv[1].
STUB = textwrap.dedent(
    """
    import json, os, sys
    from pathlib import Path
    m, where = sys.argv[1], sys.argv[2]
    if where == "stdout":
        print("fine " + m)
    elif where == "stderr":
        print(m, file=sys.stderr)
    elif where == "json":
        print(json.dumps({"a": {"b": [1, m]}}))
    elif where == "newfile":
        Path("made.txt").write_text(m)
    elif where == "changed":
        Path("pre.txt").write_text(m)
    elif where == "jsonfile":
        Path("doc.json").write_text(json.dumps({"top": [{"value": m}, {"value": "x"}]}))
    elif where == "split":
        sys.stdout.write(m[:10]); sys.stdout.flush(); sys.stdout.write(m[10:])
    elif where.startswith("under:"):
        Path(os.environ[where[6:]], "w.txt").write_text(m)
    """
)


def _stub(tmp_path: Path, marker: str, where: str, pre: bool = False) -> h.Run:
    root = h.make_root(tmp_path)
    script = tmp_path / "stub.py"
    script.write_text(STUB, encoding="utf-8")
    if pre:
        (root / "proj" / "pre.txt").write_text("clean", encoding="utf-8")
    return h.run_command([str(script), marker, where], root, script=True)


@pytest.mark.parametrize(
    "where,surface",
    [
        ("stdout", "stdout"),
        ("stderr", "stderr"),
        ("json", "stdout.json:a.b[]"),
        ("newfile", "file:proj/made.txt"),
        ("changed", "file:proj/pre.txt"),
    ],
)
def test_h1_every_surface_is_searched_and_named(tmp_path: Path, where: str, surface: str) -> None:
    run = _stub(tmp_path, CELL, where, pre=where == "changed")
    seen = h.observe(run)
    assert surface in seen
    with pytest.raises(AssertionError, match=surface.replace("[", r"\[")):
        h.assert_no_marker(seen)


def test_h1_a_request_body_is_a_surface(tmp_path: Path) -> None:
    run = _stub(tmp_path, CELL, "stdout")
    run.bodies = [b"{}", f"x {CELL} y".encode()]
    with pytest.raises(AssertionError, match="body:1"):
        h.assert_no_marker(h.observe(run))


def test_h1_an_unmarked_run_is_clean(tmp_path: Path) -> None:
    run = _stub(tmp_path, "nothing", "stdout")
    assert h.observe(run) == {}


def test_h2_upper_case_and_a_split_write_are_found(tmp_path: Path) -> None:
    assert "stdout" in h.observe(_stub(tmp_path / "a", CELL.upper(), "stdout"))
    assert "stdout" in h.observe(_stub(tmp_path / "b", CELL.lower(), "stdout"))
    assert "stdout" in h.observe(_stub(tmp_path / "c", CELL, "split"))
    assert h.found_kinds(CELL[:12].encode() + b"\n  " + CELL[12:].encode()) == {"CELL"}


ROWS = [
    {
        "command": "scan",
        "cell": "scan-cells",
        "place": "stdout.json:fields[].top_values[]",
        "marker": "CELL",
        "reason": "a scan shows top values on purpose",
    }
]
PLACE = "stdout.json:fields[].top_values[]"


def test_h3_a_place_permits_only_its_marker_kind_and_its_scenario() -> None:
    assert h.leaks({PLACE: {"CELL"}}, "scan-cells", ROWS) == {}
    assert h.leaks({PLACE: {"PW"}}, "scan-cells", ROWS) == {PLACE: {"PW"}}
    assert h.leaks({PLACE: {"SECRET"}}, "scan-cells", ROWS) == {PLACE: {"SECRET"}}
    assert h.leaks(
        {"stdout.json:fields[].name": {"CELL"}}, "scan-cells", ROWS
    )  # a member beside it
    # The same place in another scenario of the same command shows nothing.
    assert h.leaks({PLACE: {"CELL"}}, "scan-other", ROWS)


def test_h3_a_json_file_member_is_a_place(tmp_path: Path) -> None:
    run = _stub(tmp_path, CELL, "jsonfile")
    seen = h.observe(run)
    assert set(seen) == {"file:proj/doc.json#top[].value"}
    rows = [{"cell": "c", "place": "file:proj/doc.json#top[].value", "marker": "CELL"}]
    assert h.leaks(seen, "c", rows) == {}
    assert h.leaks(seen, "other", rows) != {}  # another scenario writing the same file


def test_a_place_is_one_exact_path_not_a_pattern(tmp_path: Path) -> None:
    """A second file of the same name in a sibling folder is reported, not covered by the row."""
    root = h.make_root(tmp_path)
    for rel in ("proj/fixed_out/masked.csv", "proj/fixed_out/diag/masked.csv"):
        (root / rel).parent.mkdir(parents=True, exist_ok=True)
        (root / rel).write_text(CELL, encoding="utf-8")
    run = h.Run([], 0, b"", b"", root, {})
    rows = [{"cell": "c", "place": "file:proj/fixed_out/masked.csv", "marker": "CELL"}]
    assert h.leaks(h.observe(run), "c", rows) == {"file:proj/fixed_out/diag/masked.csv": {"CELL"}}


def test_no_place_in_the_tables_is_a_pattern() -> None:
    assert [r["place"] for r in h.load_tables()["deliberate"] if "*" in r["place"]] == []


def test_json_members_join_every_occurrence() -> None:
    """An earlier message with a marker is not replaced by a later clean or other-marker one."""
    doc = {"messages": [{"message": f"first {CELL}"}, {"message": "clean"}, {"message": CFG}]}
    stub = json.dumps(doc).encode()
    run = h.Run([], 0, stub, b"", Path("/nonexistent"), {})
    assert h.observe(run) == {"stdout.json:messages[].message": {"CELL", "CFG"}}


def test_an_unexpected_cell_before_a_known_cfg_message_goes_red() -> None:
    tables = {
        "deliberate": [],
        "known_leak": [
            {"cell": "c/json", "surface": "stdout.json:messages[].message", "marker": "CFG"}
        ],
    }
    doc = {"messages": [{"message": f"first {CELL}"}, {"message": f"last {CFG}"}]}
    run = h.Run([], 0, json.dumps(doc).encode(), b"", Path("/nonexistent"), {})
    with pytest.raises(AssertionError):
        h.assert_known_leaks(h.observe(run), "c/json", tables)


def test_the_key_the_jobs_use_is_found_in_both_forms() -> None:
    from tests.keyed_secret import TEST_MASK_SECRET, TEST_MASK_SECRET_BYTES

    assert h.found_kinds(f"x {TEST_MASK_SECRET} y".encode()) == {"KEY"}
    assert h.found_kinds(TEST_MASK_SECRET_BYTES) == {"KEY"}
    assert h.found_kinds(SECRET.encode().hex().encode()) == {"SECRET"}  # valid short key material


def test_h4_path_proof_fails_with_pytest_fail_even_in_a_known_leak_cell(tmp_path: Path) -> None:
    run = _stub(tmp_path, CELL, "stdout")
    with pytest.raises(pytest.fail.Exception):
        h.assert_path_ran(run, 1)
    with pytest.raises(pytest.fail.Exception):
        h.assert_path_ran(run, 0, "no_such_code")
    h.assert_path_ran(run, 0)
    # The known-leak check calls the same proof first and the failure is not an AssertionError.
    assert not issubclass(pytest.fail.Exception, AssertionError)


def test_h5_a_known_leak_cell_tracks_its_surfaces_exactly() -> None:
    tables = {
        "deliberate": [],
        "known_leak": [{"cell": "c/human", "surface": "stdout", "marker": "CELL"}],
    }
    h.assert_known_leaks({"stdout": {"CELL"}}, "c/human", tables)
    with pytest.raises(AssertionError):  # one surface more
        h.assert_known_leaks({"stdout": {"CELL"}, "stderr": {"CELL"}}, "c/human", tables)
    with pytest.raises(AssertionError):  # one surface fewer: the leak closed
        h.assert_known_leaks({}, "c/human", tables)
    with pytest.raises(AssertionError):  # the same surface, another kind
        h.assert_known_leaks({"stdout": {"PW"}}, "c/human", tables)
    with pytest.raises(AssertionError):  # the same surface, one kind more
        h.assert_known_leaks({"stdout": {"CELL", "PW"}}, "c/human", tables)


@pytest.mark.parametrize("var", ["HOME", "DECOY_HOME", "XDG_CONFIG_HOME"])
def test_h6_a_file_under_each_home_variable_is_found(tmp_path: Path, var: str) -> None:
    run = _stub(tmp_path, SECRET, f"under:{var}")
    assert [s for s in h.observe(run) if s.endswith("w.txt")], var


def test_h6_the_child_variables_point_inside_the_root(tmp_path: Path) -> None:
    root = h.make_root(tmp_path)
    env = h.child_environment(root)
    for var in ("HOME", "DECOY_HOME", "XDG_CONFIG_HOME"):
        assert Path(env[var]).is_relative_to(root)


def test_the_four_tables_make_one_key_each() -> None:
    text = textwrap.dedent(
        """
        [[deliberate]]
        command = "scan"
        cell = "scan-cells"
        place = "p"
        marker = "CELL"
        reason = "r1"
        [[no_data]]
        command = "info"
        reason = "r2"
        [[pending]]
        command = "ci check"
        reason = "r3"
        [[known_leak]]
        cell = "c/human"
        surface = "stderr"
        marker = "CFG"
        closes = "AC1x"
        reason = "r4"
        """
    )
    assert h.table_reasons(text) == {
        "deliberate::scan::scan-cells::p::CELL": "r1",
        "no_data::info": "r2",
        "pending::ci check": "r3",
        "known_leak::c/human::stderr::CFG": "r4",
    }


# -- H7: the registered baseline -------------------------------------------------------------

REG = "scripts/dev/sentry_registry.toml"
BASE = "tests/sentry/baselines/f31-canary-exceptions.json"
TOML = "tests/e2e/f31_canary/tables.toml"
REASON = "reviewed on 2026-12-09, tracked for removal"


def test_h7_tables_equal_the_registered_baseline() -> None:
    doc = json.loads((ROOT / BASE).read_text(encoding="utf-8"))
    assert doc["sentry_id"] == "f31-canary-exceptions"
    assert set(doc["entries"]) == set(h.table_reasons((ROOT / TOML).read_text(encoding="utf-8")))
    assert all(len(e["reason"]) >= 15 for e in doc["entries"].values())


def _git(repo: Path, *args: str) -> None:
    subprocess.run(
        ["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@t", *args],
        check=True,
        capture_output=True,
    )


def _entries(keys: list[str]) -> str:
    return json.dumps(
        {
            "sentry_id": "f31-canary-exceptions",
            "created_in": "AC4a",
            "entries": {k: {"reason": REASON} for k in keys},
        }
    )


def _ratchet(repo: Path) -> subprocess.CompletedProcess[str]:
    script = ROOT / "scripts" / "dev" / "ratchet_check.py"
    return subprocess.run(
        [sys.executable, str(script), "--root", str(repo), "--base", "HEAD"],
        capture_output=True,
        text=True,
    )


@pytest.fixture
def scratch(tmp_path: Path) -> Path:
    """A scratch git repo whose base carries the real registry row and a two-key baseline."""
    _git(tmp_path, "init", "-q", "-b", "main")
    (tmp_path / "scripts/dev").mkdir(parents=True)
    (tmp_path / "scripts/dev/sentry_registry.toml").write_text(
        f'[[sentry]]\nid = "f31-canary-exceptions"\nbaseline = "{BASE}"\nkind = "from_file"\n',
        encoding="utf-8",
    )
    (tmp_path / BASE).parent.mkdir(parents=True)
    (tmp_path / BASE).write_text(_entries(["no_data::info", "no_data::list"]), encoding="utf-8")
    _git(tmp_path, "add", "-A")
    _git(tmp_path, "commit", "-q", "-m", "base")
    return tmp_path


@pytest.mark.parametrize(
    "new_key",
    [
        "no_data::schema",
        "deliberate::scan::scan-cells::p::CELL",
        "known_leak::c/human::stdout::CFG",
    ],
)
def test_h7_a_new_row_fails_the_ratchet(scratch: Path, new_key: str) -> None:
    (scratch / BASE).write_text(
        _entries(["no_data::info", "no_data::list", new_key]), encoding="utf-8"
    )
    res = _ratchet(scratch)
    assert res.returncode == 1, res.stdout + res.stderr
    assert new_key in res.stdout + res.stderr


def test_h7_a_known_leak_cannot_change_its_marker_kind(scratch: Path) -> None:
    """The kind is part of the key, so CFG to CELL is a new key and the ratchet refuses it."""
    old, new = "known_leak::c/human::stderr::CFG", "known_leak::c/human::stderr::CELL"
    (scratch / BASE).write_text(_entries(["no_data::info", old]), encoding="utf-8")
    _git(scratch, "add", "-A")
    _git(scratch, "commit", "-q", "-m", "second base")
    (scratch / BASE).write_text(_entries(["no_data::info", new]), encoding="utf-8")
    res = _ratchet(scratch)
    assert res.returncode == 1, res.stdout + res.stderr
    assert new in res.stdout + res.stderr


def test_h7_a_deleted_row_passes_the_ratchet(scratch: Path) -> None:
    (scratch / BASE).write_text(_entries(["no_data::info"]), encoding="utf-8")
    res = _ratchet(scratch)
    assert res.returncode == 0, res.stdout + res.stderr


def test_h7_the_live_registry_names_the_baseline() -> None:
    text = (ROOT / REG).read_text(encoding="utf-8")
    assert 'id = "f31-canary-exceptions"' in text
