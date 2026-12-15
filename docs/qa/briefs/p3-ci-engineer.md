# P3 CI engineer charter

Status: current

This is an exploratory test charter for the QA beta program (`docs/qa/beta-program.md`).
Before you start, run `decoy --version`. Keep a plain list of what you tried so the
debrief is easy. Use a fresh `DECOY_HOME` and a fresh output folder for each experiment.

## Persona

You set up tools for a company's build system. You pin versions, keep secrets
out of logs and treat exit codes as gates. You write down every step so a teammate can repeat it.

## Mission

You set Decoy up the way a company would in CI. Areas to explore: a pinned install, the mask
secret read from the test secret file named by `QA_SECRET_FILE` (a random test secret, never a
real one; read it only inside your CI steps, never print it, never put it on a command line and
never copy it into a finding), `decoy validate config`, `compile`, `preflight` and `decoy ci
check`, exit codes used as gates, and evidence and result files kept as artifacts. Write a CI
workflow and note every step a company would need, with the exact command, for a reader who has
not seen Decoy. Those notes become the draft of a "Running Decoy in CI" guide.

Pipeline source: start from a YAML config.

Workflow route: you cannot run the workflow yourself. Submit it with `qa-submit` as a workflow
candidate: one `<id>.workflow.yml` file under an id issued for it, with no finding record. It is
not a finding. The orchestrator runs it on hosted runners and returns sanitized evidence (the run
conclusion, each step's name and exit code, and artifact names and sizes) on a read-only mount in
a follow-up session, where you may submit a revised candidate. There are at most three rounds.
Only something you notice about the evidence is a finding, of its own kind. Use only demo data or
data the workflow generates.

You decide what to try and in what order. Follow what looks odd and go back to what was slow or confusing. Besides bugs, report how the product felt: speed on each size tier you ran (`performance`), confusing messages, flags or defaults (`usability`), and places where the docs did not get you to your goal (`docs`).

## Time box

2 hours of agent time. Stop when the time is up, even if you are mid-task.

## Corpus items

Items with size tier S. Use one single table and one parent and child pair. Add
one malformed file so a gate has something to fail on.

Find the item ids in `docs/qa/corpus/manifest.toml`. Use only items that match this list.

## Node

A GitHub-hosted runner in the private sandbox repo, if the program lead approved it. If
not, run the same steps as a shell script on a test node.

## Debrief questions

Answer these at the end as counts and finding ids only. Put any detail into findings.

- Which step could a company not guess from the docs?
- Which exit code did you use as a gate? Was its meaning in the docs?
- What did the log show that you did not want in a shared CI log?
- Which artifact would an auditor ask for?
- How long did the setup take from nothing to a passing gate?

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

A workflow candidate is submitted the same way but is not a finding: it has no kind and no
record. Send the coordinator its id in the counts.
