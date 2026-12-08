"""AT-S2a pin (RUN-STREAM S2-0): what base `decoy run --chunked` writes, as digests.

Each case of `_chunked_cases.py` runs `--chunked --chunk-size N`. The exit code, the files left
in the target directory, the sha256 of each and the Parquet schema (footer metadata included)
are compared with `chunked_digests.json`. S2a moves `--chunked` onto the strict stream and keeps
every entry equal; a change is a named exception in the S2a PR, never a re-record.

The digests depend on the pinned pyarrow (row-group layout, `created_by`). Re-record on main
after a pyarrow bump, with `python -m tests.e2e.run_stream.test_chunked_unified --record`.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import sys
import tempfile
from pathlib import Path
from typing import Any

import pyarrow as pa
import pyarrow.parquet as pq
import pytest
import yaml
from typer.testing import CliRunner

from decoy.__main__ import app
from tests.e2e.run_stream._chunked_cases import CASES
from tests.keyed_secret import TEST_MASK_SECRET, TEST_MASK_SECRET_ENV
from tests.native_waiver import waive_companion_requirement

pytestmark = pytest.mark.usefixtures("mask_secret")

DIGESTS = Path(__file__).resolve().with_name("chunked_digests.json")
KEYS = sorted(f"{c.name}@{n}" for c in CASES.values() for n in c.sizes)

runner = CliRunner()


def _files_in(dirs: set[Path], run_state: Path) -> dict[Path, str]:
    # `run_state` is the one folder the run owns (evidence and run records, different on every
    # run). Any other file under a target directory, nested or not, counts, whatever its name.
    return {
        p: hashlib.sha256(p.read_bytes()).hexdigest()
        for d in dirs
        for p in sorted(d.rglob("*"))
        if p.is_file() and not p.resolve().is_relative_to(run_state)
    }


def observe(root: Path, key: str, *flags: str) -> dict[str, Any]:
    """Run one `name@size` key under `root` and describe what the run left behind.

    The files are the declared targets plus any file the run created or changed beside them. A
    file that was there before and is gone after is listed as removed."""
    name, _, size = key.partition("@")
    root.mkdir()
    cfg = CASES[name].build(root)
    targets = {Path(t["path"]) for t in yaml.safe_load(cfg.read_text())["targets"].values()}
    dirs = {t.parent for t in targets}
    run_state = (root / ".decoy").resolve()
    before = _files_in(dirs, run_state)
    result = runner.invoke(app, ["run", str(cfg), "--chunked", "--chunk-size", size, *flags])
    after = _files_in(dirs, run_state)
    left = {p: h for p, h in after.items() if p in targets or before.get(p) != h}

    def rel(p: Path) -> str:
        return str(p.relative_to(root))

    return {
        "exit": result.exit_code,
        "files": {rel(p): h for p, h in left.items()},
        "removed": sorted(rel(p) for p in before if p not in after),
        "schemas": {
            rel(p): pq.read_schema(p).to_string(show_schema_metadata=True)
            for p in left
            if p.suffix == ".parquet"
        },
    }


def _expected() -> dict[str, Any]:
    return json.loads(DIGESTS.read_text(encoding="utf-8"))


def test_digest_file_matches_the_pinned_pyarrow_and_the_case_set() -> None:
    expected = _expected()
    assert expected["pyarrow"] == pa.__version__, "pyarrow moved: re-record on main first"
    assert sorted(expected["entries"]) == KEYS


@pytest.mark.parametrize("key", KEYS)
def test_chunked_digests(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, key: str) -> None:
    monkeypatch.chdir(tmp_path)
    assert observe(tmp_path / "run", key) == _expected()["entries"][key]


@pytest.mark.parametrize("flag", ["--json", "--verbose"])
@pytest.mark.parametrize("name", [n for n, c in CASES.items() if c.source])
def test_a_corrupt_parquet_source_is_refused_without_a_source_value(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, name: str, flag: str
) -> None:
    """C8: the digest above pins the exit code and the files; this pins the diagnostic. A decoder
    error carries no cell, so a source value or decoder text in the output is a leak."""
    monkeypatch.chdir(tmp_path)
    case = CASES[name]
    (tmp_path / "run").mkdir()
    cfg = case.build(tmp_path / "run")
    size = str(case.sizes[0])
    result = runner.invoke(app, ["run", str(cfg), "--chunked", "--chunk-size", size, flag])
    assert result.exit_code == _expected()["entries"][f"{name}@{size}"]["exit"], result.output
    # The forbidden set is every non-null cell of the table the case wrote, not a hand-written
    # list. Each cell is a value that cannot occur in a run's output by chance (see the fixture),
    # so nothing is skipped; the count check fails if a fixture gains a short cell.
    table = case.source()
    forbidden = {str(v) for col in table.columns for v in col.to_pylist() if v is not None}
    non_null = sum(len(col) - col.null_count for col in table.columns)
    assert len(forbidden) == non_null > 0, "a cell repeats or is too common to look for"
    assert all(len(c) >= 9 for c in forbidden), "a cell is short enough to occur by chance"
    # A cell counts only as a whole token. The --json result carries floats (elapsed_s) and hex
    # digests, and a 10-digit id can occur by chance inside one of those, which made this flaky.
    # JSON escapes (\n, \t, \") become spaces first, so an id on its own line still counts.
    text = re.sub(r'\\(?:[nrtbf"/\\]|u[0-9a-fA-F]{4})', " ", result.output)
    leaked = [c for c in forbidden if _as_token(c).search(text)]
    assert not leaked, f"{len(leaked)} source cell(s) in the output"
    for marker in ("@example.com", "@x.com", "ArrowInvalid", "Snappy", "decompress"):
        assert marker not in result.output, marker


def _as_token(cell: str) -> re.Pattern[str]:
    """Match `cell` only where no letter, digit or decimal point touches it on either side."""
    return re.compile(rf"(?<![0-9A-Za-z.]){re.escape(cell)}(?![0-9A-Za-z])")


def _record() -> None:
    # The same two steps the pytest fixtures take: the test secret, and the companion waiver of
    # `tests/conftest.py` (CI has no companion, so the digests are the oracle route's).
    os.environ[TEST_MASK_SECRET_ENV] = TEST_MASK_SECRET
    entries = {}
    with tempfile.TemporaryDirectory() as tmp, pytest.MonkeyPatch.context() as patch:
        waive_companion_requirement(patch)
        os.chdir(tmp)
        for i, key in enumerate(KEYS):
            entries[key] = observe(Path(tmp) / f"run{i}", key)
    text = json.dumps({"pyarrow": pa.__version__, "entries": entries}, indent=1, sort_keys=True)
    DIGESTS.write_text(text + "\n", encoding="utf-8")
    sys.stdout.write(f"#BEGIN-DIGESTS\n{text}\n#END-DIGESTS\n")


if __name__ == "__main__":
    if sys.argv[1:] != ["--record"]:
        raise SystemExit("usage: python -m tests.e2e.run_stream.test_chunked_unified --record")
    _record()
