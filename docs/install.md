# Installing the Decoy CLI

Decoy ships as a **signed, self-contained, per-platform bundle** served from Decoy, not
from public PyPI. One command lays down a managed runtime (a bundled Python + the matched
engine, native companion, and CLI) and puts a `decoy` launcher on your PATH. You do not
bring your own Python, and a fast native run is guaranteed: every bundle ships the
platform-matched Rust companion and refuses loudly if it is missing, rather than silently
dropping to the slow path.

> License: the engine and CLI ship under FSL-1.1-ALv2 (see [LICENSING.md](../LICENSING.md)).
> Public `pip install` is not the install path today.

## Quick install

Linux / macOS: once the download is live, this command fetches the install script from
`trydecoy.com`, checks the bundle checksum and signature, installs the bundle and puts the
`decoy` launcher in a directory it names.

The download is not published yet. The command below does not work until it is.

```sh
curl -LsSf https://trydecoy.com/cli/install.sh | sh
```

Windows is **not supported at launch** (see Supported platforms below).

If the installer prints an `export PATH=...` line, the launcher directory is not on your `PATH`
yet. Run that line, or add it to your shell profile and restart your shell. If it prints no such
line, you can go on. Then check the install:

```sh
decoy --version
decoy doctor
```

`decoy doctor` confirms the bundled Python, the engine, and a **present, healthy** native
companion.

## Supported platforms

| Target          | Notes                                   |
| --------------- | --------------------------------------- |
| `linux-x86_64`  | glibc, manylinux_2_28+                   |
| `linux-aarch64` | glibc, manylinux_2_28+                   |
| `macos-arm64`   | Apple Silicon                            |

macOS Intel (x86_64) is **not supported at launch** (it is not in the native wheel
matrix). Windows (x86_64) is **gated off this cycle** until its install/upgrade/rollback
lifecycle is verified end to end (see
`docs/distribution/decisions/2026-10-26-windows-target-gated.md`). On an unsupported
platform the installer refuses with a clear message rather than installing a slow or
broken runtime.

A full install is roughly 600-650 MB on disk (the bundled interpreter plus pandas /
Polars / DuckDB / PyArrow and the native companion).

## What the installer verifies

Before anything is laid down, the installer:

1. fetches the signed version document and verifies its **Ed25519 signature** against the
   release public key pinned in the installer;
2. verifies the bundle's **SHA-256 checksum** against that signed document;
3. verifies the bundle's own **Ed25519 signature**;
4. extracts into a quarantine directory and re-checks every file against the bundle's
   signed manifest;
5. runs a **native-companion self-check** and refuses loudly if the companion is missing
   or ABI-mismatched.

Only then does it swap the new runtime into place. **A failed checksum or signature is a
hard refusal, never a warning-and-continue.** Verification uses `openssl` (Ed25519); the
installer requires it and refuses rather than skip signature verification.

The signed version document is also checked for shape and status, in both the shell
installer and `decoy upgrade`: a correctly signed document of any schema other than
`cli-version-document/v1` is refused, and a version the document lists as **yanked** is
refused whether it is the latest or an explicit `--version` pin. The extracted bundle must
declare the requested version and this host's target; a mismatch is refused before the
bundle's interpreter is run and before any version directory is staged.

**Where the SHA-256 checksum is (and is not) signed.** The checksum is *not* a universal
signed sidecar:

| Path | Checksum source | Trust anchor |
|---|---|---|
| Latest release (installer or `decoy upgrade`) | `sha256` in the **signed** version document | signed checksum + bundle signature |
| Pinned older version (`--version <not latest>`) | the published `.sha256` sidecar, **unsigned**, best-effort (skipped if absent) | bundle Ed25519 signature only |
| Offline `DECOY_LOCAL_BUNDLE` | the required local `.sha256` sidecar, **unsigned** | bundle Ed25519 signature only |

The v1 document carries only the latest release's artifacts, so a pinned older download has
no signed checksum; a corrupted or tampered older bundle is caught by the signature, not
the checksum. The offline path has no version document at all, so yank status cannot be
checked there (no network by design); the pinned-key signature is still enforced.

**Run-time companion enforcement.** The native companion is re-checked on every
invocation of a *managed* runtime, not only at install: if it is removed or becomes
ABI-mismatched afterwards, every command except `decoy upgrade` (the repair path) and
`--version`/`--help` refuses loudly with exit code 3 and points at `decoy upgrade --force`.
A pip/dev install is never guarded; it keeps the engine's optional-accelerator contract.

## Upgrading

The one-line installer is **first-install-only**: it lays down a fresh runtime and refuses
to replace an existing one (re-running it on an installed host prints a notice and points
you here). Every upgrade and same-version repair goes through `decoy upgrade`:

```sh
decoy upgrade          # upgrade to the latest release if one is available
decoy upgrade --check  # report only; change nothing
decoy upgrade --version 0.2.0   # install a specific version (pin or downgrade)
decoy upgrade --force  # reinstall/repair the current version from verified bits
```

`decoy upgrade` re-runs the same verified install against the hosted version endpoint,
stages the new runtime in a fresh version directory beside the current one, and swaps the
`current` pointer atomically. It never replaces a version directory in place -- a
same-version repair stages a distinct directory and flips to it, then reclaims the old one
-- so an interrupted upgrade always leaves a working runtime. The previous version stays on disk, so a rollback is:

```sh
decoy upgrade --version <previous-version>
```

When that version is still installed locally (the common rollback case), this is an
atomic `current`-pointer swap back to the retained runtime: no download, and it never
overwrites the bits it is rolling back to. A version not present locally is downloaded
and verified by the published URL convention, and is installed only if the downloaded
bundle actually declares that version (a resolution mismatch refuses without touching any
existing version directory). A failed post-upgrade validation rolls the `current` pointer
back automatically.

**Offline-rollback policy.** Rolling back to a retained local version resolves before any
network access and works with no network. It still requires a pinned release key (a build
with the unresolved placeholder refuses), and it re-verifies the retained runtime's signed
manifest and native self-check before flipping. It does **not** consult the yank list (that
needs the network): activating a retained version that was yanked after you installed it is
allowed, and `decoy upgrade --check` online reports the yank. Add `--force` to re-download
and re-verify instead.

**Guarantee.** Install, upgrade and rollback are interruption-safe on supported POSIX
systems: a fresh directory is staged and `current` is flipped with one atomic rename, so
a killed process leaves either the old or the new runtime live. Power-loss durability
(fsync ordering of the flip) is **not** claimed.

### Recovery after a key change: `--replace`

The installer normally refuses to touch an existing install. When the release key rotates
and your install cannot follow, or when your install cannot read a newer update document,
`decoy upgrade` exits 3 and tells you to download the latest installer and run it with
`--replace`:

```sh
sh install.sh --replace
```

`--replace` installs a new runtime beside the old ones, flips the `current` pointer and
rewrites the launcher. It keeps `settings.json`, `trust_state.json` and every retained
version, and it deletes nothing. It checks the document and the bundle against the key the
installer pins and against the trust state already in your home. Notes:

- An installer whose pinned key is revoked in your home refuses before any download and says
  to get the latest installer.
- With no existing install, `--replace` refuses with `replace_no_existing_install`. Run the
  installer without `--replace`.
- If `trust_state.json` is unreadable, the verified replacement resets only that file, after
  every check has passed. `settings.json` is never changed.
- `--replace` cannot be combined with `uninstall`.

The owner side of a key change is in
[key-rotation.md](distribution/key-rotation.md).

## Update notice

On an interactive start, Decoy checks the version endpoint at most once per day and prints
one line to stderr if a newer version exists. It is advisory and non-blocking, sends no
data or identifiers, and fails silent on any network error. Suppress it with any of:

- `decoy --no-update-check ...`
- `DECOY_NO_UPDATE_CHECK=1`
- a non-interactive / piped / CI session (suppressed automatically).

## Offline / air-gapped install

Download the bundle, its `.sha256`, and its `.sig` for your target on a connected machine,
copy all three to the target, then:

```sh
DECOY_LOCAL_BUNDLE=/path/to/decoy-<version>-<target>.tar.gz sh install.sh
```

The installer verifies the checksum and signature from the local sidecars exactly as it
would for a download. This is a first install only (like the online bootstrap, it refuses
to replace an existing runtime). The update check degrades silently with no network.

## Uninstall

```sh
sh install.sh uninstall     # or: sh uninstall.sh
```

This removes `~/.decoy` and the `decoy` launcher. Remove the PATH line from your shell
profile if you added one.

## Leftover scratch after an interrupted run

A run that is killed (a crash, `kill -9`, the machine losing power) can leave a private scratch
folder in your temp folder. The folder may hold source data, so treat it like the source files.

`decoy doctor` shows one `scratch` row. It counts the folders that Decoy can prove no running
process holds. `decoy run` prints one warning with the same count before it starts. Both only
count. Neither removes anything, and a run that is still working is never counted.

The temp folder decides the place: the first of `TMPDIR`, `TEMP` and `TMP` that is set, or the
system default. Only Decoy can tell a leftover folder from
one that it keeps, so do not delete folders by name. Decoy does the removal itself in a later
release. A temp folder that your system clears at boot clears these folders as well.

If the temp folder sits on a network file system without file locks, nothing can be proved dead,
so nothing is counted.

The count leaves these out. They sit in the same temp folder and can hold source data too:

- The snapshot that `decoy run --duckdb-source` makes (`decoy-duckdb-...`).
- The spool file that a `decoy.api` call makes for in-memory data (`decoy-mask-...`).
- The engine job folders `decoy-scan-integrity-*` and `decoy-isolated-run-*`.
- Anything on Windows.

They are private to your user (folders 0700, files 0600). Decoy cannot prove them dead, so it
neither counts nor removes them. Remove one only when no Decoy process of your user is running.

## Where things live

```
~/.decoy/
  versions/<version>/   one extracted bundle (python/, decoy launcher, wheels, manifest)
  current -> versions/<version>   the live runtime (the atomic swap point)
  cache/                update-check cache
~/.local/bin/decoy      the launcher on PATH (POSIX)
```

`DECOY_HOME` and `DECOY_BIN_DIR` override the install root and launcher directory.
