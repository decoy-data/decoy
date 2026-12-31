"""`decoy unmask` -- recover fpe-masked columns from a masked output file.

Capability-gaps WS1 (2026-06-12). The inverse of the fpe leg of
`decoy run`: the SAME pipeline config the mask run used carries the
mask secret reference (`--mask-secret` or `global_settings.mask_secret_ref`) plus per-column
namespace/charset, which is exactly what `decoy_engine.unmask_pipeline`
needs to re-derive the key and invert the permutation. An fpe column is reversed only when the
config proves how every value in it was made; one that fpe made only in part (a `when:` gate, a kept
orphan key) keeps its masked values and is reported not_reversed_mixed. One-way strategies (hash,
redact, faker, date_shift, ...) pass through unchanged and are reported irreversible.

SECURITY: anyone holding the mask secret and the config can reverse its
fpe columns. The secret is the decryption key; the config only names it.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import TYPE_CHECKING, Any

import typer

from decoy import _mask_secret, _mask_secret_guidance
from decoy._atomic import AtomicWriteError
from decoy._config_file import (
    ConfigFileError,
    config_refusal,
    load_config_mapping,
    read_config_bytes,
)
from decoy._safe_messages import coded_failure
from decoy.cli._sources import read_file, refusal_message
from decoy.cli.exit_codes import EXIT_INPUT, EXIT_RUNTIME, exit_code_for
from decoy.cli.extras import refusal_text, secret_refusal_text
from decoy.cli.gate import schema_refusal_text
from decoy.cli.io import (
    Phrase,
    TargetFormatError,
    VaultOrigin,
    check_output_path,
    config_sha256,
    format_for_path,
    input_format,
    owning_pipeline,
    pipeline_argument,
    refuse_output_on_input,
    resolve_pipeline,
    side_file_default,
    vault_origin,
    write_private_table,
)
from decoy.cli.reports import is_vault_code, vault_failure_text, vault_hint, vault_text
from decoy.ui.output import (
    OutputMode,
    emit_error,
    emit_json,
    error_context,
    setup_output,
)
from decoy.ui.theme import code, success, warn

if TYPE_CHECKING:
    from decoy_engine import UnmaskColumnReport, UnmaskResult

    from decoy._safe_messages import FallbackText, SafeText
    from decoy.ui.output import OutputState

_UNMASK_EPILOG = """\
Examples:

  decoy unmask pipeline.yaml masked.csv
    Recover fpe columns into masked.unmasked.csv.

  decoy unmask pipeline.yaml masked.csv --output recovered.csv
    Choose the output path.

  decoy unmask pipeline.yaml masked.csv --table accounts
    Disambiguate when the config masks more than one table.

  decoy unmask pipeline.yaml masked.csv --json
    Emit the per-column reversibility report as JSON.

  decoy unmask pipeline.yaml masked.csv --vault vault.bin
    Also recover one-way columns the mask run vaulted
    (decoy run ... --vault vault.bin with vault: true columns).

Only values made by `strategy: fpe` reverse from the config alone. Other
values need the vault of the mask run. A column that is not reversed keeps
its masked values, and the report says so.

A vault does not say which run wrote a file. Decoy shows that they belong
together when the file is the unchanged output in the run folder, the vault
and the pipeline file are unchanged, and --table names its table. Without
that proof only columns come back that a full-length `hash` made in every
cell, marked "not verified"; anything else is refused. A copied, sorted or
converted file, an edited file and an --out-dir file have no proof. If you
know that file and vault belong together, add --same-run; the values are
marked "not verified". A vault or a file that the record names as another
is refused, with or without --same-run.

With a vault, two Unicode spellings of one text, or two time zone offsets of
one instant, share a masked value, so the other spelling can come back. --mask-secret (or the
config's global_settings.mask_secret_ref) must name the secret the mask
run used; the vault file is a re-identification map, store it separately from the
masked output. Unmask an fpe column with the Decoy build that masked it.

See also: decoy run, decoy explain transforms.
"""


# The CLI's code for a run folder record that names another vault or table.
_ORIGIN_MISMATCH = "vault_origin_mismatch"

# The words of the engine's detail for an unlisted foreign key under a masked parent key. The
# report has no field for it.
_PARENT_VALUE = "parent's masked value"


def _shape_is_readable(raw: dict[str, Any]) -> bool:
    """False when `tables` or a table's `columns` is no list, or a table or column name no text."""
    tables = raw.get("tables")
    if tables is None:
        return True
    return isinstance(tables, list) and all(
        isinstance(columns := t.get("columns") or [], list)
        and all(_named_by_text(item) for item in (t, *columns) if isinstance(item, dict))
        for t in tables
        if isinstance(t, dict)
    )


def _named_by_text(item: dict[str, Any]) -> bool:
    return item.get("name") is None or isinstance(item["name"], str)


def _notes(detail: str, warnings: tuple[str, ...]) -> str:
    """`detail` without the sentences a warning already says, so each shows once."""
    sentences = re.split(r"(?<=\.) ", detail)
    return " ".join(s for s in sentences if not any(s in w for w in warnings))


def unmask(
    config: str = pipeline_argument(
        help=(
            "The pipeline file (.yaml or .decoy) the mask run used. The mask secret (--mask-secret or "
            "its global_settings.mask_secret_ref) must be the one that run used."
        ),
    ),
    masked: Path = typer.Argument(
        ...,
        exists=True,
        dir_okay=False,
        readable=True,
        help="The masked file produced by `decoy run` for one table (read by the target's declared format, else by extension).",
    ),
    table: str | None = typer.Option(
        None,
        "--table",
        help="Which config table the masked file belongs to. Required when the config masks more than one table.",
    ),
    output: Path | None = typer.Option(
        None,
        "--output",
        "-o",
        help="Where to write the recovered CSV. Default: <masked>.unmasked.csv next to the input.",
    ),
    vault: Path | None = typer.Option(
        None,
        "--vault",
        exists=True,
        dir_okay=False,
        readable=True,
        help=(
            "Vault file the mask run wrote (decoy run --vault). Recovers "
            "one-way columns declared vault: true; decrypts under the "
            "mask secret (--mask-secret or global_settings.mask_secret_ref)."
        ),
    ),
    same_run: bool = typer.Option(
        False,
        "--same-run",
        help=(
            "You state that the vault and the masked file come from the same run, for a file "
            "Decoy cannot check. The values are marked not verified."
        ),
    ),
    mask_secret: str | None = typer.Option(None, "--mask-secret", help=_mask_secret.FLAG_HELP),
    json_: bool = typer.Option(
        False,
        "--json",
        help="Emit a structured JSON result on stdout. Errors still go to stderr.",
    ),
    quiet: bool = typer.Option(
        False,
        "--quiet",
        "-q",
        help="Suppress stdout. Errors still go to stderr; exit code carries the result.",
    ),
    verbose: bool = typer.Option(
        False,
        "--verbose",
        "-v",
        help="Enable debug-level CLI logs on stderr.",
    ),
) -> None:
    """Recover fpe-masked columns from a masked file using the pipeline config.

    Reverses the values that `strategy: fpe` made (format-preserving
    encryption is a keyed bijection; the key derives from the mask secret +
    namespace), and restores vaulted values with --vault. The report says what
    happened to each column. Exits 0 on success, 1 on a config/usage error,
    3 on a runtime failure.
    """
    state = setup_output(json_, quiet, verbose)
    ref = resolve_pipeline(config, state, "unmask")
    config_path = ref.yaml

    def _emit_error(
        message: SafeText | FallbackText,
        *,
        hint_text: SafeText | FallbackText | None = None,
        code: str | None = None,
    ) -> None:
        emit_error(
            state,
            "unmask",
            message,
            code=code,
            hint=hint_text,
        )

    try:
        data = read_config_bytes(config_path)
        raw = load_config_mapping(config_path, data)
    except (ConfigFileError, OSError) as exc:
        _emit_error(**config_refusal(exc))
        raise typer.Exit(code=exit_code_for(exc))
    try:
        _mask_secret.apply_mask_secret(raw, mask_secret)
    except _mask_secret.MaskSecretFlagError as exc:
        _emit_error(exc.shown)
        raise typer.Exit(code=EXIT_INPUT)

    if output is not None:
        try:
            check_output_path(output)
        except TargetFormatError as exc:
            _emit_error(coded_failure(exc))
            raise typer.Exit(code=EXIT_INPUT)

    if not _shape_is_readable(raw):
        # The engine's own refusal of the shape, before the tables are read here.
        from decoy_engine import parse_pipeline_config
        from decoy_engine.config import PipelineConfigError

        try:
            parse_pipeline_config(raw)
        except PipelineConfigError as exc:
            _emit_error(schema_refusal_text(exc, raw))
            raise typer.Exit(code=EXIT_INPUT)

    mask_tables = [
        t.get("name")
        for t in (raw.get("tables") or [])
        if isinstance(t, dict) and t.get("name") and t.get("columns")
    ]
    if table is not None:
        if table not in mask_tables:
            _emit_error(vault_text.unmask_unknown_table(mask_tables))
            raise typer.Exit(code=EXIT_INPUT)
        target_table = table
    elif len(mask_tables) == 1:
        target_table = mask_tables[0]
    else:
        _emit_error(
            vault_text.unmask_needs_table(mask_tables),
            hint_text=vault_text.unmask_needs_table_hint(),
        )
        raise typer.Exit(code=EXIT_INPUT)

    out_path = output if output is not None else side_file_default("unmasked", masked)
    refuse_output_on_input(
        out_path,
        (Phrase.INPUT_FILE, masked),
        (Phrase.VAULT, vault),
        (Phrase.KEY_FILE, _mask_secret.secret_file(raw)),
        pipelines=(config_path,),
    )

    origin = None
    pipeline = owning_pipeline(config_path, raw.get("name"), ref.project)
    if vault is not None:
        origin = _origin_word(
            state,
            masked=masked,
            vault=vault,
            pipeline_sha256=config_sha256(data),
            targets=raw.get("targets"),
            table=target_table,
            pipeline=pipeline,
            same_run=same_run,
        )

    import pyarrow as pa
    from decoy_engine import VaultError, reasons, unmask_pipeline
    from decoy_engine.config import PipelineConfigError
    from decoy_engine.errors import ConfigError
    from decoy_engine.execution import ExecutionError
    from decoy_engine.keyprovider import MaskSecretError
    from decoy_engine.plan import PlanCompileError

    # The declared format of the table's target when `masked` is that file, else the suffix rule.
    try:
        in_format, in_layout = input_format(raw, target_table, masked, config_path.parent, pipeline)
    except TargetFormatError as exc:
        _emit_error(coded_failure(exc))
        raise typer.Exit(code=EXIT_INPUT)

    inexact: ExecutionError | None = None
    try:
        # Read as a written output: a masked text such as `NA` is looked up as text.
        df = read_file(masked, in_format, in_layout, table=target_table, config=raw, written=True)
    except ExecutionError as exc:
        inexact = exc
    except Exception as exc:
        # The type only: a parse error can quote a cell, and the path is not ours to print.
        _emit_error(vault_text.unmask_unreadable(exc))
        raise typer.Exit(code=EXIT_INPUT)
    if inexact is not None:
        # The engine's coded, value-free refusal of a column it cannot convert exactly.
        _emit_error(refusal_message(inexact), code=inexact.code)
        raise typer.Exit(code=EXIT_INPUT)

    declared = [
        c.get("name")
        for t in raw.get("tables") or []
        if isinstance(t, dict) and t.get("name") == target_table
        for c in t.get("columns") or []
        if isinstance(c, dict)
    ]
    if declared and not any(name in df.columns for name in declared):
        _emit_error(vault_text.unmask_columns_missing())
        raise typer.Exit(code=EXIT_INPUT)

    try:
        # Admitted the way `run` admits it (an owner-only `file:` is checked on its open
        # descriptor); the engine gets the provider and never reads the ref itself.
        with _mask_secret.admitted_key_provider(raw) as key_provider:
            result = unmask_pipeline(
                raw,
                {target_table: pa.Table.from_pandas(df, preserve_index=False)},
                vault_path=str(vault) if vault is not None else None,
                key_provider=key_provider,
                vault_origin=origin,
            )
    except MaskSecretError as exc:
        # Before the class branches: a secret refusal gets its remedy whatever else it is.
        _emit_error(secret_refusal_text(exc, _mask_secret_guidance.UNMASK, raw))
        raise typer.Exit(code=EXIT_INPUT)
    except PlanCompileError as exc:
        _emit_error(refusal_text(exc, raw))
        raise typer.Exit(code=EXIT_INPUT)
    except PipelineConfigError as exc:
        _emit_error(schema_refusal_text(exc, raw))
        raise typer.Exit(code=EXIT_INPUT)
    except (ExecutionError, ConfigError, VaultError) as exc:
        # The engine re-raises a vault's failure as an ExecutionError with the vault's own code.
        failure_code = getattr(exc, "code", None)
        if failure_code == reasons.runtime.VAULT_ORIGIN_UNPROVEN:
            columns = getattr(exc, "columns", ())
            emit_error(
                state,
                "unmask",
                vault_text.vault_origin_unproven(columns),
                code=failure_code,
                hint=vault_text.vault_origin_unproven_hint(),
                context=error_context(columns=vault_text.vault_origin_columns(columns)),
            )
            raise typer.Exit(code=EXIT_INPUT)
        if is_vault_code(failure_code):
            _emit_error(
                vault_failure_text(exc),
                code=failure_code,
                hint_text=vault_hint(failure_code),
            )
            # A vault that fails authentication is a run-time failure; the rest is the input.
            if failure_code == reasons.runtime.VAULT_TAMPERED:
                raise typer.Exit(code=exit_code_for(exc))
            raise typer.Exit(code=EXIT_INPUT)
        _emit_error(coded_failure(exc))
        raise typer.Exit(code=EXIT_INPUT)
    except Exception as exc:  # runtime failure, not a usage problem
        # The type only: a runtime error's text can quote a source or masked cell.
        _emit_error(vault_text.unmask_failed(exc))
        raise typer.Exit(code=EXIT_RUNTIME)

    try:
        write_private_table(result.outputs[target_table], format_for_path(out_path), out_path)
    except AtomicWriteError as exc:
        _emit_error(vault_text.output_write_failed(exc))
        raise typer.Exit(code=EXIT_RUNTIME)

    _show_result(
        state,
        result,
        config=config,
        masked=masked,
        out_path=out_path,
        table=target_table,
        origin=None if vault is None else origin or "not_proven",
    )


def _origin_word(
    state: OutputState,
    *,
    masked: Path,
    vault: Path,
    pipeline_sha256: str,
    targets: object,
    table: str,
    pipeline: tuple[Path, str] | None,
    same_run: bool,
) -> str | None:
    """What the engine is told about the vault: `proven`, `stated` or nothing. A contradiction
    in the run folder's record ends the command here."""
    try:
        found = vault_origin(
            masked=masked,
            vault=vault,
            pipeline_sha256=pipeline_sha256,
            targets=targets,
            table=table,
            pipeline=pipeline,
        )
    except OSError as exc:
        emit_error(state, "unmask", vault_text.unmask_unreadable(exc))
        raise typer.Exit(code=EXIT_INPUT)
    refused = {
        VaultOrigin.OTHER_VAULT: vault_text.vault_of_another_run,
        VaultOrigin.OTHER_TABLE: vault_text.file_of_another_table,
    }.get(found)
    if refused is not None:
        emit_error(state, "unmask", refused(), code=_ORIGIN_MISMATCH)
        raise typer.Exit(code=EXIT_INPUT)
    if found is VaultOrigin.PROVEN:
        return "proven"
    return "stated" if same_run else None


def _entry(r: UnmaskColumnReport) -> dict[str, Any]:
    entry = {
        "table": r.table,
        "column": r.column,
        "strategy": r.strategy,
        "status": r.status,
        "detail": r.detail,
        "cause": r.cause,
    }
    if r.left_masked is not None:
        entry |= {"restored": r.restored, "left_masked": r.left_masked}
    return entry


def _show_result(
    state: OutputState,
    result: UnmaskResult,
    *,
    config: str,
    masked: Path,
    out_path: Path,
    table: str,
    origin: str | None,
) -> None:
    """The report of a written output in the active mode. `origin` is None without a vault."""
    entries = [_entry(r) for r in result.columns]
    # Said in every mode, also with --quiet: the values are in the file and nothing proves them.
    if any(e["status"] == "vault_reversed_unverified" for e in entries):
        state.err_console.print(
            warn("warning:"), vault_text.vault_not_verified(), markup=False, highlight=False
        )
    if state.mode is OutputMode.json:
        document = {
            "command": "unmask",
            "status": "ok",
            "config": str(config),
            "input": str(masked),
            "output": str(out_path),
            "table": table,
            "columns": entries,
            "warnings": list(result.warnings),
        }
        if origin is not None:
            document["vault_origin"] = origin
        emit_json(state, document)
        return
    if state.mode is not OutputMode.quiet:
        _print_report(state, entries, result.warnings, out_path)


def _print_report(
    state: OutputState, entries: list[dict[str, Any]], warnings: tuple[str, ...], out_path: Path
) -> None:
    """The terminal report: the summary line, the counts per vaulted column and the notes."""
    # `table_missing` is a pseudo-entry (column "*") for a CONFIGURED TABLE
    # absent from this single-file input (engine unmask.py ~L247), not a
    # column of the file we processed. Split it out so it is never counted
    # as a "column(s)"; it gets its own clause below.
    table_missing = [e for e in entries if e["status"] == "table_missing"]
    column_entries = [e for e in entries if e["status"] != "table_missing"]

    summary = _census_summary(column_entries, table_missing)
    state.console.print(success("OK"), code(str(out_path)))
    state.console.print(summary)
    for e in column_entries:
        if "left_masked" in e:
            line = vault_text.vault_counts(e["column"], e["restored"], e["left_masked"])
            state.console.print(" ", line, markup=False, highlight=False)
    for e in entries:
        if e["status"] in (
            "untouched",
            "reversed",
            "reversed_unverified",
            "vault_reversed",
            "vault_reversed_unverified",
            "vault_miss",
            "not_reversed_mixed",
            "table_missing",
        ) and (note := _notes(e["detail"], warnings)):
            # An untouched column is noted only when it may hold a masked key.
            if e["status"] == "untouched" and _PARENT_VALUE not in note:
                continue
            # table_missing carries column "*"; name the table instead so the
            # note identifies which configured table was absent.
            label = e["column"] if e["column"] != "*" else e["table"]
            line = f"{label}: {note}"
            state.console.print(" ", warn("note:"), line, markup=False, highlight=False)
    for line in warnings:
        # The engine's line quotes table and column names: print it as plain text.
        state.console.print(" ", warn("warning:"), line, markup=False, highlight=False)


UNMASK_EPILOG = _UNMASK_EPILOG


def _census_summary(column_entries: list[dict], table_missing: list[dict]) -> str:
    """One line that counts every column by what happened to it."""
    # Complete census: every present-column status the engine can emit
    # (enumerated from decoy_engine/unmask.py), so the counts always sum to
    # the number of real columns and no status can silently vanish. Keeping
    # all seven -- not just the ones a given run happens to hit -- is what makes
    # the arithmetic honest if a previously-unreachable status starts firing.
    _CENSUS_STATUSES = (
        "reversed",
        "reversed_unverified",
        "vault_reversed",
        "vault_reversed_unverified",
        "vault_miss",
        "irreversible",
        "not_reversed_mixed",
        "untouched",
    )
    counts = {
        status: sum(1 for e in column_entries if e["status"] == status)
        for status in _CENSUS_STATUSES
    }
    summary = (
        f"  {counts['reversed']} column(s) reversed, "
        f"{counts['irreversible']} irreversible, "
        f"{counts['untouched']} untouched."
    )
    # Surface each secondary bucket whenever it is non-empty, independent of
    # --vault: `vault_miss` arises precisely when a vault could NOT reverse a
    # requested column, and `reversed_unverified` for every fpe reversal (FF1 is
    # unauthenticated, even under a real secret) -- both are genuine per-column outcomes an
    # operator must see, not artifacts of whether a vault was passed.
    if counts["reversed_unverified"]:
        summary = summary[:-1] + f", {counts['reversed_unverified']} reversed (unverified)."
    if counts["vault_reversed"]:
        summary = summary[:-1] + f", {counts['vault_reversed']} vault-reversed."
    if counts["vault_reversed_unverified"]:
        summary = (
            summary[:-1] + f", {counts['vault_reversed_unverified']} vault-reversed (not verified)."
        )
    if counts["vault_miss"]:
        summary = summary[:-1] + f", {counts['vault_miss']} vault-miss."
    if counts["not_reversed_mixed"]:
        summary = summary[:-1] + f", {counts['not_reversed_mixed']} not reversed (mixed)."
    # Absent configured tables are their own clause so real columns and
    # missing tables are never conflated in one count.
    if table_missing:
        summary = summary[:-1] + (f", {len(table_missing)} configured table(s) not in this input.")
    return summary
