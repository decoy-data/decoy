# Release gates G0 to G8

Status: current

The 0.1.0 release candidate is checked through nine gates. The readiness template
(`docs/release/release-readiness.md`) holds one row per check; this file holds the order and the rules.

0.1.0 is the first public release (decided 2026-12-26). Its scope is the rows in the 0.1.0 tables of the
roadmap; [release names](../ROADMAP.md#release-names) says how to read older pages. General availability is not part of
0.1.0: see [The 1.0 step](#the-10-step).

## Release identity

The release unit is the CLI 0.1.0 release candidate. Its identity is the CLI commit SHA, the engine D-4 tag
and commit, and the SHA-256 of the signed set's `SHA256SUMS`. The readiness instance records `cli_sha`,
`engine_tag` and `engine_commit` at G3 and `sha256sums_sha256` at G5, and all four again at G7.

## Gates

| Step | What | Evidence | Holds when |
|---|---|---|---|
| G0 | Build complete (see G0 contents) | Roadmap State column at a named commit | A row or part that G0 requires is open |
| G1 | D-4 engine release, the last engine release before launch. The tag is cut from the merge SHA of the release prep PR with `scripts/release/cut-release.sh` in the engine repo | Tag, `release_checks.sh` log, SBOM digest, and a passing round-trip for every corpus read-back kind at the peeled D-4 tag | `release_checks.sh` fails; a corpus test is red; a kind has no entry or its round-trip fails |
| G2 | One CLI PR for the D-4 repin, launch version, release public key, changelog and release notes | Launch pin check passes; `smoke_dp` finds the bundle's certified row (see "The bundle-row check"); tag and lock SHAs agree | Missing owner input or a failed check |
| G3 | Freeze | T2 at the frozen heads and the reviewed shape and changelog diff; T4 (full suite plus opt-in tests) on the recorded CLI and engine heads, recorded before G5 signing | A changed shape has no matching changelog hunk; a tag-run dependency is not in the tree; the T4 run is missing, red, or was not run on the recorded heads |
| G4 | V1 QA on the frozen heads | Dated QA records | A V1 finding. It returns to G1 as an engine patch release or to G2 as a CLI fix, with a new identity |
| G5 | Release candidate, only after the T4 run on the G3 heads is green: the `v0.1.0` tag is pushed at the G3 SHA, the signing workflow builds and signs the set, and `packaging_tools/candidate.py` writes `SHA256SUMS` and `candidate.json` | `SHA256SUMS` digest, `candidate.json`, `check-keys` prints `release keys ok` | The signing Environment or tag protection is missing |
| G6 | Canonical smoke on each supported platform, and the QA checks that need the signed candidate | Rows in `docs/release/smoke-log.md` that match the candidate; QA records | Any platform is red |
| G7 | Readiness instance filled; all four identity fields recorded again; RC checks EXIT-01, EXIT-09, DOC-07 and BLD-05 run at the release head | The dated record | Any finding other than the four named below |
| G8 | The owner fills row 18 and the sign-off block. BLD-07 runs after it | The signed block | No-go |

At G7, `python scripts/release/readiness_check.py INSTANCE --release --candidate candidate.json --engine-repo D4_CHECKOUT --cli-root G3_CHECKOUT`
reports exactly four findings: `readiness_signoff_missing` at `signoff.owner`, `signoff.date` and
`signoff.decision`, and `readiness_result_invalid` at `row 18`. Row 18 is the owner sign-off and stays blank
until G8. After G8 the same command reports zero findings.

## G0 contents

Every row of the roadmap 0.1.0 tables except 93 and 94 is closed or moved out of those tables by the owner. Three parts cannot close before
G5 and are not required at G0:

- PERF-GUIDE: the benchmark numbers come from the release build, and its runner opens the candidate and a
  verified install. The scripts must be merged at G0; the measurement runs on the G5 candidate.
- Row 92: the public launch flip of the docs. It follows the published smoke in row 94. The docs content
  must be ready at G0.
- Row 91: the live download page. Its CLI parts must be merged at G0.

At G0 the owner records the scheduling decision for all three, the completed portions, the roadmap SHA and
the later gates in `docs/records/YYYY-MM-DD-g0-decisions.md`. Readiness row 1 cites that record path, and the
QA group eligibility for rows 91 and 92 reads it.

The repeatable bundle DP profile stamp is also required at G0.

## One engine commit in three places

At G2 these three must be the same commit:

1. the D-4 tag peeled to its commit (`git rev-parse '<D-4 tag>^{commit}'` in the engine repository),
2. the engine SHA in `requirements-dev.lock`,
3. later, the candidate's `engine_commit`.

The G2 evidence records the first two. G5 compares the third.

The tree already has the version `0.1.0`. When a replacement version is necessary, the repin and the new
version go in one pull request, because the certified DP fingerprint covers the engine version and the CLI
version together. The certified-profile CI job and `requirements-certified.txt`
are retired; the bundle-row check replaces them. G1 stamps the Python 3.12.16 Linux x86_64 bundle row in the
engine. G2 checks the repinned stage against it and records the tag and lock identity. G6 checks the installed
signed candidate on each platform.

### The bundle-row check

`packaging_tools/smoke_dp.py` compares the package-set fingerprint of a bundle with the certified rows of the
engine inside it. It then runs one small private fit (`decoy fit --epsilon`, the GEN-05 options) through the
launcher of the bundle. The results are:

| Result | When | Release modes and `smoke_dp` | Build smoke |
|---|---|---|---|
| `certified` | `linux-x86_64`: a row matches and the fit writes a DP snapshot with that fingerprint | pass | pass |
| `not certified yet` | `linux-x86_64`: no row matches and the fit refuses with `dp_stack_uncertified` | fail, `smoke_dp_not_certified` | reported in the log, not a failure |
| `refused on this platform, as expected` | `linux-aarch64`, `macos-arm64`: exit 3 with `dp_platform_uncertified` | pass | not run |
| any other answer | The row and the fit do not agree, or the fit broke | fail, `smoke_dp_fit_failed` | fail |

No option turns the check off. The release modes are `smoke_install --from-dist` and `--from-published`,
where it is the step `dp_fit`. The build smoke is `smoke_install --python-archive`, and there it is
`case1.dp_fit`. `not certified yet` is also the result when a version moved after the engine release that
stamped the row. The log line gives the fingerprint that has no row. The correction is a new engine release,
not a change to the check. The fingerprint covers the engine and CLI versions, so do not stamp the one from the
log. Choose the new engine and CLI versions first, stamp the row for that package set at G1, then run the G2
check on the rebuilt stage.

At G2, build the stage from the pull request commit on a Linux x86_64 host and check it. Prepare the checkout
with `bash scripts/dev/bootstrap.sh` and `source .venv/bin/activate`. WORK is the full path of an empty folder,
and VERSION is the CLI version in `pyproject.toml`:

```
uv pip install --python .venv/bin/python --require-hashes --only-binary :all: --no-deps -r packaging_tools/locks/build.lock
python scripts/release/release_pipeline.py fetch-inputs --target linux-x86_64 --out WORK/in
GITHUB_REF_NAME=vVERSION python scripts/release/release_pipeline.py build-stage --target linux-x86_64 --inputs WORK/in --out WORK/built
mkdir WORK/stage && tar -xf WORK/built/stage-linux-x86_64.tar -C WORK/stage
python -m packaging_tools.smoke_dp --stage WORK/stage --target linux-x86_64
```

The last command must exit 0 and print `dp_fit: certified` with the fingerprint. Record that line, the CLI
commit and the engine tag in the G2 evidence. At G6 the command is step 1 of
[G6](#g6-smoke-and-the-candidate-qa-checks), and the result is the smoke row in `docs/release/smoke-log.md`:
`record_smoke.py` refuses a summary in which `dp_fit` is missing or did not pass.

## Freeze list (G3)

- Both map sentries and all snapshot tests are green at the CLI SHA and the engine tag.
- The shape comparison is run by hand at the frozen SHA:
  `python scripts/release/check_shape_changelog.py --base <SHA of the last release-reviewed main>`. Record the
  base and G3 SHAs and the actual `git diff BASE G3 -- tests/fixtures/release_freeze/json-shapes.json CHANGELOG.md`.
  Match every changed shape to its specific changelog hunk. The script checks filenames only. Hold G3 for an
  unmatched change or an unresolved frozen-surface stop.
- Every file the tag run needs is in the tree at the G3 SHA, including the signing workflow. The workflow
  signs on a tag push at the G3 SHA, so a workflow merged later cannot build this candidate.
- The signing Environment and tag protection are in place. The licensor is settled before the D-4 tag. Any
  required engine legal changes are in that tag and CLI legal changes in the G3 SHA. G7 and G8 use clean
  checkouts of those exact commits (`--cli-root` and `--engine-repo`), recording the peeled engine tag and the
  verified checkout HEAD.
- `cli_sha`, `engine_tag` and `engine_commit` are recorded.

## G4: QA before the candidate

G4 uses the CLI group eligibility in `docs/qa/cli-v1-checklist.md` and the engine checklist, and runs EXIT-01.
DOC-06 uses the rendered launch preview at the recorded docs SHA. DOC-07 checks the same preview, and the
actual bundle at G7. After the public flip of row 92, repeat both public-page checks on the deployed content
and verify it matches the recorded preview.

The bundle GEN-05 cell, INST-01, 03, 04, 06 to 10 and 15, and INST-17's dependent replay cells are marked RC
in the checklist and run at G6. Install-dependent repeat-install and uninstall cells (INST-05, 14) run against
a disposable candidate install at G6. Record all applicable cells in their group's dated record.

## G6: smoke and the candidate QA checks

The two scripts are not executable files; run them through Python.

1. `python -m packaging_tools.smoke_install --from-dist DIR --candidate candidate.json --pubkey PEM --target <tag> > summary.json`.
   It must exit 0. Its step `dp_fit` is the bundle-row check: on `linux-x86_64` the log must say
   `dp_fit: certified`.
2. `python scripts/release/record_smoke.py summary.json --candidate candidate.json --run URL_OR_HOST`.
3. On separate disposable managed installs, run the deferred cells from G4, INST-11 through INST-13 and the
   candidate portion of BLD-06. The smoke removes its own install.
   - INST-10: serve verified copies of the G5 version document, candidate bundles and sidecars with
     `DECOY_VERSION_URL` and `DECOY_BUNDLE_BASE`, using `file://` or trusted HTTPS URLs and the `v<version>/`
     asset layout. Remove the companion only in the disposable install. Require scan refusal, working
     version and help, a successful `upgrade --force` redownload and a successful repeat scan.
   - INST-04: remove the signature sidecar the installer selects on that host.
   - INST-17 replays the dependent install cells.
4. INST-07, INST-09 and INST-15 need a signed version document that no release run makes as a test. Run
   them with `packaging_tools.signed_checks`, from the candidate's checkout, on each launch platform, with the
   candidate bundle and an earlier verified bundle (each with its `.sig` beside it):

   ```bash
   python -m packaging_tools.signed_checks inst07 --previous OLD.tar.gz --bundle NEW.tar.gz --record inst07.json
   python -m packaging_tools.signed_checks inst09 --previous OLD.tar.gz --bundle NEW.tar.gz --record inst09.json
   python -m packaging_tools.signed_checks inst15 --previous OLD.tar.gz --bundle NEW.tar.gz --record inst15.json
   ```

   Both inputs must be signed by the committed release key and pin it (`--pubkey` names another key). Two
   bundles that pin different keys are refused: a key change between them is outside these checks. The run
   makes a copy of each that pins a throwaway key, for all three checks (decided 2026-12-29), and refuses a copy whose manifest differs from the input in
   any file but the pinned key. It installs the copy with the installer into a temporary home and serves the
   document and the downloads from two loopback HTTPS ports that the installed runtime trusts through
   `SSL_CERT_FILE`; the document lists every target. The check runs with a lowered release floor
   (`min_supported` 0.0.1) until a second release exists. An
   upgrade to the latest version runs with no bundle override and must ask for the bundle and signature URLs
   of the document; only the pin to a version that is not the latest sets `DECOY_BUNDLE_BASE`. The record file
   must be a new path. Exit 0 and `"result": "pass"` in it are the pass. Attach the record to the QA record.

   The copies are not a release: shipped clients and the release-set check refuse them, and the run removes its
   folder on success, failure, Ctrl-C and SIGTERM. A hard kill (`kill -9`, power loss) leaves the folder
   `decoy-signed-check-*` in the temporary directory. It can hold the throwaway private key while a sidecar is
   being signed, and later the test installer and the copies that installer accepts. The new-version notice of
   any client reads an update document without checking its signature. Delete the folder.

   | Command | What a pass proves |
   |---|---|
   | `inst07` (INST-07) | the earlier version installs, upgrades to the candidate, pins back with the endpoint off and upgrades again; each step shows the expected active version |
   | `inst09` (INST-09) | a withdrawn version that is not installed is refused with exit 3 and `upgrade_install_failed` after the document and its signature are answered with 200, with no bundle request; the runtime then answers its exact version and scans a small made-up file; the same command installs the version once it is off the list, while another version stays withdrawn |
   | `inst15` (INST-15) | in a terminal, the candidate prints one notice on stderr and sends one `GET` with exactly the `Host`, `User-Agent`, `Accept-Encoding` and `Connection` headers, each once; `--no-update-check` and `DECOY_NO_UPDATE_CHECK=1` send nothing; the earlier version announces the candidate and takes it |

   To see a check fail, add `--fault bad-signature`, `expired`, `old-serial`, `withdrawn`, `wrong-url` or `first-artifact` (`inst07`, `inst15`)
   or `not-withdrawn` (`inst09`).

   These checks do not prove that the release key signs what the shipped pin accepts (the candidate checks in
   step 1 and INST-12 do), or that the real update endpoint works. The [published smoke](#published-smoke)
   downloads the real release files but serves the update document locally. The live endpoint is proved by
   `check-channel`, run after the website merge (the release steps of [the release runbook](runbook.md)).

   Hold G6 if an earlier verified bundle is unavailable or a cell fails. Record a pass for each applicable RC
   cell before G7.
5. GEN-05 on the Linux x86_64 bundle is the step `dp_fit` of the smoke in step 1. Cite its smoke-log row in
   the QA record. BLD-06 also runs the wheel runbook
   (`docs/release/fresh-install-smoke.md`) from the G3 SHA. Keep its wheel evidence in the dated QA record.

## Published smoke

The row 94 release runs this smoke after G8, when the GitHub release is public and before the website
pull request is merged. It repeats after each renewal and each rollback, with the new update document.
It tests what a user downloads: `--from-published` reads all 36 files of the public release, refuses a
set that is not the approved one, installs it offline, then installs again in a second clean home where
the installer downloads the bundle itself.

You need the `release-evidence` folder that was stored with the release record (step 7 of
[the release runbook](runbook.md)) and the four `version.json` files of the website pull request.
EVIDENCE is the full path of that folder. WORK is the full path of an empty folder on that machine.
BRANCH is the branch of the pull request. TAG is the tag of the release that the update document
names: for a rollback, that is the older release. The website repository is private, so log in with
`gh auth login` first. Run the first block on each platform: `linux-x86_64`, `linux-aarch64` and `macos-arm64`. A Linux arm64
container on an Apple silicon Mac is a valid `linux-aarch64` host.

```
cd WORK
git clone --branch TAG https://github.com/decoy-data/decoy decoy-tag
gh repo clone decoy-data/decoy-web web-pr -- --depth 1 --branch BRANCH
cd decoy-tag && bash scripts/dev/bootstrap.sh && source .venv/bin/activate
python -m packaging_tools.smoke_install --from-published --evidence EVIDENCE --target TARGET --version-doc WORK/web-pr/src/cli/version.json > WORK/summary.json
```

The smoke must exit 0. A failed step prints `FAIL <code>` and no output of the installer. For a red
smoke, see "A red published smoke" in [the release runbook](runbook.md). Copy each
`summary.json`, and the `web-pr/src/cli/version.json` that the smoke used, to the machine that has your
checkout of `main`. SUMMARY and DOCUMENT are the full paths of those copies. The document must be the
same file on all three platforms. Record each summary from the top folder of that checkout, and commit
the changed log:

```
python scripts/release/record_smoke.py SUMMARY --candidate EVIDENCE/candidate.json --run URL_OR_HOST
```

When the three rows are in `docs/release/smoke-log.md`, run the gate:

```
python scripts/release/record_smoke.py --published-gate --candidate EVIDENCE/candidate.json --channel DOCUMENT
```

It must exit 0. It passes only when each platform has a `published` row for this candidate and this
exact update document, so rows from an earlier renewal do not count.

## Rollback and retries

The release gates publish nothing, so a failed gate leaves no public artifact. Candidate bundles stay
unpublished. A defect found before the `v0.1.0` tag is pushed rolls forward: G1 for an engine fix, G2 for a
same-version CLI-only fix, then all later gates with a new identity and a row in the instance's "Reruns"
section.

After the `v0.1.0` tag is pushed, the tag is protected and never moves. A fix that changes code takes a new
CLI version and protected tag (for example `0.1.1` and `v0.1.1`). Restart at G1 with a new engine patch that
certifies the replacement CLI version in both profiles, even for a CLI-only change. G2 repins and sets every
version source. Repeat G3 to G8 under the replacement identity, including version-specific records and
criteria. A runner-only retry can reuse the unchanged tag. The readiness instance names the exact final set.
If `0.1.0` never went live, G2 also sets `first_release` in `packaging_tools/release_inputs.toml` to the
replacement version, before the tag. [The release runbook](runbook.md#the-first-release-cannot-be-used)
says how to make sure that the update channel was never live.

Commits after G3 (smoke-log rows, the readiness instance) are records and are not part of the released code.
Publication, the post-release signal and the version-document rollback belong to the publish row (94).
[The release runbook](runbook.md) has those steps.

If a G4 finding needs a breaking engine change after the D-4 tag, repeat G1 with a new engine release. The
changelog names the break.

## The 1.0 step

These steps are one-way. They are not part of 0.1.0 or of a later 0.1.x release. They run once, in the
release that becomes 1.0, when the product is stable (decided 2026-12-26).

1. **Corpus freeze.** For each corpus read-back kind, add a real entry with `produced_by_engine_version`
   equal to the engine version of that release, and a passing round-trip, read from the peeled engine tag.
2. **Release phase.** The engine sets `RELEASE_PHASE` to `ga` in that engine release. Its compatibility
   contract is then binding.
3. **Frozen surfaces.** The surfaces in [frozen-surfaces.md](frozen-surfaces.md) and in the engine map
   change only as the contract and the [versioning policy](versioning.md) allow.

G1 of that release holds until each kind has its real entry. Readiness row 15 then asks for `ga` and for
those entries. After the flip there is no way back to pre-GA. If a G4 finding then needs a breaking engine
change, the engine compatibility contract applies in full: the fix ships with a shim, or the owner decides
to cut a new release and repeat G1.

One rule does not wait for 1.0. The engine contract (section 3.2) makes the vault format readable forever
from the first vault that a user writes, and that can happen with 0.1.0.
