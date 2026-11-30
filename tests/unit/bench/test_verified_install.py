"""AT-4 install and identity part of PERF-GUIDE (S3a-1).

`verified_install` and `identity_matches` are the two pieces the smoke recorder and the benchmark
release run share. The smoke and recorder suites prove the old behavior is unchanged; these tests
prove the shared pieces themselves.
"""

from __future__ import annotations

import importlib.util
import json
from collections.abc import Callable
from pathlib import Path

import pytest
from packaging_tools import _verified_install as vi
from packaging_tools import candidate as cand
from packaging_tools import smoke_install as smoke

ROOT = Path(__file__).resolve().parents[3]
_SPEC = importlib.util.spec_from_file_location(
    "record_smoke_for_s3a1", ROOT / "scripts" / "release" / "record_smoke.py"
)
record_smoke = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(record_smoke)

SUMS = "c" * 64
RECORD = {
    "schema": cand.SCHEMA,
    "cli_version": "1.0.0",
    "cli_sha": "a" * 40,
    "engine_tag": "v0.28.5",
    "engine_commit": "b" * 40,
    "sha256sums_sha256": SUMS,
}


def _same(**changes: str) -> dict[str, str]:
    fields = {"cli_version": "1.0.0", "engine_version": "0.28.5", "sha256sums_sha256": SUMS}
    return {**fields, **changes}


# identity_matches ------------------------------------------------------------------------


def test_identity_matches_the_candidate_it_names() -> None:
    assert cand.identity_matches(RECORD, **_same())


@pytest.mark.parametrize(
    "change",
    [
        {"cli_version": "1.0.1"},
        {"cli_version": "1.0.0+local"},
        {"cli_version": " 1.0.0"},
        {"sha256sums_sha256": "d" * 64},
        {"engine_version": "0.28.4"},
        {"engine_version": "v0.28.5"},
        {"engine_version": ""},
    ],
    ids=["patch", "build-suffix", "space", "sums", "engine", "double-v", "empty-engine"],
)
def test_identity_refuses_any_one_differing_field(change: dict[str, str]) -> None:
    assert not cand.identity_matches(RECORD, **_same(**change))


def test_the_recorder_decides_identity_through_identity_matches(monkeypatch) -> None:
    summary = {"cli_version": "9.9.9", "engine_version": "0.0.1", "sha256sums_sha256": "e" * 64}
    monkeypatch.setattr(record_smoke, "identity_matches", lambda record, **kw: True)
    record_smoke.check_match(summary, RECORD)  # the shared rule said yes
    monkeypatch.setattr(record_smoke, "identity_matches", lambda record, **kw: False)
    with pytest.raises(record_smoke.Refused) as refused:
        record_smoke.check_match({**summary, "cli_version": "1.0.0"}, RECORD)
    assert refused.value.code == "smoke_candidate_mismatch"


def test_a_candidate_record_without_schema_is_refused(tmp_path: Path) -> None:
    record = {k: v for k, v in RECORD.items() if k != "schema"}
    path = tmp_path / "candidate.json"
    path.write_text(json.dumps(record))
    with pytest.raises(ValueError, match="candidate_fields"):
        cand.read_candidate(path)
    path.write_text(json.dumps(RECORD))
    assert cand.read_candidate(path) == RECORD


# verified_install ------------------------------------------------------------------------


class _Fake:
    """Stands in for VerifiedInstall: records the step order and fails or raises on request."""

    def __init__(self, root: Path, fail: str | None = None, boom: str | None = None) -> None:
        self.root = root
        self.ran: list[str] = []
        self._fail = fail
        self._boom = boom
        for step in vi.INSTALL_STEPS:
            setattr(self, step, self._step(step))

    def _step(self, name: str) -> Callable[[], None]:
        def run() -> None:
            self.ran.append(name)
            (self.root / name).write_text("x")
            if name == self._fail:
                raise vi.StepFailed("smoke_install_failed")
            if name == self._boom:
                raise KeyError("secret-looking text")

        return run


def test_verified_install_is_the_module_the_smoke_uses() -> None:
    assert smoke.verified_install is vi.verified_install
    assert smoke._Candidate.__mro__[1] is vi.VerifiedInstall
    assert vi.INSTALL_STEPS == cand.SMOKE_STEPS[: len(vi.INSTALL_STEPS)]
