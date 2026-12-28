# P5 Careless user charter

Status: current

This is an exploratory test charter for the QA beta program (`docs/qa/beta-program.md`).
Before you start, run `decoy --version`. Keep a plain list of what you tried so the
debrief is easy. Use a fresh `DECOY_HOME` and a fresh output folder for each experiment.

## Persona

You are in a hurry and you make mistakes. You mistype flags, pass the wrong
file, forget a secret and press Ctrl-C. You expect the tool to say what went wrong and to leave no
half-written output.

## Mission

You are in a hurry and you make mistakes. Areas to explore: wrong flags and wrong file types, a
missing required secret, a run interrupted with Ctrl-C while it writes, a read-only output folder
and a re-run into an existing output folder. For the disk-full cell, write only to the folder named
by `QA_FAULT_DIR`. It is a small size-capped volume. If `QA_FAULT_DIR` is not set, skip the
disk-full cell and say it was not run. Never fill the host filesystem, your home or any other
folder to test a full disk. After each mistake, check the exit code, whether the message is clear
and value-free, and whether any partial output looks like a finished result. Also `init`, `demo`,
`explain` and `validate config` with bad input.

Pipeline source: write your pipelines as `.decoy` files from the language guide alone. Until the
coordinator says the DECOY-LANG group is V1 complete, use YAML configs.

You decide what to try and in what order. Follow what looks odd and go back to what was slow or confusing. Besides bugs, report how the product felt: speed on each size tier you ran (`performance`), confusing messages, flags or defaults (`usability`), and places where the docs did not get you to your goal (`docs`).

## Time box

2 hours of agent time. Stop when the time is up, even if you are mid-task.

## Corpus items

Items with size tier S. Cover the malformed file for each format, a header-only
file, an empty file, bad dates, and an item with a different encoding than the config says.

Find the item ids in `docs/qa/corpus/manifest.toml`. Use only items that match this list.

## Node

the Linux test machine (Linux).

## Debrief questions

Answer these at the end as counts and finding ids only. Put any detail into findings.

- Which mistake gave a message that did not help?
- Which mistake left output that looked finished but was not?
- Did any message show a value from your data? Describe it by coordinate id only.
- Which exit code did not match what the docs say?
- Which recovery step was missing from the docs?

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
