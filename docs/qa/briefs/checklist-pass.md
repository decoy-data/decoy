# Checklist pass brief

Status: current

You run one feature group of the CLI checklist (`docs/qa/cli-v1-checklist.md`). The coordinator
tells you the group. Run it only when the group is V1 complete.
Before you start, run `decoy --version`. Keep a plain list of what you tried so the
debrief is easy. Use a fresh `DECOY_HOME` and a fresh output folder for each experiment.

## Mission

Run every check in your group, in order, from the installed bundle. For each check, run the
command as written, compare the exit code and the output with the expected result, and mark it
pass, fail or not run. A failed check is a `bug` finding. Also apply the shared invariants from
`docs/qa/beta-program.md` to each run you make. Do not skip a check. Do not run another group.

## Time box

One group per session. Stop at 2 hours of agent time and report which checks are not run.

## Sandbox rule

Work from the installed release bundle at `/opt/qa/bundle` (`decoy` is on your PATH). Read only the
public docs at `/opt/qa/docs`. Do not read source code, tests or any repository checkout, and do not look
for one. Your shell starts in your own workspace. Stay in it. If you find you can read a checkout, stop and report that as a process finding.

## No-values rule

Never put a cell value, a marker, a secret or a file excerpt in a finding, a message or
a note. Name data by corpus item id, table, column and an opaque coordinate id only. Remove every
value from a config before you write it down. If you are unsure whether a string is a value,
leave it out.

## Submit rule

Submit every finding with `qa-submit`, the submission client in your sandbox. It is the only way
to submit. Use only the finding ids the launcher gave you in `QA_FINDING_IDS`, and use each id
once. Pick one kind for each finding and use the fields that kind lists in
`docs/qa/finding-template.toml`:

- `bug`: the product did something the docs or an invariant say it must not. Cite the doc line or
  name the invariant. It needs a repro script that runs in a fresh `DECOY_HOME`.
- `usability`: a message, flag, default or step confused you, and the product does what the docs say.
- `docs`: guidance is missing or unclear, and the product does not contradict it. A doc that says
  something the product does not do is a `bug`.
- `performance`: a timing note with `route`, `tier`, `wall_seconds`, `peak_rss_mib` and `felt_slow`.

The harness adds the structural fields (layer, group, platform, versions and corpus item). Do not
set them. Submissions go into your inbox (`QA_INBOX`), which only you can read. When you finish,
send the coordinator counts and finding ids only.

## Results sheet

When you finish, send one results sheet with `qa-submit`, under one of your issued ids (use an
id you did not use for a finding): a `<id>.results.toml` file in the format of
`docs/qa/results-template.toml`. It lists every check of your assignment with one state:
`pass` (you ran it and it matched), `fail` (it did not match; link the `bug` finding you filed,
which needs its repro), `blocked` (you could not run it; a check marked 1.x is always blocked)
or `not-run` (you did not reach it). A check you leave out counts as not run. The sheet has no free
text. Never put a value, a note or a comment in it.
