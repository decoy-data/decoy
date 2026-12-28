"""The one engine call behind every scan: `decoy scan`, `decoy demo` and `decoy.scan()`.

This module owns the facts the callers must agree on: the default sample size, the strategy
names, the rule that `--rows 0` reads every row, and the bytes of a saved scan. It is the only
first-party caller of the engine scan functions (`tests/sentry/scan/test_one_scan_call.py`).
It catches nothing: each caller keeps its own error text, because an engine message can quote a
cell value.
"""

from __future__ import annotations

import json
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from enum import Enum
from typing import TYPE_CHECKING, Any, Final

from decoy._safe_messages import SafeMessageError, checked
from decoy.cli.scanning import _scan_text
from decoy.ui.output import json_cell

if TYPE_CHECKING:
    from decoy_engine import PreparedDeclaredSources, PreScanConfig, ScanSet

    from decoy._safe_messages import SafeText

DEFAULT_SCAN_ROWS: Final = 10_000


class SampleStrategy(str, Enum):
    full = "full"
    head = "head"
    random = "random"


class ScanUsageError(SafeMessageError, ValueError):
    """A bad invocation, found before any file is read. The message and hint are typed text."""

    def __init__(
        self, message: SafeText, hint_text: SafeText | None = None, *, code: str | None = None
    ) -> None:
        super().__init__(message)
        self.code = code
        self.hint_text = (
            None if hint_text is None else checked(hint_text, site="scan.usage_hint", exc=self)
        )


@dataclass(frozen=True)
class ScanRun:
    # Value-bearing: only the CLI summary reads it. A library caller returns `core` alone.
    result: ScanSet
    core: dict[str, Any]


def check_scan_options(rows: int | None, strategy: str) -> None:
    """Refuse a bad `rows` or `strategy` before any file is read."""
    allowed = [s.value for s in SampleStrategy]
    if strategy not in allowed:
        raise ScanUsageError(_scan_text.bad_strategy())
    if rows is not None and rows < 0:
        raise ScanUsageError(_scan_text.bad_rows())


def scan_descriptors(
    prepared: PreparedDeclaredSources,
    *,
    rows: int | None,
    strategy: str,
    pre_scan: PreScanConfig | None = None,
    integrity: bool = True,
    count_rows: bool = True,
    on_stage: Callable[[], None] | None = None,
) -> ScanRun:
    """Scan the declared sources of a scan capability and build the value-free `scan-set/v1` core.

    `prepared` comes from `scan_prepared_sources`; the engine is fed only what the capability
    holds (descriptors, selection, relationships and their positions), never a mapping the caller
    built. G-ONE-DECLARED-READ checks both sides of that. `count_rows=False` is for a caller that
    shows no table total: a head scan then reads only its sample.
    """
    # Resolved at call time so a test can replace the engine functions on `decoy_engine`.
    from decoy_engine import PreparedDeclaredSources, scan_set_to_dict, scan_sources

    check_scan_options(rows, strategy)
    if not isinstance(prepared, PreparedDeclaredSources):
        raise TypeError("scan_descriptors needs the capability of scan_prepared_sources")
    declaration = prepared.scan_declaration
    whole = not rows or strategy == "full"
    stage = on_stage or (lambda: None)
    result = scan_sources(
        declaration.descriptors,
        tables=declaration.tables,
        relationships=declaration.relationships,
        relationship_positions=declaration.relationship_positions,
        integrity=integrity,
        sample_rows=None if whole else rows,
        strategy="full" if whole else strategy,  # type: ignore[arg-type]
        pre_scan=pre_scan,
        count_rows=count_rows,
    )
    stage()
    core = scan_set_to_dict(result, detail=False)
    stage()
    return ScanRun(result=result, core=core)


def core_bytes(core: Mapping[str, Any]) -> bytes:
    """A saved scan file: the one serializer for `--output FILE` and the demo's `scan.json`."""
    return json.dumps(core, indent=2, default=json_cell).encode("utf-8")


def detail_document(result: ScanSet) -> dict[str, Any]:
    """The scan with its per-table detail (top values, min, max). Value-bearing: only
    `--output-detail` writes it, and only into library scratch."""
    from decoy_engine import scan_set_to_dict

    return scan_set_to_dict(result, detail=True)
