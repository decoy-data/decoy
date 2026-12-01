"""Every complete program in the language guides compiles."""

from __future__ import annotations

import re
from pathlib import Path

import polars as pl
import pytest

from decoy.lang import CODES, LangError, compile_text

_GUIDES = Path(__file__).resolve().parents[3] / "docs" / "guides" / "decoy-language"
_BLOCK = re.compile(r"```decoy\n(.*?)```", re.DOTALL)
_PROGRAMS = [
    (path.name, index, block)
    for path in sorted(_GUIDES.glob("*.md"))
    for index, block in enumerate(_BLOCK.findall(path.read_text(encoding="utf-8")))
]


def test_the_guides_hold_programs() -> None:
    assert len(_PROGRAMS) >= 5


@pytest.mark.parametrize(("page", "index", "program"), _PROGRAMS, ids=lambda item: str(item)[:24])
def test_a_program_in_a_guide_compiles(page: str, index: int, program: str) -> None:
    assert compile_text(program).config["version"] == 2


def test_the_error_page_lists_every_code_in_the_registry() -> None:
    # The registry is the one list of codes (`tests/unit/lang/test_codes.py` keeps the source
    # to it), so the page is checked against it and not against a scan of the source.
    listed = set(re.findall(r"`(lang\.[a-z0-9_]+)`", (_GUIDES / "07-errors.md").read_text("utf-8")))
    assert set(CODES) - listed == set()
    assert listed - set(CODES) == set()


# A snippet that is not a whole program: the lines of a pipeline, or of one masked table.
_WRAP = {
    "decoy-pipeline": "decoy 1\npipeline {{\n  seed 1\n{body}\n}}\n",
    "decoy-mask": (
        'decoy 1\npipeline {{\n  seed 1\n  mask t from csv("a.csv", header: true) to csv("b.csv") {{\n{body}\n  }}\n}}\n'
    ),
}
_SNIPPET = re.compile(r"```(decoy-pipeline|decoy-mask)\n(.*?)```", re.DOTALL)
_SNIPPETS = [
    (path.name, index, _WRAP[kind].format(body=body))
    for path in sorted(_GUIDES.glob("*.md"))
    for index, (kind, body) in enumerate(_SNIPPET.findall(path.read_text(encoding="utf-8")))
]


def test_the_guides_hold_snippets() -> None:
    assert len(_SNIPPETS) >= 6


@pytest.mark.parametrize(("page", "index", "program"), _SNIPPETS, ids=lambda item: str(item)[:24])
def test_a_snippet_in_a_guide_is_valid_once_wrapped(page: str, index: int, program: str) -> None:
    # The review mark is shown on purpose in one snippet; it is the only problem allowed.
    try:
        compile_text(program)
    except LangError as error:
        assert {problem.code for problem in error.diagnostics} == {"lang.unreviewed"}


@pytest.mark.parametrize(
    ("page", "orders_header"),
    [
        ("05-checks-and-subsets.md", ["customer_id", "total"]),
        ("agent-card.md", ["customer_id", "total", "status", "closed_at"]),
    ],
)
def test_the_subset_programs_in_the_guides_run_end_to_end(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    mask_secret: str,
    page: str,
    orders_header: list[str],
) -> None:
    """AT-C6 (G5). The corrected program runs through the gate, subset selection and output.
    Red on the old docs: the engine refuses `downward` without `allow dangling`."""
    from typer.testing import CliRunner

    from decoy.__main__ import app

    program = next(p for name, _i, p in _PROGRAMS if name == page and "subset {" in p)
    monkeypatch.chdir(tmp_path)
    (tmp_path / "out").mkdir()
    pl.DataFrame(
        {
            "customer_id": [f"C{i:04d}" for i in range(1, 101)],
            "email": [f"user{i}@example.com" for i in range(1, 101)],
        }
    ).write_parquet(tmp_path / "customers.parquet")
    columns: dict[str, list[object]] = {
        "customer_id": [f"C{(i % 100) + 1:04d}" for i in range(200)],
        "total": [2000] * 200,
        "status": ["open"] * 200,
        "closed_at": [None if i % 2 else "2026-01-01" for i in range(200)],
    }
    # Ids are text because `hash` writes text. Sources are Parquet: a `where total > 1000` seed
    # and the key link compare typed columns, and a CSV column reads as text, which the engine
    # refuses for those.
    orders = pl.DataFrame({k: columns[k] for k in orders_header})
    orders = orders.with_columns(
        pl.col(c).cast(pl.String) for c in orders.columns if c == "closed_at"
    )
    orders.write_parquet(tmp_path / "orders.parquet")
    for name in ("customers", "orders"):
        program = program.replace(f'csv("{name}.csv", header: true)', f'parquet("{name}.parquet")')
    (tmp_path / "program.decoy").write_text(program, encoding="utf-8")
    result = CliRunner().invoke(app, ["run", "program.decoy", "--mask-secret", mask_secret])
    assert result.exit_code == 0, result.output
    # A relative target lands in a run folder under `out/`.
    assert list((tmp_path / "out").glob("**/customers.csv"))
    assert list((tmp_path / "out").glob("**/orders.csv"))
