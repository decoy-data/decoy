"""No Click `exists=True` under `src/decoy`: a missing file is an input error (exit 1).

Click's own existence check exits 2 (`EXIT_USAGE`, a wrong command line). A file or folder the
command line names that is not there is a well-formed request pointing at the wrong thing, so every
option and argument uses the shared callbacks `decoy.cli.io.existing_file` / `existing_folder`
(or the pipeline-token callback). There are no allowlist entries: no site needs exit 2.
"""

from __future__ import annotations

import ast
from pathlib import Path

SRC = Path(__file__).resolve().parents[3] / "src" / "decoy"


def _offenders(source: str, label: str) -> list[str]:
    """Every call that passes `exists=True`, as `label:line`."""
    found = []
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Call):
            for kw in node.keywords:
                if (
                    kw.arg == "exists"
                    and isinstance(kw.value, ast.Constant)
                    and kw.value.value is True
                ):
                    found.append(f"{label}:{kw.value.lineno}")
    return found


def test_no_option_or_argument_uses_clicks_exists_check() -> None:
    bad = []
    for path in sorted(SRC.rglob("*.py")):
        bad += _offenders(path.read_text("utf-8"), str(path.relative_to(SRC)))
    assert not bad, bad


def test_the_scan_catches_a_stale_example() -> None:
    stale = (
        "def f(p: Path = typer.Argument(..., exists=True, dir_okay=False, readable=True)): ...\n"
        'def g(q: Path = typer.Option(None, "--q", exists=True)): ...\n'
        "def h(r: Path = click.Path(exists=True)): ...\n"
    )
    assert len(_offenders(stale, "x")) == 3
    assert not _offenders("def f(p: Path = typer.Argument(..., callback=existing_file)): ...", "x")
    assert not _offenders("def f(p: Path = typer.Option(None, exists=False)): ...", "x")
