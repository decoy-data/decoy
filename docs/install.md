# Installing the Decoy CLI

Decoy ships as a **signed, self-contained, per-platform bundle** served from Decoy, not
from public PyPI. One command lays down a managed runtime (a bundled Python + the matched
engine, native companion, and CLI) and puts a `decoy` launcher on your PATH. You do not
bring your own Python, and a healthy native companion is guaranteed: every bundle ships the
platform-matched Rust companion and refuses loudly if it is missing, rather than silently
dropping to the slow path.

> License: the engine and CLI ship under FSL-1.1-ALv2 (see [LICENSING.md](../LICENSING.md)).
> Public `pip install` is not the install path today.

## Install methods

| Method | For | What it includes | What it needs | Details |
| --- | --- | --- | --- | --- |
| **Website download (signed bundle). Recommended.** | Everyone who runs Decoy for real work | Bundled Python 3.12, `decoy-cli`, `decoy-engine`, the platform-matched native companion, and every optional package (cloud, ner with its model, geo, mimesis and otel; see below) | Linux (x86_64 or aarch64, glibc 2.28+) or macOS Apple Silicon, `openssl` 3.0+, `tar`, `mktemp`, `sha256sum` or `shasum`, `curl`, free disk (see [Install size](#install-size)) | [Quick install](#quick-install) |
| Website download, checked first | Teams that will not pipe a script into a shell | The same bundle as above | The same, plus `ssh-keygen` (OpenSSH 8.1+) | [Check the installer before you run it](#check-the-installer-before-you-run-it) |
| Offline / air-gapped bundle | Hosts with no network | The same bundle, carried in on five files | The five release files, `openssl` 3.0+ or `ssh-keygen` (OpenSSH 8.1+), `tar`, `mktemp`, `sha256sum` or `shasum` (no `curl` on the target) | [Offline / air-gapped install](#offline--air-gapped-install) |
| From source | Contributors who read, test or change Decoy | CLI and engine in editable mode. No bundled Python, no native companion unless you build it. Extras are opt-in by name | `git`, Python 3.12 (3.11 and older, and 3.13 and newer, do not work), the Rust toolchain for the companion | [Install from source](#install-from-source) |

Public `pip install` is not an install path. The website download methods need the
installer and bundle files at the addresses in this guide. If the Quick install command
reports that the file is not found, those files are not at that address.

**What the recommended method includes, checked against the build.** The bundle builder
installs `decoy-cli[all,otel]`, the `en_core_web_sm` model wheel, `decoy-engine` and
`decoy-engine-native` (`packaging_tools/build_bundle.py`, `_install_wheels`). The hashed
runtime locks are compiled from `pyproject.toml` with `--extra all --extra otel`
(`scripts/dev/lock.sh`, `compile_release`). So one install gives every listed package set, with no
second install step and no network call at first use. Differential-privacy fits are the exception:
they also need a package set that the engine certifies, and no install has one today (see
[Differential-privacy fits](#differential-privacy-fits)):

| Package set | In the bundle | What it is for |
| --- | --- | --- |
| `cloud` (S3 and GCS SDKs) | Yes | The CLI does not read or write S3 or GCS yet, so this set has no use in a run today |
| `ner` (spaCy and the `en_core_web_sm` model, version 3.8.0) | Yes | Text PII detection: `text_redact`, `text_mask` and `scan --detectors ner`. `decoy models install ner` reports the model as already installed. Other models need a source install |
| `geo` (H3) | Yes | `geo_generalize` with `type: lat_lng` |
| `mimesis` | Yes | The five Mimesis-backed providers: `person_name`, `person_first_name`, `person_last_name`, `person_full_name` and `person_email`. `person_phone` and `person_dob` stay on Faker |
| `otel` (trace export for `--otel-endpoint`) | Yes | See [Optional tracing extra](#optional-tracing-extra). Export stays off unless you name an endpoint |

The bundle leaves out `hashicorp-vault` and `sftp`, because the CLI has no command that uses them.
A pip or source install is not the supported way to get these sets; the lines in the
[Install from source](#install-from-source) section are for contributors.

The recommended path is the website download. The bundle carries the native companion and every package set in the table above.

## Quick install

Linux / macOS: this command fetches the install script from `trydecoy.com`, checks the bundle
checksum and signature, installs the bundle and puts the `decoy` launcher in a directory it names.
The download is not published yet. Until it is, use [Install from source](#install-from-source).

```sh
curl -LsSf https://trydecoy.com/cli/install.sh | sh
```

Windows is **not supported at launch** (see Supported platforms below).

If the launcher directory is not on your `PATH`, the installer sets it up. It writes two small
files, `~/.decoy/env` (POSIX shells) and `~/.decoy/env.fish`, that add the folder to `PATH` only
when it is missing. It then appends one line to your shell startup file that loads `env`: for bash, `~/.bashrc` and
the first of `~/.bash_profile`, `~/.bash_login` and `~/.profile` that exists (`~/.profile` is
created if none does); for zsh, `~/.zshrc`; for other shells, `~/.profile`. For fish it writes
`~/.config/fish/conf.d/decoy.fish`. The installer only appends that one line. It never rewrites a
startup file, so links and file modes stay as they are, and a second run adds nothing. It leaves
alone a `decoy.fish` or `env` file that it did not write, and a startup file it cannot read or
write, and prints the manual step instead. Open a new shell to use
the launcher. To keep your startup files untouched, set `DECOY_NO_MODIFY_PATH=1`. If the
installer cannot edit a file, it says so and prints an `export PATH=...` line for you to add
yourself. Then check the install:

```sh
decoy --version
decoy info
```

`decoy info` prints `native: present, healthy` when the native companion works. Use
`decoy doctor` for runtime diagnostics.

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

## Install size

Not yet measured. Figures will be published with the release.

## System prerequisites

The installer is a POSIX `sh` script. It does not need Python, but it needs these tools on
the host and stops with `required tool not found` when `openssl`, `tar` or `mktemp` is missing. A missing `curl` stops the quick command before it fetches the script:

- `openssl` 3.0 or newer, to check the signatures. The installer runs `openssl pkeyutl -verify -rawin` with Ed25519, which OpenSSL 1.1.1 cannot do. Check yours with `openssl version`;
- `tar` and `mktemp`;
- `sha256sum` or `shasum`, to check the checksum;
- `curl`, to run the quick install and uninstall commands in this guide. The installer itself falls back to `wget` for its own downloads. The offline install below needs neither one.

You also need free disk space for the download and the extracted runtime (see [Install size](#install-size)) and write access to `~/.decoy` and
`~/.local/bin`, or to the directories you name with `DECOY_HOME` and `DECOY_BIN_DIR`.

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
hard refusal, never a warning-and-continue.** The installer checks signatures with one of
two system tools and refuses rather than skip verification:

- **OpenSSL 3** (`openssl pkeyutl`, checks the `.sig` file). On Linux this is the
  prerequisite: OpenSSL 1.1.1 (RHEL 8, Debian 10) cannot check these signatures.
  RHEL 8: `dnf install openssl3` from EPEL.
- **`ssh-keygen`** from OpenSSH 8.1 or newer (checks the `.sshsig` file, same release key).
  Stock macOS ships it, so a Mac needs no package manager. Linux hosts with OpenSSH 8.1+
  may install this way too, but only OpenSSL 3 is promised.

Before downloading anything the installer tests each candidate tool on a built-in known
answer (a good signature must pass and a changed message must fail) and prints the choice,
for example `verifier: sshsig /usr/bin/ssh-keygen (known answer passed)`. If no tool passes
it exits **69** with "cannot verify Ed25519 signatures", lists what it tried and prints the
fix. Exit 69 never means the release was tampered with; a bad signature is still exit 1
with "signature INVALID".

The signed version document is also checked for shape and status, in both the shell
installer and `decoy upgrade`: a correctly signed document of any schema other than
`cli-version-document/v1` is refused, and a version the document lists as **yanked** is
refused whether it is the latest or an explicit `--version` pin. The extracted bundle must
declare the requested version and this host's target; a mismatch is refused before the
new runtime is made current.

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
`--version`/`--help` refuses loudly with exit code 3. Repair it with `decoy upgrade --version "<installed-version>" --force`; read the version from `decoy --version`. Without `--version`, `decoy upgrade` picks the latest release. A guard message or the installer may name a bare `upgrade --force`; add `--version` to repair the same version. If the PATH launcher is missing, use the runtime path that the installer prints: run that executable with `--version`, then run the same executable with `upgrade --version "<installed-version>" --force`.
This guard covers a managed runtime only. It does not apply to a pip or dev install. A default
`decoy run` on such an install still refuses when the companion is absent; see
[Install from source](#install-from-source).

## Upgrading

The one-line installer is **first-install-only**: it lays down a fresh runtime and refuses
to replace an existing one (re-running it on an installed host prints a notice and points
you here). Every upgrade and same-version repair goes through `decoy upgrade`:

```sh
decoy upgrade          # upgrade to the latest release if one is available
decoy upgrade --check  # report only; change nothing
decoy upgrade --version "0.2.0"   # install a specific version (pin or downgrade)
decoy upgrade --version "<installed-version>" --force  # reinstall/repair that version from verified bits
```

`decoy upgrade` re-runs the same verified install against the hosted version endpoint,
stages the new runtime in a fresh version directory beside the current one, and swaps the
`current` pointer atomically. It never replaces a version directory in place -- a
same-version repair stages a distinct directory and flips to it, then reclaims the old one
-- so an interrupted upgrade always leaves a working runtime. The previous version stays on disk, so a rollback is:

```sh
decoy upgrade --version "<previous-version>"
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
allowed. `decoy upgrade --check` reports only the current version, the latest version and whether a newer one exists; it does not report the yank state of a retained version. Add `--force` to re-download
and re-verify instead.

**Guarantee.** Install, upgrade and rollback are interruption-safe on supported POSIX
systems: a fresh directory is staged and `current` is flipped with one atomic rename, so
a killed process leaves either the old or the new runtime live. Power-loss durability
(fsync ordering of the flip) is **not** claimed.

### Masked values across engine versions

Engine 0.28.24 changes keyed masked output once; `hash` values stay the same. It also changes
masked dates and the handling of values that are not ZIP codes. The mask secret and the pipeline
stay as they are.

- **Joins on a hashed key keep working.** `hash` gives the same values as before.
- **A column whose output changes no longer matches files that an earlier build masked.** To join
  old and new rows on it, mask the source again with the new build, parent and child tables
  together.
- **Vault files stay valid.** `decoy unmask --vault` and `decoy detokenize` read a vault that an
  earlier build wrote. From the build that records the pipeline file in the run folder, `unmask`
  needs `--same-run` for the output of an earlier build when a column is not a full-length `hash`.
- **Unmask an `fpe` column with the build that masked it.** Do this before you upgrade, or roll back
  to that build with `decoy upgrade --version "<previous-version>"`.

Engine 0.28.25 changes a few masked values and no key:

- A `faker` or composite value that equals its source except for letter case or spacing is drawn
  again.
- An IBAN in free text is masked at the full length of its country.

Mask the source again with this build if you join those columns with older output.

Engine 0.28.26 changes these masked values and no key:

- A column group (`coherent_with`) that has an option on a later column, which now counts.
- A `monotone_walk` whose group value is a float such as `101.0`, an integer read as a float, or
  empty.
- A `group_key` over a float `group_by` that holds whole values. Mask the tables that share such a
  key again together.
- A CSV column with a declared type that holds a word such as `NA`, which is text now.

Mask the source again with this build if you join those columns with older output.

### What upgrade and rollback change on disk

These are the managed writes that stay on disk after the command.

| Operation | Written |
|---|---|
| `decoy upgrade` to a new version | A new folder under `versions/` and the `current` pointer. `trust_state.json` is written when the version document is accepted, even if its serial and key are unchanged. The launcher is written when it is missing, is a symlink, is not executable or has different content |
| `decoy upgrade --version <retained>` (rollback) | The `current` pointer. The launcher is written under the same conditions |
| `install.sh --replace` | A new folder under `versions/` and the `current` pointer. `trust_state.json` is written when a version document is read, which an offline install does not do. The launcher is written under the same conditions |

The launcher is the `decoy` file in `DECOY_BIN_DIR`, normally `~/.local/bin`. It is the one
file written outside the Decoy home. Temporary files and the install lock are not listed.

None of these operations writes to a project folder, to `settings.json` or to any config
or output file of yours. No migration runs, forward or back. A file that a newer Decoy wrote
may be refused by an older one after a rollback, so keep a copy of your project files when
you roll back across versions.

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
one line to stderr if a newer version exists. The check is one plain `GET` request for
`https://trydecoy.com/cli/version.json`. It sends no data or identifiers: no query string, no body
and no cookies. The host `trydecoy.com` sees the request address, as any web host does. Bundles
download from GitHub, not from that host. The notice is advisory and non-blocking, and fails silent on any network error. Suppress it with any of:

- `decoy --no-update-check ...`
- `DECOY_NO_UPDATE_CHECK=1`
- a non-interactive / piped / CI session (suppressed automatically).

## Check the installer before you run it

The quick install above pipes the script from `trydecoy.com` straight into a shell. That path
trusts the site: nothing can check a script before a shell runs it. This section is the checked
path. It verifies `install.sh` against the release key that Decoy keeps in its GitHub repository,
a second origin that the site does not control.

To get the commands and the key from that second origin, start at the GitHub repository
`decoy-data/decoy` and read this page (`docs/install.md`) there. Do not copy the commands or the
key address from the website: a changed site could hand you its own instructions and its own key.

1. Download the installer and its signature from the site:

```sh
curl -LsSf https://trydecoy.com/cli/install.sh -o install.sh
curl -LsSf https://trydecoy.com/cli/install.sh.sshsig -o install.sh.sshsig
```

2. Download the signer file from GitHub. It holds the public release key in SSH form. Fetch the
   raw bytes, not the web page:

```sh
curl -LsSf https://raw.githubusercontent.com/decoy-data/decoy/main/src/decoy/distribution/release_key.allowed_signers -o release_key.allowed_signers
```

3. Check the installer with `ssh-keygen` (OpenSSH 8.1 or newer). Exit status 0 means the
   signature is good:

```sh
ssh-keygen -Y verify -f release_key.allowed_signers -I decoy-release@trydecoy.com -n decoy-release -s install.sh.sshsig < install.sh
```

4. Run the installer only when step 3 exited with status 0:

```sh
sh ./install.sh
```

If the check fails, do not run the installer. A failure can mean that the site and the key file
are out of step: a key change publishes the new key on GitHub first and the new installer a short
time later. Fetch fresh copies of all three files after a few minutes and check again. If the check
still fails, stop and report it. The signed installer is on the site from the first release on, so
the check cannot pass before then.

## Offline / air-gapped install

On a connected machine, collect five files from the release: the rendered installer
`install.sh` (it has the release key pinned), the bundle `decoy-<version>-<target>.tar.gz`
for your target, and the bundle's three sidecars, `decoy-<version>-<target>.tar.gz.sha256`,
`decoy-<version>-<target>.tar.gz.sig` and `decoy-<version>-<target>.tar.gz.sshsig`. The target
checks one signature: `.sig` when it has OpenSSL 3, `.sshsig` when it uses `ssh-keygen` (a stock
Mac). You do not know which one before you run it, so carry both. The installer refuses when the
signature file it selected is missing. The installer is at `https://trydecoy.com/cli/install.sh`.
The bundle and its sidecars are release assets of `https://github.com/decoy-data/decoy`
(the release download base the installer uses).

Also collect two files for the installer check: `install.sh.sshsig` from `https://trydecoy.com/cli/`
and `release_key.allowed_signers` from GitHub. Run the check in "Check the installer before you
run it" on the connected machine, and go on only when it exits with status 0. These two files
are for that check only. Do not copy them to the target. Copy the five files together into one
new, empty directory on the target. From that directory run the command below. Replace `<version>` and
`<target>` with the real values, for example `0.1.0` and `linux-x86_64`:

```sh
DECOY_LOCAL_BUNDLE="$PWD/decoy-<version>-<target>.tar.gz" sh ./install.sh --version "<version>"
```

The installer verifies the checksum and signature from the local sidecars exactly as it
would for a download. This command is for a host with no Decoy install: without `--replace`
it refuses to replace an existing runtime. Without `--version` it installs under the version that
the signed bundle declares. To upgrade a host that already has Decoy, use
[Offline / air-gapped upgrade](#offline--air-gapped-upgrade). The update check degrades
silently with no network.

## Offline / air-gapped upgrade

Use this to move a host that has Decoy and no network to a newer version, or to a bundle you
carried in.

If you installed Decoy with a custom location, set both locations in this shell first. Both must
match the install, and both must be absolute paths. Every later command in this section reads
them, including the rollback.

```sh
export DECOY_HOME=/absolute/path
export DECOY_BIN_DIR=/absolute/path
```

With nothing set, the commands work on the default install in `~/.decoy` and `~/.local/bin`.
You run the upgrade from a new directory, so a relative path would point somewhere else.

Collect the same five files as for the offline install, for the version you want:
the rendered installer `install.sh`, the bundle `decoy-<version>-<target>.tar.gz`, and its
three sidecars `.sha256`, `.sig` and `.sshsig`. Copy all five into one new, empty directory on the host.
Use the installer that was rendered for this release, because it has the release key pinned.
From that directory run the offline install command with `--replace`. Replace `<version>`
and `<target>` with the real values, for example `0.2.0` and `linux-x86_64`:

```sh
DECOY_LOCAL_BUNDLE="$PWD/decoy-<version>-<target>.tar.gz" sh ./install.sh --version "<version>" --replace
```

The new runtime lands beside the old ones and `current` moves to it. Nothing is deleted. The
previous version stays on disk.

What the command checks:

- The bundle signature, against the release key pinned in the installer. This is what
  authenticates the bundle.
- The checksum. The installer needs the `.sha256` file and refuses without it. It compares
  the first field of that file with the bundle digest. If that field is empty, the installer
  skips the comparison and the signature check still runs. The `.sha256` file is not signed.
- The bundle manifest, and the native self-check, as for any install.
- That the pinned key is not one your home has revoked.

What it does not check: there is no version document offline, so it does not check yank
status, the minimum supported version or the freshness of a document. The installer does check
that the version you ask for with `--version` is the version the signed bundle declares for
this host. It does not compare that version with the one you run, so a bundle that is older
than the installed one installs as a downgrade. The one exception is a bundle from before
`--replace` existed: its installer helper cannot replace an install, and the command refuses.

To go back, run `decoy upgrade --version "<previous-version>"` in the same shell. It reads
`DECOY_HOME` and `DECOY_BIN_DIR` too, so it rewrites the launcher you set, not another one. While
that version is retained, this needs no network (see Offline-rollback policy above).

## Uninstall

The quick install pipes the script to `sh` and leaves no installer on disk, so the command
below downloads it to a temporary file, runs its `uninstall` action and deletes the file. It
writes nothing into your current folder. If the download or the uninstall fails, the command exits with that failure's status and still deletes the temporary file. Before you run it, `export` the same `DECOY_HOME` and `DECOY_BIN_DIR` you installed with, if you
set any, as absolute paths. A plain shell assignment is not enough: the installer runs in a
child shell and falls back to `~/.decoy` and `~/.local/bin` without an `export`. A relative path
is read from the folder you run this in, so use the absolute path of the original install:

```sh
(tmp="$(mktemp -d)" && trap 'rm -rf "$tmp"' EXIT && curl -LsSf https://trydecoy.com/cli/install.sh -o "$tmp/install.sh" && sh "$tmp/install.sh" uninstall)
```

Do not run the uninstall while Decoy is running. It does not wait for a running job or an
upgrade.

The uninstall deletes only what Decoy made, entry by entry, and never the whole folder. The one
sign that a folder holds a Decoy install is a bundle folder under `versions/` whose
`manifest.json` is a regular file that names the bundle schema. Without one, the command says
`no Decoy runtime in <folder>`, deletes nothing and exits 0.

**What it deletes**, in this order:

1. The `decoy` launcher in `DECOY_BIN_DIR` (`~/.local/bin` by default), only when it is a link to
   exactly `<home>/current/decoy` or the script that the installer and `decoy upgrade` write for
   this home.
2. `~/.config/fish/conf.d/decoy.fish` and the home's `env` and `env.fish`, each only as a regular
   file that holds the exact text the installer wrote.
3. The regular files `trust_state.json`, `.install.lock`, `.settings.lock` and
   `cache/update-check.json`.
4. The staging folders `.incoming.<number>` and `.incoming.<version>.<number>` in `versions/`.
5. The `current` link, when it points at `versions/<name>`.
6. Each bundle folder: all its entries (this includes files you added to it), then its manifest,
   then the folder.

**What it keeps.** `settings.json` (your `decoy setup` choices) and every other file or folder,
including a folder with the name of one of the files above and anything in `versions/`, `cache/`
and `locks/` that is not listed. A launcher that does not match stays, and the command names it.
The home folder itself is removed only when nothing is left in it; otherwise the command lists
each entry that stays. The uninstall never edits your shell startup files. It prints each file
that still holds the PATH line the installer added, with the exact line to delete. If you ran
`decoy --install-completion`, it names the completion file (`~/.bash_completions/decoy.sh`,
`~/.zfunc/_decoy` or `~/.config/fish/completions/decoy.fish`) and, for bash and zsh, the startup
line that loads it. Fish loads its completion file by itself.

**When it refuses.** It deletes nothing and exits 1 when `DECOY_HOME` or `DECOY_BIN_DIR` is set
but empty (unset means the default), when either has a newline in its name, when `DECOY_BIN_DIR`
exists and is not a folder, when `DECOY_HOME` cannot be resolved to the same folder, or when a
Decoy install sits in a folder that is your home folder, the current folder or a folder that holds
either of them (a link to one of these counts). In the last case the message lists the steps to
take by hand, the same ones the uninstall would have taken, each as a command you can copy.

If the uninstall stops half way, run it again. It removes a bundle folder's manifest last, so a
second run finds the install again. If it stops after the last manifest, the empty bundle folder
that is left does not block a new install.

## Install checks before anything is laid down

The installer checks these first and stops with one message, with nothing written: `HOME` is
set, `sha256sum` or `shasum` is present, and the launcher folder (`DECOY_BIN_DIR`, or the nearest
folder above it that exists) can be written.

## Leftover scratch after an interrupted run

A run that you stop cleans up after itself. This holds for Ctrl-C, for SIGTERM (a container stop,
a CI cancel, `timeout`, `kill`) and for SIGHUP (a closed terminal or SSH session). A stop
interrupts the command, which then cleans up and ends; a library that swallows the interrupt can
let the command finish with its usual, complete output, and the exit code is 130, 143 or 129 in
both cases. With `decoy run --all`, the running pipeline is stopped the same way and no further
pipeline starts.

A stop that arrives once `decoy run` has begun to deliver lets the run finish: the summary, `--json`
and `--result` say what was delivered, and the exit code still says that the run was stopped.
So `exit_code` in the result and the exit code of the process can differ. A stop while `--notify`
is sending ends only the sending, and the `notify` entry says `notify_interrupted`.
Delivery begins at the first write that cannot be undone, the vault included. A stop before that
leaves no vault and no output. After a publication that fails, the vault is removed only when
nothing had been attempted, and it can stay in other cases, since files that the run masked may need
it. For a fixed folder, Decoy says when it keeps the vault. In a project folder, a failed run can
leave its vault, and the next run then says that the vault exists. Use another `--vault` path for
that run. Tables returned whole on a host without the `LATEST` swap are published one by one, so an
earlier one stays when a later one fails. If a delivery does not finish, send a second signal (Decoy
says on standard error that it is finishing) and then a third, which ends the process at once. `run
--all` passes each signal on to the pipeline it is running, gives it 60 seconds to end and then
takes a few seconds to collect what it wrote. It starts no further pipeline; its `--json` document
keeps what each started pipeline reported, has `status: cancelled` and lists the others under
`not_run`. A stop while a command writes its `--json` document waits until the document is whole,
and a second signal ends a command that nobody reads. While a run only sends its notifications or
writes its report, a second signal ends it.

A stop while Decoy is still loading ends it at once, with the exit code alone. `--json` is one object
from the moment the command line has been read, and `--result` is written once the run itself has
started. A stopped command other than `run` writes a short object with `--json`, with the code
`run_cancelled`.

A second signal does not cut the clean-up short. To end at once during the clean-up, press Ctrl-C
two more times. When the command is over, a second signal ends the process, so output that nothing
reads does not have to hold it. A signal that is ignored when Decoy starts, as under `nohup`, stays
ignored. A long step inside a native library finishes before Decoy can stop, so a container stop
with a short grace period can still kill the process.

A command that goes on after a swallowed interrupt takes no notice of another SIGTERM or SIGHUP
until it ends. To end it at once, press Ctrl-C two more times, or use `kill -9`. A stop that
arrives while the engine removes its own working files, inside a step that is still running, can
leave them behind: a scratch folder that `decoy doctor` counts, or, for `decoy subset`, a staging
folder beside the output.

A process that is killed (`kill -9`, a crash, the machine losing power or running out of memory)
cannot clean up. It can leave a private scratch folder in your temp folder. The folder may hold
source data, so treat it like the source files.

`decoy doctor` shows one `scratch` row. It counts the folders that Decoy can prove no running
process holds, the snapshot of `decoy run --duckdb-source` included. `decoy run` prints one
warning with the same count before it starts. Both only count. Neither removes anything, and a
run that is still working is never counted.

The temp folder decides the place: the first of `TMPDIR`, `TEMP` and `TMP` that is set, or the
system default. Only Decoy can tell a leftover folder from
one that it keeps, so do not delete folders by name. Decoy does the removal itself in a later
release. A temp folder that your system clears at boot clears these folders as well.

If the temp folder sits on a network file system without file locks, nothing can be proved dead,
so nothing is counted.

The count leaves these out. They can hold source data too:

- The spool file that a `decoy.api` call makes for in-memory data, in the temp folder
  (`.decoy-mask-...`).
- The engine job folders `decoy-scan-integrity-*` and `decoy-isolated-run-*`, in the temp folder.
- Anything on Windows.

A killed process can also leave these in your own folders:

- `.<file>.decoy-<hex>.tmp`, an unfinished output beside its target. For `decoy unmask` and
  `decoy detokenize` it holds recovered values.
- `_decoy_subset_stage_<hex>/`, beside the output folder of `decoy subset`. It holds rows that
  are not masked.
- `._decoy_delivery_slots_<hex>/` and `._decoy_publication_pending_<hex>/`, in `out/<pipeline>/`
  or the `--out-dir` folder. They hold unpublished masked output.
- `.decoy/scratch/sample-<id>/`, the files of `decoy run --sample`. A later command removes it
  after 24 hours.

Only your user can open them, apart from an unfinished file that was about to be published. Decoy
cannot prove them dead, so it neither counts nor removes them. You may delete them when no Decoy
process of your user is running.

A `decoy.api` call leaves signal handling to your program.

## Install from source

Use this path to read, test or change Decoy. It is not the supported way to run Decoy.
A source install does not carry the signed bundle: it has no bundled Python and no native
companion. A default `decoy run` then refuses before it reads any row, with the reason code
`native_required_absent`. Add `--no-native` to run on the Python path, which can be slower.
Or install a companion built from the pinned engine tag (see "Optional native companion"
below). Use the bundle above for real work.

You need `git` and Python 3.12. The engine
refuses Python 3.13 and newer, so do not use a newer `python3` from your `PATH`. Name the
interpreter when you create the virtual environment. Work in an empty parent directory:

```sh
mkdir decoy-src && cd decoy-src
python3.12 -m venv .venv
. ./.venv/bin/activate
git clone https://github.com/decoy-data/decoy.git
```

Check out the CLI release you want, then read the engine version it pins:

```sh
git -C ./decoy checkout "<cli-version-tag>"
grep 'decoy-engine==' ./decoy/pyproject.toml
```

Clone the engine beside the CLI and check out the tag for that version. The tag is `v`
followed by the version, for example `v0.28.3` for `decoy-engine==0.28.3`:

```sh
git clone https://github.com/decoy-data/decoy-engine.git
git -C ./decoy-engine checkout "v<engine-version>"
```

From the parent directory, install both checkouts in editable mode:

```sh
python -m pip install -e './decoy-engine' -e './decoy'
decoy --version
```

Run a pipeline from this install with the Python path:

```sh
decoy run pipeline.yaml --no-native
```

If the pipeline has a keyed strategy (`hash`, `fpe` or `date_shift`), the scaffold from
`decoy init` declares `global_settings.mask_secret_ref: env:DECOY_MASK_SECRET`. Set the variable
before the run:

```sh
export DECOY_MASK_SECRET=$(openssl rand -hex 32)
decoy run pipeline.yaml --no-native
```

If the pipeline already sets `global_settings.mask_secret_ref`, do not pass `--mask-secret`: the
run refuses a second reference.

## Optional native companion

To run without `--no-native`, build the companion from the same engine checkout. Install the
Rust toolchain that the file `decoy-engine/decoy-engine-native/rust-toolchain.toml` pins, then
run this from the parent directory with the virtual environment active:

```sh
python -m pip install ./decoy-engine/decoy-engine-native
decoy info
```

`decoy info` prints `native: present, healthy` when the build worked.

## Optional tracing extra

`decoy run --otel-endpoint` exports traces. The signed bundle already includes the `otel`
extra. A source install does not add it. From the same parent directory, with the same virtual
environment active, run:

```sh
python -m pip install -e './decoy[otel]'
```

## Where things live

```
~/.decoy/
  versions/<version>/   one extracted bundle (python/ with the wheels installed in it, decoy launcher, manifest)
  current -> versions/<version>   the live runtime (the atomic swap point)
  cache/                update-check cache
~/.local/bin/decoy      the launcher on PATH (POSIX)
```

`DECOY_HOME` and `DECOY_BIN_DIR` override the install root and launcher directory.

## Differential-privacy fits

`decoy fit --epsilon` refuses on every install today, the signed bundle included. A DP fit needs an
environment the engine certifies, and the pinned engine certifies no CLI package set for Python 3.12
yet. The engine checks the platform first, then the package set. Two refusals result (exit code 3,
no data row read):

- `dp_platform_uncertified`: the host is not Linux x86-64 with glibc and CPython. The `linux-aarch64`
  and `macos-arm64` bundles always stop here.
- `dp_stack_uncertified`: the platform is certified but the installed package set is not. The
  `linux-x86_64` bundle stops here.

[Page 4 of the shape and privacy guide](guides/shape-and-privacy/04-differential-privacy.md) gives
the rules for DP fits. Fits without `--epsilon` do not need a certified environment.
