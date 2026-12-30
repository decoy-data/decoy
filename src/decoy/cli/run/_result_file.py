"""The run result document's two destinations: the library record and the `--result` file.

`build` (in `_result`) makes one `Document`; this module stores it as a `run-result` record and
writes it to `--result`, once, before the envelope says whether either landed. A failure of either
is one stderr line with a code and no path, and never changes the exit integer.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, replace
from pathlib import Path
from typing import TYPE_CHECKING

from decoy._atomic import AtomicWriteError, WriteMode, describe, write_local_target
from decoy.cli.io import RESULT_PREFIX, result_not_replaceable
from decoy.cli.run._context import RunContext, library_choice, library_label, output_placement
from decoy.ui.output import OutputMode, ResultStatus, VerifiedPayload
from decoy.ui.theme import warn

if TYPE_CHECKING:
    from decoy.cli.io import OutputPlacement


@dataclass(frozen=True)
class Document:
    """What the builder hands back: the `result` payload (None when the build failed), the
    `result_status` member and the run's exit integer."""

    payload: VerifiedPayload | None
    status: ResultStatus
    exit_code: int
    # A restricted run: the file is announced by its role, never by the path the user typed.
    restricted: bool = False


def _placement_refused(ctx: RunContext) -> str | None:
    """A reason code when `--result` may not be written.

    A run that reached the engine has passed the gate. Any other one, and a run with a layout
    fault, writes only where nothing is destroyed and the path is none of the run's own files; a
    config that does not load names no files, so the first of the two is all there is. Fails
    closed on an error, and then the code names the exception class.
    """
    from decoy.cli.gate import layout_findings, parse_pipeline_yaml

    assert ctx.result is not None  # the one caller, `write_file`, has checked it
    try:
        raw = getattr(ctx, "raw", None)
        if raw is None:
            pipeline = parse_pipeline_yaml(ctx.config)[0]
            raw = pipeline.config if pipeline is not None else None
        config = raw if isinstance(raw, dict) else {}
        placement = output_placement(ctx)
        passed = ctx.execution_started and not layout_findings(ctx.config, config, placement)
        clear = passed or (
            _holds_nothing(ctx.result) and _result_path_clear(ctx.config, config, placement)
        )
    except (OSError, ValueError, TypeError, KeyError, AttributeError) as exc:
        return f"output_path_refused_{type(exc).__name__}"
    return None if clear else "output_path_refused"


def _holds_nothing(path: Path) -> bool:
    """Whether writing `path` destroys nothing: it is new, empty or an earlier result."""
    if not result_not_replaceable(path):
        return True
    return not path.is_symlink() and path.is_file() and path.stat().st_size == 0


def _result_path_clear(config_path: Path, config: dict, placement: OutputPlacement) -> bool:
    """Whether the `--result` path is none of the run's own files. It asks about that one path, so
    no other layout fault can hide the answer: not a source, the pipeline, a key or a snapshot, not
    another output, and nothing under the project's `out/`."""
    from decoy.cli.io import (
        LayoutError,
        OutputKind,
        Phrase,
        batch_folder,
        delivery_root,
        find_project,
        overlaps_root,
        project_out_folder,
        resolved_output_collisions,
        run_outputs,
        source_inputs,
    )

    fixed = placement.directory if placement.kind == "fixed" else None
    batch = batch_folder(delivery_root(config, fixed))
    written = run_outputs(config, placement, config_path, fixed, batch=batch)
    mine = next(out for out in written if out.kind is OutputKind.RESULT)
    read = source_inputs(config, config_path.parent, placement.inputs, placement.secret_ref)
    protected = ((Phrase.PIPELINE_FILE, config_path), *read)
    if resolved_output_collisions((mine,), protected, placement.library):
        return False
    if any(resolved_output_collisions((other, mine)) for other in written if other is not mine):
        return False
    try:
        root = find_project(config_path.resolve().parent, None).root
    except LayoutError:
        return True
    return not overlaps_root(mine, project_out_folder(root))


def store_record(ctx: RunContext, document: Document) -> None:
    """Store the document as a `run-result` record: the one store call, so every exit path that
    writes the envelope stores it, built once by `build`. Never changes the exit code (plan 4.17).
    A renderer calls it before it projects the library outcome, so the outcome it shows is final;
    the later call from `write_file` then stores nothing.

    A preview, `--no-library`, a refusal before the run starts, a failed build and a second call
    for the same run store nothing, and neither does a run whose evidence store already failed
    (it warned once; the root is the cause). "Before the run starts" is `ctx.execution_started`,
    never the failure category: a post-start engine fault can be a `usage` failure.
    """
    if (
        ctx.no_library
        or ctx.rows is not None
        or document.payload is None
        or not ctx.execution_started
    ):
        return
    choice = library_choice(ctx)
    prior = ctx.library_outcome
    if prior is not None and (prior.result or prior.status == "failed"):
        return
    from decoy.cli.library import store_run_result

    resolved = library_label(ctx.config, restricted=document.restricted)
    outcome = resolved.failed or store_run_result(
        document.payload.to_json(),
        root=choice.root,
        label=resolved.label,
        invocation_id=ctx.invocation_id,
        prior=prior,
    )
    ctx.library_outcome = outcome
    # Not gated on --quiet: a warning about a lost record is not chatter.
    if outcome.status == "failed":
        ctx.state.err_console.print(
            warn("warning:"),
            f"{outcome.code}: the run's result record was not stored in the library",
            markup=False,
        )


def _file_bytes(payload: VerifiedPayload) -> bytes:
    """The `--result` file bytes: `schema` first, so a later sample can tell by the prefix alone
    that the file is a result. Raises OSError if the prefix is not the one the check expects."""
    plain = payload.to_json()
    ordered = {"schema": plain.get("schema")} | {k: v for k, v in plain.items() if k != "schema"}
    body = json.dumps(ordered, indent=2).encode("utf-8")
    if not body.startswith(RESULT_PREFIX):
        raise OSError("result prefix")
    return body


def write_file(ctx: RunContext, document: Document) -> Document:
    """Write the document to `--result` and return it with `result_status.file` filled.

    The one writer of the file: `emit` and `report_error` call it before the envelope is
    written, so the envelope can say whether the file landed. The path goes through the
    placement rules first, then `write_local_target` (replace, atomic). A failure is one stderr
    line with the code and no path, and never changes the exit integer.
    """
    store_record(ctx, document)
    if ctx.result is None:
        return document
    status = document.status
    code = None
    if document.payload is None:
        code = status.code
    elif ctx.sample is not None and result_not_replaceable(ctx.result):
        # The one allowlist for a sample's result, on every exit path: nothing else is replaced.
        code = "output_path_refused"
    elif (refused := _placement_refused(ctx)) is not None:
        code = refused
    else:
        try:
            body = _file_bytes(document.payload)
            write_local_target(ctx.result, body, WriteMode.REPLACE)
        except (AtomicWriteError, OSError) as exc:
            code = describe(exc) if isinstance(exc, AtomicWriteError) else type(exc).__name__
    if code is None:
        status = replace(status, file="written")
        if ctx.state.mode is OutputMode.default:
            # A failure names the file by its flag: the path is an operand of a refused run.
            shown = "written to the --result file" if document.restricted else str(ctx.result)
            ctx.state.console.print("Result:", shown, markup=False)
    else:
        status = replace(status, file="failed")
        if document.payload is not None:
            status = replace(status, code="run_result_write_failed")
            if ctx.state.mode is not OutputMode.quiet:
                ctx.state.err_console.print(
                    warn("warning:"), f"run_result_write_failed ({code})", markup=False
                )
    return replace(document, status=status)
