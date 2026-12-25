"""A tagged checkout, signed release sets, workflow artifacts and channel documents for the
run-identity and channel-document tests.

Every key is a throwaway of the `release_pins` fixture. Nothing here opens a connection: the API
and the site are tables, and the release set is the one `_set_fixture` builds.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import json
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path

from packaging_tools import channel_document, release_evidence, release_inventory
from packaging_tools.release_expectations import PriorChannel, document_policy
from tests.unit.release import _set_fixture
from tests.unit.release._rel_loader import load_rel
from tests.unit.release._set_fixture import ENGINE_COMMIT, ENGINE_TAG, SetFixture, make_set
from tests.unit.release.pipeline._channel_fixture import NOW, FakeGet, signature

from decoy.distribution import release_identity, signing
from decoy.distribution import version_document as vd

rel_inputs = load_rel("_rel_inputs")
rel_key = load_rel("_rel_key")
load_rel("_rel_chain")
load_rel("sbom_checks")
load_rel("_rel_signset")
rel_version = load_rel("_rel_version")
rel_run = load_rel("_rel_run")
pipeline = load_rel("release_pipeline")

RUN_ID = 4242
CREATED = NOW - dt.timedelta(hours=1)
FILES = (*release_inventory.UNLISTED, "version.json")


def git(root: Path, *args: str) -> str:
    done = subprocess.run(
        ["git", "-C", str(root), "-c", "user.name=t", "-c", "user.email=t@example.test", *args],
        check=True,
        capture_output=True,
        text=True,
    )
    return done.stdout.strip()


def make_checkout(tmp_path: Path, monkeypatch, *, tags: tuple[str, ...] = ("v1.0.0",)) -> str:
    """A one-commit repository that carries ``tags``, as `_rel_inputs.ROOT`. Returns its HEAD."""
    root = tmp_path / "checkout"
    root.mkdir()
    (root / "pyproject.toml").write_text(
        f'[project]\nname = "decoy-cli"\ndependencies = ["decoy-engine=={ENGINE_TAG[1:]}"]\n'
    )
    (root / "requirements-dev.lock").write_text(
        f"decoy-engine @ git+https://github.com/{release_identity.ENGINE_REPO}@{ENGINE_COMMIT}\n"
    )
    git(root, "init", "-q", "-b", "main")
    git(root, "add", "-A")
    git(root, "commit", "-q", "-m", "release inputs")
    for tag in tags:
        git(root, "tag", tag)
    monkeypatch.setattr(rel_inputs, "ROOT", root)
    head = git(root, "rev-parse", "HEAD")
    # The set fixture writes its candidate with this commit.
    monkeypatch.setattr(_set_fixture, "SHA", head)
    return head


def make_release(
    root: Path,
    pins,
    *,
    version: str = "1.0.0",
    prior: PriorChannel | None = None,
    created: dt.datetime = CREATED,
    key=None,
) -> SetFixture:
    """A signed set of ``version`` at the real artifact base, as a run made at ``created``."""
    root.mkdir(parents=True, exist_ok=True)
    fx = make_set(root, pins, key=key, base=release_identity.ARTIFACT_BASE, version=version)
    policy = document_policy(created, prior or PriorChannel.first_release())
    fx.serial, fx.generated = policy.serial, policy.generated
    fx.yanked, fx.message = policy.yanked, policy.message
    fx.refresh("primaries")
    return fx


def sealed_of(fx: SetFixture) -> bytes:
    return fx.path("version.json").read_bytes()


def inventory_of(fx: SetFixture, out: Path) -> tuple[release_inventory.Inventory, str]:
    digest = release_inventory.write_inventory(fx.dist, out)
    return release_inventory.load_inventory(out, sha256=digest), digest


def live_bytes(
    sealed: bytes,
    *,
    serial: int | None = None,
    age_days: float = 0,
    yanked: tuple[str, ...] = (),
    message: str = "",
    **fields: object,
) -> bytes:
    """A channel document with the release fields of ``sealed``, or the ones given. A published
    document has a higher serial than the sealed one of its release, the default here."""
    source = json.loads(sealed) | fields
    generated = (NOW - dt.timedelta(days=age_days)).strftime(vd.TIME_FORMAT)
    return vd.canonical_document_bytes(
        vd.build_document(
            latest=source["latest"],
            min_supported=source["min_supported"],
            artifacts=source["artifacts"],
            serial=source["serial"] + 10 if serial is None else serial,
            yanked=list(yanked),
            message=message,
            generated=generated,
        )
    )


def live_of(data: bytes, key, *, signer_pem: str | None = None) -> channel_document.Live:
    sig = signature(data, key)
    prior = channel_document.authenticate_prior(data, sig, previous_pem=signer_pem)
    return channel_document.Live(data, sig, signer_pem, prior)


def public_table(*sets: SetFixture, live: bytes | None = None, live_key=None) -> FakeGet:
    """The public releases of ``sets`` and, when given, the live document on the site."""
    table: dict[str, object] = {}
    for fx in sets:
        for name in FILES:
            table[release_identity.artifact_url(fx.version, name)] = fx.path(name).read_bytes()
    if live is not None:
        table[vd.DEFAULT_URL] = live
        table[vd.DEFAULT_URL + ".sig"] = signature(live, live_key)
    return FakeGet(table)


@dataclass
class TagRun:
    fx: SetFixture
    artifacts: Path
    head: str
    answer: dict

    def get_json(self, path: str) -> object:
        assert path == f"/repos/{release_identity.CLI_REPO}/actions/runs/{RUN_ID}", path
        return self.answer


def write_artifacts(
    fx: SetFixture, artifacts: Path, *, run_id: int = RUN_ID, live=None, created=CREATED
) -> None:
    """The artifacts of the tag run that built ``fx``, one folder per artifact name."""
    shutil.copytree(fx.dist, artifacts / "release-set")
    for target in fx.targets:
        folder = artifacts / f"evidence-{target}"
        folder.mkdir()
        (folder / "manifest.json").write_bytes(fx.manifests[target])
        (folder / "sbom.cdx.json").write_bytes(fx.sbom_bytes[target])
    release_evidence.write_sign_inputs(
        artifacts / "evidence-channel",
        run_id=run_id,
        version=fx.version,
        created_at=created,
        live=live,
    )


def run_answer(head: str, *, version: str = "1.0.0", created: dt.datetime = CREATED) -> dict:
    return {
        "id": RUN_ID,
        "repository": {"full_name": release_identity.CLI_REPO},
        "head_repository": {"full_name": release_identity.CLI_REPO},
        "path": ".github/workflows/release.yml",
        "event": "push",
        "head_branch": f"v{version}",
        "head_sha": head,
        "conclusion": "success",
        "created_at": created.strftime(vd.TIME_FORMAT),
    }


def raw_doc_inputs(
    out: Path,
    *,
    mode: str,
    version: str,
    signer: str,
    live: channel_document.Live | None,
    sealed: bytes,
    inventory: release_inventory.Inventory,
    current: bytes | None = None,
) -> tuple[str, str]:
    """The doc-inputs folder written directly, past the writer's own refusals, so a test can hand
    `sign-doc` something it must refuse by itself. Returns the inventory and folder digests."""
    head = {"schema": "decoy-release-doc-inputs/v1", "mode": mode, "version": version}
    files = release_evidence.prior_files(live)
    files["doc-inputs.json"] = signing.canonical_bytes(head | {"signer": signer})
    files["version.json"] = sealed
    files["inventory.json"] = inventory.to_bytes()
    if current is not None:
        files["current.json"] = current
    release_evidence.write_tree(out, files)
    return hashlib.sha256(files["inventory.json"]).hexdigest(), folder_digest(out)


def folder_digest(folder: Path) -> str:
    """The digest of a doc-inputs folder as it is now: SHA-256 of the canonical JSON that maps
    every file name to its SHA-256. Someone who can rewrite the folder can compute it too."""
    names = {
        p.relative_to(folder).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
        for p in folder.rglob("*")
        if p.is_file()
    }
    return hashlib.sha256(signing.canonical_bytes(names)).hexdigest()


def tree_text(root: Path) -> str:
    return "".join(p.read_bytes().decode("latin-1") for p in sorted(root.rglob("*")) if p.is_file())
