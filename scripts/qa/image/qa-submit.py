#!/usr/bin/python3
"""The tester's submission client: `qa-submit <id> <file>...` or `qa-submit --check-ids <id>...`.

It has no rules of its own. Structure (the id grammar, the file names for the submission type and
the size limits) comes from `submission.py`, and every write goes through `io.publish_private_once`.
Both modules sit next to this script's parent folder in the image, in the same layout as
`scripts/qa` in the repository, so the same file loads in both places. It checks structure only:
the host checks content after the inbox is exported.

Exit codes: 0 accepted, 1 refused, 2 usage. Messages are fixed and never name a file.
"""

from __future__ import annotations

import importlib.util
import os
import sys
from collections.abc import Mapping, Sequence
from pathlib import Path
from types import ModuleType

REFUSED = 1
USAGE = 2
LIB = Path(__file__).resolve().parent.parent


def _load(name: str, private: str) -> ModuleType:
    """Load `<LIB>/<name>.py` under a private name: `io.py` must not shadow the standard library."""
    spec = importlib.util.spec_from_file_location(private, LIB / f"{name}.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[private] = module
    spec.loader.exec_module(module)
    return module


submission = _load("submission", "_qa_submission")
qa_io = _load("io", "_qa_io")


def _refuse(message: str) -> int:
    print(f"qa-submit: {message}", file=sys.stderr)
    return REFUSED


def _check_ids(ids: Sequence[str]) -> int:
    if not ids or any(submission.ID.fullmatch(one) is None for one in ids):
        return _refuse("an id is not an issued-id grammar id")
    return 0


def _read(paths: Sequence[Path]) -> dict[str, bytes]:
    """Read the candidate files, refusing a name given twice or a file that is not regular."""
    blobs: dict[str, bytes] = {}
    for path in paths:
        if path.name in blobs or path.is_symlink() or not path.is_file():
            raise submission.SubmissionError("a file is not a single regular file")
        blobs[path.name] = path.read_bytes()
    return blobs


def main(argv: Sequence[str], environ: Mapping[str, str]) -> int:
    if argv[:1] == ["--check-ids"]:
        return _check_ids(argv[1:])
    if len(argv) < 2:
        print("usage: qa-submit <id> <file>...", file=sys.stderr)
        return USAGE
    ident, paths = argv[0], [Path(one) for one in argv[1:]]
    issued = [one for one in environ.get("QA_FINDING_IDS", "").split(",") if one]
    inbox = Path(environ.get("QA_INBOX", ""))
    if ident not in issued:
        return _refuse("the id was not issued to this tester")
    if not environ.get("QA_INBOX") or not inbox.is_dir() or inbox.is_symlink():
        return _refuse("the inbox is not a folder")
    try:
        blobs = _read(paths)
        submission.check_files(ident, {name: len(data) for name, data in blobs.items()})
        if any((inbox / name).exists() or (inbox / name).is_symlink() for name in blobs):
            return _refuse("a file of this id was already submitted")
        for name, data in blobs.items():
            qa_io.publish_private_once(inbox / name, data)
    except submission.SubmissionError:
        return _refuse("the files do not fit the submission type")
    except (OSError, qa_io.AlreadyPublished):
        return _refuse("the files could not be submitted")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:], dict(os.environ)))
