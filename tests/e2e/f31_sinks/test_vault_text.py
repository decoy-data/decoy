"""F31 AC1g1: the vault commands show typed text for a token-vault refusal."""

from __future__ import annotations

import pytest

from decoy._safe_messages import coded_failure, message_of
from decoy.cli._token_vault import LocalTokenVault, TokenVaultError


def test_token_vault_error_carries_typed_text(tmp_path) -> None:
    missing = tmp_path / "gone.db"
    with pytest.raises(TokenVaultError) as raised:
        LocalTokenVault(missing, create=False)
    assert raised.value.code == "vault_not_found"
    assert str(raised.value).startswith("token vault ")
    assert "does not exist" in str(raised.value)


def test_a_plain_string_cannot_build_a_token_vault_error() -> None:

    error = TokenVaultError("vault_busy", "plain text")  # type: ignore[arg-type]
    assert message_of(error) is None
    assert "plain text" not in str(error)


def test_coded_failure_leads_with_the_code_and_reads_no_exception_text(tmp_path) -> None:
    with pytest.raises(TokenVaultError) as raised:
        LocalTokenVault(tmp_path / "gone.db", create=False)
    line = str(coded_failure(raised.value))
    assert line.startswith("vault_not_found: token vault ")
    plain = ValueError("DECOY_CANARY_F31_G1_8K2M")
    assert "DECOY_CANARY_F31_G1_8K2M" not in str(coded_failure(plain))
