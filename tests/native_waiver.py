"""The one place a test waives the native-companion requirement.

CI and the vm-run venvs have no companion (TEST-RUNBOOK). `tests/conftest.py` applies the waiver to
every test that is not about COMPANION-REQUIRED, and the S2-0 digest recorder applies it so its
digests are the ones CI sees.
"""

from __future__ import annotations

import pytest


def waive_companion_requirement(patch: pytest.MonkeyPatch) -> None:
    patch.setattr("decoy._native_gate.require_companion", lambda **_: None)
