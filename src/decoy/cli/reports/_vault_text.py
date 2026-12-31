"""The typed error text of `decoy tokenize`, `detokenize`, `unmask` and `report vault`.

Each sentence is written once here, from a literal. A table, column or namespace name, a count, a
path or an exception label goes in through a checked slot, so a refusal never holds a value the
display rules would withhold. The commands pass these results straight to the error sink.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import TYPE_CHECKING, cast

from decoy._safe_messages import (
    FallbackText,
    atomic_write_text,
    engine_text_or,
    fallback_text,
    joined,
    joined_semicolon,
    label_of,
    name_text,
)
from decoy._safe_slots import count_slot, path_slot

if TYPE_CHECKING:
    from decoy._atomic import AtomicWriteError
    from decoy._safe_messages import SafeText


# Messages that print before the command needs the engine. Each has a fixed sentence for an
# install where the engine cannot load, so the refusal keeps its exit code and its hint.
_SET_TWICE_FIXED = fallback_text(
    "--mask-secret was passed but the YAML already sets "
    "global_settings.mask_secret_ref. Set the masking secret in "
    "exactly one place."
)
_UNKNOWN_TABLE_FIXED = fallback_text(
    "the table named by --table is not a mask table in this config."
)
_NEEDS_TABLE_FIXED = fallback_text(
    "this config does not have exactly one mask table; pass --table to pick the one "
    "this file belongs to."
)
_NEEDS_TABLE_HINT = fallback_text("decoy unmask pipeline.yaml masked.csv --table <name>")


def _typed(text: object) -> SafeText:
    return cast("SafeText", text)


def _names(items: Sequence[str]) -> SafeText:
    """The names joined with `, `, each through the display rule."""
    return joined([name_text(item) for item in items])


def _qualified(table: str, column: str) -> SafeText:
    """`table.column`, each part through the display rule."""
    from decoy_engine.safe_output import SafeText

    return _typed(
        SafeText.literal_template(
            "{table}.{column}", texts={"table": name_text(table), "column": name_text(column)}
        )
    )


# --- shared by the vault commands ---------------------------------------------------------------


def output_write_failed(exc: AtomicWriteError) -> SafeText:
    """`could not write the output: <code> (<reason>)` for a failed atomic write."""
    from decoy_engine.safe_output import SafeText

    return _typed(
        SafeText.literal_template(
            "could not write the output: {reason}",
            texts={"reason": atomic_write_text(exc.code, exc.errno)},
        )
    )


# --- decoy tokenize ----------------------------------------------------------------------------


def mask_secret_set_twice() -> SafeText | FallbackText:
    def build() -> SafeText:
        from decoy_engine.safe_output import SafeText

        return _typed(
            SafeText.const(
                "--mask-secret was passed but the YAML already sets "
                "global_settings.mask_secret_ref. Set the masking secret in "
                "exactly one place."
            )
        )

    return engine_text_or(build, _SET_TWICE_FIXED)


def tokenize_no_column() -> SafeText:
    from decoy_engine.safe_output import SafeText

    return _typed(
        SafeText.const(
            "no column declares `strategy: tokenize` in this config; tokenize "
            "has nothing to write to the vault."
        )
    )


def tokenize_no_column_hint() -> SafeText:
    from decoy_engine.safe_output import SafeText

    return _typed(SafeText.const("add `strategy: tokenize` (with a `namespace:`) to a column."))


def tokenize_missing_namespace(columns: Sequence[tuple[str, str]]) -> SafeText:
    """The `(table, column)` pairs that declare `strategy: tokenize` with no namespace."""
    from decoy_engine.safe_output import SafeText

    return _typed(
        SafeText.literal_template(
            "these tokenize columns have no `namespace:` (the token is keyed on "
            "it, so it is required): {names}.",
            texts={"names": joined([_qualified(t, c) for t, c in columns])},
        )
    )


def tokenize_requires_secret() -> SafeText:
    from decoy_engine.safe_output import SafeText

    return _typed(
        SafeText.const(
            "tokenize_requires_secret: tokenize needs a mask secret so tokens are "
            "not derivable from the public pipeline seed. Pass --mask-secret "
            "env:NAME (or file:/PATH to a >=32-byte secret), or set "
            "global_settings.mask_secret_ref in the config."
        )
    )


def tokenize_requires_secret_hint() -> SafeText:
    from decoy_engine.safe_output import SafeText

    return _typed(
        SafeText.const(
            "decoy tokenize pipeline.yaml --vault tokens.db --mask-secret env:DECOY_MASK_SECRET"
        )
    )


def tokenize_failed(exc: BaseException, *, committed: bool) -> SafeText:
    """An unexpected failure: the exception's closed label, and whether the vault was committed."""
    from decoy_engine.safe_output import SafeText

    if committed:
        return _typed(
            SafeText.literal_template(
                "tokenize failed with an unexpected {label} while writing "
                "the output; the vault was committed first, so it holds this run's "
                "mappings. Earlier tables' outputs may already be written; a failed table's "
                "output is unchanged. Re-run.",
                texts={"label": label_of(exc)},
            )
        )
    return _typed(
        SafeText.literal_template(
            "tokenize failed with an unexpected {label}; the run was "
            "aborted before the vault was committed, so it holds no mappings from "
            "this run. No output was written.",
            texts={"label": label_of(exc)},
        )
    )


# --- decoy detokenize --------------------------------------------------------------------------


def detokenize_no_column() -> SafeText:
    from decoy_engine.safe_output import SafeText

    return _typed(
        SafeText.const(
            "no column declares `strategy: tokenize` in this config; nothing to reverse."
        )
    )


def detokenize_unknown_table(tables: Sequence[str]) -> SafeText:
    """The table the user typed is not shown; the choices come from the validated config."""
    from decoy_engine.safe_output import SafeText

    return _typed(
        SafeText.literal_template(
            "the table given with --table has no tokenize column in this config "
            "(tokenize tables: {tables}).",
            texts={"tables": _names(tables)},
        )
    )


def detokenize_needs_table(tables: Sequence[str]) -> SafeText:
    from decoy_engine.safe_output import SafeText

    return _typed(
        SafeText.literal_template(
            "config has {count} tokenize tables; pass --table to pick "
            "the one this file belongs to ({tables}).",
            texts={"tables": _names(tables)},
            counts={"count": count_slot(len(tables))},
        )
    )


def detokenize_needs_table_hint() -> SafeText:
    from decoy_engine.safe_output import SafeText

    return _typed(
        SafeText.const(
            "decoy detokenize pipeline.yaml tokenized.csv --vault tokens.db --table <name>"
        )
    )


def detokenize_output_exists() -> SafeText:
    from decoy_engine.safe_output import SafeText

    return _typed(
        SafeText.const(
            "detokenize_output_exists: The default recovered file already exists; refusing to "
            "overwrite it. Move it aside or pass --output."
        )
    )


def detokenize_missing_namespace(columns: Sequence[str]) -> SafeText:
    from decoy_engine.safe_output import SafeText

    return _typed(
        SafeText.literal_template(
            "these tokenize columns have no `namespace:` (required to reverse): {names}.",
            texts={"names": _names(columns)},
        )
    )


def _format_label(fmt: str) -> SafeText:
    """The reader's name for a table format, from a closed set of fixed words."""
    from decoy_engine.safe_output import SafeText

    if fmt == "parquet":
        return _typed(SafeText.const("Parquet"))
    if fmt == "fixed_width":
        return _typed(SafeText.const("fixed width"))
    return _typed(SafeText.const("CSV"))


def detokenize_unreadable(path: object, fmt: str) -> SafeText:
    from decoy_engine.safe_output import SafeText

    return _typed(
        SafeText.literal_template(
            "detokenize_unreadable_target: could not read {path} as "
            "{format}. detokenize reads the file in the format "
            "tokenize wrote it (the target's declared format, otherwise by extension: "
            ".parquet or .pq, else CSV).",
            paths={"path": path_slot(path)},  # type: ignore[arg-type]
            texts={"format": _format_label(fmt)},
        )
    )


def detokenize_columns_absent(columns: Sequence[str]) -> SafeText:
    from decoy_engine.safe_output import SafeText

    return _typed(
        SafeText.literal_template(
            "detokenize_column_missing: the input does not contain these configured "
            "tokenize columns: {names}; no output written. Check that "
            "the file and --table match the tokenize run.",
            texts={"names": _names(columns)},
        )
    )


def detokenize_misses(misses: Sequence[tuple[str, int, str]]) -> SafeText:
    """The `(column, missed count, namespace)` rows whose tokens the vault does not hold."""
    from decoy_engine.safe_output import SafeText

    rows = [
        _typed(
            SafeText.literal_template(
                "{column} ({count} token(s) not in vault under namespace {namespace})",
                texts={"column": name_text(col), "namespace": name_text(ns)},
                counts={"count": count_slot(count)},
            )
        )
        for col, count, ns in misses
    ]
    return _typed(
        SafeText.literal_template(
            "fail-closed: some tokens could not be reversed from this vault "
            "({misses}); no output written. Check that --vault and the "
            "config namespaces match the tokenize run.",
            texts={"misses": joined_semicolon(rows)},
        )
    )


def detokenize_write_failed(path: object) -> SafeText:
    from decoy_engine.safe_output import SafeText

    return _typed(
        SafeText.literal_template(
            "could not write {path}.",
            paths={"path": path_slot(path)},  # type: ignore[arg-type]
        )
    )


# --- decoy unmask ------------------------------------------------------------------------------


def _mask_tables(tables: Sequence[str]) -> SafeText:
    """The table names, or `none` when the config masks no table."""
    from decoy_engine.safe_output import SafeText

    return _names(tables) if tables else _typed(SafeText.const("none"))


def unmask_unknown_table(tables: Sequence[str]) -> SafeText | FallbackText:
    def build() -> SafeText:
        from decoy_engine.safe_output import SafeText

        return _typed(
            SafeText.literal_template(
                "the table given with --table is not a mask table in this config "
                "(mask tables: {tables}).",
                texts={"tables": _mask_tables(tables)},
            )
        )

    return engine_text_or(build, _UNKNOWN_TABLE_FIXED)


def unmask_needs_table(tables: Sequence[str]) -> SafeText | FallbackText:
    def build() -> SafeText:
        from decoy_engine.safe_output import SafeText

        return _typed(
            SafeText.literal_template(
                "config has {count} mask tables; pass --table to pick "
                "the one this file belongs to ({tables}).",
                texts={"tables": _mask_tables(tables)},
                counts={"count": count_slot(len(tables))},
            )
        )

    return engine_text_or(build, _NEEDS_TABLE_FIXED)


def unmask_needs_table_hint() -> FallbackText:
    """Fixed text: it needs no engine."""
    return _NEEDS_TABLE_HINT


def vault_origin_unproven(columns: Sequence[tuple[str, str]]) -> SafeText:
    """The engine's refusal: which columns, never a value."""
    from decoy_engine.safe_output import SafeText

    return _typed(
        SafeText.literal_template(
            "nothing shows that this vault and this file come from the same run (column(s): "
            "{columns}). No output written.",
            texts={"columns": joined([_qualified(table, column) for table, column in columns])},
        )
    )


def vault_origin_columns(columns: Sequence[tuple[str, str]]) -> list[SafeText]:
    """The `columns` member of the `--json` refusal."""
    return [_qualified(table, column) for table, column in columns]


def vault_origin_unproven_hint() -> SafeText:
    from decoy_engine.safe_output import SafeText

    return _typed(
        SafeText.const(
            "unmask the file where `decoy run` wrote it, unchanged, with the unchanged pipeline "
            "file; or add --same-run if you know that file and vault belong together."
        )
    )


def vault_of_another_run() -> SafeText:
    from decoy_engine.safe_output import SafeText

    return _typed(
        SafeText.const(
            "this vault is not the vault of the run that wrote this file, by the record in its "
            "run folder. No output written."
        )
    )


def file_of_another_pipeline() -> SafeText:
    from decoy_engine.safe_output import SafeText

    return _typed(
        SafeText.const(
            "this file is in the run folder of another pipeline; check the pipeline you gave. "
            "No output written."
        )
    )


def changed_while_read() -> SafeText:
    from decoy_engine.safe_output import SafeText

    return _typed(
        SafeText.const(
            "the masked file or the vault changed while unmask read them; run it again. "
            "No output written."
        )
    )


def file_of_another_table() -> SafeText:
    from decoy_engine.safe_output import SafeText

    return _typed(
        SafeText.const(
            "this file is the output of another table of the pipeline; check --table. "
            "No output written."
        )
    )


def vault_not_verified() -> SafeText:
    from decoy_engine.safe_output import SafeText

    return _typed(
        SafeText.const(
            "not verified: nothing proves that the vault and this file come from the same run."
        )
    )


def vault_counts(column: str, restored: int, left_masked: int) -> SafeText:
    from decoy_engine.safe_output import SafeText

    return _typed(
        SafeText.literal_template(
            "{column}: {restored} value(s) restored, {left} left masked.",
            texts={"column": name_text(column)},
            counts={"restored": count_slot(restored), "left": count_slot(left_masked)},
        )
    )


def unmask_unreadable(exc: BaseException) -> SafeText:
    """The masked file could not be read: the exception's closed label only."""
    from decoy_engine.safe_output import SafeText

    return _typed(
        SafeText.literal_template(
            "could not read the masked file: {label}", texts={"label": label_of(exc)}
        )
    )


def unmask_columns_missing() -> SafeText:
    from decoy_engine.safe_output import SafeText

    return _typed(
        SafeText.const(
            "unmask_columns_missing: the input holds none of the configured columns for "
            "this table; check that the file and --table match the run and that the file "
            "is in the format the target declares."
        )
    )


def unmask_failed(exc: BaseException) -> SafeText:
    from decoy_engine.safe_output import SafeText

    return _typed(
        SafeText.literal_template("unmask failed: {label}", texts={"label": label_of(exc)})
    )


DETOKENIZE_EPILOG = """\
Examples:

  decoy detokenize pipeline.yaml tokenized.csv --vault tokens.db
    Restore every tokenize column in tokenized.csv from the local vault,
    writing tokenized.detokenized.csv.

  decoy detokenize pipeline.yaml tokenized.csv --vault tokens.db -o recovered.csv
    Choose the output path.

  decoy detokenize pipeline.yaml tokenized.csv --vault tokens.db --table accounts
    Disambiguate when the config tokenizes more than one table.

The config supplies each tokenize column's namespace; the vault supplies the
reverse mapping. The tokenized file is read in the format tokenize wrote it: the
table's declared target format when the file is that target, otherwise by its
extension (.parquet or .pq is Parquet, anything else CSV). The recovered file is
written as Parquet for Parquet input and CSV otherwise. A missing vault, a vault
that is not a decoy token vault, or a token that is not in the vault under the
column's namespace (a wrong vault or wrong namespace) fails closed -- no output is written -- rather than emit a
value it cannot vouch for. So does a file missing any tokenize column the
config declares for the table, and an already-existing default output
(<tokenized>.detokenized.<ext>); pass -o to choose a path deliberately.

The recovered file is cleartext PII. On Linux and macOS it is written
owner-only (0600), like the vault; on Windows it inherits its folder's permissions. Protect
any copy you make.

`detokenize` gives text back in one Unicode spelling (NFC). A CSV column with no
declared type reads empty words such as NA and null as empty.

See also: decoy tokenize, decoy explain tokenize.
"""
