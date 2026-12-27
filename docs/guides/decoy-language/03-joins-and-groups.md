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

A child key that keeps an unmatched value stays unmasked in every table below it. So a link with
`remap` or `fail` cannot follow a link with `preserve` or `warn` on the same masked key. It is
refused with `relationship_orphan_policy_unmasked`. Give both links `preserve` or `warn`, or
use `remap` or `fail` on the one above.

In a YAML pipeline the child key also names a strategy, but that strategy does not run: the value
comes from the parent. A child that names a masking strategy under a parent key that can stay
unmasked is refused with `relationship_child_rule_mismatch`. Mask the parent key, or write
`strategy: from_parent` on the child.

The parent key needs a namespace (`in customer_identity`). A key of several columns is written
with brackets on the parent side, and can name its own namespace with `in`.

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
