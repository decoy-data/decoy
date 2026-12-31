"""Write the release candidate record beside a signed bundle set (REL-GATE design note 6).

`SHA256SUMS` lists every primary file (bundle, installer, the version document, the SBOM) and
each of its sidecars in the dist directory, sorted by name, in `sha256sum` format. `candidate.json`
names the release (CLI version and commit, engine tag and commit) and holds the SHA-256 of
`SHA256SUMS`, so a smoke summary and the readiness instance can be tied to exactly these bytes.

    python -m packaging_tools.candidate --dist DIR --cli-version 0.1.0 --cli-sha SHA \\
        --engine-tag v0.28.31 --engine-commit SHA

`read_candidate` is the one strict reader the smoke and `scripts/release/record_smoke.py` use,
and the smoke summary's schema and step names live here so both sides read the same ones.

`verify_release_set` is the one verifier of a signed release set. It is an allowlist: the set is
accepted only when its entries are exactly the names `expected_release_set` derives, and each file
passes the one check its `Kind` has. A file made by code is checked by running that code again.
"""

from __future__ import annotations

import argparse
import enum
import hashlib
import json
import os
import re
import sys
import tempfile
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from packaging.utils import canonicalize_name
from packaging.version import InvalidVersion, Version

from decoy.distribution import installer, release_identity, release_key, signing, verify_extracted
from decoy.distribution import key_rotation as key_rotation_mod
from decoy.distribution import targets as targets_mod
from decoy.distribution import version_document as vd
from decoy.distribution.manifest import MANIFEST_NAME, checksum_line, sha256_file
from packaging_tools.release_expectations import ReleaseExpectations

SCHEMA = "decoy-release-candidate/v1"
SUMS_NAME = "SHA256SUMS"
CANDIDATE_NAME = "candidate.json"
INSTALLERS = ("install.sh", "install.ps1")
VERSION_DOCUMENT = "version.json"
# The one list of sidecar suffixes: a detached signature, an SSHSIG and a digest line.
SIDECARS = (".sig", ".sshsig", ".sha256")
_SIG, _SSHSIG, _SHA256 = SIDECARS
# The smoke summary `smoke_install.py --from-dist` prints and `record_smoke.py` reads (6.4).
SUMMARY_SCHEMA = "decoy-release-smoke/v1"
# `cleanup` is last and set after the run: it passes only when the temp root (and the mask
# secret in it) is gone, so a run that left it can never be recorded as green.
# The steps `verified_install` runs, in order; the smoke then runs the rest of `SMOKE_STEPS`.
INSTALL_STEPS = ("candidate", "version_document", "installer_key", "install")
SMOKE_STEPS = (
    *INSTALL_STEPS,
    "bundle_key",
    "version",
    "doctor",
    "native",
    "template",
    # The bundled extras, then the proof that none of them wrote into the signed slot.
    "models",
    "ner",
    "geo",
    "imports",
    "date_shift",
    "mimesis",
    "dp_fit",
    "slot_verify",
    "cleanup",
)
# The published smoke: the set and the channel document are proved first, then the candidate
# steps run on the downloaded set, then a second home installs online.
PUBLISHED_FIRST_STEPS = ("published_set", "channel_document")
PUBLISHED_STEPS = (
    *PUBLISHED_FIRST_STEPS,
    *SMOKE_STEPS[:-1],
    "online_install",
    SMOKE_STEPS[-1],
)
# Targets the smoke refuses and the log never takes this cycle, with the reason (5.4, Q5).
GATED_TARGETS = {
    "windows-x86_64": "Windows is gated off this cycle (decoy.distribution.targets) and "
    "install.ps1 has no local-bundle input; REL-GATE Q5 decides when it is smoked",
}
FIELDS = ("cli_version", "cli_sha", "engine_tag", "engine_commit", "sha256sums_sha256")
_PATTERNS = {
    "cli_version": re.compile(r"\d+\.\d+\.\d+(?:rc\d+)?(?:[-+][0-9A-Za-z.-]+)?"),
    "cli_sha": re.compile(r"[0-9a-f]{40}"),
    "engine_tag": re.compile(r"v\d+\.\d+\.\d+"),
    "engine_commit": re.compile(r"[0-9a-f]{40}"),
    "sha256sums_sha256": re.compile(r"[0-9a-f]{64}"),
}
# The root project of every SBOM.
CLI_ROOT = "decoy-cli"
SBOM_SPEC_VERSION = "1.6"  # the CycloneDX version `scripts/release/sbom.sh` writes and checks
_SUMS_LINE = re.compile(r"([0-9a-f]{64})  ([A-Za-z0-9][A-Za-z0-9._+-]*)")


def is_release_version(version: str) -> bool:
    """True for ``X.Y.Z`` and ``X.Y.ZrcN`` written in canonical form: the one rule for what may be
    released, shared by the tag (`_rel_chain.version_from_tag`) and the release tools."""
    try:
        parsed = Version(version)
    except (InvalidVersion, TypeError):
        return False
    plain = (
        parsed.epoch == 0 and parsed.post is None and parsed.dev is None and parsed.local is None
    )
    return (
        plain
        and len(parsed.release) == 3
        and (parsed.pre is None or parsed.pre[0] == "rc")
        and str(parsed) == version
    )


def sbom_name(version: str, target: str) -> str:
    return f"decoy-{version}-{target}-sbom.cdx.json"


def release_targets() -> frozenset[str]:
    """The targets a release ships a bundle for: the supported ones the smoke does not gate."""
    return frozenset(targets_mod.SUPPORTED_TARGETS) - frozenset(GATED_TARGETS)


def _primary(name: str) -> bool:
    return (
        name.endswith((".tar.gz", "-sbom.cdx.json"))
        or name in INSTALLERS
        or name == VERSION_DOCUMENT
    )


def listed(name: str) -> bool:
    """What `SHA256SUMS` lists: a primary file, or a primary file plus one sidecar suffix.
    `candidate.json` is not a primary, so its signatures are not listed."""
    for suffix in SIDECARS:
        if name.endswith(suffix) and _primary(name.removesuffix(suffix)):
            return True
    return _primary(name)


def sums_text(dist: Path) -> str:
    names = sorted(p.name for p in dist.iterdir() if p.is_file() and listed(p.name))
    if not any(n.endswith(".tar.gz") for n in names) or VERSION_DOCUMENT not in names:
        raise ValueError("candidate_set_incomplete")
    return b"".join(checksum_line(sha256_file(dist / name), name) for name in names).decode("ascii")


def parse_sums(text: str) -> dict[str, str]:
    """Name to digest; a malformed line, a path or a repeated name is refused."""
    listing: dict[str, str] = {}
    if not text.endswith("\n"):
        raise ValueError("sha256sums_malformed")
    # Split on the line feed only: `splitlines` would also take CRLF and other separators.
    for line in text[:-1].split("\n"):
        match = _SUMS_LINE.fullmatch(line)
        if match is None or match.group(2) in listing:
            raise ValueError("sha256sums_malformed")
        listing[match.group(2)] = match.group(1)
    if not listing:
        raise ValueError("sha256sums_malformed")
    return listing


def strict_json(data: bytes) -> Any:
    """JSON with duplicate keys refused, so two readers cannot see different values."""

    def pairs(items: list[tuple[str, Any]]) -> dict[str, Any]:
        keys = [key for key, _ in items]
        if len(keys) != len(set(keys)):
            raise ValueError("duplicate_key")
        return dict(items)

    return json.loads(data.decode("utf-8"), object_pairs_hook=pairs)


def check_candidate(record: Any) -> dict[str, str]:
    if not isinstance(record, dict) or set(record) != {"schema", *FIELDS}:
        raise ValueError("candidate_fields")
    if record["schema"] != SCHEMA:
        raise ValueError("candidate_schema")
    for field in FIELDS:
        value = record[field]
        if type(value) is not str or not _PATTERNS[field].fullmatch(value):
            raise ValueError("candidate_field_type")
    return record


def read_candidate(path: Path) -> dict[str, str]:
    return check_candidate(strict_json(path.read_bytes()))


def identity_matches(
    record: dict[str, str], *, cli_version: str, engine_version: str, sha256sums_sha256: str
) -> bool:
    """True when a result names this candidate: exact CLI version and sums digest, and an
    engine whose tag is ``v<engine_version>``. The one rule the smoke recorder and the
    benchmark release run share."""
    return (
        cli_version == record["cli_version"]
        and sha256sums_sha256 == record["sha256sums_sha256"]
        and f"v{engine_version}" == record["engine_tag"]
    )


def render(
    dist: Path, *, cli_version: str, cli_sha: str, engine_tag: str, engine_commit: str
) -> tuple[bytes, bytes]:
    """The bytes of `SHA256SUMS` and `candidate.json` for the files now in ``dist``. `write` writes
    them and the verifier compares them with the files it finds."""
    sums = sums_text(dist).encode("utf-8")
    record = check_candidate(
        {
            "schema": SCHEMA,
            "cli_version": cli_version,
            "cli_sha": cli_sha,
            "engine_tag": engine_tag,
            "engine_commit": engine_commit,
            "sha256sums_sha256": hashlib.sha256(sums).hexdigest(),
        }
    )
    return sums, (json.dumps(record, sort_keys=True, indent=2) + "\n").encode("utf-8")


def write(
    dist: Path, *, cli_version: str, cli_sha: str, engine_tag: str, engine_commit: str
) -> dict[str, str]:
    sums, record = render(
        dist,
        cli_version=cli_version,
        cli_sha=cli_sha,
        engine_tag=engine_tag,
        engine_commit=engine_commit,
    )
    (dist / SUMS_NAME).write_bytes(sums)
    (dist / CANDIDATE_NAME).write_bytes(record)
    return check_candidate(json.loads(record))


class Kind(enum.Enum):
    """The closed list of file kinds in a release set, in the order their checks run. A kind with
    no row in `_CHECKS` cannot exist: `verify_release_set` reads that table with no default."""

    CANDIDATE = "candidate"
    SUMS = "sums"
    SHA256 = "sha256"
    SIG = "sig"
    SSHSIG = "sshsig"
    BUNDLE = "bundle"
    DOCUMENT = "document"
    INSTALLER = "installer"
    SBOM = "sbom"


@dataclass(frozen=True)
class Rule:
    """The one check a file name gets. ``of`` is the primary a sidecar belongs to and ``target``
    is a bundle's target."""

    kind: Kind
    of: str = ""
    target: str = ""


_SIDECAR_KIND = {_SIG: Kind.SIG, _SSHSIG: Kind.SSHSIG, _SHA256: Kind.SHA256}


def expected_release_set(version: str, targets: frozenset[str]) -> dict[str, Rule]:
    """Every file name a release set may hold, with its rule. Pure: no file is opened. The only
    place a release file name is made."""
    primaries = {targets_mod.bundle_name(version, t): Rule(Kind.BUNDLE, target=t) for t in targets}
    primaries[VERSION_DOCUMENT] = Rule(Kind.DOCUMENT)
    primaries[INSTALLERS[0]] = Rule(Kind.INSTALLER)
    for t in targets:
        primaries[sbom_name(version, t)] = Rule(Kind.SBOM, target=t)
    files = dict(primaries)
    for name in primaries:
        for suffix, kind in _SIDECAR_KIND.items():
            files[name + suffix] = Rule(kind, of=name)
    files[SUMS_NAME] = Rule(Kind.SUMS)
    files[CANDIDATE_NAME] = Rule(Kind.CANDIDATE)
    for suffix in (_SIG, _SSHSIG):
        files[CANDIDATE_NAME + suffix] = Rule(_SIDECAR_KIND[suffix], of=CANDIDATE_NAME)
    return files


@dataclass(frozen=True)
class CommittedPins:
    """The committed main pin, backup pin (canonical PEM text) and rotation statement bytes."""

    main_pem: str
    backup_pem: str
    statement: bytes | None


# The checkout this file belongs to. The pins are the ones of the `decoy` package this checkout
# ships, so a `decoy` imported from another worktree cannot supply them.
_CHECKOUT_PACKAGE = Path(__file__).resolve().parents[1] / "src" / "decoy"


def own_package(expected_root: Path | None = None) -> bool:
    """True when the imported `decoy` trust modules are one checkout's. With no argument that
    is the checkout this file is in. A caller that must not trust where this file was imported
    from passes its own repo root: `decoy` and `packaging_tools` must both resolve under it."""
    if expected_root is None:
        package = _CHECKOUT_PACKAGE
        tools: Path | None = None
    else:
        root = Path(expected_root).resolve()
        package, tools = root / "src" / "decoy", root / "packaging_tools"
    if tools is not None and not Path(__file__).resolve().is_relative_to(tools):
        return False
    return all(
        Path(module.__file__ or "").resolve().is_relative_to(package)
        for module in (release_key, key_rotation_mod)
    )


def _pin_text(path: Path) -> str:
    """The file's text with no newline translation, so a CRLF pin is not read as an LF one."""
    try:
        return path.read_bytes().decode("utf-8")
    except (OSError, ValueError):
        raise ValueError("candidate_rotation_mismatch") from None


def committed_pins() -> CommittedPins:
    """The committed pins, each equal to the canonical form of its own text, and the committed
    statement, checked by `key_rotation.check_release_pins`. No argument: a set is only ever
    checked against the pins of this checkout. No key is loaded."""
    if not own_package():
        raise ValueError("candidate_rotation_mismatch")
    main_text = _pin_text(release_key._KEY_FILE)
    if release_key.PLACEHOLDER_MARKER in main_text:
        raise ValueError("preflight_placeholder_key")
    backup_text = _pin_text(release_key._BACKUP_KEY_FILE)
    try:
        statement = key_rotation_mod.committed_statement_bytes()
        main_pem = signing.require_canonical_pem(main_text)
        backup_pem = signing.require_canonical_pem(backup_text)
    except (OSError, ValueError):
        raise ValueError("candidate_rotation_mismatch") from None
    if key_rotation_mod.check_release_pins(main_text, backup_text, statement):
        raise ValueError("candidate_rotation_mismatch")
    return CommittedPins(main_pem, backup_pem, statement)


def _pin_file_equals(root: Path, name: str, want: bytes | None) -> bool:
    """True when the one ``**/site-packages/decoy/distribution/<name>`` under ``root`` holds
    ``want`` byte for byte, or when there is none and ``want`` is None."""
    found = list(root.glob(f"**/site-packages/decoy/distribution/{name}"))
    if len(found) > 1 or any(p.is_symlink() or not p.is_file() for p in found):
        return False
    try:
        return (found[0].read_bytes() if found else None) == want
    except OSError:
        return False


def check_pin_files(root: Path, pins: CommittedPins) -> None:
    """Refuse a stage directory or an extracted bundle whose pin files are not the committed
    ones. Nothing is rewritten."""
    if not _pin_file_equals(root, "release_key.pub.pem", pins.main_pem.encode("utf-8")):
        raise ValueError("candidate_bundle_key")
    if not _pin_file_equals(root, "release_backup_key.pub.pem", pins.backup_pem.encode("utf-8")):
        raise ValueError("candidate_rotation_mismatch")
    if not _pin_file_equals(root, "key_rotation.json", pins.statement):
        raise ValueError("candidate_rotation_mismatch")


@dataclass(frozen=True)
class _Ctx:
    dist: Path
    expected: ReleaseExpectations
    pins: CommittedPins
    artifact_base: str
    rendered: dict[str, bytes]


def _check_rendered(ctx: _Ctx, name: str, rule: Rule) -> None:
    """`SHA256SUMS` and `candidate.json` equal what `render` makes again from the files here."""
    if (ctx.dist / name).read_bytes() != ctx.rendered[name]:
        raise ValueError("candidate_set_mismatch")


def _check_sha256(ctx: _Ctx, name: str, rule: Rule) -> None:
    if (ctx.dist / name).read_bytes() != checksum_line(sha256_file(ctx.dist / rule.of), rule.of):
        raise ValueError("candidate_sidecar_invalid")


def _require_sig(dist: Path, name: str, of: str, pem: str) -> None:
    try:
        signature = (dist / name).read_text(encoding="utf-8").strip()
        data = (dist / of).read_bytes()
    except (OSError, ValueError):
        raise ValueError("candidate_sidecar_invalid") from None
    if not signing.verify_detached(data, signature, expected_public_pem=pem):
        raise ValueError("candidate_sidecar_invalid")


def _require_sshsig(dist: Path, name: str, of: str, pem: str) -> None:
    from packaging_tools.sign_release import sshsig_verify

    if not sshsig_verify(dist / of, dist / name, pem):
        raise ValueError("candidate_sidecar_invalid")


def _check_sig(ctx: _Ctx, name: str, rule: Rule) -> None:
    _require_sig(ctx.dist, name, rule.of, ctx.pins.main_pem)


def _check_sshsig(ctx: _Ctx, name: str, rule: Rule) -> None:
    _require_sshsig(ctx.dist, name, rule.of, ctx.pins.main_pem)


def _check_bundle(ctx: _Ctx, name: str, rule: Rule) -> None:
    """The installer's own extractor and `verify_extracted` accept the bundle, the stage checks the
    build uses accept its tree and identity files, and its manifest is the one the stage had."""
    from packaging_tools import build_bundle

    version = ctx.expected.version
    data = (ctx.dist / name).read_bytes()
    with tempfile.TemporaryDirectory(prefix="decoy-verify-") as tmp:
        try:
            # Any failure of these checks is a refusal, never a pass.
            root = installer.extract_bundle(data, Path(tmp))
            ok = not verify_extracted.verify_extracted(
                root, expected_public_pem=ctx.pins.main_pem
            ) and build_bundle.stage_tree_clean(root, version=version, target=rule.target)
            if ok:
                build_bundle.check_stage_identity(root)
        except Exception:
            ok = False
        if not ok:
            raise ValueError("candidate_bundle_identity")
        check_pin_files(root, ctx.pins)
        try:
            same = (root / MANIFEST_NAME).read_bytes() == ctx.expected.stage_manifests[rule.target]
        except (OSError, KeyError):
            same = False
        if not same:
            raise ValueError("candidate_bundle_identity")


def _check_document(ctx: _Ctx, name: str, rule: Rule) -> None:
    """`version.json` equals what its writer makes again from the files here and the expected
    policy; the writer holds every other rule. No field of the file reaches the writer."""
    from packaging_tools.make_version_document import release_document_bytes

    try:
        data = (ctx.dist / name).read_bytes()
        vd.parse_document(data)
        want = release_document_bytes(
            ctx.dist, expected=ctx.expected, artifact_base=ctx.artifact_base
        )
    except (ValueError, KeyError, TypeError, OSError):
        raise ValueError("candidate_document_invalid") from None
    if data != want:
        raise ValueError("candidate_document_invalid")


def _check_installer(ctx: _Ctx, name: str, rule: Rule) -> None:
    from packaging_tools import sign_release

    try:
        raw = (ctx.dist / name).read_bytes()
        # A carriage return fails under POSIX sh, and `read_text` would hide it.
        if b"\r" in raw:
            raise ValueError("candidate_installer_key")
        text = raw.decode("utf-8")
        sign_release.check_keys(text)
        template = sign_release.INSTALLER_TEMPLATE.read_text(encoding="utf-8")
        want = sign_release.render_installer(template, ctx.pins.main_pem).encode("utf-8")
    except (OSError, ValueError):
        raise ValueError("candidate_installer_key") from None
    if not sign_release.installer_pin_matches(text, ctx.pins.main_pem) or raw != want:
        raise ValueError("candidate_installer_key")


def check_sbom_bytes(data: bytes, version: str) -> None:
    """The one SBOM content rule, for the sign side and the check side: strict JSON, an object, a
    CycloneDX ``bomFormat`` at ``specVersion`` 1.6 and a root component that is the CLI (``CLI_ROOT``, after PEP 503) at
    ``version``. An SBOM of another project or another version is refused."""
    try:
        document = strict_json(data)
        component = document["metadata"]["component"]
        name, found = component.get("name"), component.get("version")
        ok = (
            document.get("bomFormat") == "CycloneDX"
            and document.get("specVersion") == SBOM_SPEC_VERSION
            and type(name) is str
            and canonicalize_name(name) == CLI_ROOT
            and type(found) is str
            and found == version
        )
    except (ValueError, KeyError, TypeError, AttributeError):
        ok = False
    if not ok:
        raise ValueError("candidate_sbom_invalid")


def _manifest_digest(manifest: bytes, path: str) -> str | None:
    """The SHA-256 a stage manifest records for ``path``, or None when it has no such entry."""
    try:
        entries = strict_json(manifest)["files"]
        return next(e["sha256"] for e in entries if e.get("path") == path and "sha256" in e)
    except (ValueError, KeyError, TypeError, AttributeError, StopIteration):
        return None


def _check_sbom(ctx: _Ctx, name: str, rule: Rule) -> None:
    """The SBOM of a target is the one its bundle carries: the bytes the caller expects, and the
    digest the stage manifest of that target records for ``sbom.cdx.json``."""
    from packaging_tools import build_bundle

    try:
        data = (ctx.dist / name).read_bytes()
    except OSError:
        raise ValueError("candidate_sbom_invalid") from None
    check_sbom_bytes(data, ctx.expected.version)
    stage_manifest = ctx.expected.stage_manifests.get(rule.target, b"")
    recorded = _manifest_digest(stage_manifest, build_bundle.SBOM_NAME)
    if data != ctx.expected.sboms.get(rule.target) or recorded != hashlib.sha256(data).hexdigest():
        raise ValueError("candidate_sbom_invalid")


# One check per kind. `verify_release_set` reads this with no default.
_CHECKS: dict[Kind, Callable[[_Ctx, str, Rule], None]] = {
    Kind.CANDIDATE: _check_rendered,
    Kind.SUMS: _check_rendered,
    Kind.SHA256: _check_sha256,
    Kind.SIG: _check_sig,
    Kind.SSHSIG: _check_sshsig,
    Kind.BUNDLE: _check_bundle,
    Kind.DOCUMENT: _check_document,
    Kind.INSTALLER: _check_installer,
    Kind.SBOM: _check_sbom,
}


def _regular_entries(dist: Path) -> set[str]:
    """The entry names of ``dist``, each a regular file. Nothing is opened, so a FIFO or a device
    under any name cannot hang the check."""
    try:
        with os.scandir(dist) as entries:
            found = {e.name: e.is_file(follow_symlinks=False) for e in entries}
    except OSError:
        raise ValueError("candidate_set_mismatch") from None
    if not all(found.values()):
        raise ValueError("candidate_set_mismatch")
    return set(found)


def _read_record(dist: Path) -> dict[str, str]:
    try:
        return read_candidate(dist / CANDIDATE_NAME)
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        raise ValueError("candidate_fields") from None


def verify_release_set(
    dist: Path, *, expected: ReleaseExpectations, artifact_base: str | None = None
) -> frozenset[str]:
    """Accept ``dist`` only when it is exactly a signed release set: the names
    `expected_release_set` derives, each passing its rule, under the committed pins and the
    ``expected`` values the caller resolved outside ``dist``. Returns the set of file names, or
    raises ``ValueError("<code>")``."""
    dist = Path(dist)
    names = _regular_entries(dist)
    if not {CANDIDATE_NAME, CANDIDATE_NAME + _SIG, CANDIDATE_NAME + _SSHSIG, SUMS_NAME} <= names:
        raise ValueError("candidate_set_mismatch")
    base = release_identity.ARTIFACT_BASE if artifact_base is None else artifact_base
    release_identity.check_artifact_origin(base, release_identity.ARTIFACT_HOST_EXCEPTION)
    pins = committed_pins()
    # Nothing in the record is read before both signatures over its bytes hold.
    _require_sig(dist, CANDIDATE_NAME + _SIG, CANDIDATE_NAME, pins.main_pem)
    _require_sshsig(dist, CANDIDATE_NAME + _SSHSIG, CANDIDATE_NAME, pins.main_pem)
    record = _read_record(dist)
    who = expected.identity
    stated = {
        "cli_version": expected.version,
        "cli_sha": who.cli_sha,
        "engine_tag": who.engine_tag,
        "engine_commit": who.engine_commit,
    }
    if any(record[field] != value for field, value in stated.items()):
        raise ValueError("release_identity_mismatch")
    rules = expected_release_set(expected.version, release_targets())
    if names != set(rules):
        raise ValueError("candidate_set_mismatch")
    sums, text = render(dist, **stated)
    ctx = _Ctx(dist, expected, pins, base, {SUMS_NAME: sums, CANDIDATE_NAME: text})
    for kind in Kind:
        for name in sorted(n for n, rule in rules.items() if rule.kind is kind):
            _CHECKS[kind](ctx, name, rules[name])
    return frozenset(names)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="candidate", description=__doc__.splitlines()[0])
    ap.add_argument("--dist", required=True, type=Path, help="the signed bundle set")
    for field in ("cli-version", "cli-sha", "engine-tag", "engine-commit"):
        ap.add_argument(f"--{field}", required=True)
    args = ap.parse_args(argv)
    try:
        write(
            args.dist,
            cli_version=args.cli_version,
            cli_sha=args.cli_sha,
            engine_tag=args.engine_tag,
            engine_commit=args.engine_commit,
        )
    except ValueError as exc:
        print(f"candidate: {exc}", file=sys.stderr)
        return 1
    print(f"candidate: wrote {SUMS_NAME} and {CANDIDATE_NAME}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
