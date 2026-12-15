"""Write the run boundary records out of a recording log.

Usage: record_run_boundary.py LOG [--root DIR]
The log is the output of the corpus tests run with RECORD_RUN_BOUNDARY=1 and -s (see
tests/e2e/run_boundary/test_run_boundary.py). Each `RECORD <name>` ... `END RECORD` block becomes
tests/e2e/run_boundary/records/<name>.json. Exit 2 when the log holds no block.
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

_BLOCK = re.compile(r"^RECORD ([a-z0-9_]+)\n(.*?)^END RECORD$", re.MULTILINE | re.DOTALL)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("log", type=Path)
    ap.add_argument("--root", type=Path, default=Path(__file__).resolve().parents[2])
    args = ap.parse_args(argv)
    blocks = _BLOCK.findall(args.log.read_text(encoding="utf-8"))
    if not blocks:
        print("record_run_boundary: no RECORD block in the log")
        return 2
    folder = args.root / "tests" / "e2e" / "run_boundary" / "records"
    folder.mkdir(parents=True, exist_ok=True)
    for name, body in blocks:
        (folder / f"{name}.json").write_text(body, encoding="utf-8")
    print(f"record_run_boundary: wrote {len(blocks)} records")
    return 0


if __name__ == "__main__":
    sys.exit(main())
