"""A type mismatch in a condition says what is wrong and what to write."""

from __future__ import annotations

from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq
import pytest
from decoy_engine.reasons import type_problem_text
from typer.testing import CliRunner

from decoy.__main__ import app

_PROGRAM = """decoy 1

pipeline {{
  mask t from parquet("in.parquet") to parquet("out.parquet") {{
    s : redact when {condition}
    keep n
  }}
}}
"""


@pytest.mark.parametrize("command", ["validate", "run"])
@pytest.mark.parametrize(
    ("condition", "problem"), [("n == 'x1'", "number_with_text"), ("s == 7", "text_with_number")]
)
def test_the_refusal_says_what_to_write(
    command: str, condition: str, problem: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)
    pq.write_table(pa.table({"n": [1, 2], "s": ["a", "b"]}), tmp_path / "in.parquet")
    (tmp_path / "p.decoy").write_text(_PROGRAM.format(condition=condition), "utf-8")
    result = CliRunner().invoke(app, [command, "p.decoy"])
    assert result.exit_code != 0, result.output
    said = " ".join(result.output.split())
    text = str(type_problem_text(problem))
    # `run` shortens a long first finding and points at `validate`, which gives the whole text.
    assert (text if command == "validate" else text[:100]) in said, said
    assert "x1" not in said
    assert not (tmp_path / "out.parquet").exists()
