# 6. Coming from YAML

Status: current

A `.decoy` file compiles to exactly the YAML you would have written. `decoy convert` turns an
existing YAML pipeline into a `.decoy` program, and a `.decoy` file into the YAML it compiles to:

```
decoy convert pipeline.yaml                      print the program
decoy convert pipeline.yaml -o pipeline.decoy    write it to a file
decoy convert pipeline.decoy                     print the compiled YAML
decoy convert pipeline.decoy -o pipeline.yaml --json
```

The input's file name picks the direction. `--json` needs `-o`, so no program text goes into the
JSON result. A `.decoy` file with a problem, or with a rule still marked `?`, is refused with
exit 1: YAML cannot keep the mark. Remove each `?` after you check the rule, then convert.

The converter checks its own work. It compiles the program it wrote and compares the result with
your YAML as the engine sees it. If they differ it refuses, naming the block that would change,
rather than write something close.

A `date_format` on a date strategy comes out as `as date("...")`, and a plain integer or decimal
declaration (`logical_type` with its `parse_format`) as `as integer` or `as decimal(...)`. Any
other setting stays an option on the strategy.

## Checking the pipeline of a run

The evidence manifest of a `.decoy` run carries `compiled_pipeline_fingerprint`: the SHA-256 of
the YAML the compiler makes from the pipeline file. The manifest does not hold the YAML. To check
a manifest against a pipeline file:

1. Install the CLI version the manifest names in `cli_version`.
2. Make a new private folder, and write the YAML to a file that does not exist yet inside it.
   Add `--out-dir DIR` when the run used it: the converter then checks the output layout as the
   run did. The parent of `DIR` must exist. Nothing is written to `DIR`.

   ```
   dir=$(mktemp -d)
   decoy convert pipeline.decoy -o "$dir/pipeline.yaml"
   ```

3. Compare the SHA-256 of that file with `compiled_pipeline_fingerprint`, then delete the folder.

   ```
   shasum -a 256 "$dir/pipeline.yaml"
   rm -r "$dir"
   ```

Always name a new file. `convert -o` keeps the mode of a file that exists, and the YAML holds
every literal value of the pipeline; a new file is readable by you only. Compare the file, not
the printed text, which depends on the terminal's encoding.

`decoy report verify` does not recompute this digest, because another CLI version can compile the
same file to other YAML. A YAML run's manifest has no such field.

## Side by side

```yaml
version: 2
global_settings:
  seed: 42
sources:
  transactions:
    type: file
    format: csv
    has_header: true
    path: ./transactions.csv
tables:
  - name: transactions
    columns:
      - name: card_number
        strategy: fpe
        namespace: pan_identity
        provider_config:
          charset: digits
          validate_luhn: true
      - name: cvv
        strategy: redact
      - name: email
        strategy: faker
        provider: person_email
targets:
  transactions:
    type: file
    format: csv
    path: ./transactions_masked.csv
```

```decoy
decoy 1

pipeline {
  seed 42

  mask transactions from csv("./transactions.csv", header: true) to csv("./transactions_masked.csv") {
    card_number : fpe(charset: digits, validate_luhn: true) in pan_identity
    cvv         : redact
    email       : faker(person_email)
  }
}
```

## Where each YAML block went

| YAML | `.decoy` |
|---|---|
| `version: 2` | `decoy 1` (the compiler writes the config version) |
| `name:` | `pipeline <name> { }` |
| `global_settings.seed` | `seed 42` |
| `global_settings.mask_secret_ref` | `secret ref("...")` |
| other `global_settings` | `settings { }` |
| `sources`, `targets` | `from ...` and `to ...` on the table |
| `tables[].columns[]` | `column : strategy(...)` |
| `strategy: passthrough` | `keep column` |
| `provider`, `provider_config` | The first value and the options of the call |
| `namespace`, `deterministic`, `vault`, `when` | `in`, `deterministic`, `vaulted`, `when` after the call; `deterministic: false` on a `faker` rule is `positional`, which the engine refuses |
| `coherent_with` | `{a, b} : rule` |
| `provider_config: {keep: [state]}` on the masked members, and a `passthrough` entry for `state` | `{city, state, zip} : faker(..., keep: [state])`. The kept column goes inside the braces |
| `tables[].transforms[]` | `where`, `name = ...`, `sort by`, `limit`, `dedupe`, `drop` |
| `relationships` and `strategy: from_parent` | `child <- table.key orphans <policy>` |
| `tables[].generate_columns[]`, `row_count` | `generate <table> rows N { name = generator(...) }` |
| `type: reference` | `name <- table.column` |
| `pre_scan`, `post_scan` | `scan before(...)`, `scan after(...)`; `pre_scan.on_findings` is `on_findings:` inside `scan before` |
| `validators` | `expect <check>(...)` |
| `quarantine`, `scan_baseline`, `delivery` | `quarantine(...)`, `baseline(...)`, `delivery(...)` |
| `namespaces` | `namespace <name> for table.column` |
| `subset` | `subset { }` |
| anything else | `options { }` |

## What the converter will not write

| Your YAML has | Why it is refused |
|---|---|
| A relationship with no `namespace` | A link always carries one, so the pipeline would change |
| `quarantine` with `enabled: false` | Writing `quarantine(...)` turns it on; leave the block out instead |
| A `null` where a value is expected | The language has no spelling for it |
| An expression with `**`, `%`, `&` or attribute access | The language holds the engine's closed expression forms only |
| An address group whose members declare different `dtype` values | One `dtype` is written for the whole group, so the group has no `.decoy` form |

A refusal is exit 1 with the code `lang.not_convertible` and a reason that names the block, never
a value from your file. Nothing is written, and `-o` leaves an existing file as it was.
