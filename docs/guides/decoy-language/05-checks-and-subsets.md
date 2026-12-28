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
| `quarantine("path", triggers: [...])` | Sends failing rows to a file instead of the output |
| `baseline("path", on_drift: warn)` | Compares the source with an earlier scan |
| `delivery(strict)` | All tables are written, or none |
| `namespace <name> for table.column, ...` | Declares a namespace for columns outright |

A quarantine file can hold original values from the rows that failed. Paths in the program are relative to the run folder `out/<name>/<run-id>/`. The example writes the CSV files to `out/<name>/<run-id>/out/` and the quarantine file to `out/<name>/<run-id>/private/`. Share only the first folder. Do not share `private/`, and keep it out of git.

## Check the output

`scan after(regex, integrity: true)` scans the output of the run. A `keep` column that still matches a detector counts as a warning in the `Post-scan` line, and the report file says so. If you mean to keep that column, confirm it in the statement: `scan after(integrity: true, dismissed: [{table: people, column: ssn, detector_id: ssn, source: regex, strategy: passthrough}])`.

## Scan before the run

`scan before(regex)` makes `decoy run` scan each source that a `mask` table reads, before any masking. The scan reads a sample of the head of each source. It flags columns that look like personal data, then checks each flagged column against your rules. A flagged column is a finding when it has no rule, when its rule is `keep` (passthrough), or when its rule has a `when` condition (`redact when country == 'US'`). A flagged column needs no rule when no column of that name is left after all of the table's transforms. If a later transform makes a new column with the same name, the scan checks that column.

Without a `scan before` line, the run does not pre-scan. `scan before` with no detectors uses `regex`.

| Line | Means |
|---|---|
| `scan before(regex)` | Scan, print one warning per finding (none with `--quiet`), then mask and write |
| `scan before(regex, on_findings: fail)` | Scan. A finding stops masking before masked output is published. The exit code is 4 |
| `scan before(regex, ner)` | Add a model. If the model is not installed, the run stops with exit 1 and says how to install it |

A finding names the table and the column. It never shows a cell value. If a source header looks like data, the scan names its columns by position, and that table fails closed: the run exits 4, and the finding names the table only.

`decoy.mask()` runs the same scan. When the scan finds a flagged column that is not masked, under `warn` it issues one `PreScanWarning` with `warnings.warn` and then masks. Under `fail` it raises `PreScanBlockedError` when it finds an unmasked flagged column; `exc.verdict.findings` lists the findings. A scan error that the scan itself detects raises `PreScanFailedError`. Other failures can raise different exceptions, including `MemoryError`. To catch every failure, catch `Exception` as well. The two error messages are fixed text.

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
