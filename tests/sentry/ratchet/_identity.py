"""Which sentry keys can follow a move, and how each key splits into its parts.

``tests/sentry/_ratchet.py`` loads this file by path, like ``_integrity.py``, so an extracted
base checker uses its own copy. A sentry id in ``IDENTITY`` has keys that name a site in source
(a file, a qualname, a bound); the ratchet may pair a lost and a grown key of that sentry as one
move. An id in ``NO_INFERENCE`` has keys that are not sites, so a new key is always growth. An
id in neither (a new sentry, a typo) is treated as ``NO_INFERENCE`` at run time, and a test
fails until the id gets a row.

``fields`` is one letter per ``::`` part: P prefix, F file, Q qualname, N qualname or the literal
``None`` (a module-level site), B bound part, M dotted module. ``D`` alone means
``dotted.module.func``. ``root`` is the directory the file part is relative to. A shape with no Q
or N part is a file-level key and moves only with git's rename record. The rules that read this
table live in ``layout/_moves.py``, which the engine shares.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Identity:
    fields: str
    root: str
    prefixes: frozenset[str] = frozenset()


_S = "src/decoy/"
IDENTITY: dict[str, Identity] = {
    "atomic-writer-allow": Identity("F", _S),
    "canonical-json-allow": Identity("F", _S),
    "library-writer-allow": Identity("F", _S),
    "module-size": Identity("F", ""),
    "engine-internal-allow": Identity("FB", _S),
    "engine-reason-code-copies": Identity("FB", _S),
    "lint-debt": Identity("FB", ""),
    "scan-call-allow": Identity("FQ", _S),
    "csv-read-allow": Identity("FQ", _S),
    "target-writes-allow": Identity("FQ", _S),
    "output-placement-allow": Identity("FQ", _S),
    "run-exit-owners": Identity("FQ", _S),
    "run-exit-owners-io": Identity("FQ", _S),
    "serial-resources": Identity("FQ", ""),
    "outbound-network-owners": Identity("FQ", ""),
    "manifest-path-forward-allow": Identity("FQB", ""),
    "exception-context": Identity("FQB", "src/"),
    "pandas-imports": Identity("FNB", "src/"),
    "runtime-inference": Identity("FNB", "src/"),
    "json-stdout-writes": Identity("FQB", _S),
    "config-load-allow": Identity("FQB", _S),
    "one-error-emitter": Identity("FQB", _S),
    "banned-text-allow": Identity("FQB", _S),
    "config-route-allow": Identity("FQB", _S),
    "env-reads": Identity("FQBB", _S),
    "private-file-sinks": Identity("FQBB", _S),
    "gate-single-entry-allow": Identity("MQB", "src/"),
}

# A sentry whose keys are repo-relative file paths of any kind (Markdown docs). A key moves with
# git's rename record when the old path is gone and the new file has the same bytes. The value is
# the root the key's path is relative to. The move rules for these keys are in ``_move_check.py``.
FILE_PATHS: dict[str, str] = {
    "old-org-refs": "",
}

_UNREVIEWED = "key shape not reviewed for moves; a move re-keys by review"
NO_INFERENCE: dict[str, str] = {
    "root-help-omitted": "a logical command name, not a site",
    "readme-table-omitted": "a logical command name, not a site",
    "kind-canary-pending": "a logical canary name, not a site",
    "config-field-readers": "a config field name, not a site",
    "package-fanout": "git does not report directory renames",
    "import-layers": "an edge, not a site",
    "output-name-allow": "empty baseline",
    "exit-code-owner": "empty baseline",
    "source-facts-allow": "empty baseline",
    "sentry-limits": "guard keys (GUARD_KEYS), never a move",
    "fresh-dir-exempt": "a bare helper name with no location part",
    "f31-canary-exceptions": "a canary cell id, not a site",
    "hygiene": "a file path and a marker id; a sweep only lowers counts, no move is inferred",
    "cli-exception-text-copies": _UNREVIEWED,
    "sink-untyped-text": _UNREVIEWED,
    "member-file-names-allow": _UNREVIEWED,
    "member-name-sites-allow": _UNREVIEWED,
    "init-exists-allow": _UNREVIEWED,
    "strategy-literal-allow": _UNREVIEWED,
}
