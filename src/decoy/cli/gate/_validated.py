"""The one place the CLI hands a config to `compile_plan` and `run_config_only_checks`.

Both engine calls read the config before `decoy run` would see it. A raw mapping would still
carry omitted settings that validation resolves, so a check could disagree with the run. Every
caller therefore goes through here: the schema runs once through `parse_pipeline_config`, and
the full validated dump goes to the engine. A caller that already holds the dump passes it as
`validated` so the schema does not run twice. The G-ONE-GATE sentry allows these two engine
calls in this module only.
"""

from __future__ import annotations

import inspect
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from decoy_engine.plan import Plan
    from decoy_engine.profile import Profile

    from decoy.cli.io._source_facts import SourceFactsReader


def validated_dump(raw: Mapping[str, Any]) -> dict[str, Any]:
    """The schema-validated dump of `raw`. Raises the engine's schema errors unchanged."""
    from decoy_engine import parse_pipeline_config

    return parse_pipeline_config(raw).model_dump()


def run_config_only_checks(
    raw: Mapping[str, Any],
    *,
    base_dir: Path,
    validated: dict[str, Any] | None = None,
    facts: SourceFactsReader | None = None,
) -> Sequence[str]:
    """The profile-free plan-compile checks, run on the validated dump.

    They get the footer schema of each local Parquet source, as the compile does, so both judge a
    column by the same type. A gate that runs both passes one `facts_read_once` as `facts`."""
    import decoy_engine

    from decoy.cli.io import facts_read_once

    # Looked up on the module so a test can spy the call through `decoy_engine`.
    checks = decoy_engine.run_config_only_checks
    dump = validated if validated is not None else validated_dump(raw)
    # Engine 0.28.24 has no `sources` here. The check goes when the pin moves past it.
    if "sources" not in inspect.signature(checks).parameters:
        return checks(dump, base_dir=base_dir)
    read = facts or facts_read_once(base_dir)
    return checks(dump, base_dir=base_dir, sources=read(dump))


def compile_plan(
    raw: Mapping[str, Any],
    profile: Profile,
    *,
    decoy_engine_version: str,
    base_dir: Path,
    no_profile: bool = False,
    facts: SourceFactsReader | None = None,
    validated: dict[str, Any] | None = None,
) -> Plan:
    """Compile the config the run would execute: the validated dump with any `subset:` split off.

    The engine compile refuses a `subset:` block, so the split runs here. A schema or subset
    error propagates to the caller.
    """
    from decoy_engine import plan as engine_plan
    from decoy_engine.subset import split_subset_config

    from decoy.cli.io import facts_read_once

    dump = validated if validated is not None else validated_dump(raw)
    run_config = split_subset_config(dump).run_config
    return engine_plan.compile_plan(
        run_config,
        profile,
        decoy_engine_version=decoy_engine_version,
        no_profile=no_profile,
        base_dir=base_dir,
        sources=(facts or facts_read_once(base_dir))(run_config),
    )
