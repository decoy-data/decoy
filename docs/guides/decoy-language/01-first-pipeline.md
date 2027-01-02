# 1. A first pipeline

Status: current

```decoy
decoy 1

pipeline people_export {
  seed 42

  mask people from csv("people.csv", header: true) to csv("out/people.csv") {
    email : redact
    ssn   : redact
    keep id, signup_date
  }
}
```

Reading it top to bottom:

- `decoy 1` is the language version. It is always the first line.
- `pipeline people_export { }` holds everything. The name is optional.
- `seed 42` makes a run repeatable: the same seed and input give the same output.
- `mask people from ... to ...` reads one table, masks it and writes it. `people` is the table's
  name in the pipeline.
- Inside, each line is a rule: a column, a colon, and what to do with it. `keep` leaves columns
  as they are. Every column of the file needs a rule or a `keep`.
- `redact` needs no setup. A rule that makes fake or keyed values (`faker`, `hash`, `fpe`) needs a
  mask secret: see [page 2](02-masking.md#keyed-rules-need-a-mask-secret).

Layout is free. Spaces and line breaks only separate words, so indentation can never break a file.
Comments start with `#`.

## Running a file

Every `decoy` command that takes a pipeline file takes a `.decoy` file:

```
decoy validate pipeline.decoy
decoy run pipeline.decoy
```

`decoy fmt pipeline.decoy --write` puts the file in the canonical layout. `decoy convert
pipeline.yaml` prints a YAML pipeline as a `.decoy` program ([page 6](06-from-yaml.md)).

A mistake is reported with its line and column, a code, and usually a hint:

```
error: Invalid config: lang.unknown_strategy: line 10, column 18: `redcat` is not a strategy or a `let` name
  hint: did you mean `redact`?
```

`decoy validate --json` carries the same text in each message, with the hint in a `hint` member.

The command decides the kind of a file from the name you type, not from where a symbolic link
points: `pipeline.decoy` is read as `.decoy` even when it links to a `.yaml` file, and the other
way round.

An error never shows a value from your file, only names of the language, strategies, tables and
columns.

## Values

| Written | Is |
|---|---|
| `42`, `1_000_000`, `2.5`, `1e-6` | A number |
| `true`, `false` | A boolean |
| `digits` | A word: the same as `"digits"` |
| `"out/people.csv"` | Text, with the JSON escapes (`\n`, `\"`, `\\`) |
| `'C:\data\people.csv'` | Text taken exactly as written |
| `[zip3, state, suppress]` | A list |
| `{min: 1, max: 9}` | A map |

A table or column name that is a word of the language, or has a space in it, goes in single
quotes: `'First Name' : redact`.

## Memory

`decoy run` reads, masks and writes most single-table jobs piece by piece, so the memory they need
stays about level as the file grows. That covers redact, hash, fpe, faker, date shifting, free-text
rules and `when` over CSV, gzipped CSV, Parquet, fixed-width and DuckDB sources.

A single table with `filter`, added or dropped columns, `limit` or `dedupe on` named columns can
run that way too. The columns
those lines name are read whole and held, so the memory of such a job grows with them. A filter that
keeps no row holds the whole table.

These jobs hold a whole table, or their output, in memory:

- linked tables with date shifting, an `fpe` key, `when` or a table that refers to itself, one
  whole table at a time
- linked tables whose keys the run cannot check as it writes them, all at once. Examples: a table
  with a filter or another transform, a declared type on a key column, a declared decimal or
  currency type, a `redact` value that is neither text nor a number, long unhashed text, keys that
  are neither text nor whole numbers under `hash`, `--sample` and the integrity checks of
  `scan after(...)`. Many other linked jobs are written piece by piece, among them jobs with a
  declared text, whole-number or date type on a column that is not a key (not a whole number with
  an `output_format`), and a `redact` with a number as its replacement
- `sort` and removing duplicates across all columns
- calculated columns: formula, derived and nested JSON
- shuffle, sums, grouped values and ZIP groups
- generated tables
- decimal and currency columns
- setting bad rows aside, a token vault, `--check-output` and `--fidelity`

When such a job may need more memory than the computer or container has, `decoy run` says so before
the engine reads the data:

```text
Memory: this job may need about 4.6 GB and this computer has 8.0 GB. The run goes on, but it may be stopped before it ends.
```

The figure is an estimate, and the job still runs. The line is also among the warnings of `--json`,
the run result and the run card. `decoy run --explain-plan` shows it without running the job.
`decoy validate` gives memory advice for Parquet sources, whose row counts it can take without
reading the data. It gives none for a table with `filter`, added or dropped columns, `sort`,
`limit` or removing duplicates.

A linked job that no bounded route can run, and whose size estimate does not confirm that it
fits, runs with this line. Before, some of these were refused: a job with a token vault, a
transform on a table that is read lazily, a size that could not be worked out, and an estimate
over the limit. This needs a computer or container whose memory limit is known and the size
estimate switched on, which is the default. A job that supplies its own table loader (library
use) is refused as before, and so is a key cycle over lazily read tables when their proven size
together is over the limit. A refusal before any data is read happens only where the size can be
established before reading: a single input table that is larger than the memory limit.

Some data is read before the line. A pre-scan (`scan before(...)`) reads a sample of rows. A
`--duckdb-source` query is copied, in pieces, to a temporary snapshot. A Parquet source that a
generate table declares is read whole. A job with a filter or other transform can read the source
once before it can tell how much memory it needs.

