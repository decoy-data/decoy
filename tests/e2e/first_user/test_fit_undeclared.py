"""Recorded bytes of the setup read (`init --preset generate`) and of a fully declared `fit`.

The files under `tests/fixtures/` were written before the fit's read path was restructured; a
change to either output is a behavior change, not a fixture to re-record.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from typer.testing import CliRunner

from decoy.__main__ import app

runner = CliRunner()
_FIXTURES = Path(__file__).resolve().parents[2] / "fixtures"
_SETUP = _FIXTURES / "fit_setup_read"
_DECLARED = _FIXTURES / "fit_declared_bytes"


@pytest.fixture(autouse=True)
def _workspace(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setenv("DECOY_HOME", str(tmp_path / "home"))
    monkeypatch.setenv("COLUMNS", "100")
    # Relative paths, so the recorded output holds no temporary folder.
    monkeypatch.chdir(tmp_path)
    return tmp_path


def _write_csv(path: Path, header: str, rows: list[list[str]]) -> None:
    body = [",".join(row) for row in rows]
    path.write_text("\n".join([header, *body]) + "\n", encoding="utf-8")


def _setup_rows(count: int) -> list[list[str]]:
    rows = []
    for i in range(count):
        row = [
            str((i * 37) % 901),
            f"{((i * 53) % 700) / 100:.2f}",
            f"{(i * 7) % 40:05d}",
            "true" if i % 3 else "false",
            f"20{10 + i % 12:02d}-{1 + i % 12:02d}-{1 + i % 27:02d}",
        ]
        rows.append([("" if (i + 1) % (11 + pos) == 0 else cell) for pos, cell in enumerate(row)])
    return rows


@pytest.mark.parametrize(("name", "rows", "limit"), [("whole", 120, None), ("sampled", 400, 150)])
def test_generate_scaffold_bytes_are_unchanged(
    _workspace: Path, name: str, rows: int, limit: int | None
) -> None:
    if limit is not None:
        home = _workspace / "home"
        home.mkdir()
        (home / "settings.json").write_text(
            json.dumps({"schema_version": "1.0", "fit": {"max_rows": limit}}), encoding="utf-8"
        )
    _write_csv(Path("people.csv"), "n,amount,code,flag,day", _setup_rows(rows))
    result = runner.invoke(app, ["init", "people.csv", "--preset", "generate", "-o", "p.yaml"])
    assert result.exit_code == 0, result.output
    recorded = _SETUP / name
    assert Path("people.snapshot.json").read_bytes() == (recorded / "snapshot.json").read_bytes()
    assert Path("p.yaml").read_bytes() == (recorded / "config.yaml").read_bytes()


def _declared_rows(count: int) -> list[list[str]]:
    rows = []
    for i in range(count):
        row = [
            str((i * 37) % 901),
            f"{((i * 53) % 700) / 100:.2f}",
            ["CA", "NY", "TX"][i % 3],
            f"{(i * 7) % 40:05d}",
            "9999-12-31"
            if i % 9 == 0
            else f"20{10 + i % 12:02d}-{1 + i % 12:02d}-{1 + i % 27:02d}",
            f"2024-{1 + i % 12:02d}-{1 + i % 27:02d} {i % 24:02d}:{(i * 7) % 60:02d}:00",
        ]
        rows.append([("" if (i + 1) % (11 + pos) == 0 else cell) for pos, cell in enumerate(row)])
    return rows


_DECLARED_ARGS = [
    *["--integer", "n", "--decimal", "amount=10,2", "--text", "state", "--text", "code"],
    *["--date", "day", "--preserve-date", "day=9999-12-31", "--include-values"],
    *["--parse-dates", "seen"],
]


@pytest.mark.parametrize("output", ["text", "json"])
@pytest.mark.parametrize(("name", "extra"), [("whole", []), ("sampled", ["--rows", "200"])])
def test_declared_fit_bytes_are_unchanged(name: str, extra: list[str], output: str) -> None:
    _write_csv(Path("people.csv"), "n,amount,state,code,day,seen", _declared_rows(300))
    json_flag = ["--json"] if output == "json" else []
    result = runner.invoke(
        app, ["fit", "people.csv", "-o", "snap.json", *_DECLARED_ARGS, *extra, *json_flag]
    )
    recorded = _DECLARED / f"{name}-{output}"
    assert result.stdout_bytes == (recorded / "stdout").read_bytes()
    assert result.stderr_bytes == (recorded / "stderr").read_bytes()
    assert result.exit_code == int((recorded / "exit_code").read_text(encoding="utf-8"))
    assert Path("snap.json").read_bytes() == (recorded / "snapshot.json").read_bytes()
