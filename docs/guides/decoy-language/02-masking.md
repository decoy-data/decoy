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
    first_name, last_name : faker(person_name) in people deterministic
    dob, admitted         : shift
    card_number           : fpe(charset: digits, validate_luhn: true) in pan_identity vaulted
    ssn                   : redact when country == 'US'
    keep age, country
  }
}
```

## The words after a strategy

They come in this order, each optional.

| Word | What it does |
|---|---|
| `in <namespace>` | Columns in the same namespace turn equal inputs into equal outputs. Use one name across tables for values that must still match. `hash`, `fpe` and `tokenize` need one; the engine checks this when it plans the run. |
| `deterministic` | For `categorical`, draw by source value. A plain `faker` rule already draws by value. For `shuffle`, repeat a namespace-scoped permutation. Equal inputs can still receive different outputs. |
| `positional` | The word lowers to `deterministic: false`, which the engine refuses on every `faker` rule (`faker_requires_value_key`), inside a composite group too. Do not write it. A `faker` column draws by value. |
| `vaulted` | Records the mapping in the token vault so it can be reversed later. |
| `when <condition>` | Masks only the rows where the condition holds. |

## By value and by position

A masked column picks its value one of two ways. `decoy run` and `decoy validate compile --explain` name the way for every column that has the choice.

| Draw | Meaning |
|---|---|
| by value | Equal source values give equal output, in any row order and in any subset of rows. The mask secret decides the output, so the run needs one. |
| by position | The row position selects the draw. No masking strategy draws this way in engine 0.28.24; the label stays in the output for a draw that would. |

A plain `faker` rule draws by value. With no explicit namespace or binding, columns using the same provider, locale, pool size and provider settings share a namespace. For example, two default `person_first_name` columns can agree across tables. Give them distinct namespaces to keep their mappings separate. Output never prints a namespace. `decoy run --json` and `validate compile --explain` show `ns#` and 8 hex characters of its SHA-256 instead, so columns that share a namespace show the same value.

Every `faker` rule (including `unique`, `match_source_cardinality`, `scale_source_cardinality` and each composite group) and every `categorical` rule draws by value. The engine refuses `deterministic: false` on a `faker` rule; on `categorical` it accepts the flag and stamps it `true`. `code_set` in `gen` mode and a `formula` that calls `randint`, `choice`, `random` or `gauss` also draw by value. `code_set` in `mask` mode and a `formula` with no draw function have no draw, and the run card does not list them. A `shuffle` permutes the existing column values.

`seed` is optional and defaults to 0. It drives the by-position draws only.

## Saying what a column holds

A text column (every CSV column) has no type, so a strategy that reads dates or numbers needs to
be told how to read it. Write that after the column names with `as`:

```decoy-mask
dob, admitted as date("%m/%d/%Y") : date_shift(min_days: -30, max_days: 30) in dates
age as integer                    : top_code(upper: 89)
income as decimal(precision: 12, scale: 2) : bucketize(width: 10000)
visits as integer                 : passthrough
```

| Written | Means | Compiles to |
|---|---|---|
| `as date("<format>")` | Dates written as text in this format, for `date_shift` and `bucket_perturb` | `date_format` |
| `as integer` | Whole numbers written as text, for `top_code`, `bucketize` and `passthrough` | `logical_type: integer` with its `parse_format` |
| `as decimal(precision: p, scale: s)` | Decimal numbers written as text, for `bucketize` and `passthrough` | `logical_type: decimal` with its `parse_format` |

The engine decides which strategy reads which shape. `as` on `hash` is `lang.shape_not_read`,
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

- `min_days`, `max_days` and `jitter_days` are whole numbers of at most 36,500 days. Write `30`,
  not `30.0` or `"30"`. A `date_shift` window of 0 to 0 is refused, because it moves nothing.
- The date format of a `date_shift` column writes a full date. `%Y-%m-%d` is accepted and `%Y-%m`
  is refused.
- The date format of a `bucket_perturb` column writes a day when the bucket is `week` or `month`.
  For a `quarter` bucket, a format with a month is enough.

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
column also needs its `as date("<format>")`. Do not use `preserve_values` together with `group_by`;
the engine refuses that pair at plan time.

## Shaping the table first

These run before masking, in the order written.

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
as a number, so `007` in the source is `7` in the output. An empty cell stays empty, and `age >= 18`
does not hold for it. The usual words for a missing value, such as `NA`, `n/a`, `null` and `NULL`,
count as empty too. Any other cell that is not a whole number stops the run.

`name = expression` adds a column. It takes an expression only; to fill a column with generated
values, use a `generate` block ([page 4](04-generating.md)).

## Sources and targets

| Written | Reads or writes |
|---|---|
| `csv("people.csv", header: true)` | A CSV source must say `header: true` or `header: false`; there is no default. `delimiter: "\|"` is an option. Without a header: `header: false, column_names: [a, b]`. A CSV target takes no `header` |
| `parquet("people.parquet")` | A Parquet file |
| `fixed_width("people.txt", layout: {...})` | A fixed-width file |
| `s3("bucket", "path/people.parquet", credentials: "name")` | An object on S3 |
| `gcs("bucket", "path/people.csv")` | An object on Google Cloud Storage. For `s3` and `gcs` the name ends in `.csv` or `.parquet`, or the call says `format: csv` |

The language accepts `s3` and `gcs`, but `decoy run` refuses them as a source or target in this
release. `decoy validate` can pass a file that `decoy run` then refuses.
