# `packaging_tools` -- Decoy CLI release pipeline (build host only)

This package is **not shipped** in the `decoy-cli` wheel. It runs on the release build
host / CI to assemble, sign, and publish the self-hosted CLI distribution. The shipped CLI
carries only the verify side, in `decoy.distribution`.

> Named `packaging_tools` (not `packaging`) on purpose: `packaging` is the PyPI library
> `decoy.distribution.version_document` imports for PEP 440 ordering, and a repo-root
> `packaging/` package would shadow it.

## Layout

| Path                       | Role                                                             |
| -------------------------- | ---------------------------------------------------------------- |
| `sign_release.py`          | Ed25519 key custody + detached signing (the only private-key code) |
| `build_bundle.py`          | deterministic per-target bundle assembler                        |
| `make_version_document.py` | assemble + sign the hosted version document                      |
| `install/install.sh`       | POSIX installer (shipped to users)                               |
| `install/install.ps1`      | Windows installer (gated off this cycle; not shipped -- kept corrected for re-enablement) |
| `install/uninstall.sh`     | POSIX uninstaller                                                 |
| `smoke_install.py`         | end-to-end acceptance smoke                                       |
| `signed_checks.py`         | INST-07, 09 and 15 on test copies with a throwaway key            |
| `smoke_dp.py`              | the check that a private fit runs in the finished bundle          |
| `channel_document.py`      | the live update channel: the one reader, the prior rule, the served files |
| `release_evidence.py`      | the sign-inputs and evidence formats one release run hands to the next |
| `release_inventory.py`     | the 36 names of a release set with their digests                  |

## Signing + key custody

Established methodology: Ed25519 via `cryptography`, the same scheme and raw-signature
bytes as the platform's output-passport / air-gapped-manifest signer
(`decoy-platform/api/crypto/signed_envelope.py`). No hand-rolled crypto, no second signer.
The detached signature is over the exact on-disk file bytes, so three verifiers agree:
`openssl pkeyutl -verify -rawin` (install.sh), `decoy.distribution.signing.verify_detached`
(`decoy upgrade`), and the platform primitive (audit).

- The **private key** is sourced from the environment and **never committed**:
  `DECOY_RELEASE_KEY_FILE` (a PEM/PKCS8 0600 file in the release secret store) or
  `DECOY_RELEASE_KEY_PEM` (inline, for a CI secret). It is read only in `sign_release.py`.
- The **public key** is published at `src/decoy/distribution/release_key.pub.pem` (shipped
  in the wheel, pinned by `decoy upgrade`). The signing pass writes it into the released copy of
  `install.sh`, at the `__DECOY_RELEASE_PUBLIC_KEY__` placeholder. `install.ps1` stays a template
  until Windows is released. The committed file holds the real key; a build that carries a
  placeholder there refuses to upgrade rather than trust an unfilled key.
- `sign_release.py` also writes `<file>.sshsig` (`sshsig`, via `ssh-keygen -Y sign`, namespace
  `decoy-release`) and keeps the two pinned forms of the public key in `install.sh` as one key
  (`pubkeys`, `inject-keys`, `check-keys`). See `docs/distribution/version-endpoint-contract.md`.
  `install.sh` picks OpenSSL 3 (`.sig`) or `ssh-keygen` (`.sshsig`) at run time; see `docs/install.md`.
- **Rotation:** follow [the ceremony](../docs/distribution/key-rotation.md#ceremony). The backup key
  signs a statement that names the new main key and revokes the old one. An installation that has
  read the statement refuses the old key.

- **Signing pass:** `scripts/release/_rel_signset.py` (`sign_set`) turns the packed stages of
  the three release targets into one signed set. Every check that needs no key runs first: the
  clean checkout, the version chain, the pins, the strict stage rules, the legal files and the
  SBOM of each stage (its root, its declared CycloneDX 1.6 and its components against the stage's installed distributions).
  The set holds one SBOM per target, copied from its bundle, and `verify_release_set` checks each
  against the bundle's manifest entry. It then loads the key once through `_rel_key.release_key()`, signs, and ends in `candidate.verify_release_set`
  with the expectations it signed from. A refused run leaves no `candidate.json`.
  `release.yml` calls it through `scripts/release/release_pipeline.py sign-set`.
- **Bundle contents:** `build_bundle.assemble_stage` copies `LICENSE.md` and `NOTICE` to the
  stage root. On the release path `_rel_inputs.stage` also adds `sbom.cdx.json`, made from the
  stage's own `dist-info` records (`stage_pins`, `add_sbom`); the manifest covers all three.

Generate a dev/bootstrap keypair:

```sh
python -m packaging_tools.sign_release keygen --out release-key.pem --pub release_key.pub.pem
```

## Build pipeline

The engine repo's `native-companion-release.yml` builds and signs the native wheels when a
`native-v*` tag is pushed. The release consumes those wheels and does not rebuild them. The first
signed native release must exist before a CLI tag can build (see `docs/release/runbook.md`).

The release path is a set of functions in `scripts/release/_rel_inputs.py`. `release.yml` calls them
through `scripts/release/release_pipeline.py fetch-inputs` and `build-stage`. `build_bundle` has no `--sign` flag and cannot
sign a bundle: `finish_bundle` signs only a stage that carries `sbom.cdx.json`, and only
`_rel_inputs.stage` adds it. The one supported way to a signed bundle is `_rel_inputs.stage`, then
`finish_bundle`.

`finish_bundle` also checks the packed archive against `ci/hygiene.toml`. Every member's path is
checked. The text of the files this repo ships (the root files and the `decoy*` packages, not the
interpreter or third-party packages) is checked for markers too. A bundle with a hit is removed and
refused with `bundle_internal_file`; each hit goes to stderr as a path, a rule and a line number.

**What the licence check is.** `packaging_tools/licences.toml` holds a review record for each
platform wheel, and for each pure wheel that shows vendored copyleft code or a copyleft NOTICE
(`stage_licences.pure_evidence`): a human read the upstream build recipes for the exact bytes (filename and sha256)
and listed the bundled code. It is a review record with drift checks, not a detector, because no
file can show static linking. The machine checks that the row exists, carries a `review`, matches
the sha256, claims each native file and each unlicensed SBOM component the wheel shows, and that
the stage keeps every wheel's licence files and SBOMs byte for byte. `stage_licences.worksheet`
prints the evidence for a reviewer.

The CLI wheel is the one exception. Its `licenses/NOTICE` names copyleft licences because it lists
parts of the bundle, and the sha256 of that wheel does not exist before the build, so no row can name
it. `stage_licences.is_own_notice` accepts that one file only while its bytes equal the `NOTICE` of the
checkout. Each third-party package that it names still needs its own `[[package]]` row. The GeoNames
data that it names is part of `decoy-engine`, not a package, and has no row.

**The approval rule.** A component or package passes when every SPDX token of its licence is in
`stage_licences.NO_DECISION` (permissive). Any other licence needs `decision = "<id>"`, and the
`[[decision]]` row of that id lists the exact (package, version, component, spdx) approved by the owner.
An agent never adds a decision the owner did not give. A row that needs a decision and has none
refuses the build.

**The receipt.** `assemble_stage` takes the pinned CPython archive (`python_archive`), hashes it
against the pin, extracts it itself, drops Tcl/Tk, `_dbm` and (after the install) pip with
`ensurepip`, and runs `licence_receipt.licence_gate` once. The gate writes `LICENCE_REVIEW.json` at the
stage root: the runtime pin, the filename and sha256 of each installed wheel, a digest of
`licences.toml` and `staged_licences/`, and `payload_sha256`, one digest of every file of the staged
tree (paths and bytes, licence texts included). `finish_bundle` with a key and `sign_set` call
`check_review_receipt`, which recomputes every one of those from the checkout and from the stage's own
files, and refuses an empty wheel list, a wheel list that is not the installed set, a payload that
changed after the gate (even when the manifest was regenerated), and a payload that holds a `*.whl`
file or an `ensurepip` folder. `sign_set` checks before it loads the key.

The functions run in this order, and each one checks what it fetched:

1. `_rel_inputs.download_closure`: the locked third-party wheels for the target, into a fresh
   directory, with an exact-set check against the lock.
2. `_rel_inputs.fetch_native_wheel`: the signed native companion wheel.
3. `_rel_inputs.fetch_ner_model`: the NER model wheel named by `[ner_model]` in
   `packaging_tools/release_inputs.toml`.
4. `_rel_inputs.fetch_engine_source`: the engine source at the commit `requirements-dev.lock` pins.
5. `_rel_inputs.build_wheels`: the CLI and engine wheels, built from their pinned sources.
6. `_rel_inputs.stage`: takes those wheels, assembles the stage with `build_bundle.assemble_stage`
   (the wheel inventory check runs here), adds the SBOM and runs the native self-check.

Only the output of `stage` is a releasable stage. It is carried to the signing job by
`_rel_inputs.pack_stage` and `open_stage`. That job signs it with `build_bundle.finish_bundle`
(sorted entries, fixed mtime/uid/gid, normalized shebangs, no bytecode), and
`scripts/release/_rel_signset.py` turns the three targets into one signed set. For the hosted
document, `_rel_signset` calls `make_version_document.release_document_bytes()` over the signed
bundles and signs those bytes. `python -m packaging_tools.make_version_document` is the same
document for the acceptance smoke.

## Acceptance smoke

```sh
python -m packaging_tools.smoke_install \
    --python-archive <pinned-cpython.tar.gz> --wheels <wheels-with-closure-and-ner-model>
```

Builds a real signed bundle, serves it locally (bound to 127.0.0.1, loopback only), and asserts:
clean install + `decoy --version` + `decoy run`; one private fit, or a "not certified yet" note when
the engine holds no row for the bundle (a failure only in the release modes); checksum refusal on a tampered byte;
signature refusal on a corrupted signature; a loud native self-check refusal when the
companion is removed; and a real `decoy upgrade` 0.1.0 -> 0.2.0. The harness makes its own
owner-only run folder (`decoy-smoke-*`) under the system temp dir (set `TMPDIR` to move it; it
refuses to start if that is inside the checkout, `--python` or `--wheels`). The run folder holds a
copy of what is staged in the checkout's git index (exported with `git checkout-index`, so the
smoke builds the staged files, not unstaged edits, and untracked or ignored files are left out; an
index entry that is a symlink or submodule stops the run) and a copy of `--wheels`. It builds each decoy-cli wheel there with
its ephemeral key and signer line as the pinned pair, because the installed bundle ignores
`DECOY_RELEASE_PUBKEY_FILE` once a real key is committed. The checkout and the `--wheels` directory
are only read. The run folder is removed on success (`--keep` keeps it) and logged on failure.
The rollback-on-injected-failure path
is asserted by the installer unit test.

## Open lane decisions (for the owner)

- **Windows signature tooling.** install.ps1 verifies Ed25519 via `openssl` on PATH
  (Git-for-Windows ships it) and refuses if absent. A bundled/pinned `minisign` is the
  alternative if requiring openssl is friction.
- **macOS Intel (x86_64):** unsupported at launch. Rosetta-on-arm64 or adding the target
  grows the matrix.
- **Download host + signing-key custody store:** static site + CDN vs object storage;
  where the private key lives and its rotation cadence.
