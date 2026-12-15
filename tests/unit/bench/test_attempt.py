"""AT-9 and AT-5 (CLI half) of PERF-GUIDE: the attempt lifecycle and the provisional entry.

The delivered-path cases (B16) read a real result of the installed dev CLI at 1k rows, edited one
field at a time. The lifecycle cases replay that real result through a fake launcher, so each run
takes milliseconds and the exit paths (refused, runtime, interrupt) can be forced.
"""

from __future__ import annotations

import dataclasses
import json
import os
import shutil
import subprocess
import sys
import textwrap
from pathlib import Path

import pyarrow.parquet as pq
import pytest
from scripts.bench import _attempt as at
from scripts.bench import _guard
from scripts.bench import _supervise as sup
from scripts.bench import fixtures as fx
from scripts.bench import run as bench_run
from scripts.bench import scenarios as sc

ROWS = sc.SUBSET_1K_ROWS
KEY_HEX = "ab" * sc.KEY_BYTES
KEY = {"campaign": "c1", "scenario": "MASK", "size": "1k", "cls": "Small", "host": "h1"}
MARKER = "pgmark424242"
GOOD_FACT = "ab" * 32


def pass_all(folder, context):
    """A stub guard that passes every required check of the scenario."""
    return at.GuardOutcome(dict.fromkeys(sc.REQUIRED_CHECKS[context.scenario], True))


def _context(scenario="MASK"):
    return at.AttemptContext(scenario, ROWS, Path(), Path("p.decoy"))


# --- a real result at 1k rows -----------------------------------------------------------------


@pytest.fixture(scope="module")
def fixture_dir(tmp_path_factory):
    return fx.write_fixture(tmp_path_factory.mktemp("fx"), ("customers",), ROWS)


@pytest.fixture(scope="module")
def canned(tmp_path_factory, fixture_dir):
    """One real `decoy run --out-dir out` in its own folder: result.json and out/customers.parquet."""
    folder = tmp_path_factory.mktemp("real")
    (folder / "out").mkdir()
    text = sc.render_pipeline("MASK", src=fixture_dir, out=Path(), rows=ROWS)
    pipeline = folder / "pipeline.decoy"
    pipeline.write_text(text)
    env = {"PATH": os.environ["PATH"], "HOME": str(folder), sc.KEY_ENV: KEY_HEX}
    cmd = [sys.executable, "-m", "decoy", *at.run_arguments("MASK", pipeline), "--no-native"]
    done = subprocess.run(cmd, env=env, cwd=folder, capture_output=True, text=True, timeout=300)
    assert done.returncode == 0, done.stderr[-400:]
    return folder


def _copy(canned: Path, tmp: Path, edit=None) -> tuple[Path, Path]:
    """A private copy of the real run; `edit` changes the result document before it is saved."""
    folder = tmp / "inv"
    shutil.copytree(canned, folder)
    result = folder / "result.json"
    doc = json.loads(result.read_text())
    if edit:
        edit(doc)
    result.write_text(json.dumps(doc))
    return result, folder / "out"


def _table(doc):
    return doc["tables"][0]


def test_the_real_result_reads(canned, tmp_path):
    result, out = _copy(canned, tmp_path)
    facts = at.read_result(result, out, ["customers"])
    assert facts["delivered"]["customers"]["rows"] == ROWS
    assert facts["delivered"]["customers"]["bytes"] == (out / "customers.parquet").stat().st_size
    assert facts["invocation_id"] and facts["cli_version"] and facts["engine_version"]


def test_rows_out_null_with_a_correct_file_passes(canned, tmp_path):
    def edit(doc):
        _table(doc)["rows_out"] = None

    result, out = _copy(canned, tmp_path, edit)
    assert at.read_result(result, out, ["customers"])["delivered"]["customers"]["rows"] == ROWS


def test_rows_come_from_the_file_not_from_rows_out(canned, tmp_path):
    def edit(doc):
        _table(doc)["rows_out"] = 7

    result, out = _copy(canned, tmp_path, edit)
    assert at.read_result(result, out, ["customers"])["delivered"]["customers"]["rows"] == ROWS


def _outside(doc):
    _table(doc)["delivery"]["output"] = "../escape.parquet"


def _absolute(doc):
    _table(doc)["delivery"]["output"] = str(doc["_abs"])


def _null_output(doc):
    _table(doc)["delivery"]["output"] = None


def _withheld(doc):
    _table(doc)["delivery"]["state"] = "withheld"


def _none_state(doc):
    _table(doc)["delivery"]["state"] = "none"


def _missing_file(doc):
    _table(doc)["delivery"]["output"] = "absent.parquet"


def _no_tables(doc):
    doc["tables"] = []


def _major_two(doc):
    doc["schema"] = doc["schema"].replace("v1", "v2")


def _failed_status(doc):
    doc["status"] = "failed"


def _cancelled_status(doc):
    doc["status"] = "cancelled"


def _failed_exit(doc):
    doc["exit_code"] = 3


@pytest.mark.parametrize(
    "edit",
    [
        _null_output,
        _withheld,
        _none_state,
        _outside,
        _absolute,
        _missing_file,
        _no_tables,
        _major_two,
        _failed_exit,
        _failed_status,
        _cancelled_status,
    ],
)
def test_an_unusable_result_is_refused(canned, tmp_path, edit):
    absolute = tmp_path / "abs.parquet"

    def with_abs(doc):
        doc["_abs"] = absolute
        edit(doc)
        del doc["_abs"]

    result, out = _copy(canned, tmp_path, with_abs)
    # Real Parquet files exist outside `out`, so only the containment rule can refuse them.
    shutil.copy(out / "customers.parquet", out.parent / "escape.parquet")
    shutil.copy(out / "customers.parquet", absolute)
    with pytest.raises(at.ResultUnusable, match="result unusable"):
        at.read_result(result, out, ["customers"])


def test_an_output_that_leaves_out_dir_through_a_link_is_refused(canned, tmp_path):
    # The result type already refuses `..` and absolute names; a link inside `out` is what is left.
    def edit(doc):
        _table(doc)["delivery"]["output"] = "link/customers.parquet"

    result, out = _copy(canned, tmp_path, edit)
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    shutil.copy(out / "customers.parquet", elsewhere / "customers.parquet")
    (out / "link").symlink_to(elsewhere)
    with pytest.raises(at.ResultUnusable):
        at.read_result(result, out, ["customers"])


def test_a_missing_or_garbled_result_is_unusable(canned, tmp_path):
    result, out = _copy(canned, tmp_path)
    result.write_text("{not json")
    with pytest.raises(at.ResultUnusable):
        at.read_result(result, out, ["customers"])
    result.unlink()
    with pytest.raises(at.ResultUnusable):
        at.read_result(result, out, ["customers"])


def test_a_delivered_file_that_is_not_parquet_is_unusable(canned, tmp_path):
    result, out = _copy(canned, tmp_path)
    (out / "customers.parquet").write_text("not parquet")
    with pytest.raises(at.ResultUnusable):
        at.read_result(result, out, ["customers"])


# --- the lifecycle, with a fake launcher that replays the real result -------------------------

_FAKE = """\
import json, os, shutil, sys
from pathlib import Path
CANNED = Path({canned!r})
RECORDS = Path({records!r})
argv = sys.argv[1:]
if "validate" in argv:
    {validate}
assert os.environ.get({key_env!r}), "no mask key"
snap = Path({snap!r})
if not snap.exists():
    snap.write_text(",".join(sorted(p.name for p in RECORDS.iterdir())))
{run}
shutil.copy(CANNED / "result.json", "result.json")
shutil.copytree(CANNED / "out", "out", dirs_exist_ok=True)
print(json.dumps({{"resources": {{}}}}))
"""


def _launcher(tmp, canned, *, validate="sys.exit(0)", run="pass") -> list[str]:
    script = tmp / "fake.py"
    records = tmp / "records" / "c1" / "MASK" / "1k" / "Small" / "h1"
    body = _FAKE.format(
        canned=str(canned),
        records=str(records),
        validate=validate,
        run=textwrap.indent(textwrap.dedent(run), ""),
        key_env=sc.KEY_ENV,
        snap=str(tmp / "snapshot.txt"),
    )
    script.write_text(body)
    return [sys.executable, str(script)]


def _attempt(tmp, canned, fixture_dir, launcher, **kwargs):
    return at.run_attempt(
        tmp / "records",
        KEY,
        fixture_dir=fixture_dir,
        scratch=tmp / "scratch" / "attempt",
        launcher=launcher,
        commit="deadbeef",
        provisional=kwargs.pop("provisional", True),
        rows=ROWS,
        check=kwargs.pop("check", pass_all),
        **kwargs,
    )


def _cell(tmp) -> Path:
    return at.cell_folder(tmp / "records", KEY)


def test_a_clean_attempt_writes_start_then_commands_then_attempt(tmp_path, canned, fixture_dir):
    (tmp_path / "scratch").mkdir()
    launcher = _launcher(tmp_path, canned)
    doc = _attempt(tmp_path, canned, fixture_dir, launcher, timed_runs=2)
    assert doc["state"] == "ok" and doc["reason"] is None
    assert [i["kind"] for i in doc["invocations"]] == ["warmup", "timed", "timed"]
    assert all(i["delivered"]["customers"]["rows"] == ROWS for i in doc["invocations"])
    # At the first run the cell folder held the first two records and not the last one.
    assert (tmp_path / "snapshot.txt").read_text() == "commands.txt,started.json"
    assert sorted(p.name for p in _cell(tmp_path).iterdir()) == [
        "attempt.json",
        "commands.txt",
        "started.json",
    ]
    assert json.loads((_cell(tmp_path) / "attempt.json").read_text()) == doc
    assert not (tmp_path / "scratch" / "attempt").exists()  # scratch removed


def test_each_invocation_has_its_own_folder_and_a_fresh_result(tmp_path, canned, fixture_dir):
    (tmp_path / "scratch").mkdir()
    seen = tmp_path / "cwds.txt"
    run = f"with open({str(seen)!r}, 'a') as f:\n    f.write(os.getcwd() + chr(10))\n"
    launcher = _launcher(tmp_path, canned, run=run)
    _attempt(tmp_path, canned, fixture_dir, launcher, timed_runs=2)
    folders = seen.read_text().split()
    assert [Path(f).name for f in folders] == ["inv-0", "inv-1", "inv-2"]


def test_a_second_start_for_the_same_cell_key_is_refused(tmp_path):
    at.start_attempt(tmp_path, KEY, commit="a")
    with pytest.raises(at.AttemptRefused, match="one attempt per cell key"):
        at.start_attempt(tmp_path, KEY, commit="b")
    assert json.loads((at.cell_folder(tmp_path, KEY) / "started.json").read_text())["commit"] == "a"


def test_the_attempt_record_says_provisional(tmp_path, canned, fixture_dir):  # AT-5, CLI half
    (tmp_path / "scratch").mkdir()
    doc = _attempt(tmp_path, canned, fixture_dir, _launcher(tmp_path, canned), timed_runs=1)
    assert doc["provisional"] is True


def test_an_interrupt_leaves_started_and_commands_but_no_attempt(
    tmp_path, canned, fixture_dir, monkeypatch
):
    (tmp_path / "scratch").mkdir()
    real = sup.supervise
    calls = []

    def interrupt(argv, **kw):
        calls.append(argv)
        if len(calls) == 2:  # validate passes, the warmup is cut off
            raise KeyboardInterrupt
        return real(argv, **kw)

    monkeypatch.setattr(sup, "supervise", interrupt)
    with pytest.raises(KeyboardInterrupt):
        _attempt(tmp_path, canned, fixture_dir, _launcher(tmp_path, canned))
    assert sorted(p.name for p in _cell(tmp_path).iterdir()) == ["commands.txt", "started.json"]
    assert not (tmp_path / "scratch" / "attempt").exists()


@pytest.mark.parametrize(
    ("run", "state", "reason"),
    [
        ("sys.exit(3)", "not_measured", "runtime error"),
        ("sys.exit(5)", "refused", sup.CODE_UNAVAILABLE),
        ("sys.exit(1)", "not_measured", "refused to start (usage error)"),
        ("sys.exit(9)", "not_measured", "unknown exit"),
    ],
)
def test_failed_runs_keep_neither_output_nor_key(
    tmp_path, canned, fixture_dir, capsys, run, state, reason
):
    (tmp_path / "scratch").mkdir()
    noisy = f"print({MARKER!r}); print(os.environ[{sc.KEY_ENV!r}], file=sys.stderr)\n{run}\n"
    launcher = _launcher(tmp_path, canned, run=noisy)
    doc = _attempt(tmp_path, canned, fixture_dir, launcher, mask_key=KEY_HEX)
    assert (doc["state"], doc["reason"]) == (state, reason)
    assert [i["kind"] for i in doc["invocations"]] == ["warmup"]  # the rest are not run
    seen = capsys.readouterr()
    texts = [seen.out, seen.err] + [p.read_text() for p in _cell(tmp_path).iterdir()]
    assert not any(MARKER in t or KEY_HEX in t for t in texts)


def test_a_validate_refusal_ends_the_attempt_before_any_run(tmp_path, canned, fixture_dir):
    (tmp_path / "scratch").mkdir()
    launcher = _launcher(tmp_path, canned, validate="sys.exit(5)")
    doc = _attempt(tmp_path, canned, fixture_dir, launcher)
    assert (doc["state"], doc["invocations"]) == ("refused", [])


def test_a_failed_class_check_refuses_before_any_command(tmp_path, canned, fixture_dir):
    (tmp_path / "scratch").mkdir()
    launcher = _launcher(tmp_path, canned)
    doc = _attempt(tmp_path, canned, fixture_dir, launcher, class_failures=["cpus"])
    assert (doc["state"], doc["reason"]) == ("refused", "class check: cpus")
    assert not (_cell(tmp_path) / "commands.txt").exists()


def test_a_changed_fixture_refuses_before_timing(tmp_path, canned, fixture_dir):
    (tmp_path / "scratch").mkdir()
    other = tmp_path / "other"
    shutil.copytree(fixture_dir, other)
    (other / "customers.parquet").write_bytes(b"changed")
    doc = _attempt(tmp_path, canned, other, _launcher(tmp_path, canned))
    assert (doc["state"], doc["reason"]) == ("refused", "fixture differs from its pins")


def test_a_result_path_that_exists_before_spawn_is_refused(tmp_path):
    (tmp_path / "result.json").write_text("{}")
    with pytest.raises(at.AttemptRefused):
        at.run_invocation(
            "timed", tmp_path, [sys.executable, "-c", "0"], {}, ["customers"],
            timeout_s=5, check=pass_all, context=_context(),
        )  # fmt: skip


def test_a_failed_resource_check_or_guard_stops_the_attempt(tmp_path, canned, fixture_dir):
    (tmp_path / "scratch").mkdir()
    launcher = _launcher(tmp_path, canned)
    doc = _attempt(
        tmp_path, canned, fixture_dir, launcher, resource_check=lambda r: ["threads_class"]
    )
    assert doc["reason"] == "class check: threads_class" and len(doc["invocations"]) == 1
    shutil.rmtree(tmp_path / "records")
    doc = _attempt(
        tmp_path, canned, fixture_dir, launcher,
        check=lambda f, c: at.GuardOutcome({**pass_all(f, c).checks, "rows": False}),
    )  # fmt: skip
    assert doc["reason"] == "guard failed: rows"


def test_an_existing_scratch_folder_is_refused_and_left_alone(tmp_path, canned, fixture_dir):
    scratch = tmp_path / "scratch" / "attempt"
    scratch.mkdir(parents=True)
    (scratch / "theirs.txt").write_text("another attempt")
    with pytest.raises(FileExistsError):
        _attempt(tmp_path, canned, fixture_dir, _launcher(tmp_path, canned))
    assert (scratch / "theirs.txt").read_text() == "another attempt"


@pytest.mark.parametrize("held", ["out", "attempt"])  # one invocation's output, or the scratch
def test_no_completion_record_when_cleanup_fails(tmp_path, canned, fixture_dir, monkeypatch, held):
    (tmp_path / "scratch").mkdir()
    real = shutil.rmtree

    def refuse(path, *args, **kwargs):
        if Path(path).name != held:
            return real(path, *args, **kwargs)
        raise PermissionError("held")

    monkeypatch.setattr(at.shutil, "rmtree", refuse)
    with pytest.raises(at.CleanupFailed, match="cleanup failed"):
        _attempt(tmp_path, canned, fixture_dir, _launcher(tmp_path, canned), timed_runs=1)
    assert sorted(p.name for p in _cell(tmp_path).iterdir()) == ["commands.txt", "started.json"]
    monkeypatch.setattr(at.shutil, "rmtree", real)


def test_an_interrupted_probe_leaves_no_scratch(tmp_path, fixture_dir, monkeypatch):
    made = []
    real = bench_run.tempfile.mkdtemp

    def record(*args, **kwargs):
        made.append(real(*args, **kwargs))
        return made[-1]

    def interrupt(*args, **kwargs):
        raise KeyboardInterrupt

    monkeypatch.setattr(bench_run.tempfile, "mkdtemp", record)
    monkeypatch.setattr(bench_run._limits, "bundle_values", interrupt)
    monkeypatch.setitem(
        sc.SCENARIOS, "MASK", dataclasses.replace(sc.SCENARIOS["MASK"], sizes=("1k",))
    )
    with pytest.raises(KeyboardInterrupt):
        bench_run.main(
            ["--provisional", "--decoy", "x", "--cell", "MASK/1k", "--class", "Small",
             "--records", str(tmp_path / "records"), "--fixtures", str(fixture_dir.parent)]
        )  # fmt: skip
    assert made and not Path(made[0]).exists()


# --- the provisional entry ---------------------------------------------------------------------


def test_the_provisional_entry_writes_a_provisional_record(
    tmp_path, canned, fixture_dir, monkeypatch
):
    monkeypatch.setitem(
        sc.SCENARIOS, "MASK", dataclasses.replace(sc.SCENARIOS["MASK"], sizes=("1k",))
    )
    launcher = " ".join(_launcher(tmp_path, canned))
    code = bench_run.main(
        [
            "--provisional",
            "--decoy",
            launcher,
            "--cell",
            "MASK/1k",
            "--class",
            "Small",
            "--campaign",
            "c1",
            "--host",
            "h1",
            "--records",
            str(tmp_path / "records"),
            "--fixtures",
            str(fixture_dir.parent),
        ]
    )
    doc = json.loads((_cell(tmp_path) / "attempt.json").read_text())
    assert doc["provisional"] is True
    assert code == (0 if doc["state"] == "ok" else 1)
    # Run twice: the second start for the same cell key is refused with exit 2.
    assert bench_run.main(
        ["--provisional", "--decoy", launcher, "--cell", "MASK/1k", "--class", "Small",
         "--campaign", "c1", "--host", "h1", "--records", str(tmp_path / "records"),
         "--fixtures", str(fixture_dir.parent)]
    ) == 2  # fmt: skip


def test_the_entry_needs_one_mode():
    with pytest.raises(SystemExit):
        bench_run.build_parser().parse_args(
            ["--decoy", "x", "--cell", "MASK/1M", "--class", "Small"]
        )


def test_the_rows_of_the_real_file_are_what_pyarrow_counts(canned):
    assert pq.ParquetFile(canned / "out" / "customers.parquet").metadata.num_rows == ROWS


# --- the guard hook: fail closed, facts allowlist, no unguarded attempt (S3b) ------------------


def test_run_attempt_without_a_guard_is_a_type_error(tmp_path, fixture_dir):
    with pytest.raises(TypeError):
        at.run_attempt(
            tmp_path / "records", KEY, fixture_dir=fixture_dir, scratch=tmp_path / "s",
            launcher=["x"], commit="c", provisional=True, rows=ROWS,
        )  # fmt: skip
    assert not (tmp_path / "records").exists()


def _guarded(tmp_path, canned, fixture_dir, check):
    (tmp_path / "scratch").mkdir()
    return _attempt(
        tmp_path, canned, fixture_dir, _launcher(tmp_path, canned), timed_runs=1, check=check
    )


def test_a_missing_required_check_is_not_measured(tmp_path, canned, fixture_dir):
    def omit(folder, context):
        checks = dict(pass_all(folder, context).checks)
        del checks["column_predicates"]
        return at.GuardOutcome(checks)

    doc = _guarded(tmp_path, canned, fixture_dir, omit)
    assert doc["state"] == "not_measured"
    assert doc["reason"] == "required check column_predicates missing"


def test_a_failed_required_check_names_its_id(tmp_path, canned, fixture_dir):
    def fail(folder, context):
        return at.GuardOutcome({**pass_all(folder, context).checks, "schema": False})

    assert _guarded(tmp_path, canned, fixture_dir, fail)["reason"] == "guard failed: schema"


@pytest.mark.parametrize(
    "facts",
    [
        {"other": GOOD_FACT},
        {"config_sha256": "AB" * 32},
        {"config_sha256": "ab"},
        {"subset_digest": 5},
    ],
)
def test_a_fact_outside_the_allowlist_or_not_64_hex_fails(tmp_path, canned, fixture_dir, facts):
    def guard(folder, context):
        return at.GuardOutcome(pass_all(folder, context).checks, facts)

    assert _guarded(tmp_path, canned, fixture_dir, guard)["reason"] == "guard failed: facts"


def test_allowed_facts_reach_the_record_and_earlier_ids_reach_the_context(
    tmp_path, canned, fixture_dir
):
    seen = []

    def guard(folder, context):
        seen.append(context.seen_ids)
        return at.GuardOutcome(
            pass_all(folder, context).checks,
            {"config_sha256": GOOD_FACT, "subset_digest": GOOD_FACT},
        )

    (tmp_path / "scratch").mkdir()
    doc = _attempt(
        tmp_path, canned, fixture_dir, _launcher(tmp_path, canned), timed_runs=1, check=guard
    )
    assert doc["invocations"][0]["facts"] == {
        "config_sha256": GOOD_FACT,
        "subset_digest": GOOD_FACT,
    }
    assert seen[0] == () and len(seen[1]) == 1


def test_a_guard_that_raises_records_fixed_text_only(tmp_path, canned, fixture_dir, capsys):
    def boom(folder, context):
        raise ValueError(MARKER)

    doc = _guarded(tmp_path, canned, fixture_dir, boom)
    assert doc["reason"] == "guard failed: guard"
    seen = capsys.readouterr()
    texts = [seen.out, seen.err] + [p.read_text() for p in _cell(tmp_path).iterdir()]
    assert not any(MARKER in t for t in texts)


def test_a_check_that_raises_leaves_no_value_in_records_or_terminal(
    tmp_path, canned, fixture_dir, capsys, monkeypatch
):
    def boom(session):
        raise ValueError(MARKER)

    monkeypatch.setitem(_guard.CHECKS, "rows", boom)
    doc = _guarded(tmp_path, canned, fixture_dir, _guard.make_check("MASK"))
    assert doc["reason"] == "guard failed: rows"
    seen = capsys.readouterr()
    texts = [seen.out, seen.err] + [p.read_text() for p in _cell(tmp_path).iterdir()]
    assert not any(MARKER in t for t in texts)


def test_the_real_guard_passes_a_real_run_and_refuses_a_reused_invocation_id(
    tmp_path, canned, fixture_dir
):
    # The fake launcher replays one result, so the timed run repeats the warmup's id.
    (tmp_path / "scratch").mkdir()
    doc = _attempt(
        tmp_path, canned, fixture_dir, _launcher(tmp_path, canned),
        timed_runs=1, check=_guard.make_check("MASK"),
    )  # fmt: skip
    warmup, timed = doc["invocations"]
    assert warmup["state"] == "ok" and set(warmup["checks"]) == set(sc.REQUIRED_CHECKS["MASK"])
    assert all(warmup["checks"].values()) and len(warmup["facts"]["config_sha256"]) == 64
    assert (timed["state"], timed["reason"]) == ("not_measured", "guard failed: result_doc")


# --- the shared setup and the checks' temp budget (S3c) -----------------------------------------


def test_the_checks_temp_folder_is_part_of_the_disk_check(tmp_path, fixture_dir, monkeypatch):
    budget = dict(sc.disk_budget("MASK", ROWS))
    needs = []
    monkeypatch.setattr(at.fixtures, "check_disk", needs.extend)
    assert at._preflight(KEY, fixture_dir, tmp_path / "s", ROWS, []) is None
    assert sorted(n.bytes for n in needs) == sorted([budget["output"], budget["check_temp"]])
    monkeypatch.undo()
    monkeypatch.setattr(sc, "disk_budget", lambda *a: {**budget, "check_temp": 2**62})
    assert at._preflight(KEY, fixture_dir, tmp_path / "s", ROWS, []) == "disk short"


def test_the_setup_is_one_helper_and_run_attempt_uses_it(
    tmp_path, canned, fixture_dir, monkeypatch
):
    (tmp_path / "scratch").mkdir()
    calls = []
    real = at.prepared_attempt

    def spy(*args, **kwargs):
        calls.append(kwargs["scratch"])
        return real(*args, **kwargs)

    monkeypatch.setattr(at, "prepared_attempt", spy)
    _attempt(tmp_path, canned, fixture_dir, _launcher(tmp_path, canned), timed_runs=1)
    assert calls == [tmp_path / "scratch" / "attempt"]


def test_the_setup_removes_its_scratch_on_every_exit(tmp_path, fixture_dir):
    scratch = tmp_path / "scratch"
    with at.prepared_attempt(
        KEY, fixture_dir=fixture_dir, scratch=scratch, launcher=["x"], rows=ROWS
    ) as ready:
        assert ready.refusal is None and ready.pipeline.is_file() and scratch.is_dir()
    assert not scratch.exists()
    with pytest.raises(KeyError):
        with at.prepared_attempt(
            KEY, fixture_dir=fixture_dir, scratch=scratch, launcher=["x"], rows=ROWS
        ):
            raise KeyError
    assert not scratch.exists()
