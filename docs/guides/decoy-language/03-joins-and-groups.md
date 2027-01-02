# 3. Joins and groups

Status: current

## Foreign keys

When two tables share a key, the child's key has to be masked to the same value as the parent's,
or the join breaks. One line says so.

```decoy
decoy 1

pipeline {
  seed 7

  mask customers from csv("customers.csv", header: true) to csv("out/customers.csv") {
    customer_id : hash in customer_identity
    keep region
  }

  mask orders from csv("orders.csv", header: true) to csv("out/orders.csv") {
    order_id    : hash in order_identity
    customer_id <- customers.customer_id orphans preserve
    keep total
  }

  mask order_lines from csv("lines.csv", header: true) to csv("out/lines.csv") {
    order_id, customer_id <- orders.(order_id, customer_id) in order_keys orphans fail
    keep sku
  }
}
```

`customer_id <- customers.customer_id` reads "takes its value from". The parent table is masked
first and the child key gets the value its parent got.

`orphans` says what happens to a child row with no matching parent. It has no default, because
the right answer depends on your data:

| Policy | A child row with no parent |
|---|---|
| `preserve` | Keeps its original key |
| `remap` | Is masked the way the parent key is |
| `warn` | Keeps its key, and the run reports how many there were |
| `fail` | Stops the run |

`decoy validate` refuses some links that would leave a child key unmasked, with
`relationship_child_rule_mismatch` or `relationship_orphan_policy_unmasked`. For the first,
mask the parent key; in a YAML pipeline you can also write `strategy: from_parent` on the child
key. For the second, change the orphan policy: a link that keeps unmatched keys above needs a
policy below that allows them.

The parent key needs a namespace (`in customer_identity`). A key of several columns is written
with brackets on the parent side, and can name its own namespace with `in`.

Most masking runs with linked tables write each table as they go and check the keys before
anything is published, and a disk that fills fails the run with nothing published. A column that is
empty in every row is then text (`string`) in a Parquet output. If it is redacted with a number, it
has the type of that number, `int64` or `float64`. A job that holds its tables in memory writes
`null` for such a column.

### Write both ends of a link the same way

The two columns of a link write the key the same way. In a YAML pipeline, both have the same
`output_format`, or neither has one. If only one has it, or the two differ, `decoy validate` and
`decoy run` refuse the job and name the child column and the parent column, where their names can be shown. In this pipeline only
`parents.day` has one (an excerpt: the sources, targets and settings are left out):

```yaml
tables:
  - name: parents
    columns:
      - name: day
        strategy: passthrough
        logical_type: date
        parse_format: {id: date/iso8601/v1}
        output_format: {id: date/iso8601/v1}
  - name: orders
    columns:
      - name: seen
        strategy: passthrough
        logical_type: date
        parse_format: {id: date/iso8601/v1}
relationships:
  - parent: {table: parents, columns: [day]}
    children:
      - {table: orders, columns: [seen]}
    orphan_policy: preserve
    namespace: days
```

With this pipeline `decoy validate` exits 1:

```text
Config:
  fail: A declared column type is incompatible with its strategy or output format. At table 'orders', column 'seen'. It is linked to column 'day' of table 'parents'. Give both columns the same output_format, or give neither one.
```

`decoy run` exits 1 with the code `declared_type_strategy_incompatible`. Add the same
`output_format` line to `orders.seen` (or remove it from `parents.day`) and the job runs.

`decoy init` reads each file it is given. When a key has one name in one file and another name in
the next, give both columns the same namespace. Values join only when they also have the same
stored type.

The number `7` and the text `7` get different masked values. A CSV file gives every ID as text, and
`decoy init` writes `read_as_text` for the whole-number IDs of a Parquet file, so the two files
join. If you hand data over in place of a file, hand the IDs over as text too, and keep words such as
`NA` as text. pandas reads them as missing unless you say otherwise:

```python
orders = pd.read_csv("orders.csv", dtype=str, keep_default_na=False, na_values=[""])
decoy.mask(data={"orders": orders}, config="pipeline.decoy")
```

For `decoy run --duckdb-source`, store the ID as `VARCHAR` in the DuckDB table. If one column holds
numbers and the other text, `mask()` and `decoy run` warn with `namespace_key_types_differ` and name
both columns. They do not convert the table. If the two columns are the keys of a relationship, the
run is refused instead.

## Columns that must agree

Some columns only make sense together: a first name, a last name and an email built from them.

```decoy
decoy 1

pipeline {
  seed 7

  mask contacts from csv("contacts.csv", header: true) to csv("out/contacts.csv") {
    {first_name, last_name, email} : faker(composite_name_email)
    keep id
  }
}
```

The braces make one group: each row gets a name and an email that belong together.

### Addresses, and keeping the state

An address group replaces a city, a state and a ZIP code with one real combination, so the ZIP
code always belongs to the city and state next to it.

```decoy-mask
{city, state, zip} : faker(composite_city_state_zip, dtype: string)
```

Say `keep: [state]` when the state has to stay as it is, for example when a report counts rows
by state:

```decoy-mask
{city, state, zip} : faker(composite_city_state_zip, keep: [state], dtype: string)
```

The state still belongs to the group. It is written inside the braces, and it is never masked.
The city and ZIP code come from that state, and a masked city is never the row's own city.
`composite_address` takes `keep: [state]` the same way and adds a street address.

- `keep` here names columns of the group that stay as they are. It is not the `keep` of
  `truncate`, where `keep: tail` says which end of a value stays.
- Name every column of the group with the same `dtype`: `string` or `large_string`. The
  compiler gives that one type to each member, the kept one too.
- `keep: [state]` draws from the state as it is written. `TX` and `Texas` are two different
  keys, so the same Texas customer can get a different address within Texas under each spelling.
- A null state, or one the address table does not know (`Tex`, `AE`), keeps its value. The city
  and ZIP code for that row come from the whole table, and the run reports how many rows it was.
- A text input that holds the literal `N/A` in the state column keeps that text when the file is
  typed (Parquet, Arrow). A CSV reader treats `N/A` as an empty cell by default, and the
  state then stays empty.
