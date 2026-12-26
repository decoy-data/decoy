# Release key rotation runbook

Status: current

This runbook moves the Decoy update channel to a new main release key. It is for the owner. It
covers the normal rotation, what to do when a step stops half way, lost or leaked keys, and the
recovery release. Read the whole page before step 1.

## How the channel trusts keys

The CLI pins two keys in the installed package: the main release key
(`src/decoy/distribution/release_key.pub.pem`) and an offline backup key
(`src/decoy/distribution/release_backup_key.pub.pem`). The main key signs every version
document and bundle. The backup key signs only a rotation statement
(`src/decoy/distribution/key_rotation.json`, tag `cli-key-rotation/v1`). The statement names the
new main key, counts an epoch and revokes the old keys. An install that sees the statement in a
version document records the new key in its `trust_state.json` and refuses the old key from then
on. The format rules are in [version-endpoint-contract.md](version-endpoint-contract.md).

The main key has a second committed form, `src/decoy/distribution/release_key.allowed_signers`. It
is the file a user feeds to `ssh-keygen -Y verify` to check `install.sh` against a key that does
not come from the site. Never edit it by hand. `write-allowed-signers` writes it from the main PEM
file beside it, and takes no key argument. `check-keys` and a CI test refuse a pair that does not
match. A key change goes in two publishes: merge the CLI commit that holds the new pair first, then
publish the signed site installer and its sidecars in the same window, after the ceremony checks.
A user who checks in between sees a failure. The install guide tells that user to fetch fresh
copies later and check again.

Names used below:

- K1 is the current main key. K2 is the new one. K3 is a new main key in a recovery release.
- B is the backup key. B2 is its replacement.
- E is the committed epoch. It is 1 when no statement is committed.
- The release workstation is online and can push and run `gh`.
- The offline machine holds the encrypted backup key file `B.enc` and is never on a network.
- The transfer stick carries public files only.
- The ceremony directory is `~/decoy-ceremony/`, mode 700, on each machine. Every private key
  file and every generated file goes there by absolute path. Never write one into a checkout.
  The root `.gitignore` also lists `*.key` and `*.enc` as a second guard.

## What is built today

The signer commands in this runbook exist and are tested: `keygen`, `backup-check`, `rotation`,
`inject-keys`, `write-allowed-signers` and `check-keys` in `packaging_tools/sign_release.py`. The install side
(`decoy upgrade`, `install.sh --replace`) is built.

The release workflow is `.github/workflows/release.yml`. Its jobs `sign`, `sign-doc` and `publish`
wait for a `native-release` approval. It has no schedule: a person starts every re-sign.
[The release runbook](../release/runbook.md) says how to start each run and what to do when one
fails.

## First provisioning

The first keys are committed. The SHA-256 of the main key in DER form is
`26c86dcc52f508e49bc98abed32e1887ecc439b28d2c5ec85b47bc3ea06f3058`, the same key that the engine
repository keeps in `.github/release-keys/decoy-release-key.pub.pem`. To check the committed copy:

```
openssl pkey -pubin -in src/decoy/distribution/release_key.pub.pem -outform DER | openssl dgst -sha256
```

Before that, `release_key.pub.pem`, `release_backup_key.pub.pem` and `release_key.allowed_signers`
held placeholders. This is how the first keys are committed. Put the main
public key in `release_key.pub.pem` and the backup public key in `release_backup_key.pub.pem`.
Then generate the signer file:

```
python -m packaging_tools.sign_release write-allowed-signers
```

Stage exactly the main PEM, the backup PEM and the signer file by name, in one commit. Never use
`git add -A`. The release check refuses a commit that changes one of the pair without the other.

## Ceremony

Run every signer command from the root of the CLI checkout. The checkout must be an editable
install in the active environment, because the signer reads and writes the pins and the
statement of the installed `decoy` package. Before the first signer command on each machine,
check the install:

```
pip install -e .
python -c "import decoy.distribution as d; print(d.__file__)"
```

The printed path must be inside the checkout.

Fill the rotation log (the last section) as each step passes.

### Prepare

No key changes yet. You can stop at any step.

1. Freeze publishing until step 13. In the CLI repository, approve no `native-release`
   deployment of the `sign-doc` or `publish` job. That covers the `publish`, `resign` and
   `rollback` dispatches. Merge no decoy-web version pull request.
   Signing is not frozen: the `sign` job of a CLI `v*` tag run and the engine `sign-publish`
   job of a `native-v*` tag run are approved in step 11. On the approval page, check the ref of
   the run. During the freeze, approve a tag ref and never `main`.

   Check that the live version document expires at least 7 days from now. If it does not,
   publish a fresh one under K1 first, if K1 can still sign.

   Then clear the `release` concurrency group. The tag run of step 11 c shares it with every
   dispatch.

   a. Start no `publish`, `resign` or `rollback` dispatch until step 13.
   b. Let each open `release.yml` run finish, or cancel it with `gh run cancel <id>`. Do not
      leave a run waiting for an approval.
   c. Check that the group is empty. The check filters by status, so an open run of any age is
      counted:

```
for s in queued waiting pending requested in_progress; do gh run list --repo <CLI repo> --workflow release.yml --status $s --limit 1000 --json databaseId --jq length; done
```

   The command must print `0` five times. Write the date and "frozen" in the log.
2. On the release workstation, make K2 in the ceremony directory:

```
python -m packaging_tools.sign_release keygen --out ~/decoy-ceremony/K2.key --pub ~/decoy-ceremony/K2.pub
```

   `K2.key` is not encrypted. It exists from this step to step 14, at most the 7 days of step 1.
3. Copy `~/decoy-ceremony/K2.pub` and a `git bundle` of CLI `main` to the transfer stick. Copy
   no private file.

### Offline

Public files go in and public files come out.

4. On the offline machine, copy `K2.pub` into `~/decoy-ceremony/`. Bring the checkout to that
   commit and run the editable install check from the top of this section. Then check the
   backup key file:

```
python -m packaging_tools.sign_release backup-check --backup-key-file ~/decoy-ceremony/B.enc
```

   The command asks for the passphrase and prints the fingerprint of B. It must equal the
   backup fingerprint in the log.
5. Sign the statement:

```
python -m packaging_tools.sign_release rotation --backup-key-file ~/decoy-ceremony/B.enc --new-main-pub ~/decoy-ceremony/K2.pub --epoch 2 --revoke-pub src/decoy/distribution/release_key.pub.pem
```

   The example writes epoch 2. Use E plus 1. The command needs only the public half of K1, so
   it also works when the private half of K1 is lost. It refuses to write a statement that the
   release check would refuse.
6. Copy `src/decoy/distribution/key_rotation.json` to the transfer stick. `B.enc` stays on the
   offline machine.

### Commit and stores

After step 8 the ceremony only goes forward.

7. On the release workstation, in the editable checkout, make one CLI commit on a branch with
   exactly three paths: `key_rotation.json`, the new `release_key.pub.pem` (the K2 public
   key) and the generated `release_key.allowed_signers`. Place the K2 public key, then generate
   the signer file. Add the three paths with `git add` by name. Never use `git add -A`.
   `git status --short` must then show no other file. Build an installer and check it:

```
cp ~/decoy-ceremony/K2.pub src/decoy/distribution/release_key.pub.pem
python -m packaging_tools.sign_release write-allowed-signers
python -m packaging_tools.sign_release inject-keys --key ~/decoy-ceremony/K2.key --in packaging_tools/install/install.sh --out ~/decoy-ceremony/install.sh
python -m packaging_tools.sign_release check-keys ~/decoy-ceremony/install.sh
```

   `check-keys` must print `release keys ok`. Open the pull request. In the engine repository,
   open a pull request that puts K2 in `.github/release-keys/decoy-release-key.pub.pem` and
   raises the companion version in `decoy-engine-native/pyproject.toml` and `Cargo.toml`. Step
   11 a tags it. Merge neither pull request yet.
8. Set the CLI store. A GitHub secret cannot be read back, so after this the private half of K1
   may be gone.

```
gh secret set DECOY_RELEASE_KEY_PEM --env native-release --repo <CLI repo> < ~/decoy-ceremony/K2.key
```

   Write "CLI store K2" in the log.
9. Set the engine store with the same command for the engine repository. Write "engine store
   K2" in the log.
10. Merge both pull requests. From here until step 11 b, the channel watch and the alarm are red,
    because `main` pins K2 and the live document is signed by K1. That is expected.

### Verify under K2

Publishing is still frozen. When a check fails, fix its input and repeat steps 11 and 12 from
the failed part, with the next companion version or the next CLI patch tag. A tag is never
reused. If step 12 cannot pass on the same day, delete `~/decoy-ceremony/K2.key`. Both stores
already hold the key, and the other checks need only `K2.pub`.

11. Sign the candidate set, companion first. These are CLI-REL steps R1 and R2.
    a. Engine: push the tag `native-v<companion version>` at the step 10 merge commit and
       approve its `sign-publish` deployment. That job must pass `assert-key-matches` and
       `verify-signatures` under the committed K2 pin before it creates the release.
    b. CLI: merge a pull request that sets the version of the next tag and changes
       `packaging_tools/release_inputs.toml`. Set `native_tag` and `native_version` to that
       companion.
       Set `min_supported` to the version of the next tag. Add `rotation_prior_sha256`, the
       SHA-256 of the live K1 document:
       `curl -LsSf https://trydecoy.com/cli/version.json | sha256sum`.
       The tag build reads these values from the tagged commit, so a later change has no effect.
       The live document must not change again before step 13.
    c. CLI: run the step 1 c check again (five times `0`). Then push the next `v*` tag at the
       11 b merge commit and approve the `sign` deployment of that tag run. Never do c before
       b: a companion pinned before 11 b is signed by K1, so `fetch-inputs` refuses it under
       the committed K2 pin. Without the digest of 11 b, `sign-inputs` refuses the live document.
12. All six checks must pass:
    a. Both signers hold K2: the `sign` job of the 11 c run passed (`sign-set` refuses a key that
       is not the committed pin), and the engine `sign-publish` job of 11 a passed
       `assert-key-matches`.
    b. `check-keys` on the candidate `install.sh` prints `release keys ok`. The installer, the
       package pins, the statement and the backup pin agree.
    c. The verified-install smoke of the candidate passes with `--pubkey K2.pub`
       (`python -m packaging_tools.smoke_install`). It checks the installer key, the bundle
       signature and the inner manifest.
    d. The candidate `version.json` verifies under K2. Its `key_rotation` value is base64 text.
       Decode it, and the decoded bytes must equal the bytes of
       `src/decoy/distribution/key_rotation.json` exactly.
    e. The companion `SHA256SUMS.sig` verifies under the committed K2 pin, and it is the
       companion the CLI pins.
    f. The `min_supported` value of the candidate `version.json` is the 11 b value. A published
       release cannot change, so every older release keeps its K1 signatures. After step 13 an
       older release cannot be installed and is never a `rollback` target.

### Publish

13. Lift the freeze. Dispatch `publish` with the version and run id of the 11 c run, and with the
    `sha256sums_sha256` value of the candidate that passed step 12. Approve its `sign-doc` and
    `publish` deployments. Merge the decoy-web pull request after the published smoke. On a
    scratch install that pins K1, `decoy upgrade --check` must exit 0 and report the new version.
14. Delete `~/decoy-ceremony/K2.key` from the workstation, if step 12 did not already. Fill the
    log: epoch, fingerprints of K1, K2 and B, and the date.

## Stop and resume

Read the state from the log and from what the signers refuse, not from memory. Setting a store
twice is harmless. When the log is unclear, run steps 8 and 9 again from
`~/decoy-ceremony/K2.key`.

| Stopped | State | What still works | Resume |
|---|---|---|---|
| Before step 8 | No store changed | Everything, under K1 | Continue. Or give up: close the pull requests, delete `K2.key` and lift the freeze. A statement that was never published uses no epoch number |
| After 8, before 9 | CLI store K2, engine store K1, `main` pins K1 | Installs. Nothing publishes: the CLI signer refuses a key that is not the committed pin | Run step 9 |
| After 9, before 10 | Both stores K2, `main` pins K1 | Installs. Both signers refuse | Run step 10 |
| After 10, a step 12 check fails | Stores and pins K2. No CLI release is published. A K2 companion release may exist that no install reads | Installs, until the live K1 document expires (step 1 keeps 7 days) | Delete `~/decoy-ceremony/K2.key` if the fix takes more than the day. Fix the input and repeat 11 and 12 from the failed part with the next tag. Do not publish a partial set |
| `K2.key` lost before step 10 | A store may hold a key nobody else has | Installs | Start again at step 2 with a new key and the same epoch, then steps 3 to 9 |
| `rotation` run twice on the offline checkout | The working tree statement names K2, the pin is still K1 | Nothing is written: `rotation: the committed statement does not name the committed main key` | `git restore src/decoy/distribution/key_rotation.json` (delete the file on a first rotation), then step 5 |

## Lost or leaked keys

| Case | What happened | Effect | Action |
|---|---|---|---|
| 1 | Main private key lost, not leaked. B at hand | Publishing is blocked. Installs are safe | The normal ceremony. It needs only the public half of the old key |
| 2 | Main private key leaked. B at hand | The leaked key can sign for an install until that install sees the statement | The normal ceremony, now |
| 3 | B lost. Main key fine | Nothing breaks. No rotation is possible | Make B2 offline with `keygen --encrypt` and keep two copies. With no committed statement, commit B2 as the backup pin in the next release. With a committed statement, change nothing and keep B2 ready |
| 4 | B lost or leaked, and the main key must change. Or B leaked | An old install cannot follow: its runtime pins the lost B | The recovery release below |

## Recovery release

Use this for case 4. The recovery release always carries a statement signed by the new backup
key, one epoch above the highest epoch ever published. Because of that, `install.sh --replace`
recovers a home at any stored epoch.

On each machine, before the first signer command, install the checkout editable and check the
path. The printed path must be inside the checkout:

```
pip install -e .
python -c "import decoy.distribution as d; print(d.__file__)"
```

1. Freeze publishing (Ceremony step 1).
2. On the offline machine, make the new backup key. Copy it twice, as for any backup key:

```
python -m packaging_tools.sign_release keygen --encrypt --out ~/decoy-ceremony/B2.enc --pub ~/decoy-ceremony/B2.pub
```

   On the release workstation, make the new main key K3 (Ceremony step 2, with `K3.key` and
   `K3.pub`). Carry `K3.pub` and the `main` bundle to the offline machine and put `K3.pub` in
   `~/decoy-ceremony/`.
3. In the offline checkout, save the old backup pin, then replace the pin file with B2:

```
git show HEAD:src/decoy/distribution/release_backup_key.pub.pem > ~/decoy-ceremony/B.pub
cp ~/decoy-ceremony/B2.pub src/decoy/distribution/release_backup_key.pub.pem
```

4. Sign with the new backup key:

```
python -m packaging_tools.sign_release rotation --backup-key-file ~/decoy-ceremony/B2.enc --new-main-pub ~/decoy-ceremony/K3.pub --epoch 3 --revoke-pub src/decoy/distribution/release_key.pub.pem --previous-backup-pub ~/decoy-ceremony/B.pub
```

   The example writes epoch 3. Use E plus 1. Leave out `--previous-backup-pub` when no
   statement is committed. The statement revokes every earlier main key.
5. Commit the backup pin, the main pin, the generated signer file and the statement in one
   commit. Add the four paths by name, as in Ceremony step 7, and run `write-allowed-signers`
   after the main pin is in place. Then follow Ceremony steps 7 to 12 with K3 in place of K2.
6. Before you publish, run the recovery by hand on a scratch home at the newest earlier epoch.
   The candidate installer with `--replace` must end at the new epoch with settings unchanged.
7. Publish. Say on the download page and in the release notes that every existing install must
   run the latest installer with `--replace`. It keeps settings. `decoy upgrade` on an old
   install refuses with `upgrade_rotation_invalid` and prints the same installer hint.
8. Lift the freeze and clean up, as in Ceremony step 14. Delete
   `~/decoy-ceremony/K3.key` from the workstation, if the verify steps did not already. Fill the
   rotation log.

Why the statement is required even with a fresh installer: a home at epoch 2 stores K2. A
document with no statement is checked against that stored K2, so a plain K3 document is refused
in that home. A statement at epoch 3 signed by B2 is accepted, because the replacement runtime
pins B2 and the epoch is above the stored one.

## Rotation log

Fill one row per rotation as each step passes.

| Date | Epoch | Last step done | K1 fingerprint | K2 fingerprint | B fingerprint |
|---|---|---|---|---|---|
| | | | | | |
