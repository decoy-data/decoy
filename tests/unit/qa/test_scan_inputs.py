"""AT-7 (one scan-input loader), the route enumeration and the event names kept for old passes.

`ScanInputs.load` is the one place the needles, the refusal set and the token meet. The launcher's
intake, `findings write` and `findings publish` all go through it.
"""

from __future__ import annotations

import datetime
from pathlib import Path

import pytest
from scripts.qa import findings, findings_cli, sweep
from tests.unit.qa.test_findings import (
    NEEDLES,
    REFUSAL,
    _cli,
    _cli_write,
    kind_record,
    pair,
    put,
    record,
    run_pass,
)

TOKEN = "tok-cli-test"  # what the autouse fixture in conftest gives the command line


def pass_dir(
    tmp_path: Path, needles: str = "qamark0042\n", refusal=None, pass_id: str = "pass-1"
) -> Path:
    folder = run_pass(tmp_path, pass_id)
    (folder / "needles.txt").write_text(needles)
    given = refusal or sweep.RefusalSet.build(["Zelda Quinn", datetime.date(2020, 1, 2)])
    (folder / "refusal.json").write_text(given.dumps())
    return folder


def test_load_returns_the_needles_the_refusal_set_and_the_token_last(tmp_path: Path) -> None:
    scan = findings.ScanInputs.load(pass_dir(tmp_path), f" {TOKEN}\n")
    assert scan.needles == (b"qamark0042", TOKEN.encode())
    assert scan.refusal.found_in("Zelda Quinn")


@pytest.mark.parametrize("what", ["empty needles", "empty refusal set"])
def test_load_refuses_empty_needles_or_an_empty_refusal_set_even_with_a_token(
    tmp_path: Path, what: str
) -> None:
    """The token must not make a pass with nothing to scan against read as configured."""
    if what == "empty needles":
        folder = pass_dir(tmp_path, needles="\n")
    else:
        folder = pass_dir(tmp_path, refusal=sweep.RefusalSet.build([]))
    with pytest.raises(sweep.NothingRead):
        findings.ScanInputs.load(folder, TOKEN)


def test_load_refuses_an_empty_token(tmp_path: Path) -> None:
    with pytest.raises(findings.Refused):
        findings.ScanInputs.load(pass_dir(tmp_path), "  \n")


def test_the_manual_write_path_scans_with_the_token(tmp_path: Path) -> None:
    """`findings write` once loaded only the disk needles, so a token in a candidate got through."""
    clean = _cli_write(tmp_path / "ok")
    assert findings_cli.main(clean) == 0
    leak = _cli_write(tmp_path / "leak", full=record(actual=f"saw {TOKEN} here"))
    assert findings_cli.main(leak) == 1
    assert not (tmp_path / "leak" / "root").exists()


def test_the_manual_write_path_scans_the_token_in_a_repro(tmp_path: Path) -> None:
    argv = _cli_write(tmp_path, full=record(kind="bug", signature="exit-1-crash"))
    repro = tmp_path / "repro.sh"
    repro.write_text(f"curl -H {TOKEN}\n")
    assert findings_cli.main([*argv, "--artifact", f"repro.sh={repro}"]) == 1


def test_a_pass_dir_that_is_not_the_selected_pass_is_refused_by_write_and_publish(
    tmp_path: Path,
) -> None:
    """Two real run folders with different needles: the other pass's inputs are never used."""
    pass_dir(tmp_path, needles="onlyinpass1\n", pass_id="pass-1")
    other = pass_dir(tmp_path, needles="onlyinpass2\n", pass_id="pass-2")
    write = _cli_write(tmp_path, full=record(actual="saw onlyinpass2 here"))
    swapped = [str(other) if a == str(run_pass(tmp_path)) else a for a in write]
    assert swapped != write and findings_cli.main(swapped) == 1
    assert not (tmp_path / "root").exists()
    put(tmp_path, record())
    findings.write_triage(tmp_path, "pass-1", "t1-001", "v1")
    args = ["publish", "--root", str(tmp_path), "--pass", "pass-1", "--no-slack"]
    args += ["--records-dir", str(tmp_path / "rec")]
    assert findings_cli.main([*args, "--pass-dir", str(other)]) == 1
    assert not (tmp_path / "rec").exists()
    assert findings_cli.main([*args, "--pass-dir", str(run_pass(tmp_path))]) == 0


def test_publish_loads_the_pass_dir_and_stops_without_a_usable_token(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    put(tmp_path, record())
    findings.write_triage(tmp_path, "pass-1", "t1-001", "v1")
    pass_dir(tmp_path)
    assert _cli(tmp_path, "--no-slack") == 0

    def broken() -> str:
        raise sweep.NothingRead("no token")

    monkeypatch.setattr(findings_cli, "_agent_token", broken)
    assert _cli(tmp_path, "--no-slack") == 2


# The route enumeration -------------------------------------------------------------------------
@pytest.mark.parametrize("route", sorted(findings.ROUTES))
def test_every_enumerated_route_is_accepted(tmp_path: Path, route: str) -> None:
    put(tmp_path, kind_record("performance", route=route))


@pytest.mark.parametrize("route", ["native|x", "native\n| z |", "native-fast", "", "Native"])
def test_a_route_outside_the_enumeration_is_refused_when_written(
    tmp_path: Path, route: str
) -> None:
    with pytest.raises(findings.Refused):
        put(tmp_path, kind_record("performance", route=route))


def test_a_stored_record_with_a_bad_route_stops_the_publish(tmp_path: Path) -> None:
    path = put(tmp_path, kind_record("performance", route="native"))
    path.write_text(path.read_text().replace('"native"', '"a | b"'))
    with pytest.raises(findings.ReaderError):
        findings.publish(tmp_path, "pass-1", NEEDLES, REFUSAL, records_dir=tmp_path / "rec")


# Event names ----------------------------------------------------------------------------------
@pytest.mark.parametrize("name", ["export-failed", "recovery-blocked"])
def test_an_old_event_is_no_longer_written_but_still_reads_and_publishes(
    tmp_path: Path, name: str
) -> None:
    with pytest.raises(findings.Refused):
        findings.write_event(tmp_path, "pass-1", "t1-ev001", name, "t1", "run", 1)
    pair(tmp_path)
    old = tmp_path / "pass-1" / "events"
    old.mkdir(parents=True)
    doc = {"event": name, "tester": "t1", "step": "run", "count": 2}
    (old / "t1-ev001.toml").write_bytes(findings._render(doc))
    put(tmp_path, record())
    findings.write_triage(tmp_path, "pass-1", "t1-001", "v1")
    text = findings.publish(
        tmp_path, "pass-1", NEEDLES, REFUSAL, records_dir=tmp_path / "rec"
    ).read_text()
    assert f"| {name} | 2 |" in text
