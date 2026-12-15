Status: record (2026-12-11). One early measurement. Not a benchmark claim for other data, hardware or versions.

# Standard run: 10M rows, 3 tables, 8 cores and 32 GiB

This record holds the numbers that the site shows for the standard run. Every site figure is in
this file or can be computed from it. Throughput is input rows per second.

## 1. Result

| Item | Value |
|---|---|
| Total input rows | 10,000,000 |
| Median wall time | 174.43 s (174.426 s) |
| Median throughput | 57,331 input rows per second (10,000,000 / 174.426) |
| Slowest run | 181.09 s, 55,220 rows per second |
| Fastest run | 172.11 s, 58,104 rows per second |
| Median peak memory | 9.16 GiB (9,833,111,552 bytes) |
| Highest peak memory | 9.33 GiB (10,016,731,136 bytes) |
| Route | `sequential`, reason `pure_mask_fk`, all five runs |
| Correctness | all five runs passed the output check in section 6 |

## 2. Machine and limits

| Item | Value |
|---|---|
| Date | 2026-12-11, 08:50 US Central (CST) |
| CPU | Intel Core i9-10940X, 3.30 GHz, 26 host threads |
| Host memory | 43.1 GiB |
| OS | Ubuntu 22.04.5 under WSL2, kernel 6.18.58.1-microsoft-standard-WSL2 |
| CPU limit | 8 cores: `taskset -c 0-7` |
| Memory limit | 32 GiB: `systemd-run --user --scope -p MemoryMax=32G -p MemorySwapMax=0` (34,359,738,368 bytes) |
| Limit check | A probe inside the same limits printed `nproc` 8, affinity 8 and `memory.max` 34,359,738,368 |
| Engine memory budget | 8,589,934,592 bytes (8 GiB), source `auto`. The engine sets it to 25% of the limit. |
| Engine threads | 8, source `auto` |
| Load | Shared node. Load average before each run was 7.9 to 9.5. Cores 0 to 7 were not reserved. |

Peak memory is the largest sum of resident memory over all processes in the run's cgroup, sampled
every 50 ms. A short spike between samples can be missed.

## 3. Versions

| Item | Value |
|---|---|
| decoy-engine | 0.28.14, commit `760a2b6557cdfbebd188d4b20c79f2a39396e749` |
| decoy-engine-native | 0.2.0 |
| decoy CLI | 0.1.0, commit `0a27fdb0e4c43a0ae4e7b8633a27d4ee2ef8f4c9` |
| Python | 3.12.16 |
| pyarrow | 26.0.1 |
| pandas | 2.3.3 |

## 4. Fixture

Three Parquet tables, 12 columns each (36 in all), made once from seed 20261211 and not timed.
Foreign keys: `orders.customer_id` points to `customers.customer_id`, and `order_items.order_id`
points to `orders.order_id`. Every child row has a parent.

Tables: `customers` 1,000,000 rows, `orders` 3,000,000, `order_items` 6,000,000. Total 10,000,000.

Column types: integer ids, names, emails, phones, street addresses, cities, states, zip codes,
dates, decimal amounts, status codes and free-text notes. Input and output are Parquet.

## 5. Command and pipeline

Run in a fresh directory that holds `in/` (the three input files) and an empty `out/`.
`DECOY_MASK_SECRET` holds the mask secret. Its value does not change the speed.

    systemd-run --user --scope --quiet -p MemoryMax=32G -p MemorySwapMax=0 \
        taskset -c 0-7 decoy run standard_run.decoy --json

Method: one discarded warmup run, then five measured runs. Each run is a new process. OS file
caches stay on. Wall time covers the whole process: start, validate, read, mask, write.

Pipeline `standard_run.decoy`:

    decoy 1
    pipeline standard_run {
      seed 20261211
      secret ref("env:DECOY_MASK_SECRET")
      let shift = date_shift(min_days: -30, max_days: 30) in dates
      mask customers from parquet("in/customers.parquet") to parquet("out/customers.parquet") {
        customer_id    : hash in customer_identity
        first_name     : faker(person_first_name) in first_names deterministic
        last_name      : faker(person_last_name) in last_names deterministic
        email          : faker(person_email) in emails deterministic
        phone          : faker(person_phone) in phones deterministic
        street_address : faker(address_street) in streets deterministic
        city           : faker(address_city) in cities deterministic
        state          : faker(address_state) in states deterministic
        zip            : faker(address_zip) in zips deterministic
        birth_date     : shift
        notes          : redact
        keep status
      }
      mask orders from parquet("in/orders.parquet") to parquet("out/orders.parquet") {
        order_id        : hash in order_identity
        customer_id     <- customers.customer_id orphans fail
        order_date, ship_date : shift
        shipping_street : faker(address_street) in streets deterministic
        shipping_city   : faker(address_city) in cities deterministic
        shipping_zip    : faker(address_zip) in zips deterministic
        notes           : redact
        keep status, total_amount, tax_amount, currency
      }
      mask order_items from parquet("in/order_items.parquet") to parquet("out/order_items.parquet") {
        item_id      : hash in item_identity
        order_id     <- orders.order_id orphans fail
        shipped_date : shift
        notes        : redact
        keep product_sku, product_name, quantity, unit_price, discount, line_total, item_status, warehouse_code
      }
    }

## 6. The five measured runs

| Run | Wall s | Rows per second | Peak memory bytes | Peak memory GiB | Route | Output check |
|---|---|---|---|---|---|---|
| 1 | 172.105 | 58,104 | 9,869,258,752 | 9.19 | sequential / pure_mask_fk | pass |
| 2 | 173.959 | 57,485 | 9,732,067,328 | 9.06 | sequential / pure_mask_fk | pass |
| 3 | 175.585 | 56,952 | 10,016,731,136 | 9.33 | sequential / pure_mask_fk | pass |
| 4 | 181.092 | 55,220 | 9,833,111,552 | 9.16 | sequential / pure_mask_fk | pass |
| 5 | 174.426 | 57,331 | 9,804,636,160 | 9.13 | sequential / pure_mask_fk | pass |
| Median | 174.426 | 57,331 | 9,833,111,552 | 9.16 | | |

Rows per second is 10,000,000 divided by the wall time of that run. The median wall time is the
third of the five sorted times (172.105, 173.959, 174.426, 175.585, 181.092). The median peak
memory is the third of the five sorted values and comes from run 4, not run 5.

Output check, not timed. A run counts only if row counts and order match the input, every
child key joins to its masked parent, no original email appears in the output, name pairs match
the original in at most 0.1% of rows, and phones, streets, dates and notes changed while status
codes and amounts did not.

## 7. Limits of this number

- One node, one day, one run set. The five runs span 172 to 181 s, about 5%.
- The node was shared and under load. Repeat runs of the same job on it varied by about 20%.
- The engine kept the whole job in memory (route `sequential`). A separate test of the same data
  without the `<-` foreign-key form took the chunked route in 65.6 s and peaked at 1.6 GiB. It dropped the
  declared relationship, so it is not a like-for-like figure.
- One single-trial thread check on this shared node took 24.2 s on 1 thread and 20.7 s on 8 for 1M rows. One trial is not enough to judge thread scaling.
- With a memory limit of 8 GiB, a separate test of the same job was killed under that cap.
- Rerun after speed work lands. Do not compare with other hardware or versions.

## 8. Raw data

The raw driver output (per-run timings, load averages, route probes) stays private. The driver
and fixture generator are in the engine repository, branch `bench/standard-run-2026-12-11`,
`scripts/bench-standard-run/`, commit `24cb62d229a5b5407170e8ac9752dafe0d06a60a`.

## 9. Machine-readable copy

The file `2026-12-11-standard-run-8c32g.json` in this folder is a public extract of the raw driver output. A `jq` filter builds each object from an allowed list of keys. Load averages, the cgroup path, the lock block, stderr tails, per-table and phase timings and other machine fields are left out. The extract adds a `schema` tag (`standard-run-record/v1`) and a `source` block. Nobody types a number into it. All six runs are kept: the warmup (label `warmup`) and the five measured runs.

Source of the raw file:

| Item | Value |
|---|---|
| Repository | `decoy-data/decoy-engine` |
| Tag | `archive/bench/standard-run-2026-12-11` |
| Commit | `24cb62d229a5b5407170e8ac9752dafe0d06a60a` |
| Path | `scripts/bench-standard-run/results/2026-12-11-dell-8c32g.json` |
| SHA-256 of the raw file | `1c36595295b88f4a05bac6d8b165990c89ce62ddd79d7f2d946e86eb96807422` |
| `jq --version` | `jq-1.6` |

The raw file stays in the engine repository. It is not copied here.

Filter (save it as `filter.jq`):

    {
      schema: "standard-run-record/v1",
      source: {
        repository: "decoy-data/decoy-engine",
        commit: $commit,
        path: $path,
        sha256: $sha
      },
      spec: {
        tables: {
          customers: .spec.tables.customers,
          orders: .spec.tables.orders,
          order_items: .spec.tables.order_items
        },
        total_rows: .spec.total_rows,
        columns_per_table: .spec.columns_per_table,
        input_format: .spec.input_format,
        output_format: .spec.output_format,
        config: .spec.config,
        runs_measured: .spec.runs_measured,
        runs_warmup: .spec.runs_warmup
      },
      date_cst: .date_cst,
      engine: {
        git_sha: .engine.git_sha,
        cli_git_sha: .engine.cli_git_sha,
        versions: {
          "decoy-engine": .engine.versions["decoy-engine"],
          "decoy-engine-native": .engine.versions["decoy-engine-native"],
          decoy: .engine.versions.decoy,
          pyarrow: .engine.versions.pyarrow,
          pandas: .engine.versions.pandas,
          python: .engine.versions.python
        }
      },
      hardware: {
        cpu_model: .hardware.cpu_model,
        os: .hardware.os,
        kernel: .hardware.kernel,
        host_threads: .hardware.host_threads,
        host_mem_gib: .hardware.host_mem_gib
      },
      cap: {
        requested: {
          cpus: .cap.requested.cpus,
          memory_max: .cap.requested.memory_max,
          swap_max: .cap.requested.swap_max
        },
        applied_probe: {
          nproc: .cap.applied_probe.nproc,
          sched_getaffinity: .cap.applied_probe.sched_getaffinity,
          "memory.max": .cap.applied_probe["memory.max"]
        }
      },
      all_correct: .all_correct,
      summary: {
        wall_s_median: .summary.wall_s_median,
        wall_s_max: .summary.wall_s_max,
        wall_s_min: .summary.wall_s_min,
        rows_per_s_median: .summary.rows_per_s_median,
        rows_per_s_at_max_wall: .summary.rows_per_s_at_max_wall,
        peak_rss_bytes_median: .summary.peak_rss_bytes_median,
        peak_rss_bytes_max: .summary.peak_rss_bytes_max
      },
      runs: [ .runs[] | {
        label: .label,
        exit_code: .exit_code,
        correct: .correct,
        wall_s: .wall_s,
        rows_per_s: .rows_per_s,
        peak_rss_bytes: .peak_rss_bytes,
        route: {
          execution_mode: .route.execution_mode,
          route_reason: .route.route_reason
        },
        resources: {
          max_memory_bytes: .resources.max_memory_bytes,
          max_memory_source: .resources.max_memory_source,
          threads: .resources.threads,
          threads_source: .resources.threads_source
        }
      } ]
    }

Command, run from a CLI checkout with an engine checkout at `<engine checkout>`:

    C=24cb62d229a5b5407170e8ac9752dafe0d06a60a
    P=scripts/bench-standard-run/results/2026-12-11-dell-8c32g.json
    git -C <engine checkout> show $C:$P \
      | jq -S --indent 2 -f filter.jq --arg commit $C --arg path $P \
          --arg sha 1c36595295b88f4a05bac6d8b165990c89ce62ddd79d7f2d946e86eb96807422 \
      > docs/records/2026-12-11-standard-run-8c32g.json

The output must match the committed file byte for byte. `jq` on it gives `summary.wall_s_median` 174.42624519695528 and `summary.rows_per_s_median` 57330.821911051244, the values in section 1.
