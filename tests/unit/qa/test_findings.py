"""AT-7 and AT-13 (writer half): the finding writer refuses values and publishes once."""

from __future__ import annotations

import datetime
import os
import tempfile
import threading
from pathlib import Path

import pytest
from scripts.qa import findings, findings_cli, io, session_record, sweep

NEEDLES = sweep.read_needles("qamark0042\nS3cretValueXYZ\n")
REFUSAL = sweep.RefusalSet.build(
    ["Zelda Quinn", 90210, datetime.date(2020, 1, 2), "N7-4471", "O'Brien", "Smith, John",
     "(555) 123-4567", "Acme Inc.", "$1,234.50", datetime.datetime(2020, 1, 2, 10)]
)  # fmt: skip


CHECKLIST_OF = {
    "run": "RUN", "library": "LIB", "scan": "SCAN", "mask": "KEY", "generate": "GEN",
    "trust": "EVD", "config": "PROJ", "connect": "DLV", "health": "BLD", "release": "INST",
}  # fmt: skip


def record(**over: object) -> dict[str, object]:
    base: dict[str, object] = {
        "id": "t1-001", "kind": "usability", "layer": "L1", "persona": "", "group": "run", "platform": "linux-x86_64",
        "cli_version": "1.0.0", "engine_version": "1.0.0", "bundle_digest": "sha256:ab",
        "checklist_group": "RUN", "corpus_item": "single-csv-s", "command": "decoy run shop", "config": "values removed",
        "expected": "docs/cli-reference.md:108", "actual": "output differs", "exit": 1,
        "proposed_tier": "V1",
    }  # fmt: skip
    merged = base | over
    # An L1 record carries the checklist group that maps to its group; a test that sets another
    # group gets the matching one, and a group no checklist group maps to gets none.
    if "checklist_group" not in over:
        prefix = CHECKLIST_OF.get(str(merged["group"]))
        if prefix and merged["layer"] == "L1":
            merged["checklist_group"] = prefix
        else:
            merged.pop("checklist_group", None)
    return merged


def bug(**over: object) -> dict[str, object]:
    """A `bug` record: it needs a `signature` and a `repro.sh` artifact."""
    return record(kind="bug", signature="exit-1-crash") | over


REPRO = {"repro.sh": b"decoy run shop\n"}


def _make_docs() -> Path:
    """A stand-in for the pass docs copy: the pages the example records cite, 200 lines each."""
    folder = Path(tempfile.mkdtemp(prefix="qa-docs-"))
    (folder / "cli-reference.md").write_text("".join(f"line {n}\n" for n in range(1, 201)))
    return folder


DOCS = _make_docs()


def _write(
    root: Path, pass_id: str, rec: dict[str, object], needles, refusal, *, tester: str = "t1", **kw
) -> Path:
    """Split a full record into the tester's candidate and the launcher's context, then write."""
    names = findings.CONTEXT_FIELDS
    candidate = {k: v for k, v in rec.items() if k not in names}
    context = findings.HarnessContext(tester=tester, **{k: rec[k] for k in names if k in rec})  # type: ignore[arg-type]
    kw.setdefault("docs", DOCS)
    return findings.write(root, pass_id, candidate, needles, refusal, context=context, **kw)


def pair(tmp_path: Path) -> None:
    """Pair the store with its run folder up front, for a test that places files before a write."""
    run = run_pass(tmp_path)
    session_record.open_store(tmp_path, run, create=session_record.STANDALONE)


def put(tmp_path: Path, rec: dict[str, object], **kw) -> Path:
    """Write as the standalone writer does: the store is marked before the record is committed."""
    store = session_record.STANDALONE  # the run folder is made only when the write gets that far
    kw.setdefault(
        "before_commit",
        lambda: session_record.open_store(tmp_path, run_pass(tmp_path), create=store),
    )
    return _write(tmp_path, "pass-1", rec, NEEDLES, REFUSAL, **kw)


def test_a_clean_record_round_trips(tmp_path: Path) -> None:
    path = put(tmp_path, record())
    assert path == tmp_path / "pass-1" / "t1-001.toml"
    assert oct(path.stat().st_mode & 0o777) == "0o600"
    got = findings.read_record(path.read_text())
    assert got["id"] == "t1-001" and got["exit"] == 1 and got["kind"] == "usability"


@pytest.mark.parametrize("field", ["actual", "command", "config", "expected"])
@pytest.mark.parametrize(
    "value",
    [
        "saw qamark0042 in output",  # marker
        "key S3cretValueXYZ",  # secret
        "row for Zelda Quinn",  # non-PII, multi-token
        "zip 90210 leaked",  # numeric
        "dated 2020-01-02",  # date
        "id N7-4471 appeared",  # output-only value
        "customer O'Brien",
        "Smith, John",
        "call (555) 123-4567",
        "vendor Acme Inc.",
        "total $1,234.50",
        "name zelda quinn",
        "at 2020-01-02T10:00:00",
        "at 2020-01-02 10:00:00",
    ],
)
def test_every_text_field_refuses_each_kind_of_value(
    tmp_path: Path, field: str, value: str
) -> None:
    with pytest.raises(findings.Refused) as err:
        put(tmp_path, record(**{field: value}))
    assert value.split()[-1] not in str(err.value) and field in str(err.value)
    assert err.value.__cause__ is None and err.value.__context__ is None
    assert not (tmp_path / "pass-1").exists()  # nothing was written


SHORT_REFUSAL = sweep.RefusalSet.build(["Bob", "Ann", "O'Neil", "Zoë", 123, "F", "CA", 0, -1, 3.5])


@pytest.mark.parametrize("value", ["met Bob today", "Ann", "o'neil", "Zoe\u0308", "row 123"])
def test_short_scalars_are_refused_in_a_record(tmp_path: Path, value: str) -> None:
    with pytest.raises(findings.Refused):
        _write(tmp_path, "pass-1", record(actual=value), NEEDLES, SHORT_REFUSAL)


def test_a_non_utf8_needle_is_found_in_an_artifact_byte_for_byte(tmp_path: Path) -> None:
    needles = (b"\xff\xfeSECRET\x80",)
    blob = b"before \xff\xfeSECRET\x80 after"
    with pytest.raises(findings.Refused):
        _write(tmp_path, "pass-1", record(), needles, None, artifacts={"repro.sh": blob})
    assert not (tmp_path / "pass-1").exists()


def test_an_attached_artifact_is_scanned_and_published(tmp_path: Path) -> None:
    with pytest.raises(findings.Refused):
        put(tmp_path, bug(), artifacts={"repro.sh": b"leaked 90210"})
    assert not (tmp_path / "pass-1").exists()
    put(tmp_path, bug(), artifacts={"repro.sh": b"clean text"})
    assert (tmp_path / "pass-1" / "t1-001.repro.sh").read_bytes() == b"clean text"


def test_marker_text_in_a_coordinate_id_is_refused_even_without_a_needle(tmp_path: Path) -> None:
    for rec, tester in (
        (record(id="qamark99-001"), "qamark99"),
        (bug(coordinate="QAmark7"), "t1"),
    ):
        with pytest.raises(findings.Refused, match="marker text"):
            put(tmp_path, rec, tester=tester)


def test_ids_are_tester_scoped_and_shaped(tmp_path: Path) -> None:
    with pytest.raises(findings.Refused, match="tester-scoped"):
        put(tmp_path, record(), tester="t2")
    with pytest.raises(findings.Refused):
        put(tmp_path, record(id="../x"))
    assert put(tmp_path, record(), tester="t1").name == "t1-001.toml"


def test_unknown_missing_and_mistyped_fields_are_refused(tmp_path: Path) -> None:
    bad = [
        record(extra="x"), record(exit=True), record(exit="1"), record(felt_slow=True),
        record(group=3), record(kind="note"), record(kind=3), {k: v for k, v in record().items() if k != "actual"},
    ]  # fmt: skip
    for rec in bad:
        with pytest.raises(findings.Refused):
            put(tmp_path, rec)


# Reader cases (AT-7) ------------------------------------------------------------------------
def toml_of(**over: object) -> str:
    return findings._render(record(**over)).decode()


def test_reader_version_rules() -> None:
    good = toml_of()
    assert findings.read_record(good)["group"] == "run"
    for text in (
        good.replace("schema_version = 1\n", ""),
        good.replace("schema_version = 1", "schema_version = 2"),
        good.replace("schema_version = 1", 'schema_version = "1"'),
        good.replace("schema_version = 1", "schema_version = true"),
        "not = [toml",
    ):
        with pytest.raises(findings.ReaderError) as err:
            findings.read_record(text)
        assert err.value.__context__ is None


def test_reader_is_strict_about_types_and_allows_minor_fields() -> None:
    with pytest.raises(findings.ReaderError):
        findings.read_record(toml_of().replace("exit = 1", 'exit = "1"'))
    with pytest.raises(findings.ReaderError):
        findings.read_record(toml_of().replace('proposed_tier = "V1"', "proposed_tier = 0"))
    assert "new_minor_field" not in findings.read_record(toml_of() + "new_minor_field = 3\n")


# AT-13 --------------------------------------------------------------------------------------
def test_concurrent_same_id_writes_allow_one_complete_record(tmp_path: Path) -> None:
    results: list[object] = []
    gate = threading.Barrier(8)

    def go(n: int) -> None:
        gate.wait()
        try:
            put(tmp_path, record(actual=f"attempt {n}"))
            results.append("won")
        except FileExistsError:
            results.append("lost")

    threads = [threading.Thread(target=go, args=(n,)) for n in range(8)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert sorted(results) == ["lost"] * 7 + ["won"]
    final = findings.read_record((tmp_path / "pass-1" / "t1-001.toml").read_text())
    assert str(final["actual"]).startswith("attempt ")
    held = sorted(p.name for p in (tmp_path / "pass-1").iterdir())
    assert [n for n in held if n != session_record.BINDING] == [".t1-001.bundle", "t1-001.toml"]


def test_an_interrupted_write_leaves_no_target_and_allows_one_retry(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def boom(*_a: object) -> None:
        raise KeyboardInterrupt

    with monkeypatch.context() as m:
        m.setattr(os, "link", boom)
        with pytest.raises(KeyboardInterrupt):
            put(tmp_path, record())
    held = (tmp_path / "pass-1").iterdir() if (tmp_path / "pass-1").exists() else []
    assert list(held) == []  # no target, no reservation, and no pairing either
    put(tmp_path, record())
    with pytest.raises(io.AlreadyPublished):
        put(tmp_path, record())


# publish ------------------------------------------------------------------------------------
def test_publish_writes_the_pass_record_and_notifies_with_counts_and_ids(tmp_path: Path) -> None:
    put(tmp_path, record())
    put(tmp_path, record(id="t1-002", group="generate"))
    for ident in ("t1-001", "t1-002"):
        findings.write_triage(tmp_path, "pass-1", ident, "v1")
    sent: list[str] = []
    out = findings.publish(
        tmp_path, "pass-1", NEEDLES, REFUSAL, records_dir=tmp_path / "rec",
        notify=sent.append, today=datetime.date(2026, 12, 1),
    )  # fmt: skip
    assert out.name == "2026-12-01-qa-beta-pass-1.md"
    assert "| t1-002 | usability | generate | V1 | v1 |" in out.read_text()
    assert sent == ["QA-BETA pass pass-1: 2 findings. Ids: t1-001, t1-002"]


def test_publish_stops_on_a_value_in_a_stored_record(tmp_path: Path) -> None:
    put(tmp_path, record())
    findings.write_triage(tmp_path, "pass-1", "t1-001", "v1")
    # A needle that joined the set after the record was written: the publish sweep catches it.
    late = sweep.read_needles("t1-001\n")
    sent: list[str] = []
    with pytest.raises(findings.Refused):
        findings.publish(
            tmp_path, "pass-1", late, None, records_dir=tmp_path / "rec", notify=sent.append
        )
    assert sent == [] and not (tmp_path / "rec").exists()


def test_a_tester_cannot_write_triage_and_nested_strings_are_guarded(tmp_path: Path) -> None:
    with pytest.raises(findings.Refused):
        put(tmp_path, record(triage="v1"))
    with pytest.raises(findings.Refused):
        put(tmp_path, record(schema_version=["Zelda Quinn"]))
    with pytest.raises(findings.Refused):
        put(tmp_path, record(schema_version=2))


def test_the_triager_writes_a_verdict_once_and_publish_joins_it(tmp_path: Path) -> None:
    put(tmp_path, record())
    path = findings.write_triage(tmp_path, "pass-1", "t1-001", "v1")
    assert path.name == "t1-001.triage.toml"
    with pytest.raises(io.AlreadyPublished):
        findings.write_triage(tmp_path, "pass-1", "t1-001", "v2-log")
    with pytest.raises(findings.Refused):
        findings.write_triage(tmp_path, "pass-1", "t1-002", "Zelda Quinn")
    out = findings.publish(tmp_path, "pass-1", NEEDLES, REFUSAL, records_dir=tmp_path / "rec")
    assert "| t1-001 | usability | run | V1 | v1 |" in out.read_text()


def test_an_artifact_cannot_pose_as_a_record_or_a_verdict(tmp_path: Path) -> None:
    for name in ("x.toml", "triage.toml", "toml", "workflow.yml", "out.txt"):
        with pytest.raises(findings.Refused):
            put(tmp_path, bug(), artifacts={name: b"clean"})
    put(tmp_path, bug(), artifacts=REPRO)
    findings.write_triage(tmp_path, "pass-1", "t1-001", "v1")
    out = findings.publish(tmp_path, "pass-1", NEEDLES, REFUSAL, records_dir=tmp_path / "rec")
    assert "Findings: 1" in out.read_text()


# Commit order and retry ---------------------------------------------------------------------
def test_the_record_is_written_last_so_it_marks_the_commit(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    real = io.publish_private_once
    order: list[str] = []

    def spy(target: Path, data: bytes) -> None:
        order.append(target.name)
        real(target, data)

    monkeypatch.setattr(findings, "publish_private_once", spy)
    monkeypatch.setattr(
        findings, "publish_or_same", lambda t, d: (order.append(t.name), real(t, d))
    )
    put(tmp_path, bug(), artifacts=REPRO)
    assert order == [".t1-001.bundle", "t1-001.repro.sh", "t1-001.toml"]  # manifest, file, record


def test_a_retry_after_an_interruption_between_artifacts_and_record_succeeds(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    arts = REPRO
    real = io.publish_private_once

    def die_on_record(target: Path, data: bytes) -> None:
        if target.suffix == ".toml":
            raise KeyboardInterrupt
        real(target, data)

    with monkeypatch.context() as m:
        m.setattr(findings, "publish_private_once", die_on_record)
        with pytest.raises(KeyboardInterrupt):
            put(tmp_path, bug(), artifacts=arts)
    assert not (tmp_path / "pass-1" / "t1-001.toml").exists()  # no commit marker yet
    put(tmp_path, bug(), artifacts=arts)  # identical artifacts count as done
    assert (tmp_path / "pass-1" / "t1-001.toml").exists()


def test_an_existing_artifact_with_other_bytes_is_refused(tmp_path: Path) -> None:
    pair(tmp_path)
    folder = tmp_path / "pass-1"
    io.publish_private_once(folder / "t1-001.repro.sh", b"somebody else")
    with pytest.raises(io.AlreadyPublished):
        put(tmp_path, bug(), artifacts={"repro.sh": b"mine"})
    assert not (folder / "t1-001.toml").exists()
    assert (folder / "t1-001.repro.sh").read_bytes() == b"somebody else"


def test_concurrent_writers_with_different_artifacts_leave_one_complete_set(tmp_path: Path) -> None:
    outcomes: list[str] = []
    gate = threading.Barrier(6)

    def go(n: int) -> None:
        gate.wait()
        try:
            put(tmp_path, bug(), artifacts={"repro.sh": f"v{n}".encode()})
            outcomes.append("won")
        except FileExistsError:
            outcomes.append("lost")

    threads = [threading.Thread(target=go, args=(n,)) for n in range(6)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert outcomes.count("won") == 1
    assert (tmp_path / "pass-1" / "t1-001.toml").exists()


# One descriptor for both sides (design) -----------------------------------------------------
def test_writer_and_reader_agree_on_every_field_and_type() -> None:
    good = record()
    spec = findings.KINDS["usability"]
    present = [n for n in good if n != "schema_version"]
    assert findings.read_record(findings._render(good).decode())
    wrong = {str: [3, True, ["x"]], int: ["x", 1.5, True], float: ["x", 3, True], bool: ["x", 1]}
    for name in present:
        for value in wrong[findings.FIELDS[name]]:
            rec = dict(good)
            rec[name] = value
            with pytest.raises(findings.Refused):
                findings._check_record(rec, None)
            text = "\n".join(f"{k} = {_toml(v)}" for k, v in rec.items())
            with pytest.raises(findings.ReaderError):
                findings.read_record("schema_version = 1\n" + text)
    for name in present:  # a missing required field fails on both sides
        rec = {k: v for k, v in good.items() if k != name}
        optional = name in spec.optional or name in findings.COMMON_OPTIONAL
        text = "schema_version = 1\n" + "\n".join(f"{k} = {_toml(v)}" for k, v in rec.items())
        if name == "checklist_group":  # an L1 write needs it; an older stored record reads without
            with pytest.raises(findings.Refused):
                findings._check_record(rec, None)
            assert findings.read_record(text)
            continue
        for check in (
            lambda r=rec: findings._check_record(r, None),
            lambda t=text: findings.read_record(t),
        ):
            if optional:
                check()
            else:
                with pytest.raises((findings.Refused, findings.ReaderError)):
                    check()


def test_unknown_members_are_refused_on_write_and_dropped_on_read() -> None:
    with pytest.raises(findings.Refused):
        findings._check_record(record(extra="x"), None)
    read = findings.read_record(findings._render(record()).decode() + 'extra = "x"\n')
    assert "extra" not in read and read["id"] == "t1-001"


def _toml(value: object) -> str:
    import json

    return "true" if value is True else "false" if value is False else json.dumps(value)


def toml_float(value: float) -> str:
    return repr(value)


def run_pass(tmp_path: Path, pass_id: str = "pass-1") -> Path:
    """The run folder of a pass, where the launcher keeps `needles.txt` and `refusal.json`."""
    folder = tmp_path / "run" / pass_id
    folder.mkdir(parents=True, exist_ok=True)
    return folder


# Slack fails closed -------------------------------------------------------------------------
def _cli(tmp_path: Path, *extra: str) -> int:
    needles, refusal = run_pass(tmp_path) / "needles.txt", run_pass(tmp_path) / "refusal.json"
    if not needles.exists():
        needles.write_text("qamark0042\n")
        refusal.write_text(REFUSAL.dumps())
    args = [
        "publish",
        "--root",
        str(tmp_path),
        "--pass",
        "pass-1",
        "--pass-dir",
        str(run_pass(tmp_path)),
    ]
    args += ["--records-dir", str(tmp_path / "rec"), *extra]
    return findings_cli.main(args)


def _script(tmp_path: Path, code: int) -> Path:
    path = tmp_path / f"slack{code}.sh"
    path.write_text(f"#!/bin/sh\nexit {code}\n")
    path.chmod(0o700)
    return path


# Empty input sets are not-run, not clean ---------------------------------------------------------
@pytest.mark.parametrize("refusal", [None, sweep.RefusalSet.build([])])
def test_write_and_publish_treat_empty_input_sets_as_not_run(
    tmp_path: Path, refusal: sweep.RefusalSet | None
) -> None:
    with pytest.raises(sweep.NothingRead):
        _write(tmp_path, "pass-1", record(), (), refusal)
    assert not (tmp_path / "pass-1").exists()
    put(tmp_path, record())
    with pytest.raises(sweep.NothingRead):
        findings.publish(tmp_path, "pass-1", (b"",), refusal, records_dir=tmp_path / "rec")
    assert not (tmp_path / "rec").exists()


def test_an_artifact_named_toml_is_refused(tmp_path: Path) -> None:
    with pytest.raises(findings.Refused):
        put(tmp_path, bug(), artifacts={"toml": b"clean"})


def test_artifacts_are_checked_as_utf16_too(tmp_path: Path) -> None:
    for blob in (
        "leaked 90210".encode("utf-16"),  # BOM
        "leaked 90210".encode("utf-16-le"),  # no BOM, NULs
        "leaked 90210".encode("utf-16-be"),
        "token=S3cretValueXYZ".encode("utf-16-le"),  # a needle, not a scalar
    ):
        with pytest.raises(findings.Refused):
            put(tmp_path, bug(), artifacts={"repro.sh": blob})
    assert not (tmp_path / "pass-1").exists()


def test_a_latin1_and_a_utf32_artifact_are_checked_too(tmp_path: Path) -> None:
    refusal = sweep.RefusalSet.build(["José García"])
    needles = sweep.read_needles("qamark0042\n")
    for blob in (
        "name José García".encode("latin-1"),
        "name José García".encode("utf-32"),  # BOM
        "id qamark0042".encode("utf-32"),
    ):
        with pytest.raises(findings.Refused):
            _write(tmp_path, "pass-1", bug(), needles, refusal, artifacts={"repro.sh": blob})
    assert not (tmp_path / "pass-1").exists()


# Short values (coordinator ruling): every scalar is indexed; one and two characters match whole.
@pytest.mark.parametrize("value", ["sex F", "state CA.", "count 0", "delta -1", "ratio 3.5", "-1"])
@pytest.mark.parametrize("field", ["actual", "command", "config", "expected"])
def test_short_whole_tokens_are_refused_in_every_string_field(
    tmp_path: Path, field: str, value: str
) -> None:
    with pytest.raises(findings.Refused):
        _write(tmp_path, "pass-1", record(**{field: value}), NEEDLES, SHORT_REFUSAL)


@pytest.mark.parametrize("value", ["F", "CA", "0", "-1"])
def test_short_whole_tokens_are_refused_in_artifacts(tmp_path: Path, value: str) -> None:
    for blob in (f"x {value} y".encode(), f"x {value} y".encode("utf-16")):
        with pytest.raises(findings.Refused):
            _write(tmp_path, "pass-1", bug(), NEEDLES, SHORT_REFUSAL, artifacts={"repro.sh": blob})


@pytest.mark.parametrize("value", ["the CAT sat", "Fred left", "10 and 100", "item-1", "1.50"])
def test_the_same_characters_inside_a_longer_word_are_accepted(tmp_path: Path, value: str) -> None:
    _write(tmp_path, "pass-1", record(actual=value), NEEDLES, SHORT_REFUSAL)


# V1-5: valid TOML for any text ---------------------------------------------------------------
@pytest.mark.parametrize(
    "text",
    ["UI showed \U0001f600", 'quote " and \\ slash', "tab\there\nnew\x7f del\x01", "\u2028 é 日本"],
)
def test_a_record_with_non_bmp_and_special_text_round_trips(tmp_path: Path, text: str) -> None:
    path = put(tmp_path, record(actual=text))
    assert findings.read_record(path.read_text(encoding="utf-8"))["actual"] == text


def test_a_lone_surrogate_is_refused_not_written(tmp_path: Path) -> None:
    with pytest.raises(findings.Refused):
        put(tmp_path, record(actual="bad \ud800 text"))
    assert not (tmp_path / "pass-1").exists() or not list((tmp_path / "pass-1").glob("*.toml"))


# V1-6: bundle atomic per id ------------------------------------------------------------------
def test_two_writers_of_one_id_with_different_artifact_sets_leave_one_bundle(
    tmp_path: Path,
) -> None:
    pair(tmp_path)
    folder = tmp_path / "pass-1"
    io.publish_private_once(folder / ".t1-001.bundle", b"")  # a killed writer fixed an empty set
    with pytest.raises(findings.Refused, match="unfinished"):
        put(tmp_path, bug(), artifacts=REPRO)
    assert sorted(p.name for p in folder.iterdir() if p.name != session_record.BINDING) == [
        ".t1-001.bundle"
    ]


def test_a_retry_after_a_killed_bug_write_names_the_same_repro(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    real = io.publish_private_once

    def die_on_record(target: Path, data: bytes) -> None:
        if target.suffix == ".toml":
            raise KeyboardInterrupt
        real(target, data)

    with monkeypatch.context() as m:
        m.setattr(findings, "publish_private_once", die_on_record)
        with pytest.raises(KeyboardInterrupt):
            put(tmp_path, bug(), artifacts=REPRO)
    assert (tmp_path / "pass-1" / ".t1-001.bundle").read_text() == "repro.sh\n"
    assert not (tmp_path / "pass-1" / "t1-001.toml").exists()
    put(tmp_path, bug(), artifacts=REPRO)  # the same set finishes it
    assert (tmp_path / "pass-1" / "t1-001.toml").exists()


def _cli_write(
    tmp_path: Path, *, context: bool = True, full: dict[str, object] | None = None
) -> list[str]:
    """Argv for `write`: a candidate in an inbox folder and the launcher's context elsewhere."""
    names = findings.CONTEXT_FIELDS
    tmp_path.mkdir(exist_ok=True)
    needles, refusal = run_pass(tmp_path) / "needles.txt", run_pass(tmp_path) / "refusal.json"
    needles.write_text("qamark0042\n")
    refusal.write_text(REFUSAL.dumps())
    inbox = tmp_path / "inbox"
    inbox.mkdir(exist_ok=True)
    full = full or record()
    rec = inbox / "rec.toml"
    rec.write_bytes(findings._render({k: v for k, v in full.items() if k not in names}))
    ctx = findings.HarnessContext(tester="t1", **{k: str(full[k]) for k in names if k in full})
    ctx_file = tmp_path / "launcher" / "context.toml"
    ctx_file.parent.mkdir(exist_ok=True)
    ctx_file.write_bytes(ctx.dumps())
    base = ["write", "--root", str(tmp_path / "root"), "--pass", "pass-1", "--pass-dir", str(run_pass(tmp_path)),
            "--record", str(rec)]  # fmt: skip
    return [*base, "--context", str(ctx_file)] if context else base


# The structural fields come from the launcher's context, never from the candidate ----------------
@pytest.mark.parametrize(
    ("field", "value"), [("group", "CA"), ("group", "RUN"), ("platform", "windows-x86_64")]
)
def test_group_and_platform_are_closed_vocabularies(tmp_path: Path, field: str, value: str) -> None:
    with pytest.raises(findings.Refused, match="grammar"):
        put(tmp_path, record(**{field: value}))
    for group in ("scan", "config", "mask", "generate", "run", "library", "release", "health"):
        put(tmp_path / group, record(group=group))
    for target in ("linux-x86_64", "linux-aarch64", "macos-arm64"):
        put(tmp_path / target, record(platform=target))


def test_a_refusal_set_value_cannot_reach_the_pass_record_through_a_structural_field(
    tmp_path: Path,
) -> None:
    ca = sweep.RefusalSet.build(["CA"])
    with pytest.raises(findings.Refused):
        _write(tmp_path, "pass-1", record(group="CA"), NEEDLES, ca)


def test_a_context_file_is_read_strictly(tmp_path: Path) -> None:
    good = findings.HarnessContext(
        tester="t1", **{k: str(record()[k]) for k in findings.CONTEXT_FIELDS}
    ).dumps()
    assert findings.read_context(good.decode()).tester == "t1"
    for bad in (good.decode().replace("tester", "other"), good.decode() + "x = 1\n", "[[", ""):
        with pytest.raises(findings.ReaderError):  # an unknown member is refused too
            findings.read_context(bad)


# V1-7: triage integrity ----------------------------------------------------------------------
def test_an_orphan_verdict_is_refused_on_write_and_on_publish(tmp_path: Path) -> None:
    with pytest.raises(findings.Refused):
        findings.write_triage(tmp_path, "pass-1", "t1-009", "v1")
    put(tmp_path, record())
    findings.write_triage(tmp_path, "pass-1", "t1-001", "v1")
    io.publish_private_once(
        tmp_path / "pass-1" / "t1-009.triage.toml",
        findings._render({"id": "t1-009", "triage": "v1"}),
    )
    with pytest.raises(findings.Refused):
        findings.publish(tmp_path, "pass-1", NEEDLES, REFUSAL, records_dir=tmp_path / "rec")


def test_publish_before_triage_is_refused_and_republishing_after_triage_works(
    tmp_path: Path,
) -> None:
    put(tmp_path, record())
    sent: list[str] = []
    with pytest.raises(findings.Refused):
        findings.publish(
            tmp_path, "pass-1", NEEDLES, REFUSAL, records_dir=tmp_path / "rec", notify=sent.append
        )
    assert sent == [] and not (tmp_path / "rec").exists()  # nothing was committed
    findings.write_triage(tmp_path, "pass-1", "t1-001", "confirmed")
    day = datetime.date(2026, 12, 1)
    out = findings.publish(
        tmp_path, "pass-1", NEEDLES, REFUSAL, records_dir=tmp_path / "rec", today=day
    )
    again = findings.publish(
        tmp_path, "pass-1", NEEDLES, REFUSAL, records_dir=tmp_path / "rec", today=day
    )
    assert out == again and "| t1-001 | usability | run | V1 | confirmed |" in out.read_text()


def test_verdict_writer_and_reader_share_one_descriptor() -> None:
    good = findings._render({"id": "t1-001", "triage": "v1"}).decode()
    assert findings.read_triage(good) == {"schema_version": 1, "id": "t1-001", "triage": "v1"}
    for bad in (
        good.replace("schema_version = 1", "schema_version = 2"),
        good.replace('triage = "v1"', 'triage = "maybe"'),
        good.replace('triage = "v1"', "triage = 1"),
        good.replace('id = "t1-001"', 'id = "T1 001"'),
        'schema_version = 1\nid = "t1-001"\n',
        "not toml [",
    ):
        with pytest.raises(findings.ReaderError):
            findings.read_triage(bad)
    for verdict in ("maybe", "", "V1"):
        with pytest.raises(findings.Refused):
            findings.write_triage(Path("/nonexistent"), "pass-1", "t1-001", verdict)


def test_publish_refuses_a_malformed_stored_verdict(tmp_path: Path) -> None:
    put(tmp_path, record())
    io.publish_private_once(tmp_path / "pass-1" / "t1-001.triage.toml", b'id = "t1-001"\n')
    with pytest.raises(findings.ReaderError):
        findings.publish(tmp_path, "pass-1", NEEDLES, REFUSAL, records_dir=tmp_path / "rec")


# V1-8: tester is required at the submission entry point -------------------------------------
# Structural fields: typed metadata with a grammar, no refusal-set lookup -------------------------
ZERO = sweep.RefusalSet.build([0, 1, "F", "CA"])


def test_a_version_with_a_zero_is_accepted_when_zero_is_in_the_refusal_set(
    tmp_path: Path,
) -> None:
    assert ZERO.found_in("run 0 rows") and record()["cli_version"] == "1.0.0"
    _write(tmp_path, "pass-1", record(), NEEDLES, ZERO)


@pytest.mark.parametrize(
    ("field", "value"),
    [("cli_version", "Bob"), ("engine_version", "1.0"), ("layer", "L9"), ("persona", "Zelda"),
     ("group", "CA"), ("platform", "Linux x86"), ("bundle_digest", "sha256:XYZ"),
     ("corpus_item", "not-in-manifest"), ("proposed_tier", "V3"), ("cli_version", "0")],
)  # fmt: skip
def test_a_structural_field_that_does_not_fit_its_grammar_is_refused(
    tmp_path: Path, field: str, value: str
) -> None:
    with pytest.raises(findings.Refused, match="grammar"):
        _write(tmp_path, "pass-1", record(**{field: value}), NEEDLES, ZERO)
    with pytest.raises(findings.ReaderError):
        findings.read_record(findings._render(record(**{field: value})).decode())


def test_free_text_still_gets_the_full_lookup_and_needles_still_scan_structural_fields(
    tmp_path: Path,
) -> None:
    with pytest.raises(findings.Refused):
        _write(tmp_path, "pass-1", record(actual="saw 0 rows"), NEEDLES, ZERO)
    for field in ("command", "config", "expected"):
        with pytest.raises(findings.Refused):
            _write(tmp_path, "pass-1", record(**{field: "a 1 b"}), NEEDLES, ZERO)
    needle = sweep.read_needles("1.0.0\n")  # a needle that equals a structural value
    with pytest.raises(findings.Refused):
        _write(tmp_path, "pass-1", record(), needle, ZERO)


def test_publish_with_numbers_in_the_refusal_set_is_not_blocked_by_counts_or_ids(
    tmp_path: Path,
) -> None:
    _write(tmp_path, "pass-1", record(), NEEDLES, ZERO)
    findings.write_triage(tmp_path, "pass-1", "t1-001", "v1")
    sent: list[str] = []
    findings.publish(
        tmp_path, "pass-1", NEEDLES, ZERO, records_dir=tmp_path / "rec", notify=sent.append
    )
    assert sent == ["QA-BETA pass pass-1: 1 findings. Ids: t1-001"]


# AT-7 additions (S2): kinds, metric fields, the token needle, artifacts, workflow candidates -------
VALUES: dict[str, object] = {
    "signature": "exit-1-crash", "doc": "docs/cli-reference.md:10", "route": "native",
    "tier": "S", "wall_seconds": 1.5, "peak_rss_mib": 512, "felt_slow": False,
    "coordinate": "c-12", "exit": 1, "actual": "output differs", "expected": "docs/x.md:1",
    "config": "values removed", "corpus_item": "single-csv-s", "proposed_tier": "V1",
}  # fmt: skip
TOKEN = "sk-qa-T0kenValue-9f8e7d"


def kind_record(kind: str, *, optional: bool = True, **over: object) -> dict[str, object]:
    spec = findings.KINDS[kind]
    names = [*spec.required, *(spec.optional if optional else ())]
    rec = record() | {n: VALUES[n] for n in names} | {"kind": kind}
    for name in list(rec):
        if name not in (*findings.COMMON, *names, *findings.CONTEXT_FIELDS, "schema_version"):
            del rec[name]
    return rec | over


def _arts(kind: str) -> dict[str, bytes]:
    return REPRO if findings.KINDS[kind].repro == "required" else {}


KIND_NAMES = sorted(findings.KINDS)


@pytest.mark.parametrize("kind", KIND_NAMES)
@pytest.mark.parametrize("optional", [True, False])
def test_every_kind_writes_and_reads_back_with_and_without_its_optional_fields(
    tmp_path: Path, kind: str, optional: bool
) -> None:
    rec = kind_record(kind, optional=optional)
    path = put(tmp_path, rec, artifacts=_arts(kind))
    got = findings.read_record(path.read_text())
    assert {k: v for k, v in got.items() if k != "schema_version"} == rec


def test_an_unknown_kind_is_refused() -> None:
    for kind in ("note", "BUG", "", "bug "):
        with pytest.raises(findings.Refused, match="kind"):
            findings._check_record(record(kind=kind), None)
        with pytest.raises(findings.ReaderError):
            findings.read_record(toml_of(kind=kind))


@pytest.mark.parametrize(
    ("kind", "field"),
    [(k, f) for k in KIND_NAMES for f in sorted(findings.KINDS[k].forbidden)],
)
def test_each_kinds_forbidden_field_is_refused(tmp_path: Path, kind: str, field: str) -> None:
    with pytest.raises(findings.Refused, match="not allowed"):
        put(tmp_path, kind_record(kind, **{field: VALUES[field]}), artifacts=_arts(kind))
    assert not (tmp_path / "pass-1").exists()
    with pytest.raises(findings.ReaderError):
        findings.read_record(findings._render(kind_record(kind, **{field: VALUES[field]})).decode())


@pytest.mark.parametrize(
    ("kind", "field"),
    [
        (k, f)
        for k in KIND_NAMES
        for f in sorted(findings.KINDS[k].required)
        if f not in findings.CONTEXT_FIELDS
    ],
)
def test_each_kinds_missing_required_field_is_refused(
    tmp_path: Path, kind: str, field: str
) -> None:
    rec = {k: v for k, v in kind_record(kind).items() if k != field}
    with pytest.raises(findings.Refused, match="missing"):
        put(tmp_path, rec, artifacts=_arts(kind))
    with pytest.raises(findings.ReaderError):
        findings.read_record(findings._render(rec).decode())


def test_a_required_context_field_the_launcher_did_not_set_is_refused(tmp_path: Path) -> None:
    rec = {k: v for k, v in kind_record("bug").items() if k != "corpus_item"}
    with pytest.raises(findings.Refused, match="corpus_item is missing"):
        put(tmp_path, rec, artifacts=REPRO)
    put(tmp_path, {k: v for k, v in kind_record("docs").items() if k != "corpus_item"})


def test_the_repro_artifact_follows_the_kind_policy(tmp_path: Path) -> None:
    with pytest.raises(findings.Refused, match="repro"):
        put(tmp_path, bug())  # a bug needs repro.sh
    with pytest.raises(findings.Refused, match="repro"):
        put(tmp_path, record(), artifacts=REPRO)  # a usability note may not carry one
    assert not (tmp_path / "pass-1").exists()


@pytest.mark.parametrize(
    ("field", "good", "bad"),
    [
        (
            "wall_seconds",
            [0.001, 86400.0],
            [0.0, -1.0, 86400.5, float("nan"), float("inf"), 5, True],
        ),
        ("peak_rss_mib", [1, 1048576], [0, -3, 1048577, 1.5, True, "5"]),
        ("felt_slow", [True, False], [1, "yes", 0.0]),
    ],
)
def test_metric_fields_accept_their_range_and_refuse_the_rest(
    tmp_path: Path, field: str, good: list[object], bad: list[object]
) -> None:
    for i, value in enumerate(good):
        put(tmp_path / str(i), kind_record("performance", **{field: value}))
    for value in bad:
        with pytest.raises(findings.Refused):
            put(tmp_path / "bad", kind_record("performance", **{field: value}))
    assert not (tmp_path / "bad").exists()


@pytest.mark.parametrize(("value", "ok"), [(0, True), (255, True), (256, False), (-1, False)])
def test_exit_is_an_integer_from_0_to_255(tmp_path: Path, value: int, ok: bool) -> None:
    if ok:
        put(tmp_path, record(exit=value))
    else:
        with pytest.raises(findings.Refused, match="range"):
            put(tmp_path, record(exit=value))
        with pytest.raises(findings.ReaderError):
            findings.read_record(toml_of(exit=value))


def test_the_same_number_is_a_metric_but_refused_as_text(tmp_path: Path) -> None:
    refusal = sweep.RefusalSet.build([512, 1.5])
    _write(tmp_path, "pass-1", kind_record("performance"), NEEDLES, refusal)
    with pytest.raises(findings.Refused):
        _write(
            tmp_path / "b", "pass-1", kind_record("performance", actual="peak was 512"),
            NEEDLES, refusal,
        )  # fmt: skip
    findings.write_triage(tmp_path, "pass-1", "t1-001", "confirmed")
    out = findings.publish(tmp_path, "pass-1", NEEDLES, refusal, records_dir=tmp_path / "rec")
    assert "| t1-001 | native | S | 1.5 | 512 | false |" in out.read_text()


def test_a_float_metric_round_trips_exactly(tmp_path: Path) -> None:
    for value in (0.1, 1e-05, 12345.678901, 86400.0):
        path = put(tmp_path / str(value), kind_record("performance", wall_seconds=value))
        assert findings.read_record(path.read_text())["wall_seconds"] == value


# The subscription token is an in-memory needle ------------------------------------------------
def test_the_token_needle_is_refused_in_a_record_field_and_in_a_repro_artifact(
    tmp_path: Path,
) -> None:
    needles = findings.with_token(NEEDLES, TOKEN)
    with pytest.raises(findings.Refused) as err:
        _write(tmp_path, "pass-1", record(actual=f"saw {TOKEN} printed"), needles, REFUSAL)
    assert TOKEN not in str(err.value) and err.value.__context__ is None
    with pytest.raises(findings.Refused):
        _write(
            tmp_path, "pass-1", bug(), needles, REFUSAL,
            artifacts={"repro.sh": f"export T={TOKEN}\n".encode()},
        )  # fmt: skip
    with pytest.raises(findings.Refused):
        _write(
            tmp_path, "pass-1", bug(), needles, REFUSAL,
            artifacts={"repro.sh": f"export T={TOKEN}".encode("utf-16")},
        )  # fmt: skip
    assert not (tmp_path / "pass-1").exists()
    _write(tmp_path, "pass-1", bug(), needles, REFUSAL, artifacts=REPRO)  # clean text passes


def test_the_token_needle_is_never_empty_and_never_written(tmp_path: Path) -> None:
    for empty in ("", "  \n", b""):
        with pytest.raises(findings.Refused):
            findings.with_token(NEEDLES, empty)
    assert findings.with_token((), f" {TOKEN}\n")[-1] == TOKEN.encode()
    _write(tmp_path, "pass-1", record(), findings.with_token(NEEDLES, TOKEN), REFUSAL)
    stored = (tmp_path / "pass-1" / "t1-001.toml").read_text()
    assert TOKEN not in stored
    findings.write_triage(tmp_path, "pass-1", "t1-001", "v1")
    with pytest.raises(findings.Refused):  # the publish sweep takes the token too
        findings.publish(
            tmp_path, "pass-1", findings.with_token(NEEDLES, "t1-001"), None,
            records_dir=tmp_path / "rec",
        )  # fmt: skip


# Short scalars in the two artifact types ------------------------------------------------------
@pytest.mark.parametrize("token", ["F", "CA", "0", "-1"])
def test_a_short_scalar_is_refused_in_repro_sh_and_workflow_yml(tmp_path: Path, token: str) -> None:
    blob = f"echo {token} done\n".encode()
    with pytest.raises(findings.Refused):
        _write(tmp_path, "pass-1", bug(), NEEDLES, SHORT_REFUSAL, artifacts={"repro.sh": blob})
    with pytest.raises(findings.Refused):
        findings.write_workflow(tmp_path, "pass-1", "t1-w001", "t1", blob, NEEDLES, SHORT_REFUSAL)
    assert not (tmp_path / "pass-1").exists()


@pytest.mark.parametrize("token", ["File", "CAT", "10", "0.5", "-12"])
def test_a_longer_token_is_accepted_in_repro_sh_workflow_yml_and_text(
    tmp_path: Path, token: str
) -> None:
    blob = f"echo {token} done\n".encode()
    _write(tmp_path, "pass-1", bug(actual=f"saw {token}"), NEEDLES, SHORT_REFUSAL,
           artifacts={"repro.sh": blob})  # fmt: skip
    findings.write_workflow(tmp_path, "pass-1", "t1-w001", "t1", blob, NEEDLES, SHORT_REFUSAL)


# Host-side reading and size limits (AT-17 boundary on the host path) --------------------------
def test_a_repro_of_exactly_32_kib_is_accepted_and_one_byte_more_is_refused(
    tmp_path: Path,
) -> None:
    _write(tmp_path, "pass-1", bug(), NEEDLES, REFUSAL, artifacts={"repro.sh": b"x" * 32768})
    with pytest.raises(findings.Refused, match="size limit"):
        _write(
            tmp_path / "b", "pass-1", bug(), NEEDLES, REFUSAL,
            artifacts={"repro.sh": b"x" * 32769},
        )  # fmt: skip
    assert not (tmp_path / "b").exists()


def test_an_oversize_record_is_refused(tmp_path: Path) -> None:
    with pytest.raises(findings.Refused, match="size limit"):
        put(tmp_path, record(actual="a " * 33000))


def test_a_repro_whose_id_differs_from_the_records_is_refused(tmp_path: Path) -> None:
    sizes = {"t1-001.toml": 10, "t1-002.repro.sh": 10}
    with pytest.raises(findings.submission.SubmissionError):
        findings.submission.check_files("t1-001", sizes)


# workflow-candidate (P3 only): no record, never under findings, never triaged -----------------
WORKFLOW = b"name: ci\non: push\njobs: {}\n"


def test_a_workflow_candidate_is_stored_as_one_file_under_workflows(tmp_path: Path) -> None:
    path = findings.write_workflow(tmp_path, "pass-1", "t1-w001", "t1", WORKFLOW, NEEDLES, REFUSAL)
    assert path == tmp_path / "pass-1" / "workflows" / "t1-w001.workflow.yml"
    assert path.read_bytes() == WORKFLOW and oct(path.stat().st_mode & 0o777) == "0o600"
    assert [p.name for p in (tmp_path / "pass-1").iterdir()] == ["workflows"]
    with pytest.raises(io.AlreadyPublished):  # an id is used once
        findings.write_workflow(tmp_path, "pass-1", "t1-w001", "t1", WORKFLOW, NEEDLES, REFUSAL)


def test_a_workflow_candidate_is_never_a_finding(tmp_path: Path) -> None:
    pair(tmp_path)
    findings.write_workflow(tmp_path, "pass-1", "t1-w001", "t1", WORKFLOW, NEEDLES, REFUSAL)
    put(tmp_path, record())
    findings.write_triage(tmp_path, "pass-1", "t1-001", "v1")
    out = findings.publish(tmp_path, "pass-1", NEEDLES, REFUSAL, records_dir=tmp_path / "rec")
    assert "Findings: 1" in out.read_text() and "t1-w001" not in out.read_text()


@pytest.mark.parametrize(
    "blob",
    [b"run: echo qamark0042", b"token S3cretValueXYZ", b"zip 90210", "x: 90210".encode("utf-16")],
)
def test_a_workflow_with_a_needle_or_scalar_is_refused(tmp_path: Path, blob: bytes) -> None:
    with pytest.raises(findings.Refused) as err:
        findings.write_workflow(tmp_path, "pass-1", "t1-w001", "t1", blob, NEEDLES, REFUSAL)
    assert err.value.__context__ is None
    assert not (tmp_path / "pass-1").exists()


def test_a_workflow_with_the_token_is_refused(tmp_path: Path) -> None:
    with pytest.raises(findings.Refused):
        findings.write_workflow(
            tmp_path, "pass-1", "t1-w001", "t1", f"x: {TOKEN}".encode(),
            findings.with_token(NEEDLES, TOKEN), REFUSAL,
        )  # fmt: skip


def test_a_workflow_id_that_is_not_tester_scoped_or_is_oversize_is_refused(tmp_path: Path) -> None:
    for ident, tester, blob in (
        ("t2-w001", "t1", WORKFLOW), ("../x", "t1", WORKFLOW), ("t1-w001", "T 1", WORKFLOW),
        ("qamark1-w1", "qamark1", WORKFLOW), ("t1-w001", "t1", b"x" * 32769),
        ("t1-w001", "t1", b""),
    ):  # fmt: skip
        with pytest.raises(findings.Refused):
            findings.write_workflow(tmp_path, "pass-1", ident, tester, blob, NEEDLES, REFUSAL)
    findings.write_workflow(tmp_path, "pass-1", "t1-w001", "t1", b"x" * 32768, NEEDLES, REFUSAL)


# Events: separate records, no kind, no text ----------------------------------------------------
def test_an_event_is_written_once_under_events_and_listed_in_the_pass_record(
    tmp_path: Path,
) -> None:
    pair(tmp_path)
    path = findings.write_event(tmp_path, "pass-1", "t1-ev001", "stall", "t1", "run", 2)
    assert path == tmp_path / "pass-1" / "events" / "t1-ev001.toml"
    assert findings.read_event(path.read_text()) == {
        "schema_version": 1, "event": "stall", "tester": "t1", "step": "run", "count": 2,
    }  # fmt: skip
    findings.write_event(tmp_path, "pass-1", "t1-ev002", "stall", "t1", "run", 3)
    findings.write_event(tmp_path, "pass-1", "t1-ev003", "candidate-refused", "t1", "export", 1)
    with pytest.raises(io.AlreadyPublished):
        findings.write_event(tmp_path, "pass-1", "t1-ev001", "stall", "t1", "run", 2)
    put(tmp_path, record())
    findings.write_triage(tmp_path, "pass-1", "t1-001", "v1")
    text = findings.publish(
        tmp_path, "pass-1", NEEDLES, REFUSAL, records_dir=tmp_path / "rec"
    ).read_text()
    assert "Findings: 1" in text
    assert "| stall | 5 |" in text and "| candidate-refused | 1 |" in text


@pytest.mark.parametrize(
    "args",
    [
        ("t1-ev001", "crash", "t1", "run", 1),  # not in EVENTS
        ("t1-ev001", "stall", "t1", "Run Step", 1),  # step grammar
        ("t1-ev001", "stall", "T 1", "run", 1),
        ("t1-ev001", "stall", "t1", "run", -1),
        ("t1-ev001", "stall", "t1", "run", True),
        ("t1-ev001", "stall", "t1", "run", 10**9),
        ("../x", "stall", "t1", "run", 1),
        ("t2-ev001", "stall", "t1", "run", 1),  # not tester-scoped
    ],
)
def test_a_malformed_event_is_refused_and_writes_nothing(tmp_path: Path, args: tuple) -> None:
    with pytest.raises(findings.Refused) as err:
        findings.write_event(tmp_path, "pass-1", *args)
    assert err.value.__context__ is None
    assert not (tmp_path / "pass-1").exists()


def test_an_event_reader_is_strict() -> None:
    good = findings._render({"event": "stall", "tester": "t1", "step": "run", "count": 2}).decode()
    assert findings.read_event(good)["count"] == 2
    for bad in (
        good.replace('"stall"', '"nope"'),
        good.replace("count = 2", 'count = "2"'),
        good.replace("schema_version = 1", "schema_version = 2"),
        good.replace('step = "run"\n', ""),
        "[[",
    ):
        with pytest.raises(findings.ReaderError):
            findings.read_event(bad)


def test_a_bug_in_a_pass_needs_its_repro_file_to_publish(tmp_path: Path) -> None:
    put(tmp_path, bug(), artifacts=REPRO)
    findings.write_triage(tmp_path, "pass-1", "t1-001", "confirmed")
    (tmp_path / "pass-1" / "t1-001.repro.sh").unlink()
    with pytest.raises(findings.Refused, match="repro"):
        findings.publish(tmp_path, "pass-1", NEEDLES, REFUSAL, records_dir=tmp_path / "rec")


@pytest.mark.parametrize("shown", ["1.0.0rc1", "1.0.0a2", "1.0.0b3", "1.0.0rc1.dev4", "1.0.0-rc.1"])
def test_a_release_candidate_version_is_a_version(shown: str) -> None:
    # Python packages spell a pre-release with no separator (PEP 440), and the 0.1.0 rc is QA'd.
    assert findings.STRUCTURAL["cli_version"](shown)
    assert not findings.STRUCTURAL["cli_version"]("1.0.0rc")


# DOC_REF and the checklist group (S3a) -------------------------------------------------------------


def pages(tmp_path: Path) -> Path:
    folder = tmp_path / "pages"
    folder.mkdir(exist_ok=True)
    (folder / "cli-reference.md").write_text("one\ntwo\nthree\n")
    return folder


@pytest.mark.parametrize(
    ("value", "ok"),
    [
        ("docs/cli-reference.md:1", True),
        ("docs/cli-reference.md:3", True),
        ("docs/cli-reference.md:4", False),  # past the last line
        ("docs/cli-reference.md:0", False),
        ("docs/cli-reference.md:01", False),
        ("docs/cli-reference.md:1\n", False),  # a trailing newline
        ("docs/missing.md:1", False),
        ("docs/../cli-reference.md:1", False),
        ("cli-reference.md:1", False),
        ("I1", True),
        ("I7", True),
        ("I8", False),
        ("I1 ", False),
        ("", False),
    ],
)
def test_the_doc_reference_rule(tmp_path: Path, value: str, ok: bool) -> None:
    assert findings.doc_ref_ok(value, pages(tmp_path)) is ok


def test_a_doc_reference_cannot_match_without_a_docs_copy() -> None:
    assert findings.doc_ref_ok("I1", None) and not findings.doc_ref_ok("docs/a.md:1", None)


def test_a_docs_finding_with_a_bad_reference_is_refused(tmp_path: Path) -> None:
    rec = kind_record("docs", doc="docs/cli-reference.md:4")
    with pytest.raises(findings.Refused, match="doc is not"):
        put(tmp_path, rec, docs=pages(tmp_path))
    assert not (tmp_path / "pass-1").exists()
    put(tmp_path, kind_record("docs", doc="docs/cli-reference.md:3"), docs=pages(tmp_path))


def test_a_line_that_exists_only_in_the_checkout_is_refused(tmp_path: Path) -> None:
    rec = kind_record("docs", doc="docs/cli-reference.md:150")
    with pytest.raises(findings.Refused):
        put(tmp_path, rec, docs=pages(tmp_path))  # DOCS has 200 lines, the pass copy has 3


def test_a_matching_reference_still_gets_the_needles_scan(tmp_path: Path) -> None:
    folder = pages(tmp_path)
    (folder / "qamark0042.md").write_text("x\n")
    with pytest.raises(findings.Refused, match="needle"):
        put(tmp_path, kind_record("docs", doc="docs/qamark0042.md:1"), docs=folder)


def test_a_matching_reference_skips_the_corpus_lookup_but_free_text_does_not(
    tmp_path: Path,
) -> None:
    refusal = sweep.RefusalSet.build([1, 3])
    rec = kind_record("usability", expected="docs/cli-reference.md:3", actual="plain words")
    _write(tmp_path, "pass-1", rec, NEEDLES, refusal)
    bad = kind_record("usability", id="t1-002", expected="the value 3 is wrong", actual="plain")
    with pytest.raises(findings.Refused, match="expected"):
        _write(tmp_path, "pass-1", bad, NEEDLES, refusal)


def test_an_l1_record_carries_the_stamped_checklist_group(tmp_path: Path) -> None:
    path = put(tmp_path, record(group="library", checklist_group="LIB"))
    assert findings.read_record(path.read_text())["checklist_group"] == "LIB"


@pytest.mark.parametrize(
    "over",
    [
        {"checklist_group": "SCAN"},  # maps to scan, not run
        {"checklist_group": "NOPE"},
        {"layer": "L3", "persona": "P1", "checklist_group": "RUN"},  # only L1 has one
    ],
)
def test_a_checklist_group_that_does_not_fit_is_refused(tmp_path: Path, over: dict) -> None:
    with pytest.raises(findings.Refused):
        put(tmp_path, record(**over))


def test_an_l1_record_without_a_checklist_group_is_refused_but_still_readable(
    tmp_path: Path,
) -> None:
    rec = {k: v for k, v in record().items() if k != "checklist_group"}
    with pytest.raises(findings.Refused, match="checklist_group"):
        put(tmp_path, rec)
    legacy = findings._render(rec).decode()
    assert "checklist_group" not in findings.read_record(legacy)  # an older file reads


def test_a_candidate_cannot_set_the_checklist_group(tmp_path: Path) -> None:
    candidate = {k: v for k, v in record().items() if k not in findings.CONTEXT_FIELDS}
    with pytest.raises(findings.ReaderError):
        findings.read_candidate(findings._render(candidate | {"checklist_group": "RUN"}).decode())
    with pytest.raises(findings.Refused, match="only the harness"):
        findings.write(
            tmp_path, "pass-1", candidate | {"checklist_group": "RUN"}, NEEDLES, REFUSAL,
            context=findings.HarnessContext(tester="t1", **{
                k: str(record()[k]) for k in findings.CONTEXT_FIELDS if k in record()
            }),
        )  # fmt: skip


def test_every_printable_field_is_text_a_bool_or_a_ranged_number() -> None:
    """The closed output list: a new numeric field cannot be added without a range."""
    for name, kind in findings.FIELDS.items():
        assert kind in (str, bool) or name in findings.RANGES, name
