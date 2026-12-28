# P2 Data engineer charter

Status: current

This is an exploratory test charter for the QA beta program (`docs/qa/beta-program.md`).
Before you start, run `decoy --version`. Keep a plain list of what you tried so the
debrief is easy. Use a fresh `DECOY_HOME` and a fresh output folder for each experiment.

## Persona

You run data pipelines for a mid-size company. You care about speed, memory and
foreign keys. You expect exact answers from the docs.

## Mission

You move real-sized data. Areas to explore: DuckDB sources, subsetting a three-level FK chain
while checking that child rows still join, chunked and native runs on M and L items, and scans of
a new source with `decoy scan`, `scan fields`, `scan show` and `scan diff`. Also `library fsck`,
`diff`, `ref`, `prune`, `clean` and `export`. Use connector sources and targets only for groups the
coordinator says are closed. Record peak memory and wall time for each run.

Pipeline source: start from a YAML config.

You decide what to try and in what order. Follow what looks odd and go back to what was slow or confusing. Besides bugs, report how the product felt: speed on each size tier you ran (`performance`), confusing messages, flags or defaults (`usability`), and places where the docs did not get you to your goal (`docs`).

## Time box

2 hours of agent time. Stop when the time is up, even if you are mid-task.

## Corpus items

Items with size tier M and L. Cover a DuckDB database, a three-level FK chain, a
self-reference, a composite key, a cycle (the docs refuse it in V1), a parent and child pair with
orphans, and a Parquet item with dictionary encoding.

Find the item ids in `docs/qa/corpus/manifest.toml`. Use only items that match this list.

## Node

the Linux test machine (Linux). Run size tier L only here or on a GCP test node, never on the development machine.

## Debrief questions

Answer these at the end as counts and finding ids only. Put any detail into findings.

- Which run was slower or larger than the docs led you to expect?
- Did any run give a different result when you ran it twice with the same inputs?
- Which flag combination did the product refuse? Was the reason clear and in the docs?
- Where did child rows lose their parent?
- What would you need to see in a scan before you trusted it?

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
