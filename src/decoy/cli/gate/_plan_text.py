"""The text a command shows for an engine plan or subset refusal.

The engine's own message can quote a config value, so it is never shown. The text is built from
parts that hold no value: the catalog summary (`failure_text`), the names in the error's `path` that the config declares
(table, column and option, as name slots, from `config_place`) and, for a few codes, a fix the CLI writes itself.
For a type mismatch the fix is the engine's fixed text for its kind.
"""

from __future__ import annotations

from dataclasses import replace
from typing import TYPE_CHECKING, cast

from decoy._safe_slots import name_slot
from decoy.cli.gate._consent import consent_codes
from decoy.cli.gate._place import ConfigPlace, config_place

if TYPE_CHECKING:
    from decoy_engine.safe_output import SafeText


def plan_error_text(exc: Exception, config: object) -> SafeText:
    """The summary of `exc`, then where it is (names met on the config walk), then the fix."""
    from decoy_engine.safe_output import SafeText

    from decoy._safe_messages import failure_text

    text = failure_text(exc)
    place = config_place(getattr(exc, "path", None), config)
    fix = (
        _type_fix(getattr(exc, "problem", None))
        or _entry_fix(exc, config)
        or _fix(getattr(exc, "code", None))
        or _spaced(aggregate_fix(exc, config))
    )
    for part in (*_where(place, exc, config), fix):
        if part is not None:
            text = cast(
                "SafeText",
                SafeText.literal_template("{head}{part}", texts={"head": text, "part": part}),
            )
    return text


def _where(place: ConfigPlace, exc: Exception, config: object) -> tuple[SafeText | None, ...]:
    """Where the refusal is, and the second column it is about (`exc.reference`): the one that a
    condition compares, or that a table step reads."""
    from decoy_engine.safe_output import SafeText

    read = getattr(exc, "reference", None)
    if not isinstance(read, str):
        return (place.where(),)
    from decoy_engine import reasons

    linked = getattr(exc, "code", None) == reasons.plan.DECLARED_TYPE_STRATEGY_INCOMPATIBLE
    if linked and (end := _link_end(read, getattr(exc, "path", None), config)) is not None:
        return place.where(), _link_text(*end)
    if place.column is None:
        place = replace(place, column=read)
        if place.table is not None:
            return (place.where(),)
    names = {"column": name_slot(read)}
    reads = SafeText.literal_template(" It compares column '{column}'.", names=names)
    return place.where(), cast("SafeText", reads)


def _link_end(reference: str, path: object, config: object) -> tuple[str, str] | None:
    """The (table, column) that the failing child column (`path`, as the engine wrote it) is
    declared against and that `reference` (`table.column`) names. The child is taken from the
    declared names, not from what the display rule lets through, and the parent from the child's
    own relationship, so a dot in any name cannot stand for another column."""
    from decoy.cli.gate._config_rules import fk_parents

    tables = config.get("tables") if isinstance(config, dict) else None
    child = [
        (t["name"], c["name"])
        for t in tables or ()
        if isinstance(t, dict) and isinstance(t.get("name"), str)
        for c in t.get("columns") or ()
        if isinstance(c, dict) and path == f"tables.{t['name']}.columns.{c.get('name')}"
    ]
    if len(child) != 1 or not isinstance(config, dict):
        return None
    found = [e for e in fk_parents(config).get(child[0], []) if f"{e[0]}.{e[1]}" == reference]
    return found[0] if len(found) == 1 else None


def _link_text(table: str, column: str) -> SafeText:
    """The other end of a link whose two columns write the key in different ways, and the way out."""
    from decoy_engine.safe_output import SafeText

    return cast(
        "SafeText",
        SafeText.literal_template(
            " It is linked to column '{column}' of table '{table}'. Give both columns the same "
            "output_format, or give neither one.",
            names={"column": name_slot(column), "table": name_slot(table)},
        ),
    )


def _type_fix(problem: str | None) -> SafeText | None:
    """What is wrong and what to write for a type mismatch: the engine's text for its kind, which
    comes from a closed list and holds no name or value."""
    from decoy_engine import reasons
    from decoy_engine.safe_output import SafeText

    if problem is None:
        return None
    texts = {"fix": reasons.type_problem_text(problem)}
    return cast("SafeText", SafeText.literal_template(" {fix}", texts=texts))


def _entry_fix(exc: Exception, config: object) -> SafeText | None:
    """What to do about a new column with no entry. A dropped column may have no entry, so a new
    column that takes its name can only be renamed."""
    from decoy_engine import reasons
    from decoy_engine.safe_output import SafeText

    if getattr(exc, "code", None) != reasons.plan.DERIVED_COLUMN_NEEDS_ENTRY:
        return None
    if _is_dropped(config, getattr(exc, "path", None), getattr(exc, "reference", None)):
        return cast(
            "SafeText",
            SafeText.const(
                " It takes the name of a dropped column, which may have no entry: use a new name "
                "for the new column and give it a rule or keep (`passthrough` in YAML)."
            ),
        )
    return cast(
        "SafeText",
        SafeText.const(
            " Give it a rule, or `passthrough` (`keep` in a .decoy file) to keep the values as made."
        ),
    )


def _is_dropped(config: object, path: object, column: object) -> bool:
    """True when the table the refusal is about drops `column`. The table is matched on the
    engine's whole path and the config's own names, before any name is hidden for display."""
    tables = config.get("tables") if isinstance(config, dict) else None
    return any(
        column in (op.get("columns") or ())
        for entry in tables or ()
        if isinstance(entry, dict) and path == f"tables.{entry.get('name')}.columns.{column}"
        for op in entry.get("transforms") or ()
        if isinstance(op, dict) and op.get("op") == "drop_column"
    )


def _spaced(fix: SafeText | None) -> SafeText | None:
    """`fix` as a further sentence of a refusal."""
    from decoy_engine.safe_output import SafeText

    if fix is None:
        return None
    return cast("SafeText", SafeText.literal_template(" {fix}", texts={"fix": fix}))


def _fix(code: object) -> SafeText | None:
    """The CLI's own next step for the codes whose engine message used to carry it."""
    from decoy_engine import reasons
    from decoy_engine.safe_output import SafeText

    if code == reasons.config.SUBSET_DANGLING_NOT_ACKNOWLEDGED:
        return cast(
            "SafeText",
            SafeText.const(
                " Add `allow dangling` to the subset block (YAML: `allow_dangling: true`) to "
                "accept orphaned child rows, or set the edge direction to 'both' or 'upward'."
            ),
        )
    if str(code) in consent_codes():
        return cast(
            "SafeText",
            SafeText.const(
                " The snapshot keeps real values for this column. Add `allow_real_categories: "
                "true` to the column (the output may then repeat values from the source file), or "
                "give it another type (decoy explain generation)."
            ),
        )
    if code == reasons.plan.STATISTICAL_SNAPSHOT_SCHEMA_MISMATCH:
        return cast(
            "SafeText",
            SafeText.const(
                " Run `decoy fit` again and point `snapshot_file` at the new file "
                "(a snapshot file that was edited by hand or written by another version can "
                "have this shape)."
            ),
        )
    if code == reasons.plan.DATE_SHIFT_REQUIRES_DATE_FORMAT:
        return cast(
            "SafeText",
            SafeText.const(" Set provider_config.date_format on the date_shift column."),
        )
    if code == reasons.plan.DATE_SHIFT_DATE_FORMAT_UNSUPPORTED:
        return cast(
            "SafeText",
            SafeText.const(' Use a date_format that writes a full date, for example "%Y-%m-%d".'),
        )
    if code == reasons.plan.DATE_SHIFT_WINDOW_INVALID:
        return cast(
            "SafeText",
            SafeText.const(
                " Give min_days and max_days, or jitter_days alone, in whole days of at most 36500. "
                "A window of 0 to 0 is refused."
            ),
        )
    if code == reasons.plan.BUCKET_PERTURB_DATE_FORMAT_UNSUPPORTED:
        return cast(
            "SafeText",
            SafeText.const(
                " A week or month bucket needs a date_format that writes a day, and a quarter "
                'bucket one that writes a month or a day. "%Y-%m-%d" fits every bucket.'
            ),
        )
    if code == reasons.plan.STRATEGY_OPTION_UNKNOWN:
        return cast(
            "SafeText", SafeText.const(" Correct the spelling of the option, or remove it.")
        )
    if code == reasons.plan.STATISTICAL_SNAPSHOT_UNREADABLE:
        return cast(
            "SafeText",
            SafeText.const(
                " snapshot_file could not be read. A relative path and a relative column_names "
                "file resolve against the config file's folder, not the working directory."
            ),
        )
    return None


def aggregate_fix(exc: Exception, config: object) -> SafeText | None:
    """The next step for the two refusals of a `derived_aggregate`, else None. The one text for
    both ways such a refusal arrives: a plan check in the gate, or the run once it has values.

    Every backticked piece is a complete example a person can copy, chosen by the kind of the
    column that is summed; `tests/e2e/integrity/test_aggregate_types.py` applies each one."""
    from decoy_engine import reasons
    from decoy_engine.safe_output import SafeText

    code = getattr(exc, "code", None)
    overflow = code == reasons.plan.DERIVED_AGGREGATE_TOTAL_OUT_OF_RANGE
    if not overflow and code != reasons.plan.DERIVED_AGGREGATE_NEEDS_TYPE:
        return None
    kinds, ops = _summed(config, exc)
    if len(kinds) == 1:
        (generated,) = kinds
        return _generated_fix(overflow) if generated else _masked_fix(overflow, ops)
    return cast(
        "SafeText",
        SafeText.literal_template(
            "For a masked column: {masked} For a generated column: {generated}",
            texts={
                "masked": _masked_fix(overflow, ops),
                "generated": _generated_fix(overflow),
            },
        ),
    )


def _generated_fix(overflow: bool) -> SafeText:
    from decoy_engine.safe_output import SafeText

    if overflow:
        return cast("SafeText", SafeText.const("Add up fewer rows, or smaller numbers."))
    return cast(
        "SafeText",
        SafeText.const(
            "Make the source column with a generator of numbers, such as `sequence(1)` (YAML: "
            "`type: sequence` and `start: 1`). For text that holds numbers, set "
            '`output_type: int` for whole numbers, or `output_type: "decimal(2)"`, and choose as '
            "many places as your numbers have."
        ),
    )


def _masked_fix(overflow: bool, ops: set[object]) -> SafeText:
    from decoy_engine.safe_output import SafeText

    if overflow:
        return cast(
            "SafeText",
            SafeText.const(
                "Add up fewer rows, or declare the source column as a decimal: in a .decoy file "
                "`as decimal(precision: 38, scale: 0)`, in YAML `logical_type: decimal` and "
                "`parse_format: {id: decimal/plain/v1, precision: 38, scale: 0}`."
            ),
        )
    text = SafeText.const(
        "Declare the source column: in a .decoy file `as integer` or "
        "`as decimal(precision: 38, scale: 0)`; in YAML `logical_type: integer` and "
        "`parse_format: {id: integer/ascii/v1}`."
    )
    if not ops & {"min", "max"}:
        return cast("SafeText", text)
    dates = SafeText.const(
        " For dates, in YAML: `logical_type: date` and `parse_format: {id: date/iso8601/v1}`."
    )
    return cast(
        "SafeText",
        SafeText.literal_template("{text}{dates}", texts={"text": text, "dates": dates}),
    )


def _summed(config: object, exc: Exception) -> tuple[set[bool], set[object]]:
    """The kinds (True for generated) and operations of the aggregates a refusal can be about.

    The refusal's path names one when the plan check refused it. A refusal made on the values
    names only the source column, or nothing, so every aggregate it could be is taken."""
    tables = config.get("tables") if isinstance(config, dict) else None
    found: list[tuple[str, bool, object, object]] = []
    for table in tables or ():
        for key, generated in (("columns", False), ("generate_columns", True)):
            for entry in table.get(key) or ():
                kind = entry.get("type" if generated else "strategy")
                if kind != "derived_aggregate":
                    continue
                options = entry.get("provider_config") or (entry if generated else {})
                at = f"tables.{table.get('name')}.{key}.{entry.get('name')}.provider_config.column"
                found.append((at, generated, options.get("column"), options.get("op")))
    path, source = getattr(exc, "path", None), getattr(exc, "reference", None)
    about = [f for f in found if f[0] == path] or [f for f in found if f[2] == source] or found
    return {f[1] for f in about}, {f[3] for f in about}
