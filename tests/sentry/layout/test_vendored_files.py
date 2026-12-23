"""Sentry: the layout helpers vendored from the engine are pinned by digest.

The helpers are byte-for-byte copies of engine files. ``PINS`` holds their digests, and the
``ci/vendored.toml`` rows must carry the same digests. The ledger is the one record of which engine
commit each copy came from: the cross-repository byte check in ``test_ci_lock_installs.py`` fetches
each file at its ledger commit. Changing a helper means landing it in the engine first, then
re-vendoring here and updating both the pins and the ledger rows.
"""

from __future__ import annotations

import hashlib
import tomllib
from pathlib import Path

LAYOUT = Path(__file__).resolve().parent
ROOT = LAYOUT.parents[2]
PINS: dict[str, str] = {
    "_layout.py": "090676684a73bc90bb73240b1a3909434cd15ed8348c15bc365b7d764d94e96c",
    "_moves.py": "21e40693a5d4b3277cef40b173a2a6323d039de3e5aed509a97461408994455f",
    "_ratchet_cases.py": "f787fd188a7767a066ae44539128ebda4457d01d00278e42ddbed8aac26c3d08",
    "_no_infer_scan.py": "ac007953cc6b7e8516aa59be18abe9636dfdced899121f28de440f51b8da4290",
}


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def pin_findings(folder: Path) -> list[str]:
    return [
        f"{name} changed: re-vendor it from the engine and update PINS"
        for name, pinned in PINS.items()
        if digest((folder / name).read_bytes()) != pinned
    ]


def test_vendored_helpers_match_their_pins() -> None:
    assert pin_findings(LAYOUT) == []


def test_the_ledger_rows_agree_with_the_pins() -> None:
    ledger = tomllib.loads((ROOT / "ci" / "vendored.toml").read_text(encoding="utf-8"))
    rows = {
        v["local_path"]: v
        for v in ledger["vendored"]
        if v["local_path"].startswith("tests/sentry/layout/")
    }
    assert set(rows) == {f"tests/sentry/layout/{name}" for name in PINS}
    for name, pinned in PINS.items():
        row = rows[f"tests/sentry/layout/{name}"]
        assert row["engine_path"] == row["local_path"]
        assert row["blob_sha256"] == pinned


def test_one_changed_byte_in_any_helper_is_red(tmp_path: Path) -> None:
    for changed in PINS:
        for name in PINS:
            data = (LAYOUT / name).read_bytes()
            (tmp_path / name).write_bytes(data + b" " if name == changed else data)
        assert pin_findings(tmp_path) == [
            f"{changed} changed: re-vendor it from the engine and update PINS"
        ]
