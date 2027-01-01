"""Run one boundary scenario through the CLI entry and reduce it to a record.

A record holds only what a user sees: the exit code, the `--json` document, the warning and error
codes on stderr, the files delivered and their SHA-256, and (for scenarios that name them) the
evidence manifest, the human text and the progress events. Everything that changes between two
recordings of the same behavior (times, scratch paths, producer versions) is replaced by a token.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import uuid
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone, tzinfo
from pathlib import Path
from typing import Any

import pytest
from typer.testing import CliRunner

from decoy.__main__ import app
from decoy.cli.evidence import manifest_hash_ok
from decoy.cli.io import new_run_id
from decoy.cli.run import _progress
from tests.e2e.run_boundary._project import PIPELINE, Shape, write_project

T_TIME, T_VERSION, T_SECONDS, T_ID, T_ROOT = "<time>", "<version>", "<seconds>", "<id>", "<root>"
T_MARKER = "<marker>"
_EPOCH = datetime(2026, 1, 1, tzinfo=timezone.utc)
_TIME_KEYS = {"started_at", "finished_at", "run_timestamp"}
_SECONDS_KEYS = {"elapsed_s", "elapsed", "duration_s", "peak_rss_mb", "peak_rss_bytes"}
_VERSION_KEYS = {"cli_version", "engine_version", "registry_version"}
_ID_KEYS = {"invocation_id", "run_id"}
_HOST_KEYS = {"resources"}  # threads and memory limits follow the machine
_DIGEST_KEYS = {"evidence", "result"}  # under `library`: the digest of a record that holds times
_ISO = re.compile(r"\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:Z|[+-]\d{2}:\d{2})?")
_UUID = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}")
_SECONDS = re.compile(r"\b\d+(?:\.\d+)?\s?(?:ms|s)\b")
_STDERR_LINE = re.compile(
    r"^(warning|error): (?:\[([a-z0-9_.]+)\]|([a-z][a-z0-9_.]*):)?", re.MULTILINE
)
_HEX12 = re.compile(r"\b[0-9a-f]{12}\b")
_BOX = re.compile(r"[\u2500-\u257f]")
# The machine's own memory in the memory line. The job's need beside it stays as recorded. Only the
# whole assessment line matches, so another sentence with the same words is recorded as written.
_MEMORY_LINE = re.compile(
    r"(Memory: this job may need about \d+\.\d GB and this (?:computer has|container allows)) "
    r"\d+\.\d( GB\.)"
)
_VERSION_TEXT = re.compile(
    r"(\b(?:engine|cli|registry|producer)_version\b['\"]?:?\s*['\"]?)[\w.+\-]+"
)
_HERMETIC_PREFIXES = ("AWS_", "GOOGLE_", "GCLOUD", "AZURE_")
CLOCK_SEED = 0  # run n starts n seconds after the epoch, with the invocation id below


def invocation_id(n: int) -> str:
    return str(uuid.UUID(int=0x4000_8000_0000_0000_0000 + n))


def start_time(n: int) -> datetime:
    return _EPOCH + timedelta(seconds=n)


class _Clock(datetime):
    """`datetime` whose `now()` is the start time of the run being recorded."""

    current = _EPOCH

    @classmethod
    def now(cls, tz: tzinfo | None = None) -> datetime:  # type: ignore[override]
        return cls.current.astimezone(tz) if tz else cls.current.replace(tzinfo=None)


@dataclass
class Capture:
    """What one command printed and where it left things."""

    exit_code: int
    stdout: str
    stderr: str
    progress: list[str] = field(default_factory=list)


@dataclass
class Session:
    """One scratch project and the fixed identity of its runs."""

    root: Path
    monkeypatch: pytest.MonkeyPatch
    runs: int = 0
    last_run_id: str = ""
    events: list[Any] = field(default_factory=list)

    def start(self) -> None:
        self.monkeypatch.chdir(self.root)

    def invoke(self, args: list[str], *, record_progress: bool = False) -> Capture:
        """Run `decoy <args>` as run number `runs + 1`: a fixed id and a fixed clock."""
        self.runs += 1
        ident, clock = invocation_id(self.runs), start_time(self.runs)
        _Clock.current = clock
        self.last_run_id = new_run_id(clock, ident)
        from decoy.cli.io import _layout
        from decoy.cli.run import _flow

        self.monkeypatch.setattr(_flow, "mint_invocation_id", lambda: ident)
        self.monkeypatch.setattr(_flow, "datetime", _Clock)
        self.monkeypatch.setattr(_layout, "datetime", _Clock)
        self.events = []
        if record_progress:
            self._tap_progress()
        result = CliRunner().invoke(app, args)
        events = [row for row in map(_event_row, self.events) if row is not None]
        return Capture(result.exit_code, result.stdout, result.stderr, events)

    def _tap_progress(self) -> None:
        real = _progress.build
        events = self.events

        def build() -> _progress.ProgressFanout:
            fanout = real()
            fanout.add(events.append)
            return fanout

        self.monkeypatch.setattr(_progress, "build", build)


def _event_row(event: object) -> str | None:
    """`kind:name:status:table` of an event, or None for a rate sample (its count follows timing)."""
    from decoy_engine.progress import event_to_dict

    row = event_to_dict(event)
    if row.get("kind") == "rate":
        return None
    name = row.get("name") or row.get("phase") or ""
    return f"{row.get('kind')}:{name}:{row.get('status') or ''}:{row.get('table') or ''}"


def hermetic(monkeypatch: pytest.MonkeyPatch, home: Path) -> None:
    """No network keys, no user config, one fixed home."""
    for name in list(os.environ):
        if name.startswith(_HERMETIC_PREFIXES):
            monkeypatch.delenv(name)
    home.mkdir(parents=True, exist_ok=True)
    monkeypatch.setenv("DECOY_HOME", str(home))
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("NO_COLOR", "1")
    monkeypatch.setenv("COLUMNS", "200")


def make_session(base: Path, shape: Shape, monkeypatch: pytest.MonkeyPatch) -> Session:
    from tests.keyed_secret import TEST_MASK_SECRET, TEST_MASK_SECRET_ENV

    monkeypatch.setenv(TEST_MASK_SECRET_ENV, TEST_MASK_SECRET)
    hermetic(monkeypatch, base / "home")
    root = base / "proj"
    write_project(root, shape)
    session = Session(root, monkeypatch)
    session.start()
    return session


# --- reduction to a record ----------------------------------------------------------------


def _scrub_text(text: str, root: Path) -> str:
    for spelling in {str(root), str(root.resolve())}:
        text = text.replace(spelling, T_ROOT)
    text = _UUID.sub(T_ID, text)
    text = _ISO.sub(T_TIME, text)
    return _SECONDS.sub(T_SECONDS, text)


def normalize(value: object, root: Path, key: str = "") -> object:
    """The `--json` document with times, ids, versions and scratch paths tokenized."""
    if key in _HOST_KEYS:
        return "<host>"
    if isinstance(value, dict):
        if key == "library":
            value = {k: (T_ID if k in _DIGEST_KEYS else v) for k, v in value.items()}
        return {k: normalize(v, root, k) for k, v in value.items()}
    if isinstance(value, list):
        return [normalize(v, root, key) for v in value]
    return _leaf(value, root, key)


def _leaf(value: object, root: Path, key: str) -> object:
    if value is None or isinstance(value, bool):
        return value
    if key in _TIME_KEYS:
        return T_TIME
    if key in _SECONDS_KEYS and isinstance(value, (int, float)):
        return T_SECONDS
    if key in _VERSION_KEYS:
        return T_VERSION
    if key in _ID_KEYS:
        return T_ID
    return _scrub_text(value, root) if isinstance(value, str) else value


def parse_json(stdout: str) -> dict[str, Any] | None:
    """The one JSON document of a `--json` run; a leading warning line is skipped."""
    start = 0 if stdout.startswith("{") else stdout.find("\n{") + 1
    if start <= 0 and not stdout.startswith("{"):
        return None
    try:
        parsed = json.loads(stdout[start:])
    except ValueError:
        return None
    return parsed if isinstance(parsed, dict) else None


def stderr_codes(stderr: str) -> list[str]:
    """One `<kind>:<code>` per warning or error line, in order; `-` when the line has no code."""
    return [
        f"{kind}:{bracket or bare or '-'}" for kind, bracket, bare in _STDERR_LINE.findall(stderr)
    ]


def human_text(text: str, root: Path) -> list[str]:
    """Terminal text as lines: box drawing and column padding removed, times and ids tokenized."""
    lines = []
    for raw in _scrub_text(text, root).splitlines():
        line = " ".join(_BOX.sub(" ", raw).split())
        if found := _MEMORY_LINE.fullmatch(line):
            line = f"{found[1]} <ram>{found[2]}"
        if line:
            lines.append(_HEX12.sub(T_ID, line))
    return lines


def scrub_versions(text: str) -> str:
    """File text with the version fields tokenized (a plan artifact carries them)."""
    return _VERSION_TEXT.sub(lambda m: m.group(1) + T_VERSION, text)


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def tree(root: Path, folders: tuple[str, ...]) -> dict[str, str]:
    """Each delivered file under the given folders: relative path -> SHA-256.

    The `LATEST` pointer is left out (see `latest_state`). Folders hold no other file that
    carries a time, so a leftover stage or attempt file shows up as an extra entry.
    """
    out: dict[str, str] = {}
    for folder in folders:
        base = root / folder
        for path in sorted(_files(base)):
            if path.name == "LATEST":
                continue
            digest = T_MARKER if _is_marker(path) else sha256(path)
            out[path.relative_to(root).as_posix()] = digest
    return out


def _is_marker(path: Path) -> bool:
    """A stage marker or lock file: its bytes name this process, so only its presence counts."""
    return path.name == ".decoy-publication-stage" or path.name.endswith(".decoy-lock")


def _files(base: Path) -> Iterator[Path]:
    if not base.exists():
        return
    for path in base.rglob("*"):
        if path.is_file():
            yield path


def read_latest(root: Path) -> str | None:
    pointer = root / "out" / PIPELINE.parent.name / "LATEST"
    return pointer.read_text(encoding="utf-8").strip() if pointer.is_file() else None


def latest_state(before: str | None, after: str | None, own: str) -> str:
    """`this_run` only when `LATEST` names the run folder of the measured command itself."""
    if after is None:
        return "absent"
    if after == own:
        return "this_run"
    return "unchanged" if after == before else "other"


EVIDENCE_DROPPED = {
    "run_id",
    "run_timestamp",
    "cli_version",
    "engine_version",
    "manifest_hash",
    "timings",
    "signature",
    "signature_alg",
    "signature_key_id",
}


def project_evidence(path: Path, root: Path) -> dict[str, Any]:
    """The manifest as the record keeps it: keys, and every field no run identity touches.

    `manifest_hash` covers the run id and a time, so it is checked as written and then left out.
    """
    manifest = json.loads(path.read_text(encoding="utf-8"))
    if not manifest_hash_ok(manifest):
        raise AssertionError("the manifest's own manifest_hash does not verify")
    kept = {k: v for k, v in manifest.items() if k not in EVIDENCE_DROPPED}
    return {"keys": sorted(manifest), "fields": normalize(kept, root)}


RecordFn = Callable[[Session], dict[str, Any]]
