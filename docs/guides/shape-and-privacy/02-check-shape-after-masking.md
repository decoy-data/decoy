# 2. Check shape after masking

Status: current

[Back to the guide index](README.md)

Masking changes values. Some strategies keep a column's shape, some change it
on purpose. This page shows what to expect and how to measure it.

## What each strategy does to a column's shape

| Strategy | Effect on the column's distribution |
|---|---|
| `passthrough` | Unchanged. |
| `shuffle` | Permutes non-null cells and keeps null positions. It can weaken a relationship while preserving the column's counts. |
| `hash`, `fpe`, `tokenize` | Values change, but each distinct input maps to one distinct output. The number of distinct values and their frequencies are kept. |
| `date_shift` | Each date moves by an offset inside the range you set. The overall shape is kept, shifted slightly. Set `date_format` to the format the dates use. |
| `bucketize`, `truncate`, `geo_generalize` | Many values collapse into fewer, coarser ones. |
| `bucket_perturb` | Moves a date within the configured calendar bucket. |
| `faker`, `categorical` without source weights | The source distribution is not carried over. |
| `redact` | Replaces the whole cell. |
| `text_redact` | Replaces detected spans and copies the remaining text. |
| `formula`, `derived`, `text_mask` | Depends on your configuration. |

A low score on a `faker`, `hash` or `redact` column is the strategy working as
intended. It is not a defect.

## Example pipeline

`mask.yaml`:

```yaml
version: 2
global_settings:
  seed: 42
  mask_secret_ref: env:DECOY_MASK_SECRET
sources:
  customers:
    type: file
    format: csv
    has_header: true
    path: ./customers.csv
tables:
  - name: customers
    columns:
      - name: customer_id
        strategy: hash
        namespace: customer_ids
      - name: full_name
        strategy: faker
        provider: person_name
      - name: email
        strategy: faker
        provider: person_email
      - name: state
        strategy: passthrough
      - name: tier
        strategy: shuffle
      - name: amount
        strategy: bucketize
        logical_type: decimal
        parse_format: {id: decimal/plain/v1, precision: 12, scale: 2}
        provider_config:
          width: 50
      - name: signup_date
        strategy: date_shift
        namespace: customer_dates
        provider_config:
          min_days: -30
          max_days: 30
          date_format: "%Y-%m-%d"
      - name: is_active
        strategy: passthrough
targets:
  customers:
    type: file
    format: csv
    path: ./masked.csv
```

`hash` and `date_shift` are keyed, so the run needs a mask secret:

```bash
export DECOY_MASK_SECRET=$(python -c "import secrets; print(secrets.token_hex(32))")
```

```bash
decoy validate mask.yaml
```

## Option A: a quick check during the run

```bash
decoy run mask.yaml --fidelity --out-dir output
```

`--out-dir output` writes the masked file to `output/masked.csv`, where the commands below read
it. Without the flag, each run writes to a new folder under `out/mask/`.

```text
Fidelity (quick inline check)

 Table       Grade   Overall score
 ─────────────────────────────────
 customers   C       0.827

  Note: a quick marginal check; a low grade does not fail the run. For the fuller post-hoc grade,
run decoy report fidelity .
```

- One line per masked table. Single columns only, no column pairs.
- It never changes the exit code.
- It is not available with `--chunked`.
- On a generate-only pipeline it prints that no mask-table report was produced.

## Option B: the full report after the run

```bash
decoy report fidelity customers.csv output/masked.csv --config mask.yaml
```

```text
REPORT ONLY: 1 threshold violation(s) not enforced (use --mode fail) grade B  overall_score 0.896
 Column        Comparable   Similarity
 ─────────────────────────────────────────
 amount        yes          0.527
 customer_id   no           n/a intended
 email         yes          0.957 intended
 full_name     yes          0.787 intended
 is_active     yes          1.000
 signup_date   yes          1.000
 state         yes          1.000
 tier          yes          1.000
Columns marked intended were masked with a strategy that replaces values, so a low score there is
expected.

Warnings: 1
   column customer_id: numeric in the source, freetext in the output
 Check          Column   Expected   Actual
 ─────────────────────────────────────────
 shape_column   email    0.8        0.738
```

How to read this result:

- `state`, `tier`, `is_active` score 1.000. Passthrough and shuffle keep the
  exact counts.
- `amount` scores low because `bucketize` groups the values.
- The one violation is `shape_column` on `email`. The email shape check compares
  the frequencies of text-length bins. The primary score compares mean lengths.
  Neither result tells you how many email addresses repeat.
- `customer_id` is "not comparable". The source column is a number and the
  hashed output is text, so there is nothing to compare. It is left out of the
  overall score.
- `full_name` and `email` are compared by text length only (see
  [page 5](05-reading-fidelity-reports.md#how-each-column-type-is-scored)).
  A high score here says the fake names are about as long as the real ones. It
  says nothing about whether real names leaked.
- `signup_date` scores 1.000 because this command reads both CSVs without date
  parsing, so the column is compared as text of equal length.

### Why the two grades differ

The inline check gave C (0.827) and the full report gave B (0.896) on the same
run. The inline check runs inside the engine on the loaded tables. The report
command re-reads both CSV files from disk and infers column types again, so a
column can be scored by a different method. Use the inline check as a smoke
test and `decoy report fidelity` as the number you keep.

### Tell the report what you intended

`--config mask.yaml` passes each column's strategy to the report, so expected
loss is not flagged as drift. With `--config`, selected strategies get default
value or shape thresholds. A policy can set a minimum for a named column with or
without `--config`.

### Check column pairs

Masking a column can weaken its link to another column.
Add `--joint` to score a pair:

```bash
decoy report fidelity customers.csv output/masked.csv --config mask.yaml --joint state,tier
```

The pair scored 0.850 in this run. Your mask secret can give a different result.

## Make the check fail a script

By default the command only reports, and exits 0. To gate on the result, set a
mode and a threshold.

```bash
decoy report fidelity customers.csv output/masked.csv --mode fail --min-score 0.99
```

```text
 Check     Column   Expected   Actual
 ──────────────────────────────────────
 overall   -        0.99       0.89592
```

This exits with code 4.

| Flag | Effect |
|---|---|
| `--mode report` (default) | Record only. Verdict is always pass. Exit 0. |
| `--mode warn` | Violations give a WARN verdict. Exit 0, or 4 with `--fail-on-warning`. |
| `--mode fail` | Violations give a FAIL verdict. Exit 4. |
| `--min-grade A\|B\|C\|D` | Minimum letter grade. Use this or `--min-score`, not both. |
| `--min-score 0.9` | Minimum overall score. |
| `--policy FILE` | A YAML or JSON policy file. Overrides the three flags above. |
| `--output FILE` | Write the full JSON report to disk. `--report-out` is the older spelling and still works. |
| `--json` | Print the full JSON report. |

### Policy file

```yaml
mode: fail
thresholds:
  overall:
    min: 0.90
  columns:
    amount: 0.99
```

```bash
decoy report fidelity customers.csv output/masked.csv --config mask.yaml --policy policy.yaml
```

```text
 Check          Column   Expected   Actual
 ───────────────────────────────────────────
 overall        -        0.9        0.89592
 column         amount   0.99       0.526719
 shape_column   email    0.8        0.738
```

Supported keys: `mode`, `thresholds.overall.min`, `thresholds.marginal.min`,
`thresholds.pairwise.min`, `thresholds.columns` (column name to minimum),
`thresholds.diagnostic.required`, and `strategy_expectations` (strategy name to
minimum).

Check the key names carefully. An unrecognized key is ignored. Other configured
checks can still fail.

## Limits

- `decoy report fidelity` reads CSV files only.
- It has no `--parse-dates` option. Date columns are compared as text.
- Masked output has no formal privacy guarantee, whatever the score.
