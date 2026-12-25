"""`sign-inputs`: record what the sign step signs from.

It makes every network read of the sign job, before the step that holds the key: the run's
creation time and the live channel document. `--out` must not exist. It reads `GITHUB_REF_NAME`,
`GITHUB_RUN_ID` and `GH_TOKEN` (read scopes).
"""

from __future__ import annotations

import argparse
import datetime as dt
import os
import re
from pathlib import Path
from typing import Any

import _rel_chain
import _rel_inputs
from packaging_tools import channel_document, release_evidence, release_net
from packaging_tools.verified_install import StepFailed

from decoy.distribution import release_identity
from decoy.distribution import version_document as vd

_RUN_ID = re.compile(r"[1-9][0-9]*")


def add_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--out", required=True, type=Path)


def _created_at(answer: Any) -> dt.datetime:
    try:
        parsed = dt.datetime.strptime(answer["created_at"], vd.TIME_FORMAT)
    except (KeyError, TypeError, ValueError):
        pass  # refused below
    else:
        return parsed.replace(tzinfo=dt.timezone.utc)
    raise StepFailed("release_tool_failed")


def run(args: argparse.Namespace) -> int:
    version = _rel_chain.check_version(os.environ.get("GITHUB_REF_NAME", ""))
    run_id = os.environ.get("GITHUB_RUN_ID", "")
    if not _RUN_ID.fullmatch(run_id):
        raise StepFailed("release_ref_refused")
    answer = release_net.get_json(
        f"/repos/{release_identity.CLI_REPO}/actions/runs/{run_id}",
        token=os.environ.get("GH_TOKEN", ""),
    )
    created_at = _created_at(answer)
    live = channel_document.read_live(release_net.get, previous_pin=_rel_inputs.tag_pin)
    release_evidence.write_sign_inputs(
        args.out, run_id=int(run_id), version=version, created_at=created_at, live=live
    )
    return 0
