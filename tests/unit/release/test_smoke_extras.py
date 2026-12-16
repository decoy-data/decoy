"""The smoke steps for the bundled extras and the one call that runs the installed slot.

The steps run against a fake of the installed bundle: canned `decoy` answers and canned slot
interpreter answers, so each step is proved to pass on the right answer and fail on a wrong one.
The slot check at the end runs the real `verify_extracted` on a small tree.
"""

from __future__ import annotations

import csv
import io
import json
import subprocess
import sys
import urllib.request
from pathlib import Path

import pytest
from packaging_tools import _verified_install as vi
from packaging_tools import smoke_extras as se
from packaging_tools._verified_install import StepFailed, VerifiedInstall

from decoy.distribution import manifest as manifest_mod
from decoy.distribution.signing import canonical_bytes


def _done(rc: int = 0, out: str = "") -> subprocess.CompletedProcess:
    return subprocess.CompletedProcess([], rc, out, "")


def _otlp(*names: str) -> bytes:
    """An OTLP export request body with one span per name."""
    from opentelemetry.proto.collector.trace.v1.trace_service_pb2 import ExportTraceServiceRequest

    msg = ExportTraceServiceRequest()
    scope = msg.resource_spans.add().scope_spans.add()
    for name in names:
        scope.spans.add().name = name
    return msg.SerializeToString()


class Slot(se.ExtraChecks):
    """The installed bundle, reduced to what the steps ask of it."""

    def __init__(self, root: Path, **answers) -> None:
        self.root = root
        self.pubkey_path = root / "pub.pem"
        self.answers = answers
        self.slot_calls: list[tuple[str, ...]] = []
        self.runs: list[tuple[str, ...]] = []
        self.envs: list[dict[str, str] | None] = []
        (root / "slot" / "python" / "bin").mkdir(parents=True)

    def bundle_python(self) -> Path:
        return self.root / "slot" / "python" / "bin" / "python3"

    def _workdir(self, name: str) -> Path:
        path = self.root / name
        path.mkdir()
        return path

    def _slot_run(self, *args: str, cwd=None):
        self.slot_calls.append(args)
        if "verify_extracted" in args[-3:-1] or "-m" in args:
            return self.answers["verify"](args)
        code = args[1] if args[0] == "-c" else args[-1]
        if "ExportTraceServiceRequest" in code:  # the decode runs for real, on the bodies it names
            return subprocess.run(
                [sys.executable, "-I", "-c", code, *args[2:]], capture_output=True, text=True
            )
        if "importlib.metadata" in code:
            return self.answers.get("model_version", _done(0, "3.8.0\n"))
        if "get_default_registry" in code:
            return self.answers.get("binding", _done(0, "True\n"))
        return self.answers.get("imports", _done(0))

    def _decoy(self, *args: str, cwd=None, extra_env=None):
        self.envs.append(extra_env)
        self.runs.append(args)
        if args[0] == "models":
            return self.answers.get("models", _done(0, json.dumps(_MODELS)))
        name = args[1].removesuffix(".yaml")
        if "--otel-endpoint" in args:
            body = self.answers.get("otel_body", _otlp("decoy.phase.x", "decoy.run"))
            if body is not None:
                url = args[args.index("--otel-endpoint") + 1]
                urllib.request.urlopen(urllib.request.Request(url, data=body), timeout=5).close()
        written = cwd / "out" / "run-1" / "masked.csv"
        written.parent.mkdir(parents=True, exist_ok=True)
        written.write_text(self.answers["output"][name](cwd), encoding="utf-8")
        payload = {"status": "ok", "outputs": [{"table": "t", "path": str(written)}]}
        return _done(0, json.dumps(payload))


_MODELS = {
    "models": [{"source": "classifier", "available": True}, {"source": "ner", "available": True}]
}


def _ner(cwd: Path) -> str:
    return f'"id","body"\n"1","{se.NER_EXPECTED}"\n'


def _geo(cwd: Path) -> str:
    return '"pos"\n' + f'"{se.GEO_CELL}"\n' * 5


def _shift(cwd: Path) -> str:
    return '"day"\n"2024-02-29"\n'


def _people(cwd: Path) -> str:
    return se.MIMESIS_EXPECTED.read_text(encoding="utf-8")


def _slot(tmp_path: Path, **override) -> Slot:
    answers = {
        "output": {"ner": _ner, "geo": _geo, "date_shift": _shift, "mimesis": _people},
        "verify": lambda args: _done(0, "OK: bundle manifest verified\n"),
    }
    answers.update(override)
    return Slot(tmp_path, **answers)


@pytest.mark.parametrize(
    "step", ["models", "ner", "geo", "imports", "date_shift", "mimesis", "slot_verify"]
)
def test_each_step_passes_on_the_right_answers(tmp_path, step):
    getattr(_slot(tmp_path), step)()


def test_models_fails_when_the_model_is_missing_or_another_version(tmp_path):
    gone = {"models": [{"source": "ner", "available": False}]}
    for answers in (
        {"models": _done(0, json.dumps(gone))},
        {"model_version": _done(0, "3.7.0\n")},
        {"model_version": _done(1, "")},
        {"models": _done(0, "not json")},
    ):
        with pytest.raises(StepFailed) as err:
            _slot(tmp_path / str(len(str(answers))), **answers).models()
        assert err.value.code == "smoke_models_failed"


@pytest.mark.parametrize(
    ("step", "output", "code"),
    [
        ("ner", "id,body\n1,[REDACTED:person_name] lives in Paris.\n", "smoke_ner_failed"),
        ("ner", f"id,body\n1,{se.NER_TEXT}\n", "smoke_ner_failed"),
        ("geo", "pos\n" + "8928308281fffff\n" * 5, "smoke_geo_failed"),
        ("date_shift", "day\n2024-02-28\n", "smoke_date_shift_failed"),
    ],
)
def test_pipeline_steps_fail_on_a_wrong_output(tmp_path, step, output, code):
    slot = _slot(tmp_path, output={step: lambda cwd: output})
    with pytest.raises(StepFailed) as err:
        getattr(slot, step)()
    assert err.value.code == code


def test_a_run_that_writes_no_output_fails(tmp_path):
    slot = _slot(tmp_path)
    slot._decoy = lambda *a, cwd=None, extra_env=None: _done(1, "{}")
    with pytest.raises(StepFailed) as err:
        slot.ner()
    assert err.value.code == "smoke_ner_failed"


def test_imports_fail_when_a_package_is_missing(tmp_path):
    with pytest.raises(StepFailed) as err:
        _slot(tmp_path, imports=_done(1)).imports()
    assert err.value.code == "smoke_imports_failed"


def test_the_import_check_names_all_three_packages():
    assert all(name in se._IMPORTS for name in ("boto3", "google.cloud.storage", "decoy.telemetry"))


def test_the_otel_export_reaches_a_loopback_collector_with_a_run_span(tmp_path):
    slot = _slot(tmp_path)
    slot.imports()
    assert any("--otel-endpoint" in run for run in slot.runs)


@pytest.mark.parametrize(
    "body",
    [None, b"other span", b"\x0a\x09decoy.run", _otlp("decoy.phase.x"), _otlp("decoy.run.extra")],
    ids=["no-request", "other-bytes", "raw-name-bytes", "other-span", "longer-name"],
)
def test_the_otel_step_fails_unless_a_decoded_span_is_named_decoy_run(tmp_path, body):
    with pytest.raises(StepFailed) as err:
        _slot(tmp_path, otel_body=body).imports()
    assert err.value.code == "smoke_imports_failed"


def test_the_otel_step_fails_when_the_slot_cannot_decode(tmp_path):
    slot = _slot(tmp_path)
    real = slot._slot_run
    slot._slot_run = lambda *a, **k: _done(1) if "ExportTraceServiceRequest" in a[1] else real(*a)
    with pytest.raises(StepFailed) as err:
        slot.imports()
    assert err.value.code == "smoke_imports_failed"


def test_the_otel_step_fails_when_the_exporter_cannot_be_imported(tmp_path):
    slot = _slot(tmp_path, imports=_done(1, ""))
    with pytest.raises(StepFailed) as err:
        slot.imports()
    assert err.value.code == "smoke_imports_failed"
    assert slot.runs == []


def test_the_model_pin_is_read_from_the_release_inputs(tmp_path, monkeypatch):
    inputs = tmp_path / "inputs.toml"
    inputs.write_text('[ner_model]\nname = "en_core_x"\nversion = "9.9.9"\n', encoding="utf-8")
    monkeypatch.setattr(se, "RELEASE_INPUTS", inputs)
    assert se.expected_ner_model() == ("en-core-x", "9.9.9")
    slot = _slot(tmp_path / "s", model_version=_done(0, "9.9.9\n"))
    slot.models()
    with pytest.raises(StepFailed):
        _slot(tmp_path / "t").models()  # the default fake reports 3.8.0, not the pinned 9.9.9


def test_date_shift_and_mimesis_are_keyed_with_a_private_secret(tmp_path):
    slot = _slot(tmp_path)
    slot.date_shift()
    slot.mimesis()
    keyed = [r for r in slot.runs if "--mask-secret" in r]
    assert len(keyed) == 3  # one date shift run and two Mimesis runs
    secret = tmp_path / "smoke-test-secret"
    assert secret.stat().st_mode & 0o777 == 0o600
    assert {r[r.index("--mask-secret") + 1] for r in keyed} == {f"file:{secret}"}


def _expected_rows() -> list[list[str]]:
    return list(csv.reader(io.StringIO(se.MIMESIS_EXPECTED.read_text(encoding="utf-8"))))


def test_mimesis_fails_when_a_provider_is_not_bound(tmp_path):
    with pytest.raises(StepFailed) as err:
        _slot(tmp_path, binding=_done(0, "False\n")).mimesis()
    assert err.value.code == "smoke_mimesis_failed"


def _echo_input(cwd: Path) -> str:
    return (cwd / "input.csv").read_text(encoding="utf-8")


def _text(rows: list[list[str]]) -> str:
    return "\n".join(",".join(row) for row in rows) + "\n"


def _changed(row_index: int, cell: int) -> str:
    rows = _expected_rows()
    rows[row_index][cell] += "x"
    return _text(rows)


@pytest.mark.parametrize("second_run", [_changed(1, 0), _changed(5, 4)], ids=["name", "email"])
def test_mimesis_fails_when_the_second_run_differs(tmp_path, second_run):
    calls = iter([_text(_expected_rows()), second_run])
    slot = _slot(tmp_path, output={"mimesis": lambda cwd: next(calls)})
    with pytest.raises(StepFailed) as err:
        slot.mimesis()
    assert err.value.code == "smoke_mimesis_failed"


@pytest.mark.parametrize(
    "output",
    [
        lambda cwd: "name,first,last,full,email\n" + ",,,,\n" * 5,
        _echo_input,
        lambda cwd: _text([_expected_rows()[0]] + [_expected_rows()[1]] * 5),
        lambda cwd: _changed(3, 2),
        lambda cwd: _text(_expected_rows()[:-1]),
        lambda cwd: _text(list(reversed(_expected_rows()))),
    ],
    ids=["all-empty", "passthrough", "same-row-five-times", "one-cell", "short", "reordered"],
)
def test_mimesis_fails_on_any_output_but_the_expected_rows(tmp_path, output):
    with pytest.raises(StepFailed) as err:
        _slot(tmp_path, output={"mimesis": output}).mimesis()
    assert err.value.code == "smoke_mimesis_failed"


def test_the_expected_mimesis_file_has_five_distinct_rows_and_changes_every_cell():
    header, *rows = _expected_rows()
    assert header == se.MIMESIS_HEADER.split(",")
    assert len(rows) == 5 and len({tuple(row) for row in rows}) == 5
    source = [row.split(",") for row in se.MIMESIS_ROWS.split("\n")]
    for new_row, old_row in zip(rows, source, strict=True):
        assert len(new_row) == len(old_row) == 5
        assert all(new and new != old for new, old in zip(new_row, old_row, strict=True))
    assert all("@" in row[-1] for row in rows)


def test_the_mimesis_binding_check_covers_the_five_adopted_providers():
    assert se.MIMESIS_PROVIDERS == (
        "person_name",
        "person_first_name",
        "person_last_name",
        "person_full_name",
        "person_email",
    )
    assert "MimesisAdapter" in se._BINDING


def test_steps_are_the_smoke_steps_in_order():
    from packaging_tools import candidate as cand

    tail = cand.SMOKE_STEPS[len(cand.INSTALL_STEPS) :]
    assert tail[-1] == "cleanup" and tail[-2] == "slot_verify"
    assert all(callable(getattr(se.ExtraChecks, s, None)) for s in tail[5:-1])


# --- the shared call into the slot ------------------------------------------------------------


@pytest.fixture
def install(tmp_path, monkeypatch):
    root = tmp_path / "root"
    python = root / "home" / "current" / "python" / "bin" / "python3"
    python.parent.mkdir(parents=True)
    python.write_text("#!/bin/sh\n", encoding="utf-8")
    seen: list[tuple[list[str], dict]] = []

    def run(argv, **kwargs):
        seen.append((list(argv), kwargs))
        return _done(0, "x")

    monkeypatch.setattr(vi.subprocess, "run", run)
    run_install = VerifiedInstall(
        dist=tmp_path,
        candidate_path=tmp_path,
        pubkey_path=tmp_path,
        target="linux-x86_64",
        root=root,
    )
    return run_install, python, seen


def test_every_slot_call_is_isolated_and_writes_no_bytecode(install):
    run_install, python, seen = install
    run_install._slot_run("-m", "decoy.distribution.selfcheck")
    run_install._bundle_python("print(1)")
    assert [argv for argv, _ in seen] == [
        [str(python), "-I", "-B", "-m", "decoy.distribution.selfcheck"],
        [str(python), "-I", "-B", "-c", "print(1)"],
    ]
    for _, kwargs in seen:
        assert kwargs["env"]["PYTHONDONTWRITEBYTECODE"] == "1"


def test_the_launcher_child_environment_also_writes_no_bytecode(install):
    run_install, _, _ = install
    assert run_install._env()["PYTHONDONTWRITEBYTECODE"] == "1"


# --- the last step: a dirty slot -------------------------------------------------------------


def _real_verify(slot_dir: Path):
    def verify(args):
        argv = [
            sys.executable,
            "-I",
            "-B",
            "-m",
            "decoy.distribution.verify_extracted",
            str(slot_dir),
        ]
        return subprocess.run(argv, capture_output=True, text=True)

    return verify


def _seal(slot_dir: Path) -> None:
    manifest = manifest_mod.compute_manifest(slot_dir, version="1.0.0", target="linux-x86_64")
    (slot_dir / manifest_mod.MANIFEST_NAME).write_bytes(canonical_bytes(manifest))


def test_slot_verify_passes_on_a_clean_slot_and_fails_when_a_cache_file_is_added(tmp_path):
    slot_dir = tmp_path / "slot"
    slot = _slot(tmp_path, verify=_real_verify(slot_dir))
    (slot_dir / "python" / "a.txt").write_text("a", encoding="utf-8")
    _seal(slot_dir)
    slot.slot_verify()
    cache = slot_dir / "python" / "__pycache__"
    cache.mkdir()
    (cache / "x.cpython-312.pyc").write_bytes(b"\0")
    with pytest.raises(StepFailed) as err:
        slot.slot_verify()
    assert err.value.code == "smoke_slot_dirty"


def test_the_docs_and_help_name_the_five_mimesis_providers_not_a_wildcard():
    from decoy.cli import explain

    root = Path(__file__).resolve().parents[3]
    texts = [
        (root / "docs" / "install.md").read_text(encoding="utf-8"),
        (root / "README.md").read_text(encoding="utf-8"),
        Path(explain.__file__).read_text(encoding="utf-8"),
    ]
    for text in texts:
        assert "person_*" not in text
        assert all(name in text for name in se.MIMESIS_PROVIDERS)
