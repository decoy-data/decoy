"""The scenario list of the run boundary corpus, and the recorder that turns one into a record.

A scenario names a project shape, a command and the optional parts of its record. Its witness is
an assertion on the record that holds on main: it shows the scenario reaches the path it is
named for, so a later diff in the record means something. Scenarios are added by tests-only
changes (see `budgets.toml`).
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest

from tests.e2e.run_boundary import _harness as h
from tests.e2e.run_boundary._project import DATA, PIPELINE, Shape

RECORD_DIR = Path(__file__).parent / "records"
DECOY_FILE = PIPELINE.with_suffix(".decoy")
STAGE_FILES = (".decoy-publication-stage", "_decoy_publication.json")
Witness = Callable[[dict[str, Any]], None]
Setup = Callable[[h.Session], None]


@dataclass(frozen=True)
class Scenario:
    """One recorded command. `fields` adds optional parts: `stdout_text`, `stderr_text`,
    `evidence` and `progress_events`; the `--json` document is recorded whenever the command
    printed one."""

    name: str
    shape: Shape
    args: tuple[str, ...]
    witness: Witness
    fields: frozenset[str] = frozenset()
    pipeline: Path = PIPELINE
    setup: Setup | None = None
    card_args: tuple[str, ...] | None = None  # a human-mode run first, recorded as stdout_text


# --- witnesses ----------------------------------------------------------------------------


def _csv_files(record: dict[str, Any]) -> list[str]:
    return sorted(k for k in record["tree"] if k.endswith(".csv"))


def _delivered(count: int) -> Witness:
    def check(record: dict[str, Any]) -> None:
        assert record["exit_code"] == 0, record["json"]
        assert len(_csv_files(record)) == count

    return check


def _plain(count: int) -> Witness:
    def check(record: dict[str, Any]) -> None:
        _delivered(count)(record)
        assert record["json"]["result"]["route"]["chunked"] is False
        assert not record["json"]["native_route"]["label"].startswith("chunked")

    return check


def _chunked(count: int) -> Witness:
    def check(record: dict[str, Any]) -> None:
        _delivered(count)(record)
        route = record["json"]["result"]["route"]
        assert route["chunked"] is True and route["execution_mode"] == "chunked"
        assert record["json"]["native_route"]["label"].startswith("chunked (")

    return check


def _fails_without_delivery(latest: str, earlier_runs: int) -> Witness:
    """The run failed at run time and added no file: the tree holds the files of the runs before it."""

    def check(record: dict[str, Any]) -> None:
        assert record["exit_code"] == 3, record["json"]
        assert record["json"]["result"]["failure"]["category"] == "runtime"
        folders = {k.split("/")[2] for k in _csv_files(record)}
        assert len(folders) == earlier_runs, "a failed run delivered a file"
        stage = [k for k in record["tree"] if k.rsplit("/", 1)[-1] in STAGE_FILES]
        assert len(stage) == len(STAGE_FILES) * earlier_runs, "a failed run left a stage file"
        assert record["latest"] == latest

    return check


def _fk_witness(record: dict[str, Any]) -> None:
    _chunked(2)(record)
    codes = {w["code"] for w in record["json"]["warnings"]}
    # No relationship check runs: each table is its own unit of the split.
    assert "chunked_key_check_not_run" in codes
    mask = [e for e in record["progress_events"] if e.startswith("phase:mask:start")]
    assert mask == ["phase:mask:start:customers", "phase:mask:start:orders"]


def _refused(code: str | None, word: str) -> Witness:
    def check(record: dict[str, Any]) -> None:
        assert record["exit_code"] == 1
        assert not record["tree"], "a refused run wrote a file"
        if code is not None:
            assert code in {m["code"] for m in record["json"]["messages"]}
        else:
            error = (record["json"] or {}).get("error", "")
            assert word in " ".join([error, *record.get("stderr_text", [])])

    return check


def _progress_witness(record: dict[str, Any]) -> None:
    _chunked(3)(record)
    events = record["progress_events"]
    for table in ("t1", "t2", "t3"):
        assert events.count(f"phase:mask:start:{table}") == 1
        assert events.count(f"phase:mask:finish:{table}") == 1
    assert len([e for e in events if e.startswith("phase:mask:start")]) == 3


def _evidence_witness(record: dict[str, Any]) -> None:
    assert record["exit_code"] == 0, record["json"]
    fields = record["evidence"]["fields"]
    assert fields["pipeline_fingerprint"], "no pipeline_fingerprint"
    assert fields["input_fingerprints"] and fields["output_fingerprints"]


def _explain_witness(record: dict[str, Any]) -> None:
    assert record["exit_code"] == 0
    assert any(line.startswith("Execution plan (not run)") for line in record["stdout_text"])
    assert record["tree"] == {}, "a plan wrote a file"
    assert record["latest"] == "absent"


def _decline_witness(record: dict[str, Any]) -> None:
    assert record["exit_code"] == 0, record["stderr_text"]
    assert any(line.startswith("Route ") for line in record["stdout_text"])
    assert "declines" not in record["json"]["native_route"], "SR-C1 has landed: re-record"


# --- setups -------------------------------------------------------------------------------


def _then_corrupt(table: str) -> Setup:
    """Run once cleanly, then put a value that fpe cannot encrypt in one source."""

    def setup(session: h.Session) -> None:
        first = session.invoke(["run", str(PIPELINE), "--chunked", "--json"])
        assert first.exit_code == 0, first.stdout[:300]
        from tests.e2e.run_boundary._project import BAD_ROWS

        (session.root / DATA / f"{table}.csv").write_text(BAD_ROWS, encoding="utf-8")

    return setup


def _to_decoy_file(session: h.Session) -> None:
    """Convert the YAML pipeline to a `.decoy` file and remove the YAML."""
    done = session.invoke(["convert", str(PIPELINE), "-o", str(DECOY_FILE)])
    assert done.exit_code == 0, done.stderr[:300]
    (session.root / PIPELINE).unlink()
    session.runs = 0  # the converted file is set-up, not a run: numbering restarts


SCENARIOS: tuple[Scenario, ...] = (
    Scenario("plain_one_table", Shape(), ("--json",), _plain(1)),
    Scenario("plain_three_tables", Shape(tables=3), ("--json",), _plain(3)),
    Scenario(
        "plain_three_tables_one_fails",
        Shape(tables=3, fpe_table=2, bad_table=2),
        ("--json",),
        _fails_without_delivery("absent", 0),
    ),
    Scenario("chunked_three_tables", Shape(tables=3), ("--chunked", "--json"), _chunked(3)),
    Scenario(
        "chunked_fk_parent_child",
        Shape(fk=True),
        ("--chunked", "--json"),
        _fk_witness,
        fields=frozenset({"progress_events"}),
    ),
    Scenario(
        "chunked_one_table_fails",
        Shape(tables=3, fpe_table=2),
        ("--chunked", "--json"),
        _fails_without_delivery("unchanged", 1),
        setup=_then_corrupt("t2"),
    ),
    Scenario(
        "chunked_explain_plan",
        Shape(tables=3),
        ("--chunked", "--explain-plan"),
        _explain_witness,
        fields=frozenset({"stdout_text"}),
    ),
    Scenario(
        "fixed_out_dir",
        Shape(tables=2),
        ("--out-dir", "fixed", "--json"),
        lambda r: (_delivered(2)(r), _fixed(r)),
    ),
    Scenario(
        "evidence_yaml",
        Shape(),
        ("--evidence-out", "ev.json", "--json"),
        _evidence_witness,
        fields=frozenset({"evidence"}),
    ),
    Scenario(
        "evidence_decoy",
        Shape(),
        ("--evidence-out", "ev.json", "--json"),
        _evidence_witness,
        fields=frozenset({"evidence"}),
        pipeline=DECOY_FILE,
        setup=_to_decoy_file,
    ),
    Scenario(
        "s3_target_refused",
        Shape(s3="target"),
        ("--json",),
        _refused(None, "cannot run through"),
        fields=frozenset({"stderr_text"}),
    ),
    Scenario(
        "s3_source_refused",
        Shape(s3="source"),
        (),
        _refused(None, "cannot run through"),
        fields=frozenset({"stderr_text"}),
    ),
    Scenario(
        "two_tables_one_target_refused",
        Shape(tables=2, shared_target=True),
        ("--json",),
        _refused("target_shared_destination", ""),
    ),
    Scenario(
        "chunked_progress_events",
        Shape(tables=3),
        ("--chunked", "--json"),
        _progress_witness,
        fields=frozenset({"progress_events"}),
    ),
    Scenario(
        "route_decline_shown",
        Shape(shuffle=True),
        ("--json",),
        _decline_witness,
        fields=frozenset({"stdout_text"}),
        card_args=(),
    ),
    Scenario(
        "shuffle_explain_plan",
        Shape(shuffle=True),
        ("--explain-plan",),
        _explain_witness,
        fields=frozenset({"stdout_text"}),
    ),
)


def _fixed(record: dict[str, Any]) -> None:
    assert all(k.startswith("fixed/") for k in _csv_files(record)), "a run folder was made"
    assert not [k for k in record["tree"] if k.startswith("out/")]


def dump(record: dict[str, Any]) -> str:
    """The one text form of a record on file."""
    return json.dumps(record, indent=2, sort_keys=True) + "\n"


# --- the recorder -------------------------------------------------------------------------


def _document(cap: h.Capture, root: Path) -> object:
    parsed = h.parse_json(cap.stdout)
    return None if parsed is None else h.normalize(parsed, root)


def record_scenario(
    scenario: Scenario, base: Path, monkeypatch: pytest.MonkeyPatch
) -> dict[str, Any]:
    """Run the scenario in a scratch project under `base` and return its record."""
    session = h.make_session(base, scenario.shape, monkeypatch)
    if scenario.setup is not None:
        scenario.setup(session)
    root = session.root
    pipeline = str(scenario.pipeline)
    card: h.Capture | None = None
    if scenario.card_args is not None:
        card = session.invoke(["run", pipeline, *scenario.card_args])
    wants = scenario.fields
    before = h.read_latest(root)  # right before the measured command
    cap = session.invoke(
        ["run", pipeline, *scenario.args], record_progress="progress_events" in wants
    )
    out: dict[str, Any] = {
        "scenario": scenario.name,
        "exit_code": cap.exit_code,
        "json": _document(cap, root),
        "stderr_codes": h.stderr_codes(cap.stderr),
        "tree": h.tree(root, ("out", "fixed")),
        "latest": h.latest_state(before, h.read_latest(root), session.last_run_id),
    }
    if "stdout_text" in wants:
        out["stdout_text"] = h.human_text((card or cap).stdout, root)
    if "stderr_text" in wants:
        out["stderr_text"] = h.human_text(cap.stderr, root)
    if "evidence" in wants and (root / "ev.json").is_file():
        out["evidence"] = h.project_evidence(root / "ev.json", root)
    if "progress_events" in wants:
        out["progress_events"] = cap.progress
    return out


# --- the plan artifact scenario (plan 1.1d) -----------------------------------------------


def record_compile(base: Path, monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    """`decoy validate compile --output` for a mask config and a generate config with no
    `behavior_version`; each artifact is recorded as the SHA-256 of its text with the version
    fields tokenized."""
    record: dict[str, Any] = {"scenario": "compile_output_no_key", "artifacts": {}}
    for kind, shape in (("mask", Shape(tables=2)), ("generate", Shape(generate=True))):
        session = h.make_session(base / kind, shape, monkeypatch)
        cap = session.invoke(["validate", "compile", str(PIPELINE), "--output", "plan.yaml"])
        text = h.scrub_versions((session.root / "plan.yaml").read_text(encoding="utf-8"))
        text = h._scrub_text(text, session.root)
        record["artifacts"][kind] = {
            "exit_code": cap.exit_code,
            "lines": len(text.splitlines()),
            "sha256": hashlib.sha256(text.encode("utf-8")).hexdigest(),
        }
    return record
