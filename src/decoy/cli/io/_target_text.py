"""The fixed text of a target-format refusal, as typed text.

Each sentence is written once here, from a literal. A table, a column or a format word goes in
through a checked slot, so a refusal never holds a path or a value.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import TYPE_CHECKING, cast

from decoy._safe_messages import joined, name_text, token_text
from decoy._safe_slots import count_slot, path_slot

if TYPE_CHECKING:
    import pyarrow as pa

    from decoy._safe_messages import SafeText


def _const(text: SafeText | object) -> SafeText:
    return cast("SafeText", text)


def target_label(table: str) -> SafeText:
    """`targets.<table>`, the table through the display rule."""
    from decoy_engine.safe_output import SafeText

    return _const(SafeText.literal_template("targets.{table}", texts={"table": name_text(table)}))


def output_label() -> SafeText:
    from decoy_engine.safe_output import SafeText

    return _const(SafeText.const("output"))


def unsupported_format(label: SafeText) -> SafeText:
    from decoy_engine.safe_output import SafeText

    return _const(
        SafeText.literal_template(
            "{label}: unsupported target format; expected csv, parquet or fixed_width",
            texts={"label": label},
        )
    )


def suffix_mismatch(label: SafeText, fmt: str, suffix: str) -> SafeText:
    from decoy_engine.safe_output import SafeText

    return _const(
        SafeText.literal_template(
            "{label}: declared format '{fmt}' does not match the path suffix '{suffix}'; "
            "rename the file or change the format",
            texts={"label": label, "fmt": token_text(fmt), "suffix": _suffix(suffix)},
        )
    )


def uncompressed_only(label: SafeText, fmt: str, suffix: str) -> SafeText:
    from decoy_engine.safe_output import SafeText

    return _const(
        SafeText.literal_template(
            "{label}: declared format '{fmt}' cannot be written under the compression "
            "suffix '{suffix}'; rename the file or change the format",
            texts={"label": label, "fmt": token_text(fmt), "suffix": _suffix(suffix)},
        )
    )


def streaming_unsupported(label: SafeText, fmt: str) -> SafeText:
    from decoy_engine.safe_output import SafeText

    return _const(
        SafeText.literal_template(
            "{label}: --chunked cannot stream declared format '{fmt}' to this path "
            "(fixed_width, or CSV in a zip or tar archive); run without --chunked",
            texts={"label": label, "fmt": token_text(fmt)},
        )
    )


def streaming_refusal() -> SafeText:
    from decoy_engine.safe_output import SafeText

    return _const(
        SafeText.const(
            "--chunked cannot write a fixed_width target or a CSV inside a zip or tar archive; "
            "run without --chunked"
        )
    )


def unreadable_format() -> SafeText:
    from decoy_engine.safe_output import SafeText

    return _const(SafeText.const("the file's format cannot be determined"))


def unrecorded_format() -> SafeText:
    from decoy_engine.safe_output import SafeText

    return _const(
        SafeText.const(
            "the evidence manifest entry records no format (written before format recording); "
            "re-run the pipeline to write a new manifest"
        )
    )


def fixed_width_needs_layout() -> SafeText:
    from decoy_engine.safe_output import SafeText

    return _const(SafeText.const("a fixed_width target needs a layout"))


def unsupported_plain() -> SafeText:
    from decoy_engine.safe_output import SafeText

    return _const(SafeText.const("unsupported target format"))


def private_not_fixed_width() -> SafeText:
    from decoy_engine.safe_output import SafeText

    return _const(SafeText.const("a private output cannot be fixed_width"))


def csv_unsupported_type(table: str, column: str, arrow_type: pa.DataType) -> SafeText:
    from decoy_engine.safe_output import SafeText

    return _const(
        SafeText.literal_template(
            "table '{table}' column '{column}' has Arrow type {kind}, "
            "which a CSV target cannot write; write a Parquet target instead",
            texts={
                "table": name_text(table),
                "column": name_text(column),
                "kind": _arrow_type(arrow_type),
            },
        )
    )


def _arrow_type(arrow_type: pa.DataType) -> SafeText:
    """An Arrow type as typed text, built from its parts. Arrow spells a nested type with its
    child names in one string, so a struct or list is rendered field by field and each name goes
    through the name rule. Any other nested type (`list_view`, `run_end_encoded`, an extension of
    a nested type) shows one fixed word, since Arrow prints its child names in a string we cannot
    split. Only a leaf type, which has no child name, is passed as Arrow spells it; the engine's
    text rule withholds a shape it refuses."""
    import pyarrow as pa
    from decoy_engine.safe_output import SafeText

    if pa.types.is_dictionary(arrow_type):
        return _const(
            SafeText.literal_template(
                "dictionary<values={values}, indices={indices}, ordered={ordered}>",
                texts={
                    "values": _arrow_type(arrow_type.value_type),
                    "indices": _arrow_type(arrow_type.index_type),
                },
                counts={"ordered": count_slot(int(arrow_type.ordered))},
            )
        )
    if pa.types.is_struct(arrow_type):
        fields = joined([_arrow_field(arrow_type.field(i)) for i in range(arrow_type.num_fields)])
        return _const(SafeText.literal_template("struct<{fields}>", texts={"fields": fields}))
    if pa.types.is_map(arrow_type):
        return _const(
            SafeText.literal_template(
                "map<{key}, {item}>",
                texts={
                    "key": _arrow_type(arrow_type.key_type),
                    "item": _arrow_type(arrow_type.item_type),
                },
            )
        )
    if pa.types.is_fixed_size_list(arrow_type):
        return _const(
            SafeText.literal_template(
                "fixed_size_list<{field}>[{size}]",
                texts={"field": _arrow_field(arrow_type.value_field)},
                counts={"size": count_slot(arrow_type.list_size)},
            )
        )
    if pa.types.is_list(arrow_type) or pa.types.is_large_list(arrow_type):
        field = _arrow_field(arrow_type.value_field)
        if pa.types.is_large_list(arrow_type):
            return _const(SafeText.literal_template("large_list<{field}>", texts={"field": field}))
        return _const(SafeText.literal_template("list<{field}>", texts={"field": field}))
    if arrow_type.num_fields > 0:
        return _const(SafeText.const("<withheld>"))
    return token_text(str(arrow_type))


def _arrow_field(field: pa.Field) -> SafeText:
    """`name: type`, with `not null` when the field is required; the name is a display name."""
    from decoy_engine.safe_output import SafeText

    kind = _arrow_type(field.type)
    texts = {"name": name_text(field.name), "kind": kind}
    if field.nullable:
        return _const(SafeText.literal_template("{name}: {kind}", texts=texts))
    return _const(SafeText.literal_template("{name}: {kind} not null", texts=texts))


def csv_schema_drift(table: str, before: Sequence[str], after: Sequence[str]) -> SafeText:
    from decoy_engine.safe_output import SafeText

    return _const(
        SafeText.literal_template(
            "table '{table}' changed its columns between chunks: ({before}) became ({after})",
            texts={
                "table": name_text(table),
                "before": joined([name_text(n) for n in before]),
                "after": joined([name_text(n) for n in after]),
            },
        )
    )


def _suffix(suffix: str) -> SafeText:
    """A file suffix such as `.gz`, through the path rule."""
    from decoy_engine.safe_output import SafeText

    return _const(SafeText.literal_template("{s}", paths={"s": path_slot(suffix)}))


def joined_issues(parts: Sequence[SafeText]) -> SafeText:
    """`parts` joined with `; `."""
    from decoy_engine.safe_output import SafeText

    out = parts[0]
    for part in parts[1:]:
        out = _const(SafeText.literal_template("{head}; {tail}", texts={"head": out, "tail": part}))
    return out
