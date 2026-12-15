"""First-install critical section for ``install.sh`` (run via the bundled interpreter).

The shell has no portable ``flock``, and the lock must be the SAME one ``decoy upgrade``
takes (`decoy.distribution.lock`) so a bootstrap and an upgrade cannot interleave. So the
shell does download + verification, then hands the mutation here: under the lock it
re-checks the runtime state, moves the verified bundle into ``versions/``, flips ``current``
atomically, and writes the PATH launcher.

Trust is decided HERE, under that lock. The shell hands over its signature-verified version
document and the signature. ``key_rotation.resolve_main_key`` picks the key (a rotation statement
in the document can name a new one), ``installer.check_document_freshness`` checks expiry and the
epoch-aware serial and records the result, so Python alone writes ``trust_state.json``. A fresh
install of an installer that pins the new key therefore starts with the old key revoked.

``--replace`` (the recovery ``decoy upgrade`` names) installs over an existing home. It needs a
runtime to replace, places the bundle in a fresh slot (``installer._promote_staged``), flips
``current`` and never removes a retained version. ``settings.json`` is never touched. An unreadable
``trust_state.json`` is refused in a normal install; in replace mode it is reset from the verified
document, only after the document passed the same checks, and the reset is announced.

The bundle being moved holds the running interpreter; everything used after the rename is
imported up front, so nothing is lazily resolved from the moved tree.

Every refusal is one fixed line, ``first_install: refused (<reason>)``: a code from
``errors.TrustCode`` or a fixed phrase, never text from the document or the state file.

Exit codes: 0 installed; 2 usage; 3 an existing runtime, no runtime to replace, or a concurrent
install (nothing touched); 4 could not place/activate (nothing installed); 5 the document was
refused (trust, stale, expired or rejected).
"""

from __future__ import annotations

import os
import shutil
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING

from decoy._safe_messages import checked, render
from decoy.distribution import (
    install_text,
    installer,
    key_rotation,
    layout,
    lock,
    release_key,
    trust_state,
)
from decoy.distribution import version_document as vd
from decoy.distribution.errors import InstallError, UnknownFormat

if TYPE_CHECKING:
    from decoy._safe_messages import SafeText

EXIT_REFUSED = 3
EXIT_FAILED = 4
EXIT_STALE = 5
_USAGE = (
    "usage: python -m decoy.distribution.first_install [--replace] "
    "<bundle_root> <version> [<version_document> <signature_file>]"
)
OUT_OF_DATE = "decoy install: this installer is out of date; download the latest installer"
_RESET_NOTICE = (
    "first_install: trust_state.json was unreadable, so it was reset from the verified version "
    "document; settings.json was not changed"
)


@dataclass(frozen=True)
class Request:
    replace: bool
    bundle_root: Path
    version: str
    document: Path | None
    signature: Path | None


def _parse(argv: list[str]) -> Request | None:
    replace = bool(argv) and argv[0] == "--replace"
    rest = argv[1:] if replace else argv
    if len(rest) not in (2, 4) or any(a.startswith("--") for a in rest):
        return None
    pair = (Path(rest[2]), Path(rest[3])) if len(rest) == 4 else (None, None)
    return Request(replace, Path(rest[0]), rest[1], *pair)


def _existing_runtime(home: Path) -> bool:
    versions = layout.versions_dir(home)
    if layout.current_link(home).is_symlink() or layout.current_link(home).exists():
        return True
    return versions.is_dir() and any(
        d.is_dir() and not d.name.startswith(".") for d in versions.iterdir()
    )


def _say(text: str) -> None:
    sys.stderr.write(f"{text}\n")


def _refuse(reason: SafeText, exit_code: int = EXIT_STALE) -> int:
    """The one refusal line. The reason is typed text, checked here: a plain `str` is a sink miss
    (strict checks raise, production prints the fixed fallback), so no unchecked text reaches
    stderr. `distribution` may not import `ui`, so this writer keeps its own line."""
    text = checked(reason, site="first_install.refuse")
    print(f"first_install: refused ({render(text)})", file=sys.stderr)
    return exit_code


def _state_for(home: Path, replace: bool) -> tuple[trust_state.TrustState, bool] | None:
    """The stored state and whether it is being recovered. None: unreadable and not recoverable."""
    try:
        return trust_state.read_trust_state(home), False
    except InstallError:
        pass
    return (trust_state.TrustState(), True) if replace else None


def _record_document(home: Path, document: Path, signature: Path, *, replace: bool) -> int:
    """Resolve, check and record the verified document. 0, or the exit code of a refusal."""
    try:
        data = document.read_bytes()
        sig = signature.read_text(encoding="ascii").strip()
    except (OSError, ValueError):
        return _refuse(install_text.reason_document_unreadable())
    stored = _state_for(home, replace)
    if stored is None:
        return _refuse(install_text.reason_trust_state_unreadable())
    state, recovering = stored
    try:
        decision = key_rotation.resolve_for_state(data, sig, state)
        doc = vd.parse_document(data)
    except key_rotation.TrustRefusal as exc:
        return _refuse(install_text.reason_trust_code(exc.code))
    except UnknownFormat as exc:
        return _refuse(install_text.reason_trust_code(exc.code))
    except release_key.NoPinnedKeyError:
        return _refuse(install_text.reason_no_pinned_key())
    except (InstallError, ValueError):
        return _refuse(install_text.reason_document_rejected())
    try:
        if recovering:
            if not key_rotation.proved_without_state(data, decision):
                return _refuse(install_text.reason_trust_state_unreadable())
            vd.check_fresh(doc)
            trust_state.reset_trust_state(
                home, decision, latest=doc.get("latest"), document_serial=doc["serial"]
            )
            _say(_RESET_NOTICE)
        else:
            installer.check_document_freshness(doc, home, decision)
    except (InstallError, ValueError):
        return _refuse(install_text.reason_stale_or_expired())
    return 0


def _place(request: Request, home: Path) -> None:
    """Move the bundle into ``versions/`` and flip ``current``. Raises OSError or InstallError;
    a slot this call created is removed again if the flip fails."""
    if not request.replace:
        dest = layout.version_dir(request.version, home)
        try:
            os.replace(request.bundle_root, dest)
            layout.atomic_point_current_at(request.version, home)
        except OSError:
            shutil.rmtree(dest, ignore_errors=True)
            raise
        return
    versions = layout.versions_dir(home)
    versions.mkdir(parents=True, exist_ok=True)
    slot = installer._promote_staged(request.bundle_root, request.version, versions)
    try:
        layout.atomic_point_current_at(slot.name, home)
    except OSError:
        shutil.rmtree(slot, ignore_errors=True)
        raise


def _pin_refusal(home: Path, *, has_document: bool) -> int | None:
    """Replace mode: refuse before any placement when the pinned key is one this home revoked.
    The shell checks first with a text match; this is the check that reads the file with the real
    parser, and the only one on the offline path. An unreadable state is left to the recovery rule,
    which needs a verified document: with none (an offline install) it is a refusal."""
    try:
        revoked = key_rotation.pin_is_revoked(trust_state.read_trust_state(home))
    except InstallError:
        return None if has_document else _refuse(install_text.reason_trust_state_unreadable())
    except release_key.NoPinnedKeyError:
        return _refuse(install_text.reason_no_pinned_key())
    if revoked:
        _say(OUT_OF_DATE)
        return EXIT_STALE
    return None


def _run(request: Request, home: Path) -> int:
    if request.replace and not _existing_runtime(home):
        return _refuse(install_text.reason_replace_no_existing_install(), EXIT_REFUSED)
    if not request.replace and _existing_runtime(home):
        print(
            "an existing Decoy runtime is installed; refusing to overwrite it",
            file=sys.stderr,
        )
        return EXIT_REFUSED
    has_document = request.document is not None and request.signature is not None
    if request.replace and (code := _pin_refusal(home, has_document=has_document)) is not None:
        return code
    if request.document is not None and request.signature is not None:
        code = _record_document(home, request.document, request.signature, replace=request.replace)
        if code:
            return code
    try:
        _place(request, home)
    except (OSError, InstallError) as exc:
        print(
            f"first_install: could not place or activate {request.version} "
            f"({type(exc).__name__}) -- nothing installed",
            file=sys.stderr,
        )
        return EXIT_FAILED
    installer._write_launcher_shim(home)
    return 0


PROBE = "--probe"


def main(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    if args == [PROBE]:
        # install.sh asks the selected bundle's helper which call form it takes. A helper from
        # before this form answers the same call with its usage error, so the shell picks the
        # form from this answer and never retries a refused call in the other form.
        return 0
    request = _parse(args)
    if request is None:
        print(_USAGE, file=sys.stderr)
        return 2
    home = layout.decoy_home()
    try:
        with lock.exclusive(home):
            return _run(request, home)
    except lock.InstallBusyError:
        print(
            render(checked(install_text.install_busy(), site="first_install.busy")), file=sys.stderr
        )
        return EXIT_REFUSED


if __name__ == "__main__":
    raise SystemExit(main())
