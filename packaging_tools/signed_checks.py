"""The three candidate checks that need a signed version document: INST-07, INST-09, INST-15.

Run from the repository root, on the host the bundles are for (linux-x86_64, linux-aarch64 or
macos-arm64), with the two signed bundles and their ``.sig`` files:

    python -m packaging_tools.signed_checks inst07 --previous OLD.tar.gz --bundle NEW.tar.gz

The inputs must be signed by the committed release key. ``--pubkey`` names another key for the
bundle and ``--previous-pubkey`` one for the earlier bundle (a key that was rotated out). The run
installs copies that pin a throwaway key; see `packaging_tools._test_channel`. It writes a record
file and exits 0 on pass, 1 on fail, 2 when it could not start. ``--fault`` breaks the version
document on purpose: the check must then fail.
"""

from __future__ import annotations

import argparse
import contextlib
import datetime as dt
import json
import signal
import subprocess
import sys
import tempfile
from collections.abc import Callable, Iterator
from pathlib import Path

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from decoy.distribution import layout, release_key, signing, targets, trust_state
from decoy.distribution import version_document as vd
from packaging_tools import sign_release
from packaging_tools._test_channel import Bundle, Endpoint, Machine, Ran, Unusable, retrust

RECORD_SCHEMA = "decoy-signed-check/v1"
RECORD_NOTE = "Ran on test copies that pin a throwaway key. Not a release, not publishable."
# A version no release has: it is announced and never served.
ANNOUNCED_ONLY = "99.0.0"
_NOTICE = "a newer version is available"
_NOTICE_HEADERS = {"host", "user-agent", "accept-encoding", "connection"}
_SEEDED_SERIAL = 1000

FAULTS = ("bad-signature", "expired", "old-serial", "withdrawn", "not-withdrawn")


class CheckFailed(Exception):
    pass


class Session:
    """One check: the test copies, the endpoint, the faults and the steps taken so far."""

    def __init__(
        self,
        root: Path,
        endpoint: Endpoint,
        key: Ed25519PrivateKey,
        previous: Bundle,
        bundle: Bundle,
        fault: str | None,
        steps: list[dict[str, str]],
    ) -> None:
        self.root, self.endpoint, self.key = root, endpoint, key
        self.previous, self.bundle = previous, bundle
        self.fault, self.steps = fault, steps

    def expect(self, name: str, passed: bool, detail: str = "") -> None:
        result = "pass" if passed else "fail"
        self.steps.append({"name": name, "result": result, "detail": "" if passed else detail})
        print(f"signed-check: {name}: {result}", flush=True)
        if not passed:
            print(f"signed-check:   {detail}", file=sys.stderr, flush=True)
            raise CheckFailed(name)

    def publish(
        self,
        latest: str,
        serial: int,
        *,
        bundles: tuple[Bundle, ...] = (),
        yanked: tuple[str, ...] = (),
    ) -> None:
        """Serve a document, broken as ``--fault`` says."""
        if self.fault == "withdrawn":
            yanked = (*yanked, latest)
        signer = Ed25519PrivateKey.generate() if self.fault == "bad-signature" else self.key
        self.endpoint.publish(
            signer,
            latest=latest,
            serial=serial,
            bundles=bundles,
            yanked=yanked,
            expired=self.fault == "expired",
        )

    def installed(self, name: str, bundle: Bundle) -> Machine:
        """A new clean home with ``bundle`` installed by the installer."""
        machine = Machine(self.root / name, self.endpoint)
        ran = machine.install(bundle, sign_release.public_key_pem(self.key))
        self.expect(f"{name}: install {bundle.version}", ran.code == 0, _shown(ran))
        self.active(machine, f"{name}: installed version", bundle.version)
        if self.fault == "old-serial":
            trust_state.write_trust_state(
                machine.home,
                trust_state.NO_ROTATION,
                latest=bundle.version,
                document_serial=_SEEDED_SERIAL,
            )
        return machine

    def active(self, machine: Machine, step: str, version: str) -> None:
        ran = machine.decoy("--version", DECOY_NO_UPDATE_CHECK="1")
        live = layout.read_current_version(machine.home)
        reported = ran.out.split()
        self.expect(
            step,
            ran.code == 0 and live == version and version in reported,
            f"wanted {version}, live {live}, {_shown(ran)}",
        )


def _shown(ran: Ran) -> str:
    return f"exit {ran.code}: {(ran.err or ran.out).strip()[-600:]}"


def inst07(session: Session) -> None:
    """Upgrade from the earlier bundle, pin back with no endpoint, upgrade again."""
    old, new = session.previous, session.bundle
    machine = session.installed("upgrade", old)
    session.publish(new.version, 10, bundles=(new,))
    ran = machine.decoy("upgrade")
    session.expect("upgrade to the candidate", ran.code == 0, _shown(ran))
    session.active(machine, "candidate is active", new.version)

    session.endpoint.stop()
    try:
        ran = machine.decoy("upgrade", "--version", old.version)
    finally:
        session.endpoint.start()
    session.expect("pin back with the endpoint off", ran.code == 0, _shown(ran))
    session.active(machine, "earlier version is active", old.version)

    session.publish(new.version, 11, bundles=(new,))
    ran = machine.decoy("upgrade")
    session.expect("upgrade to the candidate again", ran.code == 0, _shown(ran))
    session.active(machine, "candidate is active again", new.version)


def inst09(session: Session) -> None:
    """A withdrawn version is refused before any download; the control document installs it."""
    old, new = session.previous, session.bundle
    machine = session.installed("withdrawn", new)
    listed = () if session.fault == "not-withdrawn" else (old.version,)
    session.publish(new.version, 10, bundles=(old, new), yanked=listed)
    slot, asked = layout.read_current_slot(machine.home), len(session.endpoint.requests)
    ran = machine.decoy("upgrade", "--version", old.version, "--json")
    code = _error_code(ran)
    session.expect(
        "withdrawn version is refused",
        ran.code == 3 and code == "upgrade_install_failed",
        f"exit {ran.code}, code {code}",
    )
    session.expect(
        "no bundle was asked for", session.endpoint.artifacts_asked(asked) == [], "a fetch ran"
    )
    session.expect(
        "runtime is unchanged", layout.read_current_slot(machine.home) == slot, "slot moved"
    )

    session.publish(new.version, 11, bundles=(old, new))
    asked = len(session.endpoint.requests)
    ran = machine.decoy("upgrade", "--version", old.version)
    session.expect("control: the same version installs", ran.code == 0, _shown(ran))
    session.expect(
        "control: the bundle was asked for",
        bool(session.endpoint.artifacts_asked(asked)),
        "no fetch",
    )
    session.active(machine, "control: earlier version is active", old.version)


def _error_code(ran: Ran) -> str | None:
    try:
        return json.loads(ran.out).get("code")
    except (ValueError, AttributeError):
        return None


def _notices(ran: Ran) -> list[str]:
    return [line for line in ran.err.splitlines() if _NOTICE in line]


def _forget_last_check(machine: Machine) -> None:
    (layout.cache_dir(machine.home) / "update-check.json").unlink(missing_ok=True)


def _announce(session: Session, machine: Machine, running: str, latest: str, cell: str) -> None:
    """One interactive start with no recent check: one notice on stderr, one bare request."""
    _forget_last_check(machine)
    asked = len(session.endpoint.requests)
    ran = machine.decoy("info", terminal=True)
    lines = _notices(ran)
    session.expect(
        f"{cell}: one notice on stderr",
        ran.code == 0
        and len(lines) == 1
        and f"{running} -> {latest}" in lines[0]
        and _NOTICE not in ran.out,
        _shown(ran),
    )
    requests = session.endpoint.requests[asked:]
    session.expect(
        f"{cell}: the request carries nothing else",
        len(requests) == 1
        and requests[0][0] == "/cli/version.json"
        and {name.lower() for name in requests[0][1]} <= _NOTICE_HEADERS
        and requests[0][1].get("User-Agent") == "decoy-update-check",
        repr(requests),
    )


def inst15(session: Session) -> None:
    """The notice and its two switches on the candidate, then the earlier version takes it."""
    old, new = session.previous, session.bundle
    machine = session.installed("notice", new)
    session.publish(ANNOUNCED_ONLY, 10)
    _announce(session, machine, new.version, ANNOUNCED_ONLY, "candidate")
    for cell, args, extra in (
        ("--no-update-check", ("--no-update-check", "info"), {}),
        ("DECOY_NO_UPDATE_CHECK=1", ("info",), {"DECOY_NO_UPDATE_CHECK": "1"}),
    ):
        _forget_last_check(machine)
        asked = len(session.endpoint.requests)
        ran = machine.decoy(*args, terminal=True, **extra)
        session.expect(
            f"{cell}: no notice and no request",
            ran.code == 0 and not _notices(ran) and len(session.endpoint.requests) == asked,
            _shown(ran),
        )

    taker = session.installed("take", old)
    session.publish(new.version, 10, bundles=(new,))
    _announce(session, taker, old.version, new.version, "earlier version")
    ran = taker.decoy("upgrade", terminal=True)
    session.expect("upgrade in a terminal", ran.code == 0, _shown(ran))
    session.active(taker, "the announced version is active", new.version)


CHECKS: dict[str, tuple[str, Callable[[Session], None], tuple[str, ...]]] = {
    "inst07": ("INST-07", inst07, ("bad-signature", "expired", "old-serial", "withdrawn")),
    "inst09": ("INST-09", inst09, ("bad-signature", "expired", "old-serial", "not-withdrawn")),
    "inst15": ("INST-15", inst15, ("bad-signature", "expired", "old-serial", "withdrawn")),
}


@contextlib.contextmanager
def run_folder() -> Iterator[Path]:
    """A private folder that also takes every temp file of this process, removed on any exit:
    success, failure, Ctrl-C, SIGTERM or SIGHUP."""

    def stop(signum: int, _frame: object) -> None:
        raise KeyboardInterrupt

    handled = {number: signal.signal(number, stop) for number in (signal.SIGTERM, signal.SIGHUP)}
    before = tempfile.tempdir
    try:
        with tempfile.TemporaryDirectory(prefix="decoy-signed-check-") as name:
            root = Path(name).resolve()
            scratch = root / "scratch"
            scratch.mkdir()
            tempfile.tempdir = str(scratch)
            yield root
    finally:
        tempfile.tempdir = before
        for number, handler in handled.items():
            signal.signal(number, handler)


def _trusted(pubkey: Path | None) -> str:
    return pubkey.read_text(encoding="utf-8") if pubkey else release_key.committed_main_pem()


def _copies(args: argparse.Namespace, key: Ed25519PrivateKey, root: Path) -> tuple[Bundle, Bundle]:
    inputs = (
        ("previous", args.previous, _trusted(args.previous_pubkey)),
        ("bundle", args.bundle, _trusted(args.pubkey)),
    )
    made = []
    for name, source, trusted_pem in inputs:
        work = root / "copies" / name
        work.mkdir(parents=True)
        print(f"signed-check: making the test copy of {source.name}", flush=True)
        made.append(retrust(source, trusted_pem=trusted_pem, key=key, work=work))
    previous, bundle = made
    if {previous.target, bundle.target} != {targets.detect_target()}:
        raise Unusable("bundle_is_for_another_platform")
    if vd.compare_versions(previous.version, bundle.version) >= 0:
        raise Unusable("previous_is_not_older_than_bundle")
    return previous, bundle


def run_check(args: argparse.Namespace, record: dict) -> None:
    """Make the copies and run the one check, filling ``record``. Raises on anything but a pass."""
    trusted = (
        args.pubkey.read_text(encoding="utf-8") if args.pubkey else release_key.committed_main_pem()
    )
    key = Ed25519PrivateKey.generate()
    record["test_pinned_key"] = signing.fingerprint(sign_release.public_key_pem(key))
    record["input_trusted_key"] = signing.fingerprint(trusted)
    with run_folder() as root:
        previous, bundle = _copies(args, trusted, key, root)
        record["previous"], record["bundle"] = previous.record(), bundle.record()
        record["target"] = bundle.target
        endpoint = Endpoint(root)
        session = Session(root, endpoint, key, previous, bundle, args.fault, record["steps"])
        endpoint.start()
        try:
            CHECKS[args.check][1](session)
        finally:
            endpoint.stop()


def _commit() -> str:
    try:
        done = subprocess.run(
            ["git", "-C", str(Path(__file__).parent), "rev-parse", "HEAD"],
            capture_output=True,
            text=True,
            check=True,
        )
    except (OSError, subprocess.CalledProcessError):
        return "unknown"
    return done.stdout.strip()


def _now() -> str:
    return dt.datetime.now(dt.timezone.utc).strftime(vd.TIME_FORMAT)


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="python -m packaging_tools.signed_checks")
    parser.add_argument("check", choices=sorted(CHECKS))
    parser.add_argument("--bundle", type=Path, required=True, help="the candidate bundle")
    parser.add_argument("--previous", type=Path, required=True, help="an earlier signed bundle")
    parser.add_argument("--pubkey", type=Path, help="key the inputs are signed with")
    parser.add_argument("--record", type=Path, help="default: <check>-record.json here")
    parser.add_argument("--fault", choices=FAULTS, help="break the document; the check must fail")
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = _parser()
    args = parser.parse_args(argv)
    item, _, faults = CHECKS[args.check]
    if args.fault is not None and args.fault not in faults:
        parser.error(f"--fault {args.fault} does not apply to {args.check}")
    args.bundle, args.previous = args.bundle.resolve(), args.previous.resolve()
    record: dict = {
        "schema": RECORD_SCHEMA,
        "check": item,
        "result": "fail",
        "test_pin": True,
        "note": RECORD_NOTE,
        "fault": args.fault,
        "tool_commit": _commit(),
        "started": _now(),
        "steps": [],
    }
    code = 1
    try:
        run_check(args, record)
        record["result"], code = "pass", 0
    except CheckFailed:
        pass
    except Unusable as exc:
        record["error"], code = str(exc), 2
        print(f"signed-check: cannot start: {exc}", file=sys.stderr, flush=True)
    except KeyboardInterrupt:
        record["error"], code = "interrupted", 130
    except Exception as exc:  # any other error is a failed check, never a missing record
        record["error"] = type(exc).__name__
        print(f"signed-check: error: {type(exc).__name__}: {exc}", file=sys.stderr, flush=True)
    finally:
        record["finished"] = _now()
        path = args.record or Path(f"{args.check}-record.json")
        path.write_text(json.dumps(record, indent=2) + "\n", encoding="utf-8")
        print(f"signed-check: {item}: {record['result'].upper()} (record: {path})", flush=True)
    return code


if __name__ == "__main__":
    sys.exit(main())
