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
| Shared node | Other jobs ran on the node. Load average before each run was 7.9 to 9.5. Cores 0 to 7 were not reserved. |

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

| Table | Rows | Share |
|---|---|---|
| `customers` | 1,000,000 | 10% |
| `orders` | 3,000,000 | 30% |
| `order_items` | 6,000,000 | 60% |
| Total | 10,000,000 | 100% |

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

Output check, not timed. A run counts only if all of these hold:

1. Output row counts equal input row counts for every table, and row order is kept.
2. Foreign keys still join: each masked child key equals the masked parent key of the same
   original key, for all rows.
3. No original email appears in an output email, and customer notes carry no `@`.
4. A masked first and last name pair equals the original pair in under 0.1% of rows.
5. Phones and street addresses changed, dates shifted, notes redacted, status codes and amounts
   unchanged.

## 7. Limits of this number

- One node, one day, one run set. The 5 runs span 172 to 181 s, about 5%.
- The node was shared and under load. Other runs of the same job on the same node varied by
  about 20%.
- The engine kept the whole job in memory (route `sequential`). The same data written without
  the `<-` foreign-key form took the chunked route in 65 s and 1.6 GiB in a separate test. That
  test dropped the declared relationship, so it is not a like-for-like figure.
- Run time is mostly Python glue around native kernels. More threads did not help: 1M rows took
  24.2 s on 1 thread and 20.7 s on 8.
- With a memory limit of 8 GiB, a separate test of the same job was killed by the kernel at about 8.4 GB.
- This number must be rerun after speed work lands. Do not compare it with a run on other
  hardware or other versions.

## 8. Raw data

The raw driver output (per-run timings, load averages, per-table times, route probes) stays
private. Only the figures above are published. The driver and the fixture generator are in the
engine repository on branch `bench/standard-run-2026-12-11`, under `scripts/bench-standard-run/`,
commit `24cb62d229a5b5407170e8ac9752dafe0d06a60a`.
