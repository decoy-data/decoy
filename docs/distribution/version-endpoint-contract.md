# Version endpoint contract (`cli-version-document/v1`)

The Decoy-hosted version document is the source of truth for the self-hosted update
channel. It feeds `install.sh` / `install.ps1`, `decoy upgrade`, and the startup update
notice. For V1 it is a **static file** served behind a CDN; nothing requires a live
service.

Treat it as an external, versioned contract (per the api-and-compatibility rule): the
schema is versioned, and an older CLI reading a newer document degrades cleanly rather
than crashing.

## Location

```
https://trydecoy.com/cli/version.json        the signed document (canonical JSON)
https://trydecoy.com/cli/version.json.sig    detached Ed25519 signature (base64) over the file bytes
https://trydecoy.com/cli/version.json.sshsig the same key's signature in SSHSIG format (armored)
```

Per-version bundles are GitHub Release assets of `decoy-data/decoy`, not files on the site. The
document above and its sidecars stay under `trydecoy.com/cli/`:

```
https://github.com/decoy-data/decoy/releases/download/v<version>/decoy-<version>-<target>.tar.gz
https://github.com/decoy-data/decoy/releases/download/v<version>/decoy-<version>-<target>.tar.gz.sha256
https://github.com/decoy-data/decoy/releases/download/v<version>/decoy-<version>-<target>.tar.gz.sig
https://github.com/decoy-data/decoy/releases/download/v<version>/decoy-<version>-<target>.tar.gz.sshsig
```

## Files on the site

The site serves eight files under `https://trydecoy.com/cli/`, and no others. They are the version
document and the installer, each with its `.sig`, `.sshsig` and `.sha256` sidecars:

| File | What it is |
|---|---|
| `version.json` | The signed version document. |
| `version.json.sig` | Detached Ed25519 signature (base64) over the document bytes. |
| `version.json.sshsig` | The same key's signature in SSHSIG format. |
| `version.json.sha256` | The SHA-256 of the document. |
| `install.sh` | The rendered installer, with the release key pinned. |
| `install.sh.sig` | Detached Ed25519 signature (base64) over the installer bytes. |
| `install.sh.sshsig` | The same key's signature in SSHSIG format. |
| `install.sh.sha256` | The SHA-256 of the installer. |

No key file is on the site. The release key is kept in the CLI repository
(`https://github.com/decoy-data/decoy`): `src/decoy/distribution/release_key.pub.pem` is the PEM
form, and `src/decoy/distribution/release_key.allowed_signers` is the SSH form that
`ssh-keygen -Y verify` reads. The signer file is generated from the PEM file by
`python -m packaging_tools.sign_release write-allowed-signers`, and a CI check and `check-keys`
refuse a pair that does not match. A user checks the installer against that GitHub copy, as
`docs/install.md` ("Check the installer before you run it") describes.

## Privacy contract

The update check is a client request for `version.json`. These rules bind it. The sentries and
tests behind them are named in the docstring of `src/decoy/_update_check.py`.

- P1: The request is `GET <path>` with no query string and no body. It carries exactly the headers
  `Host`, `User-Agent: decoy-update-check`, `Accept-Encoding: identity` and `Connection: close`. A
  proxy the user configured still applies.
- P2: No redirect is followed. Any 3xx ends the check with no notice.
- P3: At most one request per 24 hours per user cache. None under CI, when stdout or stderr is not
  a TTY, with `--no-update-check` or `DECOY_NO_UPDATE_CHECK`, or when the caller suppresses it.
- P4: The cache file holds exactly `checked_at` and `latest`. Nothing reads or creates an
  identifier.
- P5: The body is read up to 64 KiB. `latest` is kept and shown only in canonical PEP 440 form. Any
  failure caches `latest: null`, so one request per 24 hours still holds.
- P6: The endpoint is a static file on the site host. That host sees the request address, as any
  web host does. Bundle downloads go to GitHub, not to the site host.

## SSHSIG sidecars

Every file that has a `.sig` also has a `.sshsig`: an armored `-----BEGIN SSH SIGNATURE-----`
block made by `ssh-keygen -Y sign` with the same release key. A host whose OpenSSL cannot
verify Ed25519 (stock macOS) checks it with the `ssh-keygen` it already has. The document
schema does not change: a bundle's `.sshsig` URL is its artifact `url` plus `.sshsig`, so the
document carries no `sshsig` field.

- Namespace: `decoy-release`
- Identity: `decoy-release@trydecoy.com`
- `allowed_signers` holds one line, with the release key as a base64 `ssh-ed25519` blob:
  `decoy-release@trydecoy.com namespaces="decoy-release" ssh-ed25519 <base64 key blob>`
- Verify (exit 0 means the signature is good):

```
ssh-keygen -Y verify -f allowed_signers -I decoy-release@trydecoy.com -n decoy-release -s version.json.sshsig < version.json
```

## Document shape

The file bytes are **canonical JSON**: `json.dumps(payload, sort_keys=True,
ensure_ascii=False, separators=(",", ":"))`. The signer signs exactly those bytes, so the
shell installer (`openssl pkeyutl -verify -rawin`) and `decoy upgrade`
(`decoy.distribution.signing.verify_detached`) verify the identical signature with no
re-serialization step.

```json
{
  "schema_version": "cli-version-document/v1",
  "latest": "0.1.0",
  "min_supported": "0.1.0",
  "yanked": ["0.0.9"],
  "message": "",
  "generated": "2026-10-26T00:00:00Z",
  "artifacts": {
    "linux-x86_64":  {"url": "...", "sha256": "<hex>", "sig": "<url>"},
    "linux-aarch64": {"url": "...", "sha256": "<hex>", "sig": "<url>"},
    "macos-arm64":   {"url": "...", "sha256": "<hex>", "sig": "<url>"}
  }
}
```

The advertised targets are exactly `decoy.distribution.targets.SUPPORTED_TARGETS`
(the document generator iterates it). `windows-x86_64` is GATED OFF this cycle and so
carries no artifact (see
`docs/distribution/decisions/2026-10-26-windows-target-gated.md`); a Windows host
refuses at target detection rather than installing an unrunnable path.

| Field           | Meaning                                                                 |
| --------------- | ----------------------------------------------------------------------- |
| `schema_version`| Contract version. A consumer that does not recognize it refuses to act. |
| `latest`        | Newest non-yanked release. The default install/upgrade target.          |
| `min_supported` | Floor below which a CLI should hard-upgrade (advisory in V1).           |
| `yanked`        | Versions pulled post-release; never offered as an upgrade.              |
| `message`       | Optional advisory shown on upgrade / notice.                            |
| `generated`     | UTC timestamp the document was produced.                                |
| `artifacts`     | One `{url, sha256, sig}` per supported target.                          |
| `key_rotation`  | Optional. An opaque base64 string, never a nested object. See below.    |


## Key rotation field

A document may carry one extra top-level field, `key_rotation`. Its value is one string: standard
base64 of a signed envelope. The envelope payload has the tag `cli-key-rotation/v1`. It holds the
epoch, the new main key (`main_key`), the SHA-256 fingerprints of every revoked key (`revokes`)
and an issue time. The offline backup key signs the envelope. The main key signs the document.
The string is opaque on purpose: `install.sh` reads document fields with `grep` over the
canonical bytes, and a nested payload with its own `schema_version` would be read first.

How a client treats the field:

- A client with the backup key pinned checks the statement against that key. It then picks the
  main key from the statement and verifies the document with that key. Only after the document
  verifies does it record the new main key, the epoch and the revoked keys in `trust_state.json`.
  A document with no statement is verified with the key the client has stored.
- A statement with an epoch below the stored epoch is refused as replayed. A statement with the
  same epoch is accepted only when it names the main key the client already stores and that key
  is not revoked, so a repeated document is harmless. A statement that names a revoked key is
  refused. `revokes` is cumulative, so a client that missed an epoch still revokes every earlier
  key.
- A document whose `schema_version` is not `cli-version-document/v1`, or a statement whose tag
  is not `cli-key-rotation/v1`, is refused with `upgrade_format_unknown`. The message tells the
  user to download the latest installer and run it with `--replace`. No text from the document
  reaches the message.

Rules for later versions (D12):

- A later statement version, such as `cli-key-rotation/v2`, rides in a new top-level field, for
  example `key_rotation_v2`. Documents keep the v1 `key_rotation` field for as long as the v1
  backup key is good, so existing installs keep rotating. A v2 payload placed in `key_rotation`
  is refused with `upgrade_format_unknown`.
- A later `trust_state.json` field never changes the meaning of an existing field and never
  nests a key named `serial`. `install.sh` reads the first `"serial":` in the file.

The owner steps are in [key-rotation.md](key-rotation.md).

Version ordering is PEP 440 (`packaging.version`).

## Compatibility rules

- **Unknown top-level fields are ignored** by the client (forward-compatible).
- A **missing target** in `artifacts` is not an error: that target simply has no bundle in
  this document, and the client refuses that one target rather than crashing.
- The client **never** trusts the document before verifying its signature against the
  pinned release key. The document carries the per-bundle `sha256`, so the installer
  verifies the checksum against a signed source, and the bundle's own `.sig` is the
  trust anchor.
- The startup notice reads only `latest`; it sends no data and fails silent.

## Rollback

The release unit is one signed bundle set plus the updated version document. To roll a
release back, re-point `latest` at the previous version and re-sign the document;
`decoy upgrade` and a fresh install then resolve the previous bundle. The managed runtime
keeps the prior version on disk, so a client rolls back with `decoy upgrade --version
<previous>` without any network change.
