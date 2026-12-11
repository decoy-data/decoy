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
| `artifacts`     | One `{url, sha256, sig}` per supported target.                          |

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
