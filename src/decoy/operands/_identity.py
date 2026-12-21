"""The one admission rule for a table identity that enters the CLI.

A table identity is a word the engine and the CLI print in many places (quality metrics, fidelity,
declines, reports, evidence, previews, notifications). A rule applied at each output was found
short in every review, so the rule is applied once where an identity enters: the pipeline loader
(`load_pipeline`), the Python API (`mask` config, `data`, `out`; `scan` label) and a positional
source file. A refused identity never exists in a run, so no later output can print it.

The policy is `decoy_engine.reasons.approve_name`, not the CLI display grammar (`name_refused` in
`_safe_slots`): dots, spaces, Unicode and up to 128 characters stay legal. A name fails when it
holds one of `/ \\ ; = @` or `://`, a control character (a trailing newline too), or is empty or
longer than 128 characters.

`refused_table_identity` walks the engine config schema by role, so only table identities are
checked: regexes, paths and literals keep their meaning. The roles are `tables[*].name`, the keys
of `sources` and `targets`, the keys of `validators[*].columns`, `relationships[*].parent.table`
and `children[*].table`, `tables[*].generate_columns[*].reference_table` and `.from_table`, `subset.seeds[*].table`
and `post_scan.dismissed[*].table`. A composite string a reader derives from an admitted name
(`namespaces[*].declared_by`, a subset `edge_directions` key) is not a second identity.

The answer is a dotted path of fixed words and indexes. A key role answers with its parent's path,
so the refused name itself is never part of a position or a message. The engine is read when a
check runs, like the loader, so importing this module loads nothing.
"""

from __future__ import annotations

from collections.abc import Iterator, Mapping
from pathlib import Path
from typing import TYPE_CHECKING, Any, cast

if TYPE_CHECKING:
    from decoy_engine.safe_output import SafeText

TABLE_NAME_REFUSED = "config.table_name_refused"

# `SafeText.const` takes a literal, so the sentence is written out once per form. The test
# `test_the_typed_and_plain_sentences_agree` fails when the plain form drifts from the typed one.
_CONFIG_SENTENCE = (
    "A table name is not allowed: it must not hold / \\ ; = @ or ://, a control character "
    "or a line break, and it must be 1 to 128 characters"
)


def name_refused(name: object) -> bool:
    """True when `name` is not an admissible table identity (the engine's `approve_name`)."""
    from decoy_engine.reasons import approve_name

    return approve_name(name) is None


def operand_refused(path: Path) -> bool:
    """True when a positional source file's name, or the table identity derived from it, fails the
    rule. A credential (`user:pass@host.csv`) holds `@`, so it fails; nothing is rewritten."""
    return name_refused(path.name) or name_refused(path.stem)


def config_plain_text() -> str:
    """The fixed refusal sentence of a config, as plain text for a loader or library message."""
    return _CONFIG_SENTENCE


def config_text() -> SafeText:
    """The fixed refusal sentence of a config as typed text. It names no value, only the rule."""
    from decoy_engine.safe_output import SafeText

    return cast(
        "SafeText",
        SafeText.const(
            "A table name is not allowed: it must not hold / \\ ; = @ or ://, a control character "
            "or a line break, and it must be 1 to 128 characters"
        ),
    )


def operand_text() -> SafeText:
    """The fixed refusal text of a source file operand."""
    from decoy_engine.safe_output import SafeText

    return cast(
        "SafeText",
        SafeText.const(
            "A source file name is not allowed as a table name: it must not hold / \\ ; = @ or "
            "://, a control character or a line break, and it must be 1 to 128 characters. "
            "Rename the file; the name is not shown."
        ),
    )


def _strings(node: object, key: str) -> Iterator[str]:
    if isinstance(node, Mapping) and isinstance(node.get(key), str):
        yield node[key]


def _entries(node: object, key: str) -> Iterator[tuple[int, object]]:
    seq = node.get(key) if isinstance(node, Mapping) else None
    if isinstance(seq, (list, tuple)):
        yield from enumerate(seq)


def _keys(node: object) -> Iterator[str]:
    if isinstance(node, Mapping):
        yield from (k for k in node if isinstance(k, str))


# A generated column names another table by `reference_table` (a `reference` column) or by
# `from_table` (the child table of a `derived_aggregate`).
_COLUMN_TABLE_KEYS = ("reference_table", "from_table")


def _roles(config: Mapping[str, Any]) -> Iterator[tuple[str, Iterator[str]]]:
    """`(path, names)` per role, in schema order. A key role's path is its parent's."""
    for block in ("sources", "targets"):
        yield block, _keys(config.get(block))
    for i, table in _entries(config, "tables"):
        yield f"tables.{i}.name", _strings(table, "name")
        for j, column in _entries(table, "generate_columns"):
            for key in _COLUMN_TABLE_KEYS:
                yield f"tables.{i}.generate_columns.{j}.{key}", _strings(column, key)
    for i, entry in _entries(config, "validators"):
        yield (
            f"validators.{i}.columns",
            _keys(entry.get("columns") if isinstance(entry, Mapping) else None),
        )
    for i, relationship in _entries(config, "relationships"):
        parent = relationship.get("parent") if isinstance(relationship, Mapping) else None
        yield f"relationships.{i}.parent.table", _strings(parent, "table")
        for j, child in _entries(relationship, "children"):
            yield f"relationships.{i}.children.{j}.table", _strings(child, "table")
    for i, seed in _entries(config.get("subset"), "seeds"):
        yield f"subset.seeds.{i}.table", _strings(seed, "table")
    for i, dismissal in _entries(config.get("post_scan"), "dismissed"):
        yield f"post_scan.dismissed.{i}.table", _strings(dismissal, "table")


def refused_table_identity(config: Mapping[str, Any]) -> str | None:
    """The path of the first table identity of `config` that fails the rule, or None.

    Only strings are judged: a value of another type is the engine schema's to refuse."""
    for path, names in _roles(config):
        if any(name_refused(name) for name in names):
            return path
    return None


def refuse_api_identities(
    config: Mapping[str, Any], data: object, out: object, *, error: type[Exception]
) -> None:
    """Raise `error` (the library's own type) for a refused identity in `mask`'s config dict, `data`
    or `out` keys. The text names the place (`tables.0.name`, `data`, `out`), never the name."""
    place = refused_table_identity(config)
    for label, keys in (("data", data), ("out", out)):
        mapping = keys if isinstance(keys, Mapping) else {}
        if place is None and refused_table_identity({"sources": mapping}):
            place = label
    if place is not None:
        raise error(f"{TABLE_NAME_REFUSED} at {place}: {_CONFIG_SENTENCE}.")
