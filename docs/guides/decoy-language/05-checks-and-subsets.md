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
  quarantine("out/quarantine.jsonl", triggers: [validation_fail])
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

## Scan before the run

`scan before(regex)` makes `decoy run` scan each source that a `mask` table reads, before any masking. The scan reads a sample of the head of each source. It flags columns that look like personal data, then checks each flagged column against your rules. A flagged column is a finding when it has no rule, when its rule is `keep` (passthrough), or when its rule has a `when:` condition.

Without a `scan before` line, the run does not scan. `scan before` with no detectors uses `regex`.

| Line | Means |
|---|---|
| `scan before(regex)` | Scan, print one warning per finding, then run. The exit code is 0 |
| `scan before(regex, on_findings: fail)` | Scan, and stop before any source is loaded if there is a finding. Nothing is written. The exit code is 4 |
| `scan before(regex, ner)` | Add a model. If the model is not installed, the run stops with exit 1 and says how to install it |

A finding names the table and the column. It never shows a cell value. A pipeline with no `mask` table is not scanned.

`decoy.mask()` runs the same scan. A finding under `warn` raises a `PreScanWarning`. A finding under `fail` raises `PreScanBlockedError` before any source is loaded. If the scan itself fails, it raises `PreScanFailedError`.

`decoy run --rows N` reads no source, so it does not scan. `scan_baseline` with `on_drift` does not compare yet. The run warns that the drift is not checked and goes on.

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
