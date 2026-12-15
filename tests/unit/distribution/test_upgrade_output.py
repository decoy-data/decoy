"""What `decoy upgrade` prints when the trust decision refuses (AT-UK1-9 and AT-UK1-16).

Each reason code is reached through a real scenario. The human line and the `--json` object carry
the code and fixed text, and nothing from the document, the keys, the state or the exception.
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable
from types import SimpleNamespace

import pytest
import typer
from tests.conftest import public_pem
from tests.unit.distribution._channel import (
    DOC_URL,
    FUTURE,
    Channel,
    fp,
    statement_field,
)

from decoy.cli import upgrade as upgrade_mod
from decoy.distribution import release_key, signing, trust_state
from decoy.distribution import version_document as vd
from decoy.distribution.errors import TrustCode

MARKER = "MARKER-7c1e"
D6_HUMAN = (
    "error: [upgrade_format_unknown] the update channel uses a format this decoy cannot read: "
    "UnknownFormat. hint: download the latest installer from https://trydecoy.com/download "
    "and run it with --replace; it keeps your settings."
)
D6_JSON = {
    "command": "upgrade",
    "status": "error",
    "error": "the update channel uses a format this decoy cannot read: UnknownFormat.",
    "code": "upgrade_format_unknown",
    "hint": (
        "download the latest installer from https://trydecoy.com/download "
        "and run it with --replace; it keeps your settings."
    ),
}


def _k2(ch: Channel) -> str:
    return statement_field(ch.pins.b, main=ch.pins.k2, revokes=[ch.pins.k1])


def _signature_invalid(ch: Channel) -> tuple[str, ...]:
    ch.publish(ch.pins.k3)
    return ()


def _key_revoked(ch: Channel) -> tuple[str, ...]:
    ch.publish(ch.pins.k1, statement=_k2(ch))
    return ()


def _rotation_invalid(ch: Channel) -> tuple[str, ...]:
    forged = statement_field(ch.pins.k1, main=ch.pins.k2, revokes=[ch.pins.k1])
    ch.publish(ch.pins.k2, statement=forged)
    return ()


def _rotation_replayed(ch: Channel) -> tuple[str, ...]:
    decision = SimpleNamespace(
        main_pem=public_pem(ch.pins.k3),
        epoch=3,
        revoked=frozenset({fp(ch.pins.k1), fp(ch.pins.k2)}),
    )
    trust_state.write_trust_state(ch.home, decision, latest="1.0.0", document_serial=1)
    ch.publish(ch.pins.k3, statement=_k2(ch))
    return ()


def _rotation_unavailable(ch: Channel) -> tuple[str, ...]:
    ch.pins.backup_file.write_text(
        "-----BEGIN PUBLIC KEY-----\n" + release_key.BACKUP_PLACEHOLDER_MARKER + "\n"
    )
    ch.publish(ch.pins.k1, statement=_k2(ch))
    return ()


def _format_unknown(ch: Channel) -> tuple[str, ...]:
    ch.publish(ch.pins.k1, schema="cli-version-document/v2-" + MARKER)
    return ()


def _rollback_key_rotated(ch: Channel) -> tuple[str, ...]:
    ch.publish(ch.pins.k1, version="98.0.0")
    assert ch.run().exit_code == 0
    ch.publish(ch.pins.k2, version="99.0.0", serial=6, statement=_k2(ch))
    assert ch.run().exit_code == 0
    ch.pins.main_file.write_text(public_pem(ch.pins.k2), encoding="utf-8")
    return ("--version", "98.0.0")


SCENARIOS: dict[TrustCode, Callable[[Channel], tuple[str, ...]]] = {
    TrustCode.SIGNATURE_INVALID: _signature_invalid,
    TrustCode.KEY_REVOKED: _key_revoked,
    TrustCode.ROTATION_INVALID: _rotation_invalid,
    TrustCode.ROTATION_REPLAYED: _rotation_replayed,
    TrustCode.ROTATION_UNAVAILABLE: _rotation_unavailable,
    TrustCode.FORMAT_UNKNOWN: _format_unknown,
    TrustCode.ROLLBACK_KEY_ROTATED: _rollback_key_rotated,
}


def test_every_trust_code_has_a_scenario_and_a_text() -> None:
    assert set(SCENARIOS) == set(TrustCode)
    assert set(upgrade_mod.TRUST_TEXT) == set(TrustCode)


@pytest.mark.parametrize("code", list(TrustCode), ids=lambda c: c.value)
def test_a_refusal_prints_its_code_and_nothing_from_the_inputs(
    channel: Channel, code: TrustCode
) -> None:
    args = SCENARIOS[code](channel)
    before = channel.snapshot()
    pem_head = "-----"
    fingerprints = {fp(k) for k in (channel.pins.k1, channel.pins.k2, channel.pins.k3)}

    human = channel.run(*args)
    machine = channel.run(*args, json_out=True)

    assert human.exit_code == machine.exit_code == 3
    assert channel.snapshot() == before
    payload = json.loads(machine.stdout)
    assert payload["command"] == "upgrade" and payload["status"] == "error"
    assert payload["code"] == code.value
    assert set(payload) <= {"command", "status", "error", "code", "hint"}
    assert f"[{code.value}]" in human.stderr
    for text in (human.stdout + human.stderr, machine.stdout + machine.stderr):
        assert pem_head not in text and MARKER not in text
        assert not any(f in text for f in fingerprints)
        assert not re.search(r"\b[0-9a-f]{64}\b", text)
        assert "refusing (upgrade_" not in text  # the exception text of a TrustRefusal
        urls = set(re.findall(r"https?://[^\s\"']+", text))
        assert urls <= {vd.DOWNLOAD_PAGE_URL}


@pytest.mark.parametrize("code", list(TrustCode), ids=lambda c: c.value)
def test_the_exit_carries_no_exception_chain(channel: Channel, code: TrustCode) -> None:
    args = SCENARIOS[code](channel)
    version = args[1] if args else None

    with pytest.raises(typer.Exit) as raised:
        upgrade_mod.upgrade(
            version=version,
            check=False,
            force=False,
            url=DOC_URL,
            json_=False,
            quiet=True,
            verbose=False,
        )

    assert raised.value.exit_code == 3
    assert raised.value.__cause__ is None and raised.value.__context__ is None


def test_signature_invalid_keeps_todays_text(channel: Channel) -> None:
    channel.publish(channel.pins.k3)

    result = channel.run()

    assert "[upgrade_signature_invalid]" in result.stderr
    assert "version-document signature INVALID -- refusing (possible tampering)." in result.stderr


# ------------------------------------------------------------------ AT-UK1-9
def _normalized(text: str) -> str:
    return " ".join(text.split())


def _assert_d6(ch: Channel) -> None:
    before = ch.snapshot()
    human = ch.run()
    machine = ch.run(json_out=True)
    assert human.exit_code == machine.exit_code == 3
    assert _normalized(human.stderr) == D6_HUMAN
    assert json.loads(machine.stdout) == D6_JSON
    assert MARKER not in human.stderr + machine.stdout
    assert ch.snapshot() == before


def test_a_trusted_document_of_another_format_gets_the_fixed_text(channel: Channel) -> None:
    channel.publish(channel.pins.k1, schema="cli-version-document/v2-" + MARKER)
    _assert_d6(channel)


def test_an_untrusted_document_of_another_format_gets_the_same_text(channel: Channel) -> None:
    channel.publish(channel.pins.k3, schema="cli-version-document/v2-" + MARKER)
    _assert_d6(channel)


def test_a_statement_of_another_format_gets_the_same_text(channel: Channel) -> None:
    other = statement_field(
        channel.pins.b,
        main=channel.pins.k2,
        revokes=[channel.pins.k1],
        schema="cli-key-rotation/v2-" + MARKER,
    )
    channel.publish(channel.pins.k2, statement=other)
    _assert_d6(channel)


def test_a_document_with_no_schema_is_still_rejected_not_unknown(channel: Channel) -> None:
    body = signing.canonical_bytes({"serial": 5, "expires": FUTURE})
    channel.serve_raw(body, channel.pins.k1)

    error = channel.error()

    assert error["code"] == "upgrade_document_rejected"
