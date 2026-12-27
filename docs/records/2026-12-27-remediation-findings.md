# Remediation findings and options (2026-12-27)

Status: record

A review of the CLI and the engine as a first-time user would meet them, with evidence, causes, options and a test strategy. No code changed. Paths under `decoy_engine` are in the engine repo. Sources are at the end.

## Summary

Decoy can finish a run with exit code 0 when the output is wrong, unusable or still contains sensitive values. Findings 1 to 3 should be fixed before 0.1.0. Each has a prototype or a tested workaround below, and none looks large.

The test suites did not catch these because they check the behaviour that was specified, and in these cases the specification is the problem. The answer is to add tests of outcomes, not to replace the suites.

| # | Finding | Main evidence | Priority | Repo |
| --- | --- | --- | --- | --- |
| 1 | The HIPAA template breaks patient timelines and overstates Safe Harbor | 41.65% of stays end before they start | Before 0.1.0 | CLI, engine |
| 2 | `decoy init` treats 5-digit numbers as ZIP codes | 2,000 distinct order IDs become 20 | Before 0.1.0 | Engine |
| 3 | The leak check does not surface raw SSNs | Same summary line for a masked and an unmasked SSN column | Before 0.1.0 | Engine, CLI |
| 4 | Starter output often does not fit the source schema | Salary becomes a 64-character hash | Decide before 0.1.0 | Engine |
| 5 | No outside user has run the product | The install address returns 404 | Release plan | All |
| 6 | The engine is large and has many execution routes | 267,000 source lines, a third in `execution/` | After 0.1.0 | Engine |
| 7 | Process and documentation outweigh the product | 2.5 million words of Markdown in two repos | After 0.1.0 | CLI, engine |
| 8 | Work is far ahead of need | Private fits refuse on every CLI install | After 0.1.0 | All |

## Scope and setup

Everything here was measured on source installs of `main`, using made-up data. Treat the counts as evidence that a defect exists, not as rates to expect on real data.

| Item | Value |
| --- | --- |
| Engine | 0.28.23, commit `297d297` |
| CLI | 0.1.0rc1, commit `2e4fad6` |
| Platform | Skimmed only |
| Machine | Linux container, 4 cores, 15 GB memory, Python 3.12 |

To set up the same environment, with the two repos side by side:

```sh
uv venv -p 3.12 .venv
uv pip install -p .venv/bin/python -e ./decoy-engine -e ./decoy
export PATH="$PWD/.venv/bin:$PATH"
export DECOY_MASK_SECRET=$(openssl rand -hex 32)
```

This install has no native companion, so runs need `--no-native`. For the native timings, `./decoy-engine/decoy-engine-native` was installed as well.

Not covered:

- A security audit, in particular of the platform's access control.
- The signed bundle, macOS, databases and cloud sources.
- Full test suite runs. Only the suites named in each finding were run.
- Legal review. Regulation text is quoted, but compliance claims need counsel.

## Finding 1: the HIPAA template breaks patient timelines

After masking, 41.65% of 2,000 made-up hospital stays had a discharge date before the admission date. The source had none. Stays of 1 to 6 days became -56 to 64 days.

**Cause.** `date_shift` derives its offset from each date value. Two different dates for one patient therefore move by different amounts. The template comment says the opposite: a shared namespace keeps "admission -> discharge intervals" plausible (`decoy/src/decoy/templates/hipaa.yaml`, lines 88 to 90).

The engine already has the right feature. `group_by` gives every row of one patient the same offset, and the strategy's own docstring calls this the standard technique (`execution/_strategies/_date_shift.py`, from line 23). The template does not use it, and the option is missing from the `date_shift` option list in `docs/strategies.md`.

**The Safe Harbor claim is also too strong.** The template header says "HIPAA Safe Harbor coverage". [45 CFR 164.514(b)(2)](https://www.law.cornell.edu/cfr/text/45/164.514) differs in two places:

- It removes all elements of dates except the year. The template keeps a full shifted date.
- It removes years that indicate an age over 89, unless grouped as 90 or older. Birth years from 1925 came through unchanged.

The `_date_shift.py` docstring also cites "HIPAA Safe Harbor date-shift guidance". The regulation text does not mention date shifting, so that citation needs a source or removal.

**Reproduce.** Run the template on a file with one row per stay, then count rows where `discharge_date` is before `admission_date`. Repeat after adding `group_by: mrn` to `dob`, `admission_date` and `discharge_date`.

**Tested change.** With `group_by: mrn`, no stay was reversed and every interval matched the source exactly. The template tests passed 64 of 64 both before and after, so they cannot detect this defect. On 200,000 rows with the native companion, the run took 77 seconds before the change and 78 seconds after, on the same route.

**Options**

| Option | Benefit | Cost |
| --- | --- | --- |
| A. Add `group_by: mrn` to the template | Small change; intervals become exact | Needs a patient ID column; some native routes decline `group_by`; still not Safe Harbor |
| B. Reduce dates to the year and group ages of 90 or older | Matches the date rule | Loses length of stay and season |
| C. Ship both: a Safe Harbor template and a longitudinal one | Each name says what it does | Two templates to maintain |

Recommended: A now, together with a corrected header. Then discuss C. `group_by` is refused with `when`, in nested columns and on foreign key columns, so check multi-table designs before choosing. The other templates and disguises that use `date_shift` need the same review.

**Done when**

- [ ] A test with several dates per patient asserts that every interval is unchanged.
- [ ] A birth year that indicates an age over 89 is grouped, or the template no longer claims Safe Harbor.
- [ ] The template comment, the docstring and `docs/strategies.md` describe `group_by` correctly.

## Finding 2: `decoy init` treats 5-digit numbers as ZIP codes

The generated pipeline cut a unique 5-digit `order_id` to three digits, so 2,000 distinct IDs became 20. The run exited 0.

| Source column | Chosen strategy | Distinct before | Distinct after |
| --- | --- | --- | --- |
| `order_id`, 5 digits | truncate, as ZIP | 2,000 | 20 |
| `order_id`, 9000 to 10999 | truncate, as ZIP | 2,000 | 110 |
| `salary`, 30,000 to 99,999 | truncate, as ZIP | 1,973 | 660 |
| `price_cents`, up to 5 digits | truncate, as ZIP | 1,978 | 795 |
| `order_id`, 4 or 6 to 11 digits | hash, as a key | 2,000 | 2,000 |

**Cause.** Three rules combine:

- The ZIP pattern matches any standalone 5-digit number (`detection/_patterns.py`), and content alone is enough for high confidence, with no help from the column name.
- `infer_starter_strategy` checks detectors before it checks for a likely key (`profiling/_starter_inference.py`), so the key rule never runs.
- The post-scan records the distinct counts but does not compare them. For the 110-value case it reported 0 warnings and "output differs from source as expected".

**Reproduce.** Create a CSV with an `order_id` column counting up from 10000. Run `decoy init FILE --has-header --output p.yaml` and read the strategy chosen for that column.

**Tested change.** A prototype ignored the ZIP match on integer columns whose name does not suggest a ZIP. All the ID, salary and price columns above moved to `hash`, and `postal_code` was still recognised. In 20 related test files, 998 tests passed and one failed: `test_the_port_keeps_no_detector_table`. That test keeps detector names out of the starter module, so the real fix belongs in the detector or its descriptor.

**Options**

| Option | Benefit | Cost |
| --- | --- | --- |
| A. Lower ZIP confidence for integers without a name hint | Fixes the cause; also improves `decoy scan` | A real ZIP column with an unusual name is no longer labelled; the starter would hash or redact it, not expose it |
| B. Check for a likely key before weak detectors | Protects every key from similar errors | Must not override strong matches, such as SSNs |
| C. Warn when a unique column loses uniqueness | Catches any cause, including hand-written pipelines | Detects the problem but does not prevent it |

Recommended: A and C. A fixes this case, and C covers the next detector that misfires.

**Done when**

- [ ] Unique IDs of 3 to 11 digits stay unique through `init` and `run`, or the run warns.
- [ ] A numeric column with no ZIP hint in its name is not truncated as a ZIP.
- [ ] `zip` and `postal_code` columns are still recognised.

## Finding 3: the leak check does not surface raw SSNs

A column named `ssn`, full of SSNs and set to `passthrough`, passed validation and ran with exit code 0 and no warning. Passthrough can be a legitimate choice, but a masking tool should make the user confirm it.

| Pipeline | Exit code | Post-scan summary |
| --- | --- | --- |
| SSNs hashed | 0 | 1 warning, 0 fail |
| SSNs passed through | 0 | 1 warning, 0 fail |
| Names and notes containing SSNs passed through | 0 | 1 warning, 0 fail |

In all three runs the one warning was about the diagnosis column. The JSON report did record the raw SSN column, at severity `info`. For the notes column, the regex post-scan recorded no residual finding at all.

**Cause.**

- `_classify` in `verification/postmask/residual_pii.py` grades any passthrough hit as `info`. Its docstring says `warning`.
- This was deliberate. Change M12 treated passthrough as an explicit operator decision, and `test_postmask_batch_b.py` asserts `info`.
- Post-scan is off unless the pipeline sets `post_scan: {integrity: true}`. A roadmap decision of 2026-11-05 lists "post-scan integrity on every route" as standard. The team should confirm whether that meant on by default.
- The PII detectors judge whole columns, so sensitive values in part of a free-text column can be missed.

**Tested change.** Changing `info` to `warning` broke 5 of 1,247 tests in `tests/unit/detection_verification`. All 5 are listed at the end of this finding. The unmodified code passed all 1,247.

**Options**

| Option | Benefit | Cost |
| --- | --- | --- |
| A. Grade passthrough hits as `warning` | One-word change plus 5 tests | Noise where passthrough is intended |
| B. Fail on direct identifiers unless the column records an acknowledgement | A leak cannot pass unnoticed, and the evidence shows who accepted it | New config key; breaks some existing pipelines |
| C. Run post-scan by default | Every user gets the check | Slower, see below |
| D. Name passthrough columns in the run summary | Cheap and always visible | Easy to ignore |

Post-scan is not free. On one million rows, one native run took 16 seconds and 1.0 GB without it, and 51 seconds and 2.1 GB with it. The run summary says the streaming sink was not used because of the post-scan. A sampled check by default, with a full check on request, may be the right middle ground.

Recommended: A and D now, then B as a design discussion before the config format is frozen.

**Done when**

- [ ] The three pipelines above give three visibly different summaries.
- [ ] A raw direct identifier cannot reach a target without a warning or a recorded acknowledgement.
- [ ] A free-text column with SSNs in a third of its rows is reported.

**Tests that change with option A**

- `test_a_proven_passthrough_in_a_sibling_table_stays_quiet`
- `test_passthrough_with_detector_hit_classifies_as_info`
- `test_passthrough_never_compared`
- `test_platform_call_with_no_detectors_is_byte_equal_to_the_base`
- `test_regex_only_pipeline_report_is_byte_equal_to_the_base`

## Finding 4: starter output often does not fit the source schema

The pipeline that `decoy init` writes is cautious about privacy, which is right, but its output often cannot be loaded into a copy of the source database.

| Column | Result | Consequence |
| --- | --- | --- |
| Salary, integer (30,000 to 250,000) | 64-character hash | Does not load into a numeric column |
| Order amount, decimal | `REDACTED` | Does not load; totals cannot be tested |
| State, 2 letters | `REDACTED` | Too long, and all values are the same |
| SSN | 64-character hash | Too long for a typical SSN column |
| Email, 2,000 unique | About 1,815 unique | Breaks a unique constraint |
| ICD-10 code | First 3 characters | `I10` and `B20` do not change; 50.55% of cells were identical |

`B20` is the code for HIV disease, so the last row is a privacy question as well as a usability one. The starter's stored review note says truncating ICD-10 codes "matches HIPAA Safe Harbor". The Safe Harbor identifier list has no rule about diagnosis codes, so that note should be removed. A similar note for ZIP codes is incomplete: three digits are allowed only where the area holds more than 20,000 people, and otherwise the value must be 000.

**Options**

| Option | Benefit | Cost |
| --- | --- | --- |
| A. Choose format-keeping defaults: `fpe` for numeric keys and SSNs | Output loads into the same schema | `fpe` is reversible with the key, so the security trade-off needs review |
| B. Add a starter profile choice, such as `--for test-data` or `--for sharing` | Makes the trade-off explicit | One more decision for a new user |
| C. Keep the defaults and print which columns will change type or lose uniqueness | Small and honest | The user still edits by hand |

Recommended: C for 0.1.0, then B once real users say which case they have.

**Done when**

- [ ] `init` or `validate` lists columns whose output type or length will change.
- [ ] A unique column masked with `faker` keeps its uniqueness, or the user is warned.
- [ ] The ICD-10 and ZIP review notes match the regulation.

## Finding 5: no outside user has run the product

Decoy cannot be installed by the public yet, so findings 1 to 4 had no chance to surface through use. `https://trydecoy.com/cli/install.sh` returned 404 on 2026-12-27, and the only GitHub release in the CLI and engine repos is `native-v0.2.0`.

The release pipeline itself is not the problem. The latest `release` run failed with `publish_prerelease_refused`, which the runbook lists as the expected result of the 0.1.0rc1 rehearsal. The roadmap shows 9 of 66 release rows still open.

**Options**

- Give a private build to 5 to 10 people who will each mask one of their own datasets, then watch where they stop.
- Publish 0.1.0 as planned after findings 1 to 3, and pause new features until the first feedback arrives.

**Done when**

- [ ] At least 5 people outside the team have completed `init`, `validate` and `run` on their own data.
- [ ] Their problems are ranked above the existing 1.x backlog.

## Finding 6: the engine is large and has many execution routes

Each masking strategy may need to behave the same on several routes: full-frame, sequential, chunked and out-of-core, each with Python and native variants. Every strategy change therefore costs several implementations and parity tests.

| Measure | Engine | CLI |
| --- | --- | --- |
| Source lines (Python) | 267,000 | 72,000 |
| Test lines | 706,000 | 236,000 |
| Functions over 100 lines | 152 | 42 |
| Functions with more than 12 parameters | 55 | 7 |

`execution/` holds 90,000 of the engine's lines. `run_pipeline` takes 39 parameters and `build_run_context` takes 45.

The routes do deliver. On one million rows the native run took 16 seconds and the Python run 53 seconds, with byte-identical output. The question is which routes earn their upkeep, not whether the work was sound.

**Options**

| Option | Benefit | Cost |
| --- | --- | --- |
| A. Record which routes real runs use, then retire the unused ones | Decision based on evidence | Needs users first |
| B. Group long parameter lists into a few typed objects | Safer changes; little behaviour risk | Wide but mechanical edits |
| C. Freeze new routes until 1.0 | Stops growth at once | Some performance work waits |

Recommended: C now, B as code is touched, A after launch. The roadmap row ROUTE-RULES already proposes part of B.

## Finding 7: process and documentation outweigh the product

The CLI and engine repos hold about 2.5 million words of Markdown, and the engine changelog alone is 1 MB. Nobody can keep that much text correct, and wrong text misleads people and coding agents alike.

Finding 1 shows the effect: the template comment, the docstring and the options list disagree. Another example is `release-gates.md`, which names Faker 40.23.0 while the engine pins 40.54.0.

- 55 pull requests are open across the two repos, the oldest from October.
- The 30 most recently merged pull requests, 15 in each repo, have no review recorded on GitHub. The working rules describe reviews, so they may happen elsewhere, but the evidence is not attached to the change.
- The CLI `main` branch is not protected. The engine's is.

**Options**

- Move finished plans and records out of the main tree, and keep one current page per topic.
- Close or label every pull request older than 30 days.
- Protect CLI `main`, and record the review on each pull request.
- For changes to masking output, require a person to look at before and after data.

**Done when**

- [ ] Open pull requests are fewer than 15, and each has an owner.
- [ ] CLI `main` is protected and merges show who reviewed them.
- [ ] A new contributor can find the current rule for a strategy in one place.

## Finding 8: work is far ahead of need

Two areas cost upkeep today without serving a user.

- **Private fits.** `decoy fit --epsilon` refuses on every CLI install, because no package set is certified for Python 3.12. The docs say so plainly. Either certify the bundle for 0.1.0 or hide the option until it works.
- **Platform.** It is parked until after the CLI ships, and it drifts further from the engine with each release ([platform-v1.md](../roadmap/platform-v1.md), row PA-1).

For the platform, the options are to archive the repo until restart, or to keep it and limit work to security updates. Recommended: archive it if nothing is deployed from it. The team should confirm that first.

**Done when**

- [ ] `decoy fit --epsilon` works in the bundle, or is not offered.
- [ ] The platform repo is archived, or has someone responsible for its security updates.

## Test strategy: add outcome tests, then prune

Deleting the tests and starting again is not recommended. The existing suites protect behaviour that is hard to rebuild, such as identical output on every route. A smaller set of input and output tests, added first, would catch what they miss and show which old tests are safe to remove.

### What the current tests miss

Two existing tests ran the code behind findings 1 and 3 and passed:

- **Dates.** `test_hipaa_semantics` has admission and discharge dates in its sample data. It checks that the masked values are still dates, not that they are still in order.
- **Passthrough.** `test_passthrough_with_detector_hit_classifies_as_info` requires the behaviour that hides a raw SSN column.

### Why intent should not come from the code

Writing tests against inputs and outputs is the right idea. Reading the intention from the class is the risk, because the code can state the wrong intention. The HIPAA template comment says intervals are kept, and `_classify` has a docstring that contradicts its own return value.

Take intent from what the user was promised: the docs, the regulation, the source schema, and common sense about the data. Someone who has not read the implementation is a good author for these tests.

### Why not start from scratch

- The engine has about 29,000 test functions and the CLI about 10,300. Many record a past bug that the code alone will not reveal.
- During a rewrite there is no safety net, just before a first release.
- New tests derived from current code would lock in current defects.

The concern behind the idea is fair. By a text search, about 1,630 of 2,300 engine test files and 500 of 840 CLI test files use private modules or names. Those tests make refactoring expensive.

### Outcome tests to add first

Each runs the real CLI on a realistic file and checks only the output.

| Promise to the user | Check | Finding |
| --- | --- | --- |
| Dates stay in order | Every interval for one patient is unchanged | 1 |
| Keys stay keys | A unique column is unique after masking | 2, 4 |
| Joins still work | Every child key exists in the masked parent | No defect: 2,000 of 2,000 matched |
| Sensitive values are gone | No source SSN, email or name appears anywhere in the output | 3 |
| Output loads | Masked rows insert into a database with the source schema | 4 |
| Problems are visible | Each planted defect changes the summary or exit code | 3 |

The engine's `testflight/` suite is a good home for some of these. It already runs realistic multi-table jobs, but it is run by hand and does not check date intervals. The checks for findings 1 to 3 should run on every pull request.

### How to prune safely

1. Add the outcome tests and confirm that they fail on today's defects.
2. Pick one module and measure its mutation score, which is the share of deliberately introduced bugs that the tests catch. `scripts/tq_mutate.py` in the engine is a starting point.
3. Remove tests that only repeat the implementation, and measure again.
4. Keep the removal if the score holds. Restore the tests if it drops.
5. Move to the next module, starting with those that change most often.

This fits the team testing rules, which ask for observable behaviour and measured test strength. Their rule to delete only obsolete tests would need a small addition to allow step 3.

## Order of work

1. Reproduce findings 1 to 3 and agree or disagree with the evidence.
2. Write the outcome tests for those findings and see them fail.
3. Make the recommended fixes and see the tests pass.
4. Decide the questions below, then ship to a small group of real users.
5. Use their feedback to rank findings 4 and 6 to 8.

## Decisions for the team

- Should a raw direct identifier stop a run, warn, or need a recorded acknowledgement?
- Should post-scan be on by default, given its cost? Is a sampled check enough?
- Should Decoy ship a template that claims Safe Harbor, and who reviews that claim?
- Is the main starter user building test data or sharing data outside the company?
- Is anything deployed from the platform repo, and can it be archived?
- Who owns each of findings 1 to 4?

## Appendix: reproduction script

This script reproduces findings 1 to 3 after the setup above. Run it in an empty folder. It writes only made-up data.

```python
import csv, datetime as dt, glob, json, random, subprocess
from pathlib import Path

random.seed(1)
N = 2000


def decoy(*args):
    done = subprocess.run(["decoy", *args], capture_output=True, text=True, stdin=subprocess.DEVNULL)
    assert done.returncode == 0, done.stderr


def write(path, rows):
    with open(path, "w", newline="") as f:
        out = csv.DictWriter(f, rows[0])
        out.writeheader()
        out.writerows(rows)


def masked(name):
    return list(csv.DictReader(open(glob.glob(f"out/{name}/current/*.csv")[0])))


def days(row):
    start, end = (dt.date.fromisoformat(row[c]) for c in ("admission_date", "discharge_date"))
    return (end - start).days


# Finding 1: the template as shipped, then with group_by.
template = subprocess.run(
    ["decoy", "show", "template", "hipaa", "--yaml"], capture_output=True, text=True, check=True
).stdout
columns = [x.split("name:")[1].strip() for x in template.splitlines() if x.startswith("      - name:")]
stays = []
for i in range(N):
    start = dt.date(2023, 1, 1) + dt.timedelta(random.randint(0, 360))
    row = dict.fromkeys(columns, "X1234567")
    row.update(zip="60601", dob=f"{random.randint(1925, 2000)}-03-04", ssn=str(100000000 + i))
    row.update(mrn=f"MRN{i:07}", admission_date=start)
    row.update(discharge_date=start + dt.timedelta(random.randint(1, 6)))
    stays.append(row)
write("patients.csv", stays)
Path("shipped.yaml").write_text(template)
first = "          min_days: -30\n"
Path("grouped.yaml").write_text(template.replace(first, "          group_by: mrn\n" + first))
for name in ("shipped", "grouped"):
    decoy("run", f"{name}.yaml", "--no-native")
    reversed_stays = sum(days(r) < 0 for r in masked(name))
    print(f"finding 1, {name}: {reversed_stays} of {N} stays reversed")

# Finding 2: a unique 5-digit key.
write("orders.csv", [{"order_id": 10000 + i} for i in range(N)])
decoy("init", "orders.csv", "--has-header", "--output", "orders.yaml")
decoy("run", "orders.yaml", "--no-native")
print(f"finding 2: {N} order ids became {len({r['order_id'] for r in masked('orders')})}")

# Finding 3: raw SSNs with post-scan on.
ssns = [f"{random.randint(100, 665)}-{random.randint(10, 99)}-{random.randint(1000, 9999)}" for _ in range(N)]
write("people.csv", [{"ssn": s} for s in ssns])
Path("people.yaml").write_text("""version: 2
global_settings: {mask_secret_ref: "env:DECOY_MASK_SECRET"}
sources:
  people: {type: file, format: csv, path: people.csv, has_header: true}
tables:
  - name: people
    columns:
      - {name: ssn, strategy: passthrough}
targets:
  people: {type: file, format: csv, path: people.masked.csv}
post_scan: {integrity: true}
""")
decoy("run", "people.yaml", "--no-native")
report = json.loads(Path(glob.glob("out/people/current/*.post-scan.json")[0]).read_text())
unchanged = sum(r["ssn"] == s for r, s in zip(masked("people"), ssns))
print(f"finding 3: exit 0, {unchanged} raw SSNs, {report['warning_count']} warnings, {report['fail_count']} fails")
```

Expected output, with a random mask secret (the first number varies a little with the secret):

```text
finding 1, shipped: 902 of 2000 stays reversed
finding 1, grouped: 0 of 2000 stays reversed
finding 2: 2000 order ids became 20
finding 3: exit 0, 2000 raw SSNs, 0 warnings, 0 fails
```

## Sources

Code links point to the commits that were reviewed. Counts, timings and test results without a link were measured during this review.

| Finding | Source | What it shows |
| --- | --- | --- |
| 1 | [`hipaa.yaml` L88](https://github.com/decoy-data/decoy/blob/2e4fad6/src/decoy/templates/hipaa.yaml#L88) | The comment that says intervals stay plausible, and `date_shift` without `group_by` |
| 1 | [`_date_shift.py` L23](https://github.com/decoy-data/decoy-engine/blob/297d297/src/decoy_engine/execution/_strategies/_date_shift.py#L23) | `group_by`, its purpose, and the date-shift guidance citation |
| 1 | [45 CFR 164.514](https://www.law.cornell.edu/cfr/text/45/164.514), paragraph (b)(2)(i)(C) | Dates except year, and ages over 89. Read on the Cornell copy, which notes an amendment of 2026-11-19 that was not checked |
| 1 | [`test_bundled_templates_e2e.py` L215](https://github.com/decoy-data/decoy/blob/2e4fad6/tests/e2e/test_bundled_templates_e2e.py#L215) | The template test checks that dates parse, not their order |
| 2 | [`_patterns.py` L32](https://github.com/decoy-data/decoy-engine/blob/297d297/src/decoy_engine/detection/_patterns.py#L32) | The ZIP pattern |
| 2 | [`_starter_inference.py` L166](https://github.com/decoy-data/decoy-engine/blob/297d297/src/decoy_engine/profiling/_starter_inference.py#L166) | Detectors are checked before likely keys |
| 2 | [`policy_validation.py` L224](https://github.com/decoy-data/decoy-engine/blob/297d297/src/decoy_engine/verification/postmask/policy_validation.py#L224) | The message given when distinct values collapse |
| 3 | [`residual_pii.py` L387](https://github.com/decoy-data/decoy-engine/blob/297d297/src/decoy_engine/verification/postmask/residual_pii.py#L387) | `_classify`: the docstring says warning, the code returns info |
| 3 | [`test_postmask_batch_b.py` L206](https://github.com/decoy-data/decoy-engine/blob/297d297/tests/unit/detection_verification/test_postmask_batch_b.py#L206) | The test that requires info |
| 3 | [`_post_scan.py` L93](https://github.com/decoy-data/decoy-engine/blob/297d297/src/decoy_engine/config/_post_scan.py#L93) | Post-scan integrity is off by default |
| 3 | [decisions.md](../roadmap/decisions.md), 2026-11-05 night | Post-scan integrity listed as standard |
| 4 | [`recommendations.py` L206](https://github.com/decoy-data/decoy-engine/blob/297d297/src/decoy_engine/profiling/recommendations.py#L206) and [L307](https://github.com/decoy-data/decoy-engine/blob/297d297/src/decoy_engine/profiling/recommendations.py#L307) | The ZIP and ICD-10 starter rules and their Safe Harbor notes |
| 4 | [45 CFR 164.514](https://www.law.cornell.edu/cfr/text/45/164.514), paragraph (b)(2)(i)(B) | The three-digit ZIP rule and the 20,000 people limit |
| 5 | [runbook.md](../release/runbook.md) | `publish_prerelease_refused` is the expected rehearsal result |
| 5 | [ROADMAP.md](../ROADMAP.md), section 4 | 9 of 66 release rows open |
| 6 | [`_pipeline.py` L112](https://github.com/decoy-data/decoy-engine/blob/297d297/src/decoy_engine/execution/_pipeline.py#L112) and [`_pipeline_context.py` L174](https://github.com/decoy-data/decoy-engine/blob/297d297/src/decoy_engine/execution/_pipeline_context.py#L174) | The 39 and 45 parameter functions |
| 6 | [`execution-backends.md`](https://github.com/decoy-data/decoy-engine/blob/297d297/docs/execution-backends.md) | The routes and what runs on each |
| 7 | [release-gates.md](../roadmap/release-gates.md) and the engine's [`pyproject.toml` L69](https://github.com/decoy-data/decoy-engine/blob/297d297/pyproject.toml#L69) | The two Faker versions |
| 8 | [CLI #750](https://github.com/decoy-data/decoy/pull/750) | Private fits refuse on every install |
| Tests | [`acceptance-test-flight.md`](https://github.com/decoy-data/decoy-engine/blob/297d297/docs/acceptance-test-flight.md) and [`tq_mutate.py`](https://github.com/decoy-data/decoy-engine/blob/297d297/scripts/tq_mutate.py) | The realistic job suite and the mutation tool |

The HHS de-identification guidance page refused automated access, so nothing here relies on it.
