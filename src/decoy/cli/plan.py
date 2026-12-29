"""Plan-artifact helpers folded into `decoy validate compile` (S2).

The top-level `plan` command was removed in the S2 CLI redesign; its
behavior (compile a pipeline config into a versioned plan artifact, with
--profile / --no-profile selection and an --output artifact writer) now lives
on `decoy validate compile` (`cli/compile_explain.py`).

This module keeps the reusable pieces that command imports, so the logic has
exactly one home:

  - `render_plan_artifact`        serialize a Plan to YAML or JSON.
  - `find_first_unique_column_path`  the H2 guard (--no-profile is incompatible
                                  with cardinality_mode: unique).
  - `empty_profile_for_no_profile`   the sentinel Profile for no-profile
                                  compiles (no tables; the config's relationships).

The engine emits its own honest checks_skipped set when `compile_plan` is called
with `no_profile=True` (structural checks like fk_plan_ordering stay in
checks_passed; the genuinely profile-dependent checks are skipped), so this
module does NOT hand-maintain a parallel skip list.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import TYPE_CHECKING, cast

import yaml

from decoy._safe_messages import name_text
from decoy._safe_slots import path_slot

if TYPE_CHECKING:
    from decoy_engine.safe_output import SafeText


def render_plan_artifact(plan_obj, fmt: str = "yaml") -> str:
    """Serialize a compiled Plan to the frozen on-disk artifact string.

    `fmt="yaml"` is the canonical manifest shape (`plan_to_yaml`, the engine's
    determinism-contracted serializer). `fmt="json"` runs the same
    yaml.safe_load -> json.dumps round-trip the old `plan --json` used so
    downstream tooling that prefers JSON gets a stable shape. Both forms are
    engine-readable (`decoy_engine.plan.plan_from_yaml` round-trips the YAML;
    the JSON is the same document).
    """
    from decoy_engine.plan import plan_to_yaml

    rendered = plan_to_yaml(plan_obj)
    if fmt == "json":
        rendered = json.dumps(yaml.safe_load(rendered), indent=2, sort_keys=False) + "\n"
    return rendered


def text_profile_unparsed(path: Path) -> SafeText:
    from decoy_engine.safe_output import SafeText

    return cast(
        "SafeText",
        SafeText.literal_template(
            "--profile {path} did not parse as a Profile JSON.", paths={"path": path_slot(path)}
        ),
    )


def text_no_profile_unique(table: str, column: str) -> SafeText:
    from decoy_engine.safe_output import SafeText

    return cast(
        "SafeText",
        SafeText.literal_template(
            "--no-profile is incompatible with cardinality_mode: unique (offending column: "
            "tables.{table}.columns.{column}). The basic_uniqueness_pre_flight check requires "
            "profile data; pass --profile <profile.json>, or remove the unique cardinality_mode.",
            texts={"table": name_text(table), "column": name_text(column)},
        ),
    )


def empty_profile_for_no_profile(config_dict: dict, engine_version: str):
    """Build a minimal empty Profile so `compile_plan` can run without one.

    Used only by the --no-profile path, paired with `compile_plan(...,
    no_profile=True)` so the engine records the profile-dependent checks as
    skipped (rather than letting them pass vacuously against empty data).

    The `profiled_at` field carries the POSIX epoch (1970-01-01) as a
    "no real profile available" sentinel; downstream consumers should
    treat this value as "do not trust profile-derived facts" rather
    than "profile was taken on this date" (CLI QA fix 2026-06-02 F3).

    The config's `relationships:` are carried over, so the compile orders parents before
    children and reports a relationship it cannot resolve. A composite relationship with
    unequal parent and child column counts raises `ValueError`; callers build the profile
    inside their compile-error handling.
    """
    from datetime import datetime

    from decoy_engine.profile import Profile, profile_relationships_from_config

    return Profile(
        schema_version=1,
        tables=(),
        relationships=profile_relationships_from_config(config_dict.get("relationships") or []),
        profiled_at=datetime(1970, 1, 1, 0, 0, 0),
        decoy_engine_version=engine_version,
        profile_seed=None,
    )


def find_first_unique_column(config_dict: dict) -> tuple[str, str] | None:
    """Return `(table, column)` of the first column with cardinality_mode: unique,
    or None if no such column exists. Used by the --no-profile guard (H2)."""
    tables = config_dict.get("tables", [])
    if not isinstance(tables, list):
        return None
    for table_entry in tables:
        if not isinstance(table_entry, dict):
            continue
        table_name = table_entry.get("name", "?")
        for col_entry in table_entry.get("columns", []) or []:
            if not isinstance(col_entry, dict):
                continue
            if col_entry.get("cardinality_mode") == "unique":
                col_name = col_entry.get("name", "?")
                return str(table_name), str(col_name)
    return None


def find_first_unique_column_path(config_dict: dict) -> str | None:
    """The dotted path of the first column with cardinality_mode: unique, or None.

    Path format matches the planner's error-rendering convention:
    `tables.<name>.columns.<name>`."""
    found = find_first_unique_column(config_dict)
    return None if found is None else f"tables.{found[0]}.columns.{found[1]}"
