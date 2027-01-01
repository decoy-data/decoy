"""The source-file, target-overwrite and native-companion checks of `decoy validate preflight`."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from decoy import operands
from decoy._display import Loc
from decoy.cli.preflight import _text
from decoy.cli.preflight._result import NATIVE_COMPANION_CHECK, _PreflightAccumulator


def _refused_by_policy(raw: dict[str, Any], acc: _PreflightAccumulator) -> bool:
    """Record a setting the CLI does not have yet; no source is read after one."""
    from decoy.cli.gate import quarantine_findings

    refused = quarantine_findings(raw)
    for finding in refused:
        acc.add_fail(
            name="config.policy",
            message=finding.message,
            location=finding.location,
            code=finding.code,
        )
    return bool(refused)


def _check_source_files(raw: dict[str, Any], base_dir: Path, acc: _PreflightAccumulator) -> None:
    """Check that every declared source file exists and is readable.

    File checks only. Parser config, column layout, and format inference are
    NOT checked here (those are engine-level concerns that require a profile
    pass). This check is about the files themselves, not their contents.

    Relative source paths resolve against `base_dir` (the pipeline YAML's directory), the SAME
    way `decoy run` and `estimate_job_capacity` do. Resolving against CWD let a same-named file
    in the working directory mask a source missing where the runner looks.
    """
    from decoy.cli._sources import resolved_source_config

    sources = raw.get("sources") or {}
    if not isinstance(sources, dict):
        return

    for raw_name, src in sources.items():
        if not isinstance(src, dict):
            continue
        key = operands.owned(str(raw_name))  # a name the config declares

        src_type = src.get("type") or "file"
        if src_type != "file":
            # Only file sources have a local path to check.
            # Non-file sources (database, API) are not checkable here.
            acc.add_pass(
                name=Loc.of("source", key, "type"),
                message=_text.source_not_file_type(key, str(src_type)),
                location=Loc.of("sources", key, "type"),
            )
            continue

        src_path_str = src.get("path")
        if not src_path_str:
            acc.add_fail(
                name=Loc.of("source", key, "path"),
                message=_text.source_no_path(key),
                location=Loc.of("sources", key, "path"),
            )
            continue

        # The reader's own resolution, so the check looks at the file that is opened.
        one = resolved_source_config({"sources": {key: {**src, "type": "file"}}}, base_dir)
        src_path = Path(str(one["sources"][key]["path"]))
        if not src_path.exists():
            acc.add_fail(
                name=Loc.of("source", key, "exists"),
                message=_text.source_not_found(src_path_str),
                location=Loc.of("sources", key, "path"),
            )
            continue

        if not src_path.is_file():
            acc.add_fail(
                name=Loc.of("source", key, "is_file"),
                message=_text.source_not_regular(),
                location=Loc.of("sources", key, "path"),
            )
            continue

        # Readability check (open for reading, read 0 bytes).
        try:
            with src_path.open("rb") as fh:
                fh.read(0)
        except OSError as exc:
            acc.add_fail(
                name=Loc.of("source", key, "readable"),
                message=_text.source_unreadable(src_path_str, exc),
                location=Loc.of("sources", key, "path"),
            )
            continue

        acc.add_pass(
            name=Loc.of("source", key, "exists"),
            message=_text.source_readable(src_path_str),
            location=Loc.of("sources", key, "path"),
        )


def _check_target_overwrite(raw: dict[str, Any], acc: _PreflightAccumulator, base: Path) -> None:
    """Advisory: warn when an absolute output target is invalid, exists or cannot be written.

    These are warnings, not failures: the run overwrites, and the writer creates a missing
    folder, so only an existing file or a parent no run could write is worth surfacing. A
    relative path lands in a new run folder (AT-16), so none of these can apply to it.
    """
    from decoy.cli.io import LayoutError, RunLayout, is_absolute_local, target_parent_writable

    layout = RunLayout.fixed(base)
    targets = raw.get("targets")
    for raw_name, target in targets.items() if isinstance(targets, dict) else ():
        if not isinstance(target, dict) or target.get("type") not in ("file", None):
            continue
        key = operands.owned(str(raw_name))  # a name the config declares
        out_path_str = target.get("path")
        if not is_absolute_local(out_path_str):
            continue
        location = Loc.of("targets", key, "path")
        try:
            out_path = layout.place_target(out_path_str)
            exists = out_path.exists()
            writable = exists or target_parent_writable(out_path)
        except (ValueError, OSError, LayoutError):
            msg = _text.target_path_invalid(key)
            acc.add_warn(Loc.of("target", key, "path_invalid"), msg, location)
            continue
        if exists:
            msg = _text.target_would_overwrite(out_path_str)
            acc.add_warn(
                name=Loc.of("target", key, "would_overwrite"), message=msg, location=location
            )
        elif not writable:
            msg = _text.target_parent_unwritable(key)
            acc.add_warn(Loc.of("target", key, "parent_unwritable"), msg, location)


def _check_native(raw: dict[str, Any], acc: _PreflightAccumulator) -> None:
    """Companion health (pass/warn, never a hard fail here). The CLI holds no
    copy of the engine's native rules, so preflight reports no eligibility."""
    import decoy_engine

    from decoy import _native_gate

    status = decoy_engine.native_companion_status()
    if status.ok:
        acc.add_pass(
            name=NATIVE_COMPANION_CHECK,
            message=_text.native_healthy(_native_gate.sanitize_abi(status.version)),
        )
    elif status.present:
        acc.add_warn(
            name=NATIVE_COMPANION_CHECK,
            message=_text.native_unusable(
                status.reason,
                status.abi_expected,
                _native_gate.sanitize_abi(status.abi_actual),
            ),
            code=status.reason,
        )
    else:
        acc.add_pass(
            name=NATIVE_COMPANION_CHECK,
            message=_text.native_absent(),
        )
