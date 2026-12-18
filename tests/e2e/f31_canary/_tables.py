"""Reader of ``tables.toml``, the two exception tables of the F31 canary.

Standard library only, so the baseline registry can load it by path. The file is the one source:
``tests/sentry/baselines/f31-canary-exceptions.json`` holds one key per row and the registry test
keeps the two equal, so a row cannot be added to the file without a new baseline key (which the
merge-base ratchet refuses).
"""

from __future__ import annotations

import sys
from pathlib import Path

if sys.version_info >= (3, 11):
    import tomllib
else:
    import tomli as tomllib

TABLES = Path(__file__).with_name("tables.toml")
NAMES = ("deliberate", "no_data")
# Tables that no longer exist. Every F31 hole is closed, so a row cannot wait (`pending`) or be
# accepted (`known_leak`). A key is refused even when its table is empty: an ignored unknown key
# would let a retired table come back unseen.
RETIRED = ("pending", "known_leak")


def load_tables(text: str | None = None) -> dict[str, list[dict[str, str]]]:
    doc = tomllib.loads(TABLES.read_text(encoding="utf-8") if text is None else text)
    back = [name for name in RETIRED if name in doc]
    if back:
        raise ValueError(f"retired exception table in tables.toml: {', '.join(back)}")
    return {t: list(doc.get(t, [])) for t in NAMES}


def table_reasons(text: str) -> dict[str, str]:
    """``{baseline key: reason}`` of every row of ``tables.toml``. The one reader the registry uses."""
    tables = load_tables(text)
    out: dict[str, str] = {}
    for r in tables["deliberate"]:
        out[f"deliberate::{r['command']}::{r['cell']}::{r['place']}::{r['marker']}"] = r["reason"]
    for r in tables["no_data"]:
        out[f"no_data::{r['command']}"] = r["reason"]
    return out
