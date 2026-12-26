"""Local run evidence manifests: build, hash, and verify (SP-17).

Local evidence manifests are produced by `decoy run --evidence-out <path>` and
contain fingerprints of the pipeline config, input files, and output files at
the time of the run. They also include a self-consistency fingerprint
(`manifest_hash`) that covers the entire manifest body.

It is a helper module for `decoy report` (show, render, verify, diff) and `decoy ci check`:
the builder, hasher, and the one strict reader and verifier. The `report show` card is in
`decoy.ui.evidence_card`. It registers no Typer app of its own.

`report verify` re-hashes the pipeline config, each input and output file, and the manifest
body (`manifest_hash`) to detect drift. It does not check platform audit logs, that the output
came from the declared pipeline, data correctness, or secret access. `manifest_hash` is an
UNKEYED SHA-256 check: it catches accidental change, not a tamperer who recomputes it (keyed
signing is platform R4; same limit as decoy-platform `api/evidence/hashing.py`). The manifest
never holds row values.

Evidence manifest schema version: the engine's `evidence` record kind owns the tags. A writer
stamps its `payload_schema` ("cli-evidence/v1"); a reader accepts what `accepts_tag` accepts, which
adds "cli-local-1", the tag runs wrote before the rename.

Output entry format keys (additive to cli-local-1)
--------------------------------------------------
An `output_fingerprints` entry for a file target also records `format` (`csv`, `parquet` or
`fixed_width`, the format the file was written in) and, for fixed width only, `layout` (the
target's validated layout: column names and positions, no data). The version string does not
change. `report diff` refuses an entry without `format` (written by an older CLI) with
`target_format_unrecorded`; it applies no suffix rule, because the old writer put CSV bytes into
a `.pq` path. `manifest_hash` covers the new keys on new manifests; old manifests verify unchanged.

Path base (additive to cli-local-1)
-----------------------------------
A run in a project with a `decoy.yaml` marker records `path_base: "project"` and writes every
path inside the project relative to its root (POSIX); paths outside it are absolute. A run with
no marker records absolute paths and no `path_base`. A stored path becomes a file path only in
`resolve_manifest_path` (sentry G-ONE-MANIFEST-PATH; its docstring has the rules), which
`read_manifest`, `verify_manifest_issues` and `report diff`'s `compare_data` call, so every
consumer works from any folder. Paths are resolved before they are made relative, so a lexical
`..` or a symlinked folder is never recorded as inside the project.

Project binding: a `path_base` manifest records `project_manifest`, where it was written
relative to its project root, or null when written outside the project. The reader refuses a
manifest whose file is not at that place under the root it reads from, so evidence for one
project copied into another is refused instead of read against the other project's files. A
manifest written outside its project has nothing to check and needs the typed `--project`.
Limit: an exact copy at the same relative place in another project still binds there; its
fingerprints then report the other project's files as changed.

Schema: `_FIELDS` and `_ENTRY_FIELDS` are the one schema. Types are exact JSON types: `true` is
not an integer and `"12"` is not a number, for `size_bytes` and every `row_counts` value. `build_manifest` checks its own output
against them and `read_manifest` checks every file it reads, so the writer and the readers
(`report`, `decoy ci check`) cannot disagree.
"""

from __future__ import annotations

import hashlib
import json as _json
import os
import posixpath
import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import datetime, timezone
from functools import cache, partial
from pathlib import Path
from typing import TYPE_CHECKING, Any
from uuid import uuid4

from decoy._safe_messages import coded_failure, message_of, render
from decoy.cli.io import (
    LayoutError,
    RunLayout,
    TargetFormatError,
    contained_path,
    find_project,
    resolve_target_format,
    resolved_source_config,
)
from decoy.cli.manifest import (
    ManifestError,
    malformed_error,
    outside_project_error,
)
from decoy.cli.manifest import manifest_refusal as manifest_refusal
from decoy.cli.manifest import manifest_text as manifest_text
from decoy.cli.manifest import text as _mtext
from decoy.safe_url import (
    DisplayCopy,
    display_copy,
    display_location,
    display_text,
    location_fields,
    redacted_location,
    remote_location,
)

if TYPE_CHECKING:
    from decoy_engine.records import KindSpec

    from decoy.cli.lang import DecoyFingerprints

PATH_BASE_PROJECT = "project"

# Fields stripped before computing manifest_hash. Mirrors the platform's
# _MANIFEST_HASH_STRIP_FIELDS (api/evidence/hashing.py) so adding a
# signature field later does not silently break the hash.
_MANIFEST_HASH_STRIP_FIELDS: frozenset[str] = frozenset(
    {"manifest_hash", "signature", "signature_alg", "signature_key_id"}
)

# The manifest schema: field -> (accepted types, required, wording). A required string field
# must also be non-empty. Extra keys are tolerated so an additive field does not break a reader.
_Rule = tuple[tuple[type, ...], bool, str]
_STR: _Rule = ((str,), True, "a non-empty string")
_OPT: _Rule = ((str,), False, "a string")
_OPT_STR_OR_NULL: _Rule = ((str, type(None)), False, "a string or null")
_FIELDS: dict[str, _Rule] = {
    "schema_version": _STR,
    "producer": _OPT,
    "path_base": _OPT,
    "project_manifest": _OPT_STR_OR_NULL,
    "run_id": _OPT,
    "run_timestamp": _OPT,
    "cli_version": _OPT,
    "engine_version": _OPT,
    "pipeline_path": _STR,
    "pipeline_fingerprint": _STR,
    "compiled_pipeline_fingerprint": _OPT,
    "input_fingerprints": ((dict,), True, "an object"),
    "output_fingerprints": ((dict,), True, "an object"),
    "row_counts": ((dict,), False, "an object"),
    "key_label": _OPT_STR_OR_NULL,
    "warnings": ((list,), False, "a list"),
    "timings": ((list,), False, "a list"),
    "strategies": ((list,), False, "a list"),
    "manifest_hash": _STR,
}
_ENTRY_FIELDS: dict[str, _Rule] = {
    "path": _STR,
    "fingerprint": ((str, type(None)), True, "a non-empty string or null"),
    "fingerprint_method": _OPT_STR_OR_NULL,
    "size_bytes": ((int, type(None)), False, "an integer or null"),
    "format": _OPT,
    "layout": ((object,), False, "any value"),
}

# ---------------------------------------------------------------------------
# Core helpers
# ---------------------------------------------------------------------------


def hash_file(path: Path) -> str:
    """The SHA-256 of the file at `path` as ``sha256:<hex>`` (71 characters, the form of
    decoy-platform `api/evidence/hashing.py`), read in 64 KiB chunks."""
    h = hashlib.sha256()
    with path.open("rb") as fh:
        while True:
            chunk = fh.read(65536)
            if not chunk:
                break
            h.update(chunk)
    return f"sha256:{h.hexdigest()}"


def compute_manifest_hash(manifest: dict[str, Any]) -> str:
    """SHA-256 over the manifest body as ``sha256:<hex>``, so verify detects an edited manifest.

    The four reserved fields (`_MANIFEST_HASH_STRIP_FIELDS`, the platform's strip set) are left
    out, so a future signature field cannot break the hash. Non-finite floats (NaN, Infinity) are
    refused by the R3.1 canonical-JSON rule: they do not round-trip JSON.
    """
    # Imported here so the engine stays off the CLI's start-up path.
    from decoy_engine.records import canonical_bytes

    body = {k: v for k, v in manifest.items() if k not in _MANIFEST_HASH_STRIP_FIELDS}
    # The one canonical form (engine records, byte-identical to the platform's canonical_json:
    # sorted, compact, ensure_ascii=False), so a manifest hash and a record id agree on bytes.
    return f"sha256:{hashlib.sha256(canonical_bytes(body)).hexdigest()}"


def _format_keys(table: str, tgt: dict[str, Any]) -> dict[str, Any]:
    """The `format` (and fixed-width `layout`) keys of a file target; none for any other target.

    A target the writer would have refused (suffix contradiction) cannot reach here after a
    successful run; if one does, the entry has no format (`report diff` refuses it) rather than
    failing a finished run.
    """
    if tgt.get("type", "file") != "file":
        return {}
    try:
        fmt = resolve_target_format(table, tgt)
    except TargetFormatError:
        # Cannot fire after a run: the gate refuses these targets before any source is read.
        return {}
    keys: dict[str, Any] = {"format": fmt}
    if fmt == "fixed_width" and tgt.get("layout") is not None:
        keys["layout"] = tgt["layout"]
    return keys


def _placed(place_target: Callable[[str], Path] | None, raw: str, base: Path) -> Path | None:
    """Where the run put `raw`; None when the layout refuses it (nothing was written there)."""
    if place_target is None:
        place_target = RunLayout.fixed(base).place_target
    try:
        return place_target(raw)
    except LayoutError:
        return None


def _inside(path: Path, root: Path) -> str | None:
    """`path` relative to `root` (POSIX, both resolved); None when outside or when
    `contained_path` would not read it back (a POSIX file name holding a backslash)."""
    try:
        text = path.resolve().relative_to(root.resolve()).as_posix()
    except (ValueError, OSError, RuntimeError):
        return None
    return text if contained_path(root, text) is not None else None


def _recorded(path: Path, root: Path | None) -> str:
    """The manifest text for `path`: relative to `root` when inside it, else absolute."""
    if root is None:
        return str(path)
    inside = _inside(path, root)
    return str(path.resolve()) if inside is None else inside


def _fingerprint(path: Path | None) -> dict[str, Any]:
    if path is not None and path.exists():
        return {
            "fingerprint": hash_file(path),
            "fingerprint_method": "full",
            "size_bytes": path.stat().st_size,
        }
    return {"fingerprint": None, "fingerprint_method": None, "size_bytes": None}


def build_manifest(
    *,
    pipeline_path: Path,
    config_dict: dict[str, Any],
    run_result: dict[str, Any],
    cli_version: str,
    engine_version: str,
    key_label: str | None = None,
    warnings: list[str] | None = None,
    timings: Any = None,
    engine_warnings: Any = None,
    run_id: str | None = None,
    place_target: Callable[[str], Path] | None = None,
    read_target: Callable[[str], Path] | None = None,
    project_root: Path | None = None,
    evidence_path: Path | None = None,
    decoy: DecoyFingerprints | None = None,
) -> dict[str, Any]:
    """Build an evidence manifest dict for a completed local run.

    `run_id` is the command's invocation id (it names the run folder); a new one is made when
    absent. `place_target` maps a declared target path to the file the run writes there (the
    run's `RunLayout.place_target`). Every target is recorded at that path, written or not, so
    a target that published nothing gets a null fingerprint instead of matching a same-named
    file in the working directory. Without it, targets resolve against the YAML's folder, as
    sources always do. `project_root` is the root of a project with a marker: paths inside it
    are recorded relative to it and the manifest gains `path_base: "project"` and
    `project_manifest` (where `evidence_path`, the file the manifest is written to, sits in the
    project; null when outside it). Without it every path is recorded absolute.

    `decoy` holds both fingerprints of the `.decoy` revision the run parsed; the pipeline file
    is then not read again, and the manifest gains `compiled_pipeline_fingerprint`.

    The manifest records versions, run metadata, the pipeline fingerprint, per-table input and
    output fingerprints (sha256:<hex> and size), timings, engine quality warnings, the per-column
    strategy summary and a manifest_hash over all of it. Raw row values, secrets, key material
    and PII samples are NEVER included (the `no_raw_values` test). Schema ``cli-evidence/v1``,
    producer ``"decoy-cli"``. Only the success path calls this; a failed run leaves none.
    """
    pipeline_fingerprint = hash_file(pipeline_path) if decoy is None else decoy.source
    pipeline_path = pipeline_path.resolve()
    yaml_dir = pipeline_path.parent

    def local_file(path: Path) -> bool:
        return manifest_file_available(path, regular_only=True)

    # --- Input fingerprints: the files the run read, file sources resolved from the YAML folder ---
    declared_sources = config_dict.get("sources") or {}
    resolved_sources = resolved_source_config(config_dict, yaml_dir).get("sources") or {}
    input_fingerprints: dict[str, Any] = {}
    for table_name, declared in declared_sources.items():
        if not isinstance(declared, dict) or not declared.get("path"):
            continue
        declared_path = str(declared["path"])
        # Classified from the declared text, before any resolution: `resolve()` folds
        # `https://u:p@h/x` into `.../https:/u:p@h/x`, which no redactor can read as a URL.
        remote = remote_location(
            declared_path, local_file if declared.get("type") == "file" else None
        )
        if remote is not None:
            input_fingerprints[table_name] = {"path": remote, **_fingerprint(None)}
            continue
        src_path = Path(str(resolved_sources[table_name].get("path")))
        if not src_path.is_absolute():
            # Not a file the run opened: nothing to hash, and recorded only as it may be shown.
            shown = display_location(declared_path)
            input_fingerprints[table_name] = {"path": shown, **_fingerprint(None)}
            continue
        input_fingerprints[table_name] = {
            "path": _recorded(src_path, project_root),
            **_fingerprint(src_path),
        }

    # --- Output fingerprints ---
    targets = config_dict.get("targets") or {}
    output_fingerprints: dict[str, Any] = {}
    for table_name, tgt in targets.items():
        if not isinstance(tgt, dict):
            continue
        tgt_path_str = tgt.get("path")
        if not tgt_path_str:
            continue
        remote = remote_location(
            str(tgt_path_str), local_file if tgt.get("type") == "file" else None
        )
        tgt_path = (
            None if remote is not None else _placed(place_target, str(tgt_path_str), yaml_dir)
        )
        recorded = (
            remote
            if remote is not None
            else redacted_location(str(tgt_path_str))
            if tgt_path is None
            else _recorded(tgt_path, project_root)
        )
        entry: dict[str, Any] = {"path": recorded}
        entry.update(_format_keys(table_name, tgt))
        # Before delivery the bytes sit in a stage slot; the record still names the final path.
        read = tgt_path if read_target is None else read_target(str(tgt_path_str))
        entry.update(_fingerprint(read))
        output_fingerprints[table_name] = entry

    # --- Row counts ---
    row_counts = (run_result or {}).get("row_counts") or {}

    # --- Timings: serialize StrategyTimingRecord objects to dicts ---
    timings_out: list[dict[str, Any]] = []
    for t in timings or ():
        if hasattr(t, "strategy_type"):
            timings_out.append(
                {
                    "strategy_type": t.strategy_type,
                    "column": t.column,
                    "elapsed_ms": t.elapsed_ms,
                    "peak_memory_delta_kb": t.peak_memory_delta_kb,
                }
            )
        elif isinstance(t, dict):
            timings_out.append(t)

    # --- Warnings: merge CLI warnings + engine QualityWarning objects ---
    warnings_out: list[Any] = list(warnings or [])
    for w in engine_warnings or ():
        if hasattr(w, "code"):
            warnings_out.append(
                {
                    "code": w.code,
                    "provider": w.provider,
                    "column": w.column,
                    "detail": dict(w.detail) if w.detail else {},
                }
            )
        elif isinstance(w, (str, dict)):
            warnings_out.append(w)

    # --- Strategy summary (no raw values) ---
    tables = config_dict.get("tables") or []
    strategies: list[dict[str, str]] = []
    for table in tables:
        if not isinstance(table, dict):
            continue
        tname = table.get("name", "")
        for col in table.get("columns") or []:
            if not isinstance(col, dict):
                continue
            strategies.append(
                {
                    "table": tname,
                    "column": col.get("name", ""),
                    "strategy": col.get("strategy", ""),
                }
            )
        for gen_col in table.get("generate_columns") or []:
            if not isinstance(gen_col, dict):
                continue
            strategies.append(
                {
                    "table": tname,
                    "column": gen_col.get("name", ""),
                    "strategy": "generate",
                }
            )

    binding: dict[str, Any] = {}
    if project_root is not None:
        written_at = None if evidence_path is None else _inside(evidence_path, project_root)
        binding = {"path_base": PATH_BASE_PROJECT, "project_manifest": written_at}
    manifest: dict[str, Any] = {
        "schema_version": _evidence_kind().payload_schema,
        "producer": "decoy-cli",
        **binding,
        "run_id": run_id if run_id is not None else str(uuid4()),
        "run_timestamp": datetime.now(tz=timezone.utc).isoformat(),
        "cli_version": cli_version,
        "engine_version": engine_version,
        "pipeline_path": redacted_location(_recorded(pipeline_path, project_root)),
        "pipeline_fingerprint": pipeline_fingerprint,
        **({} if decoy is None else {"compiled_pipeline_fingerprint": decoy.compiled}),
        "input_fingerprints": input_fingerprints,
        "output_fingerprints": output_fingerprints,
        "row_counts": row_counts,
        "key_label": key_label,
        "warnings": warnings_out,
        "timings": timings_out,
        "strategies": strategies,
        "manifest_hash": "",  # placeholder; filled below
    }
    manifest["manifest_hash"] = compute_manifest_hash(manifest)
    return check_manifest(manifest)


@dataclass(frozen=True)
class EvidenceIssue:
    """One typed verification issue. `kind` is the stable machine contract (`decoy ci`
    reads only this); `message` is the exact legacy prose `report verify` prints."""

    kind: str
    message: str


def _is(value: Any, types: tuple[type, ...]) -> bool:
    """Exact JSON types: `true` is not an integer and `"12"` is not a number."""
    return any(t is object or type(value) is t for t in types)


def _check_fields(obj: dict[str, Any], fields: dict[str, _Rule], prefix: tuple[str, ...]) -> None:
    for key, (types, required, wording) in fields.items():
        if key not in obj:
            if required:
                raise malformed_error((*prefix, key), "is required")
            continue
        value = obj[key]
        if not _is(value, types) or (required and value == ""):
            raise malformed_error((*prefix, key), f"must be {wording}")


def _check_compiled_fingerprint(manifest: dict[str, Any]) -> None:
    """Absent, or 64 lowercase hex digits (`_FIELDS` has already refused a non-string)."""
    value = manifest.get("compiled_pipeline_fingerprint")
    if value is not None and not re.fullmatch("[0-9a-f]{64}", value):
        raise malformed_error(("compiled_pipeline_fingerprint",), "must be 64 lowercase hex digits")


def check_manifest(manifest: Any) -> dict[str, Any]:
    """Refuse anything but a manifest of the schema above; return it typed as an object.

    `build_manifest` runs this on its own output and every reader on what it reads. Messages
    name fields and tables, never a recorded value.
    """
    if not isinstance(manifest, dict):
        raise ManifestError(
            "malformed",
            "evidence manifest is malformed: the top level must be a JSON object.",
            text=_mtext.top_level_object,
        )
    _check_fields(manifest, _FIELDS, ())
    kind = _evidence_kind()
    if not kind.accepts_tag(manifest["schema_version"]):
        accepted = " or ".join([kind.payload_schema, *sorted(kind.read_aliases)])
        raise malformed_error(
            ("schema_version",), f"must be {accepted}", "must be a supported schema version"
        )
    _check_compiled_fingerprint(manifest)
    if manifest.get("path_base", PATH_BASE_PROJECT) != PATH_BASE_PROJECT:
        raise malformed_error(("path_base",), f"must be absent or {PATH_BASE_PROJECT}")
    if "path_base" in manifest and "project_manifest" not in manifest:
        raise malformed_error(("project_manifest",), "is required with path_base")
    for group in ("input_fingerprints", "output_fingerprints"):
        for table, info in manifest[group].items():
            if not isinstance(info, dict):
                raise malformed_error((group, table), "must be an object")
            _check_fields(info, _ENTRY_FIELDS, (group, table))
    for table, count in manifest.get("row_counts", {}).items():
        if not _is(count, (int,)):
            raise malformed_error(("row_counts", table), "must be an integer")
    return manifest


def _no_constant(name: str) -> Any:
    raise ValueError(f"{name} is not JSON")


def read_manifest(path: Path, project: Path | None = None) -> dict[str, Any]:
    """The one way a manifest file is read: parsed, checked by `check_manifest`, and every
    stored file path sent through `resolve_manifest_path` (`project` is the typed `--project`).

    Raises `ManifestError` with kind `missing` (no regular file there), `unreadable` (I/O,
    encoding, or not JSON; NaN and Infinity are refused because the hash cannot carry them),
    as `check_manifest`, or as the resolver. Messages name the file, never its content.
    """
    try:
        is_file = path.is_file()
    except OSError:  # a name too long for the filesystem has no file behind it
        is_file = False
    if not is_file:
        raise ManifestError(
            "missing",
            "evidence file not found.",
            text=_mtext.file_not_found,
        )
    refusal = None
    typed = None
    try:
        parsed = _json.loads(path.read_text(encoding="utf-8"), parse_constant=_no_constant)
    except (OSError, UnicodeDecodeError) as exc:
        refusal = f"could not read the manifest: {type(exc).__name__}"
        typed = partial(_mtext.unreadable, type(exc).__name__)
    except (ValueError, RecursionError):
        # A fixed reason: the parser's message can quote the file's content.
        refusal = "could not parse the manifest as JSON: not valid JSON"
        typed = _mtext.unparsable
    # Raised outside the handlers so the parser's error, which can quote the file, is not chained.
    if refusal is not None:
        raise ManifestError("unreadable", refusal, text=typed)
    manifest = check_manifest(parsed)
    for _at, _table, field, raw, _recorded_fp in _stored_files(manifest):
        resolve_manifest_path(manifest, raw, manifest_file=path, project=project, field=field)
    return manifest


@cache
def _evidence_kind() -> KindSpec:
    """The pinned engine's `evidence` record kind: its tags and its location fields."""
    from decoy_engine.records import kind_spec

    return kind_spec("evidence")


@cache
def evidence_location_fields() -> frozenset[tuple[str, ...]]:
    """The location fields of a manifest: the pinned engine's evidence `path_fields`."""
    return location_fields(getattr(_evidence_kind(), "path_fields", ()), "/payload/")


def display_manifest(manifest: Mapping[str, Any]) -> DisplayCopy:
    """The one display copy of a manifest (`manifest_hash` as recorded: never verified)."""
    return display_copy(manifest, evidence_location_fields())


def manifest_hash_ok(manifest: dict[str, Any]) -> bool:
    """Whether the recorded `manifest_hash` matches the recorded manifest (unkeyed)."""
    return bool(manifest.get("manifest_hash", "") == compute_manifest_hash(manifest))


def digest_preview(value: object, width: int) -> str:
    """A canonical digest's first `width` characters; a cut legacy value could look like a host."""
    if isinstance(value, str) and re.fullmatch(r"sha256:[0-9a-f]{64}", value):
        return value[:width] + "..."
    return "(not a digest)"


def _stored_files(
    manifest: dict[str, Any],
) -> list[tuple[int, str, tuple[str, ...], str, str]]:
    """(0 pipeline / 1 input / 2 output, table, field, recorded path, recorded fingerprint) for
    every stored path that names a file. An entry with a null fingerprint names no file (a URL
    source, or a target the run wrote nothing to), so it is metadata only."""
    found: list[tuple[int, str, tuple[str, ...], str, str]] = [
        (0, "", ("pipeline_path",), manifest["pipeline_path"], manifest["pipeline_fingerprint"])
    ]
    for at, group in ((1, "input_fingerprints"), (2, "output_fingerprints")):
        for table, info in manifest[group].items():
            if info["fingerprint"] is not None:
                found.append((at, table, (group, table, "path"), info["path"], info["fingerprint"]))
    return found


def _same_file(a: Path, b: Path | None) -> bool:
    try:
        return b is not None and os.path.samefile(a, b)
    except OSError:
        return False


def _find_manifest_project(
    project: Path | None, manifest_file: Path | None, written_at: str | None
) -> Path | None:
    failure: LayoutError | None = None
    root: Path | None = None
    try:
        if project is not None:
            root = find_project(None, project).root
        elif manifest_file is not None and written_at is not None:
            found = find_project(manifest_file.resolve().parent, None)
            root = None if found.implicit else found.root
    except LayoutError as exc:
        failure = exc
    # Raised outside the handler so no layout error is chained onto the refusal.
    if failure is not None:
        if project is not None:
            raise ManifestError(
                failure.code,
                f"{failure.code}: cannot use --project",
                text=partial(_mtext.project_flag, failure.code),
            )
        # The descriptor's stored body, else `<code>: <label>` for a bare layout error. Never
        # the error's own `message`, which a bare `LayoutError` fills with free text.
        body = message_of(failure)
        text = body if body is not None else coded_failure(failure)
        raise ManifestError(failure.code, render(text), text=text)
    return root


def _manifest_root(
    manifest: dict[str, Any], manifest_file: Path | None, project: Path | None
) -> Path | None:
    """The folder `path_base: "project"` paths are read from; None for the old rule.

    The root is the typed `--project`, else the marker above the manifest file. Either way the
    manifest file must sit where the run wrote it in that project (`project_manifest`).
    """
    if manifest.get("path_base") != PATH_BASE_PROJECT:
        return None
    where = "the manifest"
    written_at = manifest["project_manifest"]
    root = _find_manifest_project(project, manifest_file, written_at)
    if root is None:
        why = (
            "was written outside its Decoy project"
            if written_at is None
            else "records paths relative to a Decoy project, and no project marker was found "
            "above it"
        )
        raise ManifestError(
            "project_not_found",
            f"{where} {why}; pass --project with the project folder.",
            text=partial(_mtext.project_not_found, written_at is None),
        )
    if written_at is not None:
        expected = contained_path(root, written_at)
        if expected is None:
            raise outside_project_error(("project_manifest",))
        if not _same_file(expected, manifest_file):
            raise ManifestError(
                "project_mismatch",
                f"{where} is not where its run wrote it in this Decoy project (another project "
                "or another place); verify it where the run wrote it.",
                text=_mtext.project_mismatch,
            )
    return root


def resolve_manifest_path(
    manifest: dict[str, Any],
    raw: str,
    *,
    manifest_file: Path | None,
    project: Path | None = None,
    field: tuple[str, ...] | str = ("path",),
) -> Path:
    """The one way a stored manifest path becomes a file path (sentry G-ONE-MANIFEST-PATH).

    `manifest_file` is where `manifest` was read from and `project` the typed `--project`; with
    `path_base: "project"` they give the root (`_manifest_root`), never the working directory
    or `DECOY_PROJECT`. A manifest without `path_base` keeps the old rule: `raw` as recorded,
    a relative one from the working directory. An absolute path (a file outside the project,
    recorded as such) is read as recorded. Every other path is parsed by
    `decoy.cli.io.contained_path`, the one rule for stored relative paths: "/" only, no drive or
    UNC anchor, and it must stay inside the root (no climb above it, no symlink out).
    Otherwise `ManifestError` names `field` (a tuple of segments; a plain string is one segment),
    not the path.
    """
    root = _manifest_root(manifest, manifest_file, project)
    if root is None or posixpath.isabs(raw) or os.path.isabs(raw):
        return Path(raw)
    path = contained_path(root, raw)
    if path is None:
        raise outside_project_error(field)
    return path


def manifest_file_available(path: Path, regular_only: bool = False) -> bool:
    """Whether `path` names a file to hash. An OS error from the check (a name too long for the
    filesystem, a loop) means there is no such file, so it is a finding and not a crash."""
    try:
        return path.is_file() if regular_only else path.exists()
    except (OSError, ValueError):
        return False


def verify_manifest_issues(
    manifest: dict[str, Any],
    *,
    manifest_file: Path | None = None,
    project: Path | None = None,
    regular_files_only: bool = False,
) -> list[EvidenceIssue]:
    """Verify a manifest's fingerprints against the current on-disk state.

    The one reader `report verify` and `decoy ci check` share. `manifest_file` and the typed
    `project` locate the root of a `path_base: "project"` manifest. Raises `ManifestError` for a
    malformed manifest, a path outside the project, or a root that is missing or does not hold
    the manifest; every path is checked before any file is hashed. Empty means the UNKEYED
    manifest_hash and every fingerprint match. Messages are built from displayed parts.
    `regular_files_only` (`decoy ci check`, an untrusted change): a path that is not a regular
    file (FIFO, device) is reported missing instead of hashed, so it cannot hang the check.
    """
    check_manifest(manifest)
    # All resolved before any hashing so a refused path never leaves a partial result.
    checks = [
        (
            at,
            f" (table {display_text(table)!r})" if at else "",
            display_location(raw),
            recorded,
            resolve_manifest_path(
                manifest, raw, manifest_file=manifest_file, project=project, field=field
            ),
        )
        for at, table, field, raw, recorded in _stored_files(manifest)
    ]

    issues: list[EvidenceIssue] = []
    recorded_hash = manifest["manifest_hash"]
    computed_hash = compute_manifest_hash(manifest)
    if recorded_hash != computed_hash:
        issues.append(
            EvidenceIssue(
                "manifest_hash_mismatch",
                f"manifest integrity: manifest_hash mismatch "
                f"(recorded {digest_preview(recorded_hash, 16)}, "
                f"computed {digest_preview(computed_hash, 16)}); "
                "manifest file may have been edited",
            )
        )
        # Keep going so every other issue surfaces in the same pass.
    # Kinds stay literal in each call: `decoy ci` allowlists them by reading this module.
    for at, label, text, recorded, path in checks:
        what = ("pipeline", "input", "output")[at]
        if not manifest_file_available(path, regular_files_only):
            issues.append(
                EvidenceIssue(
                    ("pipeline_missing", "input_missing", "output_missing")[at],
                    f"{what} missing: {text}{label} not found",
                )
            )
            continue
        try:
            current = hash_file(path)
        except OSError:
            current = ""
        if current != recorded:
            issues.append(
                EvidenceIssue(
                    (
                        "pipeline_fingerprint_changed",
                        "input_fingerprint_changed",
                        "output_fingerprint_changed",
                    )[at],
                    f"{what} fingerprint changed: {text}{label} "
                    f"(recorded {digest_preview(recorded, 16)}, "
                    f"current {digest_preview(current, 16)})",
                )
            )
    return issues


def verify_manifest(
    manifest: dict[str, Any], *, manifest_file: Path | None = None, project: Path | None = None
) -> list[str]:
    """`verify_manifest_issues` rendered as the public list of issue strings."""
    issues = verify_manifest_issues(manifest, manifest_file=manifest_file, project=project)
    return [issue.message for issue in issues]


# Public exports (used by run.py --evidence-out and tests)
__all__ = [
    "ManifestError",
    "build_manifest",
    "check_manifest",
    "compute_manifest_hash",
    "digest_preview",
    "display_manifest",
    "hash_file",
    "manifest_hash_ok",
    "read_manifest",
    "resolve_manifest_path",
    "verify_manifest",
    "verify_manifest_issues",
]
