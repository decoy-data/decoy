# 24zc CERT-PIN-CVES: revision 3, re-anchored on engine 0.28.11 (amendment)

Status: plan

Owner: Cam. Date: 2026-12-05. Row: 24zc CERT-PIN-CVES (`docs/roadmap/groups/release.md`, 1.0 table).
Repos: decoy (CLI) and decoy-engine. Bases: CLI `origin/main` `e1ac5913` (pins
`decoy-engine==0.28.11`, `decoy-cli` 0.1.0); engine `origin/main` `a3da041ec` (0.28.11).
Parent: `docs/plans/2026-11-11-certified-pin-cves.md` revision 2 on branch
`plan/certified-pin-cves` (`42a1c5f4`). This amendment replaces its "Sequencing" steps 1 to 5 and
its file lists. The parent's guarantee, pre-check method, typer exception, failure modes and
follow-ups stay as written.
Risk: R2 (supply-chain pins on the release path; the certified-row contract). Reviews: this
amendment Dennis then Codex; code gate Codex and Dennis.
Revision 3.1 (2026-12-05) folds Codex round 1 on E1: every stamp takes the base pins, the CLI
version and the proof checkout from one CLI main commit; the proof wheel is built with its engine
requirement set to `N`; the `uv pip check` result is read from its exit status and full output.
Revision 3.2 (2026-12-05) folds Codex round 2 on E1: the proof runs on a trial stamp in a
throwaway worktree before the release prep branch is stamped, so a failed proof leaves nothing to
undo.
Revision 3.3 (2026-12-05) folds Codex round 3: a refused trial stamp (F2) defers this row for
that release; the base-only stamp is kept for a failed proof only.
Rules consulted: dev-rules `README.md`, `00-universal.md`, `risk-and-exceptions.md`,
`development-loop.md`, `proportionality.md`, `testing.md`,
`config-secrets-and-supply-chain.md`, `release-and-rollback.md`; vault `TEST-RUNBOOK.md` for
where tests run.

## 1. Why an amendment

The roadmap row asks whether the engine slice ("ship the new CLI-profile row in
`_CERTIFIED_STACKS`") can be planned now. It can. It is not a code slice: it is one more
`--cli-pins` file in the release prep of the next engine version. Three facts made revision 2
unbuildable as written:

1. C0 is stale. CLI #345 (`chore/certified-pin-cves-c1`, commit `b409f769`, parent `7c0fe61d`)
   holds the candidate file. Since then main moved one pin line, `faker==40.23.0` to
   `faker==40.54.0`, and the header (`requirements-certified.txt:5` and `:8`). The parent forbids a
   rebase of C0 and requires the pin file on main to equal C0's parent, so C0 must be cut again.
2. The engine rows moved. They are in `src/decoy_engine/quality/dp_certified_stacks.py` (engine
   file), written only by `scripts/release/stamp_release.py`; nobody edits them by hand. The
   parent's hand edits to `dp_provenance.py` and `test_dp_prior_release_rows.py` (its step 3) no
   longer apply. Engine #967 (release 0.28.11) shows the current shape: the stamp adds the dev/CI
   row and one CLI row per pin file.
3. The engine ships a release about once a day. A row `F` stamped for engine `N` is useless once
   the CLI pins `N+1`. Revision 2 assumed one release would carry the row and the CLI would catch
   it.

## 2. Guarantee and non-goals

Guarantee (unchanged from the parent): `requirements-certified.txt` pins exactly certifi
2026.10.18, cryptography 50.0.0, pyasn1 0.6.5 and urllib3 2.8.0; that set is a certified row in
the engine the CLI pins; a real DP fit completes on the certified platform. Across every pin
line, the delta against the file on main before the change is exactly those four moves.

Added by this revision: the candidate row is stamped in every engine release from the first one
after C0b until C1 merges, so C1 never waits for a matching release.

Non-goals: the parent's list, plus:

- No engine source edit by hand. No change to `stamp_release.py` or `dp_rows.py`.
- No fix for the typer conflict (certified `typer==0.27.0` against the CLI requirement
  `typer>=0.26.7,<0.27` at `pyproject.toml:173`). It stays the one known resolver exception.
- No merge of Dependabot CLI #502 or #153, which also edit `requirements-certified.txt`. They
  stay closed to this row.

## 3. Established solutions

Search run: the engine's own re-pin procedure and the last release that used it. Found:
`docs/distribution-integrity/differential-privacy.md:187` (engine, section "Re-pinning") gives the
exact command, `stamp_release.py --version X.Y.Z --cli-version A.B.C --cli-pins-base <base>
--cli-pins <candidate>`, with `--cli-pins` repeatable. Engine #967 ran it with one candidate (the
unchanged 70 pins). This plan runs it with two. Nothing custom is added. The advisory check uses
`pip-audit`, the tool that found the issue (QA scan 2026-11-11).

## 4. Behavior

| # | Input | Result |
|---|---|---|
| B1 | `requirements-certified.txt` after C1 | 70 pins; the four named versions; header names engine `N` and fingerprint `F` |
| B2 | Install of engine `N`, the CLI wheel and the pin file on CPython 3.10.20, Linux x86-64 | `scripts/cert_smoke.py` prints the fingerprint `F`, finds it in the engine's rows and completes a DP fit |
| B3 | Any other pin line differs from the pre-change file | `tests/unit/release/test_certified_pin_delta.py` fails |
| B4 | A snapshot recorded on an older row (for example `1c3334f8...`) | Still compiles; no row is removed |
| B5 | Engine release prep without the candidate file while C1 is open | Release check list item fails (section 6, step E1) |

## 5. Failure modes

- F1: a pin line on main moves between C0b and C1 (an engine repin that moves a third-party pin,
  as the faker move did). The delta test then shows five moves. C0b is cut again from main; the
  old branch is closed, not rebased.
- F2: the engine adds a base dependency the pin files lack. `dp_rows.base_closure` refuses the
  trial stamp with the tree unchanged. `base.txt` names the same packages and the stamper checks
  it first, so a base-only stamp fails the same way. This row is deferred for that release (step
  E1.3a). The release operator reconciles the release's base pins the usual way before stamping;
  that work belongs to the release, not to this row. C0b is then stale (F1) and is cut again from
  the reconciled main.
- F3: the CLI version changes between the stamp and C1 (`src/decoy/_version.py:8`, 0.1.0 today).
  `F` hashes `decoy-cli`, so `F` is wrong. Each E1 run reads the version from CLI main at that
  run (step E1.1), so the next engine release stamps `F` for the new version. C1 checks the
  version it merges with against the one recorded for `F` (step C1.2). C1 does not change
  `_version.py`.
- F4: new advisories exist on 2026-12-05 for the four target versions or for another pin. The
  row fixes the four versions exactly. Step C0b runs `pip-audit` on the candidate first; any
  finding stops the slice and goes to the owner (section 11).
- F5: the proof fails (`uv pip check` reports a conflict other than typer, reports none or
  fails to run; or `scripts/cert_smoke.py` fails). The proof runs on a trial stamp in a throwaway
  worktree (step E1.3), so the release prep branch is still unstamped. The operator stamps it
  once, base only, and the release ships without the candidate row. Nothing is stamped twice and
  no row has to be removed.
- F6: C1 lands with the header fingerprint not matching the pins. AT-2 and the `certified-profile`
  CI job (`.github/workflows/ci.yml:297`) both fail.

## 6. Steps

`N` is the engine version a release prep is stamping. `M` is the CLI `origin/main` commit read at
that release prep. `V` is the CLI version at `M` (`src/decoy/_version.py:8`). `F` is the candidate
fingerprint for (`N`, `V`). `M`, `V` and `F` are read again at every release prep; none is
carried over from C0b or from an earlier release.

**C0b (CLI, candidate commit, not merged on its own).** On a new branch
`chore/certified-pin-cves-c0b` from current CLI main:

1. On the Mac, in a throwaway venv: run the parent's pre-check (`uv pip compile` of the 70 pins
   with the four lines changed, for CPython 3.10.20 on `x86_64-unknown-linux-gnu`) and
   `pip-audit -r` on the candidate file. Expected: the same 70 lines back, only the typer
   conflict, and no advisory on the four packages. Paste both outputs in the PR body.
2. Copy `requirements-certified.txt` byte for byte to
   `tests/fixtures/sbom_runtime/requirements-certified-pre-24zc.txt`.
3. Change four pin lines only. Leave the header as it is.
4. Take `tests/unit/release/test_certified_pin_delta.py` from commit `b409f769` unchanged except
   `FIXTURE_SHA256` (the sha256 of the new fixture) and the comment naming the base commit.
5. One commit. Push. Open a draft PR that says "do not merge; C1 goes on top". Close CLI #345
   with a pointer to it.

**E1 (engine, in the release prep of every release from the first one after C0b until C1
merges).** No source edit by hand.

1. In the CLI clone, `git fetch` and record `M` (the `origin/main` commit) and `V` (the version
   at `M`). Make a scratch checkout of the CLI at `M` (`git worktree add --detach <scratch>/cli M`
   on the test node, or an export). Everything below uses this one commit.
2. Write the two pin files from `M`: `base.txt` is `M:requirements-certified.txt`.
   `cand-24zc.txt` is the same file with the four pin lines changed to the target versions. Check
   two things on `name==version` lines only (header lines may differ): `base.txt` equals
   `<C0b sha>^:requirements-certified.txt`, and `cand-24zc.txt` equals
   `<C0b sha>:requirements-certified.txt`. If either differs, stop: F1.
3. Trial stamp, before the release prep branch is stamped. The stamp refuses a second changelog
   section for `N` and never removes a row, so a stamp cannot be undone or repeated. The proof
   therefore runs on a copy:
   - `git worktree add --detach <scratch>/engine-trial <release prep commit before the stamp>`.
   - In that worktree, apply the release prep steps that set the version to `N`, then run
     `python scripts/release/stamp_release.py --version N --cli-version V --cli-pins-base base.txt
     --cli-pins base.txt --cli-pins cand-24zc.txt`. No `--allow-delta`: the names are the same.
     Commit nothing. If the stamp refuses, go to step 3a.
   - Read `F` from the trial tree: it is the CLI row in
     `src/decoy_engine/quality/dp_certified_stacks.py` (engine file) that is new against the
     pre-stamp commit and is not the base row (stamp `base.txt` alone in a second throwaway
     worktree if the two new CLI rows cannot be told apart).
3a. Trial stamp refused (F2): defer 24zc for this release. Do not run the proof and do not stamp
   base only: no `F` exists yet, and the base file fails the same closure check. Remove the trial
   worktree, reconcile the release's base pins before stamping (the normal release work), and note
   the deferral in the PR body. This row starts again at C0b on the reconciled CLI main.
4. Proof on the trial tree (only after a successful trial stamp), on a Linux x86-64 glibc node through `~/bin/vm-run`, never the devbox.
   In the scratch CLI checkout at `M`, none of it committed:
   - Set the engine requirement to `N`: the line `"decoy-engine==0.28.11",` at
     `pyproject.toml:164` becomes `"decoy-engine==N",`. Without this the wheel requires the old
     engine and the resolver check below reports a second conflict.
   - Copy `cand-24zc.txt` over `requirements-certified.txt` and set its header fingerprint line
     to `F`.
   - Build the wheel and the venv with the parent's step 4 commands (pinned build frontend,
     `uv venv --python 3.10.20 .venv-certified`, then `uv pip install --no-deps` of the engine
     from the path `<scratch>/engine-trial` plus `dist/*.whl`, then
     `uv pip install -r requirements-certified.txt`).
   - Check the installed engine version equals `N` and the installed `decoy-cli` version equals
     `V`.
   - Run `uv pip check --python .venv-certified/bin/python > check.txt 2>&1; echo $? > check.rc`.
     The parent's negated `grep` pipeline is not used: it passes on empty output and on a checker
     error. Pass only when all three hold: `check.rc` is 1; the summary line says exactly 1
     incompatibility; the one conflict line names `typer`. Any other exit status, count or
     package fails the proof. Paste `check.txt` whole into the PR body.
   - Run `.venv-certified/bin/python scripts/cert_smoke.py`. It must print `F`, find it in the
     installed engine's rows and complete the fit.
4a. Proof passed: stamp the release prep branch once, with the same command and the same three
   pin files as the trial. Check that `F` is in the stamped `dp_certified_stacks.py` (same inputs
   give the same row). Paste the node name, `M`, `V`, `F` and the fit line in the release prep PR
   body. The CLI row in the roadmap records the same four values, so C1 can find them.
4b. Proof failed after a successful trial stamp: stamp the release prep branch once, base only
   (`--cli-pins-base base.txt --cli-pins base.txt`). Check that `F` is not in the stamped
   `dp_certified_stacks.py` before the tag. Note the failure and its output in the PR body. This
   row waits for the next release.
4c. After 4a or 4b, remove the trial worktree (`git worktree remove --force <scratch>/engine-trial`).
5. In the first such PR, correct the stale count in
   `docs/distribution-integrity/differential-privacy.md:182` (engine): "63 third-party pins; 67
   once the CLI repo adds the four classifier-stack lines" becomes "70 third-party pins".
6. Add one line to the release check list used for the prep PR: "24zc candidate row stamped from
   CLI main at this prep (until CLI C1 merges)".

**C1 (CLI, after the CLI pins engine `N` through its normal repin).** On the C0b branch:

1. Plain-merge `origin/main` (no rebase). Resolve the header of `requirements-certified.txt` to
   main's text.
2. Check step E1.2 again against the merged main. Check also that the engine pin on the merged
   head is the `N`, and `src/decoy/_version.py:8` the `V`, recorded for the `F` being written. If
   either differs, wait for the next engine release, whose E1 run stamps the matching `F`.
3. Write `F` into the header (`requirements-certified.txt:8`), add the previous fingerprint to the
   header's history sentence (`:10`), and change the comment at `pyproject.toml:159` to name `F`.
4. Add one CHANGELOG line under `[Unreleased]`, in `### Changed` (`CHANGELOG.md:48`): the four
   moves and the advisories they close.
5. Merge only when `certified-profile` is green on the exact head.

If main pins a later engine `N+1` before C1 merges, C1 uses the `F` that E1 stamped for `N+1`
and its recorded `V`.

## 7. Acceptance tests (red first)

- AT-1 (C0b, `tests/unit/release/test_certified_pin_delta.py`,
  `test_pin_delta_is_exactly_the_four_named_moves`): fixture sha256 pinned, 70 names on each side,
  same names, unchanged pins identical in version and requirement text, delta exactly the four
  pairs. Red on main (no fixture, no delta), green at C0b.
- AT-2 (C1, same file, the header test from `b409f769`): the header fingerprint, read with
  `cert_smoke._recorded_fingerprint` (`scripts/cert_smoke.py:45`), equals
  `compute_lock_fingerprint` over the pins plus `decoy-engine` and `decoy-cli`; no pin line
  carries a marker. Red at C0b by design, green at C1.
- AT-3 (C1, CI): `certified-profile` (`.github/workflows/ci.yml:297`) installs engine `N`, the
  wheel and the pin file, and `scripts/cert_smoke.py` completes a real DP fit on `F`.
- AT-4 (E1, existing): `tests/sentry/test_dp_lock_row.py` (engine) and the release checks stay
  green; `git diff` on `dp_certified_stacks.py` shows added lines only.
- AT-5 (C1, existing): `tests/unit/test_sbom_script.py` and `scripts/release/sbom.sh` output list
  the four new versions.

## 8. Mutations

Run on the C1 head; each must turn AT-1 or AT-2 red (the parent ran the same set on `b409f769`):

- Revert `urllib3` to 2.7.0: AT-1 red.
- Move `cryptography` to 50.0.2: AT-1 red.
- Move a fifth pin (`numpy`): AT-1 red.
- Edit one byte of the fixture: AT-1 red.
- Change one hex digit of the header fingerprint: AT-2 red.

## 9. Enumerations

### Exit paths

- `scripts/cert_smoke.py` fingerprint mismatch: exit 1 through `_fail`
  (`scripts/cert_smoke.py:40`). Unchanged.
- `stamp_release.py` refusal on a bad pin file or a name-set difference: exit 1, tree unchanged
  (engine `scripts/release/stamp_release.py:34`). Unchanged.
- `decoy fit --epsilon` on an uncertified stack: refused with `dp_stack_uncertified`. Unchanged;
  the row set only grows.

### Routes

- DP fit on the certified CLI runtime profile: the route this row moves to fingerprint `F`.
- DP fit on the engine dev/CI profile: not touched; its row comes from `uv.lock`.
- Every non-DP command: not touched. The four packages are on no masking or generation path that
  the pin file controls outside the certified install.

### FK shapes

N/A: no relational handling changes; the change is four dependency versions and one fingerprint.

### Fields

- `requirements-certified.txt:8`: the recorded fingerprint, `1c3334f8...` today, `F` after C1.
- `requirements-certified.txt:5`: the engine version in the header; moved by the normal repin,
  not by this row.
- `pyproject.toml:159`: the comment that names the certified fingerprint.

### Output surfaces

- The SBOM from `scripts/release/sbom.sh`: four version strings change.
- `scripts/cert_smoke.py` stdout in CI: prints `F`, read from the header by
  `_recorded_fingerprint` (`scripts/cert_smoke.py:45`) and compared in `main`
  (`scripts/cert_smoke.py:66`).
- No CLI command output, log line or exit code changes.

## 10. Class table

| # | Class | Status | Closing structure | Proof | Mutation |
|---|---|---|---|---|---|
| 1 | Value-bearing output | N/A: no data path or message is touched | | | |
| 2 | Cleanup on an exit path | N/A: no file is written at run time; the proof venv is a scratch folder on the test node | | | |
| 3 | State and concurrency | N/A: no shared state | | | |
| 4 | Route parity and silent fallback | Applies | The fit gate refuses any stack whose fingerprint is not a row; nothing falls back | AT-3 | Header digit change: AT-2 red |
| 5 | Referential integrity | N/A: no keys or relations | | | |
| 6 | Untrusted input | Applies | Pin files are parsed by `sbom_checks.pins` and by the stamp's pin rules; a marker or a duplicate is refused | AT-1, AT-2 | Fifth pin move: AT-1 red |
| 7 | TOCTOU / check-then-use | Applies | Each E1 run reads pins, version and proof checkout from one CLI commit `M`; the pin-line, engine and version checks run again at C1 on the merged main | Steps E1.2 and C1.2 | Fixture byte edit: AT-1 red |
| 8 | Weak test | Applies | AT-2 is known red at C0b and is not offered as evidence there; AT-1 pins the fixture hash | Section 8 | All five |
| 9 | Refactor drift | N/A: no code moves | | | |
| 10 | Frozen contract | Applies | Rows are only added; old snapshots still compile | AT-4 | N/A: the stamp tool refuses a removal |

## Reuse inventory

- `scripts/release/stamp_release.py` and `scripts/release/dp_rows.py` (engine): reused as they
  are, with one more `--cli-pins` value.
- `scripts/cert_smoke.py` and the `certified-profile` CI job: reused; no edit beyond what the
  normal repin already does.
- `scripts/release/sbom_checks.py` `pins` (`:107`) and `canonical_name` (`:56`): reused by the
  delta test.
- `tests/unit/release/test_certified_pin_delta.py` from `b409f769`: reused; one constant changes.

## Frozen contracts

- The certified-row contract: rows are never removed. This plan adds rows only.
- `requirements-certified.txt` as the SBOM input: same 70 names; four versions move.
- No public name, exit code, reason code or JSON shape changes.

## 11. Owner calls

1. Timing. The row says "build at that group's QA pass (owner rule 2026-11-11)". The fit and DP
   group has not had its QA pass. Recommended: build now, because the advisories are a release
   blocker, C0b and E1 are cheap, and the row must close before row 93. Needs a yes.
2. One extra certified row per engine release until C1 merges (about 64 hex characters each in
   `dp_certified_stacks.py`). Rows are never removed, so these stay for good. Recommended: accept;
   C1 should merge within one or two releases.
3. If step C0b.1 finds a new advisory (on one of the four target versions, or on another certified
   pin), the row's "exactly these four, nothing above" rule conflicts with a clean SBOM. The
   builder stops and the owner picks the versions.

## 12. Slices

| Slice | Repo | Files | Lines | Risk | Starts after |
|---|---|---|---|---|---|
| C0b | CLI | `requirements-certified.txt` (4 lines), new `tests/fixtures/sbom_runtime/requirements-certified-pre-24zc.txt` (byte copy), new `tests/unit/release/test_certified_pin_delta.py` (81 lines) | 4 source, 81 test, 1 fixture | R2 | owner call 1; now otherwise |
| E1 | engine | generated: `src/decoy_engine/quality/dp_certified_stacks.py` (+1 row beyond the usual two); by hand: `docs/distribution-integrity/differential-privacy.md:182` (1 line) | about 3 | R2 | C0b pushed; rides the next release prep |
| C1 | CLI | `requirements-certified.txt` header, `pyproject.toml:159`, `CHANGELOG.md` | about 6 | R2 | engine `vN` tagged and the CLI repin to `N` merged |

Placement of the two new files: `tests/fixtures/sbom_runtime/` already holds the SBOM fixture
`requirements-runtime.txt`, and `tests/unit/release/` holds the release checks
(`tests/unit/release/test_launch_pin_check.py`). Both follow the existing layout; no map change.

Overlap with open work, checked on 2026-12-05 against `gh pr list --state open` in both repos:

- CLI #345: replaced by C0b; close it.
- CLI #502 and #153 (Dependabot): both edit `requirements-certified.txt`. They cannot merge
  without a certified row of their own and must not merge between C0b and C1.
- `feat/rs-s1b3-sink-surface` (local CLI branch): edits `CHANGELOG.md`; C1 adds one line there.
  Whichever merges second resolves a one-line conflict.
- `fix/f31-ac2-cli-log-filter`, `feat/24zj-w7-root-cut`, `train/engine-1205d`, engine #977, #978
  and #979: no shared file. E1 touches only release prep output.
- Each daily CLI engine repin edits the header of `requirements-certified.txt`; C1 merges main
  and takes main's header, then writes `F`.

Ratchet effect: none is planned. The new test module and fixture add no allowlist or baseline
row. If a CLI layout or census sentry counts the new files and its baseline would have to grow,
the builder stops and reports; that growth needs an owner sign-off.

Test scope for the briefs:

```text
Tiers:        T0, T1; T3 on the C1 merge head because a dependency pin file moves
Named tests:  tests/unit/release/test_certified_pin_delta.py, tests/unit/test_sbom_script.py
Guards:       certified-profile CI job; engine tests/sentry/test_dp_lock_row.py (E1)
Triggers:     dependency lock and version pin (C1)
Mutations:    the five in section 8 -> AT-1 or AT-2
Full suite:   once on the C1 merge head, diffed against the saved main baseline
```

Builders follow the vault `TEST-RUNBOOK.md`, run nothing on the devbox and do not run t1. Commit
rules: Conventional Commits subject of at most 72 characters, no body unless it explains why,
final line `cam`. C0b stays one commit and is never rebased, squashed or amended.

## 13. Pre-mortem

- C0b sits for a week, main moves a pin line, and the delta test shows five moves. Cut C0b again;
  step E1.2 catches it before a row is stamped for a dead candidate.
- The release operator stamps the release branch before the proof. Step E1.3 says trial first;
  if it happens anyway and the proof then fails, the prep branch is rebuilt from the pre-stamp
  commit and stamped base only.
- The release operator forgets the extra flag. The check list line (E1.6) and this row's "left"
  text name it; the cost is one more day.
- The proof is run on the devbox or on macOS. The certified platform is Linux x86-64 glibc; the
  fingerprint would differ. The step names `~/bin/vm-run`.
- Someone merges a Dependabot bump of the pin file to "fix the CVEs faster". The
  `certified-profile` job fails on it, because no row matches.

## 14. Done when

- [ ] C0b pushed as one commit; CLI #345 closed.
- [ ] An engine release carries `F`; the proof output is in its PR body.
- [ ] C1 merged with AT-1, AT-2 and `certified-profile` green on the exact head; the five
  mutations each turned a named test red.
- [ ] The SBOM lists the four new versions; `pip-audit` on the pin file reports none of the
  advisories in the parent's table.
- [ ] The release check list line from E1.6 is removed after C1 merges.
- [ ] Row 24zc deleted from the 1.0 table and logged in `docs/RECENTLY-SHIPPED.md`.
