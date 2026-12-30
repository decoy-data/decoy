"""The rule for `--column-names` of a headerless CSV, for `scan`, `init` and `decoy.scan()`."""

from __future__ import annotations

from collections.abc import Sequence

from decoy.cli.scanning import _scan_text
from decoy.cli.scanning._engine_call import ScanUsageError


def split_names(raw: str | Sequence[str], api: bool) -> list[str]:
    """The declared names, or `ScanUsageError`. No refusal repeats a name.

    A name reaches `--json` and the saved scan, so none may carry a secret in a URL. The list as
    typed is checked as well as each name, because a comma in a password splits it in two.
    """
    from decoy_engine.safe_output import scan_locator

    names = [n.strip() for n in (raw.split(",") if isinstance(raw, str) else raw)]
    whole = raw if isinstance(raw, str) else ",".join(raw)
    if any(scan_locator(text).carries_credentials for text in (whole, *names)):
        raise ScanUsageError(_scan_text.names_hold_credentials(api))
    if any(not n for n in names):
        raise ScanUsageError(_scan_text.names_empty(api))
    if len(set(names)) != len(names):
        raise ScanUsageError(_scan_text.names_repeat(api))
    return names
