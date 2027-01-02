"""The text of `decoy explain generation` and the generate section of `validate compile --explain`.

The type and option list is read from the engine's `generate_option_catalog()` each time the
topic renders, so a type the engine adds shows up with no edit here. The rest is prose about how
the CLI treats a generate pipeline.
"""

from __future__ import annotations

from typing import Any

from decoy._display import shown
from decoy.cli.gen._preview import declared_rows

# Said of every column `compile --explain` shows: Decoy assigns no strategy or type itself.
RATIONALE_DECLARED = "declared in pipeline config"

_HEAD = """\
A generate table builds rows from column types, with no source rows in the output.

Workflow:

  decoy init source.csv --preset generate --has-header -o pipeline.yaml
                    Fit the CSV and write a config plus its snapshot file. Or run
                    `decoy fit source.csv --has-header` and write the config by hand.
                    If init names columns that hold real values (category labels or
                    exact numbers), add `allow_real_categories: true` to each in
                    pipeline.yaml before you run it (the output may then repeat CSV
                    values), or change their type.
  decoy run pipeline.yaml --rows 5
                    Preview a few rows of every table. Nothing is written.
  decoy run pipeline.yaml --out-dir output
                    Generate the tables and write the files to output/.
  decoy report fidelity source.csv output/source.synthetic.csv --generate
                    Score the generated file against the source.

Paths:

  A relative path in the YAML (sources, targets, snapshot_file, column_names_file,
  quarantine output_path) is read from the folder that holds the YAML file, whatever the
  working directory. A relative path on the command line is relative to the working directory.
  An absolute path is used as given.

Seed and key:

  global_settings.seed fixes a plain run: the same config and seed give the same rows. With
  --master-key (and --key-label) the key drives generation instead, and the seed is not used
  for generated tables; `decoy run` warns when both are set. Use a key when the output must
  match across machines. See `decoy explain keys`.

Warnings:

  A `statistical` column is scored against its snapshot after the build. When the overall score,
  or any one column's score, falls below global_settings.fidelity_warn_threshold, `decoy run`
  prints a warning and `--json` lists it under `warnings`. The rows are not changed.
  Repeated values and `unique` columns: `decoy explain unique`.

Column types (from the engine's registry). Options go on the column beside `name` and `type`:
"""


def _names(keys: tuple[str, ...]) -> str:
    return ", ".join(keys) if keys else "none"


def type_entries() -> list[dict[str, Any]]:
    """One record per generate type, read live from the engine catalog.

    The single projection behind both `decoy explain generation` and `decoy list generate-types`.
    """
    from decoy_engine.config import generate_option_catalog

    return [
        {
            "type": type_,
            "required": list(spec.required),
            "optional": list(spec.optional),
            "one_of": list(spec.one_of),
            "required_when": {
                selector: {value: list(keys) for value, keys in by_value.items()}
                for selector, by_value in spec.required_when.items()
            },
        }
        for type_, spec in generate_option_catalog().items()
    ]


def type_lines() -> list[str]:
    """One block per generate type: a line with the name, then its option lines."""
    lines: list[str] = []
    for entry in type_entries():
        lines += [f"  {entry['type']}", f"      required: {_names(tuple(entry['required']))}"]
        lines.append(f"      optional: {_names(tuple(entry['optional']))}")
        if entry["one_of"]:
            lines.append(f"      exactly one of: {_names(tuple(entry['one_of']))}")
        for selector, by_value in entry["required_when"].items():
            for value, keys in by_value.items():
                lines.append(f"      when {selector} = {value}: requires {_names(tuple(keys))}")
    return lines


def common_options() -> tuple[str, ...]:
    from decoy_engine.config import generate_option_catalog

    catalog = generate_option_catalog()
    return next(iter(catalog.values())).common if catalog else ()


def generation_body() -> str:
    """The whole topic: prose, the catalog blocks, then the options every type accepts."""
    tail = (
        f"\nEvery type also accepts: {_names(common_options())}."
        "\nValue lists: `decoy list faker-types` (faker_type) and"
        " `decoy list codesets` (lookup codeset)."
    )
    return _HEAD + "\n".join(type_lines()) + "\n" + tail


def generation_info(raw: dict[str, Any]) -> dict[str, Any] | None:
    """The generate tables of a config: columns, references and the build order, or `None`.

    Names, types and counts only. The order is the engine's `generation_order`, the function every
    generation route builds tables with, so the explain view cannot disagree with a run.
    """
    from decoy_engine.generation import generation_order

    tables = [
        t for t in raw.get("tables") or [] if isinstance(t, dict) and t.get("generate_columns")
    ]
    if not tables:
        return None
    references: list[dict[str, str]] = []
    out_tables: list[dict[str, Any]] = []
    for table in tables:
        columns = []
        for col in table["generate_columns"]:
            columns.append(
                {
                    "name": col.get("name", "?"),
                    "type": col.get("type", "?"),
                    # Names of the declared settings only: their values are data from the config.
                    "params": [str(key) for key in col if key not in ("name", "type")],
                    "rationale": RATIONALE_DECLARED,
                }
            )
            if col.get("type") == "reference":
                references.append(
                    {
                        "table": table.get("name", "?"),
                        "column": col.get("name", "?"),
                        "reference_table": col.get("reference_table", "?"),
                        "reference_column": col.get("reference_column", "?"),
                    }
                )
        out_tables.append(
            {
                "name": table.get("name", "?"),
                "rows": declared_rows(table),
                "columns": columns,
            }
        )
    order = [{"table": name, "parents": list(parents)} for name, parents in generation_order(raw)]
    return {"tables": out_tables, "references": references, "order": order}


def shown_generation(info: dict | None) -> dict | None:
    """`generation_info` with each table, column and parent name through the display rule."""
    if info is None:
        return None
    return {
        **info,
        "tables": [
            {
                **t,
                "name": shown(str(t["name"])),
                "columns": [
                    {
                        **c,
                        "name": shown(str(c["name"])),
                        "params": [shown(p) for p in c["params"]],
                    }
                    for c in t["columns"]
                ],
            }
            for t in info["tables"]
        ],
        "references": [
            {
                **r,
                **{
                    k: shown(str(r[k]))
                    for k in ("table", "column", "reference_table", "reference_column")
                },
            }
            for r in info["references"]
        ],
        "order": [
            {**n, "table": shown(str(n["table"])), "parents": [shown(str(p)) for p in n["parents"]]}
            for n in info["order"]
        ],
    }
