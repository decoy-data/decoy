# RUN-STREAM M1 native cells: Mac mini with a healthy companion

Status: record

Extends [the 2026-12-08 M1 record](2026-12-08-run-stream-m1.md), which could not run the native cells because no host had a companion. Row 63a. This record changes no product code.

## Setup

| Item | Value |
|---|---|
| Host | Mac mini, Apple M4, 10 cores, 16 GB, macOS 27.2.1 (arm64), Python 3.10.20 |
| CLI | `e9879c8f` (CLI main, `decoy` 0.1.0), installed from a `git archive` of that head |
| Engine | `decoy-engine` 0.28.14 (the CLI pin), from engine `origin/main` `bf1e2c26` |
| Companion | `decoy-engine-native` 0.2.0, built on the Mac with `maturin build --release` (Rust 1.99.1 from the Mac's rustup, not the 1.98.0 in `rust-toolchain.toml`) in 13 s, installed from the wheel into a new venv |
| Probe (engine) | `NativeCompanionStatus(present=True, ok=True, abi_expected='decoy-native-abi-5', abi_actual='decoy-native-abi-5', version='0.2.0', reason='present-ok', cause=None)` |
| Probe (CLI) | `decoy info` printed `native: present, healthy (v0.2.0)` |
| Driver and method | Same as the 2026-12-08 record: `scripts/bench/run_stream_m1.py sweep --sizes 1M,4M,10M,16M --rounds 3`, same fixtures and seeds, same cells. With a healthy companion the driver runs two passes: `default` (native on) and `no_native` (`--no-native`). |
| Command | `ulimit -n 65536; python -u -m scripts.bench.run_stream_m1 sweep --sizes 1M,4M,10M,16M --dir ~/decoy/rsnative/m1data/fx --out ~/decoy/rsnative/m1data/lines.jsonl --rounds 3` |
| Run window | 19:12 to 20:22 CST on 2026-12-09 (70 min for both passes) |
| Load | `uptime` load average 2.0 at the start and 5.2 at the end. No other job was started on the Mac by this run. The Mac is shared, so other users' processes were not controlled. |
| Raw lines | `~/decoy-evidence/run-stream-m1-native-2026-12-09/mac.jsonl` on the devbox, not in the repo. 121 lines (1 preflight at 2,000 rows plus 60 per pass). All have `usable: true`, `exit: 0`. |

Memory unit: decimal gigabytes (10^9 bytes). Wall time is the median of 3 rounds, with min to max in brackets. No cell has a max over 1.5 times min.

The `no_native` pass is the full same-host reference, not only the one cell asked for. It is a rerun of the Mac table in the 2026-12-08 record, now on engine 0.28.14 and a different macOS build, so it differs from that table (for example 4M Parquet plain: 18.7 s here, 41.2 s there). Compare native against the `no_native` table below, not against the old numbers.

## Rule checks

1. Every number comes from a line with `usable: true`. Yes, all 121.
2. Every plain Parquet cell at 4M rows or more, and every `--chunked` cell, has `streamed: true` (`route_mode: chunked`, `sink: used`) in both passes. Yes. Plain CSV cells also streamed.
3. Native-on cells carry route labels `native (compiled kernel)` (plain) and `chunked stream (native)` (`--chunked`), with `native: native`. No-native cells carry the pandas labels. The 2,000-row preflight ran `route_mode: full_frame`, `streamed: false`, label `native (compiled kernel)`; it is not a measured cell.

## Native on (pass `default`)

| Rows | Source | Mode | Threads | n | Wall s median (min-max) | Peak RSS GB median (min-max) | route_mode | sink | streamed | route_label | native | native_mode | Note |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 1M | parquet | plain | default | 3 | 1.55 (1.55-1.79) | 0.99 (0.97-0.99) | chunked | used | true | native (compiled kernel) | native | default |  |
| 1M | parquet | chunked | default | 3 | 1.63 (1.63-1.63) | 0.74 (0.73-0.74) | chunked | used | true | chunked stream (native) | native | default |  |
| 1M | csv | plain | default | 3 | 5.26 (5.26-5.26) | 1.33 (1.33-1.33) | chunked | used | true | native (compiled kernel) | native | default |  |
| 1M | csv | chunked | default | 3 | 5.45 (5.43-5.45) | 1.12 (1.11-1.13) | chunked | used | true | chunked stream (native) | native | default |  |
| 4M | parquet | plain | default | 3 | 3.19 (3.19-3.24) | 2.10 (2.08-2.12) | chunked | used | true | native (compiled kernel) | native | default |  |
| 4M | parquet | chunked | default | 3 | 3.40 (3.40-3.41) | 1.25 (1.24-1.27) | chunked | used | true | chunked stream (native) | native | default |  |
| 4M | csv | plain | default | 3 | 18.52 (18.49-18.54) | 2.35 (2.35-2.35) | chunked | used | true | native (compiled kernel) | native | default |  |
| 4M | csv | chunked | default | 3 | 19.09 (19.05-19.13) | 1.66 (1.65-1.66) | chunked | used | true | chunked stream (native) | native | default |  |
| 10M | parquet | plain | default | 3 | 6.45 (6.44-6.61) | 2.86 (2.86-2.88) | chunked | used | true | native (compiled kernel) | native | default |  |
| 10M | parquet | chunked | default | 3 | 6.97 (6.96-6.99) | 2.00 (2.00-2.02) | chunked | used | true | chunked stream (native) | native | default |  |
| 10M | csv | plain | default | 3 | 45.60 (45.59-45.61) | 3.14 (3.12-3.15) | chunked | used | true | native (compiled kernel) | native | default |  |
| 10M | csv | chunked | default | 3 | 46.87 (46.80-46.88) | 2.37 (2.34-2.39) | chunked | used | true | chunked stream (native) | native | default |  |
| 16M | parquet | plain | default | 3 | 9.76 (9.76-10.02) | 3.57 (3.57-3.59) | chunked | used | true | native (compiled kernel) | native | default |  |
| 16M | parquet | chunked | default | 3 | 10.80 (10.79-10.80) | 2.83 (2.83-2.85) | chunked | used | true | chunked stream (native) | native | default |  |
| 16M | csv | plain | default | 3 | 73.99 (73.90-74.05) | 3.87 (3.80-3.89) | chunked | used | true | native (compiled kernel) | native | default |  |
| 16M | csv | chunked | default | 3 | 76.10 (75.99-76.11) | 3.03 (3.03-3.05) | chunked | used | true | chunked stream (native) | native | default |  |
| 4M | parquet | plain | 1 | 3 | 4.45 (4.44-4.50) | 1.91 (1.90-1.92) | chunked | used | true | native (compiled kernel) | native | default |  |
| 4M | parquet | plain | 8 | 3 | 3.24 (3.24-3.24) | 2.10 (2.10-2.10) | chunked | used | true | native (compiled kernel) | native | default |  |
| 16M | parquet | plain | 1 | 3 | 14.62 (14.61-14.89) | 3.41 (3.36-3.41) | chunked | used | true | native (compiled kernel) | native | default |  |
| 16M | parquet | plain | 8 | 3 | 9.80 (9.79-9.80) | 3.57 (3.54-3.57) | chunked | used | true | native (compiled kernel) | native | default |  |

## Native off (pass `no_native`, same host, same session)

| Rows | Source | Mode | Threads | n | Wall s median (min-max) | Peak RSS GB median (min-max) | route_mode | sink | streamed | route_label | native | native_mode | Note |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 1M | parquet | plain | default | 3 | 5.5 (5.5-5.6) | 1.08 (1.07-1.09) | chunked | used | true | pandas (streamed lane) | pandas | no_native |  |
| 1M | parquet | chunked | default | 3 | 5.8 (5.8-5.8) | 0.84 (0.79-0.86) | chunked | used | true | chunked stream (pandas) | pandas | no_native |  |
| 1M | csv | plain | default | 3 | 9.5 (9.5-9.5) | 1.51 (1.51-1.51) | chunked | used | true | pandas (streamed lane) | pandas | no_native |  |
| 1M | csv | chunked | default | 3 | 9.8 (9.8-9.8) | 1.21 (1.21-1.21) | chunked | used | true | chunked stream (pandas) | pandas | no_native |  |
| 4M | parquet | plain | default | 3 | 18.7 (18.7-18.8) | 2.19 (2.16-2.21) | chunked | used | true | pandas (streamed lane) | pandas | no_native |  |
| 4M | parquet | chunked | default | 3 | 19.3 (19.2-19.4) | 1.39 (1.37-1.40) | chunked | used | true | chunked stream (pandas) | pandas | no_native |  |
| 4M | csv | plain | default | 3 | 34.8 (34.8-34.9) | 2.40 (2.38-2.40) | chunked | used | true | pandas (streamed lane) | pandas | no_native |  |
| 4M | csv | chunked | default | 3 | 35.6 (35.6-35.7) | 1.48 (1.46-1.48) | chunked | used | true | chunked stream (pandas) | pandas | no_native |  |
| 10M | parquet | plain | default | 3 | 45.3 (45.2-45.5) | 2.97 (2.97-2.99) | chunked | used | true | pandas (streamed lane) | pandas | no_native |  |
| 10M | parquet | chunked | default | 3 | 46.4 (46.1-48.5) | 2.13 (2.12-2.15) | chunked | used | true | chunked stream (pandas) | pandas | no_native |  |
| 10M | csv | plain | default | 3 | 86.2 (85.7-88.1) | 3.28 (3.20-3.39) | chunked | used | true | pandas (streamed lane) | pandas | no_native |  |
| 10M | csv | chunked | default | 3 | 87.8 (87.5-88.0) | 2.41 (2.41-2.43) | chunked | used | true | chunked stream (pandas) | pandas | no_native |  |
| 16M | parquet | plain | default | 3 | 72.1 (71.8-72.5) | 3.72 (3.71-3.74) | chunked | used | true | pandas (streamed lane) | pandas | no_native |  |
| 16M | parquet | chunked | default | 3 | 74.8 (74.7-76.5) | 2.96 (2.91-2.97) | chunked | used | true | chunked stream (pandas) | pandas | no_native |  |
| 16M | csv | plain | default | 3 | 137.8 (137.4-137.9) | 4.02 (3.98-4.13) | chunked | used | true | pandas (streamed lane) | pandas | no_native |  |
| 16M | csv | chunked | default | 3 | 147.4 (141.0-153.7) | 3.13 (3.00-3.40) | chunked | used | true | chunked stream (pandas) | pandas | no_native |  |
| 4M | parquet | plain | 1 | 3 | 19.2 (19.1-19.3) | 2.04 (2.03-2.06) | chunked | used | true | pandas (streamed lane) | pandas | no_native |  |
| 4M | parquet | plain | 8 | 3 | 18.9 (18.9-19.0) | 2.19 (2.17-2.19) | chunked | used | true | pandas (streamed lane) | pandas | no_native |  |
| 16M | parquet | plain | 1 | 3 | 73.4 (73.0-73.7) | 3.50 (3.47-3.52) | chunked | used | true | pandas (streamed lane) | pandas | no_native |  |
| 16M | parquet | plain | 8 | 3 | 72.9 (72.0-76.1) | 3.70 (3.66-3.73) | chunked | used | true | pandas (streamed lane) | pandas | no_native |  |

## Native against no-native

Wall time ratio of the medians, no-native divided by native, same cell:

| Rows | Parquet plain | Parquet `--chunked` | CSV plain | CSV `--chunked` |
|---|---|---|---|---|
| 1M | 3.6 | 3.5 | 1.8 | 1.8 |
| 4M | 5.9 | 5.7 | 1.9 | 1.9 |
| 10M | 7.0 | 6.7 | 1.9 | 1.9 |
| 16M | 7.4 | 6.9 | 1.9 | 1.9 |

1. Parquet: native is 3.5 to 7.4 times faster, and the gain grows with size. One possible cause is a fixed start-up cost that is a larger share at 1M; this sweep did not time start-up. 10M rows plain Parquet takes 6.5 s native against 45.3 s no-native. 16M rows takes 9.8 s against 72.1 s.
2. CSV: native is about 1.9 times faster at every size from 1M up. 16M rows plain CSV takes 74.0 s against 137.8 s. CSV is 7.6 times slower than Parquet with native on at 16M (74.0 s against 9.8 s) and 1.9 times slower with native off. A possible cause is the CSV read. This sweep did not time the read, masking and write stages, so it does not show where the CSV time goes.
3. Memory: peak RSS is within about 0.2 GB of no-native in most cells (16M Parquet plain 3.57 GB against 3.72 GB; 16M CSV plain 3.87 GB against 4.02 GB; 1M CSV plain 1.33 GB against 1.51 GB). Streaming bounds memory the same way in both modes; native does not lower it much.
4. `--chunked` against plain: with native on, `--chunked` is 0.2 to 2.1 s slower in wall time and uses 0.7 to 0.9 GB less at 4M rows and above (16M Parquet: 10.8 s and 2.83 GB against 9.8 s and 3.57 GB).

## Threads with native on (AT-C2d)

Plain Parquet, one table:

| Rows | `--threads 1` | `--threads 8` | default |
|---|---|---|---|
| 4M | 4.45 s (4.44-4.50) | 3.24 s (3.24-3.24) | 3.19 s |
| 16M | 14.62 s (14.61-14.89) | 9.80 s (9.79-9.80) | 9.76 s |

With native on, 8 threads is 1.4 times faster than 1 thread at 4M and 1.5 times faster at 16M. The default gives similar times to `--threads 8` (3.19 s against 3.24 s at 4M, 9.76 s against 9.80 s at 16M). With native off, threads 1 against 8 showed no gain (19.2 s and 18.9 s at 4M; 73.4 s and 72.9 s at 16M). The JSONL records the requested setting and the wall time only. The effective thread count and the flag reaching the kernel are checked by the separate AT-C2d release check, not here. Only 1 and 8 were run; there is no data on the knee between them or above 8.

## Not measured

- Linux native numbers. The Dell has no companion; this record covers macOS arm64 only.
- 100M rows, and threads other than 1, 8 and the default.
- Where the CSV time goes (read against masking against write).
