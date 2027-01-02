# Release runbook

Status: current

This page says how to release the Decoy CLI, renew the update document, go back to an older
release, and clean up after a run that stopped half way. It is for one person who does not write
code. Do the steps in order. Each step says what to do, what you must see, and what to do if you
see something else.

**The one rule: if you see something that is not on this page, stop.** A stopped release harms
nobody. Users see a new release only after you merge the website pull request.

## Words on this page

- **Tag run**: the run that starts when a `v*` tag is pushed. It builds and signs. It publishes
  nothing.
- **Dispatch**: a run that you start with a button. It has three modes: `publish`, `resign` and
  `rollback`.
- **Update document**: the small signed file `version.json` on `trydecoy.com`. Every install reads
  it to find the newest release. It expires after 30 days, so someone must renew it.
- **Serial**: a number in the update document. Each new document has a higher one.
- **Website pull request**: the change to `decoy-data/decoy-web` that puts a new update document
  on the site.
- **Approve**: the run stops and waits for you. Open the run, click **Review deployments**, select
  `native-release`, then click **Approve and deploy**.
- **Code**: a failed step prints one line, for example `release_pipeline: publish_release_conflict`.
  The section "What a code means" lists them.

Run every command from the top folder of an up-to-date checkout of `main`. Prepare it once with
`bash scripts/dev/bootstrap.sh`, then run `source .venv/bin/activate`.

Start one `release` run at a time. GitHub keeps only one waiting run and cancels an older one that
waits.

## First setup (R0, one time)

1. In `decoy-data/decoy`, open **Settings > Environments** and create `native-release`.
   - Turn on **Required reviewers** and add yourself.
   - Turn off **Allow administrators to bypass configured protection rules**.
   - Under **Deployment branches and tags**, select **Selected branches and tags**. Add the branch
     `main` and the tag `v*`. Add nothing else.
2. In that Environment, add the secret `DECOY_RELEASE_KEY_PEM`.
   [The key rotation runbook](../distribution/key-rotation.md) says how to make the key.
   This is the same key that signs the engine's `native-v*` releases, so both repositories hold it
   in their own `native-release` Environment. Do not add it as a repository secret or an
   organization secret.
3. Open **Settings > Rules > Rulesets** and create a **tag** ruleset.
   - Target `refs/tags/v*`. Set it to **Active**.
   - Turn on **Restrict creations**, **Restrict updates** and **Restrict deletions**.
   - Under **Bypass list**, add one user: the person who pushes release tags. Select **Always**.
4. Open **Settings > General** and turn on immutable releases.
5. Create a GitHub App in the `decoy-data` organization.
   - Give it two repository permissions: **Contents: Read and write** and **Pull requests: Read and
     write**. Turn off the webhook.
   - Install it on `decoy-web` only.
   - In the `native-release` Environment of `decoy-data/decoy`, add the App's private key as the
     secret `DECOY_WEB_APP_KEY`. Add its Client ID as the **variable** `DECOY_WEB_APP_CLIENT_ID`.
6. Commit the release public key in both repositories.
   [First provisioning](../distribution/key-rotation.md#first-provisioning) has the steps.
7. In `decoy-data/decoy-engine`, push the tag `native-v0.2.0` and approve its run. You must see a
   release with that name. The CLI build downloads its companion files from there.
8. Install the alarm (the section "The alarm") and send one test alarm.
9. Find your user number, then check the settings:

```
gh api users/YOUR_LOGIN --jq .id
GH_TOKEN=$(gh auth token) python scripts/release/release_pipeline.py check-settings --bypass-user-id YOUR_NUMBER
```

You must see no output from the second command. If you see `unsafe setting: NAME`, correct that
setting and run the command again:

| Name | What to correct |
|---|---|
| `environment_reviewer` | step 1, required reviewers |
| `environment_admin_bypass` | step 1, administrator bypass |
| `environment_refs` | step 1, the branch and tag list |
| `environment_key` | step 2, the key is not in the Environment |
| `repository_secret`, `organization_secret` | step 2, the key is also in a second place. Delete it there |
| `tag_ruleset` | step 3, or the user number is wrong |
| `immutable_releases` | step 4 |

If every name is listed, your `gh` login cannot read the settings. Log in as an administrator.

## Rehearsal (R1)

Do this once before the first release. It publishes nothing.

1. Merge a change that gives `main` the test version. It changes five lines:

   | File | Line |
   |---|---|
   | `pyproject.toml` | `version = "0.1.0rc1"` |
   | `src/decoy/_version.py` | `__version__ = "0.1.0rc1"` |
   | `packaging_tools/release_inputs.toml` | `min_supported = "0.1.0rc1"` |
   | `integrations/github-actions/decoy-ci.yml` | `DECOY_EXPECTED_VERSION: "0.1.0rc1"` |
   | `integrations/gitlab/decoy-ci.yml` | `DECOY_EXPECTED_VERSION: "0.1.0rc1"` |

   Without the third line `sign` stops with `candidate_document_invalid`, because a test version is
   lower than its release. Without the last two lines a test fails and the change cannot merge.

   Then do steps 1 to 4 of "Release a version" at the commit of that merge. Write `v0.1.0rc1` in the
   place of `v0.1.0` in each command. In step 4, get the digest and stop there: do not run the
   release gates. The engine certifies no test version, so the private fit in that bundle refuses.
2. Open **Actions > release > Run workflow**. Branch: `main`. Mode: `publish`. Version: `0.1.0rc1`.
   In `run_id`, write the number that follows `/actions/runs/` in the web address of the tag run, not
   the short number after `#` on its page. In `sums_sha256`, write the digest of step 1. You must see
   `verify-set` pass. Then you must see `prepare` stop with `publish_prerelease_refused`. A test
   version is never published, and this run does not ask for an approval.
3. After that, click **Re-run all jobs** on the tag run once, and look at the uploads of the `build`
   jobs. You must see that the uploads work and that `sign` asks for an approval. Reject it. The files
   of the first attempt are then gone from the page of the run, `release-set` too.

   Never do this on the tag run of a real release.

   Then merge a change that sets the five lines of step 1 back to `0.1.0`. It must be on `main`
   before you push `v0.1.0`.
4. Try the GitHub release commands in a new private scratch repository. The script makes a repository
   with a name that nobody uses, one tag and one throwaway file, and it stops at the first command
   that fails. Your `gh` login must be allowed to create repositories. Save the text as
   `rehearsal.sh`, then run `bash rehearsal.sh`.

```bash
set -eu
repo=decoy-data/release-adapter-scratch-$(date +%Y%m%d%H%M%S)
cd "$(mktemp -d)"
gh repo create "$repo" --private --add-readme
gh repo clone "$repo" scratch
git -C scratch tag v0.0.1
git -C scratch push origin v0.0.1
echo test > throwaway.txt
mkdir download
gh release create v0.0.1 --repo "$repo" --verify-tag --draft --title v0.0.1 --notes ""
gh release upload v0.0.1 throwaway.txt --repo "$repo"
gh release view v0.0.1 --repo "$repo" --json isDraft,assets
gh release download v0.0.1 --repo "$repo" --pattern throwaway.txt --dir download
cmp throwaway.txt download/throwaway.txt
echo "same file"
gh release edit v0.0.1 --repo "$repo" --tag v0.0.1 --verify-tag --draft=false
gh release view v0.0.1 --repo "$repo" --json isDraft
gh repo archive "$repo" --yes
```

   The first `view` must show `"isDraft":true` and a `digest` for the file. You must then see
   `same file`, and at the end `"isDraft":false`. If a command says `release not found`, stop: the
   release tool depends on finding a draft by its tag.
5. Try the website access of the App. The commands need a private key file of the App, and GitHub
   gives a key only once. If you deleted the file, make a second key: open the settings page of the
   App, then **Credentials > Key pairs > New key**. On an older page the button is **Generate a
   private key**. An App can have more than one key, so the one in the `native-release` Environment
   stays valid. Run the commands on your own machine in a new terminal window. They push
   one test branch and open one test pull request from a folder that is not a repository, as the
   release does.

```
CLIENT_ID=the-client-id KEY_FILE=/full/path/of/the-private-key-file
b64() { openssl base64 -A | tr '+/' '-_' | tr -d '='; }
field() { python3 -c 'import json,sys; print(json.load(sys.stdin)[sys.argv[1]])' "$1"; }
now=$(date +%s)
claims=$(printf '{"alg":"RS256","typ":"JWT"}' | b64).$(printf '{"iat":%s,"exp":%s,"iss":"%s"}' $((now - 60)) $((now + 540)) "$CLIENT_ID" | b64)
jwt=$claims.$(printf %s "$claims" | openssl dgst -sha256 -sign "$KEY_FILE" | b64)
api=https://api.github.com
as_app() { printf 'Authorization: Bearer %s' "$jwt" | curl -sf -H @- "$@"; }
id=$(as_app $api/repos/decoy-data/decoy-web/installation | field id)
token=$(as_app -X POST $api/app/installations/$id/access_tokens | field token)
export GIT_CONFIG_COUNT=1 GIT_CONFIG_KEY_0=http.https://github.com/.extraheader
export GIT_CONFIG_VALUE_0="AUTHORIZATION: basic $(printf 'x-access-token:%s' "$token" | openssl base64 -A)"
cd "$(mktemp -d)" && git clone -q https://github.com/decoy-data/decoy-web web
git -C web commit -q --allow-empty -m "test: release rehearsal"
git -C web push https://github.com/decoy-data/decoy-web.git HEAD:refs/heads/release/cli-publish-1-1
mkdir empty && cd empty
GH_TOKEN=$token gh pr create --repo decoy-data/decoy-web --base main --head release/cli-publish-1-1 --title "test: release rehearsal" --body "Close this."
```

   You must see the web address of a pull request. Close it and delete its branch. If the push
   fails, check the App's permissions and that it is installed on `decoy-web`. Then close the
   terminal window, because it holds an access token for one hour, and delete the key file. If you
   made a second key for this test, delete that key on the settings page of the App. Do not delete
   the key that the Environment uses.

   This test does not prove the key in the Environment. The first real publish does.

| Rehearsal step | Date | Result |
|---|---|---|
| 2, publish of a test version is refused | 2026-12-26 | `verify-set` passed, `prepare` stopped with `publish_prerelease_refused` |
| 3, second attempt of a tag run | 2026-12-26 | the uploads worked, `sign` asked for an approval, and the signed files of the first attempt were gone |
| 4, draft release commands | 2026-12-26 | `same file`, then `"isDraft":false` |
| 5, website push and pull request with the App | not done | |
| Test alarm arrived (the section "The alarm") | 2026-12-26 | the message arrived in Slack |

## Library versions

The engine must be tested with the library versions that the command line ships. At every engine pin
move and every change of a runtime lock in `packaging_tools/locks`, run this in the development
environment with a clone of the engine that has its tags:

```
python scripts/release/engine_lock_check.py --engine-repo ../decoy-engine
```

You must see `engine lock check: ok`. Each other line names one package and the command that changes
the engine's lock. The differences that are allowed, each with its reason, are in
`scripts/release/engine_lock_exceptions.toml`.

## Release a version (R2 to R5)

The checks of [the release gates](gates.md) come first. Use `0.1.0` below as the example version.

1. Ask the person who pushes tags to push `v0.1.0` at the frozen commit of `main`.
   You must see a new run in **Actions > release**.
2. Before you approve anything, make sure that the tag is a commit that was the newest one of
   `main`. A tag runs the workflow file of its own commit, so this check is yours:

```
git fetch --no-tags origin +main:refs/release-check/main +refs/tags/v0.1.0:refs/release-check/tag &&
  commit=$(git rev-parse --verify 'refs/release-check/tag^{commit}') &&
  git rev-list --first-parent refs/release-check/main | grep -x "$commit" > /dev/null &&
  echo "$commit"
```

   You must see one line of 40 letters and digits. Its first 7 characters must be the commit that
   the page of the run shows. If you see no such line, or another commit, reject the approval and
   stop.
3. When the three `build` jobs are green, approve `sign`. You must see the whole run green, with
   the files `release-set` and `evidence-channel` at the bottom of its page. If a job is red, go to
   "A red tag run".
4. Get the approved digest. The run number is the number that follows `/actions/runs/` in the web
   address of the run, not the short number after `#` on its page. If the folder `release-set` exists from an earlier run, delete
   it first. Old files in it make the download or the release gates fail.

```
gh run download RUN_NUMBER --repo decoy-data/decoy --name release-set --dir release-set
python3 -c 'import json; print(json.load(open("release-set/candidate.json"))["sha256sums_sha256"])'
```

   You must see 64 letters and digits. Finish the release gates on this set of files. Gate G6 runs
   these commands on each of the three platforms (TARGET):

```
python -m packaging_tools.smoke_install --from-dist release-set --candidate release-set/candidate.json --pubkey src/decoy/distribution/release_key.pub.pem --target TARGET > summary.json
python scripts/release/record_smoke.py summary.json --candidate release-set/candidate.json --run URL_OR_HOST
```

   Both must exit 0. The second one adds a row to `docs/release/smoke-log.md`. On `linux-x86_64` you
   must also see `dp_fit: certified`: a private fit ran in the bundle. If you see
   `smoke_dp_not_certified` or `smoke_dp_fit_failed`, do not publish. See "What a code means". Then write
   down the run number and this digest. They name the exact files that you approve.
5. Publish within 60 days of the tag run. GitHub deletes its files after 90 days, and a second
   attempt needs them. **This is the step that you cannot undo.** Open **Actions > release > Run workflow**.
   - Branch: `main`. Mode: `publish`. Version: `0.1.0`, without the `v`.
   - `run_id`: the run number. `sums_sha256`: the digest.
6. The jobs `admit`, `verify-set` and `prepare` must be green. Then approve `sign-doc`. When it is
   green, approve `publish`.
   You must see `publish` green, and a line with the web address of the website pull request.
   If a job is red, go to "When a run fails".
7. On the page of the dispatch run, download the file `release-evidence`. Unpack it and store the
   folder with the release record. GitHub deletes its copy after 90 days, and every later test of
   this release needs it.
8. Do not merge the website pull request yet. Run the published smoke on the three platforms with
   the files of that pull request. [The release gates](gates.md#published-smoke) have the commands.
   All three must pass, and the gate command there must exit with 0. If one fails, go to "A red
   published smoke".
9. Merge the website pull request. Do it soon after step 6, because the update document in it
   expires 30 days after it was signed. On the first release only, the channel watch and the alarm
   are red from step 6 until this merge.
10. Wait for the site to update. Then run this command with the serial from the pull request:

```
python scripts/release/release_pipeline.py check-channel --min-serial SERIAL
```

   You must see the serial and the days left. If you see `channel_serial_behind`, wait ten minutes
   and run it again. If it still fails after an hour, open the website's deployment page.
11. For the first release only: remove the "not published yet" notices and set `prelaunch` to
    false. Those two changes are in the docs and the website.

## Renew the update document (`resign`)

Do this when the channel watch or the alarm says so. When the document expires, installs and
upgrades refuse it. Nothing else changes for users.

1. Open **Actions > release > Run workflow**. Branch: `main`. Mode: `resign`. Leave the other boxes
   empty.
2. If 17 days or more are left, the run ends green after `prepare`. There is nothing to do.
3. Approve `sign-doc`. When it is green, approve `publish`.
4. Open the website pull request. You must see changes only in the four files whose names start with
   `version.json`.
5. Run the published smoke with the new files on the three platforms, as for a release. Then merge
   the pull request.
6. Do step 10 of "Release a version". The renewal is finished when that command passes. A green run
   or a merged pull request is not enough.

## Go back to an older release (`rollback`)

Use this when the newest release is bad and an older one is good. New installs and upgrades then
get the older release. The bad version is marked "do not use". Its files stay on GitHub, because a
published release cannot change.

1. Open **Actions > release > Run workflow**. Branch: `main`. Mode: `rollback`. Version: the older
   version, for example `0.1.0`. Leave the other two boxes empty.
2. Approve `sign-doc`. When it is green, approve `publish`.
3. Open the website pull request. The title must name the older version.
4. Run the published smoke with the new files, from a checkout of the older tag. Use the
   `release-evidence` files of the older release. Then merge the pull request.
5. Do step 10 of "Release a version".

You cannot go back to a release that was signed with a replaced key, to a version marked "do not
use", or to one below the oldest supported version. In those cases publish a new, higher version.

## When a run fails

1. Open the red job and read its last line. Find the code in the next section.
2. Look at **Releases** in `decoy-data/decoy`. Note if the version is absent, **Draft** or published.
3. Look at the open pull requests of `decoy-data/decoy-web`.

If a dispatch fails, click **Run workflow** and start a new dispatch with the same values. Leave the tag
run alone. A new `publish` run checks the release files that are already on GitHub and never overwrites or
deletes one. It continues from what is on GitHub:

| What is on GitHub | What a new `publish` run does |
|---|---|
| No release | Starts from the beginning |
| A draft with some correct files | Uploads the files that are missing |
| A draft with all files | Reads each one back, then publishes |
| The published release with the correct files | Checks the files, then opens the website pull request |
| Anything else | Stops with `publish_release_conflict` |

### A red tag run

Nothing is public after a tag run. Look at the bottom of its page for the file `release-set`.

1. On a real release, look for `release-set` before every retry. If it is there, leave the tag run alone:
   a second attempt can take the signed files of the first one away. If the run is green, go on with step 4
   of "Release a version". If it is red, it cannot be published. Make a new version.
2. If `release-set` is not there and a `build` job was cancelled before its first step, open that job. If
   you see "The job was not acquired by Runner of type hosted", GitHub had no free machine, mostly for
   macOS. Wait five minutes and click **Re-run failed jobs**. Then start again at step 1.
3. For another machine or network fault in `build` or `sign`, click **Re-run failed jobs** once. The tag
   does not change. Look for `release-set` again. If it is still not there and the job fails again, make a
   new version.

A new version means the next patch number and a new tag. If no release was ever live, do also "The
first release cannot be used".

### A half-uploaded file

You see `release_tool_failed` or `publish_release_conflict` in `publish-assets`, and the release is a
**Draft**. An upload was cut off.

1. Open **Releases**, find the draft and click the pencil.
2. Find the file with no size, or the one that the upload stopped at. Click the X beside it. Click
   **Save draft**. If you cannot tell which file it is, use the next section.
3. Start the same dispatch again.

### A conflicting draft

You see `publish_release_conflict`, and the release is a **Draft**. The draft holds a file that is
not in the approved set, a file with other content, or there are two drafts for one version.

1. Make sure that the word **Draft** is beside the release. If it is not there, stop. Go to "A wrong
   byte after publishing".
2. Delete the draft, or both drafts. **Delete only the release, never the tag.**
3. Start the same dispatch again. It uploads all files again.

### A wrong byte after publishing

You see `publish_digest_mismatch`, `publish_asset_unavailable` or `publish_release_conflict`, and the
release is **published**. Users are safe: the website still points at the previous release.

1. Wait 30 minutes. Start the same dispatch again. It uploads nothing and reads every file again.
2. If it is green, GitHub was slow. Continue as usual.
3. If it fails again, do not merge a website pull request for this version. The release cannot be
   repaired, because published files never change. Close its website pull request, if there is one.
   Release the next patch version, for example `0.1.1`. If no release was ever live, do also "The
   first release cannot be used". Ask GitHub support to look at the bad file.

If the release is still a **Draft** when you see `publish_digest_mismatch`, treat it as a conflicting
draft.

### A red published smoke

The release is already public on GitHub, but the website still points at the previous one.

1. Do not merge the website pull request.
2. If the failed step is a download (`smoke_download_failed`, `smoke_online_install_failed` or
   `release_fetch_failed`), run the smoke again once. It can be a network fault. If it passes,
   continue as usual.
3. If it fails again, or another step failed, close the website pull request and delete its branch.
   Correct the fault and release the next patch version. If no release was ever live, do also "The
   first release cannot be used".

### The first release cannot be used

Do this when `0.1.0` is signed or public but cannot be used, and the website never had an update
document. The tools accept a missing update document for one version only, and that version is written
in the code. Without this change the new tag run stops with `channel_unreadable`.

1. Make sure that the update document was never live. The website repository is private, so log in
   with `gh auth login` first. Run this in an empty folder:

```
curl -s -o /dev/null -w '%{http_code}\n' https://trydecoy.com/cli/version.json
gh repo clone decoy-data/decoy-web web &&
  git -C web log --full-history --oneline origin/main -- src/cli/version.json &&
  echo "history read"
```

   You must see exactly two lines after the messages of the clone: `404` and `history read`. If you
   see another number, any commit, or no `history read`, stop. An update document was live, or you
   cannot know. This section is then not for you, and the change below would be wrong.
2. In the pull request that sets the new version, for example `0.1.1`, change one more line. In
   `packaging_tools/release_inputs.toml`, set `first_release = "0.1.1"`.
3. Merge that pull request **before** the tag. The tag build reads the line from its own commit.
4. Do the release gates again for the new version, up to and including the freeze (G3) and the checks
   before the candidate (G4). The new tag is pushed once, at G5: that is step 1 of "Release a
   version". The later gates run on the files of that tag run, as step 4 there says.

### A rotated key

You see `rollback_key_rotated`. The target was signed with a key that is no longer in use. You
cannot publish it, renew it or go back to it. Release a new version with the new key.

You see `sign_key_mismatch`. The key in the `native-release` Environment is not the one that `main`
names. A key change is half finished. Read "Stop and resume" in
[the key rotation runbook](../distribution/key-rotation.md) and finish it first.

You see `channel_unreadable` during a key change. That is expected between its steps 10 and 11 b.

### A website branch without a pull request

A run that fails while it opens the pull request removes its own branch, unless GitHub did open the
pull request. If you find a pull request of a red run, use it as usual. If the machine was lost, the
branch can stay without one. In `decoy-data/decoy-web`, open **Branches**. Delete a branch whose name
starts with `release/cli-` and that has no pull request. Then start the same dispatch again. An old
branch does not block a new run.

### Two website pull requests

Merge only the newest one, with the highest serial. Close the others and delete their branches. An
older one that is merged later puts an old document on the site, and installs refuse it.

### A waiting run disappeared

GitHub cancels an older waiting run when a newer one arrives. Nothing was changed. Start it again
when no other `release` run is open.

## What a code means

| Code | Meaning | What to do |
|---|---|---|
| `dispatch_input_refused` | A box is empty, has an extra value or a typing error | Compare the boxes with the steps on this page |
| `version_chain_mismatch` | The version is not written like `0.1.0`, or the tag and the code have different versions | Correct the box. On a tag run, a new tag is necessary |
| `release_ref_refused` | The run did not start from `main`, or the tag moved | Start it from `main`. If a tag moved, stop and find out who moved it |
| `release_off_main` | The tagged commit was never the newest commit of `main` | Do not use this tag. Make a new version |
| `run_identity_mismatch` | The run number, version and digest do not belong together | Copy the three values again from the tag run |
| `candidate_document_invalid` | On a tag run: the version is lower than `min_supported` in `packaging_tools/release_inputs.toml` or is marked "do not use", or the run is more than 30 days old | Correct `min_supported` on `main` if it is wrong. Then make a new version |
| `candidate_set_mismatch`, `release_evidence_invalid`, `release_inventory_mismatch` | A file changed or is missing between two jobs | Start the dispatch again. If it fails twice, stop |
| `publish_prerelease_refused` | A test version, such as `0.1.0rc1` | Test versions are never published |
| `publish_version_refused` | The live version is the same or newer, the version is marked "do not use", or the live document changed during the run | Read the live version on the site. If another run ended in between, start again |
| `publish_run_too_old` | The tag run is older than 60 days. Nothing was published | Delete its draft, if there is one. Make a new version |
| `bundle_internal_file` | A bundle holds a file that must not ship, or the rule file `ci/hygiene.toml` cannot be read. When a file is the cause, the log names its path. No release set was uploaded | Named path: remove the file on `main`, or ask for a decision if it belongs to a dependency. No path: restore `ci/hygiene.toml`. Then make a new version |
| `rollback_refused` | The target is not older, is marked "do not use" or is below the oldest supported version | Select another version |
| `rollback_key_rotated`, `sign_key_mismatch` | A key changed | See "A rotated key" |
| `channel_unreadable` | The live document cannot be read, or its signature is wrong | Open `https://trydecoy.com/cli/version.json`. If the page does not exist (404) and no release was ever live, see "The first release cannot be used". If it does not exist but a release was live, see "A signature or deployment alarm". If the site is down, wait. If the document opens and the code stays, stop: treat it as a leaked key until you know more |
| `channel_document_mismatch` | The live document and the release do not agree, or an old copy was read | Wait ten minutes and start again. If it fails twice, stop |
| `channel_renewal_due` | The document expires soon | Do "Renew the update document" today |
| `channel_serial_behind` | The site still has the old document | Wait for the website, or merge its pull request |
| `publish_release_conflict` | GitHub holds other files for this version | See "A conflicting draft" |
| `publish_digest_mismatch` | A file on GitHub has other content | See "A wrong byte after publishing" |
| `publish_asset_unavailable` | A file cannot be read from GitHub | Start the dispatch again |
| `publish_asset_oversize` | A file is larger than 1 GiB. Nothing was uploaded | The build is wrong. A new version is necessary |
| `web_push_refused` | `decoy-web` refused the branch, or its `main` changed at that moment | Start again. If it fails twice, check the App (first setup, step 5) |
| `web_files_mismatch`, `web_commit_identity_mismatch` | The website files are not the approved ones, or they did not change | Start again. If it fails twice, stop |
| `smoke_dp_not_certified` | The engine in the bundle has no certified row for its package set, so `decoy fit --epsilon` refuses. A version moved after the engine release | Do not publish. Make a new version: choose its number first, then make a new engine release that certifies the package set of that version. See [the bundle-row check](gates.md#the-bundle-row-check) |
| `smoke_dp_fit_failed` | The private fit in the bundle did not give the expected answer | Do not publish. Correct the fault and make a new version |
| `release_fetch_failed` | GitHub did not answer | Wait and start again |
| `release_tool_failed`, `release_tool_refused` | A tool failed, or the version has no tag. The tool's text is not shown, because it can hold a secret | Look at the state on GitHub first, then start again |

## The channel watch

The workflow `channel-watch` runs each day. The job `due` is red when less than 17 days are left. The
job `alarm` is red when 10 days or less are left. Both are red when the document or one of its two
signatures cannot be read or is wrong. Open the red job and read the code in its last line:

- `channel_renewal_due`: do "Renew the update document".
- `channel_unreadable`: do "A signature or deployment alarm" below. A renewal does not repair this. It
  can end green and change nothing.
- Any other code: see "What a code means".

Before the first release both are green, because there is no document yet.

### A signature or deployment alarm

The website does not serve the four files that you approved, or it does not answer. On the first
release, this alarm is expected until you merge the website pull request, because the site has no
files yet.

1. Compare the site with the approved commit. The website repository is private, so log in with
   `gh auth login` first. Run this in an empty folder:

```
gh repo clone decoy-data/decoy-web web
for f in version.json version.json.sig version.json.sshsig version.json.sha256; do
  curl -sf https://trydecoy.com/cli/$f | cmp - web/src/cli/$f && echo "$f ok"
done
git -C web log -1 --format=%H -- src/cli
```

2. If you see four `ok` lines, the site is right now. Go to step 5.
3. If a line is missing, make sure that the last commit, the one that the last command shows, came from
   an approved `release/cli-` pull request. If it did not, somebody changed the files. Revert that
   change in `decoy-web`, and find out who made it.
4. Deploy the current `main` of `decoy-web` again, from the page of the website host. Then repeat
   step 1. All four lines must be there.
5. Run the watch again: open its last run in **Actions > channel-watch** and click **Re-run all jobs**.
   Both jobs must be green.
6. If the four files are the approved ones and the watch is still red with `channel_unreadable`, stop.
   Treat it as a leaked or changed key until you know more.

## The alarm

GitHub can delay or stop a daily workflow, and it sends the e-mail to one person only. So a second
check runs outside GitHub, on a machine that is always on. It sends a message to Slack.

1. On that machine, make a checkout of `decoy-data/decoy` for the alarm alone. Run
   `bash scripts/dev/bootstrap.sh` in it.
2. Save this text as `channel-alarm.sh` in a folder outside the checkout. Make it executable with
   `chmod +x channel-alarm.sh`.

```bash
#!/usr/bin/env bash
# Usage: channel-alarm.sh CHECKOUT NOTIFY
# NOTIFY is the program that posts its last argument to Slack.
checkout=$1 notify=$2
if cd "$checkout" && git pull --quiet --ff-only --tags &&
  .venv/bin/python scripts/release/release_pipeline.py check-channel --fail-below 10d1s; then
  if [ "$(date -u +%u)" = 1 ]; then "$notify" manual "Decoy update channel ok"; fi
else
  "$notify" manual "Decoy update channel ALARM. Open the release runbook, section: The channel watch"
fi
```

3. Run `crontab -e` and add one line. Write the full paths of the script, the checkout and the
   notification program:

```
17 15 * * * /FULL/PATH/channel-alarm.sh /FULL/PATH/decoy /FULL/PATH/notify
```

   A scheduled job does not have the variables of your login shell. The notification program must find
   its Slack address without them.
4. Send one test alarm. Run it as the scheduler does, with `env -i HOME="$HOME" PATH=/usr/bin:/bin`
   before the command. Give the script a folder that does not exist:
   `/FULL/PATH/channel-alarm.sh /no-such-folder /FULL/PATH/notify`. The message must arrive in
   Slack. Write the date in the rehearsal table. The first setup is not finished before that.
5. Each Monday the message "Decoy update channel ok" must arrive. The notification program does not
   report a failed post. So **if the Monday message is missing, the alarm is broken**: run the script
   by hand and read what it prints.
6. On an alarm, find the code the same day. Run this in an up-to-date checkout of `main`:

```
python scripts/release/release_pipeline.py check-channel --fail-below 10d1s
```

   Then use the list in "The channel watch". If the command passes, the alarm machine has a fault:
   run the script there by hand. The alarm comes each day until the check passes.
