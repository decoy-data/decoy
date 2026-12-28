# P4 Compliance reviewer charter

Status: current

This is an exploratory test charter for the QA beta program (`docs/qa/beta-program.md`).
Before you start, run `decoy --version`. Keep a plain list of what you tried so the
debrief is easy. Use a fresh `DECOY_HOME` and a fresh output folder for each experiment.

## Persona

You review data handling for a company. You need proof of what was masked and
who can undo it. You are careful and you read every doc page on keys and evidence.

## Mission

You review data handling for a company. Areas to explore: evidence records and `decoy report
verify`, `report show`, `render`, `fidelity`, `integrity`, `diff` and `vault`, the vault and
`decoy unmask` with and without the vault file and with and without the mask secret, `tokenize`
and `detokenize`, and the post-scan reports. Decide what an auditor can see and what an auditor
cannot see, and check that the docs say the same. Also the local record library (`list`, `show`,
`library fsck`, `prune`, `clean`).

Pipeline source: use whichever source the pipeline you audit was written in.

You decide what to try and in what order. Follow what looks odd and go back to what was slow or confusing. Besides bugs, report how the product felt: speed on each size tier you ran (`performance`), confusing messages, flags or defaults (`usability`), and places where the docs did not get you to your goal (`docs`).

## Time box

2 hours of agent time. Stop when the time is up, even if you are mid-task.

## Corpus items

Items with size tier S and M. Use items with free text, names and emails inside,
heavy nulls and duplicate keys.

Find the item ids in `docs/qa/corpus/manifest.toml`. Use only items that match this list.

## Node

the Linux test machine (Linux).

## Debrief questions

Answer these at the end as counts and finding ids only. Put any detail into findings.

- What can an auditor prove from the evidence alone?
- What happens to `unmask` when the vault file or the secret is missing? Was it clear?
- Which report line would you not trust? Why?
- Which promise in the docs could you not check?
- Did any output show something it should have hidden? Describe it by coordinate id only.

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
