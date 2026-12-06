Status: plan

# UPGRADE-KEY: update-channel key rotation (roadmap row UPGRADE-KEY)

Owner: Cam. Author: Opus planner (revisions 1 to 3), Fable planner (revision 4). Date: 2026-11-19.
Revision 4, 2026-12-06 (answers the Codex review of UK2 and UK3: NO-GO with 4 V1, 1 DESIGN and
V2-LOG notes). Revision 4.1, 2026-12-06, answers Dennis round 1 on revision 4 (NO-GO with 1 V1,
1 DESIGN, 1 V2-LOG; the four Codex V1 findings confirmed closed). Revision 4.2, 2026-12-06, is the
advisor redesign for the one V1 left open by Codex round 2 on revision 4.1 (the review cap was
reached). Revision 4.3, 2026-12-06, closes the V1 that Codex found on revision 4.2, and revision 4.4 the one it found on 4.3.
Revision 3 answered Dennis round 2.

Rules consulted: `dev-rules/README.md`, `00-universal.md`, `risk-and-exceptions.md`,
`development-loop.md`, `profiles/local-operations.md`, `workspace-and-vcs.md`, `reuse-first.md`,
`exploration.md`, `scope-discipline.md`, `proportionality.md`, `verification.md`, `code-review.md`,
`feature-dev.md`, `api-and-compatibility.md`, `security.md`, `release-and-rollback.md`,
`observability-and-resilience.md`, `config-secrets-and-supply-chain.md`, `testing.md`,
`cross-cutting-concerns.md`, `architecture.md`, `documentation.md`, and
`catalogs/recurring-defects.md`; owner memory
rules: V1 bar, PLAN defines acceptance tests, sentry over prose, root cause not patch, commit message
standard, test depth T0 to T4, one test runner per box, no em-dashes.

Bases: CLI `origin/main` at `ccc5540a`, read with `git show` from `wt-plan-upgrade-key`;
`origin/plan/cli-rel` at `d46cb9c7`; and the `origin/plan/release-chain` and
`origin/plan/win-feas` refs fetched on 2026-11-19. Revision 4 read the UK2 and UK3 inputs again on
CLI `origin/main` at `3cdc4fcc` (UK1a to UK1d merged) and on engine `origin/main`
(`.github/release-keys/README.md`, `native-companion-release.yml`); the line numbers in D10, 4.9 to
4.11, 8.2 and 8.4 are from `3cdc4fcc`. Notation: `C:` is CLI `src/decoy/`, `PT:` is CLI
`packaging_tools/`, `CT:` is CLI `tests/`.

Plans this one builds on: `plan/cli-rel` (row 94, `release.yml`, S0 with its `publish`, `resign` and
`rollback` modes), `plan/release-chain` (row 88, 88-O offline upgrade, 47-B), `plan/mac-ed25519`
(SSHSIG sidecar), `plan/rel-gate` revision 3 (G0 to G8, frozen surfaces), `plan/win-feas`
revision 3 (CW1 locks, CW3 prune). Roadmap: `docs/roadmap/groups/release.md` rows 88, UPGRADE-KEY,
93 (REL-GATE) and 94 (CLI-REL); `docs/roadmap/decisions.md:10-11`.

Owner decision (2026-11-18, option B), word for word: "the CLI pins a main release key plus an
offline backup key; a document signed by the backup can name a new main key and revoke the old one;
an unknown version-document format gives a coded 'download the latest installer' message. The owner
must create the backup key and keep it offline."

Risk: R2 overall (the install and upgrade trust path, a signing key, a frozen contract that a 1.0
install reads forever). Review: Dennis, then Codex. One owner task (create the backup key). No spend.

## Revision 4 changes

UK1a to UK1d are merged. Codex reviewed UK2 and UK3 of revision 3 against `3cdc4fcc` (review
output: `scratch/prs/codex-upgrade-key-uk2.out`). Every V1 and the DESIGN finding is fixed where
the fault starts, and each fix has a red-first acceptance row with an exact input.

| Finding | Bar | Resolved in | Revision 4 change |
|---|---|---|---|
| C-V1-1 The signer can leave out the key being retired | V1 | D10, F16, AT-UK2-9 (M55, M56), AT-UK2-11 (M58), UK2a | `rotation` takes the outgoing key from the committed main pin and refuses a revoke list without it, on the first and on every later rotation. It carries the committed revocations forward itself, so no input can drop one. The epoch must be exactly one above the committed one. The rule is one function in `key_rotation.py` |
| C-V1-2 `check-keys` passes an installer that pins K1 while the package and statement name K2 | V1 | D10, F17, AT-UK2-10 (M57), UK2b | `check-keys <install.sh>` compares the installer's pinned key with `release_key.pub.pem` through the one function the smoke step already uses (`PT:_verified_install.py:132`) |
| C-V1-3 The ceremony cannot provision K2 and publishes before the companion is ready | V1 | 4.9, 4.10, F18, AT-UK3-2, AT-UK2-11, X6, X7, Q7 | A 14-step procedure: K2 is made on the release workstation, the offline machine takes public files in and gives public files out, both stores are set with a resume step for each stop, and publishing stays frozen until six checks pass under K2, the native companion and the retained releases (inner manifest, repacked tarball, new digest, tag document) among them |
| C-V1-4 Lost backup key and an install already at epoch 2 | V1 | 4.11, D10 `--previous-backup-pub`, AT-UK3-3 (M59), AT-UK2-5, Q8, Q9 | Four lost-key cases. The recovery release always carries a statement signed by the new backup key, one epoch above the highest published, so `--replace` recovers a home at any stored epoch. A lost main key with B at hand uses the normal ceremony, which needs no private half of the old key |
| C-DESIGN Sentry, shared loader, drill placement | DESIGN | D10, AT-UK2-8, section 11 | The sentry guards the existing path `make_version_document.py` to `vd.build_document` to `committed_statement()` and is seeded with a real duplicate field check in the signer. `rotation` and `backup-check` share one backup-key loader. The drill is in the new subpackage `CT:e2e/key_rotation/` |
| C-V2 Red-first and shipped status | V2-LOG | 8.2, 8.4, OWNER-1, UK3 | AT-UK2-3 is marked a regression guard; shipped parts are named; the drill must use the real `rotation` output and the built version document; the readiness criterion goes into existing row 8; UK2a relaxes the custody test so the owner's real-pin commit stays one file |

Revision 4.1 (Dennis round 1 on revision 4):

| Finding | Bar | Resolved in | Revision 4.1 change |
|---|---|---|---|
| D-V1 Private key files land in the CLI checkout | V1 | 4.9 names and steps 2, 7, 8, 14; 4.11 steps 2 to 4; AT-UK3-1; UK2a | Every private key file and every generated file is written under the ceremony directory `~/decoy-ceremony/`, outside any checkout, by absolute path. UK2a adds `*.key` and `*.enc` to the root `.gitignore`. The docs sentry refuses a runbook `--out`, `--pub`, `--key` or `--backup-key-file` path inside the repository and a `.gitignore` without both patterns |
| D-DESIGN The signer reads the pins of the installed package | DESIGN | 4.9 names, steps 4 and 7; 4.11 step 3; AT-UK3-1 | The pin and statement paths come from the installed package's `__file__` (`C:distribution/release_key.py:28-29`, `key_rotation.py:48`). The runbook requires an editable install of the ceremony commit and a printed-path check before any signer command; the sentry checks both lines are there |
| D-V2 Unencrypted `K2.key` on the online workstation; `keygen` docstring | V2-LOG | 4.9 steps 12 and 14, 4.10, UK2a | The file exists from step 2 to step 14, at most the 7 days of step 1. A failed step 12 that cannot pass the same day deletes it. UK2a updates the `_cmd_keygen` docstring (`PT:sign_release.py:246-249`) to match Q7 |

Revision 4.2 (Codex round 2 on revision 4.1, output `scratch/prs/codex-uk-plan-r2.out`; advisor
redesign at the review cap). Workflow facts were read again on CLI `origin/main` at `3cdc4fcc`
(`.github/workflows/` holds only `ci.yml`, `regen-diagrams.yml` and `release-smoke.yml`, so no
release workflow or approval gate exists there yet), on `origin/plan/cli-rel` at `d46cb9c7` and on
engine `origin/main` at `82d80803`.

| Finding | Bar | Resolved in | Revision 4.2 change |
|---|---|---|---|
| C2-V1 The publish freeze blocks the signing job needed to lift it | V1 | 4.9 steps 1, 7, 11, 12 and 13; 4.10; AT-UK3-1; X6, X7 | The freeze now covers only the jobs that publish. `release.yml` puts three jobs behind `native-release`: `sign` on the tag run, and `sign-doc` and `publish` on a dispatch or the weekly schedule (CLI-REL plan lines 229 to 240). The tag run has no public side effect (lines 448 to 450). Step 1 therefore freezes `sign-doc`, `publish` and the decoy-web merge, and leaves tag-run signing open. Step 11 has a fixed order: the K2 companion is cut first, the CLI pins it, and the CLI candidate is tagged on the commit that holds that pin. Step 12 f stages the retained artifacts and step 13 publishes them. AT-UK3-1 checks the freeze wording and the order, with two seeded failures |

Revision 4.3 (Codex on revision 4.2 at `41c35726`; it confirmed that no K2 CLI update reaches
users before step 12):

| Finding | Bar | Resolved in | Revision 4.3 change |
|---|---|---|---|
| C3-V1 A scheduled `resign` run that waits on the frozen `sign-doc` approval holds the `release` concurrency group, so the 11 c tag run stays queued | V1 | 4.9 steps 1, 11 c and 14; 4.10; AT-UK3-1; X8 | The weekly `resign` schedule, the dispatches and the tag run are one workflow in one group, `concurrency: release`, no cancel (CLI-REL plan lines 229 to 239). `gh workflow disable release.yml` would also stop the tag run that 11 c needs, and the CLI-REL plan names no pause switch, so X8 asks for one: the repository variable `RELEASE_RESIGN_PAUSED`. Step 1 sets it, starts no dispatch, cancels or finishes every open `release.yml` run and proves the group is empty with one command. Step 11 c repeats that command. Step 14 deletes the variable. AT-UK3-1 fails a runbook that leaves `resign` on through 11 c or never turns it back on |

Revision 4.4 (Codex on revision 4.3 at `5de3d6ec`):

| Finding | Bar | Resolved in | Revision 4.4 change |
|---|---|---|---|
| C4-V1 The empty-group check reads only the 50 newest runs, so an older waiting run can hold the group while the check prints 0 | V1 | 4.9 steps 1 d and 11 c; AT-UK3-1 | The check asks for each open status by name (`queued`, `waiting`, `pending`, `requested`, `in_progress`) with `--status`, so a run of any age is listed. All five counts must be 0. AT-UK3-1 fails a check that has `--limit` without a status filter |

Earlier revisions. Revision 3 adopted every Dennis round 2 finding (R2-H1 to R2-H3, R2-M1 to R2-M6,
R2-L1 to R2-L5) and revision 2 every round 1 finding (R1-B1 to R1-B3, R1-H1 to R1-H2, R1-M1 to
R1-M11, R1-L1 to R1-L10). Those ids stay on the design notes and AT rows they changed; the two
change tables are in git at `6e3fa788`. Mutations M1 to M54 keep their meanings.

## 0. Summary for the owner

Today every installed CLI trusts exactly one key: the main release key in
`C:distribution/release_key.pub.pem`. If that key leaks or is lost, there is no signed way to tell
installed CLIs to trust a new one. Users would see "signature INVALID" on every upgrade and would
have to find out for themselves that they must reinstall.

This plan adds what the owner chose and nothing more:

1. The CLI pins a second public key, the backup key. Its private half stays offline with the owner.
2. The version document may carry one extra field, `key_rotation`: a small statement signed by the
   backup key that says "the main key is now K2; K1 is revoked". The CLI checks that statement
   against the pinned backup key, then checks the version document against K2. It records the new
   key, the revocation and the new epoch in `trust_state.json`, so a document signed by K1 is
   refused from then on.
3. A version document in a format this CLI does not know gives a coded refusal
   (`upgrade_format_unknown`) that tells the user to download the latest installer and run it with
   `--replace`, which installs over the old runtime and keeps the user's settings.

Eight slices: UK1a to UK1d (CLI trust core, R2, merged), UK2a to UK2c (signer, release check and
the rotation drill, R2) and UK3 (runbook and contract docs, R1). About 1,440 lines remain, each
slice under 400. One owner task: create the backup key offline before the first signed 1.0
candidate (Q2, Q3).

## 1. FRAME

### 1.1 Problem

- `C:cli/upgrade.py:84` reads one key, `release_key.pinned_public_pem()`, and uses it for the version
  document (`:112`), the bundle signature (through `installer.install_version`, `:164-172`) and the
  local rollback (`:99`). There is no second key and no way to change the key without a new install.
- The signer docstring describes a rotation that does not exist: "keep the old public key in a
  documented trust set for one deprecation window" (`PT:sign_release.py:15-17`). No code reads a
  trust set.
- An unknown `schema_version` raises `ValueError` in `C:distribution/version_document.py:118-119`,
  which `C:cli/upgrade.py:122` prints as "version document rejected: ValueError." The user is not
  told what to do, and the installer they would download refuses an existing runtime
  (`PT:install/install.sh:196-215`) and points back at `decoy upgrade`.
- 1.0 is the last chance: a 1.0 install can only ever trust what 1.0 pins (row UPGRADE-KEY).

### 1.2 Guarantee (what 1.0 promises)

- G1 Rotation. A 1.0 managed install that pins main key K1 and backup key B accepts a version
  document signed by K2 when the document carries a rotation statement, signed by B, that names K2
  as the main key and revokes K1. It then installs bundles signed by K2.
- G2 Revocation sticks. After G1, the install refuses any version document, bundle or local runtime
  whose trust rests on a revoked key, on every later run, including from a retained older runtime
  that pins K1.
- G3 Nothing else can rotate. A rotation statement that is not signed by the pinned backup key, that
  names the backup key or a revoked key as the main key, that revokes nothing, whose epoch is lower
  than one already accepted, or whose epoch equals the stored one but names a different main key, is
  refused and changes nothing.
- G4 Unknown format. A version document or rotation statement whose `schema_version` this CLI does
  not know gives exit 3 with code `upgrade_format_unknown` and the fixed text of D6. The text carries
  no value from the document.
- G5 No regression. A document signed by the pinned main key, with or without a rotation statement
  that names that same key, behaves exactly as today.
- G6 Release builds carry the backup key. Whenever the main pin is a real key, `check-keys` fails
  unless the backup pin is a real Ed25519 key, differs from the main key and is not revoked by the
  committed statement. CLI-REL's `verify_release_set` applies the same check to every candidate.
- G7 A leaked old key cannot block the new one. A serial accepted under epoch N never refuses a
  document of a verified epoch above N.
- G8 The advertised remedy works. The installer named in the D6 text, run with `--replace` on an
  existing home, installs the new runtime and keeps `settings.json` and valid `trust_state.json`.
  Corrupt trust state is replaced only after all replacement verification succeeds.

Non-goals (1.0): TUF roles, thresholds or multiple signatures; rotating the backup key itself (Q6);
rotation in a cached older `install.sh` or in `install.ps1` (a fresh installer always pins the
current key; the Windows target is gated off, `PT:install/install.ps1:47-58`); any change to the
startup update notice (it is unsigned and advisory, `C:_update_check.py:117-119`); re-signing
bundles already published (Q1); hardware tokens (Q2).

### 1.3 Failure modes this plan designs against

| # | Failure | Design answer |
|---|---|---|
| F1 | Main key leaks; attacker signs a document with K1 | Rotation revokes K1; G2 keeps it revoked in `trust_state.json` |
| F2 | Attacker strips the rotation statement and serves an old K1-signed document | The new main key and the revoked set are kept in local state, not only in the document (D5); serial and expiry refuse a replay within an epoch |
| F3 | Attacker forges a rotation statement under their own key | `signing.verify_envelope` requires the embedded key to equal the pinned backup key (`C:distribution/signing.py:79-101`) |
| F4 | A replayed older rotation (epoch 2 after epoch 3), or two different statements for one epoch | Monotonic `key_epoch` in state; a lower epoch is refused; an equal epoch must name the stored key |
| F5 | A release path drops or copies a stale `key_rotation` | The single builder `vd.build_document` sets the field from the committed statement and has no parameter to drop it (D7); CLI-REL output routes and release-set verification check it (AT-XR-1 to AT-XR-3) |
| F6 | A hostile or huge document is parsed before its signature is checked | Pre-verify parse only under a 64 KiB cap and only to pull out the rotation envelope; nothing from it is trusted until `verify_envelope` passes |
| F7 | Two upgrades race; one records a rotation while the other acts on an older decision | The trust decision is taken again inside `installer._exclusive` |
| F8 | Backup pin is the placeholder in a release build | `check-keys` fails whenever the main pin is real; at runtime a rotation in a placeholder build is refused, never silently skipped |
| F9 | A future v2 document reaches a 1.0 install | Coded `upgrade_format_unknown` with the download page and `--replace` |
| F10 | Backup key lost | Nothing breaks until the main key must change. Then the recovery release of 4.11 case 4: a new backup key, a statement signed by it, and every install runs the website installer with `--replace`. Q2 asks for two encrypted copies and a restore test |
| F11 | Attacker with leaked K1 serves a document with serial 2^53 before the rotation | The serial floor belongs to an epoch; the verified epoch-2 statement resets it (D5) |
| F12 | `install.sh` reads a nested field instead of the top-level one | `key_rotation` is one opaque base64 string; `install.sh` sees no nested JSON (D3) |
| F13 | The recovery the message advertises cannot run on an existing install | `install.sh --replace` (D11) |
| F14 | `--replace` is run against a home with no installed runtime | Coded pre-fetch refusal points at the normal install form (D11) |
| F15 | Existing `trust_state.json` is corrupt during recovery | Replacement verification finishes before an atomic trust-state reset; settings and failed attempts remain unchanged (D11) |
| F16 | The signer writes a statement that does not revoke the key being retired | The signer reads the outgoing key from the committed main pin and refuses a revoke list without it (D10, AT-UK2-9) |
| F17 | The released installer pins one key while the package and the statement name another | `check-keys` compares the installer with the committed main pin (D10, AT-UK2-10) |
| F18 | A rotation stops half way: one secret store holds K2, the other K1 | Each signer refuses a key that is not the committed pin, publishing stays frozen until the 4.9 step 12 checks pass, and each stop has a resume step (4.10, AT-UK3-2) |

## 2. Established solutions (survey)

Searches run on 2026-11-19: TUF section 5.3; OpenBSD signify rotation; Debian archive rotation and
`debian-archive-keyring`; minisign; Sigstore root signing; Android APK Signature Scheme v3. The
codebase search covered the distribution modules, both installers, signer and document builder,
plus the related plans.

- **TUF root rotation** (https://theupdateframework.github.io/specification/latest/#update-root)
  supplies the core pattern: an offline key vouches for an online key, versions are monotonic,
  accepted trust roots persist, key ids are hashes, and a key change resets the old metadata floor.
  This plan omits thresholds, roles, chain files and root expiry. Unlike TUF, backup B alone signs
  the statement because K1 may be compromised; cumulative revocations allow skipped epochs; an
  equal epoch must name the stored key. The repo already uses TUF serial and expiry checks.
- **signify** (https://flak.tedunangst.com/post/signify) and **Debian archive keys**
  (https://ftp-master.debian.org/keys.html) introduce the next key through existing trust. This plan
  does not use per-release keys, a keyring package or double signatures. **minisign** has no rotation
  protocol, matching the CLI's current limitation.
- **Sigstore root signing** (https://github.com/sigstore/root-signing) supplies the offline recorded
  ceremony. Hardware keyholders are later work. **Android v3**
  (https://source.android.com/docs/security/features/apksigning/v3) uses old-key lineage, rejected
  here because a compromised K1 cannot vouch for K2.

Result: TUF's root-key pattern is reduced to one offline backup, one cumulative statement, one epoch
and serial floor, one stored main key and one revoked set. Existing `signing.py` performs all crypto.

## 3. Design notes

D1. **One offline backup key, pinned.** `C:distribution/release_backup_key.pub.pem` sits beside
`release_key.pub.pem`. It holds the placeholder `__DECOY_RELEASE_BACKUP_PUBLIC_KEY__` until the owner
creates the key (Q2); then the real public half is committed (it is public, so no injection step is
needed). `release_key.pinned_backup_pem()` follows the rules of `pinned_public_pem()`
(`C:distribution/release_key.py:37-63`) with one stricter rule (R1-L3): the dev override
`DECOY_RELEASE_BACKUP_PUBKEY_FILE` is honored only while both the backup pin and the main pin are
the placeholder, with the same warning. Otherwise the override is ignored with a warning, so no
environment variable can add a backup key to a build that pins a real main key. A build whose backup
pin is the placeholder raises `NoPinnedKeyError`, which matters only when a rotation needs the
backup key. The environment seams are for placeholder dev builds only. Tests do not depend on them:
one shared fixture in existing `CT:conftest.py` monkeypatches `release_key._KEY_FILE`, the new
module-level backup-key path and the module-level path read by
`key_rotation.committed_statement()`. The fixture definition lands in UK1a before its UK1b
`key_rotation` consumer, as an explicitly paired later-slice consumer. It is used by every
rotation acceptance row and remains valid after the real main and backup pins are committed
(R2-H3).

D2. **The rotation statement.** A signed envelope in the format `signing.verify_envelope` already
checks (`{alg, payload, signature, public_key}`, `C:distribution/signing.py:79`). Payload:

```json
{
  "schema_version": "cli-key-rotation/v1",
  "epoch": 2,
  "main_key": "-----BEGIN PUBLIC KEY-----\n...\n-----END PUBLIC KEY-----\n",
  "revokes": ["<sha256 hex of the raw 32-byte Ed25519 key>"],
  "issued": "2027-03-01T00:00:00Z"
}
```

`epoch` 1 is the pinned key; a statement has `epoch >= 2`. `revokes` is cumulative: the statement for
epoch 3 lists K1 and K2, so a client that missed epoch 2 still revokes both. `issued` is for people;
nothing checks it. There is no expiry: a client that was offline for a year must still accept the
statement. The fingerprint is `sha256(raw key bytes)` in lower-case hex, computed by
`signing.fingerprint(pem)` beside `signing.raw_public_bytes`. Both ship in UK1a because the
trust-state reader needs the function before UK1b exists (R2-M2). R1-L2 still applies: the private
`_raw_public_bytes_from_pem` is renamed, its one outside caller `PT:sign_release.py:261` is updated,
and no alias is kept.

D3. **Where the statement travels (R1-B1).** Inside the version document, as the optional top-level
field `key_rotation`, whose value is one string: standard base64 of
`signing.canonical_bytes(envelope)`. The roadmap row says "a version document signed by the backup
key can name a new main key"; a backup-signed statement inside a main-signed document gives that,
with one fetch and no new URL. The opaque string is required because `install.sh` reads fields with
`grep` over the sorted canonical bytes (`PT:install/install.sh:134-142`): `key_rotation` sorts before
`schema_version`, and a nested payload with its own `schema_version` would be read first, so
`install.sh` would refuse every document after a rotation. Base64 has no `"`, `{` or `}`, so the
existing `json_top_string`, `json_top_number` and `json_artifact_field` patterns cannot match inside
it. Only `key_rotation.py` decodes it. The v1 contract already says unknown top-level fields are
ignored (`docs/distribution/version-endpoint-contract.md:91`), so `schema_version` stays
`cli-version-document/v1`.

D4. **Resolution order (one function, `key_rotation.resolve_main_key`).** `InstallError` moves from
`installer.py` to the leaf `C:distribution/errors.py`, and `installer` re-exports it for existing
callers. `key_rotation.TrustRefusal` subclasses `errors.InstallError`, so the import graph is
`installer -> version_document -> key_rotation -> errors`, never back into `installer` (R2-M1).
Inputs: the document bytes, the detached signature, the pinned main key `Mp` and backup key `B`, and the trust state `S`
(`key_epoch` `Es`, stored `main_key` `Ks` when `Es > 1`, `revoked_keys` `Rs`, `serial`). It returns a
`TrustDecision(main_pem, epoch, revoked, serial_floor)` or raises `key_rotation.TrustRefusal`, which
carries one fixed `code` (R1-M4).

1. Pre-verify extract. If the bytes are at most 64 KiB, parse them as JSON. If the result is an
   object whose `key_rotation` is a string, decode it with `base64.b64decode(validate=True)`, parse
   the result as JSON, and keep it as the envelope if it is an object. Any failure (a parse error,
   `RecursionError`, a non-object, a non-string field, invalid base64, or a size over the cap) means
   "no statement". Step 1 also notes the top-level `schema_version` if it is a string. Nothing read
   here is trusted yet.
2. With a statement: if the backup pin is the placeholder, refuse `upgrade_rotation_unavailable`. If
   the payload `schema_version` is a string other than `cli-key-rotation/v1`, refuse
   `upgrade_format_unknown`. Check the envelope with `signing.verify_envelope(...,
   expected_public_pem=B, schema_version="cli-key-rotation/v1")`; failure refuses
   `upgrade_rotation_invalid`. Then `key_rotation.validate_statement` checks: `epoch` is an int (not
   bool) >= 2; `revokes` is a non-empty list of strings that `re.fullmatch("[0-9a-f]{64}")` accepts;
   `main_key` loads as Ed25519; its fingerprint differs from B's and is not in `revokes`. Any failure
   refuses `upgrade_rotation_invalid`. Against state: `epoch < Es` refuses
   `upgrade_rotation_replayed`; `epoch == Es` with a `main_key` other than `Ks` refuses
   `upgrade_rotation_invalid` (R1-M1); a `main_key` whose fingerprint is in `Rs` refuses
   `upgrade_key_revoked`. The candidate main key is `main_key`, the epoch is the statement's, and the
   revoked set is `Rs` plus `revokes`.
3. Without a statement: the candidate main key is `Ks` when `Es > 1`, else `Mp` (R1-M1); the epoch
   is `Es`; the revoked set is `Rs`.
4. If the candidate's fingerprint is in the revoked set, refuse `upgrade_key_revoked` (a defensive
   check; the state reader already refuses a stored main key that is revoked).
5. Verify the detached signature over the exact bytes with the candidate key through
   `signing.verify_detached` (the function `vd.verify_document` wraps; `key_rotation` does not import
   `version_document`, so there is no import cycle with D7). On failure, classify, in this order:
   (a) the step 1 `schema_version` is a string that starts with `cli-version-document/` and is not
   v1: `upgrade_format_unknown` (Q5); (b) `Mp` is in the revoked set and the signature verifies under
   `Mp`: `upgrade_key_revoked` (the pinned-key diagnosis, R1-M6); (c) otherwise
   `upgrade_signature_invalid` with today's text. The classification never accepts a document; it
   only picks the message.
6. After verification: the strict `vd.parse_document` runs (D6). If the parsed document carries
   `key_rotation` but step 1 found no statement, refuse `upgrade_rotation_invalid` (R1-L9): a signed
   document with a broken statement is a release-tool fault and fails closed.
7. `serial_floor` is the stored `serial` when the decision's epoch equals `Es`, and 0 when it is
   higher (R1-B2).

No second verifier: steps 2 and 5 call the two existing functions in `signing.py`.

D4a. **Recording (R1-M2).** `installer.check_document_freshness(doc, home, decision, record=...)`
checks expiry and `serial >= decision.serial_floor`, and on a recording run writes the state (D5).
A recording run is any run that holds the install lock and is not `--check`: `install_version`, the
new `installer.record_trust(doc_bytes, sig, home)` that `decoy upgrade` calls on the up-to-date path
when the pre-lock decision's epoch is above the stored one, and `first_install` (D11).
`record_trust` takes `_exclusive`, resolves again from the bytes, and writes only when the epoch
rose; with no rotation the up-to-date path writes nothing, as today. `--check` never writes.

D5. **Trust state and writer API.** `trust_state.json` gains `key_epoch` (int, default 1), `main_key` (the PEM of the current epoch's main key, present only when `key_epoch > 1`) and `revoked_keys` (sorted list of
fingerprints, default empty). `serial` stays a top-level integer, because `install.sh` reads it with
`json_top_number` (`PT:install/install.sh:134`, `:289`), and now means "the highest serial accepted
in the current epoch". The reader and writer move from `C:distribution/installer.py:182-212` into a
new `C:distribution/trust_state.py`, the one module that reads or writes the file. The reader
refuses, as unreadable state: a `key_epoch` that is not an int >= 1 or is a bool; a non-empty
`revoked_keys` with `key_epoch` 1; `key_epoch > 1` without a `main_key` that loads as Ed25519 and is
not revoked; a `revoked_keys` entry that is not 64 lower-case hex. The writer takes the union of the
stored and new revoked sets (grow-only) and the larger epoch. Its writer API takes the decision plus
`document_serial: int | None`. When the epoch rises with a version document, `serial` is set to that
document's serial. When the epoch rises without a document, as on the 88-O sidecar route, `serial`
is set to 0. It never carries the old epoch's floor into a new epoch. `main_key`, epoch, revocations
and reset serial are written in the same atomic write (R1-B2, R2-H1, TUF 5.3.11); within one epoch
`serial` only rises and a no-document write cannot lower it. Unknown top-level fields are kept as they were read
(R1-M8): a 1.0 runtime rolled back under a 1.x home must not drop what 1.x wrote. The contract
(D12) forbids any later field from nesting a key named `serial`, because `install.sh` reads the
first match. The writer emits `serial` as the first key and every other key sorted after it, so the
first match of `install.sh`'s `json_top_number` pattern is always the top-level serial whatever
unknown fields are kept. Before writing, it asserts that the first match of that same pattern
(`"serial"\s*:\s*[0-9]+`) in its output equals the serial it is about to persist, and refuses
otherwise (R2-L3, revised after Dennis review of UK1a: the first design, a depth tokenizer over a
sorted object, could refuse every write when a kept field sorted before `serial`). The state is written once,
atomically, after every check. The file stays local state,
not a secret, as today (`C:distribution/installer.py:46-48`).

D6. **Unknown format (R1-L8).** `vd.parse_document` raises a new subclass
`UnknownFormat(ValueError)` when `schema_version` is a string other than `cli-version-document/v1`.
Its message is fixed and value-free: "version document format is not supported by this decoy". The
same class, with the fixed message "rotation statement format is not supported by this decoy", is
raised for an unknown statement schema. The old message at `C:distribution/version_document.py:119`,
which quoted the document's value, is gone. `_refuse` gains a keyword-only `hint` (fixed text only).
`DOWNLOAD_PAGE_URL` is a constant beside `DEFAULT_URL` in `version_document.py` (Q4). The exact
human output is:

```
error: [upgrade_format_unknown] the update channel uses a format this decoy cannot read: UnknownFormat.
  hint: download the latest installer from https://trydecoy.com/download and run it with --replace; it keeps your settings.
```

and the `--json` object is `{"command": "upgrade", "status": "error", "error": "the update channel
uses a format this decoy cannot read: UnknownFormat.", "code": "upgrade_format_unknown", "hint":
"download the latest installer from https://trydecoy.com/download and run it with --replace; it
keeps your settings."}` in the `decoy-error-v1` shape. Every path to this code raises
`UnknownFormat`, so the suffix is always `UnknownFormat`. No value from the document reaches the
output.

D7. **Every document carries the statement, from one builder (R1-B3).** The acyclic error leaf in
D4 lets `version_document` import `key_rotation` without closing the former
`installer -> version_document -> key_rotation -> installer` cycle (R2-M1). A committed file
`C:distribution/key_rotation.json` (absent until the first rotation) holds the canonical envelope
bytes of the current statement. It sits in the runtime package, not in `PT:`, because the single
builder `vd.build_document` lives there and must not import build-host tools. One helper,
`key_rotation.committed_statement()`, reads the file, checks it with `validate_statement` against
the pinned backup key, and returns the base64 string (or `None` when the file is absent).
`vd.build_document` calls it on every build and sets `key_rotation` from it; it has no parameter to
pass or drop the field, so a caller that copies a live document's fields (CLI-REL `resign`) still
gets the committed statement. A committed statement that fails the check makes `build_document`
raise, so no document is built. After canonical encoding, `build_document` refuses output larger
than 32 KiB, leaving headroom below the 64 KiB pre-verify statement-extraction cap (R2-L1).
`make_version_document.py` and CLI-REL `sign-set`, `resign` and `rollback` all build through `build_document`; CLI-REL also runs `verify_release_set`, which must
require the statement, canonical-equal to the committed one, whenever one is committed (cross-plan
lines X1 and X5, AT-XR-1 to AT-XR-3). This is the cumulative-statement replacement for TUF's chain walk: a 1.0.0
install that never upgraded still finds the statement in whatever document is live. The file ships
in the wheel (harmless: it is public and signed); no runtime path reads it.

D8. **One choke point for key use.** Every place that picks a key to verify with goes through
`key_rotation`: `resolve_main_key` for the network paths and `local_key(home)` for local activation
and the 88-O offline bundle path. `local_key` returns `Ks` when `Es > 1`, else `Mp`, and on a failed
verification applies the D4 step 5 classification ((b) then D9). The 88-O path also reads an
optional sidecar `PATH.key_rotation` (the same base64 string as the document field) and resolves it
through D4 step 2 against the stored state, then records the decision under the lock when the
bundle installs (R1-M5). Because that route has no version document, it passes
`document_serial=None` to the D5 writer. An epoch rise therefore records serial 0, and a later K2
network document uses its own epoch-2 serial instead of the K1 floor (R2-H1). `install_version` and `activate_local_version` lose their
`expected_public_pem` parameters (R1-M4): each resolves its key inside `_exclusive`, so no caller can
pass a stale or `None` key, and the `None`-skips-verification branch at
`C:distribution/installer.py:412` is deleted. `install_version` uses the decision for the document,
the bundle signature (`C:distribution/installer.py:543`) and the manifest (`:555`). `decoy upgrade`
catches `TrustRefusal` before `InstallError` and emits `exc.code`, so an under-lock rotation
refusal is not reported as `upgrade_install_failed` (`C:cli/upgrade.py:173`).

A guard test walks the syntax tree of every module under `C:` (R1-L4). It fails when a module other
than `key_rotation.py` and `release_key.py` references `pinned_public_pem` or `pinned_backup_pem` in
any form (a call, a bare attribute or name reference, an assignment to a local, `import ... as`,
`from release_key import name`, `from ... import name as alias`), or holds a string constant that
contains `release_key.pub.pem`, `release_backup_key.pub.pem` or `key_rotation.json`. One exception,
scoped to the function and recorded with its reason: `C:__main__.py:226` `_key_unresolved`, which only
asks whether a key is pinned.

D9. **Rollback across a rotation (Q1).** A retained runtime whose manifest was signed by a revoked
key cannot be verified with the current key. `activate_local_version` verifies with
`local_key(home)`. On failure: D4 step 5 (b) gives `upgrade_key_revoked` when the running runtime's
own pin is revoked and verifies the slot; else, when `key_epoch > 1`, the refusal is
`upgrade_rollback_key_rotated`, whose hint says to install that version again with
`decoy upgrade --force --version <v>` if it was re-published under the new key. `current` is not
changed.

D10. **Signer side (R1-H1, R1-M7, R1-M9, C-V1-1, C-V1-2, C-DESIGN).** Every statement rule on the
build host is in `C:distribution/key_rotation.py`. `PT:` holds no second copy and never spells a
statement field name. Already shipped (UK1a, UK1b): `keygen --encrypt`, `backup-check` and
`key_rotation.check_release_pins`. UK2 adds `rotation`, the `check-keys` command checks, the
sentry and the drill.

- **One backup-key loader.** The code at `PT:sign_release.py:293-303` moves into
  `_load_backup_key(path)`: read the file, require the `-----BEGIN ENCRYPTED PRIVATE KEY-----`
  header, decrypt with a `getpass` passphrase, require Ed25519, and require its fingerprint to equal
  the committed backup pin. `backup-check` and `rotation` both call it. It never reads
  `DECOY_RELEASE_KEY_PEM` or `DECOY_RELEASE_KEY_FILE`, so the CI secret path cannot reach it.
- **The successor rule, one function.** New `key_rotation.next_statement(previous, outgoing_main_pem,
  new_main_pem, epoch, revoke_pems, issued)` returns the payload or the fixed problem lines.
  `previous` is the committed statement or `None`. The rules, in order:
  1. The outgoing key is the committed main pin. A placeholder pin is refused.
  2. When `previous` exists, its `main_key` must equal the outgoing key. If not, the checkout is
     stale or half edited.
  3. `epoch` must equal `previous.epoch + 1`, or 2 when there is no previous statement. This also
     catches a stale offline checkout: the operator names the epoch they believe they are making.
  4. The fingerprint of the outgoing key must be among the keys given by `--revoke-pub`, on the
     first rotation and on every later one (C-V1-1).
  5. The payload's `revokes` is the union of `previous.revokes` and the keys given. No input can
     drop an earlier revocation.
  6. The signed envelope must pass `validate_statement` against the pinned backup key. This refuses
     a new main key equal to the backup key or to any revoked key, the outgoing key included.
- **`sign_release.py rotation`** takes `--backup-key-file`, `--new-main-pub`, `--epoch`,
  `--revoke-pub` (repeatable, at least one) and the recovery-only `--previous-backup-pub`. It reads
  the pins and the committed statement through the `release_key` and `key_rotation` module paths
  that the H3 fixture patches, never through `sign_release._PUBLIC_KEY_FILE`. It calls
  `next_statement`, signs with the loaded backup key, and writes `C:distribution/key_rotation.json`
  with the existing `_write_atomic`. A refusal writes nothing: an existing `key_rotation.json` stays
  byte-identical. Exit 1 with one fixed line per problem, no key text:
  `rotation: failed; the key file does not match the committed backup key`,
  `rotation: the main key is still the placeholder`,
  `rotation: the committed statement does not name the committed main key`,
  `rotation: the epoch must be one above the committed statement`,
  `rotation: the revoke list must include the current main key`,
  `rotation: the new statement does not validate`,
  `rotation: the committed statement is not signed by the pinned backup key`.
- **`--previous-backup-pub`** is for the recovery release only (4.11 case 4), where the pinned
  backup key is the new one and the committed statement was signed by the lost one. The committed
  statement is then validated against the key given, and rules 1 to 6 apply unchanged. Without the
  flag, a committed statement that the pinned backup key did not sign is refused with the last line
  above.
- **`check-keys <install.sh>`** keeps the two shell-format checks of `check_keys`
  (`PT:sign_release.py:122`) and adds, only when `release_key.pub.pem` holds a real key:
  1. The installer's pinned PEM body must equal the body of `release_key.pub.pem`. One function,
     `installer_pin_matches(text, public_pem)` in `sign_release.py`, makes that comparison;
     `_PEM_BLOCK` and `pem_body` move there from `PT:_verified_install.py:36-41`, and
     `_verified_install.installer_key` (`:132`) and `smoke_install.py` call it. Failure line:
     `check-keys: the installer pins another key than release_key.pub.pem` (C-V1-2).
  2. One line for each problem that `key_rotation.check_release_pins` returns (backup placeholder,
     not Ed25519, equal to the main key, revoked; statement invalid or naming another main key).
  The new checks are in the command `_cmd_check_keys`, not in the function `check_keys`, because
  `inject-keys` calls that function with a throwaway key in a dev checkout. With a placeholder main
  pin the command behaves as today.
- **`build_parser()`** returns the `argparse` parser that `main` builds today, so the docs sentry
  (AT-UK3-1) can parse every signer command in the runbook.

No new dependency: `cryptography` already reads and writes encrypted PKCS8.

D11. **Installer replace mode and first install (R1-H2, R1-M3).** `install.sh --replace` installs
over an existing home without deleting anything:

1. Without `--replace`, the existing-runtime refusal (`PT:install/install.sh:196-215`) remains and
   its text names `--replace`. With `--replace`, an existing runtime is required. If neither
   `current` nor a version directory exists, the script refuses before fetch with the fixed coded
   line `replace_no_existing_install: no existing Decoy install; run this installer without
   --replace for a normal install`.
2. Before any download, if `trust_state.json` exists, the script derives its pinned key fingerprint
   without `openssl pkey` and without a status-hiding pipeline. It extracts the PEM body to a temp
   file, runs `openssl base64 -d -A` into another temp file, requires exactly 44 bytes, requires the
   first 12 bytes to equal the Ed25519 SPKI prefix `302a300506032b6570032100`, writes the last 32
   bytes to a temp file and hashes that file with the existing `sha256_of`. It requires the result
   to match `^[0-9a-f]{64}$` or dies. It extracts only the `"revoked_keys":[...]` array from
   `trust_state.json` and searches that array for the fingerprint. A match refuses with the exact
   fixed line `decoy install: this installer is out of date; download the latest installer`, with
   zero fetch calls. Every command's status is checked directly, so `set -eu` cannot mistake a
   successful last pipeline command for a failed earlier one. The shell bootstrap cannot import
   Python, so AT-UK1-26 guards this unavoidable cross-language copy by comparing its result with
   `signing.fingerprint` for the same PEM (R2-M3, R2-M4).
3. The shell fast serial refusal (`:285-293`) is skipped in replace mode. It is also skipped in
   normal mode when the canonical document contains the exact token `"key_rotation":"`, because
   the stored serial may belong to the previous epoch. The authoritative epoch-aware check runs in
   `first_install` (R2-L2).
4. `install.sh` passes the document and its signature file to `first_install`, plus `--replace`.

`first_install` (`C:distribution/first_install.py`), under the install lock, runs
`key_rotation.resolve_main_key` on the document bytes and signature, then `check_document_freshness`
with the decision, and records `serial`, `latest`, `key_epoch`, `main_key` and `revoked_keys`. A
fresh install of an installer that pins K2 with a statement for epoch 2 therefore starts with K1
revoked. A corrupt `trust_state.json` remains a refusal in normal mode. In replace mode only, it is
treated as state to recover after the shell has verified the document, bundle, manifest, identity
and native self-check under the replacement installer's pin. `first_install` keeps the corrupt
state bytes unchanged until those checks have passed, derives fresh state from the verified
document and atomically replaces only `trust_state.json`. `settings.json` is never touched. A
verification failure leaves both files byte-identical (R2-L5).

In replace mode it places the bundle at `versions/<v>`, or at a fresh
`versions/<v>+<build>` slot (`installer._fresh_same_version_slot`) when `versions/<v>` exists,
flips `current` and rewrites the launcher. It never removes any retained version. A trust refusal
exits 5 with one fixed line that names the code (`first_install: refused
(upgrade_key_revoked)`); the D6 rule applies, so no exception text from a document is printed. The
offline `DECOY_LOCAL_BUNDLE` install has no document and records nothing, as today. `install.sh` and
`first_install` ship in the same release, so the new argument form is internal to one release.

D12. **Contract rules for later versions (R1-M10).** The contract doc reserves: a later statement
version (`cli-key-rotation/v2`) rides in a new top-level field (for example `key_rotation_v2`), and
documents keep the v1 `key_rotation` field for as long as the v1 backup key is good, so 1.0 installs
keep rotating. A v2 payload placed in `key_rotation` is still refused `upgrade_format_unknown`. A
later `trust_state.json` field never changes the meaning of an existing field and never nests a key
named `serial`.

D13. **One runtime reason-code registry.** `C:distribution/errors.py` owns a closed `TrustCode`
enum for the seven new `upgrade_*` codes in 6.1. `TrustRefusal`, `UnknownFormat` mapping, local
rollback and CLI output consume that enum; no caller repeats the string literals. The AT-UK1-16
AST guard walks `C:` and fails if any exact new code literal appears outside the registry, with the
registry definition as the one named exception. This is the choke point for the cross-cutting
reason-code rule; M54 adds a copied literal in `cli/upgrade.py` and must turn the guard red.

Design principles (architecture.md): one place per fact (rotation schema and checks in
`key_rotation.py`, used by runtime and build host; the state file in `trust_state.py`; fingerprints
in `signing.py`; the error base and reason-code registry in the acyclic `errors.py` leaf; the
document field set in one builder); single-purpose functions; a typed
`TrustDecision` and a typed `TrustRefusal`; no flag argument switches behavior (record versus check
stays the existing `record` keyword, and replace is a separate installer mode). The trust-state move
answers a real change pain: `installer.py` is at 731 lines of an 800 cap, and the state file gains
three fields. Established pattern: TUF root rotation, cut to one key (section 2).

## 4. Behavior

### 4.1 Normal upgrade, no rotation ever

Unchanged. `resolve_main_key` returns the pinned key, epoch 1, an empty revoked set and the stored
serial as the floor. The state file gains `key_epoch: 1` and `revoked_keys: []` on the next
recording write.

### 4.2 First upgrade after a rotation (client pins K1, document signed by K2 with statement)

`decoy upgrade` verifies the statement with B, verifies the document with K2, checks freshness
against a reset floor, downloads the bundle, verifies it with K2, verifies the manifest with K2,
swaps, and records `key_epoch: 2`, `main_key: K2`, `revoked_keys: [fp(K1)]` and the new serial. The
new runtime pins K2. Output is today's "upgraded" line.

### 4.3 Up to date when the rotation arrives

`decoy upgrade` finds no newer version, calls `installer.record_trust` under the lock, records epoch
2, K2 and the revocation, and prints today's "up to date" line. `decoy upgrade --check` makes the
same checks, reports, and writes nothing.

### 4.4 Attack: K1-signed document after the rotation was recorded

The candidate key is the stored K2, so the K1 signature fails. If the running runtime still pins K1,
the refusal is `upgrade_key_revoked`, else `upgrade_signature_invalid`. Exit 3, nothing written.

### 4.5 Attack: leaked K1 pushed the serial to 2^53 before the rotation

The epoch-2 document's statement verifies, the floor resets, the document is accepted, and the state
records epoch 2 with the new, normal serial. If epoch 2 first arrives through the 88-O offline
sidecar, the state records serial 0; the next normal-serial K2 network document is then accepted.

### 4.6 Rollback to a retained runtime signed by K1

Refused `upgrade_rollback_key_rotated` (Q1), or `upgrade_key_revoked` when run from the K1-pinned
runtime itself. Exit 3, `current` unchanged.

### 4.7 1.0 install meets a v2 document

`upgrade_format_unknown`, exit 3, the D6 text. The user runs the latest installer with `--replace`
(4.8).

### 4.8 Recovery with `install.sh --replace`

The installer from the download page pins the current key, verifies the document and the bundle,
and hands both to `first_install`, which checks them against the existing `trust_state.json`, places
the new runtime beside the old ones, flips `current`, and keeps `settings.json`, `trust_state.json`
and every retained version. An installer whose pinned key is revoked in the home refuses before any
download. `--replace` with no existing runtime refuses with `replace_no_existing_install` and points
at the normal install form. If the existing trust state is corrupt, the verified replacement resets
only that file after all replacement verification succeeds; `settings.json` stays byte-identical,
and a failed verification changes neither file.

### 4.9 Owner rotation ceremony (UK3 runbook)

Names: the release workstation is online and can push and run `gh`; the offline machine holds the
encrypted backup key file `B.enc` and is never on a network; the transfer stick carries public
files only. The ceremony directory is `~/decoy-ceremony/`, mode 700, on each machine and outside
any checkout: every private key file and every generated file goes there by absolute path, never
into the repository (D-V1). Every signer command runs from the root of the CLI checkout, with that
checkout installed editable in the active environment (`pip install -e .`), because the signer
reads and writes the pins and the statement of the installed `decoy` package (D-DESIGN). K1 is the current main key, K2 the new one, E the committed epoch (1 when no statement
is committed). The runbook ends with a rotation log table (date, epoch, last step done, key
fingerprints) that the operator fills as each step passes.

Prepare. No key changes yet; stop at any step.

1. Freeze publishing until step 13: in the CLI repository, approve no `native-release` deployment
   of the `sign-doc` or `publish` job (the `publish`, `resign` and `rollback` dispatches and the
   weekly `resign` run), and merge no decoy-web version pull request. Signing is not frozen: the
   `sign` job of a CLI `v*` tag run and the engine `sign-publish` job of a `native-v*` tag run
   are approved in step 11. The approval page shows the ref of the run: during the freeze approve
   a tag ref, never `main`. Check that the live version document expires at least 7 days from now;
   if not, publish a fresh one under K1 first when K1 can still sign. Then clear the `release`
   concurrency group, which the tag run of 11 c shares with every dispatch and with the weekly
   `resign` run (X8):
   a. Pause the schedule: `gh variable set RELEASE_RESIGN_PAUSED --body true --repo <CLI repo>`.
   b. Start no `publish`, `resign` or `rollback` dispatch until step 13.
   c. Let each open `release.yml` run finish, or cancel it with `gh run cancel <id>`. Do not leave
      a run waiting for an approval.
   d. Check that the group is empty. The filter is by status, so an open run of any age is
      counted:
      `for s in queued waiting pending requested in_progress; do gh run list --repo <CLI repo> --workflow release.yml --status $s --limit 1000 --json databaseId --jq length; done`
      must print `0` five times.

   Write the date and "frozen, resign paused" in the log.
2. On the release workstation, create K2 in the ceremony directory (Q7):
   `python -m packaging_tools.sign_release keygen --out ~/decoy-ceremony/K2.key --pub ~/decoy-ceremony/K2.pub`.
   `K2.key` is not encrypted. It exists from this step to step 14, at most the 7 days of step 1.
3. Copy `~/decoy-ceremony/K2.pub` and a `git bundle` of CLI `main` to the transfer stick. No private file.

Offline. Public files in, public files out.

4. On the offline machine, copy `K2.pub` into `~/decoy-ceremony/`, bring the checkout to that
   commit and make sure it is the editable install of this commit:
   `python -c "import decoy.distribution as d; print(d.__file__)"` must print a path inside this
   checkout. If it does not, run `pip install -e .` and check again. Then run
   `python -m packaging_tools.sign_release backup-check --backup-key-file ~/decoy-ceremony/B.enc`. The printed
   fingerprint must equal the backup fingerprint in the log.
5. Sign the statement:
   `python -m packaging_tools.sign_release rotation --backup-key-file ~/decoy-ceremony/B.enc --new-main-pub ~/decoy-ceremony/K2.pub --epoch <E+1> --revoke-pub src/decoy/distribution/release_key.pub.pem`.
   The command needs only the public half of K1, so it also works when K1's private half is lost.
6. Copy `src/decoy/distribution/key_rotation.json` to the transfer stick. `B.enc` stays.

Commit and stores. After step 8 the ceremony only goes forward.

7. On the release workstation, in the editable checkout (the step 4 check), make one CLI commit
   on a branch with exactly two paths, `key_rotation.json` and the new `release_key.pub.pem` (K2):
   `git add` those two paths by name, never `git add -A`, and `git status --short` must then show
   no other file. Build an installer and check it:
   `python -m packaging_tools.sign_release inject-keys --key ~/decoy-ceremony/K2.key --in packaging_tools/install/install.sh --out ~/decoy-ceremony/install.sh`,
   then `python -m packaging_tools.sign_release check-keys ~/decoy-ceremony/install.sh` must print
   `release keys ok`. Open the pull request. In the engine repository, open a pull request that puts
   K2 in `.github/release-keys/decoy-release-key.pub.pem` and raises the companion version in
   `decoy-engine-native/pyproject.toml` and `Cargo.toml` (step 11 a tags it). Merge neither yet.
8. Set the CLI store: `gh secret set DECOY_RELEASE_KEY_PEM --env native-release --repo <CLI repo> < ~/decoy-ceremony/K2.key`.
   Write "CLI store K2" in the log. A GitHub secret cannot be read back, so K1's private half may
   now be gone.
9. Set the engine store with the same command for the engine repository. Write "engine store K2".
10. Merge both pull requests.

Verify under K2. Publishing is still frozen. When a check fails, fix its input and repeat steps 11
and 12 from the failed part, with the next companion version or the next CLI patch tag (a tag is
never reused). If step 12 cannot pass on the same day, stage check f first, then delete
`~/decoy-ceremony/K2.key`: both stores already hold the key, and the other checks need only
`K2.pub`.

11. Sign the candidate set, companion first. These are CLI-REL steps R1 and R2. No install can
    reach the result: the companion release is a build input that only a CLI bundle carries, and
    the CLI tag run writes only the workflow artifact `release-set`.
    a. Engine: push the tag `native-v<companion version>` at the step 10 merge commit and approve
       its `sign-publish` deployment. That job passes `assert-key-matches` and
       `verify-signatures` under the committed K2 pin before it creates the release.
    b. CLI: merge a pull request that sets `native_tag` and `native_version` in
       `packaging_tools/release_inputs.toml` to that companion (X6).
    c. CLI: run the step 1 d check again (five times `0`), then push the next `v*` tag at the
       11 b merge commit and approve the `sign` deployment of that tag run (X7). Never c before b: the companion pinned before 11 b is signed by K1, so
       `fetch-inputs` refuses it under the committed K2 pin.
12. All six checks must pass:
    a. Both signers hold K2: the `sign` job of the 11 c run passed `sign --assert-published` and
       the engine `sign-publish` job of 11 a passed `assert-key-matches`.
    b. `check-keys <candidate install.sh>` prints `release keys ok` (installer, package pins,
       statement and backup pin agree).
    c. The verified-install smoke of the candidate passes with `--pubkey K2.pub` (installer key,
       bundle signature, inner manifest).
    d. The candidate `version.json` verifies under K2 and its `key_rotation` equals the committed
       statement (`verify_release_set`, AT-XR-1).
    e. The companion's `SHA256SUMS.sig` verifies under the committed K2 pin
       (`native_release_checks.sh verify-signatures`) and it is the companion the CLI pins.
    f. Retained releases: for each older version that must stay installable with `--version` or
       reachable by CLI-REL `rollback`, build its bundle again with `build_bundle.finish_bundle`
       (`PT:build_bundle.py:255`) under K2. That signs the inner manifest and packs the tarball
       again, so the digest changes. Stage the tarball, its `.sha256`, its `.sig` and the tag
       `version.json` built with the new digest and signed under K2 in
       `~/decoy-ceremony/retained/`, and verify each under `K2.pub`. Publish none of it before
       step 13. This check signs on the workstation with `K2.key`. A new detached `.sig` alone is
       not enough: `C:distribution/installer.py:566` verifies the inner manifest with the resolved
       key. For versions not kept, raise `min_supported` to the first K2 release (Q1, X2).

Publish.

13. Lift the freeze (CLI-REL R4 to R6): dispatch `publish` with the version and run id of the
    11 c run and approve its `sign-doc` and `publish` deployments, publish the retained set staged
    in 12 f, and merge the decoy-web pull request after the published smoke. On a scratch install
    that pins K1, `decoy upgrade --check` must exit 0 and report the new version.
14. Turn the weekly `resign` back on: `gh variable delete RELEASE_RESIGN_PAUSED --repo <CLI repo>`.
    Delete `~/decoy-ceremony/K2.key` from the workstation (if step 12 did not already) and fill the log: epoch, fingerprints of K1, K2 and B,
    date.

### 4.10 Stop and resume

The state is read from the log and from what the signers refuse, not from memory. Setting a store
twice is harmless, so when the log is unclear, run steps 8 and 9 again from `~/decoy-ceremony/K2.key`.

| Stopped | State | What still works | Resume |
|---|---|---|---|
| Before step 8 | No store changed | Everything, under K1 | Continue. Or give up: close the pull requests, delete `K2.key`, unfreeze and delete `RELEASE_RESIGN_PAUSED`. A statement that was never published uses no epoch number |
| After 8, before 9 | CLI store K2, engine store K1, `main` pins K1 | Installs. Nothing publishes: the CLI signer refuses a key that is not the committed pin | Run step 9 |
| After 9, before 10 | Both stores K2, `main` pins K1 | Installs. Both signers refuse | Run step 10 |
| After 10, a step 12 check fails | Stores and pins K2. No CLI release is published; a K2 companion release may exist that no install reads | Installs, until the live K1 document expires (step 1 keeps 7 days) | Stage 12 f, then delete `~/decoy-ceremony/K2.key` if the fix takes more than the day. Fix the input, repeat 11 and 12 from the failed part with the next tag. Do not publish a partial set |
| `K2.key` lost before step 10 | A store may hold a key nobody else has | Installs | Start again at step 2 with a new key and the same epoch, then 3 to 9 |
| `rotation` run twice on the offline checkout | The working tree statement names K2, the pin is still K1 | Nothing is written: `rotation: the committed statement does not name the committed main key` | `git restore src/decoy/distribution/key_rotation.json` (delete the file on a first rotation), then step 5 |

### 4.11 Lost or leaked keys

| Case | What happened | Effect | Action |
|---|---|---|---|
| 1 | Main private key lost, not leaked; B at hand | Publishing is blocked; installs are safe | The normal ceremony (4.9). It needs only the public half of the old key |
| 2 | Main private key leaked; B at hand | The leaked key can sign for an install until that install sees the statement | The normal ceremony, now |
| 3 | B lost; main key fine | Nothing breaks. No rotation is possible | Create B2 by the OWNER-1 steps. With no committed statement, commit B2 as the backup pin in the next release. With a committed statement, change nothing and keep B2 ready (Q9) |
| 4 | B lost or leaked, and the main key must change; or B leaked | An old install cannot follow: its runtime pins the lost B | The recovery release below |

Recovery release (case 4):

1. Freeze publishing (4.9 step 1).
2. On the offline machine create the new backup key twice-copied, as in OWNER-1:
   `python -m packaging_tools.sign_release keygen --encrypt --out ~/decoy-ceremony/B2.enc --pub ~/decoy-ceremony/B2.pub`.
   On the release workstation create the new main key K3 (4.9 step 2). Carry `K3.pub` and the
   `main` bundle to the offline machine and put `K3.pub` in `~/decoy-ceremony/`.
3. In the offline checkout (editable install, the 4.9 step 4 check), save the old backup pin
   (`git show HEAD:src/decoy/distribution/release_backup_key.pub.pem > ~/decoy-ceremony/B.pub`),
   then replace `release_backup_key.pub.pem` with `~/decoy-ceremony/B2.pub`.
4. Sign with the new backup key, one epoch above the highest epoch ever published:
   `python -m packaging_tools.sign_release rotation --backup-key-file ~/decoy-ceremony/B2.enc --new-main-pub ~/decoy-ceremony/K3.pub --epoch <E+1> --revoke-pub src/decoy/distribution/release_key.pub.pem --previous-backup-pub ~/decoy-ceremony/B.pub`.
   Leave out `--previous-backup-pub` when no statement is committed. The statement revokes every
   earlier main key.
5. Commit the backup pin, the main pin and the statement in one commit, adding those three paths
   by name as in 4.9 step 7, then follow 4.9 steps 7 to 12.
6. Before publishing, run the recovery by hand on a scratch home at the newest earlier epoch: the
   candidate installer with `--replace` must end at the new epoch with settings unchanged
   (AT-UK3-3 is the same case in the suite).
7. Publish. Say on the download page and in the release notes that every existing install must run
   the latest installer with `--replace`; it keeps settings. `decoy upgrade` on an old install
   refuses with `upgrade_rotation_invalid` (Q8 adds the installer hint to that line).

Why the statement is required even with a fresh installer: a home at epoch 2 stores K2
(`C:distribution/first_install.py:117` keeps that state) and `key_rotation.py:259` picks the stored
K2 for a document with no statement. A plain K3 document is therefore refused in that home. A
statement at epoch 3 signed by B2 is accepted, because the replacement runtime pins B2 and the
epoch is above the stored one.

## 5. Later (1.x or 2.0)

- L1 Threshold signing (two of three keys) for rotation, as `cli-key-rotation/v2` in its own field
  (D12).
- L2 Rotating the backup key itself (Q6), by the same D12 rule.
- L3 The startup notice says when the channel format is unknown.
- L4 `install.sh` and `install.ps1` honor a rotation for a user who runs an old cached script.
- L5 `install.ps1 -Replace`, when WIN-FEAS lifts the Windows target gate.
- L6 V2-LOG follow-up, outside UPGRADE-KEY: `C:distribution/verify_extracted.py:35` accepts
  `expected_public_pem=None` and skips manifest signature verification. Track its callers and close
  it in the later verification-hardening row; this plan removes the `None` route only from
  `installer.py`, not from the helper's public contract.

## 6. Enumerations

### 6.1 Exit paths

All new refusals exit `EXIT_RUNTIME` 3 through `_refuse` (`C:cli/upgrade.py:180-186`), which prints
fixed text plus the exception type and drops the chain. Under-lock refusals arrive as `TrustRefusal`
and keep their own code:

- `upgrade_signature_invalid`: today's text at `C:cli/upgrade.py:113-118`, now with a code.
- `upgrade_key_revoked`: a statement names a revoked key, or the signature verifies only under the
  running runtime's revoked pin (D4 steps 2, 4, 5b; D9).
- `upgrade_rotation_invalid`: the statement fails `verify_envelope` or a D4 step 2 check, names
  another key at the stored epoch, or is present but undecodable in a verified document (D4 step 6).
- `upgrade_rotation_replayed`: statement epoch below the stored `key_epoch`.
- `upgrade_rotation_unavailable`: a statement arrived but this build's backup pin is the placeholder.
- `upgrade_format_unknown`: D6; replaces `upgrade_document_rejected` (`C:cli/upgrade.py:122`) only
  for an unknown `schema_version`.
- `upgrade_rollback_key_rotated`: D9, on the local activation path at `C:cli/upgrade.py:97-103`.
- Unchanged: `upgrade_no_key` exit 1 (`C:cli/upgrade.py:86`), `upgrade_document_stale`,
  `upgrade_endpoint_unreachable`, `upgrade_install_failed` (now only for non-trust install errors).
- `first_install`: trust refusals exit 5 with `first_install: refused (<code>)` (D11).
- `install.sh --replace`: a revoked pinned key exits 1 with the exact D11 out-of-date text and no
  fetch; no existing runtime exits 1 with `replace_no_existing_install`; corrupt trust state is
  reset only by verified `first_install` recovery.
- Signer: `sign_release.py rotation`, `backup-check` and `check-keys` exit 1 with one fixed line
  per problem (D10) and print no key material. A refused `rotation` writes nothing.

### 6.2 Routes

- Network latest upgrade and `--force` reinstall: `resolve_main_key` before the lock for the early
  checks, again inside `install_version` under `_exclusive` (`C:distribution/installer.py:478-488`).
- Pinned `--version` download (`C:distribution/installer.py:518-523`): same key as the latest route.
- Up to date, no install: `installer.record_trust` under the lock records a higher epoch (D4a).
- `--check` (`C:cli/upgrade.py:124-142`): resolve, check freshness with `record=False`, write nothing.
- Local activation (`C:cli/upgrade.py:97-103`, `C:distribution/installer.py:398-441`):
  `key_rotation.local_key(home)` inside `_exclusive`, then D9.
- 88-O offline bundle (`plan/release-chain`, not on main): `local_key(home)` plus the optional
  `PATH.key_rotation` sidecar (D8); whichever of 88-O and UK1c merges second wires it and AT-UK1-28.
- Fresh install by `install.sh` (`PT:install/install.sh:264-270`): unchanged in the shell;
  `first_install` now resolves and records the full decision (D11).
- `install.sh --replace`: D11, including the no-home refusal and verified corrupt-state recovery.
- `install.ps1`: unchanged; the Windows target is gated off and the script neither calls
  `first_install` nor reads trust state. It parses the document with `ConvertFrom-Json`
  (`PT:install/install.ps1:119`), so the extra string field is ignored.
- Startup notice (`C:_update_check.py:117`) and `_key_unresolved` (`C:__main__.py:226`): unchanged.
- Release smoke (`PT:smoke_install.py:481`): verifies with the pinned key; a document with a
  statement naming that key still verifies. Unchanged.

### 6.3 Fields

- Version document v1: optional top-level `key_rotation`, a base64 string of the canonical envelope
  bytes `{alg, payload, signature, public_key}`; `schema_version` unchanged
  (`C:distribution/version_document.py:52`).
- Rotation payload `cli-key-rotation/v1`: `schema_version`, `epoch`, `main_key`, `revokes`, `issued`
  (D2). A missing or unknown schema tag is refused (recurring-defects class 4); extra payload fields
  are ignored.
- `trust_state.json`: adds `key_epoch` (int >= 1, bool refused), `main_key` (PEM, only when
  `key_epoch > 1`) and `revoked_keys` (sorted list of 64-hex strings); `serial` is the current
  epoch's floor and keeps its top-level integer form; an offline epoch rise writes 0; the writer
  writes `serial` as its first key, and asserts the first match of `install.sh`'s serial pattern
  equals it; `latest` unchanged; unknown fields kept intact.
- New pinned file `C:distribution/release_backup_key.pub.pem`; new committed file
  `C:distribution/key_rotation.json` (absent until a rotation); offline sidecar `PATH.key_rotation`.
- `.gitattributes`: `src/decoy/distribution/*.pem -text` and
  `src/decoy/distribution/key_rotation.json -text`, so a Windows checkout cannot rewrite the bytes
  (R1-M11).
- `--json` error object: unchanged shape (`decoy-error-v1`); new `code` values and a `hint` on
  `upgrade_format_unknown`.

### 6.4 FK shapes

N/A: this row changes the update channel and never reads, resolves or masks foreign keys or any
customer data.

### 6.5 Output surfaces

- Human error lines and `--json` error objects of `decoy upgrade` (codes in 6.1, D6 text).
- `first_install` stderr lines and `install.sh --replace` messages, including the exact D11 codes
  and fixed text.
- `trust_state.json` in `DECOY_HOME` (local, not a secret).
- The published `version.json` gains `key_rotation` after the first rotation.
- `sign_release.py` stdout and stderr: file paths and fingerprints only, never a private key.
- Docs: `docs/distribution/key-rotation.md` (new runbook), `docs/distribution/version-endpoint-contract.md`,
  `docs/install.md` (replace mode), and `docs/release/frozen-surfaces.md:23` (the "Version document
  and installer contract" row).

## 7. Class table

| # | Class | Closing structure | Sentry or property test | Mutation that must turn it red |
|---|---|---|---|---|
| 1 | value leak | every new refusal goes through `_refuse` or the fixed `first_install` line with a code and the exception type only; `UnknownFormat` messages are fixed | AT-UK1-16, AT-UK1-9, AT-UK1-24 | M16 put `str(exc)` back in the message; M9 echo the document's `schema_version` |
| 2 | cleanup | a refusal writes nothing: state is written once, after all checks; a refused rotation leaves the state bytes identical; replace mode deletes nothing | AT-UK1-3, AT-UK1-10, AT-UK1-26 | M10 record state on `--check` |
| 3 | state | `trust_state.py` is the one reader and writer; `revoked_keys` grow-only, `key_epoch` max-only, the serial floor per epoch, a no-document epoch rise resets it to 0, unknown fields kept when the first-serial invariant holds | AT-UK1-12, AT-UK1-18, AT-UK1-20, AT-UK1-28, AT-UK1-29 | M12 write the document's revoked list in place of the union; M26 keep the floor across a document epoch change; M41 keep it across an offline epoch change; M50 omit the first-serial assertion |
| 4 | route | every key choice goes through `key_rotation` (D8); network, pinned, force, up to date, check, local, offline, first install and replace routes enumerated in 6.2 | AT-UK1-14, AT-UK1-13, AT-UK1-23, AT-UK1-28 | M14 the guard scans only `distribution/`; M13 local activation without the revocation diagnosis |
| 5 | referential | a statement names keys by fingerprint; the new main key must differ from the backup key and must not be revoked; `revokes` is cumulative and always holds the outgoing main key; an equal epoch names the stored key | AT-UK1-5, AT-UK1-22, AT-UK2-5, AT-UK2-9 | M5 drop the main-differs-from-backup check; M28 accept another key at the stored epoch; M55 drop the outgoing-key rule in the signer |
| 6 | untrusted input | the pre-verify parse is capped at 64 KiB and only extracts the envelope; nothing is trusted until `verify_envelope` passes against the pinned backup key | AT-UK1-4, AT-UK1-15, AT-UK1-27 | M4 verify against the envelope's embedded key; M15 drop the size cap |
| 7 | TOCTOU (check-then-use) | `install_version`, `record_trust`, `activate_local_version` and `first_install` resolve the trust decision inside the lock, after re-reading the state; no key parameter exists to pass a stale one | AT-UK1-11, AT-UK1-25 | M11 pass the pre-lock decision into `install_version` |
| 8 | weak test | rotation tests use real Ed25519 keys, real signatures and the real `decoy upgrade` command; no verifier is mocked; the drill asserts the revoked set exactly | AT-UK2-5 | M23 make `revokes` hold only the last key |
| 9 | refactor | the trust-state move out of `installer.py` keeps behavior: corrupt state refused, absent state is a first run, `install.sh` still reads `serial` | AT-UK1-18 | M18 nest `serial` so `install.sh`'s top-level read misses it |
| 10 | frozen surface | version document stays `cli-version-document/v1` with one optional opaque string; `cli-key-rotation/v1` is new and closed; later versions use new fields (D12); all enter the frozen-surface map before REL-GATE G3 | AT-UK1-19, AT-UK1-21, AT-UK3-1 | M19 bump `schema_version` when `key_rotation` is present; M27 emit the statement as a nested object |

## 8. Acceptance tests (red first)

Each test is written first and fails on the base head for the reason given ("guard" means it passes
on base and pins behavior the slice must keep). The first UK1a test support is one fixture that
creates ephemeral Ed25519 keys K1, K2, K3 and backup B, then monkeypatches the module-level
`release_key._KEY_FILE`, the new backup-key path and the path read by
`key_rotation.committed_statement()`. Every rotation AT and the drill use that fixture. The
`DECOY_RELEASE_PUBKEY_FILE` and `DECOY_RELEASE_BACKUP_PUBKEY_FILE` seams remain covered for
placeholder dev builds only; no release-path test depends on them, so committing real pins cannot
turn the suite red (R2-H3). A builder may add tests, never weaken these. Every mutation runs on the
final head and the record names that head (recurring-defects class 9). 51 acceptance rows: 33 in UK1
(AT-UK1-28 owned by whichever of UK1c and 88-O merges second), 12 in UK2, 3 in CLI-REL and 3 in UK3;
mutations M1 to M54 are retained and revision 4 adds M55 to M61.

Windows (R1-M11): AT-UK1-11 depends on a real install lock, which Windows lacks until WIN-FEAS CW1
(`C:distribution/lock.py:50-52` yields with no lock); on Windows it is skipped with that reason until
CW1 merges. AT-UK1-18, AT-UK1-19, AT-UK1-21, AT-UK1-24 and AT-UK1-26 run `install.sh` and are
POSIX-only (`install.ps1` has no trust state, no `first_install` call and a gated target). All other
rows run on both.

### 8.1 UK1 (CLI trust core)

| ID | Slice | Test | Red on base because | Mutation |
|---|---|---|---|---|
| AT-UK1-1 | UK1c | Guard: a K1-signed document with no statement upgrades as today; a K2-pinned build accepts a K2-signed document whose statement names K2 | guard | M1 require the signer to differ from the pinned key whenever a statement is present |
| AT-UK1-2 | UK1c | Client pins K1; a K2-signed document carries a B-signed statement (epoch 2, main K2, revokes K1); a K2-signed bundle installs; state holds `key_epoch: 2`, `main_key` K2, `revoked_keys: [fp(K1)]` and the serial | signature invalid today | M2 verify the bundle with the pinned key instead of the resolved key |
| AT-UK1-3 | UK1c | After AT-UK1-2, the client still pinning K1 (in-process) gets a fresh-serial K1-signed document with no statement: refused `upgrade_key_revoked`; state and `current` byte-identical | K1 is still trusted | M3 read revocations from the document only, not from state |
| AT-UK1-4 | UK1b | A statement signed by K1, by K2 or by an unrelated key, or with B's public key embedded but a forged signature, is refused `upgrade_rotation_invalid`; nothing written | no rotation code | M4 verify against the envelope's embedded key |
| AT-UK1-5 | UK1b | A statement whose `main_key` is B, whose `main_key` is in `revokes`, with empty `revokes`, with `epoch` 1 or `true`, or with a fingerprint plus `"\n"` or in upper case, is refused `upgrade_rotation_invalid` | no rotation code | M5 drop the main-differs-from-backup check |
| AT-UK1-6 | UK1b | With stored `key_epoch: 3`, a valid epoch-2 statement is refused `upgrade_rotation_replayed`; an epoch-3 statement naming the stored key is accepted | no epoch | M6 skip the epoch comparison |
| AT-UK1-7 | UK1c | A K1-signed document carrying a valid statement that revokes K1, read by a K1-pinned client, is refused `upgrade_key_revoked` | K1 signature passes today | M7 verify with the pinned key first and accept on success |
| AT-UK1-8 | UK1c | Backup pin is the placeholder: a document with a statement is refused `upgrade_rotation_unavailable`; one without a statement upgrades | no backup pin | M8 skip the statement and use the pinned key when the backup is the placeholder |
| AT-UK1-9 | UK1c | A trusted-key-signed document with `schema_version` `cli-version-document/v2`, a bad-signature document with that schema, and a statement with `cli-key-rotation/v2` each exit 3 with `upgrade_format_unknown` and exactly the D6 human and `--json` text; a document with no `schema_version` still gives `upgrade_document_rejected` | prints "version document rejected: ValueError" | M9 echo the document's `schema_version` in the message (the test plants a marker string there) |
| AT-UK1-10 | UK1c | `decoy upgrade --check` across a rotation reports and leaves `trust_state.json` absent or byte-identical | no rotation | M10 record state on `--check` |
| AT-UK1-11 | UK1c | Process A records epoch 3 (revokes K1 and K2) between process B's pre-lock resolve (epoch 2, main K2) and B's `install_version`; B refuses `upgrade_key_revoked`. The test wraps `installer.install_version` with monkeypatch so the wrapper runs A to completion, then calls through; no production hook (R1-L5). Skipped on Windows until CW1 | no rotation | M11 pass the pre-lock decision into `install_version` |
| AT-UK1-12 | UK1a | `key_epoch` non-int, bool, 0 or negative; `revoked_keys` non-list or non-hex; revoked keys at epoch 1; epoch 2 without a loadable `main_key` or with a revoked one: each refused as unreadable state. Absent fields read as epoch 1 and an empty set; a write after an epoch-2 decision over a state with an extra revoked fingerprint keeps both | fields do not exist | M12 write the document's revoked list in place of the union |
| AT-UK1-13 | UK1c | Retained slot signed by K1, runtime pins K2, state epoch 2: `decoy upgrade --version <old>` refuses `upgrade_rollback_key_rotated`, `current` unchanged; with a runtime pinning K1 and K1 revoked in state, local activation of the same slot refuses `upgrade_key_revoked` | generic activation failure | M13 activate with the stored key without the revocation diagnosis |
| AT-UK1-14 | UK1c | Guard `CT:sentry/release/test_key_choke_point.py` fails on seeded code in a scratch copy: `release_key.pinned_public_pem()` in `cli/upgrade.py`; `import decoy.distribution.release_key as rk; rk.pinned_backup_pem()` in `distribution/installer.py`; `from decoy.distribution.release_key import pinned_backup_pem as p`; `f = release_key.pinned_public_pem` with no call; a string `"release_backup_key.pub.pem"` in `distribution/layout.py`. Passes on the tree with only `__main__._key_unresolved` excepted | guard does not exist | M14 the guard scans only `distribution/` |
| AT-UK1-15 | UK1b | A 64 KiB plus 1 byte document and a 10,000-deep nested document reach the signature check with no statement and refuse `upgrade_signature_invalid`; a spy shows `json.loads` was not called on the oversize bytes | no pre-verify parse | M15 drop the size cap |
| AT-UK1-16 | UK1c | Every new code, human and `--json`: output matches `decoy-error-v1`, contains the code, and contains no PEM line, no fingerprint, no URL other than `DOWNLOAD_PAGE_URL`, and no exception message; each raised error has `__cause__` and `__context__` None. An AST guard finds every exact new code literal only in `errors.TrustCode` and fails on a copy elsewhere | codes do not exist | M16 put `str(exc)` back in the message; M54 copy a new code literal into `cli/upgrade.py` |
| AT-UK1-17 | UK1a | `DECOY_RELEASE_BACKUP_PUBKEY_FILE` is honored with a warning while both pins are the placeholder; ignored with a warning when a real backup key is committed; ignored with a warning when the backup is the placeholder but the main pin is real (the test copies the module with real pems) | override does not exist | M17 honor the override whenever the backup pin is the placeholder |
| AT-UK1-18 | UK1a | Guard after the move: corrupt state refused, absent state a first run, serial replay refused; `install.sh` under `sh` reads `serial` from a state file written by the new writer (with `main_key` and `revoked_keys` present) and refuses a lower serial; a kept unknown field that sorts before `serial` and nests a `serial` (a number, `null`, or a key such as `a"serial`) still writes, and the shell pattern reads the top-level serial | guard (the refactor) | M18 nest `serial` under an object; M50 omit the pattern check |
| AT-UK1-19 | UK1d | A v1 document with `key_rotation` installs through `install.sh` (pinned K2) unchanged, and the built wheel lists `decoy/distribution/release_backup_key.pub.pem` | backup pem absent | M19 bump `schema_version` when `key_rotation` is present |
| AT-UK1-20 | UK1c | R1-B2: client pins K1; a K1-signed document with serial 2^53 is accepted and recorded; then a K2-signed epoch-2 document with serial 1,000 is accepted; state holds `key_epoch: 2` and `serial: 1000`; a later epoch-2 document with serial 999 is refused `upgrade_document_stale` | the global floor refuses serial 1,000 | M26 keep the floor across the epoch change |
| AT-UK1-21 | UK1d | R1-B1, R2-L2: the real `install.sh` under `sh`, pinning K2, installs from a document whose `key_rotation` carries an epoch-2 statement as built by `vd.build_document`; the test asserts `install.sh` read `schema_version`, `serial`, `expires` and `latest` from the top level and skipped the non-replace shell serial fast check because the exact canonical `"key_rotation":"` token was present | field does not exist | M27 emit the statement as a nested object (`install.sh` then refuses the schema); M49 run the old serial fast check despite the statement |
| AT-UK1-22 | UK1c | R1-M1: after epoch 2 is recorded, a K1-pinned client accepts a K2-signed document with no statement; an epoch-2 statement naming K3 is refused `upgrade_rotation_invalid` and changes nothing | main key not stored | M28 accept another key at the stored epoch |
| AT-UK1-23 | UK1c | R1-M2: a client on the latest version runs `decoy upgrade` across a rotation; state records epoch 2, K2 and the revocation under the lock; the same run with `--check` writes nothing | `record=False` on that path | M29 keep `record=False` on the up-to-date path |
| AT-UK1-24 | UK1d | R1-M3: `first_install` given a document with an epoch-2 statement and its signature records `serial`, `latest`, `key_epoch: 2`, `main_key` and `revoked_keys`; a revoked or stale document exits 5 with `first_install: refused (<code>)` and no document value on stderr | records only `latest` and `serial` | M30 `first_install` parses and records without the resolver |
| AT-UK1-25 | UK1c | R1-M4: a `TrustRefusal` raised under the lock in `install_version` is emitted with its own code, not `upgrade_install_failed`; `inspect.signature` of `install_version` and `activate_local_version` has no `expected_public_pem` | parameters exist; all errors map to `install_failed` | M31 map `TrustRefusal` to `upgrade_install_failed` |
| AT-UK1-26 | UK1d | R1-H2, R2-M3, R2-M4, R2-L5, end to end on an existing home (`settings.json`, epoch-2 `trust_state.json`, `current`): the D6 output names `--replace`; `sh install.sh --replace` from an installer pinning K2 installs the new runtime, flips `current`, and leaves settings byte-identical and the revoked set intact. On stock macOS LibreSSL and Linux, an installer pinning revoked K1 derives the fingerprint by the D11 44-byte SPKI path, equal to `signing.fingerprint` for the same PEM, makes zero fetch calls, changes nothing and emits exactly `decoy install: this installer is out of date; download the latest installer`; a same fingerprint planted outside `revoked_keys` does not match. Without `--replace` the refusal text names it. `--replace` with no existing runtime makes zero fetches and emits the exact `replace_no_existing_install` line. With corrupt trust state, a verification fault leaves state and settings byte-identical; a verified replacement atomically resets only state and keeps settings byte-identical | replace mode does not exist | M32 skip the revoked-pin check; M46 accept a wrong SPKI length or prefix; M47 fetch before the revoked check or change its text; M51 allow replace on no home; M52 reset corrupt state before verification |
| AT-UK1-27 | UK1b | R1-L9: a document signed by the trusted key whose `key_rotation` is a number, a list, invalid base64, or base64 of a non-object, is refused `upgrade_rotation_invalid` after verification; nothing written | field ignored | M33 treat a present but undecodable field as absent |
| AT-UK1-28 | UK1c or 88-O | R1-M5, R2-H1: a K1-pinned client first records a K1 document at serial 2^53, then `decoy upgrade --bundle PATH` with a K2-signed bundle and `PATH.key_rotation` records epoch 2 with serial 0. A later normal-serial K2 network document is accepted and records its serial. Without the sidecar the offline install refuses `upgrade_signature_invalid`; a sidecar signed by K1 refuses `upgrade_rotation_invalid` | no offline route on main | M34 the offline route ignores the sidecar; M41 keep the K1 serial floor on the offline epoch rise |
| AT-UK1-29 | UK1a | R1-M8: a state file with an extra top-level field `future_field` keeps it byte-equal after a recording write | writer rebuilds the object | M35 drop unknown fields on write |
| AT-UK1-30 | UK1b | R1-B3, R1-L6, R2-M6: with a committed statement, `vd.build_document` sets `key_rotation` to the base64 of the committed bytes, equal as a string; a committed statement that fails against the backup pin makes the builder raise; with no committed file the field is absent; `build_document(**fields)` where `fields` contains `key_rotation` raises `TypeError` | builder has no field | M36 add a `key_rotation` keyword escape hatch or embed without verifying |
| AT-UK1-31 | UK1a | R2-H3, R2-M5: after the real-pin monkeypatch fixture lands, `keygen --encrypt` writes `ENCRYPTED PRIVATE KEY` PKCS8 that loads only with the passphrase, and `backup-check` prints only the fingerprint when the file's public half equals the patched committed backup pin and exits 1 otherwise | commands do not exist | M44 make the fixture patch only environment seams or make `backup-check` use the unpatched installed pin |
| AT-UK1-32 | UK1a | R2-M1: importing `installer`, `version_document` and `key_rotation` in both fresh-process orders succeeds; `key_rotation.TrustRefusal` is an `errors.InstallError`; `installer.InstallError is errors.InstallError`; an import-graph assertion shows `errors.py` imports no distribution module | cycle appears when the planned imports are added without the leaf | M45 make `key_rotation` import `InstallError` from `installer` |
| AT-UK1-33 | UK1b | R2-L1: `build_document` accepts canonical output of exactly 32 KiB and refuses 32 KiB plus 1 before signing or writing | no builder cap | M48 omit the 32 KiB bound |

### 8.2 UK2 (signer, release check and drill)

Status at `3cdc4fcc`: `keygen --encrypt`, `backup-check` and `check_release_pins` have shipped
(AT-UK1-31). `rotation`, the `check-keys` command checks and the drill have not. Every signer row
runs the real `sign_release.main([...])` with the `release_pins` fixture and a patched `getpass`.
"Unchanged" means the bytes of `key_rotation.json` before and after are equal, or the file is still
absent.

| ID | Slice | Test: exact input and expected outcome | Red on base because | Mutation |
|---|---|---|---|---|
| AT-UK2-1 | UK2a | Pins K1 and B, no statement, `DECOY_RELEASE_KEY_PEM` and `DECOY_RELEASE_KEY_FILE` unset. `rotation --backup-key-file B.enc --new-main-pub K2.pub --epoch 2 --revoke-pub <main pin file>` exits 0. The file holds canonical bytes that `validate_statement` accepts against B: epoch 2, main K2, `revokes` exactly `{fp(K1)}`. Output has no PEM line | subcommand does not exist | M20 load the key through `load_private_key()` (the CI environment path) |
| AT-UK2-2 | UK2a | Each refusal leaves the file unchanged and prints no key text. No `--backup-key-file`, key only in `DECOY_RELEASE_KEY_PEM`: exit 2 from the parser. `--new-main-pub B.pub`, or `--new-main-pub <main pin file>`: `rotation: the new statement does not validate`. Committed epoch 2 with `--epoch 2` or `--epoch 4`: `rotation: the epoch must be one above the committed statement`. Placeholder main pin: `rotation: the main key is still the placeholder` | not built | M21 accept a new main key equal to the backup |
| AT-UK2-3 | UK2b | Regression guard (the builder behavior shipped in UK1b): `make_version_document.py` output carries the committed statement, string-equal (R1-L6), and omits the field when none is committed | guard | M22 `make_version_document.py` strips `key_rotation` before writing |
| AT-UK2-4 | UK2b | At the command: `check-keys <install.sh pinning K2>` exits 1 and prints the `check_release_pins` line when (a) the pin is K2 and the statement names K3, (b) the statement is signed by a key other than B, (c) the pin is still K1 and the statement names K2 (a half commit). It prints `release keys ok` on a consistent set | the command reads only the installer | M24 skip the statement cross-check |
| AT-UK2-5 | UK2c | Drill with real keys and the real `decoy upgrade` over a file-backed fetch. Each statement is the file written by the real `rotation` command, and each version document is built by `vd.build_document` and signed with `sign_bytes`; the drill never calls `_channel.statement_field`. Client 1 (pins K1) goes epoch 1 to 2 to 3. Client 2 (pins K1, never saw epoch 2) goes to epoch 3 directly. Both then refuse a K1-signed and a K2-signed document. Client 2's `revoked_keys` is exactly `{fp(K1), fp(K2)}`; its retained K1-pinned runtime, asked to activate its K1-signed slot, refuses `upgrade_key_revoked` (R1-M6). Lost main key (4.11 case 1): after the epoch-1 install the test deletes K1's private key and keeps both signing variables unset; the epoch-2 ceremony and upgrade still pass | not built | M23 make `revokes` hold only the last key; M61 the drill builds its statements with the test helper |
| AT-UK2-6 | UK2b | R1-H1, at the command, with a real main pin and no flag: `check-keys <install.sh>` exits 1 on a placeholder backup pin, a backup that is not Ed25519, a backup equal to the main key, and a backup listed in the committed `revokes`. With a placeholder main pin and an installer made by `inject-keys` with a throwaway key it prints `release keys ok`, as today | no backup check at the command | M37 run the backup checks only behind a flag |
| AT-UK2-7 | UK2a | R1-M9, Q2: `rotation --backup-key-file` with a file from plain `keygen`, and with an encrypted file whose public half is K3, each exit 1 with `rotation: failed; the key file does not match the committed backup key`, file unchanged. `backup-check` gives its two shipped lines for the same files (the shared loader) | not built | M38 accept an unencrypted backup file |
| AT-UK2-8 | UK2b | R1-M7, C-DESIGN. AST sentry `CT:sentry/release/test_rotation_single_validator.py` over `C:` and `PT:`: string constants exactly equal to `cli-key-rotation/v1`, `revokes` or `epoch` appear only in `C:distribution/key_rotation.py` (constant equality, never substring). `make_version_document.py` calls `vd.build_document` and holds no `key_rotation` constant and no `key_rotation` import, so the statement can reach it only through `build_document` and `committed_statement()`. Seeded scratch copies must fail: `payload["epoch"] < 2` added to `sign_release.py`; `doc["key_rotation"] = ...` added to `make_version_document.py` | sentry does not exist | M39 add an exact `epoch` check in `sign_release.py`; M53 change the sentry to substring matching and seed an unrelated containing string |
| AT-UK2-9 | UK2a | C-V1-1. (a) First rotation: pins K1 and B, `--epoch 2 --new-main-pub K2.pub --revoke-pub K3.pub` exits 1 with `rotation: the revoke list must include the current main key`; no file. (b) Later rotation: pin K2, committed epoch-2 statement (main K2, revokes K1), `--epoch 3 --new-main-pub K3.pub --revoke-pub K1.pub` exits 1 with the same line; file unchanged. (c) The same with `--revoke-pub <main pin file>` exits 0 and `revokes` is exactly `{fp(K1), fp(K2)}` | subcommand does not exist | M55 drop rule 4; M56 build `revokes` from the given keys only |
| AT-UK2-10 | UK2b | C-V1-2. `release_key.pub.pem` is K2, backup B, statement epoch 2 naming K2 and revoking K1. An installer made by `inject-keys --key K1.key` (K1 in both shell forms): `check-keys <it>` exits 1 with `check-keys: the installer pins another key than release_key.pub.pem`. Made with `--key K2.key`: `release keys ok`. A spy shows `_verified_install.installer_key` calls `installer_pin_matches` | exits 0 on the mixed set today | M57 compare only the two shell forms with each other |
| AT-UK2-11 | UK2a | C-V1-3 resume. After AT-UK2-1 on the same tree (file names K2, pin still K1), `rotation --new-main-pub K3.pub --epoch 2 --revoke-pub <main pin file>` exits 1 with `rotation: the committed statement does not name the committed main key`, file unchanged. After the file is deleted the same command exits 0 | subcommand does not exist | M58 drop rule 2 |
| AT-UK2-12 | UK2b | Q8 (a). A K1-pinned client reads a document whose statement is signed by a key other than B: exit 3, code `upgrade_rotation_invalid`, and the human and `--json` hint equal the D6 installer hint; nothing written | the code has no hint (`C:cli/upgrade.py:70-78`) | M60 remove the hint. Dropped if the owner answers Q8 (b) |

### 8.3 Cross-plan (CLI-REL S0)

| ID | Test | Red on base because | Mutation |
|---|---|---|---|
| AT-XR-1 | R1-B3, R1-H1: `candidate.verify_release_set` refuses a set whose `version.json` lacks `key_rotation` while one is committed, carries one that is not string-equal to `committed_statement()`, or carries one when none is committed; and refuses a set whose wheel pins fail `check_release_pins`. Built in CLI-REL S0 | function is on the CLI-REL branch only | M40 skip the statement comparison in `verify_release_set` |
| AT-XR-2 | R2-H2, resign route: after K2 and its statement are committed, `sign-doc resign` reads a K1-signed live document at serial N through the X5 previous-epoch trust input, emits serial greater than N, carries `key_rotation` string-equal to `committed_statement()` and signs the output with K2. The assertion is on `sign-doc` output before `verify_release_set` | CLI-REL verifies the live document only with the committed K2 and has no rotation statement | M42 verify the live document only with K2 or copy its missing or stale statement into the output |
| AT-XR-3 | R2-H2, rollback route: after K2 and its statement are committed, `sign-doc rollback --latest X` reads the K1-signed live serial and the permitted previous-epoch tag document through X5, emits a higher-serial K2-signed output whose `key_rotation` is string-equal to `committed_statement()` and whose rollback fields are correct. The assertion is on `sign-doc` output before `verify_release_set` | CLI-REL verifies both source documents only with the committed K2 and has no rotation statement | M43 verify a source only with K2 or omit the committed statement from rollback output |

### 8.4 UK3 (runbook, contract docs and recovery outcomes)

Status at `3cdc4fcc`: the runbook is absent. The contract doc, the install guide and the
frozen-surface map exist; the map already has the statement tag and its carrier field
(`docs/release/frozen-surfaces.md:33`), and UK3 extends that row.

| ID | Slice | Test: exact input and expected outcome | Red on base because | Mutation |
|---|---|---|---|---|
| AT-UK3-1 | UK3 | Docs sentry `CT:sentry/release/test_key_rotation_docs.py`. `docs/distribution/key-rotation.md` has `Status: current` and the sections Ceremony (14 numbered steps, the publish step after the six checks; C2-V1 below), Stop and resume (the six rows of 4.10), Lost or leaked keys (cases 1 to 4) and Recovery release. Every runbook line that starts with `python -m packaging_tools.sign_release` parses with `sign_release.build_parser()` (the runbook writes example values such as `--epoch 2`, not placeholders). `version-endpoint-contract.md` names `key_rotation` as an opaque base64 string, `cli-key-rotation/v1`, the unknown-format rule and the D12 rules. `docs/install.md` documents `--replace`. The frozen-surface row lists the field, the statement schema, the `trust_state.json` fields and the D12 rules. Readiness row 8 names `check-keys` on the candidate installer. D-V1: in every runbook signer command, each `--out`, `--pub`, `--key` and `--backup-key-file` value, after `~` is expanded, is an absolute path outside the repository root; the root `.gitignore` holds the lines `*.key` and `*.enc`; a seeded runbook line `keygen --out K2.key` and a seeded `.gitignore` without `*.key` each turn it red. D-DESIGN: the Ceremony and Recovery release sections each hold the `pip install -e .` line and the `print(d.__file__)` check before their first signer command. C2-V1, on the Ceremony section: step 1 names `sign-doc` and `publish` as the frozen jobs and names the tag-run `sign` and `sign-publish` jobs as open; in step 11 the `native-v` tag line comes before the `release_inputs.toml` line, which comes before the CLI `v*` tag line; step 12 comes after step 11 and holds `retained/` with no line that starts a publish; the retained set and the `sign-doc` and `publish` approvals appear in step 13 only. A seeded step 1 that says to approve no `native-release` deployment at all, and a seeded step 11 with the CLI tag before the companion pin, each turn it red. C3-V1: step 1 holds the `gh variable set RELEASE_RESIGN_PAUSED --body true` line, the hold on new dispatches and the `gh run list` check, which names `--status` and all five open statuses (`queued`, `waiting`, `pending`, `requested`, `in_progress`) and requires `0` for each; a seeded check with `--limit 50` and no `--status` turns it red (C4-V1); step 11 c names that check before the tag push; the `gh variable delete RELEASE_RESIGN_PAUSED` line is in step 14 and in no step before 13. A seeded runbook without the step 1 pause line (`resign` stays on through 11 c) and a seeded runbook without the step 14 line (`resign` never comes back) each turn it red | runbook does not exist | M25 drop `key_rotation` from the contract doc; a runbook command with a flag the parser lacks must turn it red |
| AT-UK3-2 | UK2c | C-V1-3, the interrupted states fail closed. Regression guard for the signer gate: with the committed pin K1 and the signing variable holding K2 (one store ahead), and with the pin K2 and the variable holding K1 (one store behind), `sign --assert-published f` exits 2 and writes no `f.sig`; with both K2 it exits 0 and `f.sig` verifies under K2. The installer-behind state is AT-UK2-10 and the half commit is AT-UK2-4 (c) | guard | none (guard); its red-first partners are AT-UK2-10 and AT-UK2-4 |
| AT-UK3-3 | UK2c | C-V1-4, lost backup key, home already at epoch 2 (state: `key_epoch` 2, `main_key` K2, `revoked_keys` `[fp(K1)]`, plus `settings.json`). The replacement installer and runtime pin K3 and the new backup key B2. (a) Guard: `sh install.sh --replace` with a K3-signed document that has no statement fails with `first_install: refused (upgrade_signature_invalid)`; state, settings and `current` are byte-identical. (b) The document is built by `vd.build_document` over the file written by the real `rotation --backup-key-file B2.enc --new-main-pub K3.pub --epoch 3 --revoke-pub <K2 pin file> --previous-backup-pub B.pub`: the install succeeds, state holds `key_epoch` 3, `main_key` K3 and `revoked_keys` exactly `{fp(K1), fp(K2)}`, settings byte-identical. (c) The same `rotation` without `--previous-backup-pub` exits 1 with `rotation: the committed statement is not signed by the pinned backup key`. (d) The old runtime (pins K2 and B) running `decoy upgrade` on the (b) document refuses `upgrade_rotation_invalid` and writes nothing. POSIX-only | `rotation` does not exist | M59 validate the committed statement against the pinned backup key even when `--previous-backup-pub` is given |

## 9. Reuse inventory

- Verification: `signing.verify_envelope` (statement) and `signing.verify_detached` (document,
  bundle). No new verifier, no new crypto library.
- Key bytes and identity: `signing.raw_public_bytes` (renamed from
  `_raw_public_bytes_from_pem`) and `signing.fingerprint` beside it.
- Key pin rules and dev override: the pattern of `release_key.pinned_public_pem`.
- Freshness and replay: `installer.check_document_freshness`, `vd.check_fresh`, the `serial` rule.
- Atomic state write: `C:_atomic.py` `write_atomic` (already used for the state file).
- Lock: `installer._exclusive` and `C:distribution/lock.py`.
- Repair slot: `installer._fresh_same_version_slot` for replace mode.
- Error output: `_refuse` and `emit_error` (`decoy-error-v1`, its existing `hint`).
- Signer: `sign_release.py` `keygen`, `sign_bytes`, `_write_atomic`, `check-keys`;
  `make_version_document.py`; the single builder `vd.build_document`.
- Test seams: the UK1a real-pin fixture in existing `CT:conftest.py` patches the two module-level pin paths and the
  `committed_statement()` path; the environment overrides remain dev-build coverage only. Also
  reuse the injected downloader in `install_version` and the existing upgrade e2e harness
  (`CT:e2e/test_upgrade_error_text.py`). About 38 test call sites in
  `CT:unit/test_distribution.py`, `CT:unit/test_distribution_acceptance.py` and
  `CT:unit/distribution/test_bundle_base.py` move from `expected_public_pem=` to the module-path
  fixture.

## 10. Frozen contracts touched

- `cli-version-document/v1`: one optional field, `key_rotation`, an opaque base64 string. Additive;
  v1 readers already ignore unknown fields, and the string form keeps `install.sh`'s grep readers
  correct. Writers refuse canonical documents over 32 KiB; readers retain their 64 KiB cap. Must
  merge before REL-GATE G3 freezes the "Version document and installer contract" row
  (`docs/release/frozen-surfaces.md:23`).
- New `cli-key-rotation/v1`: frozen from 1.0. A later version rides in a new field (D12); a v2 payload
  in `key_rotation` gets `upgrade_format_unknown` from 1.0 installs.
- `trust_state.json`: three additive fields; `serial` keeps its top-level integer form for
  `install.sh` and becomes the per-epoch floor; an offline epoch rise writes 0; unknown fields are
  kept intact because `serial` is written first; no later field may nest `serial`.
- `install.sh`: one new option, `--replace`, with the D11 no-home refusal and corrupt-state recovery
  semantics. The `first_install` argument form is internal to one release.
- Exit codes: none added or changed. Error codes: seven new `code` values; the `--json` error shape
  is unchanged.
- Engine contract: not touched. Nothing in this row reaches the engine, so there is no 2.0 item.

## 11. Placement (checked against CLI CODEMAP "Where Things Go")

| New file | Directory | Basis | Neighbor |
|---|---|---|---|
| `key_rotation.py` | `C:distribution/` | CODEMAP row "Shipped install and update" (`CODEMAP.md:64`); 14 direct Python modules today, 17 after the three new modules, under the fan-out limit of 25; 15 total entries today and 20 after the two data files | `release_key.py` |
| `trust_state.py` | `C:distribution/` | same row; takes code out of `installer.py` (731 lines, cap 800) | `installer.py` |
| `errors.py` | `C:distribution/` | same row; acyclic leaf for the install refusal and closed runtime reason-code registry shared by `installer`, `version_document`, `key_rotation` and the CLI | `installer.py` |
| `release_backup_key.pub.pem` | `C:distribution/` | same row; shipped in the wheel like `release_key.pub.pem` | `release_key.pub.pem` |
| `key_rotation.json` (after the first rotation only) | `C:distribution/` | same row; read by `vd.build_document`, which cannot import `PT:` | `release_backup_key.pub.pem` |
| `.gitattributes` (new) | repo root | git attributes for byte-exact key files | none |
| `test_key_rotation.py`, `test_trust_state.py`, `test_upgrade_rotation.py`, `test_sign_release_rotation.py`, `test_check_keys_release.py`, `test_first_install_trust.py` | `CT:unit/distribution/` | CODEMAP: "new tests go in `tests/unit/distribution/`" | `test_sign_release_sshsig.py` |
| `test_key_choke_point.py`, `test_rotation_single_validator.py`, `test_rotation_reason_codes.py`, `test_key_rotation_docs.py` | `CT:sentry/release/` | CODEMAP sentry row: release-gate and release-path fitness functions are placed here | `test_frozen_surface_map.py` |
| `test_install_replace.py` (shipped in UK1d) | `CT:e2e/` | end-to-end command tests | `test_upgrade_error_text.py` |
| `key_rotation/` with `__init__.py`, `conftest.py`, `test_rotation_drill.py`, `test_lost_key_recovery.py` | `CT:e2e/` | `CT:e2e/` already holds 108 direct Python files, so new end-to-end tests go in a named subpackage (C-DESIGN) | `release_freeze/` |
| `key-rotation.md` | `docs/distribution/` | distribution docs | `version-endpoint-contract.md` |

## 12. Slices

Sizes are production and test lines. Every slice is under 800 lines and 10 production files (R1-L1);
the four slices still to build are each under 400. Commits: Conventional Commits subject at most 72
characters, short or no body, final line `cam`, author `ckeep <decoy@trydecoy.com>`, no other
trailers. Test depth: T0 per edit, T1 per commit, T2 at the gate on the exact head with the slice's
mutations. UK1a to UK1d each ran the full suite at the slice. None of UK2a, UK2b, UK2c or UK3 needs
a full suite: none touches shared fixtures or test config, test tooling, a schema, the dependency
lock or a version pin, and none moves or deletes a test (the reasons are in the second table).

| Slice | Repo | Content | Prod / test | Risk | Depends on |
|---|---|---|---|---|---|
| UK1a | CLI | Merged. H3 fixture, `errors.py` leaf, `trust_state.py`, backup pin, `signing.fingerprint`, `keygen --encrypt`, `backup-check`, `.gitattributes`. AT-UK1-12, 17, 18, 29, 31, 32 | 225 / 390 | R2 | none |
| UK1b | CLI | Merged. `key_rotation.py`, `vd.UnknownFormat`, `DOWNLOAD_PAGE_URL`, `build_document` embed and 32 KiB cap. AT-UK1-4, 5, 6, 15, 27, 30, 33 | 235 / 380 | R2 | UK1a |
| UK1c | CLI | Merged. Resolve under the lock, `record_trust`, upgrade codes, the choke-point guard. AT-UK1-1 to 3, 7 to 11, 13, 14, 16, 20, 22, 23, 25 | 155 / 560 | R2 | UK1b |
| UK1d | CLI | Merged. `install.sh --replace`, `first_install` resolver and recovery. AT-UK1-19, 21, 24, 26 | 155 / 390 | R2 | UK1c |
| UK2a | CLI | The signer: `key_rotation.next_statement`, the shared backup-key loader, `rotation`, `build_parser`; `*.key` and `*.enc` in the root `.gitignore`; the `_cmd_keygen` docstring says the main key is made on the release workstation (Q7). AT-UK2-1, 2, 7, 9, 11 | 130 / 240 | R2 (handles the backup private key) | UK1d |
| UK2b | CLI | The release check: `check-keys` command checks, `installer_pin_matches`, the single-validator sentry, the Q8 hint. AT-UK2-3, 4, 6, 8, 10, 12 | 60 / 260 | R2 | UK2a |
| UK2c | CLI | The drill subpackage: rotation drill, interrupted states, lost-key recovery. AT-UK2-5, AT-UK3-2, AT-UK3-3 | 0 / 380 | R2 (tests only) | UK2b |
| UK3 | CLI | The runbook (4.9 to 4.11), contract doc with D12, frozen-surface row, `docs/install.md`, readiness row 8, roadmap row and shipped log. AT-UK3-1 | docs 309 / 90 | R1 | UK2b (the parser and the final command lines) |
| OWNER-1 | owner | Order (owner decision): (1) create the key offline with `keygen --encrypt` (Q2) and keep two copies; (2) carry only the public half out and commit it (a one-file change, R1; UK2a first changes the custody test at `CT:unit/distribution/test_release_pins_and_custody.py:61`, which today requires the placeholder); (3) pull the commit onto the offline machine; (4) run `backup-check` on each copy against the committed pin. `backup-check` before the commit reports that no backup key is committed yet; there is no `--pub` mode | 3 | owner | Was due 2026-11-28; both pins are still placeholders at `3cdc4fcc`. Needed before the first signed 1.0 candidate (CLI-REL S0) |

Files and line estimates for the slices still to build:

| Slice | Files (lines added or changed) | Total | Full suite |
|---|---|---|---|
| UK2a | `C:distribution/key_rotation.py` +35 (344 today); `PT:sign_release.py` +95 (376 today, the `_cmd_keygen` docstring at `:246-249` included); `.gitignore` +2 (`*.key`, `*.enc`; no tracked file matches either); new `CT:unit/distribution/test_sign_release_rotation.py` 225; `CT:unit/distribution/test_release_pins_and_custody.py` 15 changed (accept the placeholder or a real Ed25519 key that `check_release_pins` passes) | 372 | No. T1 plus T2 with M20, M21, M38, M55, M56, M58. The signer is build-host tooling; the runtime change is one new function with no caller in `C:` |
| UK2b | `PT:sign_release.py` +45; `PT:_verified_install.py` 10 changed; `PT:smoke_install.py` 2 changed; `C:cli/upgrade.py` +1 (Q8); new `CT:unit/distribution/test_check_keys_release.py` 150; new `CT:sentry/release/test_rotation_single_validator.py` 90; `CT:unit/distribution/test_upgrade_rotation.py` +20 | 318 | No. T1 must select the smoke-tool tests and `CT:e2e/test_upgrade_error_text.py`; T2 with M22, M24, M37, M39, M53, M57, M60 |
| UK2c | new `CT:e2e/key_rotation/__init__.py` 1, `conftest.py` 60 (local harness over `tests.conftest.ReleasePins` and `CT:unit/distribution/_channel.py`; no edit to either), `test_rotation_drill.py` 170, `test_lost_key_recovery.py` 150 | 381 | No. Tests only, in a new subpackage. T2 with M23, M59, M61 against the UK2a and UK2b code |
| UK3 | new `docs/distribution/key-rotation.md` 223; `docs/distribution/version-endpoint-contract.md` +40; `docs/install.md` +30; `docs/release/frozen-surfaces.md` 6 changed; `docs/release/release-readiness.md` 2 changed (row 8, so the fixed 18-row contract at `scripts/release/readiness_check.py:29` is unchanged); roadmap row and shipped log 8; new `CT:sentry/release/test_key_rotation_docs.py` 90 | 399 | No. Docs and one sentry. T1 runs `CT:sentry/release/` and `CT:unit/release/` (the frozen-surface map and readiness checks); M25 |

Totals: UK1 shipped about 770 production and 1,720 test lines. Still to build: about 190
production lines, 970 test lines and 309 doc lines, about 1,470 lines. Largest remaining slice
UK3 at 399.

Dated targets: UK1a to UK1d are merged. UK2a and UK2b by 2026-12-09, UK2c by 2026-12-10, UK3 by
2026-12-11, all before REL-GATE G3 freezes the version-document contract. OWNER-1 is late (Q3) and
blocks only the first signed candidate, not these slices: every test uses the fixture keys.

Cross-plan lines (each needs a line in the other plan when that slice is built):

- X1 CLI-REL S0 (required, R1-B3, R1-H1): `sign-set`, `resign` and `rollback` build every document
  through `vd.build_document` (never by copying a live dict to the wire), and
  `candidate.verify_release_set` adds the D7 statement check and `check_release_pins` on the
  wheel's pins. AT-XR-1 (M40) is the test. S0 also runs `check-keys`.
- X2 CLI-REL rollback (R1-L10): `rollback --latest X` verifies `vX`'s tag-run `version.json` with the
  committed key (`origin/plan/cli-rel` plan line 317). After a rotation, a pre-rotation `vX`
  document was signed by a revoked key and fails. The CLI-REL plan must state that rollback across a
  rotation needs `vX`'s document re-signed under the new key (4.9 step 12 f) or is refused.
- X3 WIN-FEAS (R1-M11): CW3 depends on CW1, since the TOCTOU guarantees of this row and of CW3 need a
  Windows lock (`C:distribution/lock.py:50-52`). WIN-FEAS runs the non-POSIX-only rows of section 8
  on Windows (AT-CW3-4) after UK1c and CW1.
- X4 release-chain 88-O (R1-M5): AT-UK1-28 and the sidecar wiring belong to whichever of 88-O and
  UK1c merges second.
- X5 CLI-REL `sign-doc` and `publish` (required, R2-H2, R2-M6): across a rotation, every mode reads
  the live document's serial through `key_rotation.resolve_main_key` with the committed pins and a
  previous-epoch trust state, or through an explicit previous-main-key input that the rotation
  runbook supplies and the mode validates. It must not verify the K1-signed live document only with
  newly committed K2. `resign` and `rollback` build through `vd.build_document`; AT-XR-2 (M42) and
  AT-XR-3 (M43) assert each mode's signed output directly, while AT-XR-1 remains the release-set
  verifier guard.
- X6 CLI-REL and engine native release (required, R2-H2, C-V1-3): ceremony step 7 opens an engine
  pull request that puts K2 in `.github/release-keys/decoy-release-key.pub.pem`; step 9 replaces
  the `DECOY_RELEASE_KEY_PEM` secret of the engine `native-release` Environment. The engine job
  already refuses a secret that is not the committed pin (`assert-key-matches`). The step 7 pull
  request also raises the companion version, because `check-version` requires tag, `pyproject.toml`
  and `Cargo.toml` to agree (CLI-REL plan lines 107 to 110). Step 11 a cuts the companion again
  under K2 on a new `native-v*` tag and 11 b pins it in the CLI before the candidate is tagged
  (step 12 e). The engine has one keyed job, `sign-publish`, which signs, verifies and then
  releases (`native-companion-release.yml:233-298` at `82d80803`: Environment at 237,
  `assert-key-matches` at 272, `verify-signatures` at 277, draft at 281, un-draft at 298). It
  cannot sign without releasing, so the freeze does not cover it: a companion release is a build
  input (CLI-REL plan lines 289 to 291) and reaches an install only inside a published CLI bundle.
- X7 CLI-REL S0 (required, C-V1-3, C2-V1): the candidate mode is the `v*` tag run of `release.yml`
  (jobs `preflight`, `build`, `sign`), which signs and does not publish (CLI-REL plan lines 229 to
  240 and 448 to 450). Its `sign` job signs through `sign --assert-published` and runs `check-keys`
  on the generated installer. `sign`, `sign-doc` and `publish` each wait for their own
  `native-release` approval (line 238; R2 and R4 at lines 426 and 428), so the owner can approve
  `sign` while `sign-doc` and `publish` stay frozen. CLI-REL must keep that split: no publishing
  step in the `sign` job, and no key-bearing step on a tag run outside it. Ceremony steps 1, 8, 11,
  12 and 13 depend on it. Until S0 merges, the runbook marks those CLI steps "after CLI-REL S0".
- X8 CLI-REL S0 (required, C3-V1): every `release.yml` run shares `concurrency: release` with no
  cancel (CLI-REL plan line 239), and the weekly `schedule` selects `resign` (line 234). CLI-REL
  adds a pause switch for the schedule only: on a `schedule` event the run does nothing and exits
  green when the repository variable `RELEASE_RESIGN_PAUSED` is `true`, before any job that names
  the `native-release` Environment starts, so a paused run never waits in the group. Tag runs and
  dispatches ignore the variable. Ceremony steps 1 and 14 set and delete it. The live document is
  not refreshed while it is set; the 7 days of step 1 cover that.

## 13. Owner questions

Recommended answer first in each. Dennis round 1 recommended (a) on all six.

- **Q1 Rollback across a rotation.** (a) Recommended: refuse with `upgrade_key_revoked` from a runtime whose pin is revoked, else `upgrade_rollback_key_rotated`; re-publish supported old bundles and tag documents under K2. (b) Keep K1 valid for local activation, which needs another trust class and weakens revocation.
- **Q2 Backup key custody.** (a) Recommended: create passphrase-encrypted PKCS8 with `keygen --encrypt` offline, keep two USB copies and a separate passphrase, create the key, commit only the public half, pull it to the offline machine, then run `backup-check` on each copy (restore test) and again yearly, never use B in CI. (b) Hardware token: stronger but needs cost and PKCS#11 work. (c) Paper: restore risk.
- **Q3 Deadline for the backup key.** (a) Recommended: 2026-11-28, after R2-M5 lands the H3 fixture then UK1a `keygen --encrypt` and `backup-check`, before the first signed 1.0 candidate. A real main pin with a placeholder backup fails `check-keys`, with no G0 exception. (b) Any date after UK1a and before CLI-REL S0.
- **Q4 Download page.** (a) Recommended: `https://trydecoy.com/download`, the `DOWNLOAD_PAGE_URL` constant, with the `--replace` command. RW-C2b changes it if REL-WEB Q1 changes the domain. (b) Install docs.
- **Q5 Unknown format with an unverifiable signature.** (a) Recommended: fixed `upgrade_format_unknown` text for any non-v1 `cli-version-document/` schema because it adds no capability beyond channel denial. (b) Always show signature invalid.
- **Q6 Backup-key rotation.** (a) Recommended: later statement version in a new field per D12, while v1 remains until B is bad; loss or leak means the recovery release of 4.11 and a website reinstall with `--replace`. (b) Add `backup_key` to v1 now, increasing frozen scope.
- **Q7 Where the new main key is created (4.9 step 2).** (a) Recommended: on the release workstation. Only its public file goes to the offline machine, so that machine takes public files in and gives public files out, and no stick ever carries a private key. The file is written to `~/decoy-ceremony/`, never into the checkout, is unencrypted for at most the 7 days of step 1, and is deleted at step 14 or after a failed step 12. No copy is kept, because a lost main key is repaired by another rotation. (b) On the offline machine with `--encrypt`, carried out encrypted: one more private file in transit and a passphrase to manage.
- **Q8 Installer hint on `upgrade_rotation_invalid`.** (a) Recommended: add the D6 installer hint to this code before 1.0. After a lost-backup recovery it is the only line an old install can show, and a 1.0 install can never learn a better one. UK2b builds it (AT-UK2-12). (b) No hint; rely on the download page and release notes. Then drop AT-UK2-12 and the one line.
- **Q9 Backup key lost after a rotation (4.11 case 3).** (a) Recommended: change nothing, keep B2 ready, and use the recovery release only when the main key must change. Every install keeps upgrading as before. (b) Move to B2 at once with a recovery release, which sends every install through `--replace` now.

## 14. Pre-mortem

- **Backup key absent or leaked.** Missing B fails every candidate through `check-keys`; Q3 and OWNER-1 schedule it. A leaked B plus channel control needs offline encrypted custody and website reinstall (Q2, Q6).
- **Client never sees rotation.** Leaked K1 can serve a fresh K1 document until the client receives the statement, the same limit as TUF; D5 prevents a high serial from extending that block afterward.
- **Statement omitted.** D7's builder plus AT-UK1-30, AT-UK2-3 and AT-XR-1 to AT-XR-3 catch missing or stale statements.
- **CLI-REL source documents still use K1.** X2 handles old rollback documents; X5 resolves the K1 live serial after K2 commit and directly tests resign and rollback output.
- **Native companion still uses K1.** X6 rotates the engine secret and re-signs or re-cuts the pinned companion before K2 publish.
- **Pre-verify parse abused.** The cap and extract-only behavior are covered by AT-UK1-15 and AT-UK1-27.
- **Replace misused.** Existing-home, verification-before-reset and pre-fetch revoked-pin rules are covered by AT-UK1-26.
- **Size or rebase drift.** Trust-state extraction keeps `installer.py` under 800; UK1c rebases if 47-B restructures it first.
- **A private key is committed by accident.** Key files are written only under `~/decoy-ceremony/` by absolute path, `.gitignore` covers `*.key` and `*.enc`, commits add paths by name, and AT-UK3-1 refuses a runbook path inside the repository.
- **The signer edits another checkout's pins.** The pin paths come from the installed package; the runbook requires the editable install of the ceremony commit and prints the package path first (AT-UK3-1).
- **First real ceremony surprises.** AT-UK2-5 drills real keys through the real `rotation` command and the real `decoy upgrade` first.
- **The freeze blocks its own lift.** Step 1 freezes only `sign-doc`, `publish` and the decoy-web merge. Tag-run signing stays open, the companion is signed before the CLI candidate, and AT-UK3-1 fails a runbook that freezes every approval or tags the CLI first. A waiting `resign` run could still hold the shared `release` group, so step 1 pauses the schedule, empties the group and checks it, and step 14 turns `resign` back on (X8).
- **Ceremony stops half way.** Signers refuse any key that is not the committed pin, publishing is frozen until the six checks pass, and 4.10 gives the resume step for each stop (AT-UK3-2, AT-UK2-10, AT-UK2-11).
- **Live document expires during a stalled ceremony.** After step 8 nobody may hold K1, so the live K1 document cannot be signed again. Step 1 requires 7 days of validity before the stores change.
- **Recovery release cannot reach rotated homes.** The recovery statement is one epoch above the highest published and signed by the new backup key; AT-UK3-3 proves it on a home at epoch 2.

## 15. Done when

- [ ] UK1a to UK1d (merged), UK2a, UK2b, UK2c and UK3 are merged with their acceptance tests and
      mutations recorded on the exact merge heads.
- [ ] The frozen-surface map lists `key_rotation`, `cli-key-rotation/v1`, the D12 rules and the
      state fields before REL-GATE G3.
- [ ] CLI-REL and the engine runbook carry cross-plan lines X1, X2, X5 and X6, with AT-XR-1,
      AT-XR-2 and AT-XR-3. Release-chain and WIN-FEAS carry X3 and X4 at their owning slices.
- [ ] OWNER-1 is done: the real backup public key is committed and `check-keys` passes on the 1.0
      candidate.
- [ ] The runbook is in `docs/distribution/key-rotation.md` with the ceremony, the stop-and-resume
      table and the lost-key cases, and Q7 to Q9 are answered or built as recommended.
- [ ] Roadmap row UPGRADE-KEY closed and the shipped log current.

## 16. Not verified by this plan

- No code ran for this plan. Line numbers for UK1 come from reading `origin/main` at `ccc5540a`;
  those for UK2 and UK3 from `3cdc4fcc`; plus the plan branches named in Bases.
- The size of a version document with a base64 statement (estimated under 4 KiB, far under the
  64 KiB cap).
- That CLI-REL S0 adopts X1, X2, X5, X6, X7 and X8; this plan only records them. No release workflow
  is on CLI `main` yet, so ceremony steps 8, 11 and 12 for the CLI store cannot be rehearsed until
  S0 merges.
- The engine side was read, not run: `assert-key-matches` and `verify-signatures` are named in
  `.github/release-keys/README.md` and `native-companion-release.yml` on engine `origin/main`.
- That a GitHub Environment approval can be given to one job and withheld from another. Each job
  that names the Environment waits for its own review, and the ceremony relies on that. The CLI
  jobs exist only in the CLI-REL plan, so the first rehearsal after S0 confirms it.
- The `gh secret set` form in steps 8 and 9, and whether `finish_bundle` can rebuild a retained
  version from its published tarball or needs the original stage. UK3 checks both when it writes
  the runbook.
- The line estimates of section 12 are estimates.
