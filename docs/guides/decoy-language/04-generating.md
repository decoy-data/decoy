# 4. Generating data

Status: current

A `generate` block makes a table from nothing. Columns are defined with `=`.

```decoy
decoy 1

pipeline {
  seed 42

  generate customers rows 1000 to csv("customers.csv") {
    customer_id = sequence(10000, unique: true)
    first_name  = faker(first_name)
    email       = faker(email)
    tier        = categorical({None: 0.6, Silver: 0.3, Gold: 0.1})
    spend       = faker(random_int, faker_kwargs: {min: 1, max: 500})
    label       = concat(tier, '-', customer_id)
  }

  generate orders rows 3000 to csv("orders.csv") {
    order_id    = sequence(1)
    customer_id <- customers.customer_id
    placed_on   = faker(date_this_year)
    status      = categorical({New: 0.2, Paid: 0.5, Shipped: 0.3})
  }
}
```

| Written | Makes |
|---|---|
| `sequence(10000)` | 10000, 10001, ... |
| `faker(email)` | A fake value of that kind |
| `categorical({None: 0.6, Gold: 0.4})` | One of the values, with those shares |
| `constant("EU")` | The same value in every row |
| `name <- table.column` | A value drawn from another generated table, so the tables join |
| `name = expression` | A value computed from the columns above it |

`unique (a, b)` on its own line stops a pair of drawn columns from repeating.

A pipeline can hold both kinds of table. A masked table cannot hold a generator; the compiler
says so and points to a `generate` block.

## Running a generate pipeline

```
decoy init --preset generate -o generate.decoy    write a starter pipeline
decoy run generate.decoy --rows 5                 preview a few rows, write nothing
decoy run generate.decoy                          generate and write the targets
```

- **Paths.** A relative path in the file is read from the folder that holds the file.
- **Seed and key.** `seed` fixes a plain run. With `--master-key`, the key drives generation and
  the seed is not used for generated tables.
- **Memory.** Most column kinds stream, so a large table does not need to fit in memory. A
  `unique` column and a column with `min_per_parent` or `max_per_parent` are held in memory. If
  they exceed the memory budget, the run stops before it writes anything and exits 5.
- **More help.** `decoy explain generation` lists every column type and option, and
  `decoy validate compile generate.decoy --explain` shows the order the tables are built in.

To generate data shaped like a real file, fit it first:
[fit and generate](../shape-and-privacy/03-fit-and-generate.md). To score generated output
against a source, run `decoy report fidelity source.csv synthetic.csv --generate`.
