# Pipeline parameterization

Status: 1.x plan, 2026-12-09. Implementation pending.

The [config roadmap](groups/config.md) combines PIPE-PARAMS and RUN-PARAMS into one mechanism for YAML and `.decoy`. The current rows allow parameters in source and target locations and in masking secret references. Using parameters in other value positions is a proposed scope expansion. All syntax below is illustrative.

## Two kinds of named value

A `.decoy` file has two kinds of named value, and they differ in who sets them.

| Keyword | Set by | Changes between runs | Used for |
|---|---|---|---|
| `param` | The caller, through `--param` or a values file | Yes | Source and target locations, `mask_secret_ref` |
| `let` | The author, in the reviewed file | No | Reused mask and generate settings and rules |

A `let` value is never overridable from outside the file. A reviewer finds every value that can change between runs by reading the `param` lines, or by searching for `$`.

## Step 1 · repeatable CLI parameters

Accept repeatable `--param NAME=VALUE` on `run`, `scan`, `validate`, and `plan` where they load a pipeline. Parse the pipeline to find declarations and references. Bind values and defaults, check them against the fields that use them, then compile and validate the concrete pipeline before reading sources or writing targets. YAML and `.decoy` use the same resolver. In `.decoy`, `param name` declares a required input and `param name = value` declares an input with a default. Use `$name` in a supported value position. Only parameters take the `$` prefix, so every `$name` in a file marks a value the caller can change. The receiving field supplies the type and validation rules. Report incompatible uses of the same parameter with its name and the affected fields.

A relative path given with `--param` resolves from the current directory. A relative path in a values file resolves from that file's directory, and an inline default resolves from the pipeline file's directory. Values from a file or an inline default then read the same files wherever a scheduler starts the job. A scheduled job that passes a relative path with `--param` must set its working directory, or pass an absolute path.

Reject undeclared `--param` names, missing required values, unused declarations, duplicate assignments within the CLI layer, and invalid values with coded diagnostics. Accept source and target locations and masking secret references in this scope.

## Step 2 · one values file per invocation

Add `--param-file PATH`. Read one UTF-8 `name=value` assignment per line, ignoring blank lines and whole-line comments beginning with `#`. Split at the first `=` so values can contain `=`. Feed the assignments into the same resolver before compilation.

Resolve each input from CLI `--param`, then the parameter file, then the inline `param` default. Assignments across layers are overrides. Reject duplicate names within a single file or within the CLI layer. A required input must get a value from the CLI or the file.

One values file can serve several pipelines, so a name in the file that this pipeline does not declare gives a warning that names the file and the name, not an error. A name on the command line that the pipeline does not declare stays an error, because there it is most likely a typo.

A later layer can read values from environment variables such as `DECOY_PARAM_orders_path`, placed between the CLI and the values file. It is not part of steps 1 and 2.

## User documentation

The build is not complete until the user docs explain parameters. That means the CLI reference for `--param` and `--param-file`, a `.decoy` language page for `param`, and a guide page on the public docs site (decoy-web). The guide page uses the content below. As in Terraform and dbt, a value given on the command line beats a value from a file. Decoy is stricter than Terraform: `--param` always wins over `--param-file`, whatever order the flags are in.

### What a parameter is

A parameter is a value that the person or job running the pipeline supplies. Use one when the same reviewed pipeline runs on different files each time, for example a dated nightly export or one folder per client.

| | `param` | `let` |
|---|---|---|
| Who sets it | The caller, at run time | The author, in the file |
| Changes between runs | Yes | No |
| Written with | `$name` | `name` |
| Allowed in | Source and target locations, `mask_secret_ref` | Mask and generate settings and rules |

A parameter cannot change a masking rule. The rules a reviewer approves are the same on every run.

### Declaring parameters

```decoy
param orders_path                         # required
param qa_orders_path = "qa_orders.csv"    # optional, with a default
```

### Supplying values

| Method | Example | Use it for |
|---|---|---|
| Command line | `--param orders_path=inputs/orders.csv` | One-off runs and overrides |
| Values file | `--param-file nightly.params` | Scheduled jobs |
| Default in the file | `param qa_orders_path = "qa_orders.csv"` | The usual value |

A values file has one `name=value` per line. Blank lines and lines that start with `#` are ignored. The value is everything after the first `=`, so a value can contain `=`.

### Which value wins

For each parameter, Decoy uses the first value it finds:

1. `--param` on the command line
2. The values file
3. The default in the pipeline file

The same name in the values file and on the command line is allowed: the command line wins for that run. This is how a one-off replay changes one value and keeps the rest of the nightly file.

Worked example. `nightly.params` holds:

```text
orders_path=inputs/orders-2026-12-10.csv
qa_orders_path=qa_orders_2026_12_10.csv
```

Command:

```sh
decoy run retail.decoy --param-file nightly.params --param orders_path=inputs/orders-replay.csv
```

| Parameter | Value used | Source |
|---|---|---|
| `orders_path` | `inputs/orders-replay.csv` | command line |
| `qa_orders_path` | `qa_orders_2026_12_10.csv` | values file |
| `customers_path` | `inputs/customers.csv` | default |

### Errors and warnings

Decoy checks every binding before it reads a source or writes a target.

| Situation | Result |
|---|---|
| A required parameter has no value | Error |
| `--param` names a parameter the pipeline does not declare | Error, probably a typo |
| The values file names a parameter the pipeline does not declare | Warning, so one file can serve several pipelines |
| The same name twice with `--param`, or twice in one values file | Error |
| A declared parameter is not used in the pipeline | Error |
| A value is not valid for the field that uses it | Error that names the parameter and the field |
| The same name in the values file and on the command line | Not an error: the command line wins |

Each error has a reason code. The docs page lists the codes when they exist.

### Relative paths

| Where the value comes from | Relative to |
|---|---|
| `--param` | The current directory |
| Values file | The directory of the values file |
| Default in the pipeline | The directory of the pipeline file |

A scheduled job that passes a relative path with `--param` must set its working directory, or pass an absolute path.

### What the run records

The result document and the evidence manifest list each parameter and its source (command line, values file or default). The value is recorded under the existing secret-handling rules: a location keeps its credential redaction, so a password or token in a URL never reaches an output file. A `mask_secret_ref` parameter records only the reference, such as `env:DECOY_MASK_KEY`, never the secret. When a values file supplies a value, the evidence also records a fingerprint of the resolved bindings.

### Questions users ask

- Can I use `${...}` in YAML? No. It stays refused with `config.variable_token`. Declare a parameter instead.
- Can a parameter change a strategy, a date-shift window or a row cap? No. See "Other value positions" below.
- Can I set a parameter from an environment variable? Not in steps 1 and 2. A later layer can add `DECOY_PARAM_<name>` between the command line and the values file.
- Does a pipeline with no parameters change? No. It runs exactly as before.

## Complete retail example

Save this as `retail.decoy`. The declaration and reference spelling illustrates the planned syntax.

```decoy
decoy 1

pipeline retail_qa {
  param customers_path = "inputs/customers.csv"
  param orders_path
  param qa_orders_path = "qa_orders.csv"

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

Save these values as `retail-nightly.params`. Supply the masking key through `DECOY_MASK_KEY`.

```text
orders_path=inputs/orders-2026-12-09.csv
qa_orders_path=qa_orders_2026_12_09.csv
```

After step 2, run the pipeline with the values file.

```sh
decoy run retail.decoy --param-file retail-nightly.params
```

This uses the inline default for `customers_path`, fills the required `orders_path`, and overrides the inline `qa_orders_path`. For a one-off replay, override the file's orders path on the command line.

```sh
decoy run retail.decoy --param-file retail-nightly.params \
  --param orders_path=inputs/orders-replay.csv
```

Step 1 can express the nightly file-only invocation directly.

```sh
decoy run retail.decoy \
  --param customers_path=inputs/customers.csv \
  --param orders_path=inputs/orders-2026-12-09.csv \
  --param qa_orders_path=qa_orders_2026_12_09.csv
```

## Other value positions

A reference resolves to a typed value inside the parsed configuration. A future extension can expose fields such as `budget(max_total_rows: $row_cap)` with a declared range, or pass lists and maps to fields that accept them. Table names, strategy names, expressions, and whole rules remain part of the pipeline definition.

There is a difference between a cap and a masking policy. A reviewed cap can declare a permitted range such as 1 to 100,000. A caller-supplied date-shift window changes the policy that was reviewed. Such fields need explicit, typed declarations with reviewed ranges or allowed values. That extension stays outside the existing roadmap scope until its review and evidence semantics are decided. The same reasoning applies to settings that control whether a validation finding stops the run.

## Dated files and filename matching

Parameter binding works with exact locations. A scheduled job can list S3 keys under a known prefix, filter their basenames, and pass a selected object key as a parameter. This can feed Decoy from CSV or Parquet exports when the upstream database has no direct connector. Direct reads from S3 depend on CLI-CLOUD. A job that downloads its selected object can bind the local copy with the same parameter mechanism.

Native discovery belongs with [SRC-PREFIX](groups/connect.md) and can use the same parameter mechanism once a selector is available. A source selector can list a bounded prefix and apply a regex to each basename as a full match, so `$` cannot match ahead of a trailing newline. For example, use `^acme_member_elig_2026_09_20(_[0-9]{6})?[.]csv$` for September 20, 2026, with an optional six-digit time suffix. Use `^acme_member_elig_[0-9]{4}_[0-9]{2}_[0-9]{2}(_[0-9]{6})?[.]csv$` to match that filename shape across dates. Adjust the extension and timestamp format to the exporter. A regex matches the filename shape. Calendar validation and a requested date or time range belong in the selection logic.

A selector needs an explicit match policy. For a single-file input, report zero matches and reject multiple matches unless the caller specifies how to select one. A job that selects the latest should define whether latest comes from the filename timestamp or object metadata, plus a tie rule. A multi-part table may deliberately read every match under SRC-PREFIX. Daily change files need an explicit order and ingestion state for replay or incremental processing. Record the exact keys read in run evidence.

Targets already have a concrete destination. Use parameters for an output name such as `masked/acme_member_elig_2026_09_20.csv`. A future target-name regex can validate that destination against a naming convention. Source discovery and target-name validation have different semantics.

## Review and reproducibility

Record the pipeline definition's identity separately from the identity of the effective configuration. A changed binding should be visible in run results and evidence, whether the value came from the command line, a default, or a file. When a file supplies a value, fingerprint the resolved binding so a later edit to the file cannot change what the earlier run records. Keep secret material in the existing secret mechanism. A parameter for `mask_secret_ref` supplies a reference, with evidence following the existing secret-handling rules.

## Reuse inside the file

A runtime parameter is a value a caller is invited to change. A named constant is fixed by the file under review. A `let` that takes arguments would let the author reuse a rule with explicit arguments at each call site. Those arguments are set in the file, not by the caller, so they are not runtime parameters. Those compile-time features can be designed separately. They let a team share a date-shift rule across columns without making its window adjustable from the command line. The existing `let` remains useful when the complete treatment is identical at every use site.
