"""`decoy upgrade` -- re-run the verified installer to swap the managed runtime.

The self-hosted analogue of `pip install -U`: it queries the Decoy-hosted version
document, and if a newer (non-yanked) release exists, downloads that bundle, verifies
its checksum AND Ed25519 signature against the PINNED release key, lays the new runtime
down beside the current one, and swaps the ``current`` symlink atomically. The previous
version stays on disk for rollback, and a failed post-swap validation rolls ``current``
back automatically. A failed signature or checksum is a hard refusal.

This runs only inside a managed install (the bundled runtime under ``~/.decoy``). A
pip/dev checkout is told to use pip instead -- `decoy upgrade` does not touch an
environment it does not own.
"""

from __future__ import annotations

import base64
import subprocess
from collections.abc import Callable
from pathlib import Path
from typing import TYPE_CHECKING, NoReturn, TypeVar, cast

import typer

from decoy._shell_args import name_arg
from decoy._version import __version__
from decoy.cli.exit_codes import EXIT_INPUT, EXIT_OK, EXIT_RUNTIME
from decoy.distribution import (
    install_text,
    installer,
    key_rotation,
    layout,
    release_key,
    trust_state,
)
from decoy.distribution import version_document as vd
from decoy.distribution.errors import TrustCode, UnknownFormat
from decoy.ui.output import OutputMode, emit_error, emit_json, setup_output
from decoy.ui.theme import hint, success

if TYPE_CHECKING:
    from decoy import _outbound
    from decoy._safe_messages import SafeText

UPGRADE_EPILOG = """\
Examples:

  decoy upgrade
    Upgrade to the latest release if one is available.

  decoy upgrade --check
    Report whether a newer version exists; change nothing.

  decoy upgrade --version 0.2.0
    Install a specific version (downgrade or pin).

Verification: the version document and the bundle are both checked against the pinned
release key before anything is swapped. A bad signature or checksum refuses the upgrade.
"""


_T = TypeVar("_T")

# One fixed line per trust code: `distribution.install_text` is the only place that words them.
# Nothing from a document, key or state file reaches a line.
TRUST_TEXT = install_text.TRUST_TEXT
TRUST_HINT = install_text.TRUST_HINT
_FAILURES = (
    release_key.NoPinnedKeyError,
    key_rotation.TrustRefusal,
    installer.InstallError,
    ValueError,
)


def _managed_home() -> Path | None:
    """The managed-runtime home, or None for a pip/dev install (see `layout.managed_home`)."""
    return layout.managed_home()


def _fetch(url: str, purpose: "_outbound.Purpose" = "upgrade_artifact") -> bytes:
    # Imported here, not at module load, so a start that never upgrades does not load urllib.
    from decoy import _outbound

    with _outbound.open_url(url, purpose=purpose, timeout=30) as resp:
        return resp.read()


class _DownloadFailed(Exception):
    """A required file did not arrive, or its signature cannot be read. Holds which file and the
    HTTP status, never the URL."""

    def __init__(self, asked: str, status: int | None, *, unreadable: bool = False) -> None:
        super().__init__(asked, status)
        self.asked = asked
        self.status = status
        self.unreadable = unreadable


def _attempt(call: Callable[[], _T]) -> tuple[_T | None, Exception | None]:
    """Run one network step: its result, or the failure.

    The failure is handled by the caller outside the `except`, so no `__context__` carries the
    URL (defect class 3).
    """
    try:
        return call(), None
    except Exception as exc:
        return None, exc


def _reads_as_signature(data: bytes) -> bool:
    """Whether downloaded signature bytes are base64 text at all; the key check comes later."""
    try:
        return bool(base64.b64decode(data.decode("ascii").strip(), validate=True))
    except ValueError:
        return False


def _download(url: str, asked: str, *purpose: "_outbound.Purpose") -> bytes:
    """`_fetch` for one required file: the one place a failed download is classified.

    `asked` names the file: `document`, `document_signature`, `bundle` or `bundle_signature`.
    """
    # Loaded here for the same reason `_fetch` loads `_outbound` late.
    from urllib.error import HTTPError, URLError

    from decoy import _outbound

    data, failure = _attempt(lambda: _fetch(url, *purpose))
    if failure is None:
        fetched = cast("bytes", data)
        if asked.endswith("signature") and not _reads_as_signature(fetched):
            raise _DownloadFailed(asked, None, unreadable=True)
        return fetched
    if isinstance(failure, _outbound.OutboundRefused):
        raise failure
    status: int | None = None
    if isinstance(failure, HTTPError):
        status = failure.code
    elif isinstance(failure, URLError) and isinstance(failure.reason, FileNotFoundError):
        status = 404  # a `file:` mirror without the file
    raise _DownloadFailed(asked, status)


def _release_files() -> Callable[[str], bytes]:
    """The installer's downloader. It asks for the bundle and then for its signature; the
    `.sha256` sidecar is optional and the installer drops its failure."""
    have_bundle = False

    def download(url: str) -> bytes:
        nonlocal have_bundle
        if url.endswith(".sha256"):
            return _download(url, "bundle")
        data = _download(url, "bundle_signature" if have_bundle else "bundle")
        have_bundle = True
        return data

    return download


def _refuse_download(state, failure: _DownloadFailed, *, pinned: bool) -> NoReturn:
    text, code = install_text.download_failed(
        failure.asked, failure.status, pinned=pinned, unreadable=failure.unreadable
    )
    emit_error(state, "upgrade", text, code=code)
    raise typer.Exit(code=EXIT_RUNTIME) from None


def _refuse_scheme(state, url: str) -> None:
    """Exit 1 before any socket when the version-document URL has a scheme the purpose refuses.
    The refusal is raised outside the `except` so the URL cannot ride in the exception context."""
    from decoy import _outbound

    try:
        _outbound.check_scheme(url, "upgrade_document")
        refused = None
    except _outbound.OutboundRefused as exc:
        refused = exc
    if refused is not None:
        emit_error(
            state,
            "upgrade",
            install_text.scheme_refused(_outbound.allowed_schemes("upgrade_document")),
            code=refused.code,
        )
        raise typer.Exit(code=EXIT_INPUT)


def upgrade(
    version: str = typer.Option(
        None, "--version", help="Install this exact version instead of latest."
    ),
    check: bool = typer.Option(False, "--check", help="Only report if a newer version exists."),
    force: bool = typer.Option(False, "--force", help="Reinstall even if already current."),
    url: str = typer.Option(None, "--url", help="Override the version-document URL.", hidden=True),
    json_: bool = typer.Option(False, "--json", help="Emit a JSON result."),
    quiet: bool = typer.Option(
        False, "--quiet", "-q", help="Suppress stdout. Errors still go to stderr."
    ),
    verbose: bool = typer.Option(False, "--verbose", "-v", help="Debug logs on stderr."),
) -> None:
    """Upgrade (or pin) the managed Decoy runtime from the Decoy-hosted channel."""
    state = setup_output(json_, quiet, verbose)
    from decoy import _outbound

    if url is not None:
        _refuse_scheme(state, url)

    home = _managed_home()
    if home is None:
        emit_error(
            state,
            "upgrade",
            install_text.not_managed(),
            hint=install_text.not_managed_hint(),
        )
        raise typer.Exit(code=EXIT_INPUT)

    # A build that pins no key refuses before any network or disk work.
    _guarded(
        state,
        key_rotation.require_pinned_key,
        install_text.no_pinned_key(),
        "upgrade_no_key",
    )

    # Local rollback must not depend on the network. An explicit `--version <v>` that is
    # already installed on disk is activated via an atomic `current`-pointer swap with no
    # download, so a version-endpoint outage never blocks rolling back to already-verified
    # bits. Resolved BEFORE any fetch. `--force` is excluded on purpose: a forced reinstall
    # is a repair -- it must re-download and re-verify, not swap to the retained runtime.
    # `--check` is excluded too: it is READ-ONLY (report whether a newer version exists),
    # so it must never activate -- i.e. swap `current` and rewrite the launcher. It falls
    # through to the check-and-report branch below.
    if (
        version is not None
        and not force
        and not check
        and installer.local_version_present(version, home)
    ):
        outcome = _guarded(
            state,
            lambda: installer.activate_local_version(version, home=home),
            install_text.activate_failed(),
            "upgrade_activate_failed",
        )
        _report_outcome(state, outcome, "activated")
        raise typer.Exit(code=EXIT_OK)

    doc_url = vd.resolve_version_url(url)
    _refuse_scheme(state, doc_url)
    fetched, failure = _attempt(
        lambda: (
            _download(doc_url, "document", "upgrade_document"),
            _download(doc_url + ".sig", "document_signature", "upgrade_document"),
        )
    )
    if isinstance(failure, _outbound.OutboundRefused):
        _refuse(
            state,
            install_text.outbound_refused(failure.code, endpoint=True),
            failure.code,
            failure,
        )
    if isinstance(failure, _DownloadFailed):
        _refuse_download(state, failure, pinned=version is not None)
    if failure is not None:
        _refuse(state, install_text.endpoint_unreachable(), "upgrade_endpoint_unreachable", failure)
    doc_bytes, sig_bytes = cast("tuple[bytes, bytes]", fetched)
    doc_sig = sig_bytes.decode("ascii").strip()

    # The trust decision: which key verifies the document, and what a rotation changes. The same
    # question is asked again under the install lock, which is the one that counts.
    decision = _guarded(
        state,
        lambda: key_rotation.resolve_main_key(doc_bytes, doc_sig, home),
        install_text.freshness_failed(),
        "upgrade_document_stale",
    )
    doc = _guarded(
        state,
        lambda: vd.parse_document(doc_bytes),
        install_text.document_rejected(),
        "upgrade_document_rejected",
    )
    # --check is read-only, so it enforces freshness but does not advance the state.
    _guarded(
        state,
        lambda: installer.check_document_freshness(doc, home, decision, record=False),
        install_text.freshness_failed(),
        "upgrade_document_stale",
    )
    latest = doc.get("latest")
    target_version = version or latest

    newer = vd.newer_available(__version__, doc)
    if check or (not force and not newer and version is None):
        stored_epoch = _guarded(
            state,
            lambda: trust_state.read_trust_state(home).epoch,
            install_text.freshness_failed(),
            "upgrade_document_stale",
        )
        if not check and decision.epoch > stored_epoch:
            # Nothing to install, but a rotation arrived: record it so a revoked key stays refused.
            _guarded(
                state,
                lambda: installer.record_trust(doc_bytes, doc_sig, home),
                install_text.install_failed(),
                "upgrade_install_failed",
            )
        if state.mode is OutputMode.json:
            emit_json(
                state,
                {
                    "current": __version__,
                    "latest": latest,
                    "newer_available": bool(newer),
                    "action": "none",
                },
            )
        elif newer:
            state.console.print(
                success("update available:"), f"{__version__} -> {latest}. Run `decoy upgrade`."
            )
        else:
            state.console.print(success("up to date:"), f"decoy {__version__} is current.")
        raise typer.Exit(code=EXIT_OK)

    if not force and version is None and not newer:
        raise typer.Exit(code=EXIT_OK)

    def _post_swap(current: Path) -> bool:
        # Validate the swapped-in runtime actually launches and reports the new version.
        launcher = current / "decoy"
        try:
            out = subprocess.run(
                [str(launcher), "--version"], capture_output=True, text=True, timeout=60
            )
        except Exception:
            return False
        return out.returncode == 0 and target_version is not None and target_version in out.stdout

    # A local activation was already handled before the network fetch (above). Everything
    # that reaches here downloads + re-verifies: a plain/latest upgrade, a pinned
    # not-yet-installed version, and a `--force` reinstall (a repair, even of a version
    # already on disk -- so a same-version `--force` re-downloads and re-verifies rather
    # than swapping to the retained bits).
    install_failure: BaseException | None = None
    try:
        # A pinned non-latest version resolves <bundle base>/v<version>/decoy-<version>-<target>.tar.gz
        # (install.sh scheme), not under the document's own base.
        outcome = installer.install_version(
            version_doc_bytes=doc_bytes,
            version_doc_sig_b64=doc_sig,
            home=home,
            pin_version=version,
            download=_release_files(),
            post_swap_validate=_post_swap,
        )
    except (_outbound.OutboundRefused, _DownloadFailed, *_FAILURES) as exc:
        install_failure = exc
    if isinstance(install_failure, _DownloadFailed):
        _refuse_download(state, install_failure, pinned=version is not None)
    if isinstance(install_failure, _outbound.OutboundRefused):
        _refuse(
            state,
            install_text.outbound_refused(install_failure.code, endpoint=False),
            install_failure.code,
            install_failure,
        )
    if install_failure is not None:
        _fail(
            state,
            install_failure,
            install_text.install_failed(),
            "upgrade_install_failed",
        )

    _report_outcome(state, outcome, "upgraded")
    raise typer.Exit(code=EXIT_OK)


def _guarded(state, call: Callable[[], _T], message: SafeText, code: str) -> _T:
    """Run one step of the upgrade. A failure becomes a coded refusal, raised after the `except`
    block closes so the exception cannot ride along in `__context__`."""
    failure: BaseException | None = None
    result = None
    try:
        result = call()
    except _FAILURES as exc:
        failure = exc
    if failure is not None:
        _fail(state, failure, message, code)
    return result  # type: ignore[return-value]


def _fail(state, failure: BaseException, message: SafeText, code: str) -> NoReturn:
    """Pick the output for a failed step: no pinned key, a trust refusal (its own code and
    text, even when raised under the lock), or the step's generic refusal."""
    if isinstance(failure, release_key.NoPinnedKeyError):
        emit_error(state, "upgrade", install_text.no_pinned_key(), code="upgrade_no_key")
        raise typer.Exit(code=EXIT_INPUT) from None
    if isinstance(failure, (key_rotation.TrustRefusal, UnknownFormat)):
        trust = failure.code
        if trust is TrustCode.SIGNATURE_INVALID:
            emit_error(state, "upgrade", TRUST_TEXT[trust](), code=trust.value)
            raise typer.Exit(code=EXIT_RUNTIME) from None
        hint_of = TRUST_HINT.get(trust)
        _refuse(
            state,
            TRUST_TEXT[trust](),
            trust.value,
            failure,
            hint=None if hint_of is None else hint_of(),
        )
    _refuse(state, message, code, failure)


def _refuse(
    state, message: SafeText, code: str, exc: BaseException, *, hint: SafeText | None = None
) -> NoReturn:
    """Fixed text and a code, plus the exception type, then exit. Never `str(exc)`: a network,
    installer or version-document error can quote the `--url` (credentials included), a system
    message or a literal from the document. The exit drops the chain (`from None`) for the same
    reason, so the exception cannot sit in `__cause__`."""
    emit_error(state, "upgrade", install_text.failure_line(message, exc), code=code, hint=hint)
    raise typer.Exit(code=EXIT_RUNTIME) from None


def _report_outcome(state, outcome, action: str) -> None:
    """Emit the install/activation result (JSON or human), with the rollback hint."""
    if state.mode is OutputMode.json:
        emit_json(
            state,
            {
                "current": outcome.version,
                "previous": outcome.previous_version,
                "target": outcome.target,
                "action": action,
            },
        )
        return
    state.console.print(
        success(f"{action}:"),
        f"decoy {outcome.previous_version or '(none)'} -> {outcome.version} ({outcome.target}).",
    )
    # The rollback hint points at the retained previous runtime; `decoy upgrade
    # --version <previous>` activates it in place (local swap), it does not re-download.
    if outcome.rollback_version:
        state.console.print(
            " ",
            hint("rollback:"),
            f"decoy upgrade --version {name_arg(outcome.rollback_version, '<version>')}",
        )
