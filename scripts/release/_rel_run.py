"""`check-run`: do these artifacts come from the tag run that was approved (build host only).

It runs in a checkout of the tagged commit, on artifacts already on disk. The API answer for the
run id must name this repository, the release workflow, a successful tag push of the version, the
checked-out commit and the creation time the run signed from. A second attempt of a run keeps all
of those and can produce another valid set, so the `SHA256SUMS` digest the approver copied from
`candidate.json` binds the bytes. Nothing is left in ``out`` unless every check passed.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import os
import re
import tempfile
from collections.abc import Callable
from pathlib import Path
from typing import Any

import _rel_chain
import _rel_inputs
import _rel_signset
from packaging_tools import candidate, release_evidence, release_inventory
from packaging_tools.verified_install import StepFailed

from decoy.distribution import release_identity
from decoy.distribution import version_document as vd

_WORKFLOW = ".github/workflows/release.yml"
_RUN_ID = re.compile(r"[1-9][0-9]*")


def is_run_id(text: str) -> bool:
    """The one grammar of a workflow run id: a positive decimal number and nothing else."""
    return _RUN_ID.fullmatch(text) is not None


def site_branch(mode: str) -> str:
    """The decoy-web branch of this run and attempt. The attempt is in the name, so a branch that
    a lost runner left behind cannot block the next one. `_rel_web` checks the form."""
    run, attempt = (os.environ.get(f"GITHUB_RUN_{name}", "") for name in ("ID", "ATTEMPT"))
    return f"release/cli-{mode}-{run}-{attempt}"


def _require_run(
    answer: object, run_id: int, version: str, head: str, created: dt.datetime
) -> None:
    """Exact equality for every fact, and the run id as an integer."""
    wanted = {
        "path": _WORKFLOW,
        "event": "push",
        "head_branch": f"v{version}",
        "head_sha": head,
        "conclusion": "success",
        "created_at": created.strftime(vd.TIME_FORMAT),
    }
    found = answer if isinstance(answer, dict) else {}
    repositories = [found.get(name) for name in ("repository", "head_repository")]
    if (
        type(found.get("id")) is not int
        or found["id"] != run_id
        or any(found.get(name) != value for name, value in wanted.items())
        or any(
            not isinstance(repo, dict) or repo.get("full_name") != release_identity.CLI_REPO
            for repo in repositories
        )
    ):
        raise StepFailed("run_identity_mismatch")


def check_run(
    run_id: int,
    version: str,
    sums_sha256: str,
    *,
    artifacts: Path,
    out: Path,
    get_json: Callable[[str], Any],
) -> str:
    """Write `out/evidence` and `out/verified` (the inventory and the sealed `version.json`) and
    return the inventory digest. ``artifacts`` holds one folder per artifact of the run."""
    if type(run_id) is not int or run_id < 1:
        raise StepFailed("run_identity_mismatch")
    tag = f"v{version}"
    _rel_chain.version_from_tag(tag)  # the grammar, before the name reaches git or a path
    if os.path.lexists(out):
        raise release_evidence.refused()
    tagged = _rel_chain.tagged_commit(tag)
    head = _rel_inputs.git_text(["rev-parse", "--verify", "HEAD"])
    inputs = release_evidence.load_sign_inputs(Path(artifacts) / "evidence-channel")
    if tagged != head or (inputs.run_id, inputs.version) != (run_id, version):
        raise StepFailed("run_identity_mismatch")
    answer = get_json(f"/repos/{release_identity.CLI_REPO}/actions/runs/{run_id}")
    _require_run(answer, run_id, version, head, inputs.created_at)
    release_set = Path(artifacts) / "release-set"
    with tempfile.TemporaryDirectory(prefix="decoy-run-") as tmp:
        staged = Path(tmp)
        release_evidence.write_evidence(
            staged / "evidence",
            sign_inputs=inputs,
            build={t: Path(artifacts) / f"evidence-{t}" for t in candidate.release_targets()},
            candidate=release_set / candidate.CANDIDATE_NAME,
            identity=_rel_signset.resolve_identity(),
        )
        evidence = release_evidence.load_evidence(staged / "evidence")
        candidate.verify_release_set(release_set, expected=evidence.expectations())
        verified = staged / "verified"
        verified.mkdir()
        digest = release_inventory.write_inventory(release_set, verified / "inventory.json")
        inventory = release_inventory.load_inventory(verified / "inventory.json", sha256=digest)
        if inventory.files[candidate.SUMS_NAME] != sums_sha256:
            raise StepFailed("run_identity_mismatch")
        # The copies kept are the ones the inventory names, whatever changed on disk since.
        sealed = (release_set / candidate.VERSION_DOCUMENT).read_bytes()
        release_inventory.check_sealed(inventory, version, sealed)
        record = hashlib.sha256(evidence.candidate).hexdigest()
        if record != inventory.files[candidate.CANDIDATE_NAME]:
            raise release_inventory.mismatch()
        (verified / candidate.VERSION_DOCUMENT).write_bytes(sealed)
        release_evidence.write_tree(Path(out), release_evidence.read_tree(staged))
    return digest
