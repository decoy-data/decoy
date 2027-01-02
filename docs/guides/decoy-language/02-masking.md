# 2. Masking

Status: current

A rule is one or more columns, a colon, a strategy, and optional words after it.

```decoy
decoy 1

pipeline {
  seed 7
  secret ref("env:DECOY_MASK_KEY")

  let shift = date_shift(min_days: -30, max_days: 30, date_format: "%Y-%m-%d") in patient_dates

  mask patients from csv("patients.csv", header: true) to parquet("out/patients.parquet") {
    patient_id            : hash in patient_identity
    first_name, last_name : faker(person_name) in people deterministic vaulted
    dob, admitted         : shift
    card_number           : fpe(charset: digits, validate_luhn: true) in pan_identity
    ssn                   : redact when country == 'US'
    keep age, country
  }
}
```

## The words after a strategy

They come in this order, each optional.

| Word | What it does |
|---|---|
| `in <namespace>` | Columns in the same namespace turn equal inputs into equal outputs. Use one name across tables for values that must still match. `hash`, `fpe`, `tokenize`, `date_shift` and `bucket_perturb` need one; the engine checks this when it plans the run. |
| `deterministic` | For `categorical`, draw by source value. A plain `faker` rule already draws by value. For `shuffle`, repeat a namespace-scoped permutation. Equal inputs can still receive different outputs. |
| `positional` | The word lowers to `deterministic: false`, which the engine refuses on every `faker` rule (`faker_requires_value_key`), inside a composite group too. Do not write it. A `faker` column draws by value. |
| `vaulted` | Records the mapping in the token vault so it can be reversed later. Not for `fpe`: `unmask` reverses it without a vault, and a run refuses the word there. |
| `when <condition>` | Masks only the rows where the condition holds. |

## By value and by position

A masked column picks its value one of two ways. `decoy run` and `decoy validate compile --explain` name the way for every column that has the choice.

| Draw | Meaning |
|---|---|
| by value | Equal source values give equal output, in any row order and in any subset of rows. The mask secret decides the output, so the run needs one. |
| by position | The row position selects the draw. No masking strategy draws this way in engine 0.28.39; the label stays in the output for a draw that would. |

A plain `faker` rule draws by value. With no explicit namespace or binding, columns using the same provider, locale, pool size and provider settings share a namespace. For example, two default `person_first_name` columns can agree across tables. Give them distinct namespaces to keep their mappings separate. Output never prints a namespace. `decoy run --json` and `validate compile --explain` show `ns#` and 8 hex characters of its SHA-256 instead, so columns that share a namespace show the same value.

Every `faker` rule (including `unique`, `match_source_cardinality`, `scale_source_cardinality` and each composite group) and every `categorical` rule draws by value. The engine refuses `deterministic: false` on a `faker` rule; on `categorical` it accepts the flag and stamps it `true`. `code_set` in `gen` mode and a `formula` that calls `randint`, `choice`, `random` or `gauss` also draw by value. `code_set` in `mask` mode and a `formula` with no draw function have no draw, and the run card does not list them. A `shuffle` permutes the existing column values.

`seed` is optional and defaults to 0. It drives the by-position draws only.

## Getting values back

`decoy detokenize` gives text back in one Unicode spelling (NFC). A CSV column with no declared type
reads empty words such as `NA` and `null` as empty.

A vault does not say which run wrote a file. `decoy unmask --vault` gives its values back without a
question only for the unchanged output in its run folder, with the unchanged pipeline file. For a
copy, an edited file or an `--out-dir` file, add `--same-run` if you know that the vault is its own;
the values are marked "not verified". Without the flag only columns come back that a full-length
`hash` wrote in every cell; a copy of such a column needs no flag. Without proof and without
`--same-run`, unmask restores a vault value only if it hashes to the masked cell; this takes longer
for large files.
Such a value can come back in another spelling of the same value. Where Decoy can check the pair itself, `--same-run` changes
nothing.

## Saying what a column holds

A text column (every CSV column) has no type, so a strategy that reads dates or numbers needs to
be told how to read it. A column with no type also reads words such as `NA`, `null` and `None` as
empty. Write what the column holds after the names with `as`:

```decoy-mask
dob, admitted as date("%m/%d/%Y") : date_shift(min_days: -30, max_days: 30) in dates
age as integer                    : top_code(upper: 89)
income as decimal(precision: 12, scale: 2) : bucketize(width: 10000)
visits as integer                 : passthrough
units as text                     : passthrough
```

| Written | Means | Compiles to |
|---|---|---|
| `as date("<format>")` | Dates written as text in this format, for `date_shift` and `bucket_perturb` | `date_format` |
| `as integer` | Whole numbers written as text, for `top_code`, `bucketize` and `passthrough` | `logical_type: integer` with its `parse_format` |
| `as decimal(precision: p, scale: s)` | Decimal numbers written as text, for `bucketize` and `passthrough` | `logical_type: decimal` with its `parse_format` |
| `as text` | Text in which `NA`, `null`, `None` and the like are real values | `logical_type: string` with its `parse_format` |

Use `as text` when such a word is data, for example `NA` as a country code (Namibia) or `None` as a
unit. The word is then kept by `passthrough` and masked by a rule such as `redact`, and an empty
field stays empty. A strategy that reads a date or a number takes no `as text`.

`as text` and `as integer` columns also run with `--chunked`; `as decimal(...)` columns do not
([details](06-from-yaml.md#typed-columns-with---chunked)).

The engine decides which strategy reads which shape. `as integer` on `hash` is `lang.shape_not_read`,
`as integer` on `date_shift` is `lang.shape_wrong_family`, and writing `date_format: ...` next to
`as date(...)` is `lang.option_repeated`. A column from a typed source such as Parquet needs no
`as`. A `let` takes no `as`, so one `let` serves a CSV table and a Parquet table: write the shape
on the rule that uses it. A `{a, b}` group takes none either.

`passthrough` keeps the value, as `keep` does. Write `age as integer : passthrough` in place of
`keep age` when a CSV column is a number for `where`, `name = ...` or `sort by`
([below](#shaping-the-table-first)). `keep a, b` takes no `as`.

`as` is a word only in this place. A column called `as` still works without quotes.

## Reusing a rule

`let shift = ...` names a rule. Use the name bare, as `dob, admitted : shift`.

## Strategies

A strategy's options use the engine's own names, so the engine's strategy reference applies as
written. The ones used most:

| Strategy | Does |
|---|---|
| `redact` | Replaces the value with a fixed marker |
| `hash in <ns>` | A keyed hash; equal inputs match across tables |
| `fpe(charset: digits) in <ns>` | Format-preserving encryption: nine digits in, nine digits out |
| `faker(person_email)` | A realistic fake value from a provider |
| `date_shift(min_days: -30, max_days: 30, date_format: "%Y-%m-%d") in <ns>` | Moves a date by a per-value offset |
| `truncate(length: 3)` | Keeps the first characters |
| `shuffle` | Reorders the column's values among the rows |
| `keep a, b` | Leaves columns unchanged |

### Keyed rules need a mask secret

Many rules key their output with a mask secret. Examples are `faker`, `categorical`, `shuffle`,
`hash`, `fpe`, `date_shift` and `tokenize`. `deterministic` and `vaulted` also make a rule keyed.
Plain `redact` and `truncate` need no mask secret. A keyed run without one stops before it reads
source rows. An absent reference gives `keyed_strategy_requires_secret`. An unset environment
variable that the reference names gives `missing_mask_secret`. Make a secret and pass it:

```decoy
decoy 1

pipeline {
  seed 7

  mask people from csv("people.csv", header: true) to csv("out/people.csv") {
    email : faker(person_email)
    keep id
  }
}
```

```
export DECOY_MASK_SECRET=$(openssl rand -hex 32)
decoy run pipeline.decoy --mask-secret env:DECOY_MASK_SECRET
```

Or name it in the file with `secret ref("env:DECOY_MASK_SECRET")` and run without the flag. Give
the reference in the file or on the command line, not both. See `decoy explain keys`.

The same pipeline, mask secret and input give the same masked values in every run of one engine
version. Engine 0.28.24 changes keyed masked output once; `hash` values stay the same. See [Masked values across engine versions](../../install.md#masked-values-across-engine-versions).

### Options that a rule accepts

A rule takes only the options its strategy reads. A misspelled option, or one that belongs to
another strategy, is refused with `strategy_option_unknown` before any data is read. The message
names the table and the column, not the option. `text_redact`, `text_mask` and `nested` have codes
of their own: `mask.text_redact_option_invalid`, `mask.text_mask_option_invalid` and
`nested_key_unknown`.

Some options also have a rule for the value:

- `min_days` and `max_days` are whole numbers from -36,500 to 36,500, and `jitter_days` is a whole
  number from 1 to 36,500. Write `30`, not `30.0` or `"30"`. A `date_shift` window of 0 to 0 is
  refused, because it moves nothing.
- The date format of a `date_shift` column writes a full date. `%Y-%m-%d` is accepted and `%Y-%m`
  is refused.
- The date format of a `bucket_perturb` column writes a day when the bucket is `week` or `month`.
  For a `quarter` bucket, a format with a month is enough.

### Options of `date_shift` and `bucket_perturb`

Both need `in <namespace>`. On a text column, both also need the format of the dates. Write it as
`as date("<format>")` after the column name, or as the `date_format` option.

| Strategy | Option | Values | Default |
|---|---|---|---|
| `date_shift` | `min_days`, `max_days` | the smallest and the largest shift in days; you can give one of the two | -365 and 365 |
| `date_shift` | `jitter_days` | shifts by at most this many days either way | none |
| `date_shift` | `group_by` | the name of another column; rows with the same value there get the same shift | each date on its own |
| `bucket_perturb` | `bucket` | `"week"`, `"month"`, `"quarter"`: the masked date stays in the same one | `"month"` |

Give `min_days` and `max_days`, or `jitter_days` alone. A rule that has both is refused. With
`group_by`, the days between two dates of one group stay the same, for example the length of a
hospital stay.

```decoy-mask
admitted as date("%Y-%m-%d") : date_shift(jitter_days: 30, group_by: "patient") in dates
dob as date("%Y-%m-%d")      : bucket_perturb(bucket: "quarter") in dates
keep patient
```

### Options of `text_mask`

`text_mask` finds sensitive values inside free text and masks each one.

```decoy-mask
note : text_mask(sub_floor_span: "redact")
```

It finds the values in the table below. It does not find dates. It finds names and places only with
`ner`, which needs the `ner` extra (see [Install](../../install.md)). By default it also replaces all
the text between the values it finds.

| Detector id | What it does to a found value by default |
|---|---|
| `ssn`, `npi`, `pan`, `us_phone`, `us_zip` | Format-preserving encryption (`fpe`) |
| `email`, `iban`, `icd10`, `ipv4`, `street_address`, `url` | Replaces it with the token |
| `person_name`, `location` (with `ner`) | A made-up value (`faker`) |

| Option | Values | Default |
|---|---|---|
| `detectors` | A list of the 11 built-in ids to look for, such as `["ssn", "email"]`. An unknown id is refused. Choose names and places with `ner.entities`. | All 11 |
| `per_detector_strategy` | A map from detector id to `redact` or `passthrough`. The `fpe` ids also take `fpe`, and `person_name` and `location` take `faker`. | As in the table above |
| `unmatched_span_policy` | What happens to the other text: `"redact"` writes the token, `"replace_with_token"` writes `[UNMATCHED]`, `"passthrough"` keeps it | `"redact"` |
| `token` | The text that replaces a redacted value | `"[REDACTED]"` |
| `sub_floor_span` | What to write for a value that cannot be encrypted, such as a 5-digit ZIP, which is too short: `"redact"` writes the token, `"synthetic"` writes a made-up number of the same length | `"redact"` |
| `ner` | `true`, `false`, or a map with `entities` (`person_name`, `location`) and `model` | off |

`us_zip` uses `fpe` by default, and a 5-digit ZIP is too short for it. With the default settings the
run writes the token in its place, finishes, and counts the value in the warning
`text_mask_sub_floor_span_handled`. A value with a wrong check digit, or with a digit that is not
ASCII, is redacted and counted in the same way. `sub_floor_span: "synthetic"` writes a made-up number
for ASCII digits instead, and a detector set to `passthrough` keeps what it finds.

This rule looks for two kinds of value and removes the SSN:

```decoy-mask
note : text_mask(detectors: ["ssn", "us_phone"], per_detector_strategy: {ssn: redact})
```

### Dates such as 9999-12-31

`date_shift` and `bucket_perturb` stop a run with `runtime/date_outside_strategy_range` when a
column holds a date they cannot compute, such as `9999-12-31` ("never expires"). The run stops
before it writes any row, and the message names the column but not the value. To keep such a date
as it is, list it in `preserve_values` on that column:

```decoy-mask
expires as date("%Y-%m-%d") : date_shift(min_days: -30, max_days: 30, preserve_values: ["9999-12-31"]) in dates
```

Write each value as an ISO date, `YYYY-MM-DD`. A row that holds a listed date keeps its value, and
the run reports how many rows it kept, never which dates. Every other row is masked as usual. A text
column also needs its `as date("<format>")`. `preserve_values` can be used together with
`group_by`.

## Shaping the table first

These run before masking, in the order written.

A large table with `where` (filter), `name = expression` (derive), `drop`, `limit` or `dedupe on`
named columns can be masked in chunks when the same table without them would be, and the output is the same. Decoy first reads
the columns these lines name, whole, and holds what they keep. A filter that keeps no row runs as a
whole table. `sort`, `dedupe` on all columns,
`quarantine`, `--fidelity`, `--check-output`, `--vault` and the post-scan gate keep the whole table
in memory, as does a pandas-written Parquet file with a stored index. `decoy run --explain-plan`
says when a run settles this from the data.

```decoy
decoy 1

pipeline {
  seed 7

  mask signups from csv("signups.csv", header: true) to csv("out/signups.csv") {
    where status != 'TEST' and age >= 18
    full_name = first_name + ' ' + last_name
    sort by signup_date desc, id
    limit 100_000
    dedupe on email
    drop internal_notes

    full_name : faker(person_name)
    email     : faker(person_email)
    first_name, last_name : redact
    age as integer : passthrough
    keep id, status, signup_date
  }
}
```

Each column of a CSV file is text here, so `age >= 18` needs `age as integer`. Without it
`decoy validate` refuses the comparison and names the column. Dates written as
`YYYY-MM-DD` need no `as`: their text has the order of the days. A column written `as integer` leaves
as a number, so `007` in the source is `7` in the output. An empty field stays empty, and `age >= 18`
does not hold for it. Any other cell that is not a whole number stops the run, also a word for no
value such as `NA`, `n/a`, `null` or `NULL`. To read such a word as an empty cell, list it on the
strategy, as in `age as integer : passthrough(sentinel_to_null: {id: "sentinel/exact/v1", values:
["NA"]})` (see [Words for no value](06-from-yaml.md#words-for-no-value)).

In a column with a declared type, such as `as text`, `as integer` or `as decimal(...)`, only an
empty field is empty. In a column with no declared type, words such as `NA` are still read as empty
cells. An `as date("...")` clause sets the date format and declares no type.

`name = expression` adds a column. It takes an expression only; to fill a column with generated
values, use a `generate` block ([page 4](04-generating.md)).

A new column that stays in the output, and is made from a masked or dropped column, needs its own
line: give it a rule, or `keep` it to keep the values as made. This also holds when it is made
through another new column. Without the line, `validate` and `run` refuse the file and name the
column. With `keep`, both say that the column is kept (`derived_passthrough_of_hidden`). In a YAML
pipeline file the line is an entry under `columns`, with a rule or `strategy: passthrough`.

A column is unchanged when it has no rule or is only kept (a declared type is fine), no other rule
writes to it, it is not dropped and it is in no relationship.

A dropped column can have no line. So give a new column its own name, not the name of a dropped
one.

`sort by` runs before masking, so the row order follows the original values.

## Sources and targets

| Written | Reads or writes |
|---|---|
| `csv("people.csv", header: true)` | A CSV source must say `header: true` or `header: false`; there is no default. `delimiter: "\|"` is an option. Without a header: `header: false, column_names: [a, b]`. A CSV target takes no `header` |
| `parquet("people.parquet")` | A Parquet file |
| `fixed_width("people.txt", layout: {...})` | A fixed-width file |
| `s3("bucket", "path/people.parquet", credentials: "name")` | An object on S3 |
| `gcs("bucket", "path/people.csv")` | An object on Google Cloud Storage. For `s3` and `gcs` the name ends in `.csv` or `.parquet`, or the call says `format: csv` |

A fixed-width source checks its lines. Unless the layout sets `exact_record_width`, a character
that is not a space before the first column, between two columns or after the last one stops the
run before anything is published, and the message names the table and the line. `start` counts from 0 and `width`
counts characters of the decoded line, not bytes. A file whose lines all have the same length in bytes but not in characters is
refused too, because it may be laid out by byte positions. Lines of a different length from the
first line give one warning for the table. `exact_record_width: true` also requires every line that is
not empty to be exactly as wide as the layout, and `exact_record_width: false` turns these two checks off (it still slices by characters, skips an empty line, and refuses any other line that is shorter than the layout). One byte order mark at the start of
the file is removed. `decoy scan --layout` reads `exact_record_width` from the layout file.

The language accepts `s3` and `gcs`, but `decoy run` refuses them as a source or target in this
release. `decoy validate` can pass a file that `decoy run` then refuses.
