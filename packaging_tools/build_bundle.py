"""Deterministic per-target bundle assembler (build host only).

Produces one self-contained bundle for a target: a standalone CPython (a
python-build-standalone distribution, the portable interpreter `uv`/`rye` ship) with
the matched `decoy-engine` + `decoy-engine-native` + `decoy-cli` wheels installed into
it, plus a `decoy` launcher that runs the interpreter as ``python -m decoy``. The
bundle carries a signed checksum manifest (`decoy.distribution.manifest` + the release key),
and is packed into a reproducible ``.tar.gz`` with a ``.sha256`` and a detached
``.sig``.

Established pattern (packaging spec "Established solutions"): managed self-contained
install = embedded python-build-standalone + a launcher, the uv/rye/rustup model; the
compiled companion is consumed from the already-green native wheel matrix
(`decoy-engine/.github/workflows/native-companion.yml`), never rebuilt here.

Determinism: the launcher uses ``python -m decoy`` (never the pip console-script, whose
shebang would embed the build-host path), generated console-script shebangs under
``python/bin`` are normalized, ``__pycache__`` is dropped, and the tar is written with
sorted entries and a fixed mtime/uid/gid/mode, so the same inputs yield byte-identical
archive bytes. The interpreter's own contents are whatever python-build-standalone
shipped (hashed into the manifest, not rewritten).
"""

from __future__ import annotations

import argparse
import hashlib
import importlib.metadata
import importlib.util
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
from collections.abc import Callable
from pathlib import Path

from packaging.utils import canonicalize_name
from packaging.version import Version

from decoy.distribution import manifest as manifest_mod
from decoy.distribution import targets as targets_mod
from decoy.distribution.signing import canonical_bytes
from packaging_tools._verified_install import StepFailed
from packaging_tools.licence_receipt import check_review_receipt, licence_gate
from packaging_tools.sign_release import child_env
from packaging_tools.stage_licences import (
    PIP_PATHS,
    RECEIPT_NAME,
    SBOM_NAME,
    UNUSED_RUNTIME_PATHS,
    pinned_runtime_sha256,
    remove_runtime_paths,
)

# Fixed metadata for reproducible archives (the epoch many reproducible-build
# toolchains use; any constant works as long as it is constant).
_FIXED_MTIME = 1_700_000_000
_LAUNCHER = """\
#!/bin/sh
# Decoy managed-runtime launcher. Resolves the bundle dir from its own location
# (pwd -P follows the `current` symlink to the real versions/<v> dir), then runs
# the bundled interpreter as `python -m decoy`. Never relies on a pip console-script
# shebang, which would embed the build-host path.
#
# The managed interpreter runs IMPORT-ISOLATED and bytecode-free: -I -B.
#
# -I (isolated mode) drops the current working directory and the script dir from
# sys.path and ignores PYTHONPATH/PYTHON* env, so running `decoy` from inside a
# downloaded project that ships its own `decoy/` package (or a planted top-level
# module) cannot shadow the signed, verified runtime: imports resolve only from the
# bundle's own site. Without -I, a hostile CWD or PYTHONPATH would execute attacker
# code in place of the signed installation.
#
# -B stops bytecode writes: the runtime must never create a __pycache__/.pyc beside
# the signed, verified source, because an unsigned cache is not covered by the bundle
# manifest and Python's default timestamp-based cache invalidation would load a forged
# .pyc in place of the source. With writing off, every import compiles from the signed
# source and `verify_extracted` (which rejects any cache found on disk) stays
# authoritative for rollback/activation. -I ignores the PYTHONDONTWRITEBYTECODE env
# var, so the explicit -B flag is what guarantees this for the managed interpreter; the
# env export below still shields any non-isolated child process.
here=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd -P)
PYTHONDONTWRITEBYTECODE=1 exec "$here/python/bin/python3" -I -B -m decoy "$@"
"""


# pip must not pick up a config file, so no index or find-links source can appear in the install.
PIP_ENV: dict[str, str] = {"PIP_CONFIG_FILE": os.devnull}


def report_exit(tool: str, code: int) -> None:
    """The one line about a failed build tool: its base name and exit code, and nothing it wrote."""
    print(f"release tool: {Path(tool).name} exit {code}", file=sys.stderr, flush=True)


def _run(cmd: list[str], env: dict[str, str] | None = None) -> None:
    done = subprocess.run(cmd, env=env, capture_output=True)  # captured, then dropped
    if done.returncode != 0:
        report_exit(cmd[0], done.returncode)
        raise subprocess.CalledProcessError(done.returncode, Path(cmd[0]).name)


def _extract_interpreter(python_archive: Path, stage: Path, target: str) -> None:
    """Extract the pinned CPython archive into ``stage`` (its `python/` tree). The bytes are read
    once, hashed against the pin for ``target`` and extracted from that same copy, so the archive
    cannot change between the check and the extraction."""
    blob = python_archive.read_bytes()
    if hashlib.sha256(blob).hexdigest() != pinned_runtime_sha256(target):
        raise StepFailed("interpreter_target_mismatch")
    spec = importlib.util.spec_from_file_location(
        "fetch_ci_binary",
        Path(__file__).resolve().parents[1] / "scripts" / "dev" / "fetch_ci_binary.py",
    )
    if spec is None or spec.loader is None or not hasattr(tarfile, "data_filter"):
        raise StepFailed("stage_member_unsafe")
    fetcher = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(fetcher)
    try:
        with tarfile.open(fileobj=io.BytesIO(blob), mode="r:gz") as tar:
            members = fetcher.safe_tree_members(tar, "python/", stage)
            tar.extractall(stage, members=members, filter="data")
    except (ValueError, tarfile.TarError, OSError):
        raise StepFailed("stage_member_unsafe") from None


def _clear_externally_managed(python_dir: Path) -> None:
    """Drop the EXTERNALLY-MANAGED marker in the embedded interpreter. This is Decoy's
    OWN managed runtime, not a system or user environment, so pip installing into it is
    exactly what it is for (PEP 668's marker is aimed at the user's system Python)."""
    for marker in python_dir.rglob("EXTERNALLY-MANAGED"):
        marker.unlink()


def _install_wheels(
    python_bin: Path,
    wheels_dir: Path,
    version: str,
    native_version: str | None = None,
    *,
    ner_model: str,
) -> None:
    """Install the matched wheels OFFLINE from ``wheels_dir`` (no index), so the bundle
    pins exactly the wheels handed to the build and resolves NOTHING from the network.
    ``wheels_dir`` must already hold the full dependency closure (the release pipeline
    populates it; see packaging_tools/README.md). ``native_version`` pins the companion for the
    release path; the smoke harness leaves it unpinned. The bundle carries every runtime extra
    (``all`` and ``otel``) and the NER model, so ``ner_model`` (``name==version``) is required:
    a pool without it fails the install instead of producing a bundle that lacks NER."""
    _run(
        [
            str(python_bin),
            "-I",
            "-m",
            "pip",
            "install",
            "--isolated",
            "--no-index",
            "--no-compile",
            "--find-links",
            str(wheels_dir),
            f"decoy-cli[all,otel]=={version}",
            ner_model,
            "decoy-engine",
            "decoy-engine-native"
            if native_version is None
            else f"decoy-engine-native=={native_version}",
        ],
        env=child_env(python_bin.parent) | PIP_ENV,
    )


def _normalize_bin_shebangs(bin_dir: Path, stage_python: Path) -> None:
    """Rewrite console-script shebangs that embed the build-host interpreter path to a
    host-independent form. The launcher does not use these scripts, but normalizing them
    keeps the bundle byte-reproducible across build hosts."""
    marker = f"#!{stage_python}".encode()
    for entry in sorted(bin_dir.iterdir()):
        if not entry.is_file() or entry.is_symlink():
            continue
        try:
            head = entry.read_bytes()
        except OSError:
            continue
        if head.startswith(marker):
            rest = head[len(marker) :]
            entry.write_bytes(b"#!/usr/bin/env python3" + rest)


def _strip_pycache(root: Path) -> None:
    for pc in sorted(root.rglob("__pycache__")):
        shutil.rmtree(pc, ignore_errors=True)


def _write_launcher(stage: Path) -> None:
    launcher = stage / "decoy"
    launcher.write_text(_LAUNCHER, encoding="utf-8")
    launcher.chmod(0o755)


def bundle_info_bytes(version: str, target: str) -> bytes:
    """The bytes of ``BUNDLE_INFO.json``: the one place the file is made."""
    info = {"schema_version": "cli-bundle-info/v1", "version": version, "target": target}
    return canonical_bytes(info)


def _write_bundle_info(stage: Path, *, version: str, target: str) -> None:
    (stage / "BUNDLE_INFO.json").write_bytes(bundle_info_bytes(version, target))


LEGAL_FILES = ("LICENSE.md", "NOTICE")
REPO_ROOT = Path(__file__).resolve().parents[1]
LICENCES_TOML = Path(__file__).resolve().parent / "licences.toml"
# The grammar `scripts/release/sbom_checks.py` accepts for a pin list name, after PEP 503.
_CANONICAL_NAME = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*")
# PEP 508 name, ASCII only. Checked on the raw text, before canonicalize_name lowercases it:
# lower() folds U+212A (KELVIN SIGN) to "k", so a canonical-form check alone lets it through.
PEP508_NAME = re.compile(r"[A-Za-z0-9](?:[A-Za-z0-9._-]*[A-Za-z0-9])?", re.ASCII)


def _load_toml(text: str) -> dict:
    """Parse TOML. The reader is imported here, only for the stage-inventory path, never for
    argument parsing."""
    import tomllib

    return tomllib.loads(text)


def _write_manifest(stage: Path) -> None:
    """The one place the unsigned manifest is made. Version and target come from the stage's own
    ``BUNDLE_INFO.json``, so a later file added to the stage is covered by the same rule."""
    try:
        info = json.loads((stage / "BUNDLE_INFO.json").read_bytes())
        man = manifest_mod.compute_manifest(stage, version=info["version"], target=info["target"])
    except (OSError, ValueError, KeyError, TypeError):
        man = None
    if man is None:
        raise StepFailed("release_identity_mismatch")
    (stage / manifest_mod.MANIFEST_NAME).write_bytes(canonical_bytes(man))


def _copy_legal_files(stage: Path) -> None:
    """The licence and notice of the checkout go to the stage root, before the manifest is made."""
    texts: list[bytes] = []
    try:
        texts = [(REPO_ROOT / name).read_bytes() for name in LEGAL_FILES]
    except OSError:
        pass
    if len(texts) != len(LEGAL_FILES):
        raise StepFailed("bundle_legal_file_missing")
    for name, text in zip(LEGAL_FILES, texts, strict=True):
        (stage / name).write_bytes(text)


def check_stage_notices(stage: Path, *, allowlist: Path = LICENCES_TOML) -> None:
    """A package whose licence asks for a notice must carry its licence text and be named with its
    source in the stage ``NOTICE``. The rows of ``licences.toml`` that have a ``source`` say which.
    A listed package absent from the stage owes nothing; the lock decides what is installed."""
    rows = _load_toml(allowlist.read_text(encoding="utf-8")).get("package", [])
    notice = (stage / "NOTICE").read_text(encoding="utf-8") if (stage / "NOTICE").is_file() else ""
    for row in (r for r in rows if r.get("source")):
        wanted = canonicalize_name(row["name"])
        for record in stage.glob("python/lib/python3.*/site-packages/*.dist-info"):
            if (
                canonicalize_name(record.name.removesuffix(".dist-info").rsplit("-", 1)[0])
                != wanted
            ):
                continue
            texts = [
                f.read_bytes().upper()
                for f in record.rglob("*")
                if f.is_file() and f.name.upper().startswith(("LICEN", "COPYING"))
            ]
            if not any(b"GNU LESSER GENERAL PUBLIC LICENSE" in t for t in texts):
                raise StepFailed("bundle_legal_file_missing")
            if row["source"] not in notice:
                raise StepFailed("bundle_legal_file_missing")


def _installed_pins(stage: Path, root: Path) -> str:
    info = json.loads((stage / "BUNDLE_INFO.json").read_bytes())
    bundle_version = Version(info["version"])
    project = _load_toml((root / "pyproject.toml").read_text(encoding="utf-8"))["project"]
    root_name = canonicalize_name(project["name"])
    sites = sorted(stage.glob("python/lib/python3.*/site-packages"))
    if len(sites) != 1:
        raise ValueError("site-packages")
    found: list[tuple[str, Version]] = []
    for dist in importlib.metadata.distributions(path=[str(sites[0])]):
        names, versions = dist.metadata.get_all("Name"), dist.metadata.get_all("Version")
        if not names or not versions or len(names) != 1 or len(versions) != 1:
            raise ValueError("metadata")
        if not PEP508_NAME.fullmatch(names[0]):
            raise ValueError("name")
        name = canonicalize_name(names[0])
        if not _CANONICAL_NAME.fullmatch(name):
            raise ValueError("name")
        found.append((name, Version(versions[0])))
    if len({name for name, _ in found}) != len(found):
        raise ValueError("duplicate")
    if [v for n, v in found if n == root_name] != [bundle_version]:
        raise ValueError("root")
    return "".join(f"{n}=={v}\n" for n, v in sorted(found) if n != root_name)


def stage_pins(stage: Path, *, root: Path) -> str:
    """One ``name==version`` line per distribution installed in the stage's own ``site-packages``,
    read from its ``dist-info`` records: PEP 503 names, PEP 440 versions, sorted. The root project
    (the checkout's ``[project]`` name, at the bundle version) is left out, because CycloneDX holds
    it in ``metadata.component``. No interpreter runs, so no bytecode cache can appear. A refusal
    names no path, value or exception text."""
    try:
        lines: str | None = _installed_pins(stage, root)
    except (OSError, ValueError, KeyError, TypeError):
        lines = None
    if lines is None:
        raise StepFailed("candidate_sbom_invalid")
    return lines


def add_sbom(stage: Path, data: bytes) -> None:
    """Put the SBOM at the stage root and cover it with the manifest."""
    (stage / SBOM_NAME).write_bytes(data)
    _write_manifest(stage)


def _deterministic_tar_gz(stage: Path, out_path: Path) -> None:
    """Write a reproducible .tar.gz of ``stage`` (sorted entries, fixed mtime/uid/gid,
    normalized modes, no gzip mtime). Top-level dir in the archive is the bundle name."""
    top = out_path.name
    for suffix in (".tar.gz", ".tgz"):
        if top.endswith(suffix):
            top = top[: -len(suffix)]
            break

    members: list[tuple[str, Path]] = []
    for p in sorted(stage.rglob("*"), key=lambda x: x.relative_to(stage).as_posix()):
        members.append((f"{top}/{p.relative_to(stage).as_posix()}", p))

    def _reset(ti: tarfile.TarInfo) -> tarfile.TarInfo:
        ti.mtime = _FIXED_MTIME
        ti.uid = ti.gid = 0
        ti.uname = ti.gname = ""
        if ti.isdir():
            ti.mode = 0o755
        elif ti.mode & 0o111:
            ti.mode = 0o755
        else:
            ti.mode = 0o644
        return ti

    raw = io.BytesIO()
    with tarfile.open(fileobj=raw, mode="w") as tar:
        for arcname, path in members:
            ti = tar.gettarinfo(str(path), arcname=arcname)
            ti = _reset(ti)
            if path.is_symlink():
                tar.addfile(ti)
            elif path.is_file():
                with open(path, "rb") as fh:
                    tar.addfile(ti, fh)
            else:
                tar.addfile(ti)
    import gzip

    with open(out_path, "wb") as fh:
        # mtime=0 so the gzip header carries no build timestamp.
        with gzip.GzipFile(filename="", mode="wb", fileobj=fh, mtime=0) as gz:
            gz.write(raw.getvalue())


def assemble_stage(
    *,
    version: str,
    target: str,
    python_archive: Path,
    wheels_dir: Path,
    out_dir: Path,
    ner_model: str,
    native_version: str | None = None,
    check_interpreter: Callable[[Path], None] | None = None,
) -> Path:
    """Build the unsigned stage directory: the pinned interpreter (extracted from
    ``python_archive``, which must be the archive pinned for ``target``), offline wheel install,
    launcher, ``BUNDLE_INFO.json``, the licence check and receipt, and an unsigned
    ``manifest.json``. ``check_interpreter`` runs on the extracted ``python3`` before anything is
    installed; a refusal removes the stage. Returns the stage path."""
    out_dir = out_dir.resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    stage = out_dir / f"decoy-{version}-{target}"
    if stage.exists():
        shutil.rmtree(stage)
    stage.mkdir(parents=True)

    python_dir = stage / "python"
    _extract_interpreter(python_archive, stage, target)
    if check_interpreter is not None:
        try:
            check_interpreter(python_dir / "bin" / "python3")
        except BaseException:
            shutil.rmtree(stage, ignore_errors=True)
            raise
    _clear_externally_managed(python_dir)
    remove_runtime_paths(python_dir, UNUSED_RUNTIME_PATHS)
    python_bin = python_dir / "bin" / "python3"
    _install_wheels(python_bin, wheels_dir, version, native_version, ner_model=ner_model)
    remove_runtime_paths(python_dir, PIP_PATHS)
    _normalize_bin_shebangs(python_dir / "bin", python_bin)
    _strip_pycache(stage)
    _write_launcher(stage)
    _write_bundle_info(stage, version=version, target=target)

    _copy_legal_files(stage)
    check_stage_notices(stage)
    licence_gate(stage, target=target, wheels_dir=wheels_dir)
    _write_manifest(stage)
    return stage


def _runnable(root: Path) -> bool:
    """The launcher and the resolved interpreter are executable files inside ``root``. The manifest
    holds no modes, so a lost exec bit would otherwise pass and be archived as 0644."""
    root = root.resolve()
    interpreter = (root / "python" / "bin" / "python3").resolve()
    return all(
        path.is_file() and bool(path.stat().st_mode & 0o100) and root in path.parents
        for path in (root / "decoy", interpreter)
    )


def stage_tree_clean(root: Path, *, version: str | None = None, target: str | None = None) -> bool:
    """True when the tree at ``root`` is the stage that was manifested: the shipped manifest equals
    `compute_manifest` recomputed, `verify_manifest` is clean (it also rejects bytecode caches), and
    the launcher and interpreter are executable. With ``version`` and ``target`` the recompute uses
    them instead of the manifest's own, and ``BUNDLE_INFO.json`` must be `bundle_info_bytes` of
    them. Returns a bool and raises nothing, so each caller keeps its own refusal code."""
    try:
        shipped = (root / manifest_mod.MANIFEST_NAME).read_bytes()
        doc = json.loads(shipped)
        want_version = doc["version"] if version is None else version
        want_target = doc["target"] if target is None else target
        fresh = canonical_bytes(
            manifest_mod.compute_manifest(root, version=want_version, target=want_target)
        )
        clean = fresh == shipped and not manifest_mod.verify_manifest(doc, root)
        clean = clean and _runnable(root)
        if version is not None and target is not None:
            info = (root / "BUNDLE_INFO.json").read_bytes()
            clean = clean and info == bundle_info_bytes(version, target)
    except (OSError, ValueError, KeyError, TypeError):
        return False
    return clean


def check_stage_identity(stage: Path) -> None:
    """The version and target in ``manifest.json`` must equal ``BUNDLE_INFO.json``. The archive is
    named and signed from the manifest, so a changed field there would be shipped under the wrong name."""
    try:
        man = json.loads((stage / manifest_mod.MANIFEST_NAME).read_bytes())
        info = json.loads((stage / "BUNDLE_INFO.json").read_bytes())
        same = all(man[key] == info[key] for key in ("version", "target"))
    except (OSError, ValueError, KeyError, TypeError):
        same = False
    if not same:
        raise StepFailed("release_identity_mismatch")


def _internal_findings(tarball: Path) -> list[str]:
    """One line per hit of the release hygiene rule in ``tarball``. The rule and the archive reader
    are `scripts/release/hygiene_check.py`'s, so no pattern is repeated here."""
    spec = importlib.util.spec_from_file_location(
        "hygiene_check",
        Path(__file__).resolve().parents[1] / "scripts" / "release" / "hygiene_check.py",
    )
    if spec is None or spec.loader is None:
        raise StepFailed("bundle_internal_file")
    checker = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = checker  # its dataclasses look their module up while it loads
    spec.loader.exec_module(checker)
    rules = checker.load_rules(REPO_ROOT / checker.RULES)
    return [finding.render() for finding in checker.archive_findings([tarball], rules)]


def _refuse_internal_content(tarball: Path) -> None:
    """Refuse unless the rule was read and matched nothing in ``tarball``. A finding names a path,
    a rule and a line number, never file content."""
    try:
        found: list[str] | None = _internal_findings(tarball)
    except Exception:  # an unread rule, whatever the reason, is never a pass
        found = None
    if found == []:
        return
    for line in found or []:
        print(line, file=sys.stderr, flush=True)
    raise StepFailed("bundle_internal_file")


def finish_bundle(stage: Path, *, out_dir: Path, private_key=None) -> dict[str, Path]:
    """Sign (optionally) and pack a stage into the deterministic ``.tar.gz`` with its ``.sha256``
    and ``.sig``. Version and target come from the stage's own ``manifest.json``.

    Without ``private_key`` (a dry/unsigned build) the manifest stays unsigned and no tarball
    signature is produced -- useful for a local smoke that does its own signing.

    Every release path packs here, so the archive is checked against ``ci/hygiene.toml`` before
    it takes its release name and before its checksum and signature are written."""
    check_stage_identity(stage)
    man_bytes = (stage / manifest_mod.MANIFEST_NAME).read_bytes()
    man = json.loads(man_bytes)
    # A signed bundle carries its SBOM. `_rel_inputs.stage` is the one place that adds it, so a
    # raw `assemble_stage` output cannot be signed.
    if private_key is not None and SBOM_NAME not in {e["path"] for e in man["files"]}:
        raise StepFailed("candidate_sbom_invalid")
    # A key signs only a stage whose licence review is the checkout's, and the manifest covers it.
    if private_key is not None:
        check_review_receipt(stage, target=man["target"])
        if RECEIPT_NAME not in {e["path"] for e in man["files"]}:
            raise StepFailed("bundle_legal_file_missing")
    out_dir.mkdir(parents=True, exist_ok=True)
    tarball = out_dir / targets_mod.bundle_name(man["version"], man["target"])
    # The signature lives only in the archive. A stage that kept one would put it into a later
    # unsigned archive. Outputs of an earlier run go too, so a refusal leaves nothing to publish.
    stage_sig = stage / manifest_mod.MANIFEST_SIG_NAME
    stage_sig.unlink(missing_ok=True)
    for suffix in ("", ".sha256", ".sig"):
        tarball.with_name(tarball.name + suffix).unlink(missing_ok=True)
    # Packed aside under the same name: the release name only ever holds a checked archive.
    with tempfile.TemporaryDirectory(dir=out_dir) as scratch:
        packed = Path(scratch) / tarball.name
        try:
            if private_key is not None:
                from packaging_tools.sign_release import sign_bytes

                stage_sig.write_text(sign_bytes(man_bytes, private_key) + "\n", encoding="utf-8")
            _deterministic_tar_gz(stage, packed)
        finally:
            stage_sig.unlink(missing_ok=True)
        _refuse_internal_content(packed)
        packed.replace(tarball)
    sha = manifest_mod.sha256_file(tarball)
    sha_path = tarball.with_name(tarball.name + ".sha256")
    sha_path.write_bytes(manifest_mod.checksum_line(sha, tarball.name))

    result = {"stage": stage, "tarball": tarball, "sha256": sha_path}
    if private_key is not None:
        from packaging_tools.sign_release import sign_file

        result["sig"] = sign_file(tarball, private_key)
    return result


def build_bundle(
    *,
    version: str,
    target: str,
    python_archive: Path,
    wheels_dir: Path,
    out_dir: Path,
    ner_model: str,
) -> dict[str, Path]:
    """Assemble and pack one unsigned bundle. Signing goes through `_rel_inputs.stage`, which adds
    the SBOM, then `finish_bundle`. Returns {stage, tarball, sha256}."""
    stage = assemble_stage(
        version=version,
        target=target,
        python_archive=python_archive,
        wheels_dir=wheels_dir,
        out_dir=out_dir,
        ner_model=ner_model,
    )
    return finish_bundle(stage, out_dir=out_dir)


def _pinned_ner_model() -> str:
    """``name==version`` of the model in ``release_inputs.toml``, the one place it is pinned."""
    path = Path(__file__).resolve().parent / "release_inputs.toml"
    model = _load_toml(path.read_text(encoding="utf-8"))["ner_model"]
    return f"{model['name']}=={model['version']}"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="build_bundle")
    ap.add_argument("--version", required=True)
    ap.add_argument("--target", required=True)
    ap.add_argument(
        "--python-archive", required=True, help="the pinned python-build-standalone .tar.gz"
    )
    ap.add_argument("--wheels", required=True, help="dir with the three matched wheels")
    ap.add_argument("--out", required=True, help="output dir for the bundle + archive")
    args = ap.parse_args(argv)

    # Only assemble targets in the advertised matrix. Windows is gated off this cycle
    # (POSIX-shaped runtime, lifecycle unverified); building one would produce an
    # unrunnable advertised path. See decoy.distribution.targets.
    if args.target not in targets_mod.SUPPORTED_TARGETS:
        supported = ", ".join(targets_mod.SUPPORTED_TARGETS)
        sys.stderr.write(
            f"refusing to build: {args.target!r} is not in the advertised matrix ({supported})\n"
        )
        return 2

    result = build_bundle(
        version=args.version,
        target=args.target,
        python_archive=Path(args.python_archive),
        wheels_dir=Path(args.wheels),
        out_dir=Path(args.out),
        ner_model=_pinned_ner_model(),
    )
    for k, v in result.items():
        sys.stderr.write(f"{k}: {v}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
