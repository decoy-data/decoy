# 5. Reading fidelity reports

Status: current

[Back to the guide index](README.md)

What the numbers from `decoy report fidelity` and `decoy run --fidelity` mean.

## The first line

```text
REPORT ONLY (no threshold violations) grade B  overall_score 0.938
```

| Part | Meaning |
|---|---|
| `REPORT ONLY` | The default `report` mode. Thresholds are recorded and not enforced, whatever the score. With violations the line reads `REPORT ONLY: N threshold violation(s) not enforced`. |
| `PASS` / `WARN` / `FAIL` | The policy verdict with `--mode warn` or `--mode fail`. |
| `grade` | A letter for the overall score. |
| `overall_score` | 0 to 1. 1 means the output's shape matches the source. |

So `REPORT ONLY` next to grade F is possible and is not a contradiction. It
means nothing was enforced. With no rules set, nothing can fail. Set `--mode` and
a threshold to make the verdict mean something
([page 2](02-check-shape-after-masking.md#make-the-check-fail-a-script)).

## Null rates

A column's score is its value score times a missing-value score, `1 - |source null share - output null share|`. The factor is 1 when the two shares match, so the value score stands alone. When any column's shares differ, the per-column table gains a `Nulls (source/output)` column that shows both, for example `13.8% / 0.0%`. With `--json`, read `missing_value_similarity` and `value_similarity` per column. A column that is all null on one side stays out of the grade but still shows its null rates.

## Grades

| Grade | Overall score |
|---|---|
| A | 0.95 and up |
| B | 0.85 to 0.95 |
| C | 0.70 to 0.85 |
| D | 0.50 to 0.70 |
| F | below 0.50 |
| unavailable | No columns could be compared |

## Is a high score good?

It depends on what you are doing.

| Job | Column | What you want |
|---|---|---|
| Masking | Kept on purpose (`passthrough`, `shuffle`) | High |
| Masking | Replaced on purpose (`faker`, `hash`, `redact`) | Low is expected |
| Generation | Statistical columns | High |
| Any | Sensitive identifiers | A high score is a warning sign, not a success |

The score measures similarity. It never measures privacy. A straight copy of
the source scores 1.0.

For masking jobs, the overall grade mixes columns you meant to keep with
columns you meant to destroy, so read the per-column table, not the grade.

## How each column type is scored

The report works out each column's type from the CSV, then compares a summary
of the source column with a summary of the output column.

| Column type | Compared by | In the JSON as |
|---|---|---|
| Number | Five percentiles | `quantile_rmse` |
| Category, true/false | The share of rows in each value, source against output | `tvd` |
| Date (when typed as a date) | The share of rows in each year | `tvd` |
| Free text (more than 30 distinct values) | Average text length only | `length_mean_diff` |

Things that follow from this:

- The numeric score compares five percentiles. It scales their differences by the
  source interquartile range, then by the 5th-to-95th percentile range or full
  range when needed. For a constant source, all five output percentiles must match
  to score 1.
- Category comparisons use up to 20 labels per side, and pair comparisons use up
  to 25 combinations, pooling the rest.
- When both columns are free text, the primary value score compares mean lengths.
  Real names replaced by fake names of similar length score high.
- The category score compares actual values. `CA` hashed to `9f2c...` shares no
  values with the source, so it scores near 0 even though the frequencies are
  intact.
- `decoy report fidelity` reads plain CSV and does not parse dates. Equal-length
  date strings can still score poorly when treated as categories.

### "Comparable: no"

A column is skipped, and left out of the overall score, when:

- It is empty on either side.
- Its type differs between source and output (a number column hashed to text).
- It exists on one side only.

## What the report misses

A good grade does not mean the data is right. The report compares a few numbers
per column, one column at a time:

| Fault in the output | What the report shows |
|---|---|
| Dates moved to other months | Nothing, when dates are compared as text of equal length |
| Names or notes replaced by other text of similar length, in a column with more than 30 distinct values | A high score |
| A link between two columns broken | Nothing, unless you name the pair with `--joint` |
| A change in the share of blanks of 10 points or less | A slightly lower score and no warning |

Other things to know:

- The default `report` mode exits 0 whatever it finds. A file with grade F
  still passes. Set `--mode` and a threshold to make it a check.
- The printed output shows scores and short warnings. The details are in the
  JSON.
- A number score looks at five percentiles. It does not see a change that leaves
  them alone, such as a few extreme values.

What to do:

- Look at `--json` or `--output`, and read `warnings` and `diagnostic`.
- Gate on structure as well as score:

  ```yaml
  mode: fail
  thresholds:
    diagnostic: {required: true}
    overall: {min: 0.90}
  ```

- Compare a few plain statistics yourself (mean, median, largest value, distinct
  count) for the columns that matter.

## Marginal, pairwise and overall

- **Marginal** means one column on its own. The marginal score is the average
  of the comparable columns.
- **Pairwise** scores a pair of columns you named with `--joint a,b`: how often
  each combination of values occurs.
- **Overall** is the average of the marginal and pairwise scores. With no
  `--joint`, it equals the marginal score.

Pairs are the only way to see whether relationships between columns survived.
Without `--joint`, a file can score A with every cross-column link broken.

## The JSON report

`--json` or `--output report.json` gives the full report. Useful fields:

| Field | Content |
|---|---|
| `overall_score`, `grade` | As printed |
| `marginal.columns[]` | Per column: `similarity`, `method`, `comparable`, `extra_metrics`, `value_similarity`, `missing_value_similarity` |
| `pairwise` | Per-pair scores |
| `diagnostic` | Structural checks: missing columns, row count, type changes |
| `warnings` | For example `column_survival` listing columns missing from the output |
| `omissions` | Columns left out of the score, with a reason |
| `shape_fidelity` | A second scoring that ignores what the values are and compares only the pattern of frequencies |
| `policy` | `verdict`, `mode`, `violations[]` |

`extra_metrics` holds two standard statistics alongside the main score:

- `ks_complement` for number columns (1 minus the largest gap between the two
  cumulative distributions).
- `chi_cramers_v` for category columns (1 minus Cramer's V from a chi-square
  comparison).

They are extra detail. They do not change the score or the grade.

`shape_fidelity` is the place to look for `hash`, `fpe` and `tokenize`
columns. It scores them high when the frequency pattern is intact, where the
main score reads near 0.

The report holds scores and counts only. It contains no values from your data.

## Exit codes

| Code | Meaning |
|---|---|
| 0 | Verdict pass, or warn without `--fail-on-warning` |
| 1 | Input errors such as an invalid mode or malformed CSV |
| 2 | Command-line usage errors, including a missing CSV argument path or using `--min-grade` and `--min-score` together |
| 4 | Verdict fail, or warn with `--fail-on-warning` |
