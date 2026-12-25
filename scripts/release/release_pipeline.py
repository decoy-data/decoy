"""The release command line (build host only): `release_pipeline.py <command> [options]`.

A command is one file in `rel_commands/` with `add_arguments(parser)` and `run(args) -> int`. Its
name is the file stem with `-` for `_`, and only the chosen module is imported. Exit 0 is done,
1 is refused and 2 is a usage error.

`main` is the one error boundary. A refusal prints its registered code. Any other failure prints
`release_tool_failed` and the exception type, never its text, which can hold a path or a value.
"""

from __future__ import annotations

import argparse
import importlib
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import NoReturn

_HERE = Path(__file__).resolve().parent
# The command modules and their `_rel_*` siblings are imported by name, `packaging_tools` from the root.
for _entry in (str(_HERE), str(_HERE.parents[1])):
    if _entry not in sys.path:
        sys.path.insert(0, _entry)

from packaging_tools.release_codes import ReleaseCode  # noqa: E402
from packaging_tools.verified_install import StepFailed  # noqa: E402

COMMANDS_DIR = _HERE / "rel_commands"
_PROG = "release_pipeline"
_CODES = frozenset(member.value for member in ReleaseCode)


class _Parser(argparse.ArgumentParser):
    def error(self, message: str) -> NoReturn:
        """The usage line only: argparse's message quotes the arguments as typed."""
        self.print_usage(sys.stderr)
        raise SystemExit(2)


def _commands() -> dict[str, str]:
    stems = sorted(p.stem for p in COMMANDS_DIR.glob("*.py") if not p.stem.startswith("_"))
    return {stem.replace("_", "-"): stem for stem in stems}


def _refusal(error: BaseException) -> str:
    """The line for a failure: the code when it is a registered refusal, else the type alone."""
    if isinstance(error, (StepFailed, ValueError)) and str(error) in _CODES:
        return str(error)
    return f"{ReleaseCode.release_tool_failed.value} ({type(error).__name__})"


def main(argv: list[str] | None = None) -> int:
    args: Sequence[str] = sys.argv[1:] if argv is None else argv
    commands = _commands()
    name = args[0] if args else ""
    if name not in commands:
        sys.stderr.write(f"usage: {_PROG} <command> [options]; commands: {', '.join(commands)}\n")
        return 2
    try:
        module = importlib.import_module(f"rel_commands.{commands[name]}")
        parser = _Parser(prog=f"{_PROG} {name}")
        module.add_arguments(parser)
        try:
            options = parser.parse_args(list(args[1:]))
        except SystemExit as stop:  # --help exits 0, a bad option 2
            return 0 if stop.code == 0 else 2
        return int(module.run(options))
    except (Exception, SystemExit) as error:
        sys.stderr.write(f"{_PROG}: {_refusal(error)}\n")
        return 1


if __name__ == "__main__":
    sys.exit(main())
