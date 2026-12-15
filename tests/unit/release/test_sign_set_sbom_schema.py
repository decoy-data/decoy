"""The schema check the signer runs is the real one: `sbom.sh --validate`, not a stub.

The fixture SBOM that the signing tests sign must be a valid CycloneDX 1.6 document, and a
document without `specVersion` must fail the same call. Needs `uv` and the tool wheels, like
`tests/unit/test_sbom_script.py`.
"""

from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest
from packaging_tools.verified_install import StepFailed
from tests.unit.release._set_fixture import TARGETS, sbom_document, target_dependency
from tests.unit.release._sign_fixture import rel_inputs


def _write(tmp_path: Path, document: dict) -> Path:
    path = tmp_path / "sbom.cdx.json"
    path.write_text(json.dumps(document), encoding="utf-8")
    return path


def _document() -> dict:
    return sbom_document("1.0.0", (target_dependency(TARGETS[0]),))


def test_the_signing_fixture_sbom_is_valid_cyclonedx_1_6(tmp_path: Path) -> None:
    # Fail, do not skip: a gate that silently stops running is worse than a red one.
    assert shutil.which("uv"), "uv is required on PATH to run the SBOM tests"
    assert _document()["specVersion"] == "1.6"
    rel_inputs.validate_sbom_file(_write(tmp_path, _document()))


def test_an_sbom_without_spec_version_fails_the_real_validator(tmp_path: Path) -> None:
    assert shutil.which("uv"), "uv is required on PATH to run the SBOM tests"
    document = _document()
    del document["specVersion"]
    with pytest.raises(StepFailed) as refusal:
        rel_inputs.validate_sbom_file(_write(tmp_path, document))
    assert refusal.value.code == "candidate_sbom_invalid"


def test_a_valid_1_5_sbom_fails_the_real_validator(tmp_path: Path) -> None:
    # The build stage checks against 1.6, not against the version the document declares.
    assert shutil.which("uv"), "uv is required on PATH to run the SBOM tests"
    document = _document()
    document["specVersion"] = "1.5"
    with pytest.raises(StepFailed) as refusal:
        rel_inputs.validate_sbom_file(_write(tmp_path, document))
    assert refusal.value.code == "candidate_sbom_invalid"
