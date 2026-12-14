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
  in the wheel, pinned by `decoy upgrade`) and embedded into `install.sh` / `install.ps1`
  at publish time (the `__DECOY_RELEASE_PUBLIC_KEY__` placeholder). The committed file is a
  placeholder; a build that still carries it refuses to upgrade rather than trust an
  unfilled key.
- `sign_release.py` also writes `<file>.sshsig` (`sshsig`, via `ssh-keygen -Y sign`, namespace
  `decoy-release`) and keeps the two pinned forms of the public key in `install.sh` as one key
  (`pubkeys`, `inject-keys`, `check-keys`). See `docs/distribution/version-endpoint-contract.md`.
- **Rotation:** generate a new keypair, publish the new public key in a signed release,
  and keep the old public key in a documented trust set for one deprecation window so
  in-flight installers still verify prior releases.

- **Signing pass:** `scripts/release/_rel_signset.py` (`sign_set`) turns the packed stages of
  the three release targets into one signed set. Every check that needs no key runs first: the
  clean checkout, the version chain, the pins, the strict stage rules, the legal files and the
  SBOM of each stage (its root, its declared CycloneDX 1.6 and its components against the stage's installed distributions).
  The set holds one SBOM per target, copied from its bundle, and `verify_release_set` checks each
  against the bundle's manifest entry. It then loads the key once through `_rel_key.release_key()`, signs, and ends in `candidate.verify_release_set`
  with the expectations it signed from. A refused run leaves no `candidate.json`. It has no
  command line yet.
- **Bundle contents:** `build_bundle.assemble_stage` copies `LICENSE.md` and `NOTICE` to the
  stage root. On the release path `_rel_inputs.stage` also adds `sbom.cdx.json`, made from the
  stage's own `dist-info` records (`stage_pins`, `add_sbom`); the manifest covers all three.

Generate a dev/bootstrap keypair:

```sh
python -m packaging_tools.sign_release keygen --out release-key.pem --pub release_key.pub.pem
```

## Build pipeline

The native wheel matrix is already green and durable-signed by the engine repo's
`native-companion-release.yml` (tag-triggered). Consume those wheels; do not rebuild them.

1. Populate a wheels dir with the full closure of the `[all,otel]` extras, the three matched
   Decoy wheels (`decoy-cli`, `decoy-engine`, `decoy-engine-native` for the target) and the NER
   model wheel. Do not pass the runtime lock to pip as `-c`: its hashes turn on hash checking for
   every download, and the Decoy wheels have no hash in it. The release path
   (`scripts/release/_rel_inputs.py`) does this in three parts, and the manual steps match it:

   - Third-party wheels. Run the target interpreter's pip with the target lock as a hashed
     requirements file, so only the locked wheels download (`<py>` is the pinned standalone
     CPython's `bin/python3`; `download_closure` repeats the `--platform` option for each
     manylinux or macOS tag in `TARGET_TAGS`):

     ```sh
     <py> -I -m pip download --isolated --require-hashes --only-binary=:all: --no-deps \
         -r packaging_tools/locks/runtime-<target>.lock \
         --python-version 3.12 --implementation cp --abi cp312 \
         --platform <tag> [--platform <tag> ...] --dest wheels
     ```

     `download_closure` then checks that `wheels` holds exactly the locked set, each wheel at its
     locked version with a locked hash.
   - Decoy wheels. Copy in the three matched wheels from the signed release, after verifying
     them. They are not in the third-party lock.
   - NER model. Fetch the wheel named by `[ner_model]` in `packaging_tools/release_inputs.toml`
     (`asset`, from the release `tag`) into `wheels` and check that its SHA-256 equals the
     `sha256` value in that table. The bundle build installs `decoy-cli[all,otel]` and the model
     wheel from this dir with no index, so a dir without the model fails the build.

2. Fetch the pinned standalone CPython for the target (python-build-standalone; `uv python
   install <ver>` fetches exactly this).

3. Assemble + sign each per-target bundle:

   ```sh
   DECOY_RELEASE_KEY_FILE=release-key.pem \
   python -m packaging_tools.build_bundle \
       --version <ver> --target linux-x86_64 \
       --python <standalone-cpython-dir> --wheels wheels --out dist --sign
   ```

   Produces `dist/decoy-<ver>-<target>.tar.gz` + `.sha256` + `.sig`. The archive is
   reproducible (sorted entries, fixed mtime/uid/gid, normalized shebangs, no bytecode).

   `build_bundle.build_bundle` is two steps: `assemble_stage` builds the unsigned stage directory,
   and `finish_bundle` signs and packs it, reading the version and target from the stage's own
   `manifest.json`. The release path runs them in different jobs, with the stage carried between
   them by `_rel_inputs.pack_stage` and `open_stage` (`scripts/release/_rel_inputs.py`).

4. Assemble + sign the version document:

   ```sh
   DECOY_RELEASE_KEY_FILE=release-key.pem \
   python -m packaging_tools.make_version_document \
       --version <ver> --min-supported <floor> \
       --dist dist --base-url <artifact base, no version> \
       --out version.json --sign
   ```

5. Publish the bundles, their sidecars, and `version.json`(`.sig`) to the download host.

## Acceptance smoke

```sh
python -m packaging_tools.smoke_install \
    --python <standalone-cpython-dir> --wheels <wheels-with-closure-and-ner-model>
```

Builds a real signed bundle, serves it locally (bound to 127.0.0.1, loopback only), and asserts:
clean install + `decoy --version` + `decoy run`; checksum refusal on a tampered byte;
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

## Open lane decisions (flag to Cam)

- **Windows signature tooling.** install.ps1 verifies Ed25519 via `openssl` on PATH
  (Git-for-Windows ships it) and refuses if absent. A bundled/pinned `minisign` is the
  alternative if requiring openssl is friction.
- **macOS Intel (x86_64):** unsupported at launch. Rosetta-on-arm64 or adding the target
  grows the matrix.
- **Download host + signing-key custody store:** static site + CDN vs object storage;
  where the private key lives and its rotation cadence.
