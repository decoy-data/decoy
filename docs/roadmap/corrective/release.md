# Release, packaging and signing

Status: current

Part of the corrective backlog: [index](../corrective-backlog.md). Item format and how to add an item are in the index.

Themes (added 2026-12-11; the counts come from keyword matching, so read them as rough):

1. Release build script hardening: about 10 items, imp M, size S. One pass over the bundle script: clean the destination first, return only the wheels the build made, pass proxy variables through. Order: see the [placement table](../releases-1x/section-5.md#corrective-themes-placed-elsewhere).
2. Signing keys and upgrade path: about 13 items, imp H, size M. Generate the key runbook from a step table, call `check-keys` from a CI workflow, and run the BSD and macOS fingerprint path on the Mac. A broken upgrade path locks users out, so this ranks high. Placed 2026-12-11: see the [placement table](../releases-1x/section-5.md#corrective-themes-placed-elsewhere).
3. License and SBOM gates: about 5 items, imp L, size S. Pin a hash of the license text and widen the license-id pattern.
4. Installer, doctor and update check: about 3 items, imp H, size S. DOCTOR-NATIVE: `decoy doctor` must report the companion, because the companion is required. Small and user-facing. Order: see the [placement table](../releases-1x/section-5.md#corrective-themes-placed-elsewhere).
5. Single notes: about 3 items, imp L, size S each. Notes that fit no theme. Fix each one when its file is next touched, or close it as a record.

- [#457, 2026-11-10] test_dp_prior_release_rows _ALL_ROWS omits retained row b9b42047 (pre-existing); add it to the expected list. [bucket: 1.x patch]
- [#553, 2026-11-12] native companion NOTICE for Rust crate attribution; one sentry for license consistency across engine pyproject, native pyproject, Cargo.toml and artifact legal files; engine pyproject.toml is 1065 lines (pre-existing); dated July DPS plans still say Apache-2.0 (historical). [bucket: 1.x patch]
- [24zc, 2026-11-11] `tests/unit/test_sbom_script.py:33,61,90` keeps a local requirements parser beside `scripts/release/sbom_checks.py:56,107`. Pre-existing duplicate; fold into the one parser after V1. [bucket: 1.x patch]
- [94 S0a2, 2026-12-03] `build_bundle.py` emits `release_identity_mismatch`, but the release-code guard does not walk that module. Add it to `WALKED`.
- [94 S0a2, 2026-12-03] `_rel_inputs.py` and two release tests import `StepFailed` from `_verified_install`. Use the public `packaging_tools.verified_install` export.
- [94 S0a2, 2026-12-03] `_rel_inputs.py` fetch_engine_source: a dest that is a regular file raises NotADirectoryError, not a coded StepFailed.
- [94 S0a2, 2026-12-03] `finish_bundle`: when signing or tarring fails, an old tarball from an earlier run stays at the output path.
- [94 S0a2, 2026-12-03] `child_env` allowlist drops HTTPS_PROXY/HTTP_PROXY/NO_PROXY, so pip and git fail behind a corporate proxy (GitHub runners are fine). Document it or allowlist the proxy variables.
- [94 S0a2, 2026-12-03] `build_wheels` returns every *.whl in dest, including leftovers; S0a4 must pass a fresh dest.
- [94 S0a2, 2026-12-03] `extractall(filter="data")` needs Python 3.10.12+ / 3.11.4+ on the build host; state this in the host requirements.
- [94 S0a2 plan, 2026-12-03] open_stage compares with compute_manifest, which skips __pycache__/.pyc; finish_bundle still tars them. Prefer manifest.verify_manifest (refuses caches and unexpected files).
- [94 S0a2 plan, 2026-12-03] SHA256SUMS lists a wheel the release lacks (FileNotFoundError) or a non-wheel name (InvalidWheelFilename): raw exceptions; map to native_sums_mismatch / native_wheel_unmatched.
- [94 S0a2 plan, 2026-12-03] Unverified: whether the engine native signing key equals the CLI release_key.pub.pem (both placeholders); a mismatch fails closed.
- [DOCTOR-NATIVE, 2026-12-11] `decoy doctor` has no companion row and prints "All checks passed" with no companion. (source: CLI groups/release.md#DOCTOR-NATIVE)
- [NO-ROW, 2026-11-16] Each release adds one certified-stack row per profile to `quality/dp_provenance.py`, which sits at the 600-line goal. 0.27.0 hit 602 and was fixed by folding comment prose. The next release will hit it again. Class fix: move the per-release certified rows into a data file (JSON beside the module, loaded once), so a release adds data, not code lines. Small; do it before 0.28.0 if it fails again.
- [License, 2026-11-02] `_expr_ok` does not strip parentheses in SPDX expressions (fails closed); `BSD-family-unspecified-clause` in policy JSON but not in the prose; `import_module(name="sdv")` keyword form bypasses the SDV sentry. [bucket: 1.x patch]
- [PASSPORT-KEY, 2026-11-02] signing.py imports private `_renameat2_noreplace` across packages; promote to neutral fs-util module (also drops google import from signing path). [bucket: 1.x patch]
- [pp1, 2026-11-02] signing import pulls cloud SDK exceptions (Google warning); _generate_and_claim docstring still says hard-link-only (signing.py:112). [bucket: 1.x patch]
- [PROCESS, 2026-12-03] release 0.28.7 was stamped without a CLI `--cli-pins` candidate, so it has no certified DP CLI runtime row. Add a release-checklist step or a sentry: an engine release that moves a CLI-visible pin (faker) must carry a CLI candidate row.
- [RW-C1, 2026-11-15] DESIGN (pre-existing): `distribution/installer.py:231` urlopen uses the default UA and follows redirects (plan line 598). [bucket: 1.x patch]
- [RW-C1, 2026-11-15] DESIGN (do in RW-C2a): `_update_check._canonical` duplicates `version_document._parse`; add public `version_document.canonical_version` with one error set (InvalidVersion, TypeError, ValueError) and call it from both. [bucket: 1.x patch]
- [SBOM lock-mode, 2026-12-11] SBOM lock-mode refusal prints package names. (source: CLI inbox.md)
- [UK1d, 2026-12-02] the `--probe` call-form check misreads a bundle built at the unreleased 5043095a (usage status 2). Only released bundles matter. The legacy first_install call inherits stderr and can print document expiry or serial values on refusal (pre-existing).
- [UK2a, 2026-12-06] release_key.py committed_main_pem/committed_backup_pem duplicate the pin read and placeholder check and file/marker maps at :64/:89/:100; share them (DESIGN).
- [UK2a, 2026-12-06] sign_release.py build_parser planned for UK3 docs sentry is still local to main ; land with UK3.
- [UK2b, 2026-12-06] no workflow calls check-keys yet; only the UK3 manual ceremony.
- [UK3, 2026-12-06] runbook steps pinned by per-step digests; generate the runbook from a machine-readable step table instead.
- [UPGRADE-KEY UK1d, 2026-12-02] Corrupt trust_state.json plus `install.sh --replace` from a cached installer whose pinned key an earlier rotation revoked still accepts a statement-less document signed by that revoked key. Needs an attacker with a revoked key (hostile case, outside the V1 threat model). Refusing statement-less recovery would break recovery for installs that never rotated; a V2 design must solve both.
- [UPGRADE-KEY UK1d, 2026-12-02] Stock macOS `pkeyutl -rawin` (pre-existing). Shell messages print serials and URLs (pre-existing).
- [UPGRADE-KEY UK1d, 2026-12-02] Shell revoked_keys grep misses a multi-line or nested array; `sha256_of` hides a pipeline status (covered by the length and charset check).
- [UPGRADE-KEY UK1d, 2026-12-02] BSD dd/od/wc fingerprint path not run on a Mac yet; hatchling missing on nodes so test_wheel_ships_pins.py skips (AT-UK1-19 wheel half unexercised).
- [UPGRADE-KEY UK3, 2026-12-06] engine native-companion-release.yml sign-publish signs and un-drafts in one job, so the K2 companion release is public at ceremony step 11a, before the step 12 checks. No install reads it. Split sign and publish into separate approvals.
- [NO-ROW, 2026-11-15] engine LICENSE checked only for the FSL id; pin a sha256 of the verbatim FSL text. [bucket: 1.x patch]
- [NO-ROW, 2026-11-15] license-id regex misses Mozilla Public License, ISC, Unlicense, CC/CC0, EPL (CLI and engine metadata tests). [bucket: 1.x patch]
