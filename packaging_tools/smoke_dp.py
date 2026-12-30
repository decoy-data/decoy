"""The release check that a differentially private fit runs in the finished bundle.

`decoy fit --epsilon` works only when the engine holds the fingerprint of the bundle's package set.
A version that moves after the engine release that certified it makes the fit refuse, so this check
compares the bundle's own fingerprint with the engine's certified rows and then runs one small fit
through the bundle's launcher. The two answers must agree.

- `linux-x86_64`: a certified row and a written DP snapshot are `CERTIFIED`. No row, and a fit
  that refuses with `dp_stack_uncertified`, is `NOT_CERTIFIED`: a result of its own, which each
  caller judges. The candidate and published smokes fail on it with `smoke_dp_not_certified`.
  The build smoke reports it and goes on, because no row exists before the engine release.
- `linux-aarch64` and `macos-arm64`: the fit must exit 3 with `dp_platform_uncertified`.

Everything else is `smoke_dp_fit_failed`, in every mode.

Check one unpacked stage or bundle by the release rule ("not certified yet" fails):

    python -m packaging_tools.smoke_dp --stage DIR --target linux-x86_64

Exit 0 passed, 1 failed (the code is on stderr), 2 usage. DIR is not changed.
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
import tempfile
from collections.abc import Callable
from pathlib import Path
from typing import Any, NamedTuple

from packaging_tools._verified_install import StepFailed, err, installed_env

CERTIFIED = "certified"
NOT_CERTIFIED = "not certified yet"
PLATFORM_REFUSED = "refused on this platform, as expected"
# The one target the engine certifies (`dp_provenance.CERTIFIED_PLATFORM`).
CERTIFIED_TARGET = "linux-x86_64"
_REFUSED_EXIT = 3
_FINGERPRINT = re.compile(r"[0-9a-f]{64}")
_ROWS = 200
# GEN-05 of `docs/qa/cli-v1-checklist.md`, on a synthetic input.
_EPSILON, _DELTA = "1", "1e-6"
_FIT = ("--epsilon", _EPSILON, "--delta", _DELTA, "--dp-text", "note", "--dp-allow-omit")
_DP_SCHEMA = re.compile(r"dps-marginal/v[0-9]+")
# Runs inside the bundle: its installed package set against the rows its own engine carries.
_MEASURE = (
    "import json\n"
    "from decoy_engine.quality.dp_certified_stacks import CERTIFIED_ROWS\n"
    "from decoy_engine.quality.dp_provenance import current_provenance\n"
    "p = current_provenance()\n"
    "certified = p.fingerprint in CERTIFIED_ROWS.get(p.cpython, ())\n"
    "print(json.dumps({'fingerprint': p.fingerprint, 'certified': certified}))"
)
Run = Callable[..., subprocess.CompletedProcess]


class DpResult(NamedTuple):
    state: str
    #: the bundle's package-set fingerprint; empty where no row can exist
    fingerprint: str = ""

    def __str__(self) -> str:
        return f"{self.state}, fingerprint {self.fingerprint}" if self.fingerprint else self.state


def check_dp_fit(target: str, work: Path, *, decoy: Run, slot_run: Run) -> DpResult:
    """Run the check in the empty folder ``work``. ``decoy`` runs the bundle's launcher and
    ``slot_run`` its interpreter; both take the arguments and a ``cwd``."""
    rows = "".join(f"{n},{('red', 'green', 'blue')[n % 3]}\n" for n in range(_ROWS))
    (work / "input.csv").write_text("id,note\n" + rows, encoding="utf-8")
    snapshot = work / "dp.snapshot.json"
    fit = decoy("fit", "input.csv", "--has-header", *_FIT, "-o", str(snapshot), "--json", cwd=work)
    if target != CERTIFIED_TARGET:
        _require_refusal(fit, "dp_platform_uncertified", snapshot)
        return DpResult(PLATFORM_REFUSED)
    fingerprint, certified = _measure(slot_run("-c", _MEASURE, cwd=work))
    if not certified:
        _require_refusal(fit, "dp_stack_uncertified", snapshot)
        return DpResult(NOT_CERTIFIED, fingerprint)
    if fit.returncode != 0 or _snapshot_fingerprint(snapshot) != fingerprint:
        raise StepFailed("smoke_dp_fit_failed")
    return DpResult(CERTIFIED, fingerprint)


def require_release_result(result: DpResult) -> None:
    """The release rule: a bundle with no certified row must not ship."""
    err(f"dp_fit: {result}")
    if result.state == NOT_CERTIFIED:
        raise StepFailed("smoke_dp_not_certified")


def check_unpacked(target: str, launcher: Path, python: Path, work: Path) -> DpResult:
    """`check_dp_fit` on a bundle that no `VerifiedInstall` laid down."""
    env = installed_env(HOME=str(work))

    def runner(*head: str) -> Run:
        def run(*args: str, cwd: Path) -> subprocess.CompletedProcess:
            try:
                return subprocess.run(
                    [*head, *args],
                    cwd=cwd,
                    env=env,
                    capture_output=True,
                    encoding="utf-8",
                    check=False,
                )
            # A launcher or interpreter that cannot start, or output that is not UTF-8.
            except (OSError, UnicodeDecodeError):
                raise StepFailed("smoke_dp_fit_failed") from None

        return run

    return check_dp_fit(
        target, work, decoy=runner(str(launcher)), slot_run=runner(str(python), "-I", "-B")
    )


def _object(text: str) -> dict[str, Any]:
    try:
        payload = json.loads(text)
    except ValueError:
        payload = None
    if not isinstance(payload, dict):
        raise StepFailed("smoke_dp_fit_failed")
    return payload


def _measure(run: subprocess.CompletedProcess) -> tuple[str, bool]:
    if run.returncode != 0:
        raise StepFailed("smoke_dp_fit_failed")
    answer = _object(run.stdout)
    fingerprint, certified = answer.get("fingerprint"), answer.get("certified")
    # The fingerprint is printed, so it has to be one.
    if not isinstance(fingerprint, str) or not _FINGERPRINT.fullmatch(fingerprint):
        raise StepFailed("smoke_dp_fit_failed")
    if not isinstance(certified, bool):
        raise StepFailed("smoke_dp_fit_failed")
    return fingerprint, certified


def _require_refusal(fit: subprocess.CompletedProcess, code: str, snapshot: Path) -> None:
    refused = fit.returncode == _REFUSED_EXIT and _object(fit.stdout).get("code") == code
    if not refused or snapshot.exists():
        raise StepFailed("smoke_dp_fit_failed")


def _within(total: object, asked: str) -> bool:
    """True for a JSON number above zero and at most the budget that was asked for."""
    return type(total) in (int, float) and 0 < total <= float(asked)  # type: ignore[operator]


def _snapshot_fingerprint(snapshot: Path) -> str:
    """The package-set fingerprint the written file records, or "" when the file is not a private
    release of the one declared column within the budget that was asked for."""
    if not snapshot.is_file():
        raise StepFailed("smoke_dp_fit_failed")
    try:
        written = _object(snapshot.read_text(encoding="utf-8"))
        dp = written["dp"]
        private = (
            _DP_SCHEMA.fullmatch(dp["schema"]) is not None
            and _within(dp["epsilon_total"], _EPSILON)
            and _within(dp["delta_total"], _DELTA)
            and list(written["columns"]) == ["note"]
            and written["columns"]["note"]["kind"] == "categorical"
        )
        recorded = dp["provenance"]["fingerprint"]
    except (AttributeError, KeyError, TypeError, UnicodeDecodeError):
        return ""
    return recorded if private and isinstance(recorded, str) else ""


def main(argv: list[str] | None = None) -> int:
    from decoy.distribution.targets import detect_target
    from packaging_tools.smoke_candidate import target_problem

    ap = argparse.ArgumentParser(prog="smoke_dp")
    ap.add_argument("--stage", required=True, type=Path, help="the unpacked stage or bundle")
    ap.add_argument("--target", required=True, help="this host's platform tag")
    args = ap.parse_args(argv)
    stage = args.stage.resolve()
    launcher, python = stage / "decoy", stage / "python" / "bin" / "python3"
    problem = target_problem(args.target, detect_target())
    if problem is None and not (launcher.is_file() and python.is_file()):
        problem = "--stage must be an unpacked bundle with its launcher and its Python"
    if problem:
        err(f"usage: {problem}")
        return 2
    try:
        with tempfile.TemporaryDirectory(prefix="decoy-smoke-dp-") as work:
            require_release_result(check_unpacked(args.target, launcher, python, Path(work)))
    except StepFailed as failure:
        err(f"dp_fit: FAIL {failure.code}")
        return 1
    err("dp_fit: pass")
    return 0


if __name__ == "__main__":
    sys.exit(main())
