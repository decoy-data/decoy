"""One spelling for a typed cell in every JSON the CLI writes (`ui.output.json_cell`)."""

from __future__ import annotations

import datetime as dt
import io
import json
from decimal import Decimal

import pyarrow as pa
from rich.console import Console

from decoy.cli.gen import sample_tables
from decoy.ui.output import OutputMode, OutputState, emit_json, json_cell


def _state() -> OutputState:
    console = Console(file=io.StringIO())
    return OutputState(mode=OutputMode.json, verbose=False, console=console, err_console=console)


def test_timestamp_with_offset_keeps_its_offset_and_space() -> None:
    stamp = dt.datetime(2021, 3, 4, 5, 6, 7, tzinfo=dt.timezone(dt.timedelta(hours=-6)))
    assert json_cell(stamp) == "2021-03-04 05:06:07-06:00"


def test_decimal_keeps_trailing_zeros() -> None:
    assert json_cell(Decimal("12.3400")) == "12.3400"


def test_preview_and_report_spell_one_timestamp_the_same(capsys) -> None:
    stamp = dt.datetime(2021, 3, 4, 5, 6, 7, tzinfo=dt.timezone.utc)
    table = pa.table({"t": pa.array([stamp], type=pa.timestamp("us", tz="UTC"))})
    preview = sample_tables({"x": table}, ["x"], 1)[0]["sample"][0]["t"]

    emit_json(_state(), {"sample": [{"t": preview}]})
    emit_json(_state(), {"report": {"sampled_values": {"x.t": [stamp]}}})
    first, second = (json.loads(line) for line in capsys.readouterr().out.splitlines())
    assert first["sample"][0]["t"] == second["report"]["sampled_values"]["x.t"][0]
