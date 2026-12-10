"""Fail when a slice changes the run boundary corpus outside its budget.

Usage: check_run_boundary.py --slice ID [--root DIR] [--base REF]
  --slice  the slice id: a table in tests/e2e/run_boundary/budgets.toml
  --base   default: merge-base of origin/main and HEAD

The records are the JSON files in tests/e2e/run_boundary/records/. The comparison and its rules
live in tests/e2e/run_boundary/_diff.py, which the e2e tests import too. The budget is read from
the base when the base has one, so a slice cannot widen its own budget; a change that touches
src/ and also edits the budget file fails.
Exit 0 clean, 1 on a finding, 2 when the base, the budget table or a record cannot be read.
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import subprocess
import sys
from pathlib import Path
from types import ModuleType


def _load_diff(root: Path) -> ModuleType:
    # Loaded by path: tests/e2e/run_boundary is a test package and the checked tree may be a scratch repo.
    path = root / "tests" / "e2e" / "run_boundary" / "_diff.py"
    spec = importlib.util.spec_from_file_location("_run_boundary_diff", path)
    if spec is None or spec.loader is None:
        raise ImportError(path.name)
    mod = importlib.util.module_from_spec(spec)
    sys.modules["_run_boundary_diff"] = mod
    spec.loader.exec_module(mod)
    return mod


def _git(root: Path, *args: str) -> str:
    done = subprocess.run(
        ["git", "-C", str(root), *args], capture_output=True, text=True, check=False
    )
    if done.returncode != 0:
        raise RuntimeError(f"git {args[0]} failed")
    return done.stdout


def _base_records(root: Path, base: str, record_dir: str) -> dict[str, dict]:
    listing = _git(root, "ls-tree", "-r", "--name-only", base, "--", record_dir).split()
    return {
        Path(name).stem: json.loads(_git(root, "show", f"{base}:{name}"))
        for name in listing
        if name.endswith(".json")
    }


def _head_records(root: Path, record_dir: str) -> dict[str, dict]:
    folder = root / record_dir
    return {
        p.stem: json.loads(p.read_text(encoding="utf-8")) for p in sorted(folder.glob("*.json"))
    }


def _base_budget_text(root: Path, base: str, budget_file: str) -> str | None:
    try:
        return _git(root, "show", f"{base}:{budget_file}")
    except RuntimeError:
        return None


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--root", type=Path, default=Path(__file__).resolve().parents[2])
    ap.add_argument("--base")
    ap.add_argument("--slice", dest="slice_id", required=True)
    args = ap.parse_args(argv)
    root: Path = args.root
    diff = _load_diff(root)
    try:
        base = args.base or _git(root, "merge-base", "origin/main", "HEAD").strip()
        changed = _git(root, "diff", "--no-renames", "--name-only", "-z", base).split("\0")
        base_text = _base_budget_text(root, base, diff.BUDGET_FILE)
        text = base_text or (root / diff.BUDGET_FILE).read_text(encoding="utf-8")
        budgets = diff.load_budgets(text)
        if args.slice_id not in budgets:
            print(f"check_run_boundary: no budget table for slice {args.slice_id}")
            return 2
        verdict = diff.compare(
            _base_records(root, base, diff.RECORD_DIR),
            _head_records(root, diff.RECORD_DIR),
            budgets[args.slice_id],
            src_touched=any(name.startswith("src/") for name in changed),
            budget_edited=diff.BUDGET_FILE in changed,
        )
    except (RuntimeError, OSError, ValueError) as exc:
        print(f"check_run_boundary: cannot compare ({type(exc).__name__})")
        return 2
    for line in verdict.diffs:
        print(f"differs: {line}")
    for line in verdict.problems:
        print(f"FAIL: {line}")
    if verdict.ok:
        print(f"check_run_boundary: ok for {args.slice_id} ({len(verdict.diffs)} differing leaves)")
    return 0 if verdict.ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
