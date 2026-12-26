"""The verified install of a signed release candidate (PERF-GUIDE S3a-1).

`verified_install` runs the four steps that decide a candidate may be installed: the set matches
`candidate.json`, the version document is signed and names the set, both installers pin the
release key, and the candidate's own installer lays the bundle down from a verified copy. The
release smoke (`smoke_candidate.candidate_main`) and the benchmark release run share it, so neither
can measure or smoke a bundle the other would refuse. Its root is removed on every exit path.
"""

from __future__ import annotations

import contextlib
import hashlib
import os
import shutil
import subprocess
import sys
from collections.abc import Iterator
from pathlib import Path

from decoy.distribution import manifest as manifest_mod
from decoy.distribution import targets as targets_mod
from packaging_tools.candidate import INSTALL_STEPS


def bundle_env(**extra: str) -> dict:
    """Env for a subprocess that must run the INSTALLED BUNDLE, not the repo checkout.
    Strips PYTHONPATH/PYTHONHOME so the bundle imports its own decoy/decoy_engine (the
    whole point of the smoke); a leaked PYTHONPATH=src would silently test the checkout."""
    env = dict(os.environ)
    env.pop("PYTHONPATH", None)
    env.pop("PYTHONHOME", None)
    env.update(extra)
    return env


def installed_env(**extra: str) -> dict:
    """`bundle_env` for a bundle's own `decoy`. No DECOY_* or XDG_* setting of the caller's reaches
    it: a library, project or telemetry endpoint would send its records outside the temp root."""
    env = {k: v for k, v in bundle_env().items() if not k.startswith(("DECOY_", "XDG_"))}
    # The launcher already runs `-I -B`; PYTHONDONTWRITEBYTECODE keeps a descendant interpreter
    # from writing bytecode into the signed slot, which the final manifest check would then refuse.
    env.update(DECOY_NO_UPDATE_CHECK="1", PYTHONDONTWRITEBYTECODE="1", **extra)
    return env


class StepFailed(Exception):
    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


def err(msg: str) -> None:
    print(f"smoke: {msg}", file=sys.stderr, flush=True)


class VerifiedInstall:
    """The state and the four install steps of one run. Every path written is under ``root``."""

    def __init__(
        self, *, dist: Path, candidate_path: Path, pubkey_path: Path, target: str, root: Path
    ) -> None:
        self.dist = dist
        self.candidate_path = candidate_path
        self.pubkey_path = pubkey_path
        self.pub_pem = ""
        self.target = target
        self.root = root
        self.copy = root / "dist"
        self.record: dict[str, str] = {}
        self.listing: dict[str, str] = {}

    # One method per name in `INSTALL_STEPS`.
    def candidate(self) -> None:
        from packaging_tools import candidate as cand

        try:
            self.record = cand.read_candidate(self.candidate_path)
            sums = (self.dist / cand.SUMS_NAME).read_bytes()
            self.listing = cand.parse_sums(sums.decode("utf-8"))
        except (OSError, ValueError):
            raise StepFailed("smoke_candidate_mismatch")
        if hashlib.sha256(sums).hexdigest() != self.record["sha256sums_sha256"]:
            raise StepFailed("smoke_candidate_mismatch")
        present = {p.name for p in self.dist.iterdir() if p.is_file() and cand.listed(p.name)}
        if present != set(self.listing):
            raise StepFailed("smoke_candidate_mismatch")
        self.copy.mkdir()
        for name, digest in self.listing.items():
            shutil.copyfile(self.dist / name, self.copy / name)
            if cand.sha256_file(self.copy / name) != digest:
                raise StepFailed("smoke_candidate_mismatch")

    def version_document(self) -> None:
        from urllib.parse import urlparse

        from decoy.distribution import version_document as vd
        from packaging_tools.candidate import VERSION_DOCUMENT

        try:
            self.pub_pem = self.pubkey_path.read_text(encoding="utf-8")
            data = (self.copy / VERSION_DOCUMENT).read_bytes()
            signature = (self.copy / f"{VERSION_DOCUMENT}.sig").read_text(encoding="utf-8")
            if not vd.verify_document(data, signature.strip(), expected_public_pem=self.pub_pem):
                raise ValueError("signature")
            payload = vd.parse_document(data)
            # A local-bundle install skips the document, so this is the only check that a
            # real install would not refuse it as expired.
            self.check_freshness(payload)
        except (OSError, ValueError):
            raise StepFailed("smoke_version_document_invalid")
        version = self.record["cli_version"]
        if vd.is_yanked(payload, version):
            raise StepFailed("smoke_version_document_invalid")
        artifacts = payload.get("artifacts")
        tarballs = {n for n in self.listing if n.endswith(".tar.gz")}
        if payload.get("latest") != version or not isinstance(artifacts, dict):
            raise StepFailed("smoke_version_document_invalid")
        named = set()
        for target in artifacts:
            entry = vd.select_artifact(payload, target)
            name = targets_mod.bundle_name(version, target)
            if (
                entry is None
                or entry["sha256"] != self.listing.get(name)
                or Path(urlparse(entry["url"]).path).name != name
                or Path(urlparse(entry["sig"]).path).name != f"{name}.sig"
                or f"{name}.sig" not in self.listing
            ):
                raise StepFailed("smoke_version_document_invalid")
            named.add(name)
        if named != tarballs or self.target not in artifacts:
            raise StepFailed("smoke_version_document_invalid")

    def check_freshness(self, payload: dict) -> None:
        """Refuse an expired document. The published smoke overrides this when a later document
        was selected and checked."""
        from decoy.distribution import version_document as vd

        vd.check_fresh(payload)

    def installer_key(self) -> None:
        from decoy.distribution.release_key import PLACEHOLDER_MARKER
        from packaging_tools import sign_release
        from packaging_tools.candidate import INSTALLERS

        if "install.sh" not in self.listing:
            raise StepFailed("smoke_candidate_mismatch")
        # An installer pinning another key installs the local bundle signed with that key but
        # refuses the version document every real install reads, so its key must be --pubkey.
        for name in INSTALLERS:
            if name in self.listing:
                text = (self.copy / name).read_text(encoding="utf-8")
                if PLACEHOLDER_MARKER in text or not sign_release.installer_pin_matches(
                    text, self.pub_pem
                ):
                    raise StepFailed("smoke_placeholder_key")

    def install(self) -> None:
        name = targets_mod.bundle_name(self.record["cli_version"], self.target)
        tarball = self.copy / name
        # The sidecar carries the digest the candidate step verified, not a fresh one, so a
        # tarball swapped after that step fails the installer's checksum.
        tarball.with_name(f"{name}.sha256").write_bytes(
            manifest_mod.checksum_line(self.listing[name], name)
        )
        run = subprocess.run(
            ["sh", str(self.copy / "install.sh"), "--version", self.record["cli_version"]],
            cwd=self.root,
            env=self._env(DECOY_LOCAL_BUNDLE=str(tarball)),
            capture_output=True,
            text=True,
        )
        if run.returncode != 0:
            # Never the installer's own text: a failed download puts the URL there.
            err(f"installer: exit status {run.returncode}")
            raise StepFailed("smoke_install_failed")

    def _env(self, **extra: str) -> dict:
        return installed_env(
            DECOY_HOME=str(self.root / "home"),
            DECOY_BIN_DIR=str(self.root / "bin"),
            HOME=str(self.root / "user"),
            **extra,
        )

    def launcher(self) -> Path:
        """The installed `decoy` launcher, or `StepFailed` when it is missing or resolves outside
        the root (a link out of the root would run code the verified install never laid down)."""
        return self._executable("bin", "decoy")

    def bundle_python(self) -> Path:
        """The installed bundle's Python, under the same containment rule as `launcher`."""
        return self._executable("home", "current", "python", "bin", "python3")

    def _executable(self, *parts: str) -> Path:
        path = self.root.joinpath(*parts)
        try:
            inside = path.resolve(strict=True).is_relative_to(self.root.resolve())
        except OSError:
            inside = False
        if not (inside and path.is_file()):
            raise StepFailed("smoke_install_failed")
        return path

    def _decoy(self, *args: str, cwd: Path | None = None) -> subprocess.CompletedProcess:
        launcher = self.launcher()
        return subprocess.run(
            [str(launcher), *args],
            cwd=cwd or self.root,
            env=self._env(),
            capture_output=True,
            text=True,
        )

    def _slot_run(self, *args: str, cwd: Path | None = None) -> subprocess.CompletedProcess:
        """The one call that runs the installed slot's interpreter. Isolated mode and no bytecode
        come first (`-I -B`, before `-c` or `-m`), so no smoke step can dirty the slot the last
        step verifies. The caller's fixtures and outputs stay outside the slot."""
        return subprocess.run(
            [str(self.bundle_python()), "-I", "-B", *args],
            cwd=cwd or self.root,
            env=self._env(),
            capture_output=True,
            text=True,
        )

    def _bundle_python(self, code: str) -> str | None:
        run = self._slot_run("-c", code)
        return run.stdout if run.returncode == 0 else None


def run_step(target: object, step: str, steps: dict[str, str]) -> bool:
    """Run one named step, write its line to stderr and record ``pass`` or ``fail`` in ``steps``."""
    try:
        getattr(target, step)()
    except StepFailed as failure:
        err(f"{step}: FAIL {failure.code}")
    except Exception as exc:  # any other error is a red step, never a skipped summary
        err(f"{step}: FAIL smoke_step_error ({type(exc).__name__})")
    else:
        steps[step] = "pass"
        err(f"{step}: pass")
        return True
    steps[step] = "fail"
    return False


def _remove_root(root: Path) -> None:
    """Remove ``root``, making locked directories inside it usable between up to three passes.

    The handler never retries the failed call: on some Pythons it is handed ``os.open``, which
    cannot be called with a path alone. It only opens the permissions, and the next pass removes.
    """

    def unlock(_func: object, path: str, _exc: object) -> None:
        directory = Path(path)
        for target in (directory.parent, directory):
            if directory.is_symlink() or not target.is_dir() or not target.is_relative_to(root):
                continue
            with contextlib.suppress(OSError):
                os.chmod(target, 0o700)

    for _ in range(3):
        with contextlib.suppress(Exception):
            shutil.rmtree(root, onerror=unlock)  # type: ignore[arg-type]
        if not root.exists():
            return


@contextlib.contextmanager
def verified_install(
    install: VerifiedInstall, steps: dict[str, str], *, first: tuple[str, ...] = ()
) -> Iterator[bool]:
    """Run ``first`` and then `INSTALL_STEPS` on ``install``, yield whether all passed, then
    remove its root.

    A false value means a step failed and the installed bundle must not be used. The root, which
    holds the install and any mask secret, is removed on every exit path. When it is still there
    afterwards, ``steps["cleanup"]`` is ``fail``, so no caller can report success over a left secret.
    """
    try:
        yield all(run_step(install, step, steps) for step in (*first, *INSTALL_STEPS))
    finally:
        _remove_root(install.root)
        left = install.root.exists()
        steps["cleanup"] = "fail" if left else "pass"
        if left:
            err("cleanup: FAIL smoke_temp_root_left (the temp root and its secret are still there)")
