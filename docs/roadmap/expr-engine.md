# Expression engine (row EXPR-ENGINE)

Status: proposal

Part of the roadmap: [ROADMAP.md](../ROADMAP.md). Row EXPR-ENGINE is in the Later (1.x) table of the
[mask group](groups/mask.md). Path shorthand (`E:`, `C:`, vault) is defined in the roadmap.

This proposal covers five masking strategies: `formula`, `derived`, `derived_aggregate`,
`grouped_series` and `windowed_date`. In 0.1.0 all five are named pandas exceptions (decided 2026-12-02,
night). This row is the 1.x work that moves them off pandas.

## How it is now

- **`formula`** runs per row in Python. Each cell goes through `safe_eval`, which allows `re`,
  `random` and f-strings (`E:src/decoy_engine/transforms/formula.py`).
- **`derived`** parses a closed Lark grammar and then evaluates it per row
  (`E:src/decoy_engine/transforms/derived.py`).
- **`derived_aggregate`, `grouped_series` and `windowed_date`** group or window the rows in pandas, then
  loop over the groups or windows in Python.
- **Size.** The five transforms are about 1,150 lines. With their plan checks they are about 2,450 lines.
- **Out-of-core route.** It declines all five. `formula` and `derived` decline with
  `out_of_core_dynamic_output_type_unsupported`. The other three decline with
  `out_of_core_cross_row_strategy_unsupported`.
- **Native routes.** They decline all five with `kernel_less_expression`.

## Problems

1. **Speed.** Every cell is a Python call.
2. **Type drift.** Values pass through pandas dtypes, so the output type can differ from the source
   type. The TYPE-ROUNDTRIP matrix found that `formula` turns an integer source column into a double.
3. **No large jobs.** The out-of-core route declines all five strategies, so a job that uses one of them
   must fit in memory.

## How it would be

1. Compile the closed `derived` grammar to DuckDB SQL expressions.
2. Compile the group and window strategies to SQL: `GROUP BY` for the group strategies, and window
   functions (`OVER (PARTITION BY ... ORDER BY ...)`) for the window strategies.
3. DuckDB reads the Arrow input with no copy, runs in parallel, spills to disk when memory is short,
   and returns Arrow with a declared output type.
4. `formula` has two options:
   - (a) Keep the per-row Python evaluation, but read and write Arrow with a declared output type. This
     fixes the types, not the speed. About one slice.
   - (b) Compile a fast subset of `formula` to SQL, and use (a) for any expression outside that subset.

## Why

- **Speed.** DuckDB runs vectorized and on many threads.
- **Exact types.** Each output column has a declared type, and no pandas dtype sits in between.
- **Large jobs.** DuckDB spills to disk, so the out-of-core route can accept these strategies.
- **No new dependency.** DuckDB is already a required dependency of the engine.

## Risks

- **It is a rewrite.** The new path needs its own proof: fixed test vectors for each strategy, written
  to the type and value rule from row ORACLE-SPEC. Byte parity with the pandas path is a cross-check,
  not the proof.
- **`formula` with `random`.** The same seed must give the same values as today.
- **Numeric and NULL rules.** DuckDB and Python differ on some numeric and NULL behavior. Each difference needs a written rule before
  the slice that it touches is built.

## Size

- About 400 to 800 lines for the compiler plus the group and window strategies.
- About 10 to 15 half-day slices.

## Open design questions

1. **DuckDB or Polars.** The engine had a Polars masking adapter and removed it (engine #168,
   2026-09-21). Pandas then became the only masking substrate. The subset code still uses the Polars
   library. A plan that picks Polars must say what is different this time.
2. **What `formula` becomes.** Option (a) only, option (b) with (a) as the fallback, or a narrower
   `formula` language.

## When

1.x, after the 0.1.0 build. The row comes after ARROW-MOVE and ORACLE-SPEC.
