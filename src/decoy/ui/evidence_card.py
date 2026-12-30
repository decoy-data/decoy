"""The `decoy report show` evidence manifest summary card."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from decoy.safe_url import DisplayCopy, display_path, path_arg
from decoy.ui.card import render_card, set_aside_sentence
from decoy.ui.output import OutputState
from decoy.ui.table import make_table
from decoy.ui.theme import warn


def render_manifest_card(
    state: OutputState,
    shown: DisplayCopy,
    evidence_file: Path,
    *,
    hash_ok: bool,
) -> None:
    """Human-readable evidence manifest summary card.

    `shown` is the display copy of the manifest (`display_manifest`): the card reads every field,
    the row counts included, from it. `hash_ok` is the caller's `manifest_hash` check on the
    recorded one (informational only).
    """
    if not isinstance(shown, DisplayCopy):
        raise TypeError("render_manifest_card takes the display copy of a manifest")

    schema_v = shown.get("schema_version", "?")
    run_id = shown.get("run_id", "?")
    run_ts = shown.get("run_timestamp", "?")
    cli_v = shown.get("cli_version", "?")
    eng_v = shown.get("engine_version", "?")
    pipeline_path = shown.get("pipeline_path", "?")
    pipeline_fp = shown.get("pipeline_fingerprint") or ""
    key_label = shown.get("key_label") or "(none)"
    warnings_list = shown.get("warnings") or []
    timings_list = shown.get("timings") or []
    hash_status = "ok (unkeyed integrity check)" if hash_ok else "MISMATCH (manifest may be edited)"

    facts: list[tuple[str, str]] = [
        ("Schema version", schema_v),
        ("Producer", shown.get("producer", "?")),
        ("Run ID", run_id[:16] + "..." if len(run_id) > 16 else run_id),
        ("Run timestamp", run_ts),
        ("CLI version", cli_v),
        ("Engine version", eng_v),
        ("Pipeline", pipeline_path),
        ("Pipeline fingerprint", pipeline_fp[:23] + "..." if pipeline_fp else "(none)"),
        ("Key label", key_label),
        ("Manifest hash", hash_status),
        ("Warnings", str(len(warnings_list))),
        ("Timings recorded", str(len(timings_list))),
    ]

    render_card(
        state,
        command="decoy report show",
        facts=facts,
        next_hint=f"decoy report verify {path_arg(display_path(evidence_file))}",
        status="ok" if hash_ok else "warn",
    )

    for group, title in (("input_fingerprints", "Input"), ("output_fingerprints", "Output")):
        entries = shown.get(group) or {}
        if not entries:
            continue
        t = make_table(
            "Table", "Path", "Fingerprint (prefix)", "Method", "Size", title=f"{title} fingerprints"
        )
        for tname, info in entries.items():
            if not isinstance(info, dict):
                continue
            fp = (info.get("fingerprint") or "")[:23] + "..."
            method = info.get("fingerprint_method") or "?"
            size = str(info.get("size_bytes") or "?")
            t.add_row(tname, str(info.get("path", "?")), fp, method, size)
        state.console.print(t)

    _summary_tables(state, shown)

    if not hash_ok:
        state.err_console.print(
            warn("warning:"),
            "manifest_hash does not match the manifest body. "
            "The manifest file may have been edited. "
            "Run `decoy report verify` for a full fingerprint check.",
        )


def row_count_table(shown: DisplayCopy) -> tuple[list[str], list[list[Any]], list[str]]:
    """The columns and rows of a report's row counts, and the sentences under them. `Set aside`
    and the sentences are there only when the manifest speaks of rows set aside
    (`shown.set_aside`, which `display_manifest` fills)."""
    counts = shown.get("row_counts") or {}
    aside = getattr(shown, "set_aside", {})
    if not aside:
        return ["Table", "Rows"], [[table, rows] for table, rows in counts.items()], []
    extra = {table: "" for table in aside if table not in counts}
    body, said = [], []
    for table, rows in {**counts, **extra}.items():
        found = aside.get(table, 0)
        body.append([table, rows, "unknown" if found is None else found])
        if found:
            named = table if table in extra else f"table {table}"
            said.append(set_aside_sentence(named, found))
    return ["Table", "Rows", "Set aside"], body, said


def _summary_tables(state: OutputState, shown: DisplayCopy) -> None:
    """The masking strategies and row counts tables, read from the display copy."""
    # Strategies table
    strategies = shown.get("strategies") or []
    if strategies:
        t = make_table("Table", "Column", "Strategy", title="Masking strategies")
        for s in strategies:
            if not isinstance(s, dict):
                continue
            t.add_row(s.get("table", "?"), s.get("column", "?"), s.get("strategy", "?"))
        state.console.print(t)

    columns, rows, said = row_count_table(shown)
    if rows:
        t = make_table(*columns, title="Row counts")
        for row in rows:
            t.add_row(*map(str, row))
        state.console.print(t)
        for line in said:
            state.console.print(line, markup=False, highlight=False, soft_wrap=True)
