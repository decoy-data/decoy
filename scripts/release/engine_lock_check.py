"""Check that the engine is tested with the library versions the command line ships.

    python scripts/release/engine_lock_check.py --engine-repo ../decoy-engine
    python scripts/release/engine_lock_check.py --engine-lock path/to/uv.lock

Compares the runtime lock of every supported target with the engine's `uv.lock`, by default the
one at the tag of the engine version `pyproject.toml` pins. Run it at every engine pin move and
every dependency move. A package in both must have the same version, unless
`engine_lock_exceptions.toml` names the two versions and why they differ.

A step of the release runbook, not of CI: CI has no engine checkout.

Exit 0: the locks agree. 1: they differ, or an exception no longer applies. 2: a file or the tag
could not be read, or a target has no lock.
"""

from __future__ import annotations

import argparse
import re
import subprocess
import sys
import tomllib
from collections.abc import Mapping, Sequence
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(Path(__file__).resolve().parent))

import _rel_inputs  # noqa: E402  (the release's own lock and tag readers)

from decoy.distribution.targets import SUPPORTED_TARGETS  # noqa: E402

EXCEPTIONS = Path(__file__).with_name("engine_lock_exceptions.toml")


class Unreadable(Exception):
    """An input of the check is missing or is not what it should be."""


def _canonical(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name).lower()


def shipped(directory: Path) -> dict[str, set[str]]:
    """The versions the runtime locks of the supported targets install, by package."""
    found: dict[str, set[str]] = {}
    for target in SUPPORTED_TARGETS:
        lock = directory / f"runtime-{target}.lock"
        if not lock.is_file():
            raise Unreadable(f"{lock.name} is missing")
        for name, (version, _) in _rel_inputs.parse_lock(lock.read_text(encoding="utf-8")).items():
            found.setdefault(name, set()).add(str(version))
    if not found:
        raise Unreadable("the runtime locks pin nothing")
    return found


def tested(engine_lock: str) -> dict[str, set[str]]:
    """The versions the engine's `uv.lock` holds, by package."""
    found: dict[str, set[str]] = {}
    for package in tomllib.loads(engine_lock).get("package", ()):
        if "version" in package:
            found.setdefault(_canonical(package["name"]), set()).add(package["version"])
    if not found:
        raise Unreadable("the engine's lock holds no package")
    return found


def problems(
    cli: Mapping[str, set[str]],
    engine: Mapping[str, set[str]],
    exceptions: Sequence[Mapping[str, str]],
) -> list[str]:
    """One line for each difference that no exception covers, and for each unused exception."""
    allowed = {_canonical(e["name"]): ({e["cli"]}, {e["engine"]}) for e in exceptions}
    lines = []
    for name in sorted(cli.keys() & engine.keys()):
        ours, theirs = cli[name], engine[name]
        if ours == theirs or allowed.get(name) == (ours, theirs):
            continue
        fix = f"uv lock --upgrade-package {name}=={max(ours)}"
        lines.append(f"{name}: engine {_shown(theirs)}, command line {_shown(ours)} ({fix})")
    for name, versions in sorted(allowed.items()):
        if (cli.get(name), engine.get(name)) != versions:
            lines.append(f"{name}: its exception no longer matches the two locks; remove it")
    return lines


def _shown(versions: set[str]) -> str:
    return "/".join(sorted(versions))


def _at_tag(repo: Path, ref: str) -> str:
    done = subprocess.run(
        ["git", "-C", str(repo), "show", f"{ref}:uv.lock"],
        capture_output=True,
        text=True,
        check=False,
    )
    if done.returncode != 0:
        raise Unreadable(f"no uv.lock at {ref} in the engine repository; fetch its tags")
    return done.stdout


def main(argv: Sequence[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=(__doc__ or "").split("\n")[0])
    source = ap.add_mutually_exclusive_group(required=True)
    source.add_argument("--engine-repo", type=Path, help="a clone of the engine with its tags")
    source.add_argument("--engine-lock", type=Path, help="an engine uv.lock file")
    ap.add_argument("--ref", help="the engine ref to read (default: the pinned version's tag)")
    ap.add_argument("--locks", type=Path, default=ROOT / "packaging_tools" / "locks")
    ap.add_argument("--exceptions", type=Path, default=EXCEPTIONS)
    args = ap.parse_args(argv)
    try:
        if args.engine_lock:
            text = args.engine_lock.read_text(encoding="utf-8")
        else:
            text = _at_tag(
                args.engine_repo, args.ref or _rel_inputs.engine_tag(ROOT / "pyproject.toml")
            )
        cli = shipped(args.locks)
        listed = tomllib.loads(args.exceptions.read_text(encoding="utf-8")).get("exception", [])
        found = problems(cli, tested(text), listed)
    except (Unreadable, OSError, ValueError, _rel_inputs.StepFailed) as error:
        print(f"engine lock check: {error}", file=sys.stderr)
        return 2
    for line in found:
        print(line)
    print(f"engine lock check: {len(found)} difference(s)" if found else "engine lock check: ok")
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main())
