"""The `decoy run` summary says whether generated tables came from the seed or a master key.

Mutation: dropping the line turns these red.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from tests.e2e.validate_refusals._project import decoy, write

_CONFIG = """\
version: 2
global_settings: {seed: 41}
tables:
  - name: g
    row_count: 3
    generate_columns:
      - {name: n, type: sequence, start: 1}
targets:
  g: {type: file, format: csv, path: g.csv}
"""


@pytest.mark.parametrize(
    ("args", "shown"),
    [([], "seed 41"), (["--master-key", "ab" * 32, "--key-label", "qa"], "master key")],
)
def test_the_summary_names_the_path(tmp_path: Path, args: list[str], shown: str) -> None:
    (tmp_path / "gen.yaml").write_text(_CONFIG, encoding="utf-8")

    result = decoy("run", tmp_path / "gen.yaml", "--mode", "generate", "--no-native", *args)

    assert result.exit_code == 0, result.output
    (line,) = [x for x in result.output.splitlines() if "Seeding" in x]
    assert shown in line


def test_a_mask_run_has_no_seeding_line(tmp_path: Path) -> None:
    result = decoy("run", write(tmp_path), "--no-native")

    assert result.exit_code == 0, result.output
    assert "Seeding" not in result.output
