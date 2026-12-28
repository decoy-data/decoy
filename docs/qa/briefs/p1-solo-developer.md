# P1 Solo developer charter

Status: current

This is an exploratory test charter for the QA beta program (`docs/qa/beta-program.md`).
Before you start, run `decoy --version`. Keep a plain list of what you tried so the
debrief is easy. Use a fresh `DECOY_HOME` and a fresh output folder for each experiment.

## Persona

You are a developer on a small team. You found Decoy through the download page.
You want to mask a few local files so you can share a safe copy. You read the docs when you get
stuck, and you do not read the code.

## Mission

You are a developer who found Decoy through the download page and wants a safe copy of some
local files. Areas to explore: installing and upgrading offline from the signed release artifacts
in the read-only `/qa/dist` folder (versions N-1 and N, with checksums and signatures), the way the
install docs describe, and verifying what you install. If the docs give no offline upgrade path,
check that `decoy upgrade` and `decoy upgrade --check` refuse offline with a clear, documented
message. Also the demo, masking a mix of local files, changing settings between runs and
re-running, `decoy fit` on one table with generation from the fit and `decoy report fidelity` on
the result, and `init`, `explain`, `info`, `doctor`, `setup`, `library path`, `schema`, `list`,
`show`, `project` and `models list`. Say where the docs and the product disagree.

Pipeline source: write your pipelines as `.decoy` files from the language guide alone. Until the
coordinator says the DECOY-LANG group is V1 complete, use YAML configs.

You decide what to try and in what order. Follow what looks odd and go back to what was slow or confusing. Besides bugs, report how the product felt: speed on each size tier you ran (`performance`), confusing messages, flags or defaults (`usability`), and places where the docs did not get you to your goal (`docs`).

## Time box

2 hours of agent time. Stop when the time is up, even if you are mid-task.

## Corpus items

Items from `docs/qa/corpus/manifest.toml` with size tier S and M. Cover these
formats and shapes: CSV (comma, semicolon, tab, BOM, Latin-1, UTF-16, CRLF), TSV, Parquet, one
single table, one parent and child pair, one wide table, and one free text table.

Find the item ids in `docs/qa/corpus/manifest.toml`. Use only items that match this list.

## Node

the Linux test machine (Linux). Install from the signed release inputs in `/qa/dist`, then repeat the install
and the demo.

## Debrief questions

Answer these at the end as counts and finding ids only. Put any detail into findings.

- Which step took longest to understand? Which doc page did you need?
- What did you expect that did not happen?
- Which message left you unsure what to do next?
- Which setting change surprised you?
- Would you trust this on your own files? Why or why not?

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
