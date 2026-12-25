"""Fail when a registered sentry baseline grows, is re-homed, or carries a weak reason.

Usage: ratchet_check.py [--root DIR] [--base REF] [--slice NAME]
  --base   default: merge-base of origin/main and HEAD
  --slice  a newly registered baseline's created_in must equal NAME
The logic lives in tests/sentry/_ratchet.py so the unit tests and this gate step share it.
A key may not be added, except a key the registry lists under that baseline's `approved_growth`
(an exact key plus a dated `decided YYYY-MM-DD ...` decision; stale or malformed rows fail).
The checker in the checkout is part of the change under review, so a head that weakens it would
excuse its own growth. After the head run, the checker as it was at the base commit runs against
the same checkout and base; its failure fails this command too. A base without the checker
(the first slice that adds it) has nothing to run.
Exit 0 clean, 1 on a finding, 2 when there is no merge base.
"""

from __future__ import annotations

import argparse
import importlib.util
import io
import os
import subprocess
import sys
import tarfile
import tempfile
from pathlib import Path

# Set for the base copy run so it does not start another one; a base that predates it ignores it.
AS_BASE_ENV = "DECOY_RATCHET_AS_BASE"
SELF = "scripts/dev/ratchet_check.py"
# The files a checker run reads from its own tree; the baselines and registry come from --root.
CHECKER_PATHS = (
    SELF,
    "tests/sentry/_ratchet.py",
    "tests/sentry/layout",
    "tests/sentry/ratchet",
    "src/decoy/distribution/release_identity.py",  # loaded by path for the decision check
)


def _load():
    # Loaded by path: tests/sentry is not a package, and the checked tree may be a scratch repo.
    path = Path(__file__).resolve().parents[2] / "tests" / "sentry" / "_ratchet.py"
    spec = importlib.util.spec_from_file_location("_ratchet", path)
    if spec is None or spec.loader is None:
        raise ImportError(path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules["_ratchet"] = mod
    spec.loader.exec_module(mod)
    return mod


def _base_run(root: Path, base: str) -> int:
    """Run the base commit's checker on ``root`` against ``base``; 0 when the base has none."""
    probe = subprocess.run(
        ["git", "-C", str(root), "cat-file", "-e", f"{base}:{SELF}"], capture_output=True
    )
    if probe.returncode != 0:
        print("ratchet: the base commit has no checker; base run skipped", file=sys.stderr)
        return 0
    listing = subprocess.run(
        ["git", "-C", str(root), "ls-tree", "--name-only", base, "--", *CHECKER_PATHS],
        capture_output=True,
        text=True,
    )
    present = listing.stdout.splitlines()  # a path the base never had is simply not extracted
    arc = subprocess.run(
        ["git", "-C", str(root), "archive", "--format=tar", base, "--", *present],
        capture_output=True,
    )
    if arc.returncode != 0:
        print("ratchet: FAIL cannot read the base commit's checker", file=sys.stderr)
        return 1
    with tempfile.TemporaryDirectory() as tmp:
        dest = Path(tmp).resolve()
        with tarfile.open(fileobj=io.BytesIO(arc.stdout)) as tar:
            for member in tar.getmembers():
                target = (dest / member.name).resolve()
                if member.isfile() and target.is_relative_to(dest):
                    target.parent.mkdir(parents=True, exist_ok=True)
                    target.write_bytes(tar.extractfile(member).read())  # type: ignore[union-attr]
        res = subprocess.run(
            [sys.executable, str(dest / SELF), "--root", str(root), "--base", base],
            env={**os.environ, AS_BASE_ENV: "1"},
            stdout=subprocess.DEVNULL,  # the head run already printed the report lines
        )
    if res.returncode != 0:
        print("ratchet: FAIL the base commit's checker rejects this head", file=sys.stderr)
    return res.returncode


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--root", type=Path, default=Path(__file__).resolve().parents[2])
    ap.add_argument("--base")
    ap.add_argument("--slice", dest="slice_name")
    args = ap.parse_args(argv)
    base = args.base
    if not base:
        res = subprocess.run(
            ["git", "-C", str(args.root), "merge-base", "origin/main", "HEAD"],
            capture_output=True,
            text=True,
        )
        if res.returncode != 0:
            print("ratchet: no merge base; run: git fetch origin main", file=sys.stderr)
            return 2
        base = res.stdout.strip()
    findings, report = _load().check(args.root, base, args.slice_name)
    for line in report:
        print(f"ratchet: {line}")
    for line in findings:
        print(f"ratchet: FAIL {line}", file=sys.stderr)
    if findings:
        return 1
    if os.environ.get(AS_BASE_ENV):
        return 0
    return 1 if _base_run(args.root, base) else 0


if __name__ == "__main__":
    sys.exit(main())
