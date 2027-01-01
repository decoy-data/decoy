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

A `date_format` on a date strategy comes out as `as date("...")`, and a plain integer, decimal or
string declaration (`logical_type` with its `parse_format`) as `as integer`, `as decimal(...)` or
`as text`. Any other setting stays an option on the strategy.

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
| `strategy: passthrough` | `keep column`; with a plain integer declaration, `column as integer : passthrough`; with a plain decimal one, `column as decimal(precision: 9, scale: 2) : passthrough` |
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

## Words for no value

In a CSV column with a `logical_type`, only an empty field is empty. A word such as `NA`, `n/a` or
`null` is text. A text column keeps or masks it. A number, date or currency column follows
`error_policy`: `fail` (the default) stops the run, and `null` empties the cell and counts it.
Setting such rows aside (`error_policy: quarantine`) is not available yet. The run says how many
cells `null` emptied in each column, as the warning `cells_emptied`. To read some words as empty
cells, list them:

```yaml
- name: age
  strategy: passthrough
  logical_type: integer
  parse_format: {id: integer/ascii/v1}
  sentinel_to_null: {id: sentinel/exact/v1, values: ["NA", "n/a"]}
```

In the language, `sentinel_to_null` and `error_policy` are arguments of the strategy:

```text
age as integer : passthrough(sentinel_to_null: {id: "sentinel/exact/v1", values: ["NA", "n/a"]})
score as integer : passthrough(error_policy: "null")
```

To keep such words as they are, declare the column as text. In YAML:

```yaml
- name: units
  strategy: passthrough
  logical_type: string
  parse_format: {id: string/exact/v1}
```

In the language: `units as text : passthrough`. `sentinel_to_null` works with it in the same way.

A column with no `logical_type` reads such words as empty cells, as before. An `as date("...")` clause
sets the date format and declares no `logical_type`.

The run also says how many cells a listed word emptied, as a note (`sentinel_cells_emptied`): you
asked for it, so it is not a warning. The terminal prints it as `Note:`. In `--json`, the run
result and evidence it is an entry in `warnings` with that code.

## Typed columns with --chunked

`decoy run --chunked` takes a column whose `logical_type` is `string`, `integer` or `date`
(`as text` and `as integer` in a `.decoy` file), with `error_policy` `fail` or `null`. A finished
run has the same values and row counts as without `--chunked`.

- With `fail`, a bad value stops the run and nothing is written, also when it is late in the file.
- With `null`, the cell becomes empty, is counted, and the run goes on.

A `decimal` or `currency` type and `output_format` need the whole
table. `--chunked` refuses them with `streaming_unavailable`, so run such a file without it.

## Options of a column group

The columns of a `coherent_with` group share their options: an option written on any one of them
counts for the group. Write one value for an option, on one column or the same on each. Two different
values are refused, also between two groups that a relationship links. A `keep` list stays on every
masked member of an address group. A `{a, b}` group in the language has one set of options.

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
