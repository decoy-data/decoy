"""Candidate mode of the release smoke: smoke a signed release candidate on this host.

`smoke_install.main` dispatches here for `--from-dist`; its docstring holds the usage. The
published mode (`smoke_published`) reuses `_Candidate`'s steps.
"""

from __future__ import annotations

import argparse
import json
import os
import secrets
import shutil
import subprocess
import tempfile
import time
from pathlib import Path

from packaging_tools._verified_install import (
    StepFailed,
    VerifiedInstall,
    run_step,
    verified_install,
)
from packaging_tools._verified_install import (
    err as _err,
)
from packaging_tools.candidate import is_release_version
from packaging_tools.sign_release import pem_body as _pem_body
from packaging_tools.smoke_extras import ExtraChecks, run_outputs

NATIVE_PIPELINE = Path(__file__).resolve().parent / "smoke" / "native.yaml"


def target_problem(target: str, host: str | None) -> str | None:
    """Why this host cannot smoke ``target``, or None. Both signed-set modes use it."""
    from decoy.distribution.targets import SUPPORTED_TARGETS
    from packaging_tools.candidate import GATED_TARGETS

    if target in GATED_TARGETS:
        return f"{target}: {GATED_TARGETS[target]}"
    if target not in SUPPORTED_TARGETS:
        return f"{target}: not a supported target ({', '.join(SUPPORTED_TARGETS)})"
    if target != host:
        return f"--target {target} does not match this host ({host or 'unsupported'})"
    return None


def _usage_problem(args: argparse.Namespace, host: str | None) -> str | None:
    if args.keep:
        return "--keep is refused in candidate mode: the temp root holds the throwaway secret"
    if "DECOY_RELEASE_PUBKEY_FILE" in os.environ:
        return "DECOY_RELEASE_PUBKEY_FILE is set; candidate mode trusts only the pinned keys"
    if args.python_archive or args.wheels:
        return "--python-archive and --wheels belong to the build smoke, not candidate mode"
    if not (args.from_dist and args.candidate and args.pubkey and args.target):
        return "candidate mode needs --from-dist, --candidate, --pubkey and --target"
    problem = target_problem(args.target, host)
    if problem:
        return problem
    if not Path(args.from_dist).is_dir() or not Path(args.pubkey).is_file():
        return "--from-dist must be a directory and --pubkey a file"
    return None


def native_route_ok(stdout: str) -> bool:
    """`decoy run --json` took the compiled kernel; `applicable` alone is not enough."""
    try:
        payload = json.loads(stdout)
    except ValueError:
        return False
    route = payload.get("native_route") if isinstance(payload, dict) else None
    return isinstance(route, dict) and route.get("state") == "native"


def answers_version(run: subprocess.CompletedProcess, version: str) -> bool:
    """True when `decoy --version` succeeded and named ``version``."""
    return run.returncode == 0 and run.stdout.strip() == f"decoy {version}"


class _Candidate(VerifiedInstall, ExtraChecks):
    """One candidate-mode run: the verified install plus the steps that exercise it."""

    def __init__(self, args: argparse.Namespace, root: Path) -> None:
        super().__init__(
            dist=Path(args.from_dist),
            candidate_path=Path(args.candidate),
            pubkey_path=Path(args.pubkey),
            target=args.target,
            root=root,
        )
        self.engine_version = ""

    # The rest of `candidate.SMOKE_STEPS` after `INSTALL_STEPS`; the run stops at the first failure.
    def bundle_key(self) -> None:
        pem = self._bundle_python(
            "import sys\n"
            "from decoy.distribution import release_key\n"
            "sys.stdout.write(release_key.pinned_public_pem())"
        )
        if pem is None or _pem_body(pem) != _pem_body(self.pub_pem):
            raise StepFailed("smoke_placeholder_key")
        engine = self._bundle_python("import decoy_engine; print(decoy_engine.__version__)")
        # The summary repeats the version, so it comes from the approved tag and the child's
        # answer only has to agree with it.
        approved = self.record["engine_tag"]
        said = (engine or "").strip()
        if f"v{said}" != approved or not is_release_version(said):
            raise StepFailed("smoke_engine_version")
        self.engine_version = approved.removeprefix("v")

    def version(self) -> None:
        run = self._decoy("--version")
        if not answers_version(run, self.record["cli_version"]):
            raise StepFailed("smoke_version_mismatch")

    def doctor(self) -> None:
        run = self._decoy("doctor", "--json")
        try:
            ok = run.returncode == 0 and isinstance(json.loads(run.stdout), dict)
        except ValueError:
            ok = False
        if not ok:
            raise StepFailed("smoke_doctor_failed")

    def native(self) -> None:
        work = self._workdir("native")
        shutil.copyfile(NATIVE_PIPELINE, work / "native.yaml")
        rows = [
            f"{n},note-{n},code-{n},user{n}@example.invalid,{('bronze', 'silver', 'gold')[n % 3]},"
            f"2024-{n % 12 + 1:02d}-15,house-{n % 4},region-{n % 3}"
            for n in range(1, 25)
        ]
        header = "id,note,code,email,tier,opened,household,region"
        (work / "input.csv").write_text("\n".join([header, *rows]) + "\n", encoding="utf-8")
        secret = self.root / "mask-secret"
        fd = os.open(secret, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(secrets.token_hex(32))
        run = self._decoy(
            "run", "native.yaml", "--native", "--json", "--mask-secret", f"file:{secret}", cwd=work
        )
        if run.returncode != 0 or not native_route_ok(run.stdout):
            raise StepFailed("smoke_native_route")
        if run_outputs(run.stdout, work) is None:
            raise StepFailed("smoke_native_route")

    def template(self) -> None:
        work = self._workdir("template")
        shown = self._decoy("show", "template", "minimal", "--yaml")
        if shown.returncode != 0:
            raise StepFailed("smoke_template_failed")
        (work / "pipeline.yaml").write_text(shown.stdout, encoding="utf-8")
        rows = [
            f"first-{n},last-{n},user{n}@example.invalid,000-00-{n:04d},active"
            for n in range(1, 13)
        ]
        header = "first_name,last_name,email,ssn,account_status"
        (work / "input.csv").write_text("\n".join([header, *rows]) + "\n", encoding="utf-8")
        run = self._decoy("run", "pipeline.yaml", "--json", cwd=work)
        if run.returncode != 0 or run_outputs(run.stdout, work) is None:
            raise StepFailed("smoke_template_failed")

    def _workdir(self, name: str) -> Path:
        path = self.root / name
        path.mkdir()
        return path


def candidate_main(argv: list[str]) -> int:
    from decoy.distribution.targets import detect_target
    from packaging_tools.candidate import INSTALL_STEPS, SMOKE_STEPS, SUMMARY_SCHEMA

    ap = argparse.ArgumentParser(prog="smoke_install (candidate mode)")
    ap.add_argument("--from-dist", help="the signed candidate set (read only)")
    ap.add_argument("--candidate", help="candidate.json beside the set")
    ap.add_argument("--pubkey", help="the release public key PEM")
    ap.add_argument("--target", help="this host's platform tag")
    ap.add_argument("--keep", action="store_true", help=argparse.SUPPRESS)
    for flag in ("--python-archive", "--wheels"):
        ap.add_argument(flag, help=argparse.SUPPRESS)
    try:
        args = ap.parse_args(argv)
    except SystemExit as exc:
        return exc.code if isinstance(exc.code, int) else 2
    problem = _usage_problem(args, detect_target())
    if problem:
        _err(f"usage: {problem}")
        return 2
    started = time.monotonic()
    steps: dict[str, str] = {}
    root = Path(tempfile.mkdtemp(prefix="decoy-smoke-"))
    run = _Candidate(args, root)
    with verified_install(run, steps) as installed:
        # The last step, cleanup, is decided after the root is removed.
        rest = SMOKE_STEPS[len(INSTALL_STEPS) : -1]
        if installed:
            all(run_step(run, step, steps) for step in rest)
    summary = {
        "schema": SUMMARY_SCHEMA,
        "platform": args.target,
        "cli_version": run.record.get("cli_version", ""),
        "engine_version": run.engine_version,
        "sha256sums_sha256": run.record.get("sha256sums_sha256", ""),
        "steps": steps,
        "seconds": round(time.monotonic() - started, 1),
    }
    print(json.dumps(summary, sort_keys=True))
    green = set(steps) == set(SMOKE_STEPS) and set(steps.values()) == {"pass"}
    return 0 if green else 1
