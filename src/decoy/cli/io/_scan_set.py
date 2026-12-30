"""`load_scan_set`: the one reader of a saved scan, from a path or from stdin.

`decoy scan fields`, `show` and `diff` (and the CI drift check) read a scan through here
and nowhere else, so the accepted shapes and the value-free guarantee live in one place.
G-ONE-SCAN-READER (tests/sentry/test_scan_reader.py) fails when another module reads the
`scan_schema` key itself.

A library record (`decoy scan --save`) is read here too: a file with a `record_schema` key is
decoded by the engine's one record reader (`records.decode`: id rule, version checks), must be a
`scan-set` record, and its payload is then read as below. A record file under `objects/` must also
carry the name its id gives, so a renamed copy is refused as corrupt.

Only a file with a top-level `scan_schema` is read: it must carry the `scan-set/v1` major and
match the engine's read model (`ScanSetCoreRead`, which ignores fields a newer minor added). A
file without the tag (the bare `profile.to_dict()` that `decoy scan --output` wrote before
`scan-set/v1`) is refused with `SAVED_SCAN_SCHEMA_UNSUPPORTED`.

Every refusal is a `ScanSetFormatError` with a fixed message (and a code for a schema
refusal). The input text is never put in an error, because a file that is not a saved scan can
hold cell data.
"""

from __future__ import annotations

import json
import math
import re
import sys
from pathlib import Path
from typing import TYPE_CHECKING, Any

import decoy.cli.io._scan_set_text as _text
from decoy._safe_messages import coded, message_of, store_text

if TYPE_CHECKING:
    from decoy._safe_messages import SafeText

_SCHEMA_MAJOR = "scan-set/v1"
# Only the exact version syntax is echoed: a looser shape admits values such as an SSN.
_TAG_SHAPE = re.compile(r"^scan-set/v[0-9]{1,4}(?:\.[0-9]{1,4})?\Z")

_ENVELOPE_KEY = "record_schema"
_RECORD_KIND = "scan-set"

# Printed in the refusal, never matched on: `decoy scan` reports `code: message`.
SAVED_SCAN_SCHEMA_UNSUPPORTED = "scan.saved_scan_schema_unsupported"


class ScanSetFormatError(ValueError):
    """The input is not a saved scan this CLI can read. The message is fixed text."""

    def __init__(
        self, message: SafeText, code: str | None = None, *, way_out: SafeText | None = None
    ) -> None:
        self.way_out = way_out  # the hint, when the input itself is a saved scan
        text = message if code is None else coded(code, message)
        store_text(self, text)
        kept = message_of(self)
        super().__init__(*(() if kept is None else (str(kept),)))
        self.code = code

    @classmethod
    def no_library(cls) -> ScanSetFormatError:
        return cls(_text.no_library())

    @classmethod
    def no_record(cls) -> ScanSetFormatError:
        return cls(_text.no_record())

    @classmethod
    def too_few_records(cls) -> ScanSetFormatError:
        return cls(_text.too_few_records())


def load_scan_set(path_or_dash: str) -> dict[str, Any]:
    """Read a saved scan (`-` is stdin) and return it as a `scan-set/v1` dict."""
    try:
        if path_or_dash == "-":
            raw = sys.stdin.read()
        else:
            raw = Path(path_or_dash).read_text(encoding="utf-8")
    except UnicodeDecodeError:
        # A ValueError, not an OSError: normalised so callers that catch OSError report it
        # cleanly instead of crashing with a traceback. The decode error text is not kept.
        raise OSError("scan file is not valid UTF-8") from None
    document = json.loads(raw)
    if isinstance(document, dict) and _ENVELOPE_KEY in document:
        name = None if path_or_dash == "-" else Path(path_or_dash)
        return _from_record(raw, name)
    return scan_set_from_data(document)


def scan_set_from_data(data: object) -> dict[str, Any]:
    """The same interpretation for an already-parsed document."""
    if not isinstance(data, dict) or _has_non_finite(data):
        raise ScanSetFormatError(_text.not_a_scan())
    if "scan_schema" not in data:
        raise ScanSetFormatError(_text.no_schema_tag(), SAVED_SCAN_SCHEMA_UNSUPPORTED)
    return _from_core(data)


def _has_non_finite(node: object) -> bool:
    """True when a parsed document holds NaN, Infinity or an overflowed float anywhere.

    The one check for both saved formats: `json.loads` accepts the bare constants and turns
    `1e999` into infinity, and none of them is valid JSON on the way back out.
    """
    stack = [node]
    while stack:
        item = stack.pop()
        if isinstance(item, float):
            if not math.isfinite(item):
                return True
        elif isinstance(item, dict):
            stack.extend(item.values())
        elif isinstance(item, list):
            stack.extend(item)
    return False


def select_table(scan_set: dict[str, Any], table: str | None) -> dict[str, Any]:
    """The one table `fields`, `show` and `diff` work on."""
    tables = scan_set["tables"]
    names = [str(t["name"]) for t in tables]
    if not names:
        raise ScanSetFormatError(_text.no_tables())
    if table is None:
        if len(tables) == 1:
            return dict(tables[0])
        raise ScanSetFormatError(_text.several_tables(names), way_out=_text.add_table_flag())
    for t in tables:
        if t["name"] == table:
            return dict(t)
    raise ScanSetFormatError(_text.no_such_table(names), way_out=_text.add_table_flag())


def select_pair(
    old: dict[str, Any], new: dict[str, Any], table: str | None
) -> tuple[dict[str, Any], dict[str, Any]]:
    """The one table of each side that `diff` compares. Where a side holds several, the table
    must be one that both hold; two single tables compare whatever they are called."""
    held = [[str(t["name"]) for t in side["tables"]] for side in (old, new)]
    if all(held) and any(len(names) > 1 for names in held):
        shared = set(held[0]) & set(held[1])
        if not shared:
            raise ScanSetFormatError(_text.no_shared_table(), way_out=_text.other_pair())
        if table not in shared:
            raise ScanSetFormatError(_text.choose_shared_table(), way_out=_text.add_table_flag())
    elif table is not None and all(len(names) == 1 for names in held) and held != [[table]] * 2:
        raise ScanSetFormatError(_text.one_table_each(), way_out=_text.leave_out_table())
    return select_table(old, table), select_table(new, table)


def pair_tables(
    old: dict[str, Any], new: dict[str, Any]
) -> list[tuple[int | None, dict[str, Any], dict[str, Any]]]:
    """Every table that `ci check` compares, as (place in `new` from 1, old, new).

    Two single tables are one pair with no place, whatever they are called, as for `diff`.
    Otherwise tables pair by name. A table that only `new` holds pairs with an empty one, so
    its fields count as new. A removed table is not compared.
    """
    held = [[str(t["name"]) for t in side["tables"]] for side in (old, new)]
    if [len(names) for names in held] == [1, 1]:
        return [(None, *select_pair(old, new, None))]
    repeated = any(len(set(names)) != len(names) for names in held)
    if repeated or not set(held[0]) & set(held[1]):
        raise ScanSetFormatError(_text.no_shared_table())
    before = dict(zip(held[0], old["tables"], strict=True))
    return [
        (place, dict(before.get(name, {})), dict(table))
        for place, (name, table) in enumerate(zip(held[1], new["tables"], strict=True), start=1)
    ]


def _from_core(data: dict[str, Any]) -> dict[str, Any]:
    from decoy_engine.profiling import ScanSetCoreRead

    tag = data.get("scan_schema")
    if not (isinstance(tag, str) and (tag == _SCHEMA_MAJOR or tag.startswith(_SCHEMA_MAJOR + "."))):
        echoed = tag if isinstance(tag, str) and _TAG_SHAPE.fullmatch(tag) else None
        raise ScanSetFormatError(_text.schema_unsupported(echoed), SAVED_SCAN_SCHEMA_UNSUPPORTED)
    failed = False
    try:
        model = ScanSetCoreRead.model_validate({**data, "scan_schema": _SCHEMA_MAJOR})
    except Exception:
        failed = True
    # Raised outside the handler: a validation error carries the input and must not chain.
    if failed:
        raise ScanSetFormatError(_text.not_a_scan())
    dumped: dict[str, Any] = model.model_dump()
    return dumped


def _from_record(raw: str, path: Path | None) -> dict[str, Any]:
    """The payload of a `scan-set` library record, verified by `records.decode`.

    Messages are fixed text: a record file can be any JSON, and the engine's error names fields,
    never values, but the text is not echoed anyway.
    """
    from decoy_engine import records
    from decoy_engine.reasons import runtime

    from decoy.cli.library import object_file_matches_id  # the one object-name rule

    failed = False
    decoded: Any = None
    try:
        decoded = records.decode(raw)
    except records.RecordError:
        failed = True
    if failed:
        raise ScanSetFormatError(_text.record_corrupt(), runtime.RECORD_CORRUPT)
    if isinstance(decoded, records.RecordNeedsNewer):
        raise ScanSetFormatError(_text.record_newer())
    if decoded.kind != _RECORD_KIND:
        raise ScanSetFormatError(_text.record_not_scan())
    if path is not None and not object_file_matches_id(path, decoded.id):
        raise ScanSetFormatError(_text.record_name_mismatch(), runtime.RECORD_CORRUPT)
    return scan_set_from_data(dict(decoded.raw["payload"]))
