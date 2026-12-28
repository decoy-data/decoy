# QA beta program (V1)

Status: current

Roadmap row QA-BETA (release group, decided 2026-11-20). Plan: `docs/plans/2026-11-20-qa-beta-program.md`.

This file says how agent beta testing works in the V1 QA pass. Read it when a QA pass starts. It
adds exploration, data breadth and one shared oracle to the scripted checks. It does not replace
the [CLI checklist](cli-v1-checklist.md), the [journey](cli-v1-journey.md) or the engine
checklist (`E:docs/qa/`). Those stay the scripted floor.

The standing rule still applies: QA runs only on a feature group that is V1 complete (see "When a
group is ready for QA" in the checklist). Anything found in an unfinished group is filed against
that group and held until its pass.

The tooling is built in slices (the S3 plan continues the program plan). S0 to S3b are merged.
The pass setup (`scripts/qa/passes.py`), the findings command line and the checklist-to-roadmap
mapping came with S3a. The results sheet, the triage actions and the pre-publish check came with
S3b. The sandbox probes (S3c) and the matrix runner (S4) follow. An item that names a later slice does not
exist yet, and a pass cannot use it.

## Four layers

| Layer | Who runs it | Input | Oracle | When |
|---|---|---|---|---|
| L1 Checklist pass | one agent per checklist group | the group's checks, the corpus | the check's expected exit and output, plus the invariants | as each group becomes V1 complete |
| L2 Doc walk | one agent per set of public docs pages | every example in the public docs, run as written | the doc text, plus the invariants | as each group becomes V1 complete, for that group's pages |
| L3 Persona beta testers | five agents, one per persona | a charter, the public docs, the corpus | the docs and the invariants; the agent's judgement only for `usability`, `docs` and `performance` findings | after the V1 build is complete (personas cross groups) |
| L4 Matrix runs | the harness, no agent | the pairwise settings matrices over the corpus | the invariants only | after the V1 build is complete |

L4 is a script because wide coverage is cheap and mechanical. Agents (L1 to L3) do the work that
needs judgement, docs reading and exploration.

### Command coverage

L4 covers `decoy run` only. The other commands have these layers:

| Command | L1 | L2 | L3 persona |
|---|---|---|---|
| `run` (mask, generate, `--all`) | yes | yes | P1, P2, P3, P5 |
| `fit` (incl. `--fanout`), then generate, then `report fidelity` | yes | yes | P1 |
| `scan`, `scan fields`, `scan show`, `scan diff` | yes | yes | P2, P4 |
| `subset` | yes | yes | P2 |
| `report show`, `render`, `verify`, `fidelity`, `integrity`, `diff`, `vault` | yes | yes | P4 |
| `tokenize`, `detokenize`, `unmask` | yes | yes | P4 |
| `validate config`, `compile`, `preflight` | yes | yes | P3, P5 |
| `ci check` | yes | yes | P3 |
| `init`, `demo`, `explain`, `info`, `doctor`, `setup` | yes | yes | P1, P5 |
| `library path`, `schema`, `list`, `show`, `project` | yes | yes | P1 |
| `library fsck`, `diff`, `ref`, `prune`, `clean`, `export` | yes | yes | P2 |
| `models list`, `models install` | yes | yes | P1 |
| `upgrade` | yes | yes | P1 |

## Sandbox

Every tester works from the installed release bundle and reads only the public docs folder. A
tester that reads the source tests the code's intent, not the user's experience.

- Each tester runs in a throwaway sandbox started from a clean image: a rootless Podman
  container on Linux (plan section 10a); macOS testers are a later slice. No tester OS users exist. The
  sandbox holds the bundle, the public docs and a read-only corpus mount, and no repository
  checkout. Its only network route is a proxy that allows the model API.
- The launcher captures tester stdout and stderr in a node-local file. The coordinator gets only
  finding ids and counts.
- The tester starts in its own workspace. `decoy` must resolve inside the bundle at the bundle's
  version, or the entry refuses to start the agent (exit 78).
- The tester submits with `qa-submit` into its inbox (`QA_INBOX`), which sits outside the
  throwaway layer. `qa-submit` checks names and sizes only. It holds no needles, no refusal set and
  no token. After the sandbox exits, the launcher exports the inbox and passes each candidate to
  `findings.write`, which holds them. Capture and issued ids are coordinator-only. Each run is a one-shot session. The launcher
  exits 0 only when the agent finished and the inbox was taken in, 3 when a usage limit paused the
  tester (the hand-back line carries `retry_after`; rerun it as a new session after that many
  seconds) and 1 for any other failure. It does not retry or recover.
- Briefs forbid values in messages.

## Corpus

One manifest, `docs/qa/corpus/manifest.toml` (`schema_version = 1`), lists every corpus item:
`id`, `origin` (public URL or `generated`), `license`, `sha256`, `tier`, `format`, `shapes` and
`marker_columns`. Data never enters git. `scripts/qa/corpus/fetch.py` downloads public items and
`scripts/qa/corpus/generate.py` builds generated items. Both write to `~/decoy-qa-corpus/<id>/`
on a node. (The manifest and both tools are built by slice S1a.)

`fetch.py` checks the SHA-256 on a temporary file before it renames it into place. It refuses an
item with a wrong hash, no license, or a license that is not on the allowed list. Downloaded data
is read only as data, with `python -I`.

**Formats.** CSV (comma, semicolon, tab, quoted newlines, BOM, Latin-1 and UTF-16 encodings,
CRLF), TSV, Parquet (plain and dictionary-encoded), fixed width with a layout file, and a DuckDB
database (`--duckdb-source`). Connector sources and targets (Postgres, S3, GCS, SFTP) use the
checklist's local containers (see "External services" in the checklist). They join the corpus
only when their group closes.

**Shapes.** Single table; parent and child; a three-level FK chain; a self-reference; a
composite key; a cycle (the docs refuse it in V1); wide (200 columns); free text with names and
emails inside; dates in five formats and bad dates; heavy nulls (90%); all-null and constant
columns; duplicate keys; a header-only file; an empty file; one malformed file per format.

**Size tiers.** S is 1k rows, M is 100k, L is 1M. L runs only on the Linux test machine,
never on the development machine. Nothing above L runs. Larger sizes are extrapolated from the S to L timings
(decision A-2). `mask-big` (checklist RUN-07, RUN-08) covers large single runs.

**Generated data.** The generator uses NumPy and the standard library, not Faker. The product
masks with Faker, so data made by the same library could hide a defect that depends on Faker's
own patterns.

**Markers.** Every generated text cell holds `qamark` plus a unique number. Public items keep
their data. For public items, I1 uses a same-row comparison instead of markers.

The refusal set indexes every canonical scalar, however short (`F`, `CA`, `0`, `-1`). A scalar is
matched only as whole tokens, never inside a longer word or number, and a number is one token with
its sign and decimal point (`3.5`, `-7.25`). Indexing and lookup use the same tokenizer. On the
run summary on stdout, a match that is one bare number is skipped, because the run's own row
counts collide with key values. A zero-padded number of three or more digits, such as a ZIP code,
is not a count, so it is never skipped. Text is read as it stands and with its JSON
escapes undone, so an escaped accent does not hide a name.

Each pass writes two node-local files:

- a needles file with every marker and every secret the pass uses;
- a refusal set with salted indexes of the canonical form of every scalar in the pass input and
  output files. This includes non-PII, numeric, date, multi-token and output-only values. The
  canonical form uses the decoded scalar type and its stable text form.

These files never leave the node.

**Public data and licenses.** Synthea (Apache-2.0) and Chinook (MIT). An item enters the
manifest only with a license that allows internal testing. Nothing from the corpus is
redistributed, committed or quoted in a record. The one exception is the small derived Synthea
subset in `tests/fixtures/synthea_small/`, which is in git with its license and notice. Its
clinical codes and terms are replaced by neutral ones, because they come from licensed catalogues.

## Personas (L3 charters)

Each charter states the persona, the mission, the time box (2 hours of agent time), the corpus
items in scope, the node and the debrief questions. Charters go in `docs/qa/briefs/` with the
checklist-pass, doc-walk and triager briefs. The coordinator gives the launcher the time box in
minutes with `--time-box`, which has no default (`--time-box 120` for a 2-hour charter). The
launcher stops a tester 10 minutes after its time box ends.

| Persona | Mission | Node |
|---|---|---|
| P1 Solo developer | install from the download page steps, run the demo, mask a mix of local files, change settings between runs, re-run, `fit` a table then generate from it and grade it with `report fidelity`, upgrade | the Linux test machine (Linux) |
| P2 Data engineer | DuckDB sources, subsetting a three-level FK chain, chunked and native runs on M and L items, scans of a new source; connector sources and targets once their group closes | the Linux test machine |
| P3 CI engineer | Set Decoy up in CI the way a company would. Pin the install. Read secrets from the environment. Run `decoy ci check` and use exit codes as gates. Keep evidence and result files as artifacts. Write down every step a company needs. | GitHub-hosted runner in a private sandbox repo (question Q2; fallback is a shell script on a test node) |
| P4 Compliance reviewer | evidence records, `decoy report verify`, the vault and `decoy unmask` with and without the vault file and mask secret, post-scan reports, what an auditor can and cannot see | the Linux test machine |
| P5 Careless user | wrong flags, wrong file types, missing secret, interrupted runs (Ctrl-C mid-write), full disk, read-only output folder, re-running into an existing output | the Linux test machine |

P3's notes become the draft of a "Running Decoy in CI" guide. After triage they go to REL-DOCS
(row 92).

## Settings matrices (L4)

There are two matrices, because generate has no file source. Parameters come from
`docs/cli-reference.md` (the `run` options). The matrices and their constraints go in
`docs/qa/matrix.toml`, and `scripts/qa/matrix/plan.py` writes the run list. (Both built by slice
S1a.)

`python -m scripts.qa.matrix.plan --name mask --out RUNS.json` writes a run list. `python -m
scripts.qa.matrix.runner --run-list RUNS.json --pass ID --run-root DIR --findings-root DIR --bundle
DIR --corpus-root DIR [--tier T] [--cells N]` runs it (slice S4). A cell id is the matrix name and the
three-digit position in the run list, such as `mask-007`. The runner keeps the exact run list in the
pass folder and refuses a different one for the same pass. Each violation of I1 to I7 is filed as a
`bug` finding whose repro is `python -m scripts.qa.matrix.runner --replay CASE_ID`; a timeout is a
`stall` event and no finding. The runner checks the pass's corpus copy and the bundle's version
before it runs. A cell that exits 0 must leave exactly its configured columns and the evidence file
its flags ask for, and a cell key may not appear in any output. A subset cell shows as `blocked`
until slice S5 matches its rows. To check a stored finding, run `python -m scripts.qa.repro --record
FILE --cases DIR/matrix-cases --bundle DIR`.

Mask matrix:

| Parameter | Values |
|---|---|
| strategy mix | hash only; fpe and date_shift; faker and categorical (with pool_size and categories); bucketize and truncate; text_redact on free text; tokenize with `vault: true`; passthrough mixed in |
| source | csv, tsv, parquet, fixed-width, duckdb |
| size tier | S, M, L |
| `--mask-secret` | absent, `env:` ref |
| chunked | off, `--chunked` |
| native | default, `--native`, `--no-native` |
| threads | default, `--threads 1`, `--threads 4` |
| memory budget | default, `--max-memory` at a quarter of the item size |
| subset | config subset on, `--no-subset`, no subset block |
| post-scan | off, `--check-output`, `--check-output-enforce` |
| evidence | off, `--evidence-out` |
| vault | off, `--vault` |
| output | default run folder, `--out-dir` |
| target format | fixed-width, csv, parquet |
| `--json` | off, on |

Generate matrix:

| Parameter | Values |
|---|---|
| key | none (seeded), `--master-key` with `--key-label` |
| rows | config size, `--rows 100` preview |
| tables | single, parent and child, three-level chain |
| output format | csv, parquet |
| native | default, `--no-native` (`--native` is refused up front) |
| evidence | off, `--evidence-out` |
| `--json` | off, on |

`allpairspy` covers every pair of values that a constraint does not remove. That is 75
mask runs and 9 generate runs per platform (the generator's output on 2026-12-08; a matrix edit
changes it). Each QA pass writes its own run list. The run list
is not committed.

### Constraint kinds

Each constraint cites the doc line that sets it. There are three kinds:

- **Refused.** The run must exit with the documented code and a value-free reason. Examples:
  `--chunked` with `--vault`, with a subset block (even with `--no-subset`), with a fixed-width target,
  with `--check-output`, or with a strategy that is not value-keyed; `--duckdb-source` with
  `--evidence-out`; `--native` on a generate config; an unkeyed `date_shift`; `--rows` with any
  flag on its refusal list.
- **Ignored.** The run must succeed, and its outputs must equal the run without the ignored flag
  (I3). Example: `--max-memory` under `--chunked`. `--threads` under `--chunked` uses the same equality check, but the flag does apply (it sets native kernel threads); only the output is unchanged.
- **Refused after the run starts.** `--native` on a table with no compiled-kernel evidence (FK
  tables, or only passthrough, redact and truncate) must refuse before any output is written.

Every pair that a constraint removes is listed with its kind. It becomes a refusal check, an
ignored-flag equality check, or a documented n/a.

## Invariants (the oracle)

`scripts/qa/invariants/` checks the outputs of every run after the run ends. A failed invariant
is a finding. It needs no judgement. (Built by slice S1b, one module per invariant.)

| Id | Invariant | How it is checked |
|---|---|---|
| I1 | No original value survives where the column's strategy replaces it, and no needle (marker or secret) appears on any output surface, except the documented exceptions | Per column, by the config's strategy. Exact-cell checks run only where the output cannot overlap the input by construction. `hash`, `tokenize` and `redact` get an exact-cell and a same-row check; an unpooled `faker` gets both over marker inputs. `date_shift` gets the same-row check and a range check. `fpe` and a pooled `faker` get the same-row check and a swap check (90 percent or more of the output made of the input's own values fails, on 20 or more rows). `categorical` and `bucketize` get no same-row check, but each output must be in the rule's allowed set and equal inputs must give equal outputs. This domain check also applies to a row whose source is null. `passthrough` is exempt. `truncate` keeps exactly the documented prefix. `text_redact` may keep the surrounding text but no detected entity. Each surface in `docs/qa/surfaces.toml` gets the check its entry names. |
| I2 | Each output FK obeys its configured orphan policy | `fail` refuses the source orphan, `remap` gives a child tuple that joins, and `preserve` keeps the documented orphan relation. The checker compares complete key tuples. |
| I3 | Re-runs and route pairs give equal outputs exactly where the docs promise it | SHA-256 per output data file. Run ids and timestamps in result and evidence files are ignored. Pairs: a re-run with `--mask-secret`; `--chunked` against a plain run for value-keyed strategies; generate with `--master-key` across runs and machines; a flag the docs say is ignored against the run without it. |
| I4 | Every input row is accounted for | Mask: input rows = output rows + quarantined rows, per table. Subset: output rows are no more than input rows, and I2 holds. Generate: rows per table match the config or the `--rows` ratio. |
| I5 | Column names, order and types match the docs for the strategy | The schema of each output is read and compared. |
| I6 | The exit code means what the registry says | The exit classification below. `--json` output is parsed against `docs/schemas/`. |
| I7 | No refusal or error text holds a value | The needles sweep and the same-row check over stdout, stderr and logs. |

Peak RSS and wall time are recorded for each run (`/usr/bin/time -v` on Linux, `-l` on macOS).
They feed the job-time estimate. They are not an invariant: `--max-memory` is a route budget, not
an RSS ceiling.

A leak finding cites the surface and an opaque coordinate id. The id holds no marker text and no
text taken from the data. A finding never carries the matched text.

### One shared sweep

Today the checklist and the journey each have their own leak sweep. Slice S1b builds one sweep,
`scripts/qa/sweep.py`. It keeps the checklist's `qamark` prefix and exit meanings, and it uses
the journey's needle list and the pass secrets. The checklist, the journey and QA-BETA then all
call it. Until S1b merges, use the sweep step in the checklist.

### Output surfaces

`docs/qa/surfaces.toml` is the only list of surfaces. It drives the sweep, its tests and the
documented exceptions. (Built by slice S1a.) The surfaces are:

- output data files (CSV, TSV, Parquet, fixed width)
- stdout, including `--json` documents
- stderr
- log files under the project and `DECOY_HOME`
- run result files (`--result`)
- evidence manifests (`--evidence-out`)
- post-scan and integrity reports (`--integrity-out`)
- scan documents (`decoy scan --output`)
- vault files (searched for needles; encrypted values are expected)
- notification payloads (`--notify` to a local sink)
- node-local tester stdout and stderr capture, finding records and pass records
- the Slack text from `findings.py publish`

Documented exceptions: `passthrough` columns; the documented `truncate` prefix; `text_redact`
surrounding text; `unmask` and `detokenize` output files when the run holds the vault file and
the mask secret.

### Exit classification

I6 classifies every exit the CLI can give. The registry is `src/decoy/cli/exit_codes.py`.

| Exit | Pass when | Finding when |
|---|---|---|
| 0 | the docs expect success | the docs expect a refusal or an error |
| 1 | a documented `error:` reason is given (a refusal) | the `error: internal error (<ClassName>)` form, with or without verbose output; a traceback; no reason |
| 2 | the docs describe the usage refusal (a wrong command line) and stderr shows Click's usage form | anything else |
| 7 | a documented warning code is present and the warning gate is on (`--fail-on-warning`, or `fail_on_warning: true` in the CI manifest; see CI-02) | anything else |
| 3 | only in a named read-only, disk-full or quota-fault cell, and no partial output became current | anywhere else |
| 4 | a documented findings exit: `run --check-output-enforce`, `scan diff --strict`, `ci check`, a `report` check, `library fsck`, or an incomplete `library prune` or `clean`; the output names the findings | anywhere else |
| 5 | only in a named memory-capacity cell | disk and quota faults, and anywhere else |
| 6 | never: it is reserved and no V1 path reaches it | always |
| 130 | after a Ctrl-C in a P5 cell | anywhere else |
| other code or a signal death | never | always |

## Finding record

Each finding is one file at `findings/<pass>/<id>.toml` in the node-local pass folder, with
`schema_version = 1`. The template is `docs/qa/finding-template.toml`: one example record per
kind. The kind rules live in one registry, `KINDS` in `scripts/qa/findings.py`, and the template is
checked against it.

Every kind has the common fields `id`, `kind`, `layer`, `persona`, `group`, `platform`,
`cli_version`, `engine_version`, `bundle_digest` and `command`, and may add `proposed_tier`. The
kinds are:

| Kind | Meaning | Also required | Optional | Repro |
|---|---|---|---|---|
| `bug` | the product contradicts the docs or an invariant | `corpus_item`, `config`, `expected`, `actual`, `exit`, `signature` | `coordinate`, `route`, `tier` | `<id>.repro.sh` required |
| `usability` | a message, flag, default or step confused the tester; the product does what the docs say | `actual`, `expected` | `corpus_item`, `config`, `exit`, `route`, `tier` | none |
| `docs` | guidance is missing or unclear and the product does not contradict it | `doc`, `actual` | `corpus_item`, `config` | none |
| `performance` | a timing note, never pass or fail | `route`, `tier`, `wall_seconds`, `peak_rss_mib`, `felt_slow` | `corpus_item`, `config`, `actual` | none |

`wall_seconds` is a float above 0 and at most 86,400, `peak_rss_mib` an integer from 1 to
1,048,576, `felt_slow` a boolean, and `exit` an integer from 0 to 255. Numbers are metadata and skip
the refusal-set lookup. Every text field still gets it. A document that says something the product
does not do is a `bug`, not `docs`.

Harness events (`stall`, `paused`, `failed`,
`candidate-refused`, `publish-hit`) are not findings. They are separate records under
`findings/<pass>/events/` and the pass record lists their counts.

A persona P3 `workflow-candidate` is not a finding either: one `<id>.workflow.yml` file, scanned
like a finding, stored under `<pass>/workflows/` and never triaged.

Rules for writing a finding:

- The launcher gives each tester its own ids before the tester starts. Each id can be used once.
- A tester submits with `qa-submit`. The host then passes the candidate to `findings.write`, the
  one choke point. It refuses text that
  holds a needle or any canonical scalar from the refusal set. It also refuses a coordinate id
  that holds marker text. `--tester` is required, and an id must start with it. The harness-filled fields (`layer`, `persona`, `group`, `platform`, the versions,
  `bundle_digest`, `corpus_item`) come from the launcher's context file (`--context`, outside the
  tester's inbox), never from the tester's record, and must fit a strict grammar or closed
  vocabulary (`group` is a roadmap group key, `platform` a supported target). They skip the
  refusal-set lookup, so `1.0.0` is not blocked by a corpus value `0`; needles still scan them.
  A finding and its
  artifacts are published as one bundle under a per-id claim, the record last. `publish` refuses a
  pass with an untriaged finding or a verdict with no finding. (Built by slice S1b.)
- Every QA writer uses one private helper, `scripts/qa/io.py` (`publish_private_once`). It
  writes a 0600 temporary file, then publishes it with a hard link that fails if the target exists,
  so the target is created once and is never visible half written. (Built by slice S1a.)
- Testers return only counts and finding ids to the coordinator. Never paste a cell value, a
  marker or a secret into a finding, a message or a record.

A good finding names the command, the config with values removed, the corpus item, the platform
and the versions. It cites the public doc line that set the expectation, or the invariant that
failed.

## Triage

The triager is an agent. The steps are:

1. **Collect.** Every command below takes `--root FINDINGS --pass PASS --pass-dir RUNS/PASS`. Read
   the finding records through `findings.py` (`list`, then `show --id`; `show` checks the record
   before it prints anything). The coordinator hand-back has counts and finding ids only. Write
   each verdict with `findings.py triage --id ID --verdict WORD`.

   A run pass folder and a findings pass folder are paired once, at the first launch (or the first
   standalone `findings write`). Every `findings` action refuses a pair that does not match, with
   exit 2. A second findings root for the same run is refused at launch.
2. **Check our own text.** Run `findings.py check --root FINDINGS --pass PASS --pass-dir RUNS/PASS
   --run-root RUNS` before anything is published. It runs every stored record through the same
   field rules `findings.write` runs, and every stored results sheet through the sheet check. A
   hit exits 1, names the id and the field and never the value, and writes a `publish-hit` event.
   It stops publication and creates a process finding.
3. **Dedupe.** Group findings with the same root cause. Keep the clearest repro.
4. **Reproduce.** Run each repro script on a clean node, not the tester's node. The repro runs in
   a fresh `DECOY_HOME` and must show the same failure. `scripts/qa/repro.py` runs it (built by
   slice S1b). No repro means the finding is closed as not reproduced. It stays in the record.
5. **Classify** by the V1 bar. Only a function break, data loss, a non-admin leak, or a copy of a
   central mechanism blocks V1. Everything else goes to the V2 log. A doc-only mismatch goes to
   REL-DOCS (row 92) or the docs-truth row.
6. **Class check.** If two or more findings share a class, propose a sentry or a choke point, not
   one patch per finding.
7. **File.** Each V1 finding becomes a roadmap row in its group file. V2 log items go to the V2
   log.
8. **Publish.** `findings.py publish` writes the pass record under `docs/records/` and sends the
   Slack text. The pass record lists each finding and its triage result. Slack posts carry counts
   and row ids only.

`findings.py publish` is the only QA function that writes under `docs/records/` or calls the
Slack script. Remediation follows the standing rule: after the group's QA pass, through the normal
dev loop.

## Capacity and nodes

- One tester runs at a time on the Linux test machine: the launcher holds one node lock per rootless Podman user,
  and the node has one such user. There are no cloud test nodes (decided 2026-12-08).
- - Each charter has a time box. Usage is checked each tick.
- L runs use the Linux test machine only.
- macOS runs return with the Mac slice.
- Windows cells wait for rows 89 (WIN-FEAS) and 6 (WIN-RUNNER), as in the checklist.
- Each run has a timeout. A stall is recorded as a `stall` event, never as a finding. The test stall guard
  and node-watch stay on.
