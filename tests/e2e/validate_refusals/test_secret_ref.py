"""`decoy validate` refuses a malformed `mask_secret_ref`, as `decoy run` does.

Only the reference's shape is checked: the secret is not read. The text never echoes the value.

Mutation: dropping the check from the gate's config layer turns these red.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from tests.e2e.validate_refusals._project import decoy, write


@pytest.mark.parametrize(
    ("ref", "code"),
    [
        ("bogus:CANARYREF", "secret_provider_unknown"),
        ("env:", "bad_secret_ref"),
        ("file:", "bad_secret_ref"),
        ("CANARYREF", "bad_secret_ref"),
        (12345, "bad_secret_ref"),
        ("vault://CANARYREF", "secret_provider_unknown"),
    ],
)
def test_a_malformed_reference_is_refused(tmp_path: Path, ref: object, code: str) -> None:
    cfg = write(tmp_path, lambda d: d["global_settings"].update(mask_secret_ref=ref))

    for command in (["validate"], ["validate", "config"]):
        result = decoy(*command, cfg, "--json")
        assert result.exit_code == 1, result.output
        assert code in [m["code"] for m in json.loads(result.stdout)["messages"]]
        assert "CANARYREF" not in result.output
        assert "12345" not in result.output


def test_a_well_formed_reference_is_not_read(tmp_path: Path) -> None:
    cfg = write(tmp_path, lambda d: d["global_settings"].update(mask_secret_ref="env:DECOY_UNSET"))

    result = decoy("validate", cfg)

    assert result.exit_code == 0, result.output
