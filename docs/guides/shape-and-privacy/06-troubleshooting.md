# 6. Troubleshooting

Status: current

[Back to the guide index](README.md)

## Errors

`decoy run` ends with exit 1 when the input or the config is wrong, and it has delivered nothing.
It ends with exit 3 when the run itself failed. `decoy explain exit-codes` lists the others.
A broken CSV source is wrong input (exit 1). A damaged block of a Parquet file that is found
during the run ends with exit 3, and nothing is delivered.

### `DP fit is not available on this install` (exit 3)

The default text for `dp_stack_uncertified` and `dp_platform_uncertified`. The
engine code prints under `--verbose`, and `--json` carries it as `code`.
The CLI requests the header and checks the request before fitting any rows. The
CSV reader may buffer and check bytes beyond the header. To get a snapshot without
DP, run `decoy fit` without `--epsilon`.

### `dp_stack_uncertified` (exit 3)

The platform is right, but the package set is not certified for DP fits.
This CLI build has no certified install for DP fitting, including its signed bundle. See
[page 4](04-differential-privacy.md#before-you-start-the-certified-environment).
You cannot fix it by a reinstall.

### `dp_platform_uncertified`

The machine is not Linux x86-64 with glibc and CPython. A DP fit needs that
platform and a certified package set.

### `dp_source_changed`

The CSV changed between the header read and the data read, so the column names
no longer match the ones that were checked. Run the command again.

### `say whether the first row is a header`

`fit` takes the column names from row 1. Add `--has-header` to the command. If
the file has no header row, add one first: `--no-header` is refused. `decoy init
<file.csv> --preset generate` asks for the same flag.

### A CSV that `fit` cannot read

`could not read the source file as a CSV.` The text never repeats the parser's message,
because that message can quote a cell. Check the file's encoding and quoting.

`fit` reads the file by the rules of `decoy run`. For the causes below the text also
says which rule the file breaks, and `--json` gives its code. Any other cause has
the general text and no code. `decoy run` refuses the same causes and delivers no
output.

| Code | What to do |
|---|---|
| `csv_malformed` | The file cannot be read as CSV. If it starts with two byte order marks, save it again as UTF-8. |
| `source_file.column_count_mismatch` | A record has more fields than the header, or fewer. With more: extra fields that are all empty are accepted; otherwise put quotes around a value that holds a comma, or name every column in the header. With fewer: a cell may be missing in the middle of the row, and a row that leaves out empty cells at its end needs its commas (`2,bob@example.test,`). |
| `source_file.damaged_compressed` | A compressed file is damaged or cut short, or an archive holds more than one file. Make the file again. |
| `source_file.empty` | The file holds no data. Give it a header row and rows. |
| `source_file.lone_cr` | A carriage return stands alone in the file. Save the file with LF or CRLF line ends. |
| `source_file.not_utf8` | The file is not UTF-8 text. Save it as UTF-8. |
| `source_file.nul_byte` | The file holds a NUL byte. Export it again as text. |
| `source_file.unterminated_quote` | A quoted field has no closing quote. Add the quote. |

### `dp_columns_omitted`

```text
error: [dp_columns_omitted] 7 source column(s) not declared for the DP release.
```

Declare each column with `--dp-number`, `--dp-text` or `--dp-flag`, or pass
`--dp-allow-omit` to release only the declared ones.

### `dp_mode_not_selected`

A `--dp-*` flag was used without `--epsilon`. Add `--epsilon` and `--delta`, or
remove the DP flags for a plain fit.

### `dp_mode_delta_required`

`--epsilon` needs `--delta`. There is no default.

### `dp_budget_exceeded`

The snapshots this pipeline uses cost more privacy budget than
`global_settings.dp` allows. Raise the ceiling, use fewer DP snapshots, or
refit with a smaller epsilon (a new DP fit needs a certified install).

### `dp_snapshot_not_dp_fit`

The pipeline has a `dp:` block but a column points at a plain snapshot. Refit
that snapshot with `--epsilon` on a certified install, or remove the `dp:` block.

### `statistical_real_categories_not_allowed`

A category column is sampling from a plain snapshot. Either accept the
disclosure with `allow_real_categories: true` on that column, or use a DP
snapshot together with a `global_settings.dp` block.

A DP snapshot used without a `dp:` block gives this same error. Under a `dp:`
block, `allow_real_categories` itself is refused
(`dp_generate_allow_real_categories_unsupported`).

### `statistical_real_numbers_not_allowed`

A number column is sampling exact numbers from a plain snapshot. A plain fit can keep the numbers
of a column with few different values. The list `allow_real_categories_needed` that `decoy fit` prints (and returns in `--json`) says which columns need the key. Either accept the disclosure
with `allow_real_categories: true` on that column, or use a DP snapshot together with a
`global_settings.dp` block. The fit summary names the columns that keep real values.

### `statistical_snapshot_values_redacted`

A `statistical` category column, or a `condition_on` through it, points at a column the snapshot withheld. `decoy fit` flagged the column as sensitive, or the column had too few rows to keep any label held by 10 rows, so the snapshot kept no values. Fit on more rows, or re-run `decoy fit <source.csv> --has-header --include-values` (the file then holds real data), and set `allow_real_categories: true` on the column, or drop the column from the generate config. A DP release (`--epsilon`) needs a certified DP install.

### `statistical_snapshot_unreadable`

The `snapshot_file` path does not exist or is not valid JSON. A relative path
is read from the folder of the pipeline file, not from the folder you ran the
command in.

### "Unknown key `...` in table '...', column '...'"

A key is misspelled, or an option is at the wrong level. Options such as `width`,
`min_days`, `max_days` and `date_format` go under `provider_config:`.

## Surprising results

### `REPORT ONLY` next to a low grade

The default mode only records. See
[page 5](05-reading-fidelity-reports.md#the-first-line).

### A masked name or ID column scores near 0

Expected. The values were replaced. Pass `--config pipeline.yaml` so the report
knows the strategy.

### A masked name column scores high

Free text is compared by length only. It does not mean real names survived.

### A date column scores low after generation

The report compares dates as text, so output in another date format scores low.
Fit with `--parse-dates` for that column: the generated dates then keep the
source's resolution.

### `run --fidelity` and `report fidelity` give different grades

They read the data differently. Keep the `report fidelity` number.
See [page 2](02-check-shape-after-masking.md#why-the-two-grades-differ).

### `run --fidelity` prints nothing useful on a generate pipeline

The inline check covers masked tables only. Use
`decoy report fidelity SOURCE OUTPUT --generate`.

### Generated numbers look nothing like the source

The column was withheld as sensitive, so only a coarse range is stored. See
[page 3](03-fit-and-generate.md#step-1-fit-a-snapshot).

### Blanks in the source do not appear in generated data

Check that the column does not set `null_probability`: it replaces the fitted
rate. A snapshot made by an older version may carry no blank rate: fit again.
See [page 3](03-fit-and-generate.md#blanks).

### A good grade on output that is clearly wrong

The report has blind spots. See
[page 5](05-reading-fidelity-reports.md#what-the-report-misses).

### `condition_on` produced a combination that is not in the source

More than 25 distinct pairs were fitted and the rest were dropped, or the
parent value was not in the fit. `decoy run` warns with the number of rows. See
[page 3](03-fit-and-generate.md#using-condition_on).

### `statistical_joint_missing` when the pair was fitted

The parent column was renamed. `condition_on` needs the parent's generated
`name` to match its snapshot name.

### `statistical_stats_degenerate` at run after validate passed

A DP snapshot released no values for that column. See
[page 4](04-differential-privacy.md#expect-accuracy-to-depend-on-data-size).

### A DP fit does not start

On this CLI, a valid DP fit request exits 3 before fitting begins. See
[page 4](04-differential-privacy.md#before-you-start-the-certified-environment).

### A fidelity warning was configured but nothing was printed

`decoy run` prints a warning when a `statistical` column scores below
`global_settings.fidelity_warn_threshold`. A column whose values were withheld
is not scored, so a pipeline that holds only such columns warns about nothing.

### The DP output is missing categories

A DP text release can contain actual category labels whose noisy counts cleared the
release threshold. Even a rare label can survive. Validation checks the declared budget
and snapshot metadata. The privacy claim requires a genuine release from a trusted
producer and applies to its stated row-level budget. See
[page 4](04-differential-privacy.md#expect-accuracy-to-depend-on-data-size).

### The policy file has no effect

An unrecognized key is ignored silently. Check the key names on
[page 2](02-check-shape-after-masking.md#policy-file).

## Safe handling

| Artifact | Sensitivity |
|---|---|
| Plain snapshot (`*.snapshot.json`) | A default fit withholds sensitive cell values. It can still hold real labels and statistics of other columns. With `--include-values` it has the raw value policy: treat it as sensitive as the source. |
| DP snapshot | Can contain actual category labels whose noisy counts cleared the release threshold, even rare ones. The privacy claim requires a genuine release from a trusted producer and applies to its stated row-level budget. Columns you omitted are not in it. |
| Fidelity report JSON | Scores and counts only. No data values. |
| Masked output | Protected by the strategies you chose. No formal guarantee. |
| Mask secret | Keep it out of the pipeline file and out of version control. |

## More help

- `decoy fit --help`, `decoy report fidelity --help`
- `decoy explain differential-privacy`, `decoy explain keys`, `decoy explain exit-codes`
