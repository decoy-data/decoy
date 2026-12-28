"""The fixed text of `decoy upgrade` and `first_install` refusals, as typed text.

Each sentence is written once here, from a literal. A reason code comes from the closed
`errors.TrustCode` registry and goes in through the token rule; nothing from a version document,
a key, a state file or an exception reaches a line except the exception's class label. The engine
loads when a sentence is built, never at import, so `install.sh` and `decoy --help` stay light.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import TYPE_CHECKING, cast

from decoy._safe_messages import label_of, token_text
from decoy.distribution.errors import TrustCode

if TYPE_CHECKING:
    from decoy._safe_messages import SafeText


def _typed(text: object) -> SafeText:
    return cast("SafeText", text)


# --- `decoy upgrade` ---------------------------------------------------------------------------


def scheme_refused(allowed: Sequence[str]) -> SafeText:
    """`allowed` is the purpose's closed scheme list (`_outbound.allowed_schemes`)."""
    from decoy_engine.safe_output import SafeText

    out: SafeText | None = None
    for scheme in allowed:
        word = token_text(scheme)
        out = (
            word
            if out is None
            else _typed(SafeText.literal_template("{a} or {b}", texts={"a": out, "b": word}))
        )
    schemes = out if out is not None else _typed(SafeText.const(""))
    return _typed(
        SafeText.literal_template(
            "the version-document URL scheme is not allowed (use {schemes}).",
            texts={"schemes": schemes},
        )
    )


def not_managed() -> SafeText:
    from decoy_engine.safe_output import SafeText

    return _typed(
        SafeText.const(
            "`decoy upgrade` manages a bundled install, but this looks like a pip/dev install."
        )
    )


def not_managed_hint() -> SafeText:
    from decoy_engine.safe_output import SafeText

    return _typed(
        SafeText.const("upgrade it the way you installed it (e.g. `pip install -U decoy-cli`).")
    )


def no_pinned_key() -> SafeText:
    from decoy_engine.safe_output import SafeText

    return _typed(SafeText.const("this build carries no pinned release key."))


def activate_failed() -> SafeText:
    from decoy_engine.safe_output import SafeText

    return _typed(SafeText.const("could not activate the installed version"))


def endpoint_unreachable() -> SafeText:
    from decoy_engine.safe_output import SafeText

    return _typed(SafeText.const("could not reach the version endpoint"))


def freshness_failed() -> SafeText:
    from decoy_engine.safe_output import SafeText

    return _typed(SafeText.const("version document failed the freshness check"))


def document_rejected() -> SafeText:
    from decoy_engine.safe_output import SafeText

    return _typed(SafeText.const("version document rejected"))


def install_failed() -> SafeText:
    from decoy_engine.safe_output import SafeText

    return _typed(SafeText.const("the upgrade failed and the installed runtime is unchanged"))


def download_failed(
    asked: str, status: int | None, *, pinned: bool, unreadable: bool
) -> tuple[SafeText, str]:
    """The text and the code of a file `decoy upgrade` needs and did not get.

    `asked` is `document`, `document_signature`, `bundle` or `bundle_signature`. `status` is
    the HTTP status, or None when the connection failed. `pinned` is true for `--version`.
    `unreadable` is a signature that arrived but cannot be read.
    """
    from decoy_engine.safe_output import SafeText

    document = asked.startswith("document")
    if asked.endswith("signature") and (unreadable or status == 404):
        code = TrustCode.SIGNATURE_INVALID.value
        text = (
            SafeText.const(
                "the version-document signature is missing or cannot be read -- refusing. "
                "The installed version is unchanged."
            )
            if document
            else SafeText.const(
                "the bundle signature is missing or cannot be read -- refusing. "
                "The installed version is unchanged."
            )
        )
    elif status == 404 and document:
        code = "upgrade_endpoint_unreachable"
        text = SafeText.const(
            "the version document was not found on the server. Check any mirror you set and run "
            "`decoy upgrade` again later. The installed version is unchanged."
        )
    elif status == 404 and pinned:
        code = "upgrade_version_not_found"
        text = SafeText.const(
            "that version was not found on the download server. Check the version number, or "
            "run `decoy upgrade` to get the latest release. The installed version is unchanged."
        )
    elif status == 404:
        code = "upgrade_version_not_found"
        text = SafeText.const(
            "the latest release was not found on the download server. Run `decoy upgrade` again "
            "later. The installed version is unchanged."
        )
    elif status == 403 and pinned and asked == "bundle":
        code = "upgrade_download_refused"
        text = SafeText.const(
            "the download server refused the request (HTTP 403). The version may not be there: "
            "check the version number, and any proxy or mirror you set. "
            "The installed version is unchanged."
        )
    elif status == 403:
        code = "upgrade_download_refused"
        text = SafeText.const(
            "the download server refused the request (HTTP 403). Check any proxy or mirror you "
            "set. The installed version is unchanged."
        )
    elif status is not None and 500 <= status <= 599:
        code = "upgrade_server_error"
        text = SafeText.const(
            "the download server answered with a server error. Run `decoy upgrade` again later. "
            "The installed version is unchanged."
        )
    elif status is None and document:
        code = "upgrade_endpoint_unreachable"
        text = SafeText.const(
            "the version document or its signature could not be downloaded. Check the network and "
            "run `decoy upgrade` again. The installed version is unchanged."
        )
    elif status is None:
        code = "upgrade_connection_lost"
        text = SafeText.const(
            "the connection to the download server failed or was cut. Check the network and run "
            "`decoy upgrade` again. The installed version is unchanged."
        )
    else:
        code = "upgrade_download_failed"
        text = SafeText.const(
            "the download failed. Check any proxy or mirror you set and run `decoy upgrade` "
            "again. The installed version is unchanged."
        )
    return _typed(text), code


def outbound_refused(code: str, *, endpoint: bool) -> SafeText:
    """The refusal of an outbound request, chosen by its code. `endpoint` picks the version
    endpoint over a download."""
    from decoy_engine.safe_output import SafeText

    if code == "url_redirect_refused":
        if endpoint:
            return _typed(SafeText.const("the version endpoint redirected somewhere not allowed"))
        return _typed(SafeText.const("a download redirected somewhere not allowed"))
    if endpoint:
        return _typed(SafeText.const("the version endpoint uses a URL scheme that is not allowed"))
    return _typed(SafeText.const("a download uses a URL scheme that is not allowed"))


def failure_line(message: SafeText, exc: BaseException) -> SafeText:
    """`<message>: <class label>.` The class of the failure, never its text."""
    from decoy_engine.safe_output import SafeText

    return _typed(
        SafeText.literal_template(
            "{message}: {label}.", texts={"message": message, "label": label_of(exc)}
        )
    )


# One fixed line per trust code: the registry (`errors.TrustCode`) names the codes, and these
# builders are the only place that words them. The tables in `cli/upgrade.py` key them by code.


def _signature_invalid() -> SafeText:
    from decoy_engine.safe_output import SafeText

    return _typed(
        SafeText.const("version-document signature INVALID -- refusing (possible tampering).")
    )


def _key_revoked() -> SafeText:
    from decoy_engine.safe_output import SafeText

    return _typed(
        SafeText.const("the update channel is signed with a release key this install has revoked")
    )


def _rotation_invalid() -> SafeText:
    from decoy_engine.safe_output import SafeText

    return _typed(SafeText.const("the key rotation statement in the update channel is not valid"))


def _rotation_replayed() -> SafeText:
    from decoy_engine.safe_output import SafeText

    return _typed(
        SafeText.const("the key rotation statement is older than one this install accepted")
    )


def _rotation_unavailable() -> SafeText:
    from decoy_engine.safe_output import SafeText

    return _typed(SafeText.const("this build cannot follow a key rotation"))


def _format_unknown() -> SafeText:
    from decoy_engine.safe_output import SafeText

    return _typed(SafeText.const("the update channel uses a format this decoy cannot read"))


def _rollback_key_rotated() -> SafeText:
    from decoy_engine.safe_output import SafeText

    return _typed(SafeText.const("that version was signed before the release key rotated"))


TRUST_TEXT = {
    TrustCode.SIGNATURE_INVALID: _signature_invalid,
    TrustCode.KEY_REVOKED: _key_revoked,
    TrustCode.ROTATION_INVALID: _rotation_invalid,
    TrustCode.ROTATION_REPLAYED: _rotation_replayed,
    TrustCode.ROTATION_UNAVAILABLE: _rotation_unavailable,
    TrustCode.FORMAT_UNKNOWN: _format_unknown,
    TrustCode.ROLLBACK_KEY_ROTATED: _rollback_key_rotated,
}


def installer_hint() -> SafeText:
    """The download page is `version_document.DOWNLOAD_PAGE_URL`; a test pins the two together."""
    from decoy_engine.safe_output import SafeText

    return _typed(
        SafeText.const(
            "download the latest installer from https://trydecoy.com/download and run it with "
            "--replace; it keeps your settings."
        )
    )


def _rollback_hint() -> SafeText:
    from decoy_engine.safe_output import SafeText

    return _typed(
        SafeText.const(
            "if it was re-published under the new key, install it again with "
            "`decoy upgrade --force --version <version>`."
        )
    )


TRUST_HINT = {
    TrustCode.KEY_REVOKED: installer_hint,
    TrustCode.ROTATION_UNAVAILABLE: installer_hint,
    TrustCode.FORMAT_UNKNOWN: installer_hint,
    TrustCode.ROLLBACK_KEY_ROTATED: _rollback_hint,
}


# --- `first_install` ---------------------------------------------------------------------------
# The reason inside `first_install: refused (<reason>)`: a phrase below or a `TrustCode` value.


def reason_document_unreadable() -> SafeText:
    from decoy_engine.safe_output import SafeText

    return _typed(SafeText.const("document unreadable"))


def reason_trust_state_unreadable() -> SafeText:
    from decoy_engine.safe_output import SafeText

    return _typed(SafeText.const("trust state unreadable"))


def reason_document_rejected() -> SafeText:
    from decoy_engine.safe_output import SafeText

    return _typed(SafeText.const("document rejected"))


def reason_no_pinned_key() -> SafeText:
    from decoy_engine.safe_output import SafeText

    return _typed(SafeText.const("no pinned release key"))


def reason_stale_or_expired() -> SafeText:
    from decoy_engine.safe_output import SafeText

    return _typed(SafeText.const("stale or expired document"))


def reason_replace_no_existing_install() -> SafeText:
    from decoy_engine.safe_output import SafeText

    return _typed(SafeText.const("replace_no_existing_install"))


def reason_trust_code(code: TrustCode) -> SafeText:
    return token_text(code.value)


def install_busy() -> SafeText:
    """The line for a held install lock. `lock.BUSY_MESSAGE` is the same words; a test pins them."""
    from decoy_engine.safe_output import SafeText

    return _typed(
        SafeText.const(
            "another install/upgrade/repair is in progress for this installation; "
            "wait for it to finish and re-run (the existing runtime is untouched)"
        )
    )
