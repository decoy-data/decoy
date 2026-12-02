"""The one registry of release refusal codes.

Every code the release modules write (`candidate.py`, the smoke harness and, as they land, the
`scripts/release/_rel_*.py` modules) is a member here. `tests/unit/release/test_release_codes.py`
walks those modules and fails when one emits a code that is not a member, or a member is emitted
nowhere. A slice that adds an emitter adds its codes in the same change.
"""

from __future__ import annotations

import enum


class ReleaseCode(enum.Enum):
    """A refusal code. The value is the text a person sees, and it equals the member name."""

    # candidate.py: the candidate listing and the checksum list.
    candidate_set_incomplete = "candidate_set_incomplete"
    sha256sums_malformed = "sha256sums_malformed"
    duplicate_key = "duplicate_key"
    candidate_fields = "candidate_fields"
    candidate_schema = "candidate_schema"
    candidate_field_type = "candidate_field_type"
    # smoke_install.py: the candidate smoke harness.
    smoke_candidate_mismatch = "smoke_candidate_mismatch"
    smoke_version_document_invalid = "smoke_version_document_invalid"
    smoke_install_failed = "smoke_install_failed"
    smoke_placeholder_key = "smoke_placeholder_key"
    smoke_engine_version = "smoke_engine_version"
    smoke_version_mismatch = "smoke_version_mismatch"
    smoke_doctor_failed = "smoke_doctor_failed"
    smoke_native_route = "smoke_native_route"
    smoke_template_failed = "smoke_template_failed"
    smoke_step_error = "smoke_step_error"
    smoke_temp_root_left = "smoke_temp_root_left"
