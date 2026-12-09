# Pipeline parameterization

Status: 1.x plan, 2026-12-09. Implementation pending.

The [config roadmap](groups/config.md) combines PIPE-PARAMS and RUN-PARAMS into one mechanism for YAML and `.decoy`. The current rows allow parameters in source and target locations and in masking secret references. Using parameters in other value positions is a proposed scope expansion. All syntax below is illustrative.

## Step 1 · repeatable CLI parameters

Accept repeatable `--param NAME=VALUE` on `run`, `scan`, `validate`, and `plan` where they load a pipeline. Parse the pipeline to find declarations and references. Bind values and defaults, check types and constraints, then compile and validate the concrete pipeline before reading sources or writing targets. YAML and `.decoy` use the same resolver. Parameter references occupy value positions and a path passed on the command line is literal.

Reject undeclared assignments, missing required values, unused declarations, duplicate assignments, and invalid values with coded diagnostics. Accept source and target locations and masking secret references in this scope.

## Step 2 · one values file per invocation

Add `--param-file PATH`. Read one YAML mapping of parameter names to values and feed it into the same resolver before compilation. An optional pipeline name must match the named pipeline when supplied. A full file can supply every required value. A partial file can use declaration defaults or inline bindings for other names. Reject duplicate keys within the file and duplicate assignments across the file and CLI. An explicit assignment fills a parameter in preference to its declaration default.

## Complete retail example

Save this as `retail.decoy`. The declaration and reference spelling illustrates the planned syntax.

```decoy
decoy 1

pipeline retail_qa {
  params {
    customers_path: {type: string, default: "inputs/customers.csv"}
    orders_path: {type: string}
    qa_orders_path: {type: string, default: "qa_orders.csv"}
  }

  seed 42
  secret ref("env:DECOY_MASK_KEY")
  unconfigured columns error

  subset {
    start customers sample 25% by customer_id
    budget(max_total_rows: 25_000)
  }

  scan before(regex, on_findings: fail)
  expect fk_intact

  mask customers from csv($customers_path, header: true) to csv("qa_customers.csv") {
    drop internal_notes
    customer_id : hash in customer_ids
    email       : faker(person_email)
    phone       : redact
    keep tier
  }

  mask orders from csv($orders_path, header: true) to csv($qa_orders_path) {
    sort by placed_at desc, order_id
    order_id    : hash in order_ids
    customer_id <- customers.customer_id orphans fail
    placed_at as date("%Y-%m-%d") : date_shift(min_days: -7, max_days: 7) in order_dates
    keep total_cents, status
  }

  generate qa_scenarios rows 20 to csv("qa_scenarios.csv") {
    scenario_id = sequence(1)
    channel     = categorical({web: 0.8, store: 0.2})
  }
}
```

Save these values as `retail-nightly.params.yaml`. Supply the masking key through `DECOY_MASK_KEY`.

```yaml
pipeline: retail_qa
parameters:
  customers_path: inputs/customers.csv
  orders_path: inputs/orders-2026-12-09.csv
  qa_orders_path: qa_orders_2026_12_09.csv
```

After step 2, run the pipeline with the values file.

```sh
decoy run retail.decoy --param-file retail-nightly.params.yaml
```

Step 1 can express the same invocation directly.

```sh
decoy run retail.decoy \
  --param customers_path=inputs/customers.csv \
  --param orders_path=inputs/orders-2026-12-09.csv \
  --param qa_orders_path=qa_orders_2026_12_09.csv
```

## Other value positions

A reference resolves to a typed value inside the parsed configuration. A future extension can expose fields such as `budget(max_total_rows: $row_cap)` with a declared range, or pass lists and maps to fields that accept them. Table names, strategy names, expressions, and whole rules remain part of the pipeline definition.

There is a difference between a cap and a masking policy. A reviewed cap can declare a permitted range such as 1 to 100,000. A caller-supplied date-shift window changes the policy that was reviewed. I would allow such fields only through explicit, typed declarations with reviewed ranges or allowed values, and keep that extension outside the existing roadmap scope until its review and evidence semantics are decided. The same reasoning applies to settings that control whether a validation finding stops the run.

## Dated files and filename matching

Parameter binding works with exact locations. A scheduled job can list S3 keys under a known prefix, filter their basenames, and pass a selected object key as a parameter. This can feed Decoy from CSV or Parquet exports when the upstream database has no direct connector. Direct reads from S3 depend on CLI-CLOUD. A job that downloads its selected object can bind the local copy with the same parameter mechanism.

Native discovery belongs with [SRC-PREFIX](groups/connect.md) and can use the same parameter mechanism once a selector is available. A source selector can list a bounded prefix and apply a regex to each basename. For example, use `^acme_member_elig_2026_09_20(_[0-9]{6})?[.]csv$` for September 20, 2026, with an optional six-digit time suffix. Use `^acme_member_elig_[0-9]{4}_[0-9]{2}_[0-9]{2}(_[0-9]{6})?[.]csv$` to match that filename shape across dates. Adjust the extension and timestamp format to the exporter. A regex matches the filename shape. Calendar validation and a requested date or time range belong in the selection logic.

A selector needs an explicit match policy. For a single-file input, report zero matches and reject multiple matches unless the caller specifies how to select one. A job that selects the latest should define whether latest comes from the filename timestamp or object metadata, plus a tie rule. A multi-part table may deliberately read every match under SRC-PREFIX. Daily change files need an explicit order and ingestion state for replay or incremental processing. Record the exact keys read in run evidence.

Targets already have a concrete destination. Use parameters for an output name such as `masked/acme_member_elig_2026_09_20.csv`. A future target-name regex can validate that destination against a naming convention. Source discovery and target-name validation have different semantics.

## Review and reproducibility

Record the pipeline definition's identity separately from the identity of the effective configuration. A changed binding should be visible in run results and evidence, whether the value came from the command line, a default, or a file. When a file supplies a value, fingerprint the resolved binding so a later edit to the file cannot change what the earlier run records. Keep secret material in the existing secret mechanism. A parameter for `mask_secret_ref` supplies a reference, with evidence following the existing secret-handling rules.

## Reuse inside the file

A runtime parameter is a value a caller is invited to change. A named constant is fixed by the file under review. A parameterized `let` would let the author reuse a rule with explicit arguments at each call site. Those compile-time features can be designed separately. They let a team share a date-shift rule across columns without making its window adjustable from the command line. The existing `let` remains useful when the complete treatment is identical at every use site.
