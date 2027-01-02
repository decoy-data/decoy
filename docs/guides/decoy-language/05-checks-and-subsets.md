# 5. Checks, safety and subsets

Status: current

These statements sit at the pipeline level, beside the tables.

```decoy
decoy 1

pipeline {
  seed 42

  settings {
    post_validation: true
    on_pool_exhaustion: fail
  }

  subset {
    start customers sample 2% by customer_id
    follow customers.customer_id -> orders.customer_id downward
    allow dangling
    budget(max_total_rows: 2_000_000)
  }

  scan before(regex)
  scan after(regex, integrity: true)
  expect leak_check(customers.email, min_rows: 50)
  expect fk_intact
  quarantine("private/quarantine.jsonl", triggers: [validation_fail])
  delivery(strict)

  mask customers from csv("customers.csv", header: true) to csv("out/customers.csv") {
    customer_id : hash in customer_identity
    email       : faker(person_email)
  }

  mask orders from csv("orders.csv", header: true) to csv("out/orders.csv") {
    customer_id <- customers.customer_id orphans preserve
    keep total
  }
}
```

| Statement | Does |
|---|---|
| `settings { }` | Any pipeline setting, by the engine's name for it |
| `scan before(...)`, `scan after(...)` | `scan before` scans the sources when the run starts and checks that every flagged column is masked. `scan after` looks for leftovers in the output |
| `expect <check>(table.column, ...)` | A check the output must pass |
| `quarantine("path", triggers: [...])` | Sends failing rows to a file instead of the output. The run card, `--json`, the evidence file and the reports say how many rows were set aside |
| `baseline("path", on_drift: warn)` | Compares the source with an earlier scan |
| `delivery(strict)` | All tables are written, or none |
| `namespace <name> for table.column, ...` | Declares a namespace for columns outright |

A quarantine file can hold original values from the rows that failed. Paths in the program are relative to the run folder `out/<name>/<run-id>/`. The example writes the CSV files to `out/<name>/<run-id>/out/` and the quarantine file to `out/<name>/<run-id>/private/`. Share only the first folder. Do not share `private/`, and keep it out of git.

## Check the output

`scan after(regex, integrity: true)` scans the output of the run. A `keep` column that still matches a detector counts as a warning in the `Post-scan` line, and the report file says so. If you mean to keep that column, confirm it in the statement: `scan after(integrity: true, dismissed: [{table: people, column: ssn, detector_id: ssn, source: regex, strategy: passthrough}])`.

A key check that runs out of memory blocks the run: no masked output is published, and the run exits 4 with
`check_out_of_memory`. With `integrity: true`, the file of set-aside rows is written after the check
has passed.

## Unmasked columns that hold email addresses or IBANs

Every `decoy run` that writes a table also looks at the columns that go out unmasked (a `keep`
column, or a column with no rule) and counts the rows in which one holds an email address or an
IBAN. It needs no `scan` line and no `integrity: true`. It reads what the run wrote, so it is a
different check from the scan before the run, which reads the sources and names columns, and from
`scan after(integrity: true)`, which compares the output with the source and can stop a run.

Each finding is one warning with the table, the column and a row count. Two kinds in one column
are two warnings:

```text
Warnings: 2
   table people, column note goes out unmasked and holds an email address in 1 row
   table people, column note goes out unmasked and holds an IBAN in 2 rows
```

In `--json` the warnings are `unmasked_email_found` and `unmasked_iban_found`. Each has
`detail.kind` and `detail.rows`. The run result and the evidence file carry the same counts. A
column name that cannot be shown in a line, for example a name that looks like a web address with
a password in it, is given by its position in the table, such as `#2`.

The check only reports. The run still exits 0, and the output does not change. If the count could
not finish, for example because the run ran out of memory, the run says so with one warning,
`unmasked_check_incomplete`, and shows no counts. No counts are reported for a run that delivers no
tables, such as a `--sample` run whose output is discarded. To mask such a column, give it a rule;
to keep it on purpose, leave it as it is.

## Scan before the run

`decoy run` and `decoy validate` check for sensitive columns that your rules leave unmasked. The check reads the first 10,000 rows of each local source that a `mask` table reads. It needs no `scan before` line. Without one it only reports: no exit code and no output changes. `decoy validate` only reports in every case.

The check comes after the ordinary checks have passed. A missing source, or an S3 or GCS source, stops the command before it. A pipeline that only generates tables has nothing to check.

```
notice: 2 sensitive-looking columns are not fully masked:
  people.ssn    SSN            stays unmasked
  people.email  email address  masked only in some rows
```

A column is named when the pipeline does not show that every value of the detected kind is replaced. That covers a `keep` column, a rule with a `when` condition, and a rule that can leave a value readable, such as `bucketize`, `top_code`, `formula` or a `truncate` longer than the value. A rule that replaces each value, such as `hash`, `faker`, `redact` or `fpe` over a charset that holds the value's characters, is not named. The check can miss a column or name a wrong one, so no notice does not mean that a file is clean.

To keep a column as it is, confirm it. `decoy validate` prints an entry for each column and detected kind. Add the ones you want to `scan after(dismissed: [...])`, with a comma between two entries:

`scan after(dismissed: [{table: people, column: ssn, detector_id: ssn, source: regex, strategy: passthrough}])`

If the pipeline already has a `scan after(...)` statement, add `dismissed: [...]` to that statement. In a YAML pipeline the entries are list items under `post_scan`, `dismissed`.

A confirmation is for one column and one detected kind, so a new kind in that column brings the notice back. An entry with `strategy: passthrough` is for a column that you keep. An entry without `strategy` is for a column that has no rule (`strategy: null` in YAML). A confirmation needs no `integrity: true`, and a confirmed column also passes under `on_findings: fail`.

If this extra scan fails after the ordinary checks have passed, you get one line, `the check before the run could not read the source`, and the run goes on. With a `scan before` line, a failed scan stops the run. `--quiet` prints nothing. When the check ran, `--json` carries its result in `pre_scan`.

`scan before(...)` chooses the detectors of this check and can make it stop a run:

| Line | Means |
|---|---|
| no line, or `scan before(regex)` | Report the columns (nothing with `--quiet`), then mask and write |
| `scan before(regex, on_findings: fail)` | A named column stops masking before masked output is published. The exit code is 4 |
| `scan before(regex, ner)` | Add a model. If the model is not installed, the run stops with exit 1 and says how to install it |

A finding names the table and the column. The column names come from the header that you declared, so declare `header: false` for a file without one. If a source header looks like data, the notice names the table and says that it was not checked. With a `scan before` line, the run then exits 4.

`decoy.mask()` runs the scan only for a pipeline with a `scan before` line. When the scan finds a flagged column that is not masked, under `warn` it issues one `PreScanWarning` with `warnings.warn` and then masks. Under `fail` it raises `PreScanBlockedError` when it finds an unmasked flagged column; `exc.verdict.findings` lists the findings. A scan error that the scan itself detects raises `PreScanFailedError`. Other failures can raise different exceptions, including `MemoryError`. To catch every failure, catch `Exception` as well. The two error messages are fixed text.

`decoy run --rows N` reads no source, so it does not scan.

## What an `expect` check reports

Every `expect` line shows in the run result, whether it passed or not. The run card has one `Checks` line with the counts, for example `Checks  2 passed`. When a check fails the run, the card is replaced by the error and the same line names the failed check, for example `Checks  1 failed: luhn customers.cc`. The run exits 3. `decoy run --json` has a `validation` member with `passed` and one result for each line, in the order you wrote them. Each result has the check name, a status (`passed`, `failed` or `skipped`), the columns it checked, the columns it skipped with a reason code, and the number of failing rows. It never has a cell value. The member is not there when the pipeline has no `expect` line.

`leak_check` has no way to compare a column that the rules do not change. It skips a `keep` column, a column under `exempt`, a foreign key child and a column with a `when` condition. A skip shows as a line under the card, such as `leak_check customers.email skipped: leak_check_skip_passthrough`. If you name that column in the `expect` line, the check cannot do what you asked, so `decoy validate` warns before the run, and the run result carries the same warning code, `leak_check_column_not_checked`. The run still exits 0. With no column named, the check covers every column it can and the skips are only recorded.

## A smaller, intact slice

`subset { }` keeps part of the data and everything that belongs to it.

| Line | Means |
|---|---|
| `start customers sample 2% by customer_id` | Begin with 2% of customers |
| `start customers sample 500 rows by customer_id` | Or a fixed number |
| `start orders where status == open, closed_at is null` | Or the rows that pass every test |
| `start customers keys customer_id in [101, 102]` | Or these exact keys |
| `follow parent.key -> child.key downward` | How far to follow one foreign key: `both`, `downward`, `upward`, `none` |
| `allow dangling` | Accept child rows whose parent the subset dropped |
| `budget(max_total_rows: 2_000_000)` | Stop, rather than grow past this |

A subset follows every foreign key both ways unless a `follow` line says otherwise. A `downward` or `none` edge needs `allow dangling`, because child rows can point at parents the subset dropped.

## Anything without a statement

`options { }` takes any top-level block of the pipeline config, written as plain values, so a
setting the language has no statement for is never out of reach.
