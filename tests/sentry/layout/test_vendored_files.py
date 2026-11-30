"""Sentry: the two layout helpers vendored from the engine are pinned by digest.

``_layout.py``, ``_moves.py`` and ``_ratchet_cases.py`` are byte-for-byte copies of the engine's
files at engine commit ``8d25c02629dc0bab12c535fa960a10247dee7a19`` (first vendored at LAYOUT E2; ``_moves.py`` at MK-E1). ``PINS``
holds the same digests as the engine's own ``test_vendored_files.py``, and the
``ci/vendored.toml`` rows for all three files
must agree with them, so the cross-repository byte check in ``test_ci_lock_installs.py`` covers
them too. Changing a helper means landing it in the engine first, then re-vendoring here and
updating both the pins and the ledger rows.
"""

from __future__ import annotations

import hashlib
import sys
from pathlib import Path

if sys.version_info >= (3, 11):
    import tomllib
else:
    import tomli as tomllib

LAYOUT = Path(__file__).resolve().parent
ROOT = LAYOUT.parents[2]
ENGINE_COMMIT = "8d25c02629dc0bab12c535fa960a10247dee7a19"

PINS: dict[str, str] = {
    "_layout.py": "090676684a73bc90bb73240b1a3909434cd15ed8348c15bc365b7d764d94e96c",
    "_moves.py": "357e1510a1f5b03e09dd78db713b8e9dd41f231a156cd6de3601c9da4de19b17",
    "_ratchet_cases.py": "f787fd188a7767a066ae44539128ebda4457d01d00278e42ddbed8aac26c3d08",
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
        assert (row["blob_sha256"], row["commit"]) == (pinned, ENGINE_COMMIT)


def test_one_changed_byte_in_either_helper_is_red(tmp_path: Path) -> None:
    for changed in PINS:
        for name in PINS:
            data = (LAYOUT / name).read_bytes()
            (tmp_path / name).write_bytes(data + b" " if name == changed else data)
        assert pin_findings(tmp_path) == [
            f"{changed} changed: re-vendor it from the engine and update PINS"
        ]
