"""Every complete program in the language guides compiles."""

from __future__ import annotations

import re
from pathlib import Path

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


# A subset example that is allowed to skip the gate's config layer, with the reason. Empty: every
# guide program and snippet that has a `subset {` block must pass it.
_SUBSET_GATE_EXEMPT: dict[str, str] = {}

_SUBSET_EXAMPLES = [
    (f"{page}#{index}", text)
    for page, index, text in [*_PROGRAMS, *_SNIPPETS]
    if "subset {" in text
]


def test_the_guides_hold_subset_examples() -> None:
    assert len(_SUBSET_EXAMPLES) >= 3


@pytest.mark.parametrize(("name", "text"), _SUBSET_EXAMPLES, ids=[n for n, _ in _SUBSET_EXAMPLES])
def test_a_subset_example_in_a_guide_passes_the_gate_config_layer(name: str, text: str) -> None:
    """Every published subset block passes `split_subset_config`, the check the gate's config
    layer runs, so an unknown edge or an unacknowledged downward edge is caught in the docs."""
    from decoy_engine import parse_pipeline_config
    from decoy_engine.subset import split_subset_config

    if name in _SUBSET_GATE_EXEMPT:
        pytest.skip(_SUBSET_GATE_EXEMPT[name])
    try:
        config = compile_text(text).config
    except LangError as error:  # the one snippet that shows a review mark on purpose
        assert {problem.code for problem in error.diagnostics} == {"lang.unreviewed"}
        pytest.skip("review mark shown on purpose")
    split_subset_config(parse_pipeline_config(config).model_dump())


def _csv(path: Path, header: list[str], rows: list[list[object]]) -> None:
    lines = [",".join(header)] + [",".join(str(v) for v in row) for row in rows]
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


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
    # The program runs as published: CSV sources, no rewrite.
    _csv(
        tmp_path / "customers.csv",
        ["customer_id", "email"],
        [[f"C{i:04d}", f"user{i}@example.com"] for i in range(1, 101)],
    )
    columns = {
        "customer_id": lambda i: f"C{(i % 100) + 1:04d}",
        "total": lambda i: 2000,
        "status": lambda i: "open",
        "closed_at": lambda i: "",
    }
    _csv(
        tmp_path / "orders.csv",
        orders_header,
        [[columns[k](i) for k in orders_header] for i in range(200)],
    )
    (tmp_path / "program.decoy").write_text(program, encoding="utf-8")
    result = CliRunner().invoke(app, ["run", "program.decoy", "--mask-secret", mask_secret])
    assert result.exit_code == 0, result.output
    # A relative target lands in a run folder under `out/`.
    assert list((tmp_path / "out").glob("**/customers.csv"))
    assert list((tmp_path / "out").glob("**/orders.csv"))
