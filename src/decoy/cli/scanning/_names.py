"""The rule for `--column-names` of a headerless CSV, for `scan`, `init` and `decoy.scan()`."""

from __future__ import annotations

from collections.abc import Iterator, Sequence

from decoy.cli.scanning import _scan_text
from decoy.cli.scanning._engine_call import ScanUsageError


def split_names(raw: str | Sequence[str], api: bool) -> list[str]:
    """The declared names, or `ScanUsageError`. No refusal repeats a name.

    A name reaches `--json` and the saved scan, so none may carry a secret in a URL. A comma in a
    password splits it over several names, so such a run of names is judged joined too.
    """
    from decoy_engine.safe_output import scan_locator

    pieces = raw.split(",") if isinstance(raw, str) else list(raw)
    names = [n.strip() for n in pieces]
    if any(scan_locator(text).carries_credentials for text in (*names, *_split_urls(pieces))):
        raise ScanUsageError(_scan_text.names_hold_credentials(api))
    if any(not n for n in names):
        raise ScanUsageError(_scan_text.names_empty(api))
    if len(set(names)) != len(names):
        raise ScanUsageError(_scan_text.names_repeat(api))
    return names


def _split_urls(pieces: Sequence[str]) -> Iterator[str]:
    """Each run of pieces that may be one URL cut at a comma of its password: from a piece with
    a separator and no `@` up to the next piece that holds the `@`. Every URL has a separator, so
    what counts as one is left to `scan_locator`."""
    for start, piece in enumerate(pieces):
        if ("/" in piece or "\\" in piece) and "@" not in piece:
            for end in range(start + 1, len(pieces)):
                if "@" in pieces[end]:
                    yield ",".join(pieces[start : end + 1])
                    break
