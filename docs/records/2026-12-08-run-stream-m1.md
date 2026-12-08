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
| Fixture | `customers`, Parquet and the same rows as CSV, from `scripts/bench/fixtures.py`. Seed 42. Mask rules: `hash` on email, `redact` on ssn and street, the rest kept. |
| Raw lines | 61 JSON lines per host (1 preflight at 2,000 rows plus 60 measured). All 122 lines have `usable: true`, `exit: 0`. |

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

Load on the hosts (the nodes are shared):

- Dell: load average 5.5 at the start of the sweep and 18 at the end, from other test runs. Wall times on the Dell are noisier than on the Mac. Peak RSS is not affected by load.
- Mac: load average 70 at the start (another job was finishing), 1.6 at the end. The 10M Parquet plain cell is the only cell flagged high variance (max over 1.5 times min); its first round ran under that load.

## Rule checks (AT-M1c)

1. Every number comes from a line with `usable: true`. Yes: no line is unusable on either host.
2. Each plain Parquet cell at 4M rows or more has `streamed: true` (`route_mode` is `chunked` and `sink` is `used`). Yes, on both hosts: 4M, 10M and 16M, and the thread cells.
3. Each `--chunked` cell, Parquet and CSV, has `streamed: true`. Yes, on both hosts.
4. Not applicable (this is the post-S2a run).
5. Every plain CSV cell was `streamed`. No finding to report.
6. Every line carries `native_mode`. The companion is absent on both hosts, so one pass each is the full set. The probe output is in the setup table.

No rule broke. One extra fact: the 2,000-row preflight cell (plain Parquet) ran `route_mode: full_frame`, label `pandas (legacy adapter)`, `sink: used`. It is below the streaming threshold and is not a measured cell.

## Mac results (Mac mini, 16 GB)

| Rows | Source | Mode | Threads | n | Wall s median (min-max) | Peak RSS MB median (min-max) | route_mode | sink | streamed | route_label | native | native_mode | Note |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 1M | parquet | plain | default | 3 | 12.8 (12.7-14.1) | 1,117 (1,109-1,143) | chunked | used | true | pandas (streamed lane) | pandas | no_native |  |
| 1M | parquet | chunked | default | 3 | 14.2 (13.5-14.3) | 911 (764-917) | chunked | used | true | chunked stream (pandas) | pandas | no_native |  |
| 1M | csv | plain | default | 3 | 22.1 (20.9-23.7) | 1,213 (1,164-1,237) | chunked | used | true | pandas (streamed lane) | pandas | no_native |  |
| 1M | csv | chunked | default | 3 | 21.7 (21.0-22.1) | 908 (873-919) | chunked | used | true | chunked stream (pandas) | pandas | no_native |  |
| 4M | parquet | plain | default | 3 | 41.2 (40.9-41.2) | 2,248 (2,225-2,248) | chunked | used | true | pandas (streamed lane) | pandas | no_native |  |
| 4M | parquet | chunked | default | 3 | 43.1 (41.0-45.3) | 1,479 (1,443-1,497) | chunked | used | true | chunked stream (pandas) | pandas | no_native |  |
| 4M | csv | plain | default | 3 | 86.3 (83.9-88.8) | 1,500 (1,404-1,777) | chunked | used | true | pandas (streamed lane) | pandas | no_native |  |
| 4M | csv | chunked | default | 3 | 83.5 (75.3-84.0) | 1,401 (1,141-1,403) | chunked | used | true | chunked stream (pandas) | pandas | no_native |  |
| 10M | parquet | plain | default | 3 | 79.2 (53.1-82.3) | 3,005 (2,994-3,014) | chunked | used | true | pandas (streamed lane) | pandas | no_native | high variance |
| 10M | parquet | chunked | default | 3 | 54.2 (50.3-57.8) | 2,248 (2,166-2,258) | chunked | used | true | chunked stream (pandas) | pandas | no_native |  |
| 10M | csv | plain | default | 3 | 89.9 (89.8-90.9) | 3,108 (3,106-3,109) | chunked | used | true | pandas (streamed lane) | pandas | no_native |  |
| 10M | csv | chunked | default | 3 | 92.4 (92.1-96.4) | 2,150 (2,129-2,164) | chunked | used | true | chunked stream (pandas) | pandas | no_native |  |
| 16M | parquet | plain | default | 3 | 77.1 (76.9-77.3) | 3,700 (3,698-3,729) | chunked | used | true | pandas (streamed lane) | pandas | no_native |  |
| 16M | parquet | chunked | default | 3 | 77.9 (77.2-78.2) | 3,005 (2,987-3,010) | chunked | used | true | chunked stream (pandas) | pandas | no_native |  |
| 16M | csv | plain | default | 3 | 143.2 (143.0-143.2) | 3,836 (3,788-3,851) | chunked | used | true | pandas (streamed lane) | pandas | no_native |  |
| 16M | csv | chunked | default | 3 | 147.3 (146.8-147.3) | 2,894 (2,884-2,900) | chunked | used | true | chunked stream (pandas) | pandas | no_native |  |
| 4M | parquet | plain | 1 | 3 | 20.7 (20.1-23.4) | 2,069 (2,069-2,123) | chunked | used | true | pandas (streamed lane) | pandas | no_native |  |
| 4M | parquet | plain | 8 | 3 | 20.8 (20.2-23.4) | 2,219 (2,204-2,231) | chunked | used | true | pandas (streamed lane) | pandas | no_native |  |
| 16M | parquet | plain | 1 | 3 | 78.0 (78.0-78.5) | 3,509 (3,504-3,515) | chunked | used | true | pandas (streamed lane) | pandas | no_native |  |
| 16M | parquet | plain | 8 | 3 | 77.0 (76.7-81.8) | 3,746 (3,683-3,771) | chunked | used | true | pandas (streamed lane) | pandas | no_native |  |

## Dell results (WSL2, Linux)

| Rows | Source | Mode | Threads | n | Wall s median (min-max) | Peak RSS MB median (min-max) | route_mode | sink | streamed | route_label | native | native_mode | Note |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 1M | parquet | plain | default | 3 | 24.4 (24.4-28.4) | 1,316 (1,265-1,338) | chunked | used | true | pandas (streamed lane) | pandas | no_native |  |
| 1M | parquet | chunked | default | 3 | 31.3 (31.2-31.5) | 972 (964-986) | chunked | used | true | chunked stream (pandas) | pandas | no_native |  |
| 1M | csv | plain | default | 3 | 38.5 (37.7-40.1) | 1,186 (1,171-1,201) | chunked | used | true | pandas (streamed lane) | pandas | no_native |  |
| 1M | csv | chunked | default | 3 | 41.1 (39.7-41.2) | 762 (759-773) | chunked | used | true | chunked stream (pandas) | pandas | no_native |  |
| 4M | parquet | plain | default | 3 | 74.8 (74.0-75.0) | 1,924 (1,912-2,137) | chunked | used | true | pandas (streamed lane) | pandas | no_native |  |
| 4M | parquet | chunked | default | 3 | 88.8 (84.8-92.9) | 1,504 (1,502-1,518) | chunked | used | true | chunked stream (pandas) | pandas | no_native |  |
| 4M | csv | plain | default | 3 | 151.6 (143.5-164.8) | 2,056 (2,039-2,058) | chunked | used | true | pandas (streamed lane) | pandas | no_native |  |
| 4M | csv | chunked | default | 3 | 163.1 (162.1-165.9) | 1,251 (1,240-1,251) | chunked | used | true | chunked stream (pandas) | pandas | no_native |  |
| 10M | parquet | plain | default | 3 | 191.8 (191.3-201.3) | 2,477 (2,457-2,643) | chunked | used | true | pandas (streamed lane) | pandas | no_native |  |
| 10M | parquet | chunked | default | 3 | 188.3 (181.8-204.2) | 2,251 (2,243-2,299) | chunked | used | true | chunked stream (pandas) | pandas | no_native |  |
| 10M | csv | plain | default | 3 | 318.4 (310.2-318.5) | 2,566 (2,377-2,581) | chunked | used | true | pandas (streamed lane) | pandas | no_native |  |
| 10M | csv | chunked | default | 3 | 304.6 (294.9-314.4) | 2,057 (2,046-2,071) | chunked | used | true | chunked stream (pandas) | pandas | no_native |  |
| 16M | parquet | plain | default | 3 | 272.7 (270.7-283.6) | 3,203 (3,167-3,220) | chunked | used | true | pandas (streamed lane) | pandas | no_native |  |
| 16M | parquet | chunked | default | 3 | 305.8 (275.1-388.6) | 3,082 (3,057-3,094) | chunked | used | true | chunked stream (pandas) | pandas | no_native |  |
| 16M | csv | plain | default | 3 | 630.3 (621.0-638.2) | 3,099 (3,091-3,109) | chunked | used | true | pandas (streamed lane) | pandas | no_native |  |
| 16M | csv | chunked | default | 3 | 547.0 (504.1-636.1) | 2,815 (2,810-2,835) | chunked | used | true | chunked stream (pandas) | pandas | no_native |  |
| 4M | parquet | plain | 1 | 3 | 71.8 (70.6-72.8) | 1,984 (1,723-1,987) | chunked | used | true | pandas (streamed lane) | pandas | no_native |  |
| 4M | parquet | plain | 8 | 3 | 71.3 (71.0-74.6) | 2,165 (2,102-2,168) | chunked | used | true | pandas (streamed lane) | pandas | no_native |  |
| 16M | parquet | plain | 1 | 3 | 298.7 (297.6-329.1) | 3,010 (2,901-3,021) | chunked | used | true | pandas (streamed lane) | pandas | no_native |  |
| 16M | parquet | plain | 8 | 3 | 322.9 (301.6-336.3) | 3,104 (2,919-3,177) | chunked | used | true | pandas (streamed lane) | pandas | no_native |  |

## FK cells on the Dell (SEQ against OOC)

A chain of 3 tables, N rows per table, 16 payload columns. Median of 3 rounds, with min to max in brackets. SEQ is `sequential` (one table at a time in memory). OOC is `out_of_core` (DuckDB route, Parquet in and out).

| Rows per table | Route | Peak RSS MB | Mask time s | Peak temp disk MB | FK parity |
|---|---|---|---|---|---|
| 10,000 | SEQ | 244 (238-244) | 1.5 (1.3-1.7) | n/a | n/a |
| 10,000 | OOC | 248 (247-254) | 1.9 (1.7-2.1) | 3 (3-3) | ok |
| 100,000 | SEQ | 484 (459-484) | 12.0 (11.6-13.4) | n/a | n/a |
| 100,000 | OOC | 417 (412-424) | 13.0 (12.9-16.3) | 27 (27-34) | ok |
| 1,000,000 | SEQ | 2,835 (2,829-2,836) | 145.0 (141.6-161.4) | n/a | n/a |
| 1,000,000 | OOC | 1,211 (1,204-1,215) | 130.3 (122.6-151.7) | 342 (288-343) | ok |

## What this shows

1. How far plain `decoy run` streams. On both hosts every plain run from 1M rows up, Parquet and CSV, took the chunked route with the sink (`streamed: true`). The label is `pandas (streamed lane)`. Only the 2,000-row preflight stayed resident.
2. Memory. Plain peak RSS at 16M rows is 3,203 MB (Parquet) and 3,099 MB (CSV) on the Dell, and 3,700 MB and 3,836 MB on the Mac. It grows slowly with size: Parquet plain on the Dell goes 1,316 MB at 1M, 1,924 MB at 4M, 2,477 MB at 10M, 3,203 MB at 16M. `--chunked` uses 0.1 to 0.8 GB less than plain at the same size.
3. Threads. `--threads 1` against `--threads 8` makes no difference on the Python path: 4M rows 71.8 s and 71.3 s on the Dell, 20.7 s and 20.8 s on the Mac; 16M rows differ by less than the spread between rounds. With no companion the flag has nothing to speed up. The native thread gain is not measured here (no host has a healthy companion; AT-C2d stays with the release gate).
4. The owner's 10M end-to-end run (plain Parquet, 10M rows): 192 s on the Dell and 79 s on the Mac (median; Mac range 53 to 82 s, see the load note).
5. Format. CSV is slower than Parquet by about 2 times at 4M and above on the Dell (16M plain: 630 s against 273 s) and about 1.9 times on the Mac (143 s against 77 s).
6. Host gap. The Mac is 2 to 4 times faster than the Dell in wall time for the same cell. Part of that is load on the Dell (WSL2, shared with test runs). Do not read the gap as a hardware ratio.
7. FK jobs. At 1M rows per table, OOC peaks at 1.2 GB against 2.8 GB for SEQ (2.3 times less) in about the same time (130 s against 145 s). At 100k rows OOC uses 14 percent less memory; at 10k rows the two are equal. OOC temp disk is 342 MB at 1M rows. FK parity is ok on every OOC run.

## Against revision 6.5 (section 1 of the old plan)

Revision 6.5 measured on GCP `decoy-test-6` (8 vCPU, 32 GB), CLI `994bc7a`, Python path, with a four-column table. This run uses a wider table and different hosts, so only the shape compares, not the exact values.

| Cell (16M rows) | Rev 6.5 wall s / peak MB | Dell now | Mac now |
|---|---|---|---|
| Parquet plain | 240 / 5,056 (resident, legacy adapter) | 273 s / 3,203 MB (streamed) | 77 s / 3,700 MB (streamed) |
| Parquet `--chunked` | 219 / 1,130 | 306 s / 3,082 MB | 78 s / 3,005 MB |
| CSV plain | 279 / 6,809 (resident) | 630 s / 3,099 MB (streamed) | 143 s / 3,836 MB (streamed) |
| CSV `--chunked` | 262 / 484 | 547 s / 2,815 MB | 147 s / 2,894 MB |

The change that matters: plain runs now stream, so plain peak RSS dropped from 5.1 and 6.8 GB to 3.1 to 3.8 GB. The `--chunked` peak is higher than in 6.5. The tables differ (the new fixture has more columns and wider strings), so this is a measurement to watch, not a regression claim.

## Not measured

- Native-companion numbers. No host has a healthy companion.
- 100M rows. Not in the plan.
