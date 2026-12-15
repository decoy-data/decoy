"""L2: `store_scan_set` has exactly one caller outside the library package.

`cli/scanning/_save.py` calls `check_savable` before it builds the record. A second caller would
save a scan without the rule that no field name comes from a row of the file (plan 1.1a 8.2).
"""

from __future__ import annotations

from tests.sentry.io_policy._store_callers import callers, scan


def test_store_scan_set_has_exactly_one_caller() -> None:
    assert callers("store_scan_set") == ["cli/scanning/_save.py"]


def test_the_scanner_sees_an_aliased_caller() -> None:
    aliased = "from decoy.cli.library import store_scan_set as s\ndef f():\n    s({})\n"
    through_module = "from decoy.cli import library\ndef f():\n    library.store_scan_set({})\n"
    assert scan(aliased, "store_scan_set") == 1
    assert scan(through_module, "store_scan_set") == 1
    assert scan("def f():\n    other()\n", "store_scan_set") == 0
