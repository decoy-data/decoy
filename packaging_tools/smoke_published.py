"""Published mode of the release smoke: smoke what a user downloads from the public release.

    python -m packaging_tools.smoke_install --from-published --evidence DIR --target T \\
        [--version-doc FILE] > summary.json

Run it from a checkout of the tagged commit. ``--evidence`` is the evidence directory of the run
that built the release. ``--version-doc`` names a later signed `version.json` with its three
sidecars beside it. Nothing falls back to a local file: the set comes from the release, is
compared with the approved candidate, and only then reaches an installer. The offline install
must fetch nothing. The online install must fetch the channel files, the bundle and the bundle's
signature, and nothing else. Exit 0 all passed, 1 a step failed, 2 usage.
"""

from __future__ import annotations

import argparse
import contextlib
import hashlib
import json
import os
import shlex
import shutil
import subprocess
import sys
import tempfile
import time
from collections.abc import Callable, Iterator, Mapping
from contextlib import AbstractContextManager
from pathlib import Path
from typing import TypeVar

from decoy.distribution import release_identity
from decoy.distribution import targets as targets_mod
from packaging_tools import candidate, channel_document, release_codes, release_net
from packaging_tools._verified_install import StepFailed, err, run_step, verified_install
from packaging_tools.release_evidence import load_evidence
from packaging_tools.smoke_candidate import _Candidate, answers_version, target_problem

REPO_ROOT = Path(__file__).resolve().parents[1]
# The flags of the other two modes, refused so that a mixed command line runs neither.
_REFUSED = ("--from-dist", "--candidate", "--pubkey", "--python-archive", "--wheels")
_DOCUMENT = candidate.VERSION_DOCUMENT
_SIG, _SSHSIG, _ = candidate.SIDECARS
Serve = Callable[[Path], AbstractContextManager[str]]
_T = TypeVar("_T")


def recorder_script(real: str, names: Mapping[str, str], record: Path) -> str:
    """A `curl` that appends the name of an expected URL, or ``other``, to ``record`` and then
    runs ``real``. Only the one call form `install.sh` makes is named."""
    cases = "".join(
        f"    {shlex.quote(url)}) name={shlex.quote(n)} ;;\n" for url, n in names.items()
    )
    return (
        "#!/bin/sh\n"
        "name=other\n"
        'if [ "$#" = 4 ] && [ "$1" = -LsSf ] && [ "$3" = -o ]; then\n'
        f'  case "$2" in\n{cases}  esac\n'
        "fi\n"
        f"printf '%s\\n' \"$name\" >> {shlex.quote(str(record))}\n"
        f'exec {shlex.quote(real)} "$@"\n'
    )


def downloads_expected(seen: set[str], bundle: str) -> bool:
    """True when the online installer asked for the document, its signature, the bundle and the
    bundle signature of one route: ``.sig``, or ``.sshsig`` together with the document's own."""
    always = {_DOCUMENT, _DOCUMENT + _SIG, bundle}
    return seen in (always | {bundle + _SIG}, always | {_DOCUMENT + _SSHSIG, bundle + _SSHSIG})


def _checked(call: Callable[[], _T], fallback: str) -> _T:
    """``call()``, with a refusal of a release reader as a failed step under its own code."""
    try:
        return call()
    except (OSError, ValueError) as exc:
        code = release_codes.registered(str(exc)) or fallback
    raise StepFailed(code)


def _head() -> str:
    run = subprocess.run(
        ["git", "-C", str(REPO_ROOT), "rev-parse", "HEAD"], capture_output=True, text=True
    )
    return run.stdout.strip() if run.returncode == 0 else ""


class _Published(_Candidate):
    """One published run: the candidate steps, on a set this run downloaded itself."""

    def __init__(self, args: argparse.Namespace, root: Path, serve: Serve) -> None:
        dist = root / "published"
        super().__init__(
            argparse.Namespace(
                from_dist=dist,
                candidate=dist / candidate.CANDIDATE_NAME,
                pubkey=root / "release-key.pub.pem",
                target=args.target,
            ),
            root,
        )
        self.evidence_dir = Path(args.evidence)
        self.later = Path(args.version_doc) if args.version_doc else None
        self.serve = serve
        self.curl = shutil.which("curl") or ""
        self.release_version = ""
        self.channel: Mapping[str, bytes] = {}
        self.candidate_sha256 = ""
        self._shim: Path | None = None

    def published_set(self) -> None:
        evidence = _checked(lambda: load_evidence(self.evidence_dir), "smoke_published_mismatch")
        self.release_version = evidence.version
        if _head() != evidence.identity.cli_sha:
            raise StepFailed("smoke_checkout_mismatch")
        names = set(
            candidate.expected_release_set(self.release_version, candidate.release_targets())
        )
        if release_net.asset_names(self.release_version) != names:
            raise StepFailed("smoke_published_mismatch")
        self.dist.mkdir()
        for name in sorted(names):
            data = release_net.get(
                release_identity.artifact_url(self.release_version, name),
                hosts=release_net.ASSET_HOSTS,
                limit=release_net.ASSET_LIMIT,
            )
            if data is None:
                raise StepFailed("smoke_download_failed")
            (self.dist / name).write_bytes(data)
        _checked(
            lambda: candidate.verify_release_set(self.dist, expected=evidence.expectations()),
            "smoke_published_mismatch",
        )
        if (self.dist / candidate.CANDIDATE_NAME).read_bytes() != evidence.candidate:
            raise StepFailed("smoke_published_mismatch")
        # `record_smoke` holds its `candidate.json` to these bytes.
        self.candidate_sha256 = hashlib.sha256(evidence.candidate).hexdigest()
        self.pubkey_path.write_text(candidate.committed_pins().main_pem, encoding="utf-8")

    def channel_document(self) -> None:
        sealed = (self.dist / _DOCUMENT).read_bytes()
        directory = self.dist if self.later is None else self.later.parent
        self.channel = _checked(
            lambda: channel_document.check_channel_files(directory, sealed=sealed),
            "channel_document_mismatch",
        ).files

    def check_freshness(self, payload: dict) -> None:
        # A later document was checked for freshness by `channel_document`; the sealed one
        # expires 30 days after the tag.
        if self.later is None:
            super().check_freshness(payload)

    def _env(self, **extra: str) -> dict:
        env = super()._env(**extra)
        # A curl configuration of the caller's could add a transfer that is not recorded.
        env.pop("CURL_HOME", None)
        if self._shim is not None:
            env["PATH"] = f"{self._shim}{os.pathsep}{env.get('PATH', os.defpath)}"
            # A caller's ZDOTDIR would otherwise receive a PATH line that names the temp root.
            env["DECOY_NO_MODIFY_PATH"] = "1"
        return env

    @contextlib.contextmanager
    def _recording(self, leg: str, names: Mapping[str, str]) -> Iterator[Path]:
        """Put the recording `curl` first on the installer's ``PATH``; yield its record."""
        work = self._workdir(f"curl-{leg}")
        record = work / "record"
        record.touch()
        shim = work / "curl"
        shim.write_text(recorder_script(self.curl, names, record), encoding="utf-8")
        shim.chmod(0o700)
        self._shim = work
        try:
            yield record
        finally:
            self._shim = None

    def install(self) -> None:
        with self._recording("offline", {}) as record:
            super().install()
        if record.read_text(encoding="utf-8"):
            raise StepFailed("smoke_install_failed")

    def online_install(self) -> None:
        """A second clean home, installed by the set's own `install.sh` from the channel bytes
        that were checked. The installer downloads the bundle itself."""
        served = self._workdir("channel")
        for name, data in self.channel.items():
            (served / name).write_bytes(data)
        bundle = targets_mod.bundle_name(self.release_version, self.target)
        asset = release_identity.artifact_url(self.release_version, bundle)
        home = self.root / "online"
        with self.serve(served) as base:
            url = f"{base}/{_DOCUMENT}"
            names = {url + suffix: _DOCUMENT + suffix for suffix in ("", _SIG, _SSHSIG)}
            names |= {asset + suffix: bundle + suffix for suffix in ("", _SIG, _SSHSIG)}
            with self._recording("online", names) as record:
                env = self._env(DECOY_VERSION_URL=url)
                env.update(
                    DECOY_HOME=str(home / "home"),
                    DECOY_BIN_DIR=str(home / "bin"),
                    HOME=str(home / "user"),
                )
                # The loopback host must not go to a proxy of the caller's.
                for key in ("no_proxy", "NO_PROXY"):
                    env[key] = ",".join(filter(None, (env.get(key), "127.0.0.1")))
                run = subprocess.run(
                    ["sh", str(self.copy / "install.sh")],
                    cwd=self.root,
                    env=env,
                    capture_output=True,
                    text=True,
                )
        if run.returncode != 0:
            err(f"installer: exit status {run.returncode}")
            raise StepFailed("smoke_online_install_failed")
        if not downloads_expected(set(record.read_text(encoding="utf-8").split()), bundle):
            raise StepFailed("smoke_online_install_failed")
        # An installer that exits 0 without laying anything down installed nothing.
        launcher = None
        with contextlib.suppress(StepFailed):
            launcher = self._executable("online", "bin", "decoy")
        if launcher is None:
            raise StepFailed("smoke_online_install_failed")
        answer = subprocess.run(
            [str(launcher), "--version"], cwd=self.root, env=env, capture_output=True, text=True
        )
        if not answers_version(answer, self.release_version):
            raise StepFailed("smoke_online_install_failed")


def _usage_problem(args: argparse.Namespace, host: str | None) -> str | None:
    for flag in _REFUSED:
        if getattr(args, flag[2:].replace("-", "_")) is not None:
            return f"{flag} does not belong to the published smoke"
    if args.keep:
        return "--keep is refused: the temp root holds the throwaway secret"
    if "DECOY_RELEASE_PUBKEY_FILE" in os.environ:
        return "DECOY_RELEASE_PUBKEY_FILE is set; the published smoke trusts only the pinned keys"
    if not (args.evidence and args.target):
        return "the published smoke needs --evidence and --target"
    problem = target_problem(args.target, host)
    if problem:
        return problem
    if not Path(args.evidence).is_dir():
        return "--evidence must be a directory"
    if args.version_doc is not None:
        document = Path(args.version_doc)
        if document.name != _DOCUMENT or not document.is_file():
            return f"--version-doc must be a file named {_DOCUMENT}"
    if shutil.which("curl") is None:
        return "the published smoke needs curl on PATH"
    return None


def _run(run: _Published, steps: dict[str, str]) -> None:
    first = candidate.PUBLISHED_FIRST_STEPS
    with verified_install(run, steps, first=first) as installed:
        # `cleanup`, the last step, is decided after the root is removed.
        done = len(first) + len(candidate.INSTALL_STEPS)
        if installed:
            all(run_step(run, step, steps) for step in candidate.PUBLISHED_STEPS[done:-1])


def published_main(argv: list[str], *, serve: Serve) -> int:
    """``serve`` is the loopback server of the smoke harness: it takes a directory and yields
    the URL it answers on."""
    from decoy.distribution.targets import detect_target

    ap = argparse.ArgumentParser(prog="smoke_install (published mode)", allow_abbrev=False)
    ap.add_argument("--from-published", action="store_true", required=True)
    ap.add_argument("--evidence", help="the evidence directory of the run that built the release")
    ap.add_argument("--target", help="this host's platform tag")
    ap.add_argument("--version-doc", help="a later signed version.json, sidecars beside it")
    ap.add_argument("--keep", action="store_true", help=argparse.SUPPRESS)
    for flag in _REFUSED:
        ap.add_argument(flag, help=argparse.SUPPRESS)
    try:
        args = ap.parse_args(argv)
    except SystemExit as exc:
        return exc.code if isinstance(exc.code, int) else 2
    problem = _usage_problem(args, detect_target())
    if problem:
        err(f"usage: {problem}")
        return 2
    started = time.monotonic()
    steps: dict[str, str] = {}
    run = _Published(args, Path(tempfile.mkdtemp(prefix="decoy-smoke-")), serve)
    # stdout holds the summary and nothing else.
    with contextlib.redirect_stdout(sys.stderr):
        _run(run, steps)
    summary = {
        "schema": candidate.SUMMARY_SCHEMA,
        "platform": args.target,
        "cli_version": run.record.get("cli_version", ""),
        "engine_version": run.engine_version,
        "sha256sums_sha256": run.record.get("sha256sums_sha256", ""),
        "steps": steps,
        "seconds": round(time.monotonic() - started, 1),
        "source": "published",
    }
    if run.candidate_sha256:
        summary["candidate_sha256"] = run.candidate_sha256
    if run.channel:
        summary["channel_sha256"] = hashlib.sha256(run.channel[_DOCUMENT]).hexdigest()
    print(json.dumps(summary, sort_keys=True))
    green = set(steps) == set(candidate.PUBLISHED_STEPS) and set(steps.values()) == {"pass"}
    return 0 if green else 1
