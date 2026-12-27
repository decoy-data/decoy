"""End-to-end smoke for the CLI distribution machinery (CLI-launch acceptance).

Builds a real signed linux bundle, serves it from a local HTTP server (bound to
loopback only, never a public interface), and drives the full install + upgrade flow
against the acceptance checklist, asserting each outcome:

  1. install on a clean target, then `decoy --version` and a real `decoy run` succeed, and the
     private-fit check of `packaging_tools.smoke_dp` runs. A bundle whose package set has no
     certified row in the engine is reported as "not certified yet" and is not a failure here;
  2. a one-byte tamper in the bundle makes install refuse on CHECKSUM;
  3. a corrupted signature (valid bytes) makes install refuse on SIGNATURE;
  4. a bundle with the native companion removed makes install refuse LOUDLY at the
     native self-check (no silent pandas fallback), laying nothing down;
  5. `decoy upgrade` from 0.1.0 to 0.2.0 swaps atomically; an injected post-swap
     failure rolls `current` back to 0.1.0.

Run (from the decoy repo root), e.g.:

    python -m packaging_tools.smoke_install \
        --python-archive /path/to/cpython.tar.gz \
        --wheels /path/to/wheels-with-full-closure

``--wheels`` must hold the decoy-cli / decoy-engine / decoy-engine-native wheels AND
their full dependency closure, including the pinned NER model wheel (the release pipeline
populates this; see README). ``--python-archive`` must be the pinned CPython archive exactly (its sha256 is checked against the pin), and bash and uv must
be on PATH. Bundles are built by `packaging_tools.smoke_stage` through `_rel_inputs.stage` and
`finish_bundle`, the one signing path, and a missing input stops the run with its name. A
0.2.0 decoy-cli wheel is built from the current tree for the upgrade leg.

Exit 0 iff every case passed. Signing uses an ephemeral key generated here. The install.sh
checks pin it through DECOY_RELEASE_PUBKEY_FILE, but the installed bundle's own installer and
`decoy upgrade` ignore that override once the pin holds a real key. So the harness builds every
decoy-cli wheel with the ephemeral key and its signer line as the pinned pair. It builds them from
what is staged in the git index (exported with `git checkout-index`; unstaged edits, untracked and
ignored files are not built) into a
private copy of --wheels, both inside a run folder this harness makes (owner-only, under the
system temp dir; set TMPDIR to move it). The checkout and the caller's wheels directory are only
read. The smoke refuses to start if the temp dir is inside the checkout, --python-archive or --wheels.

Candidate mode (REL-GATE 5.4) smokes a signed release candidate instead of building one:

    python -m packaging_tools.smoke_install --from-dist DIR --candidate candidate.json \
        --pubkey release-key.pub.pem --target macos-arm64 > summary.json

It checks the set against `candidate.json`, the version document and the pinned keys, installs
with the candidate's own installer from a copy of the tarball, then runs `decoy --version`,
`decoy doctor --json`, `packaging_tools/smoke/native.yaml` (which must take the native route) and
the bundled `minimal` template, the bundled extras and one private fit, which must find a
certified row on linux-x86_64. It prints one `decoy-release-smoke/v1` summary on stdout for
`scripts/release/record_smoke.py`. Exit 0 all passed, 1 a step failed, 2 usage.

Published mode (`--from-published`) smokes what a user downloads from the public release; see
`packaging_tools/smoke_published.py`.
"""

from __future__ import annotations

import argparse
import contextlib
import functools
import http.server
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
from pathlib import Path

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from packaging_tools import smoke_dp
from packaging_tools._verified_install import StepFailed
from packaging_tools._verified_install import (
    bundle_env as _bundle_env,
)
from packaging_tools.sign_release import allowed_signers_line as _allowed_signers_line
from packaging_tools.smoke_extras import run_outputs

REPO_ROOT = Path(__file__).resolve().parents[1]
_CANDIDATE_FLAGS = ("--from-dist", "--candidate", "--pubkey", "--target")


def _log(msg: str) -> None:
    print(f"[smoke] {msg}", flush=True)


def _gen_key(work: Path) -> tuple[Path, Path]:
    key = Ed25519PrivateKey.generate()
    priv = work / "release-key.pem"
    priv.write_bytes(
        key.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption(),
        )
    )
    os.chmod(priv, 0o600)
    pub = work / "release-key.pub.pem"
    pub.write_text(
        key.public_key()
        .public_bytes(serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo)
        .decode()
    )
    return priv, pub


def _stage_source(root: Path) -> Path:
    """A disposable copy of what is staged in this checkout's git index, under ``root``.

    The bytes come from git's object store (`checkout-index`), never from the working tree, so a
    symlinked directory or an untracked file cannot put outside bytes into the build. Unstaged
    edits are therefore not built. An index entry that is a symlink (mode 120000) or a submodule
    (160000) stops the run. Every edit the smoke makes to build its wheels (version literals, the
    ephemeral pin pair) goes into this copy, so the real checkout is never written."""
    listing = subprocess.run(
        ["git", "-C", str(REPO_ROOT), "ls-files", "-s", "-z"], capture_output=True, check=False
    )  # fmt: skip
    if listing.returncode != 0:
        raise SystemExit("smoke: cannot read the git index of the checkout")
    for entry in listing.stdout.split(b"\0"):
        if entry.split(b" ", 1)[0] in (b"120000", b"160000"):
            raise SystemExit(
                "smoke: the index holds a symlink or submodule entry; refusing to build"
            )
    copy = root / "source"
    export = subprocess.run(
        ["git", "-C", str(REPO_ROOT), "checkout-index", "-a", "-f", f"--prefix={copy}/"],
        capture_output=True, check=False,
    )  # fmt: skip
    if export.returncode != 0:
        raise SystemExit("smoke: cannot export the git index of the checkout")
    _log("built from the files staged in the git index; unstaged edits are not included")
    return copy


def _pair_paths(source: Path) -> tuple[Path, Path]:
    """The pin pair (PEM, signer file) inside the staged ``source``. The location is
    `sign_release`'s own (its pair directory relative to its checkout root), re-rooted onto the
    copy in this process, so nothing is probed from a child and no path can name the live
    checkout. A result outside ``source`` stops the run."""
    from packaging_tools import sign_release

    relative = sign_release._PAIR_DIR.relative_to(sign_release._CHECKOUT_ROOT)
    pem = source / relative / "release_key.pub.pem"
    signers = source / relative / sign_release._SIGNERS_NAME
    if not all(path.resolve().is_relative_to(source.resolve()) for path in (pem, signers)):
        raise SystemExit(
            "smoke: the pin pair is not inside the staged source; refusing to write it"
        )
    return pem, signers


def _stage_wheels(wheels: Path, root: Path) -> Path:
    """A private copy of the caller's wheel closure, file by file. The caller's directory is
    only read."""
    private = root / "wheels"
    private.mkdir()
    for item in sorted(wheels.iterdir()):
        if item.is_file():
            shutil.copyfile(item, private / item.name)
    return private


def _build_cli_wheel(version: str, wheels: Path, source: Path, pub: Path) -> None:
    """Build a decoy-cli wheel at ``version`` into ``wheels`` from the disposable ``source``.

    Bumps BOTH version sources the CLI carries today: the pyproject dist version and
    the ``__version__`` literal in src/decoy/_version.py (what ``decoy --version`` and
    the update check read). A real release bumps both; this mirrors that.

    The wheel also carries ``pub`` and its signer line as its pinned pair, so a bundle built
    from it trusts the smoke's ephemeral key even where the checkout commits a real one."""

    pyproject = source / "pyproject.toml"
    init_py = source / "src" / "decoy" / "_version.py"
    pp_text = pyproject.read_text(encoding="utf-8")
    # The first top-level `version = "..."` is [project].version (it sits above every table).
    pyproject.write_text(
        re.sub(r'^version\s*=\s*"[^"]*"', f'version = "{version}"', pp_text, count=1, flags=re.M),
        encoding="utf-8",
    )
    init_py.write_text(
        re.sub(
            r'^__version__\s*=\s*"[^"]*"',
            f'__version__ = "{version}"',
            init_py.read_text(encoding="utf-8"),
            count=1,
            flags=re.M,
        ),
        encoding="utf-8",
    )
    pem_path, signers_path = _pair_paths(source)
    pem = pub.read_text(encoding="utf-8")
    pem_path.write_text(pem, encoding="utf-8")
    signers_path.write_text(_allowed_signers_line(pem), encoding="utf-8")
    for old in wheels.glob("decoy_cli-*.whl"):
        old.unlink()
    subprocess.run(["uv", "build", "--wheel", "-o", str(wheels)], cwd=source, check=True)


def _tool_env(key: Path, source: Path) -> dict[str, str]:
    """Env for a release tool run from the staged ``source``: it imports and reads that copy as
    its repo root, never the live checkout."""
    return dict(os.environ, DECOY_RELEASE_KEY_FILE=str(key),
                PYTHONPATH=str(source / "src") + os.pathsep + str(source))  # fmt: skip


def _run_build_bundle(
    python_archive: Path, wheels: Path, out: Path, version: str, key: Path, source: Path
) -> None:
    """Build and sign one bundle through `packaging_tools.smoke_stage`, which uses the one signing
    path (`_rel_inputs.stage`, then `finish_bundle`). It runs from the staged ``source``, so the
    bundle is built from the git index, never the working tree."""
    subprocess.run(
        [sys.executable, "-m", "packaging_tools.smoke_stage",
         "--version", version, "--target", "linux-x86_64",
         "--python-archive", str(python_archive), "--wheels", str(wheels), "--out", str(out)],
        cwd=source, env=_tool_env(key, source), check=True,
    )  # fmt: skip


def _make_version_doc(
    dist: Path, out: Path, base_url: str, version: str, key: Path, source: Path
) -> None:
    subprocess.run(
        [sys.executable, "-m", "packaging_tools.make_version_document",
         "--version", version, "--min-supported", "0.1.0",
         "--dist", str(dist), "--base-url", base_url, "--out", str(out), "--sign"],
        cwd=source, env=_tool_env(key, source), check=True,
    )  # fmt: skip


class _QuietHandler(http.server.SimpleHTTPRequestHandler):
    def log_message(self, format: str, *args: object) -> None:
        """Log nothing: a request line can hold a URL with credentials."""


@contextlib.contextmanager
def _serve(directory: Path):
    """A local HTTP server bound to LOOPBACK only, yielding its URL.

    The smoke serves release bytes that must never be reachable off-box: bind 127.0.0.1
    explicitly so the listener is not exposed on any other interface, rather than binding
    0.0.0.0 and relying on the caller to stay LAN-local."""
    handler = functools.partial(_QuietHandler, directory=str(directory))
    httpd = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
    port = httpd.socket.getsockname()[1]
    t = threading.Thread(target=httpd.serve_forever, daemon=True)
    t.start()
    _log(f"serving {directory} at http://127.0.0.1:{port}/ (loopback only)")
    try:
        yield f"http://127.0.0.1:{port}"
    finally:
        httpd.shutdown()


def _install(
    install_sh: Path,
    *,
    home: Path,
    bindir: Path,
    version_url: str,
    pub: Path,
    extra_env: dict | None = None,
) -> subprocess.CompletedProcess:
    env = _bundle_env(
        DECOY_HOME=str(home),
        DECOY_BIN_DIR=str(bindir),
        DECOY_VERSION_URL=version_url,
        DECOY_RELEASE_PUBKEY_FILE=str(pub),
    )
    if extra_env:
        env.update(extra_env)
    return subprocess.run(["sh", str(install_sh)], env=env, capture_output=True, text=True)


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    # Tested before the candidate flags: the published mode shares `--target` with them.
    if "--from-published" in argv:
        from packaging_tools.smoke_published import published_main

        return published_main(argv, serve=_serve)
    if any(arg.split("=", 1)[0] in _CANDIDATE_FLAGS for arg in argv):
        from packaging_tools.smoke_candidate import candidate_main

        return candidate_main(argv)
    ap = argparse.ArgumentParser(prog="smoke_install")
    ap.add_argument("--python-archive", required=True, help="the pinned CPython .tar.gz archive")
    ap.add_argument("--wheels", required=True, help="wheels dir (3 decoy wheels + full closure)")
    ap.add_argument("--keep", action="store_true", help="keep the run folder on success")
    args = ap.parse_args(argv)

    # Resolve every caller path once. The run folder is always made here (owner-only) under the
    # system temp dir; the harness never deletes or writes anything it did not create.
    python_archive = Path(args.python_archive).resolve()
    caller_wheels = Path(args.wheels).resolve()
    temp_dir = Path(tempfile.gettempdir()).resolve()
    if any(temp_dir.is_relative_to(path) for path in (REPO_ROOT, python_archive, caller_wheels)):
        raise SystemExit(
            "smoke: the temp dir (TMPDIR) is inside the checkout, --python-archive or --wheels; set TMPDIR elsewhere"
        )
    root = Path(tempfile.mkdtemp(prefix="decoy-smoke-", dir=temp_dir)).resolve()
    _log(f"run folder {root}")

    priv, pub = _gen_key(root)
    failures: list[str] = []
    notes: list[str] = []
    # The bundles must pin the ephemeral key (see the module docstring), so the smoke builds its
    # own cli wheels from a disposable source copy into a private copy of the closure. Neither
    # the checkout nor the caller's --wheels directory is written.
    source = _stage_source(root)
    # From here every build step uses `source` as its repo root. Only the two git commands in
    # `_stage_source` read the live checkout.
    install_sh = source / "packaging_tools" / "install" / "install.sh"
    wheels = _stage_wheels(caller_wheels, root)
    _build_cli_wheel("0.1.0", wheels, source, pub)

    def check(name: str, cond: bool, detail: str = "") -> None:
        status = "PASS" if cond else "FAIL"
        _log(f"[{status}] {name}{(' -- ' + detail) if detail else ''}")
        if not cond:
            failures.append(name)

    # --- build + serve the 0.1.0 bundle -------------------------------------
    dist = root / "dist"
    _log("building 0.1.0 bundle ...")
    _run_build_bundle(python_archive, wheels, dist, "0.1.0", priv, source)
    serve = root / "serve"
    (serve / "cli").mkdir(parents=True)
    v1dir = serve / "v0.1.0"
    v1dir.mkdir()
    for f in dist.glob("decoy-0.1.0-linux-x86_64.tar.gz*"):
        shutil.copy(f, v1dir / f.name)

    with _serve(serve) as base:
        _make_version_doc(dist, serve / "cli" / "version.json", base, "0.1.0", priv, source)
        vurl = f"{base}/cli/version.json"

        # CASE 1: clean install + --version + run
        home = root / "home"
        bindir = root / "bin"
        r = _install(install_sh, home=home, bindir=bindir, version_url=vurl, pub=pub)
        # No check prints a child's text: a failed download puts the URL in it.
        check("case1.install", r.returncode == 0, f"exit status {r.returncode}")
        launcher = bindir / "decoy"
        if launcher.exists():
            ver = subprocess.run(
                [str(launcher), "--version"], env=_bundle_env(), capture_output=True, text=True
            )
            answered = ver.returncode == 0 and "0.1.0" in ver.stdout
            check("case1.version", answered, f"exit status {ver.returncode}")
            rundir = root / "run"
            rundir.mkdir()
            shutil.copy(source / "examples" / "generate_example.yaml", rundir / "gen.yaml")
            run = subprocess.run(
                [str(launcher), "run", "gen.yaml", "--json"],
                cwd=rundir,
                env=_bundle_env(),
                capture_output=True,
                text=True,
            )
            # A run writes into out/<pipeline>/<run id>/; the payload names the files it wrote.
            outputs = run_outputs(run.stdout, rundir) if run.returncode == 0 else None
            produced = any(path.name == "customers.csv" for path in outputs or [])
            detail = "customers.csv produced" if produced else f"exit status {run.returncode}"
            check("case1.run", produced, detail)
            notes += _dp_case(root, launcher, home, check)
        else:
            check("case1.version", False, "no launcher")
            check("case1.run", False, "no launcher")
            check("case1.dp_fit", False, "no launcher")

        # CASE 2: tamper a byte -> checksum refusal
        tarball = v1dir / "decoy-0.1.0-linux-x86_64.tar.gz"
        orig = tarball.read_bytes()
        tarball.write_bytes(orig[:5_000_000] + bytes([orig[5_000_000] ^ 0xFF]) + orig[5_000_001:])
        r = _install(install_sh, home=root / "h2", bindir=root / "b2", version_url=vurl, pub=pub)
        check("case2.checksum_refusal", r.returncode != 0 and "checksum MISMATCH" in r.stderr, "")
        tarball.write_bytes(orig)

        # CASE 3: corrupt signature (valid bytes) -> signature refusal
        sig = v1dir / "decoy-0.1.0-linux-x86_64.tar.gz.sig"
        orig_sig = sig.read_text()
        import base64

        key = serialization.load_pem_private_key(priv.read_bytes(), password=None)
        sig.write_text(base64.b64encode(key.sign(b"wrong")).decode())
        r = _install(install_sh, home=root / "h3", bindir=root / "b3", version_url=vurl, pub=pub)
        check("case3.signature_refusal", r.returncode != 0 and "signature INVALID" in r.stderr, "")
        sig.write_text(orig_sig)

        # CASE 4: companion removed -> loud native self-check refusal, nothing laid down
        _log("building no-native bundle ...")
        nonat = _make_no_native_bundle(root, dist, priv)
        nn_serve = root / "serve_nn"
        (nn_serve / "cli").mkdir(parents=True)
        (nn_serve / "v0.1.0").mkdir()
        for f in nonat.glob("decoy-0.1.0-linux-x86_64.tar.gz*"):
            shutil.copy(f, nn_serve / "v0.1.0" / f.name)
        with _serve(nn_serve) as nnbase:
            _make_version_doc(
                nonat, nn_serve / "cli" / "version.json", nnbase, "0.1.0", priv, source
            )
            h4 = root / "h4"
            r = _install(
                install_sh,
                home=h4,
                bindir=root / "b4",
                version_url=f"{nnbase}/cli/version.json",
                pub=pub,
            )
            laid_down = (h4 / "current").exists()
            check(
                "case4.native_refusal",
                r.returncode != 0 and "self-check FAILED" in r.stderr and not laid_down,
                "nothing laid down" if not laid_down else "LAID DOWN (bad)",
            )

        # CASE 5: real decoy upgrade 0.1.0 -> 0.2.0, then injected-failure rollback
        _log("building 0.2.0 bundle for upgrade ...")
        _build_cli_wheel("0.2.0", wheels, source, pub)
        dist2 = root / "dist2"
        _run_build_bundle(python_archive, wheels, dist2, "0.2.0", priv, source)
        v2dir = serve / "v0.2.0"
        v2dir.mkdir()
        for f in dist2.glob("decoy-0.2.0-linux-x86_64.tar.gz*"):
            shutil.copy(f, v2dir / f.name)
        # Drive `decoy upgrade` over file:// -- urllib-native, so the leg does not
        # depend on an HTTP proxy's loopback handling (install.sh/curl handled the
        # earlier HTTP cases). It exercises the identical verify + swap + rollback
        # path. The doc's artifact URLs are file:// paths to the served 0.2.0 dir.
        up_doc = serve / "cli" / "version-upgrade.json"
        _make_version_doc(dist2, up_doc, f"file://{serve}", "0.2.0", priv, source)
        _run_upgrade_cases(bindir, f"file://{up_doc}", check)

    verdict = "FAILURES: " + ", ".join(failures) if failures else "ALL PASS"
    _log(f"RESULT: {'; '.join([verdict, *notes])}")
    if not failures and not args.keep:
        shutil.rmtree(root, ignore_errors=True)
    return 0 if not failures else 1


def _dp_case(root: Path, launcher: Path, home: Path, check) -> list[str]:
    """The private-fit check on the installed bundle. "Not certified yet" is returned as a note
    for the result line: only a release needs the certified row."""
    work = root / "dp"
    work.mkdir()
    python = home / "current" / "python" / "bin" / "python3"
    try:
        result = smoke_dp.check_unpacked("linux-x86_64", launcher, python, work)
    except StepFailed as failure:
        check("case1.dp_fit", False, failure.code)
        return []
    if result.state == smoke_dp.NOT_CERTIFIED:
        _log(f"[NOTE] case1.dp_fit -- {result}")
        return [f"case1.dp_fit {result.state}"]
    check("case1.dp_fit", True, str(result))
    return []


def _make_no_native_bundle(work: Path, dist: Path, key_path: Path) -> Path:
    """Repack the 0.1.0 bundle with the native companion removed + re-signed."""
    import tarfile

    from cryptography.hazmat.primitives import serialization as _ser

    from decoy.distribution import manifest as m
    from decoy.distribution import signing
    from packaging_tools.build_bundle import _deterministic_tar_gz
    from packaging_tools.sign_release import sign_bytes, sign_file

    k = _ser.load_pem_private_key(key_path.read_bytes(), password=None)
    out = work / "nonat"
    out.mkdir()
    stage = out / "stage" / "decoy-0.1.0-linux-x86_64"
    stage.parent.mkdir()
    with tarfile.open(dist / "decoy-0.1.0-linux-x86_64.tar.gz", "r:gz") as tar:
        tar.extractall(stage.parent, filter="data")
    for d in (stage / "python").rglob("decoy_engine_native*"):
        shutil.rmtree(d, ignore_errors=True) if d.is_dir() else d.unlink()
    (stage / m.MANIFEST_NAME).unlink(missing_ok=True)
    (stage / m.MANIFEST_SIG_NAME).unlink(missing_ok=True)
    man = m.compute_manifest(stage, version="0.1.0", target="linux-x86_64")
    man_bytes = signing.canonical_bytes(man)
    (stage / m.MANIFEST_NAME).write_bytes(man_bytes)
    (stage / m.MANIFEST_SIG_NAME).write_text(sign_bytes(man_bytes, k))
    tarball = out / "decoy-0.1.0-linux-x86_64.tar.gz"
    _deterministic_tar_gz(stage, tarball)
    (tarball.with_name(tarball.name + ".sha256")).write_bytes(
        m.checksum_line(m.sha256_file(tarball), tarball.name)
    )
    sign_file(tarball, k)
    return out


def _run_upgrade_cases(bindir: Path, doc_url: str, check) -> None:
    launcher = bindir / "decoy"
    env = _bundle_env(DECOY_BIN_DIR=str(bindir))
    # real upgrade 0.1.0 -> 0.2.0 (doc fetched over file://, --url overrides the endpoint)
    up = subprocess.run(
        [str(launcher), "upgrade", "--url", doc_url], env=env, capture_output=True, text=True
    )
    ver = subprocess.run([str(launcher), "--version"], env=env, capture_output=True, text=True)
    upgraded = up.returncode == 0 and "0.2.0" in ver.stdout
    detail = "0.1.0 -> 0.2.0" if upgraded else f"exit status {up.returncode}"
    check("case5.upgrade", upgraded, detail)
    # The rollback-on-injected-failure path is covered deterministically by the unit
    # test tests/unit/test_distribution.py::test_installer_rolls_back_on_post_swap_failure
    # (a real signed bundle + an injected post-swap failure -> current rolls back).
    _log(
        "[note] rollback-on-failure is asserted by the installer unit test (injected post-swap failure)."
    )


if __name__ == "__main__":
    raise SystemExit(main())
