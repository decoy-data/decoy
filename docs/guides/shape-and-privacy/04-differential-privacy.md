# 4. Differential privacy

Status: current

[Back to the guide index](README.md)

A private version of [fit and generate](03-fit-and-generate.md). The snapshot
holds noisy counts instead of exact ones.

This CLI has no certified install for DP fitting. The example exits 3 and creates no
snapshot. Stop there unless you already have a compatible DP snapshot from a trusted
producer.

## The idea in plain terms

Published statistics can leak. If you know everyone in a table except one
person, an exact average tells you that person's value. Differential privacy
(DP) adds a small amount of random noise to each released number.

For a certified release, epsilon and delta bound how much adding or removing one row
can change the probabilities of released results. The budget covers the released
single-column summaries together. A person can contribute more than one row.

Two settings control it:

- **epsilon** is the privacy budget. Smaller means more noise and stronger
  privacy. Larger means more accuracy and weaker privacy.
- **delta** is a very small allowed chance that the guarantee does not hold.
  A common choice is one in a million.

## What is covered and what is not

| Covered | Not covered |
|---|---|
| Each number column's histogram | Links between columns |
| Each category column's value counts | `condition_on` and `--joint` |
| True/false columns | Date columns |
| The row count | Free-text columns |
| Rows generated only from a verified DP snapshot | Masked output, plain snapshots |

The budget does not protect relationships between columns, and none are kept.

## Before you start: the certified environment

A DP fit only runs on a software setup that the guarantee was tested against:
Linux on x86-64, the CPython the signed bundle ships, and an exact set of
package versions. You do not build this environment yourself, and a normal
`pip install decoy-cli` is never certified. No install is certified today (see
"Current state" below). On a setup that is not certified the fit refuses:

```text
error: DP fit is not available on this install: it runs only on a certified platform and package set.
  hint: run decoy fit without --epsilon for an exact snapshot (add --include-values to sample sensitive columns as categories; the file then holds real data). A DP release needs a certified install; see decoy explain differential-privacy.
```

The CLI requests the header and checks the request before fitting any rows. The
CSV reader may buffer and check bytes beyond the header. It then asks the engine
whether this install is certified. A bad `--epsilon`, `--delta` or `--numeric-bins`, or a
column name that is missing or undeclared, still gets its own error first. The
engine's code (`dp_stack_uncertified` or `dp_platform_uncertified`) prints under
`--verbose`, and `--json` carries it as `code`.

That is exit code 3.

Current state: the pinned engine has no certified row for this command-line
build yet. Until the release stamps that row, `decoy fit --epsilon` refuses on every install, the signed bundle
included: with `dp_stack_uncertified` on Linux x86-64 with glibc and CPython,
and with `dp_platform_uncertified` on any other platform. The steps below show
what a certified install will do.

Rules for DP fits:

- Do not add packages to the bundle's runtime. One extra package changes the
  fingerprint and the fit refuses again.
- Only the fit needs it. Generating from a DP snapshot does not.
- macOS, Windows and ARM are not certified. A certified install needs Linux
  x86-64.

## Step 1: run the DP fit

Every column you release must be declared with a type:

| Flag | For | Example |
|---|---|---|
| `--dp-number COL:LO:HI` | A number column, with its allowed range | `--dp-number amount:0:500` |
| `--dp-text COL` | A category column | `--dp-text state` |
| `--dp-flag COL` | A true/false column | `--dp-flag is_active` |

```bash
decoy fit customers.csv --has-header --epsilon 1.0 --delta 0.000001 \
    --dp-number amount:0:500 --dp-text state --dp-text tier --dp-flag is_active \
    --dp-allow-omit -o customers.dp.json
```

With the sample, the CLI reports four omitted columns and exits 3. A successful
certified fit would list the released columns and the requested epsilon and
delta. Its snapshot would contain a noisy row count. Keep the CLI summary private
because it includes the exact input row count.

Rules:

- `--epsilon` turns DP mode on. `--delta` is required with it and has no
  default.
- **Choose the number range yourself**, from general knowledge of the field
  ("order amounts are between 0 and 500"). Do not read the minimum and maximum
  off the data. Values outside the range are clamped to it.
- Columns you do not declare are an error, unless you pass `--dp-allow-omit`.
  Then they are left out and listed.
- `--joint` and `--parse-dates` cannot be used with `--epsilon`.
- `--numeric-bins N` sets the number of histogram buckets (default 10).

For a `--dp-flag` column the CLI trims whitespace and accepts `true` and `1` as
true, and `false` and `0` as false, ignoring case. Other tokens become null.

## Step 2: generate

Declare the privacy budget in the pipeline. This is a ceiling the run enforces.

```yaml
version: 2
global_settings:
  seed: 42
  dp:
    epsilon: 1.0
    delta: 0.000001
sources: {}
tables:
  - name: synthetic_dp
    row_count: 500
    generate_columns:
      - name: state
        type: statistical
        snapshot_file: customers.dp.json
      - name: tier
        type: statistical
        snapshot_file: customers.dp.json
      - name: amount
        type: statistical
        snapshot_file: customers.dp.json
      - name: is_active
        type: statistical
        snapshot_file: customers.dp.json
targets:
  synthetic_dp:
    type: file
    format: csv
    path: ./synthetic_dp.csv
```

```bash
decoy validate gen_dp.yaml
```

```bash
decoy run gen_dp.yaml
```

With a `dp:` block present, validation rejects:

- A snapshot that is not a DP release.
- `allow_real_categories: true`, `high_cardinality: true` or `condition_on` on
  a statistical column.
- Snapshots whose combined privacy cost is more than the ceiling. Using two
  different DP snapshots adds their costs. Using one snapshot for many columns
  counts once.

## Expect accuracy to depend on data size

Noise is roughly the same size whatever the row count, so it matters much more
on small data. The budget is also shared between all the released columns, so
more columns means more noise each.

A DP text release can contain actual category labels whose noisy counts cleared the
release threshold. Even a rare label can survive. Validation checks the declared budget
and snapshot metadata. The privacy claim requires a genuine release from a trusted
producer and applies to its stated row-level budget.

With very little data, a release can contain no values at all, and its row
count can be far from the truth. Such a snapshot fails at `decoy run` with
`statistical_stats_degenerate`. Open the snapshot and check that each category
column has entries under `top_values` before you build on it.

Columns from a DP snapshot are generated independently, so real relationships
between columns are not reproduced.

Practical guidance:

- Release fewer columns to give each one more of the budget.
- Keep the declared number range tight. A range far wider than the data wastes
  buckets.
- Many rare categories will disappear.

## What to tell an auditor

The privacy claim requires a genuine release from a trusted producer and applies
to its stated row-level budget. Neighbouring datasets differ by one added or
removed row. Noise and per-column accounting come from OpenDP; the total is
composed by Google's `dp_accounting`.

The CLI reads CSV cells as text and converts each cell according to its declared
DP type. The full statement and its limits are in `docs/what-we-cannot-prove.md`
in the `decoy-engine` repo.

The snapshot records how it was made: schema `dps-marginal/v3`, the epsilon
actually spent, the declared ranges, library versions and the environment
fingerprint.
