# RUN-STREAM M1: how far `decoy run` streams, and what it costs

Status: record

Slice M1b of row 63a (plan: engine branch `plan/run-stream-tail`, `docs/plans/2026-11-25-run-stream.md`, section 18.4). This record holds the measurements. It changes no product code.

## Setup

| Item | Value |
|---|---|
| CLI head | `061037a7` (includes S2b, #562) |
| Engine | `decoy-engine` 0.28.13 (E7 and E8 included), the version the CLI pins |
| Driver | `scripts/bench/run_stream_m1.py` (M1a) |
| Mac | Mac mini, Apple M4, 10 cores, 16 GB, macOS arm64, Python 3.10.20 |
| Dell | Dell 5820 under WSL2, 26 threads, 43 GB in WSL, x86_64 Linux, Python 3.10.20 |
| Companion | Absent on both hosts. Probe output on each: `present=False, ok=False, reason='absent'` (ABI expected `decoy-native-abi-4`). So each host ran one pass, every cell with `--no-native`, `native_mode: no_native`. All numbers are the Python (pandas) path. |
| Rounds | 3 per cell. Sizes 1M, 4M, 10M, 16M rows. |
| Fixture | `customers`, Parquet and the same rows as CSV, from `scripts/bench/fixtures.py`. Seeds: 20261124 for fixture generation (the default in `scripts/bench/fixtures.py`), 42 for the masking pipeline. Mask rules: `hash` on email, `redact` on ssn and street, the rest kept. |
| Raw lines | Kept at `~/decoy-evidence/run-stream-m1b-2026-12-08/` on the devbox, not in the repo. 61 JSON lines per host (1 preflight at 2,000 rows plus 60 measured). All 122 lines have `usable: true`, `exit: 0`. |

Commands, run through `vm-run` on each node (the checkout there is the CLI at the head above):

```
python -u -m scripts.bench.run_stream_m1 sweep --sizes 1M,4M,10M,16M --dir $HOME/m1data/fx --out $HOME/m1data/lines.jsonl --rounds 3
```

The FK cells ran on the Dell with the engine tag `v0.28.13` scripts, in the CLI venv with engine 0.28.13:

```
python scripts/fk_memory_probe.py --mode sequential   --sweep 10000,100000,1000000 --json
python scripts/fk_memory_probe.py --mode out_of_core  --sweep 10000,100000,1000000 --json
```

Each command ran 3 times. The probe printed its text table even with `--json`, so the FK numbers below come from that table.

Memory unit: all sizes in this record are decimal gigabytes (GB, 10^9 bytes). The sweep tables are bytes divided by 10^9. The FK probe and the revision 6.5 record print MiB; those values are converted (MiB times 1.048576 divided by 1000).

Load readings, noted by the operator from `uptime` at the start and the end of each sweep (the nodes are shared):

- Dell: load average 5.5 at the start of the sweep and 18 at the end.
- Mac: load average 70 at the start and 1.6 at the end.

The 10M Parquet plain cell on the Mac is the only cell flagged high variance (max over 1.5 times min): rounds took 79.18, 82.33 and 53.06 s. The record does not say why. The load readings are two points per sweep, not a per-round measurement.

## Rule checks (AT-M1c)

1. Every number comes from a line with `usable: true`. Yes: no line is unusable on either host.
2. Each plain Parquet cell at 4M rows or more has `streamed: true` (`route_mode` is `chunked` and `sink` is `used`). Yes, on both hosts: 4M, 10M and 16M, and the thread cells.
3. Each `--chunked` cell, Parquet and CSV, has `streamed: true`. Yes, on both hosts.
4. Not applicable (this is the post-S2a run).
5. Every plain CSV cell was `streamed`. No finding to report.
6. Every line carries `native_mode`. The companion is absent on both hosts, so one pass each is the full set. The probe output is in the setup table.

No rule broke. One extra fact: the 2,000-row preflight cell (plain Parquet) ran `route_mode: full_frame`, label `pandas (legacy adapter)`, `sink: used`. It is below the streaming threshold and is not a measured cell.

## Mac results (Mac mini, 16 GB)

| Rows | Source | Mode | Threads | n | Wall s median (min-max) | Peak RSS GB median (min-max) | route_mode | sink | streamed | route_label | native | native_mode | Note |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 1M | parquet | plain | default | 3 | 12.8 (12.7-14.1) | 1.12 (1.11-1.14) | chunked | used | true | pandas (streamed lane) | pandas | no_native |  |
| 1M | parquet | chunked | default | 3 | 14.2 (13.5-14.3) | 0.91 (0.76-0.92) | chunked | used | true | chunked stream (pandas) | pandas | no_native |  |
| 1M | csv | plain | default | 3 | 22.1 (20.9-23.7) | 1.21 (1.16-1.24) | chunked | used | true | pandas (streamed lane) | pandas | no_native |  |
| 1M | csv | chunked | default | 3 | 21.7 (21.0-22.1) | 0.91 (0.87-0.92) | chunked | used | true | chunked stream (pandas) | pandas | no_native |  |
| 4M | parquet | plain | default | 3 | 41.2 (40.9-41.2) | 2.25 (2.23-2.25) | chunked | used | true | pandas (streamed lane) | pandas | no_native |  |
| 4M | parquet | chunked | default | 3 | 43.1 (41.0-45.3) | 1.48 (1.44-1.50) | chunked | used | true | chunked stream (pandas) | pandas | no_native |  |
| 4M | csv | plain | default | 3 | 86.3 (83.9-88.8) | 1.50 (1.40-1.78) | chunked | used | true | pandas (streamed lane) | pandas | no_native |  |
| 4M | csv | chunked | default | 3 | 83.5 (75.3-84.0) | 1.40 (1.14-1.40) | chunked | used | true | chunked stream (pandas) | pandas | no_native |  |
| 10M | parquet | plain | default | 3 | 79.2 (53.1-82.3) | 3.01 (2.99-3.01) | chunked | used | true | pandas (streamed lane) | pandas | no_native | high variance |
| 10M | parquet | chunked | default | 3 | 54.2 (50.3-57.8) | 2.25 (2.17-2.26) | chunked | used | true | chunked stream (pandas) | pandas | no_native |  |
| 10M | csv | plain | default | 3 | 89.9 (89.8-90.9) | 3.11 (3.11-3.11) | chunked | used | true | pandas (streamed lane) | pandas | no_native |  |
| 10M | csv | chunked | default | 3 | 92.4 (92.1-96.4) | 2.15 (2.13-2.16) | chunked | used | true | chunked stream (pandas) | pandas | no_native |  |
| 16M | parquet | plain | default | 3 | 77.1 (76.9-77.3) | 3.70 (3.70-3.73) | chunked | used | true | pandas (streamed lane) | pandas | no_native |  |
| 16M | parquet | chunked | default | 3 | 77.9 (77.2-78.2) | 3.00 (2.99-3.01) | chunked | used | true | chunked stream (pandas) | pandas | no_native |  |
| 16M | csv | plain | default | 3 | 143.2 (143.0-143.2) | 3.84 (3.79-3.85) | chunked | used | true | pandas (streamed lane) | pandas | no_native |  |
| 16M | csv | chunked | default | 3 | 147.3 (146.8-147.3) | 2.89 (2.88-2.90) | chunked | used | true | chunked stream (pandas) | pandas | no_native |  |
| 4M | parquet | plain | 1 | 3 | 20.7 (20.1-23.4) | 2.07 (2.07-2.12) | chunked | used | true | pandas (streamed lane) | pandas | no_native |  |
| 4M | parquet | plain | 8 | 3 | 20.8 (20.2-23.4) | 2.22 (2.20-2.23) | chunked | used | true | pandas (streamed lane) | pandas | no_native |  |
| 16M | parquet | plain | 1 | 3 | 78.0 (78.0-78.5) | 3.51 (3.50-3.52) | chunked | used | true | pandas (streamed lane) | pandas | no_native |  |
| 16M | parquet | plain | 8 | 3 | 77.0 (76.7-81.8) | 3.75 (3.68-3.77) | chunked | used | true | pandas (streamed lane) | pandas | no_native |  |

## Dell results (WSL2, Linux)

| Rows | Source | Mode | Threads | n | Wall s median (min-max) | Peak RSS GB median (min-max) | route_mode | sink | streamed | route_label | native | native_mode | Note |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 1M | parquet | plain | default | 3 | 24.4 (24.4-28.4) | 1.32 (1.27-1.34) | chunked | used | true | pandas (streamed lane) | pandas | no_native |  |
| 1M | parquet | chunked | default | 3 | 31.3 (31.2-31.5) | 0.97 (0.96-0.99) | chunked | used | true | chunked stream (pandas) | pandas | no_native |  |
| 1M | csv | plain | default | 3 | 38.5 (37.7-40.1) | 1.19 (1.17-1.20) | chunked | used | true | pandas (streamed lane) | pandas | no_native |  |
| 1M | csv | chunked | default | 3 | 41.1 (39.7-41.2) | 0.76 (0.76-0.77) | chunked | used | true | chunked stream (pandas) | pandas | no_native |  |
| 4M | parquet | plain | default | 3 | 74.8 (74.0-75.0) | 1.92 (1.91-2.14) | chunked | used | true | pandas (streamed lane) | pandas | no_native |  |
| 4M | parquet | chunked | default | 3 | 88.8 (84.8-92.9) | 1.50 (1.50-1.52) | chunked | used | true | chunked stream (pandas) | pandas | no_native |  |
| 4M | csv | plain | default | 3 | 151.6 (143.5-164.8) | 2.06 (2.04-2.06) | chunked | used | true | pandas (streamed lane) | pandas | no_native |  |
| 4M | csv | chunked | default | 3 | 163.1 (162.1-165.9) | 1.25 (1.24-1.25) | chunked | used | true | chunked stream (pandas) | pandas | no_native |  |
| 10M | parquet | plain | default | 3 | 191.8 (191.3-201.3) | 2.48 (2.46-2.64) | chunked | used | true | pandas (streamed lane) | pandas | no_native |  |
| 10M | parquet | chunked | default | 3 | 188.3 (181.8-204.2) | 2.25 (2.24-2.30) | chunked | used | true | chunked stream (pandas) | pandas | no_native |  |
| 10M | csv | plain | default | 3 | 318.4 (310.2-318.5) | 2.57 (2.38-2.58) | chunked | used | true | pandas (streamed lane) | pandas | no_native |  |
| 10M | csv | chunked | default | 3 | 304.6 (294.9-314.4) | 2.06 (2.05-2.07) | chunked | used | true | chunked stream (pandas) | pandas | no_native |  |
| 16M | parquet | plain | default | 3 | 272.7 (270.7-283.6) | 3.20 (3.17-3.22) | chunked | used | true | pandas (streamed lane) | pandas | no_native |  |
| 16M | parquet | chunked | default | 3 | 305.8 (275.1-388.6) | 3.08 (3.06-3.09) | chunked | used | true | chunked stream (pandas) | pandas | no_native |  |
| 16M | csv | plain | default | 3 | 630.3 (621.0-638.2) | 3.10 (3.09-3.11) | chunked | used | true | pandas (streamed lane) | pandas | no_native |  |
| 16M | csv | chunked | default | 3 | 547.0 (504.1-636.1) | 2.82 (2.81-2.84) | chunked | used | true | chunked stream (pandas) | pandas | no_native |  |
| 4M | parquet | plain | 1 | 3 | 71.8 (70.6-72.8) | 1.98 (1.72-1.99) | chunked | used | true | pandas (streamed lane) | pandas | no_native |  |
| 4M | parquet | plain | 8 | 3 | 71.3 (71.0-74.6) | 2.17 (2.10-2.17) | chunked | used | true | pandas (streamed lane) | pandas | no_native |  |
| 16M | parquet | plain | 1 | 3 | 298.7 (297.6-329.1) | 3.01 (2.90-3.02) | chunked | used | true | pandas (streamed lane) | pandas | no_native |  |
| 16M | parquet | plain | 8 | 3 | 322.9 (301.6-336.3) | 3.10 (2.92-3.18) | chunked | used | true | pandas (streamed lane) | pandas | no_native |  |

## FK cells on the Dell (SEQ against OOC)

A chain of 3 tables, N rows per table, 16 payload columns. Median of 3 rounds, with min to max in brackets. The probe prints MiB; the values here are converted to GB. SEQ is `sequential` (one table at a time in memory). OOC is `out_of_core` (DuckDB route, Parquet in and out).

| Rows per table | Route | Peak RSS GB | Mask time s | Peak temp disk GB | FK parity |
|---|---|---|---|---|---|
| 10,000 | SEQ | 0.26 (0.25-0.26) | 1.5 (1.3-1.7) | n/a | n/a |
| 10,000 | OOC | 0.26 (0.26-0.27) | 1.9 (1.7-2.1) | 0.003 (0.003-0.003) | ok |
| 100,000 | SEQ | 0.51 (0.48-0.51) | 12.0 (11.6-13.4) | n/a | n/a |
| 100,000 | OOC | 0.44 (0.43-0.44) | 13.0 (12.9-16.3) | 0.029 (0.029-0.036) | ok |
| 1,000,000 | SEQ | 2.97 (2.97-2.97) | 145.0 (141.6-161.4) | n/a | n/a |
| 1,000,000 | OOC | 1.27 (1.26-1.27) | 130.3 (122.6-151.7) | 0.359 (0.302-0.359) | ok |

## What this shows

1. How far plain `decoy run` streams. On both hosts every plain run from 1M rows up, Parquet and CSV, took the chunked route with the sink (`streamed: true`). The label is `pandas (streamed lane)`. Only the 2,000-row preflight stayed resident.
2. Memory. Plain peak RSS at 16M rows is 3.20 GB (Parquet) and 3.10 GB (CSV) on the Dell, and 3.70 GB and 3.84 GB on the Mac. It grows slowly with size: Parquet plain on the Dell goes 1.32 GB at 1M, 1.92 GB at 4M, 2.48 GB at 10M, 3.20 GB at 16M. `--chunked` median peak RSS is lower than plain at the same size by 0.098 to 0.957 GB across the matched default-thread cells.
3. Threads. For plain single-table Parquet at 4M and 16M rows, `--threads 1` against `--threads 8` showed no consistent wall-time gain: 4M rows 71.8 s and 71.3 s on the Dell, 20.7 s and 20.8 s on the Mac; at 16M the differences are inside the spread between rounds and not in one direction. The FK sweep did not compare thread counts, and the CLI also passes the setting to DuckDB as `out_of_core_threads`, which these cells do not test. No host has a healthy companion, so the native thread gain is not measured here (AT-C2d stays with the release gate).
4. The owner's 10M end-to-end run (plain Parquet, 10M rows): 192 s on the Dell and 79 s on the Mac (median; Mac range 53 to 82 s, see the variance note above).
5. Format. CSV is slower than Parquet by about 2 times at 4M and above on the Dell (16M plain: 630 s against 273 s) and about 1.9 times on the Mac (143 s against 77 s).
6. Host gap. The Mac is 1.75 to 4.40 times faster than the Dell in wall time across matched cells. The Dell is WSL2 and shared with test runs, so do not read the ratio as a hardware ratio.
7. FK jobs. At 1M rows per table, OOC peaks at 1.27 GB against 2.97 GB for SEQ (2.3 times less) in about the same time (130 s against 145 s). At 100k rows OOC uses 14 percent less memory; at 10k rows the two are equal. OOC peak temp disk is 0.36 GB at 1M rows. FK parity is ok on every OOC run.

## Against revision 6.5 (section 1 of the old plan)

Revision 6.5 measured on GCP `decoy-test-6` (8 vCPU, 32 GB), CLI `994bc7a`, Python path, with a four-column table. This run uses a wider table and different hosts, so only the shape compares, not the exact values.

| Cell (16M rows) | Rev 6.5 wall s / peak GB | Dell now | Mac now |
|---|---|---|---|
| Parquet plain | 240 / 5.30 (resident, legacy adapter) | 273 s / 3.20 GB (streamed) | 77 s / 3.70 GB (streamed) |
| Parquet `--chunked` | 219 / 1.18 | 306 s / 3.08 GB | 78 s / 3.01 GB |
| CSV plain | 279 / 7.14 (resident) | 630 s / 3.10 GB (streamed) | 143 s / 3.84 GB (streamed) |
| CSV `--chunked` | 262 / 0.51 | 547 s / 2.82 GB | 147 s / 2.89 GB |

The change that matters: plain runs now stream, so plain peak RSS dropped from 5.30 and 7.14 GB to 3.10 to 3.84 GB. The `--chunked` peak is higher than in 6.5. The tables differ (the new fixture has more columns and wider strings), so this is a measurement to watch, not a regression claim.

## Not measured

- Native-companion numbers. No host has a healthy companion.
- 100M rows. Not in the plan.
