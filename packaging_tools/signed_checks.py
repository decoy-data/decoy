"""The three candidate checks that need a signed version document: INST-07, INST-09, INST-15.

Run from the repository root, on the host the bundles are for (linux-x86_64, linux-aarch64 or
macos-arm64), with the two signed bundles and their ``.sig`` files:

    python -m packaging_tools.signed_checks inst07 --previous OLD.tar.gz --bundle NEW.tar.gz

The inputs must be signed by the committed release key and pin it; ``--pubkey`` names another
key. ``--previous-pubkey`` names the earlier bundle's key: two bundles that pin different keys are
refused, a key change is outside these checks. The run installs copies that pin a throwaway key;
see `packaging_tools._test_channel`. It writes a new record file and exits 0 on pass, 1 on fail,
2 when it could not start. ``--fault`` breaks the version document on purpose: the check must then
fail.
"""

from __future__ import annotations

import argparse
import contextlib
import datetime as dt
import json
import os
import signal
import subprocess
import sys
import tempfile
from collections.abc import Callable, Iterator
from pathlib import Path

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from decoy import _atomic
from decoy.distribution import layout, release_key, signing, targets, trust_state
from decoy.distribution import version_document as vd
from packaging_tools import sign_release
from packaging_tools._test_channel import (
    DOCUMENT_URL_PATHS,
    Bundle,
    Endpoint,
    Machine,
    Request,
    retrust,
)
from packaging_tools._verified_install import StepFailed
from packaging_tools.smoke_candidate import answers_version

RECORD_SCHEMA = "decoy-signed-check/v1"
RECORD_NOTE = "Ran on test copies that pin a throwaway key. Not a release, not publishable."
# A version no release has: it is announced and never served.
ANNOUNCED_ONLY = "99.0.0"
_NOTICE = "a newer version is available"
_SEEDED_SERIAL = 1000
# Withdrawn in every INST-09 document and unrelated to both bundles.
_OTHER_WITHDRAWN = "0.0.2"
_SCANNED = "name,age\nSample One,31\nSample Two,47\n"

FAULTS = (
    "bad-signature",
    "expired",
    "old-serial",
    "withdrawn",
    "not-withdrawn",
    "wrong-url",
    "first-artifact",
)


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

    def expect(
        self,
        name: str,
        passed: bool,
        reason: str,
        *,
        ran: subprocess.CompletedProcess | None = None,
        count: int | None = None,
    ) -> None:
        """Record one step. The record keeps the fixed ``reason``, an exit status and a count.
        Child output goes to the console only, never into the record."""
        result = "pass" if passed else "fail"
        step: dict[str, object] = {"name": name, "result": result}
        if not passed:
            step["reason"] = reason
            if ran is not None:
                step["exit"] = ran.returncode
            if count is not None:
                step["count"] = count
        self.steps.append(step)
        print(f"signed-check: {name}: {result}", flush=True)
        if not passed:
            said = "" if ran is None else (ran.stderr or ran.stdout).strip()[-600:]
            print(f"signed-check:   {reason}\n{said}", file=sys.stderr, flush=True)
            raise CheckFailed(name)

    def publish(
        self,
        latest: str,
        serial: int,
        *,
        bundles: tuple[Bundle, ...] = (),
        yanked: tuple[str, ...] = (),
    ) -> list[str]:
        """Serve a document, broken as ``--fault`` says; see `Endpoint.publish`."""
        if self.fault == "withdrawn":
            yanked = (*yanked, latest)
        signer = Ed25519PrivateKey.generate() if self.fault == "bad-signature" else self.key
        return self.endpoint.publish(
            signer,
            latest=latest,
            serial=serial,
            bundles=bundles,
            yanked=yanked,
            expired=self.fault == "expired",
            wrong_url=self.fault == "wrong-url",
            first_artifact=self.fault == "first-artifact",
        )

    def installed(self, name: str, bundle: Bundle) -> Machine:
        """A new clean home with ``bundle`` installed by the installer."""
        machine = Machine(self.root / name, self.endpoint)
        ran = machine.install(bundle, sign_release.public_key_pem(self.key))
        self.expect(
            f"{name}: install {bundle.version}", ran.returncode == 0, "install_failed", ran=ran
        )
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
        self.expect(
            step, live == version and answers_version(ran, version), "wrong_version", ran=ran
        )

    def upgraded(
        self, machine: Machine, step: str, version: str, expected: list[str], **how: bool
    ) -> None:
        """`decoy upgrade` to the latest version, as a user runs it: no override, so it must ask
        for the bundle and signature URLs of the signed document and no other bundle file."""
        since = len(self.endpoint.requests)
        ran = machine.decoy("upgrade", **how)
        self.expect(step, ran.returncode == 0, "upgrade_failed", ran=ran)
        asked = self.endpoint.bundles_asked(since)
        self.expect(
            f"{step}: from the document's URLs",
            asked == expected,
            "other_bundle_requests",
            count=len(asked),
        )
        self.active(machine, f"{step}: {version} is active", version)


def inst07(session: Session) -> None:
    """Upgrade from the earlier bundle, pin back with no endpoint, upgrade again."""
    old, new = session.previous, session.bundle
    machine = session.installed("upgrade", old)
    urls = session.publish(new.version, 10, bundles=(new,))
    session.upgraded(machine, "upgrade to the candidate", new.version, urls)

    session.endpoint.stop()
    try:
        ran = machine.decoy("upgrade", "--version", old.version)
    finally:
        session.endpoint.start()
    session.expect("pin back with the endpoint off", ran.returncode == 0, "pin_failed", ran=ran)
    session.active(machine, "earlier version is active", old.version)

    urls = session.publish(new.version, 11, bundles=(new,))
    session.upgraded(machine, "upgrade to the candidate again", new.version, urls)


def inst09(session: Session) -> None:
    """A withdrawn version is refused before any download; the control document installs it."""
    old, new = session.previous, session.bundle
    machine = session.installed("withdrawn", new)
    absent = not layout.slots_for_version(old.version, machine.home)
    session.expect("withdrawn version is not installed", absent, "version_present")
    # An older version has no URL in the document, so the pin takes the bundle base. The refused
    # run and the control are the same command in the same environment.
    pin = ("upgrade", "--version", old.version, "--json")
    where = {"DECOY_BUNDLE_BASE": session.endpoint.bundle_base}
    listed = () if session.fault == "not-withdrawn" else (old.version,)
    session.publish(new.version, 10, bundles=(old, new), yanked=(_OTHER_WITHDRAWN, *listed))
    slot, since = layout.read_current_slot(machine.home), len(session.endpoint.requests)
    ran = machine.decoy(*pin, **where)
    refused = _error_code(ran) == "upgrade_install_failed"
    session.expect(
        "withdrawn version is refused",
        ran.returncode == 3 and refused,
        "unexpected_exit" if refused else "unexpected_error_code",
        ran=ran,
    )
    asked = session.endpoint.requests[since:]
    documents = [session.endpoint.base + path for path in DOCUMENT_URL_PATHS]
    session.expect(
        "the document and its signature were answered with 200, nothing else was asked",
        sorted((r.url, r.status) for r in asked) == sorted((url, 200) for url in documents),
        "other_requests",
        count=len(asked),
    )
    unchanged = layout.read_current_slot(machine.home) == slot
    absent = not layout.slots_for_version(old.version, machine.home)
    session.expect("no version was added", unchanged and absent, "slot_changed")
    session.active(machine, "runtime answers its version", new.version)
    _scans(session, machine)

    session.publish(new.version, 11, bundles=(old, new), yanked=(_OTHER_WITHDRAWN,))
    since = len(session.endpoint.requests)
    ran = machine.decoy(*pin, **where)
    session.expect("control: the same command installs", ran.returncode == 0, "pin_failed", ran=ran)
    asked = session.endpoint.bundles_asked(since)
    session.expect(
        "control: the bundle was asked for",
        any(path.endswith(f"/v{old.version}/{old.path.name}") for path in asked),
        "no_bundle_request",
        count=len(asked),
    )
    session.active(machine, "control: earlier version is active", old.version)


def _scans(session: Session, machine: Machine) -> None:
    """The runtime does real work, which `--version` alone does not show."""
    made_up = machine.root / "made-up.csv"
    made_up.write_text(_SCANNED, encoding="utf-8")
    ran = machine.decoy("scan", str(made_up), "--has-header", DECOY_NO_UPDATE_CHECK="1")
    session.expect("runtime scans a made-up file", ran.returncode == 0, "scan_failed", ran=ran)


def _error_code(ran: subprocess.CompletedProcess) -> object:
    """The `code` of a `--json` refusal. It is compared, never recorded: it is the child's text."""
    try:
        return json.loads(ran.stdout).get("code")
    except (ValueError, AttributeError):
        return None


def _says_notice(ran: subprocess.CompletedProcess) -> bool:
    return _NOTICE in ran.stdout or _NOTICE in ran.stderr


def bare_request(requests: list[Request], port: int) -> bool:
    """One `GET` of the document with exactly the four headers of the privacy contract, each once
    (`tests/unit/distribution/test_update_check_privacy.py`, P1)."""
    if len(requests) != 1:
        return False
    line, headers = requests[0].line, requests[0].headers
    return (
        line == f"GET {DOCUMENT_URL_PATHS[0]} HTTP/1.1"
        and len(headers) == 4
        and {name.lower(): value for name, value in headers}
        == {
            "host": f"127.0.0.1:{port}",
            "user-agent": "decoy-update-check",
            "accept-encoding": "identity",
            "connection": "close",
        }
    )


def _forget_last_check(machine: Machine) -> None:
    (layout.cache_dir(machine.home) / "update-check.json").unlink(missing_ok=True)


def _announce(session: Session, machine: Machine, running: str, latest: str, cell: str) -> None:
    """One interactive start with no recent check: one notice on stderr, one bare request."""
    _forget_last_check(machine)
    since = len(session.endpoint.requests)
    ran = machine.decoy("info", terminal=True)
    lines = [line for line in ran.stderr.splitlines() if _NOTICE in line]
    session.expect(
        f"{cell}: one notice on stderr",
        ran.returncode == 0
        and len(lines) == 1
        and f"{running} -> {latest}" in lines[0]
        and _NOTICE not in ran.stdout,
        "notice_wrong",
        ran=ran,
        count=len(lines),
    )
    requests = session.endpoint.requests[since:]
    session.expect(
        f"{cell}: the request carries nothing else",
        bare_request(requests, session.endpoint.port),
        "request_outside_the_contract",
        count=len(requests),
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
        since = len(session.endpoint.requests)
        ran = machine.decoy(*args, terminal=True, **extra)
        asked = len(session.endpoint.requests) - since
        session.expect(
            f"{cell}: no notice and no request",
            ran.returncode == 0 and not _says_notice(ran) and asked == 0,
            "not_quiet",
            ran=ran,
            count=asked,
        )

    taker = session.installed("take", old)
    urls = session.publish(new.version, 10, bundles=(new,))
    _announce(session, taker, old.version, new.version, "earlier version")
    session.upgraded(taker, "upgrade in a terminal", new.version, urls, terminal=True)


CHECKS: dict[str, tuple[str, Callable[[Session], None], tuple[str, ...]]] = {
    "inst07": (
        "INST-07",
        inst07,
        (
            *("bad-signature", "expired", "old-serial"),
            *("withdrawn", "wrong-url", "first-artifact"),
        ),
    ),
    "inst09": ("INST-09", inst09, ("bad-signature", "expired", "old-serial", "not-withdrawn")),
    "inst15": (
        "INST-15",
        inst15,
        (
            *("bad-signature", "expired", "old-serial"),
            *("withdrawn", "wrong-url", "first-artifact"),
        ),
    ),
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
        ("previous", args.previous, _trusted(args.previous_pubkey or args.pubkey)),
        ("bundle", args.bundle, _trusted(args.pubkey)),
    )
    made = []
    for name, source, trusted_pem in inputs:
        work = root / "copies" / name
        work.mkdir(parents=True)
        print(f"signed-check: making the test copy of {source.name}", flush=True)
        made.append(retrust(source, trusted_pem=trusted_pem, key=key, work=work))
    previous, bundle = made
    if previous.source_pin != bundle.source_pin:
        raise StepFailed("signed_check_key_changed")
    if {previous.target, bundle.target} != {targets.detect_target()}:
        raise StepFailed("signed_check_wrong_platform")
    if vd.compare_versions(previous.version, bundle.version) >= 0:
        raise StepFailed("signed_check_not_older")
    return previous, bundle


def run_check(args: argparse.Namespace, record: dict) -> None:
    """Make the copies and run the one check, filling ``record``. Raises on anything but a pass."""
    key = Ed25519PrivateKey.generate()
    record["test_pinned_key"] = signing.fingerprint(sign_release.public_key_pem(key))
    with run_folder() as root:
        previous, bundle = _copies(args, key, root)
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
    parser.add_argument("--pubkey", type=Path, help="key the bundle is signed with")
    parser.add_argument(
        "--previous-pubkey", type=Path, help="key of the earlier bundle; default: --pubkey"
    )
    parser.add_argument("--record", type=Path, help="a new file; default: <check>-record.json here")
    parser.add_argument("--fault", choices=FAULTS, help="break the document; the check must fail")
    return parser


def check_record_path(path: Path) -> None:
    """The record must be a new file: it may not name, or link to, anything that exists."""
    if os.path.lexists(path):
        raise StepFailed("signed_check_record_exists")
    if not path.parent.is_dir():
        raise StepFailed("signed_check_record_folder_missing")


def main(argv: list[str] | None = None) -> int:
    parser = _parser()
    args = parser.parse_args(argv)
    item, _, faults = CHECKS[args.check]
    if args.fault is not None and args.fault not in faults:
        parser.error(f"--fault {args.fault} does not apply to {args.check}")
    args.bundle, args.previous = args.bundle.resolve(), args.previous.resolve()
    path = args.record or Path(f"{args.check}-record.json")
    try:
        check_record_path(path)
    except StepFailed as exc:
        print(f"signed-check: cannot start: {exc.code}", file=sys.stderr, flush=True)
        return 2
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
    except StepFailed as exc:
        record["error"], code = exc.code, 2
        print(f"signed-check: cannot start: {exc.code}", file=sys.stderr, flush=True)
    except KeyboardInterrupt:
        record["error"], code = "interrupted", 130
    except Exception as exc:  # any other error is a failed check, never a missing record
        record["error"] = type(exc).__name__
        print(f"signed-check: error: {type(exc).__name__}: {exc}", file=sys.stderr, flush=True)
    finally:
        record["finished"] = _now()
        data = (json.dumps(record, indent=2) + "\n").encode("utf-8")
        written = _atomic.write_local_target(path, data, _atomic.WriteMode.CREATE_ONCE)
        print(f"signed-check: {item}: {record['result'].upper()} (record: {path})", flush=True)
    if not written:
        print("signed-check: the record path was taken during the run", file=sys.stderr)
        return code or 1
    return code


if __name__ == "__main__":
    sys.exit(main())
