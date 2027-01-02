# 3. Fit and generate

Status: current

[Back to the guide index](README.md)

Make new rows that follow the shape of a real file. Three steps: fit, generate,
check.

This page covers the plain (exact) fit. It has no privacy guarantee. For the
private version see [page 4](04-differential-privacy.md).

## Step 1: fit a snapshot

`fit` takes the column names from row 1, so the CSV needs a header row and you
say that it has one with `--has-header`. The names become keys of the snapshot.
If the file has no header row, add one first: `--no-header` is refused.
`decoy init <file.csv> --preset generate` asks for `--has-header` too.

```bash
decoy fit customers.csv --has-header --parse-dates signup_date --joint state,tier
```

```text
OK customers.snapshot.json
  fitted on 500 of 500 rows; columns: customer_id (numeric), full_name (freetext), email
(freetext), state (categorical), tier (categorical), amount (numeric),
signup_date (datetime), is_active (categorical)
  joints captured: statextier
  5 sensitive column(s) withheld: customer_id, full_name, email, amount, signup_date (no cell
values kept; numbers reduced to one range, dates to years)
  hint: to sample these as categories, re-run with --include-values (the file then holds real
data). A DP release (--epsilon) needs a certified DP install; see decoy explain
differential-privacy.
```

`fit` treats a column as sensitive when a detector matches in it, when it looks
like personal data, or when nearly all its values are different. Without
`--include-values` it keeps no values of such a column. A withheld number column keeps one coarse range, so
generated amounts would spread evenly over that range (from about -1000 to 2000
here) and would not look like the source.

The sample data is made up, so this guide keeps its values:

```bash
decoy fit customers.csv --has-header --parse-dates signup_date --joint state,tier --include-values
```

```text
warning: customers.snapshot.json holds real values of 5 sensitive column(s): customer_id,
full_name, email, amount, signup_date. Do not share or commit it.
OK customers.snapshot.json
  fitted on 500 of 500 rows; columns: customer_id (numeric), full_name (freetext), email
(freetext), state (categorical), tier (categorical), amount (numeric),
signup_date (datetime), is_active (categorical)
  joints captured: statextier
```

With `--include-values`, retained categories and joint cells can contain a label seen only
once. Treat the snapshot as sensitive as the source. Without the
flag you can still generate the columns that are not withheld.

| Flag | Use |
|---|---|
| `--has-header` | Required. Row 1 holds the column names. |
| `-o, --output PATH` | Where to write the snapshot. Default is `<source>.snapshot.json`. |
| `--parse-dates COL` | Treat a column as dates. Repeatable. CSV has no types, so you must name date columns. |
| `--joint a,b` | Also record how two columns go together. Repeatable. Needed for `condition_on`. |
| `--joint-max-cells N` | Keep up to N combinations of each `--joint` pair (default 25, at most 1000). Needs `--joint`. Without `--include-values`, a cap above 25 works only when both columns are plain categories. See [Using `condition_on`](#using-condition_on). |
| `--rows N` | Fit on at most N rows. See [Large files](#large-files-the-row-limit). Not allowed with `--epsilon`. |
| `--numeric-bins N` | Bins for each number column, a whole number from 2 to 1000. Works for the plain fit and for `--epsilon`. A DP fit uses N as the bin count. |
| `--include-values` | Keep the real values of columns the profiler flags as sensitive. The file then holds real data. Not allowed with `--epsilon`. |
| `--preserve-date COL=YYYY-MM-DD` | Count one date of a date column exactly and keep it out of that column's range and year bins. Repeatable, also for several dates of one column. Needs `--include-values` and a column named in `--parse-dates`. Not allowed with `--epsilon`. See [Placeholder dates](#placeholder-dates). |

The source must be a CSV.

### Placeholder dates

A date column often holds a placeholder such as `9999-12-31` for "no end date". Year bins
cannot give back its exact count, and the placeholder would stretch the range of the real
dates. Declare it at fit time:

For this optional example, save the following made-up data as `visits.csv`. Use
`--include-values` only on this fixture.

```csv
end
2023-01-11
2023-02-11
9999-12-31
```

```bash
decoy fit visits.csv --has-header --parse-dates end --include-values --preserve-date end=9999-12-31
```

The snapshot records how many rows hold that date, and the range and year bins of `end` cover
the other dates only. Then declare the same date on the generate column:

```yaml
generate_columns:
  - name: end
    type: statistical
    snapshot_file: visits.snapshot.json
    preserve_values: ["9999-12-31"]
```

Generated rows hit the date at about the rate of the source. `preserve_values` must list
exactly the dates the fit counted, or the run stops. Repeat `--preserve-date` for more dates.
The declaration is split at the last `=`, so a column name may hold an `=`. A bad column or
date is refused without printing the argument, and no snapshot is written.

### Large files: the row limit

The default limit is 1,000,000 rows. Set a positive `--rows N` to override it. A limit at or above the file's row count uses every row. A bigger file is cut to a random sample, drawn from the whole file, never the first N. The summary and `--json` say how much was used:

```text
  fitted on 1,000,000 of 4,200,000 rows; columns: ...
```

`fit --json` carries `rows_used` and `rows_total`. A file at or under the limit uses every row and gives the same snapshot as before.

```bash
decoy fit customers.csv --has-header --rows 100000 -o sampled.snapshot.json
```

- The same file and the same limit give the same snapshot.
- The check for sensitive columns and the stored values both come from the sampled rows.
- A rare category that falls outside the sample is missing from the snapshot, and counts are for
  the sampled rows.
- To change the default for every run, set `fit.max_rows` in `$DECOY_HOME/settings.json` (default `~/.decoy/settings.json`), next to the `resources` section that `decoy setup` writes. `decoy setup` keeps the key:

  ```json
  {"schema_version": "1.0", "fit": {"max_rows": 250000}}
  ```

  `--rows` on a single run wins over the file. A value that is not a whole number of 1 or more is a usage error (exit 1).
- `--epsilon` never samples. A DP fit uses every row under its own budget rules, ignores `fit.max_rows`, and refuses `--rows`.

### What is in a snapshot

`fit` stores a summary per column. The kind of column decides what is stored.

| Column kind | When | What is stored |
|---|---|---|
| numeric | Number columns | Exact numbers with their counts when the snapshot holds an `exact_values` block (a plain fit can write one for a column with few different values). Otherwise percentiles and a range |
| categorical | Text columns with 30 or fewer distinct values, and true/false columns | The 20 most common values with exact counts, plus one "other" count |
| datetime | Columns named with `--parse-dates` | Date bounds and year counts |
| freetext | Text columns with more than 30 distinct values | Text length statistics only. No content. |
| joint | Pairs named with `--joint` | A table of how often each pair of values occurs |

Every column also records its null count, non-null count and distinct count. The `fit` summary adds `, N% null` after the kind of each column that has nulls, and `fit --json` carries a `null_rates` map (column to null share). Generation keeps the source null rate unless the column sets `null_probability`.

**The snapshot can still be sensitive.** Without `--include-values`, a fit withholds sensitive cell
values: the snapshot carries `value_policy: flagged-redacted/v2` and lists those
columns under `redacted_columns`, and `fit` prints their names, never their
values. Other text categories retain only eligible labels, up to the cap. With
`--include-values`, the snapshot has the raw value policy and can contain
sensitive cell values. A category column looks like this:

```json
"state": {
  "kind": "categorical",
  "stats": {
    "top_values": [
      {"value": "CA", "count": 216},
      {"value": "TX", "count": 117},
      {"value": "NY", "count": 99},
      {"value": "FL", "count": 45},
      {"value": "WA", "count": 23}
    ],
    "other_count": 0
  }
}
```

State codes are harmless. A column of 25 surnames or diagnosis codes is not.
Do not share a plain snapshot more widely than you would share the source.

Without `--include-values`, text labels and joint cells with fewer than ten rows
are folded away. A categorical column with no eligible label is withheld. Sampling
that withheld category fails validation
(`statistical_snapshot_values_redacted`). With `--include-values`, retained labels
and pair keys can contain text seen only once. A free-text column's own statistics
describe lengths and format, but its text can appear in a joint key.

A raw numeric summary can contain the observed minimum and maximum. Generation can
repeat stored values, interpolate between stored quantiles, or draw within
histogram bins. A raw date summary stores date bounds and year counts, plus exact
counts for declared placeholder dates. A default fit can merge sparse years into
ranges.

The kept labels are real values, so a category column needs
`allow_real_categories: true`. So does a number column whose snapshot holds an `exact_values` block. A plain fit can write
one for a column with few different values, but a column it flags as sensitive keeps none,
and it can drop rare values. `decoy fit` prints two lists after its summary when they have entries,
and returns them in `--json` under the names the snapshot has: `real_values_kept` lists the columns
that keep category labels, exact numbers, declared placeholder dates or joint cells, and
`allow_real_categories_needed` lists the columns that need the key. The smallest and largest value
of a raw snapshot are not part of the first list; `decoy init
--preset generate` names the columns that need the key in its notice. A number column fitted as
a range of quantiles needs nothing.

A withheld free-text column still generates. Its snapshot entry holds length
statistics only, so `decoy run` writes filler text of those lengths.

A DP text release can contain actual category labels whose noisy counts cleared the
release threshold. Even a rare label can survive. Validation checks the declared budget
and snapshot metadata. The privacy claim requires a genuine release from a trusted
producer and applies to its stated row-level budget. A DP fit needs a certified install; see
`decoy explain differential-privacy`.

## Step 2: generate from the snapshot

`gen.yaml`:

```yaml
version: 2
global_settings:
  seed: 42
sources: {}
tables:
  - name: synthetic
    row_count: 500
    generate_columns:
      - name: customer_id
        type: sequence
        start: 1
        step: 1
      - name: full_name
        type: faker
        faker_type: name
      - name: state
        type: statistical
        snapshot_file: customers.snapshot.json
        allow_real_categories: true
      - name: tier
        type: statistical
        snapshot_file: customers.snapshot.json
        allow_real_categories: true
        condition_on: state
      - name: amount
        type: statistical
        snapshot_file: customers.snapshot.json
      - name: signup_date
        type: statistical
        snapshot_file: customers.snapshot.json
targets:
  synthetic:
    type: file
    format: csv
    path: ./synthetic.csv
```

```bash
decoy validate gen.yaml
```

```bash
decoy run gen.yaml --out-dir output
```

`--out-dir output` writes the file to `output/synthetic.csv`. Without the flag, each run writes
to a new folder under `out/gen/`.

```text
"customer_id","full_name","state","tier","amount","signup_date"
1,"Amanda Simmons","TX","gold",24.87,2023-10-01
2,"Sharon Taylor","NY","bronze",8.65,2021-10-14
```

### Options for a `type: statistical` column

| Key | Meaning |
|---|---|
| `snapshot_file` | Required. Path to the snapshot. |
| `source_column` | The snapshot column to sample from. Defaults to the column's own `name`. Set it when the generated name differs from the snapshot name. |
| `allow_real_categories: true` | Required for a category column, and for a number column that keeps its exact numbers, from a plain snapshot. You are confirming that real values will appear in the output. |
| `condition_on: other_col` | Pick this column's value based on another generated column. The pair must have been fitted with `--joint`. |
| `null_probability` | Share of rows set to blank. With a snapshot that records cell formats it replaces the fitted blank rate; it is never added on top. See [blanks](#blanks). |
| `other_mode` | What to do with the "other" count: `redistribute` (default, spread it over the top values) or `emit` (output the placeholder `__other__`). |

You can mix statistical columns with any other generate type (`faker`,
`sequence`, `categorical`, `formula`) in the same table.

### How values are drawn

| Kind | Method |
|---|---|
| numeric | Repeats stored values, interpolates between stored quantiles, or draws within histogram bins. The result is rounded to the source's decimal places. |
| categorical | Weighted draw from the stored values. |
| datetime | Pick a year by its count, then a moment in that year, cut to the source resolution, so a date-only source gives dates. |
| freetext | Pick a length from the length histogram and fill it with lorem ipsum words, or with digits when the source values are all digits. |
| with `condition_on` | Draw from the row of the pair table that matches the parent value. If the parent value was never seen, fall back to the column's own distribution. |

Output is reproducible: the same seed and the same snapshot give the same file.
Each column draws on its own, so two columns with the same settings do not move
together.

### Blanks

A snapshot records the share of empty cells in each column, and generation
reproduces it: a column with 10% or 90% blanks comes out close to that share.

`null_probability` on a column replaces the fitted rate. It is not added on
top: `0` turns blanks off and `0.1` gives about 10%, whatever the source had.

## Formulas read numbers as numbers

A `formula` column lists the columns it reads under `references`. It sees each one as that
column's own type. A `sequence`, an int or float `faker` column and a numeric column with blanks
arrive as numbers, so `round(a / 3)` over a sequence gives `0, 1, 1, 1, 2`. Adding a formula
never changes the type of the column it reads in the output.

```yaml
      - name: order_code
        type: formula
        formula: "f'ORD-{customer_id:05d}'"
        references: [customer_id]
```

Two rules keep a formula from writing wrong cells:

- A formula that uses a number as text is refused at `decoy validate` and `decoy run` with
  `generate_formula_number_used_as_text` (exit 1). Rewrite it as in the table below.
- A formula that raises on a row stops the run with `generate_formula_evaluation_failed`
  (exit 1) and writes no output. The message names the table, the column, the row index and a
  reason word, never a cell value. It used to write blanks with a warning.

A blank number reference gives a blank result.

| Before | After |
|---|---|
| `'ORD-' + id` | `'ORD-' + str(id)` or `f'ORD-{id}'` |
| `id.zfill(5)` | `str(id).zfill(5)` or `f'{id:05d}'` |
| `id[-4:]`, `len(id)` | `str(id)[-4:]`, `len(str(id))` |
| `id == '1'` | `id == 1` |

## Step 3: check the result

```bash
decoy report fidelity customers.csv output/synthetic.csv --generate --joint state,tier
```

```text
REPORT ONLY (no threshold violations) grade B  overall_score 0.938
           Marginal fidelity

 Column        Comparable   Similarity
 ─────────────────────────────────────
 amount        yes          0.925
 customer_id   yes          1.000
 full_name     yes          0.809
 signup_date   yes          1.000
 state         yes          0.966
 tier          yes          0.964

          Pairwise fidelity

 Joint        Comparable   Similarity
 ────────────────────────────────────
 statextier   yes          0.932

Warnings: 1
   column_survival (added_columns, missing_columns)
OK no policy violations.
```

`--generate` tells the report that row counts may differ. The warning is
expected here: the pipeline does not generate `email` or `is_active`.

## Using `condition_on`

`condition_on` makes one category column depend on another, so real
fitted combinations carry over.

1. Fit the pair: `decoy fit customers.csv --has-header --joint state,tier`.
2. Declare the parent column first, then put `condition_on: state` on the child.

When the fitted joint table has entries for the parent value, the generator draws
from those entries. Otherwise it draws from the child's overall distribution and
can produce a pair absent from the source. The sample's Florida rows have retained
entries and produce no gold tiers.

Rules:

- The child must be a category column, so 30 or fewer distinct values. One
  parent per column.
- The parent's generated `name` must equal its name in the snapshot. A renamed
  parent stops with `statistical_joint_missing`.
- **Only the 25 most common pairs are kept by default.** A parent value whose
  pairs all fall outside the kept ones is drawn from the child's overall
  counts instead. In a test with 12 parent values and 36 real pairs, three
  parents lost all their pairs and 256 of 6,000 rows had combinations that
  never occur in the source. `decoy fit` warns when the cap drops pairs (on
  stderr, and under `warnings` in `--json`), with the counts and the number to
  pass to `--joint-max-cells` to keep them. `decoy run` then warns in its
  summary, and under `warnings` in `run --json`, how many rows fell back.
  Neither warning names a value. Without `--include-values`, a raised cap still
  folds pairs held by fewer than 10 rows.
- **A raised cap needs plain categories.** Rare pairs can point at one
  person, so without `--include-values` a `--joint-max-cells` above 25 is
  refused (exit 1, `contingency_top_k_kind_unsupported`) when either column
  is a number, date, free text or high-cardinality column. A pair that
  touches a column the profiler flags as sensitive keeps no pairs at any
  cap without `--include-values`, and gets no cap warning.
- A parent value that was never in the fit also falls back to the child's
  overall counts, and the run warning counts those rows too.
- Not allowed with differential privacy.

## Check your source before you fit

The fit handles some data in ways that the fidelity report will not always
tell you (see [page 5](05-reading-fidelity-reports.md#what-the-report-misses)).
Measured on made-up columns:

| Source column | What happens | What to do |
|---|---|---|
| A number column with one extreme value | The extreme value is not reproduced. The rest keeps its shape: the median stayed at 100. | If a test needs an extreme case, add a made-up boundary value to a test fixture. |
| A heavily skewed number column | The median stayed at 19 and about 3% of rows stayed above 200. The longest tail is cut: the largest value was 754 against 1,734 in the source. | Check the tail if your tests depend on it. |
| A number column with a few fixed values (prices, ratings) | The same values come out, in about the same shares. The snapshot keeps them, so they are real source numbers. | Add `allow_real_categories: true` to the column, as `decoy fit` says. |
| A number column whose values are nearly all different (amounts, ids) | Withheld: values spread evenly over a coarse range. | `--include-values` if the file may hold real data. Otherwise generate it another way. |
| A column with blanks | The share of blanks is kept. | See [blanks](#blanks). |
| A date column | Ordinary dates are drawn from fitted year bins within the stored bounds. Declared placeholder dates can recur at their fitted rates. A column with 66% of its dates in January came out with 8%. | Generate dates another way if month or weekday matters. |
| Codes with leading zeros (zip, account numbers) | The generator can draw digits of the fitted length. A generated code can match a real ZIP or account number by chance. | If no real code may appear, generate from a reserved test range disjoint from the real codes. |
| A text category held by fewer than 10 rows | Without `--include-values`, folded into `other_count`, so it is not stored and not generated. | Use `--include-values` only if you must keep it. |
| Short free text | Stored as length only. Generated text is filler. | Generate the column another way if you need real-looking text. |

## What this method cannot do

- **Fine numeric detail.** Generation can repeat stored numeric values,
  interpolate between quantiles, or draw within histogram bins.
- **Date patterns.** Ordinary dates are drawn from fitted year bins within the
  stored bounds. Month, weekday and time-of-day patterns are not copied.
- **Free text content.** A free-text column summary keeps length and format. A
  raw joint key can contain the original text.
- **Links between columns** unless you fit the pair with `--joint` and use
  `condition_on`.
- **Rare text categories** beyond the top 20 are lumped into "other", as are those held by fewer than 10 rows without `--include-values`.
- **Table relationships.** To reproduce the distribution of children per parent,
  fit the child-side key with `--fanout COLUMN`, then use `distribution: fitted` on
  the generated reference column. The fan-out summary stores counts. The
  key column's ordinary statistics still follow the snapshot's value policy.
- **Uniqueness.** A fitted column repeats values. A `statistical` column takes no
  `unique` option. For distinct values use `unique: true` on a `faker`, `categorical`,
  `reference` or `sequence` column, or `unique_together` for a junction table (see
  `decoy explain unique`).
