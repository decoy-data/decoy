"""Pin the public exit-code contract (OSS.1 / OSS-CODE-4 / G7).

Two cells:

  1. ``test_named_constants_have_pinned_integer_values`` -- the integer
     values are the public API. Scripts and CI pipelines depend on them.
     Names may evolve; integers may not.
  2. ``test_no_remaining_literal_typer_exits_in_cli_source`` -- drift
     guard. After OSS.1 the CLI source carries zero ``typer.Exit(code=N)``
     digit literals; every exit goes through one of the four named
     constants. A future contributor who adds ``typer.Exit(code=5)``
     trips this test.

Reference: README "Exit codes" section, ``decoy explain exit-codes``.
"""

from __future__ import annotations

import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

from decoy.cli import exit_codes


def test_named_constants_have_pinned_integer_values() -> None:
    """Pin the integer-value contract: 0/1/2/3/4/5 are stable across releases.
    OSS.4b (2026-06-02) added EXIT_FINDINGS=4 for `decoy report integrity`.
    The OOM checker v1 (2026-07-24) added EXIT_CAPACITY=5. S2 (2026-10-23)
    promoted code 2 to the public EXIT_WARNINGS -- it was already returned by
    validate/preflight under --fail-on-warning, so S1's "reserved/unused" doc
    was wrong; see exit_codes module docstring."""
    assert exit_codes.EXIT_OK == 0
    assert exit_codes.EXIT_INPUT == 1
    assert exit_codes.EXIT_USAGE == 2
    assert exit_codes.EXIT_RUNTIME == 3
    assert exit_codes.EXIT_FINDINGS == 4
    assert exit_codes.EXIT_CAPACITY == 5
    assert exit_codes.EXIT_PARTIAL == 6
    assert exit_codes.EXIT_WARNINGS == 7
    assert exit_codes._EXIT_CRASH == 3
    assert exit_codes._EXIT_INTERRUPTED == 130
    # __all__ covers exactly the public names; any rename of an
    # existing constant or addition of a new public symbol must update
    # __all__ deliberately rather than slip through.
    assert set(exit_codes.__all__) == {
        "EXIT_OK",
        "EXIT_INPUT",
        "EXIT_USAGE",
        "EXIT_WARNINGS",
        "EXIT_RUNTIME",
        "EXIT_FINDINGS",
        "EXIT_CAPACITY",
        "EXIT_PARTIAL",
        "RUN_EXIT_MAP",
        "PRECEDENCE",
    }


def test_no_remaining_literal_typer_exits_in_cli_source() -> None:
    """Drift guard: every ``raise typer.Exit(code=...)`` site in the CLI
    must reference a named constant, not a digit literal. Catches the
    case where a future contributor adds ``typer.Exit(code=5)`` and
    silently extends the public contract.

    Scope: ``src/decoy/cli/`` plus the closely-coupled ``src/decoy/ui/``.
    The exit_codes module itself is excluded (its docstring intentionally
    cites the legacy pattern as an example of what is being centralized)."""
    cli_root = Path(__file__).resolve().parent.parent.parent / "src" / "decoy"
    pattern = re.compile(r"typer\.Exit\(code=\d|sys\.exit\(\d")
    offenders: list[tuple[Path, int, str]] = []
    skip_names = {"exit_codes.py"}
    for path in cli_root.rglob("*.py"):
        if path.name in skip_names:
            continue
        for lineno, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            if pattern.search(line):
                offenders.append((path, lineno, line.strip()))
    assert not offenders, (
        "Found digit-literal exit codes that bypass exit_codes.py. "
        "Replace with the appropriate EXIT_* constant:\n  "
        + "\n  ".join(f"{p.name}:{ln}: {src}" for p, ln, src in offenders)
    )


def test_precedence_is_one_fixed_order() -> None:
    """AT-XA1c: capacity, runtime, usage, input, partial, findings, warnings, ok."""
    assert exit_codes.PRECEDENCE == (5, 3, 2, 1, 6, 4, 7, 0)
    assert sorted(exit_codes.PRECEDENCE) == list(range(8))


def test_a_parameter_refusal_maps_to_usage() -> None:
    """AT-XA1b: the `decoy run` parameter failure is the usage code, not the warnings code."""
    assert exit_codes.RUN_EXIT_MAP[("failed", "parameter")] == exit_codes.EXIT_USAGE == 2


# DECOY_DEBUG keeps the traceback, and the process boundary still exits with the crash code
# (QA EXIT-06). Run through both ways to start the CLI.
_CRASH_SHIM = (
    "import decoy.cli.schema as m\n"
    "def boom(*a, **k):\n"
    "    raise RuntimeError('zz_marker_boom')\n"
    "m.emit_json_document = boom\n"
)
_ENTRY_POINTS = {
    "console_script": ["-c", "import sys; from decoy.__main__ import app; sys.exit(app())"],
    "python_m": ["-m", "decoy"],
}


@pytest.mark.parametrize("entry", sorted(_ENTRY_POINTS))
def test_debug_crash_keeps_the_traceback_and_exits_with_the_crash_code(
    entry: str, tmp_path: Path
) -> None:
    (tmp_path / "sitecustomize.py").write_text(_CRASH_SHIM, encoding="utf-8")
    env = {
        **os.environ,
        "PYTHONPATH": os.pathsep.join([str(tmp_path), os.environ.get("PYTHONPATH", "")]),
        "DECOY_DEBUG": "1",
    }
    done = subprocess.run(
        [sys.executable, *_ENTRY_POINTS[entry], "--no-update-check", "schema"],
        capture_output=True,
        text=True,
        env=env,
        check=False,
    )
    assert done.returncode == exit_codes._EXIT_CRASH == 3
    assert "Traceback (most recent call last)" in done.stderr
    assert "zz_marker_boom" in done.stderr
