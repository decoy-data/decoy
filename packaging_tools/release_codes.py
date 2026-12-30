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
    # candidate.py: the release-set verifier.
    preflight_placeholder_key = "preflight_placeholder_key"
    candidate_set_mismatch = "candidate_set_mismatch"
    candidate_sidecar_invalid = "candidate_sidecar_invalid"
    candidate_document_invalid = "candidate_document_invalid"
    candidate_installer_key = "candidate_installer_key"
    candidate_rotation_mismatch = "candidate_rotation_mismatch"
    candidate_bundle_key = "candidate_bundle_key"
    candidate_bundle_identity = "candidate_bundle_identity"
    candidate_sbom_invalid = "candidate_sbom_invalid"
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
    smoke_models_failed = "smoke_models_failed"
    smoke_ner_failed = "smoke_ner_failed"
    smoke_geo_failed = "smoke_geo_failed"
    smoke_imports_failed = "smoke_imports_failed"
    smoke_date_shift_failed = "smoke_date_shift_failed"
    smoke_mimesis_failed = "smoke_mimesis_failed"
    smoke_dp_fit_failed = "smoke_dp_fit_failed"
    smoke_dp_not_certified = "smoke_dp_not_certified"
    smoke_slot_dirty = "smoke_slot_dirty"
    smoke_step_error = "smoke_step_error"
    smoke_temp_root_left = "smoke_temp_root_left"
    # smoke_published.py: the smoke of the public release.
    smoke_download_failed = "smoke_download_failed"
    smoke_checkout_mismatch = "smoke_checkout_mismatch"
    smoke_published_mismatch = "smoke_published_mismatch"
    smoke_online_install_failed = "smoke_online_install_failed"
    # build_bundle.py: the files a bundle carries at its root.
    bundle_legal_file_missing = "bundle_legal_file_missing"
    # build_bundle.py: a packed bundle holds a hit of `ci/hygiene.toml`, or the rule is unread.
    bundle_internal_file = "bundle_internal_file"
    # scripts/release/_rel_inputs.py: the pinned release inputs and the one subprocess boundary.
    release_tool_refused = "release_tool_refused"
    release_tool_failed = "release_tool_failed"
    release_identity_mismatch = "release_identity_mismatch"
    native_sums_mismatch = "native_sums_mismatch"
    native_wheel_unmatched = "native_wheel_unmatched"
    native_abi_mismatch = "native_abi_mismatch"
    ner_model_mismatch = "ner_model_mismatch"
    ner_model_missing = "ner_model_missing"
    lock_platform_mismatch = "lock_platform_mismatch"
    wheel_closure_mismatch = "wheel_closure_mismatch"
    interpreter_version_mismatch = "interpreter_version_mismatch"
    stage_member_unsafe = "stage_member_unsafe"
    stage_manifest_mismatch = "stage_manifest_mismatch"
    dest_not_fresh = "dest_not_fresh"
    interpreter_target_mismatch = "interpreter_target_mismatch"
    # scripts/release/_rel_chain.py and _rel_key.py: the version chain and the signing key.
    version_chain_mismatch = "version_chain_mismatch"
    sign_key_mismatch = "sign_key_mismatch"
    # scripts/release/rel_commands/preflight.py: may this tag run build a release.
    release_ref_refused = "release_ref_refused"
    release_off_main = "release_off_main"
    # scripts/release/rel_commands/check_settings.py: the live repository settings.
    release_settings_unsafe = "release_settings_unsafe"
    # packaging_tools/release_net.py and scripts/release/_rel_host.py.
    release_fetch_failed = "release_fetch_failed"
    publish_release_conflict = "publish_release_conflict"
    # channel_document.py: the live channel document and the served channel files.
    channel_unreadable = "channel_unreadable"
    channel_document_mismatch = "channel_document_mismatch"
    # release_evidence.py and release_inventory.py: what one run hands to the next.
    release_evidence_invalid = "release_evidence_invalid"
    release_inventory_mismatch = "release_inventory_mismatch"
    # scripts/release/_rel_publish.py: the publish order and the public byte check.
    publish_digest_mismatch = "publish_digest_mismatch"
    publish_asset_unavailable = "publish_asset_unavailable"
    publish_asset_oversize = "publish_asset_oversize"
    # scripts/release/_rel_run.py and _rel_version.py: the dispatched run and its documents.
    run_identity_mismatch = "run_identity_mismatch"
    publish_prerelease_refused = "publish_prerelease_refused"
    publish_version_refused = "publish_version_refused"
    publish_run_too_old = "publish_run_too_old"
    rollback_refused = "rollback_refused"
    rollback_key_rotated = "rollback_key_rotated"
    # scripts/release/_rel_web.py: the decoy-web commit and its branch.
    web_commit_identity_mismatch = "web_commit_identity_mismatch"
    web_files_mismatch = "web_files_mismatch"
    web_push_refused = "web_push_refused"
    # scripts/release/rel_commands/admit.py and check_channel.py: the inputs of a dispatched run
    # and the daily watch of the live channel document.
    dispatch_input_refused = "dispatch_input_refused"
    channel_renewal_due = "channel_renewal_due"
    channel_serial_behind = "channel_serial_behind"
    # signed_checks.py and _test_channel.py: why a signed-document check could not start.
    signed_check_input_unreadable = "signed_check_input_unreadable"
    signed_check_input_signature = "signed_check_input_signature"
    signed_check_input_manifest = "signed_check_input_manifest"
    signed_check_pin_missing = "signed_check_pin_missing"
    signed_check_foreign_pin = "signed_check_foreign_pin"
    signed_check_copy_differs = "signed_check_copy_differs"
    signed_check_key_changed = "signed_check_key_changed"
    signed_check_wrong_platform = "signed_check_wrong_platform"
    signed_check_not_older = "signed_check_not_older"
    signed_check_record_exists = "signed_check_record_exists"
    signed_check_record_folder_missing = "signed_check_record_folder_missing"


_VALUES = frozenset(member.value for member in ReleaseCode)


def registered(text: str) -> str | None:
    """`text` when it is a registered code, else None. The one test of whether the text of an
    exception may be shown: any other text could carry a value."""
    return text if text in _VALUES else None
