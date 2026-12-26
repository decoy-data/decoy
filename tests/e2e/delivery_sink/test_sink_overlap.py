"""Runs of one pipeline that overlap all deliver, and `LATEST` names the latest run id.

The runs are real `decoy run` processes. Each stops at a gate file inside the run, so a test fixes
the order in which they open the delivery stage and the order in which they deliver.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import time
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from unittest import mock

import pytest
import yaml
from typer.testing import CliRunner

from decoy.__main__ import app
from decoy.cli.io import _delivery, _pointer
from tests.e2e.delivery_sink._support import (
    document,
    latest,
    litter,
    project,
    run,
    run_flags,
    runs,
    uncertain_swap,
)
from tests.keyed_secret import secret_env, with_mask_secret

posix = pytest.mark.skipif(sys.platform == "win32", reason="the strict stage is POSIX only")
LATER_ID = "99990101T000000000000Z-deadbeef"
CODE = "delivery_pointer_moved"
DEADLINE_S = 120.0

# A `decoy run` that reports at `where` (`open` or `deliver`) and waits there for its go file.
_GATED = """
import sys, time
from pathlib import Path
from decoy.__main__ import app
from decoy.cli.io import _delivery

where, ready, go, *argv = sys.argv[1:]
real = getattr(_delivery.DeliverySink, where)

def gated(*args, **kwargs):
    Path(ready).touch()
    while not Path(go).exists():
        time.sleep(0.01)
    return real(*args, **kwargs)

setattr(_delivery.DeliverySink, where, gated)
app(argv)
"""


@dataclass
class Child:
    """One gated run: `wait_ready` returns once it stands at its gate, `finish` lets it end."""

    process: subprocess.Popen[str]
    ready: Path
    go: Path

    def wait_ready(self) -> Child:
        end = time.monotonic() + DEADLINE_S
        while not self.ready.exists():
            assert self.process.poll() is None, self.process.communicate()
            assert time.monotonic() < end, "the run never reached its gate"
            time.sleep(0.01)
        return self

    def finish(self) -> dict:
        self.go.touch()
        out, err = self.process.communicate(timeout=DEADLINE_S)
        assert self.process.returncode == 0, (out, err)
        payload: dict = json.loads(out)
        return payload


@pytest.fixture
def keyed(tmp_path: Path) -> tuple[Path, Path]:
    """A project whose two tables are hashed, so an output depends on the key and the rows."""
    root, yml = project(tmp_path)
    cfg = with_mask_secret(yaml.safe_load(yml.read_text(encoding="utf-8")))
    for table in cfg["tables"]:
        table["columns"][0] = {"name": "code", "strategy": "hash", "namespace": table["name"]}
    yml.write_text(yaml.safe_dump(cfg), encoding="utf-8")
    return root, yml


def _env(tmp_path: Path) -> dict[str, str]:
    return {**os.environ, **secret_env(), "DECOY_NO_UPDATE_CHECK": "1"} | {
        "DECOY_HOME": str(tmp_path / "home")
    }


_children: list[subprocess.Popen[str]] = []


@pytest.fixture(autouse=True)
def _reap() -> Iterator[None]:
    """A failed test leaves no run waiting at its gate."""
    yield
    while _children:
        child = _children.pop()
        if child.poll() is None:
            child.kill()
            child.communicate()


def _start(tmp_path: Path, yml: Path, name: str, where: str = "deliver") -> Child:
    ready, go = tmp_path / f"{name}.ready", tmp_path / f"{name}.go"
    argv = ["run", str(yml), "--json", "--no-native"]
    process = subprocess.Popen(
        [sys.executable, "-c", _GATED, where, str(ready), str(go), *argv],
        cwd=yml.parents[2],
        env=_env(tmp_path),
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    _children.append(process)
    return Child(process, ready, go)


def _tables(folder: Path) -> dict[str, bytes]:
    return {p.name: p.read_bytes() for p in sorted(folder.glob("*.csv"))}


def _codes(payload: dict) -> list[str]:
    return [w["code"] for w in payload["warnings"]]


def _assert_delivered(payload: dict, folder: Path) -> None:
    assert Path(payload["output_dir"]).name == folder.name
    assert payload["result"]["delivery"]["outcome"] == "delivered"
    assert {Path(o["path"]).parent.name for o in payload["outputs"]} == {folder.name}


@posix
@pytest.mark.parametrize("first_to_finish", ["earlier", "later"])
def test_two_overlapping_runs_both_deliver(
    tmp_path: Path, keyed: tuple[Path, Path], first_to_finish: str
) -> None:
    root, yml = keyed
    earlier = _start(tmp_path, yml, "a").wait_ready()
    later = _start(tmp_path, yml, "b").wait_ready()
    if first_to_finish == "earlier":
        a, b = earlier.finish(), later.finish()
    else:
        b, a = later.finish(), earlier.finish()
    one, two = runs(root)
    _assert_delivered(a, one)
    _assert_delivered(b, two)
    assert latest(root) == two.name
    assert (root / "out" / "orders" / "current").readlink() == Path(two.name)
    assert _codes(a).count(CODE) == (1 if first_to_finish == "later" else 0)
    assert CODE not in _codes(b)
    assert _tables(one) == _tables(two) and len(_tables(one)) == 2
    assert litter(root) == []


@posix
def test_a_run_whose_stage_opens_after_a_later_run_delivered_is_not_the_latest(
    tmp_path: Path, keyed: tuple[Path, Path]
) -> None:
    root, yml = keyed
    earlier = _start(tmp_path, yml, "a", where="open").wait_ready()
    later = _start(tmp_path, yml, "b").wait_ready()
    later.finish()
    assert _codes(earlier.finish()).count(CODE) == 1
    one, two = runs(root)
    assert latest(root) == two.name and _tables(one) == _tables(two)


@posix
def test_eight_runs_at_once_all_deliver_what_a_single_run_delivers(
    tmp_path: Path, keyed: tuple[Path, Path]
) -> None:
    root, yml = keyed
    serial = _start(tmp_path, yml, "serial")
    serial.finish()
    (alone,) = runs(root)
    children = [_start(tmp_path, yml, f"r{i}") for i in range(8)]
    for child in children:
        child.wait_ready()
    for child in children:
        child.go.touch()
    payloads = [child.finish() for child in children]
    folders = runs(root)
    assert len(folders) == 9
    assert latest(root) == folders[-1].name
    assert (root / "out" / "orders" / "current").readlink() == Path(folders[-1].name)
    assert {Path(p["output_dir"]).name for p in payloads} == {f.name for f in folders[1:]}
    assert all(_tables(folder) == _tables(alone) for folder in folders)
    assert litter(root) == []
    fsck = subprocess.run(
        [sys.executable, "-m", "decoy", "library", "fsck"],
        cwd=root,
        env=_env(tmp_path),
        capture_output=True,
        text=True,
    )
    assert fsck.returncode == 0, fsck.stdout + fsck.stderr


# --- one run against a `LATEST` that already names a later run --------------------------------


def _later_run(root: Path) -> Path:
    """`LATEST` names a later run, and `current` still names an older one."""
    folder = root / "out" / "orders"
    (folder / LATER_ID).mkdir(parents=True)
    (folder / "LATEST").write_text(f"{LATER_ID}\n", encoding="utf-8")
    if os.name == "posix":
        (folder / "current").symlink_to("20200101T000000000000Z-00000000")
    return folder


@posix
def test_a_run_that_is_not_the_latest_repairs_current_and_keeps_latest(tmp_path: Path) -> None:
    root, yml = project(tmp_path)
    folder = _later_run(root)
    result = run(yml)
    assert result.exit_code == 0, result.output
    assert latest(root) == LATER_ID
    assert (folder / "current").readlink() == Path(LATER_ID)
    assert document(result)["delivery"]["outcome"] == "delivered"


@pytest.mark.parametrize("host", ["posix", "no lock"])
def test_the_summary_says_once_that_the_run_is_not_the_latest(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, host: str
) -> None:
    if host == "posix" and sys.platform == "win32":
        pytest.skip("the strict stage is POSIX only")
    if host == "no lock":
        monkeypatch.setattr(_pointer, "_pointer_supported", lambda: False)
    root, yml = project(tmp_path)
    _later_run(root)
    monkeypatch.chdir(root)  # the card cuts a long absolute path; from here it is relative
    result = run_flags(yml)
    assert result.exit_code == 0, result.output
    text = " ".join(result.output.split())
    assert text.count(CODE) == 1
    assert "Warnings: 1" in text
    assert re.search(rf"Latest +out/orders/{LATER_ID}", result.output)
    assert latest(root) == LATER_ID


@posix
def test_the_evidence_of_a_run_that_is_not_the_latest_is_published(tmp_path: Path) -> None:
    root, yml = project(tmp_path)
    _later_run(root)
    evidence = tmp_path / "ev.json"
    result = run(yml, "--evidence-out", str(evidence))
    assert result.exit_code == 0, result.output
    own = next(p for p in runs(root) if p.name != LATER_ID)
    assert own.name in evidence.read_text(encoding="utf-8")


@posix
def test_an_unconfirmed_bind_does_not_claim_that_latest_was_replaced(tmp_path: Path) -> None:
    from decoy_engine.publication import DeliveryStage

    root, yml = project(tmp_path)
    _later_run(root)
    real = DeliveryStage._settle

    def doubt(self, receipt, reconcile):
        from decoy_engine.publication import DeliveryReceipt

        doubtful = DeliveryReceipt("uncertain", "publication_commit_uncertain", superseded=True)
        return real(self, doubtful, reconcile)

    with mock.patch.object(DeliveryStage, "_settle", doubt):
        result = run_flags(yml)
    assert result.exit_code == 0, result.output
    assert "layout.folder_commit_uncertain" in result.output
    text = " ".join(result.output.split())
    assert "LATEST was replaced" not in text and "was delivered" not in text
    assert (root / "out" / "orders" / "current").readlink() == Path(LATER_ID)


@posix
def test_a_link_that_cannot_be_repaired_is_warned_about(tmp_path: Path) -> None:
    root, yml = project(tmp_path)
    _later_run(root)
    with mock.patch.object(_pointer, "read_latest", return_value=""):
        result = run_flags(yml)
    assert result.exit_code == 0, result.output
    assert "layout.latest_link_failed" in result.output


@pytest.mark.parametrize("name", ["posix", "nt"])
def test_the_latest_line_names_the_other_run_on_every_platform(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, name: str
) -> None:
    root = tmp_path / "proj"
    folder = _later_run(root)
    monkeypatch.setattr(_pointer, "os", mock.Mock(wraps=os))
    _pointer.os.name = name
    assert _pointer.latest_shown(folder, "20250101T000000000000Z-00000000") == folder / LATER_ID


@posix
def test_an_unconfirmed_swap_still_speaks_of_latest(tmp_path: Path) -> None:
    _root, yml = project(tmp_path)
    with uncertain_swap():
        result = run_flags(yml)
    assert result.exit_code == 0, result.output
    assert "layout.publication_commit_uncertain" in result.output
    assert CODE not in result.output


def test_the_delivery_waits_for_another_run_longer_than_the_other_locks() -> None:
    """The wait covers an overlapping run's hash, sync and bind of its whole output."""
    assert _pointer.DELIVERY_LOCK_TIMEOUT_S == 3600.0


@posix
def test_the_stage_is_opened_with_the_delivery_wait_and_the_one_order(tmp_path: Path) -> None:
    from decoy_engine.publication import DeliveryStage

    _root, yml = project(tmp_path)
    with mock.patch.object(DeliveryStage, "open", side_effect=DeliveryStage.open) as spy:
        assert run(yml).exit_code == 0
    assert spy.call_args.kwargs["lock_timeout_s"] == _pointer.DELIVERY_LOCK_TIMEOUT_S
    own = spy.call_args.args[2]
    names_later = spy.call_args.kwargs["names_later"]
    assert [names_later(v) for v in (LATER_ID, own, "20200101T000000000000Z-00000000", "x")] == [
        True,
        False,
        False,
        None,
    ]


@pytest.mark.parametrize("name", [CODE, "overlapping-runs"])
def test_explain_knows_the_code_and_the_topic(name: str) -> None:
    result = CliRunner().invoke(app, ["explain", name])
    assert result.exit_code == 0, result.output
    assert "LATEST" in result.output


@posix
def test_a_latest_that_is_no_run_id_refuses_and_does_not_blame_a_run(tmp_path: Path) -> None:
    root, yml = project(tmp_path)
    real = _delivery.DeliverySink.deliver

    def someone_edits_latest(self, decision, ledger):
        (root / "out" / "orders" / "LATEST").write_text("notes\n", encoding="utf-8")
        return real(self, decision, ledger)

    with mock.patch.object(_delivery.DeliverySink, "deliver", someone_edits_latest):
        result = run_flags(yml)
    assert result.exit_code == 3, result.output
    text = " ".join(result.output.split())
    assert f"({CODE}); LATEST was changed by something other than a Decoy run." in text
    assert latest(root) == "notes"
