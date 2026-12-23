# CLI QA checklist reconciled with the roadmap (2026-12-23)

`docs/qa/cli-v1-checklist.md` was written against the roadmap as one file. Since then rows moved to
1.x, rows closed, and the guided `decoy init` wizard was stopped. The checklist still waited on rows
that no longer gate 1.0 and still marked built commands as not built. This record lists what changed
and what was checked. The check count (208) and the group count (16) are unchanged.

This is not a QA pass. The commands were run from a source install (CLI main `22d343a`, engine
0.28.19, native companion 0.2.0, Linux, Python 3.12), not from the installed bundle in the sandbox
that `docs/qa/beta-program.md` requires. Its only use is to give each check a real command and exit
code.

## 1. Readiness rule

A finished row is deleted from its group file, so "State starts with MERGED or DONE" could never be
true for most rows. The rule now reads: a row is closed when it has left its group file, or its State
starts with CLOSED, MERGED or DONE. Maintenance rows never hold a group.

## 2. "Waits on rows" lines

| Group | No longer waits on | Why | Added |
|---|---|---|---|
| 1 Install | 78, 90a; 47 | Later rows; Maintenance | none |
| 4 Scan | 30, 31, 32, 80, 81 | Later rows | none |
| 5 Mask run | 38 | Later row | PRE-FREEZE, NO-OWN-VALUE, GEO-KEEP |
| 6 Delivery | 64, 64b, 85, 86, 87 | Later rows | none |
| 7 Keys | 83 (79b named as 1.x) | Later rows | none |
| 10 Evidence | 70, 72 | Later rows | none |
| 11 Exit codes | none | | PRE-FREEZE |
| 12 Library | 30, 38, 42 | Later rows | none |
| 16 Build | 24ze, 46, 53 | Maintenance | none |

The three added rows are open 1.0 rows that the checklist did not know: PRE-FREEZE changes flags and
reason codes before the freeze, and NO-OWN-VALUE and GEO-KEEP change masked output. They are a
proposal; the owner confirms which groups they hold.

With these lines, the open 1.0 rows that still hold a group are 90 (groups 1 and 5), 92 (group 15),
PRE-FREEZE (5 and 11), NO-OWN-VALUE and GEO-KEEP (5).

## 3. Checks marked 1.x (17)

Their rows are in a Later table, so they run with their 1.x release: INST-16 (90a), INST-18 (78),
SCAN-10 (31), SCAN-11 (32), SCAN-14 (80), SCAN-16 (81), DLV-07 (85), DLV-08 (64), DLV-09 (64b),
DLV-10 (86), DLV-11 (87), KEY-08 (83), KEY-09 (79b), EVD-08 (72), EVD-09 (70), LIB-06 (38) and
LIB-10 (42). SCAN-08, SCAN-09, DLV-03 and LIB-04 already had the mark. Every check still marked
**Not built.** is now also marked **1.x.**

## 4. Checks that were built but marked Not built (13)

Each now names the real command and exit code. "Run" means the command was run and gave that result.

| Check | Row | Result | Not run |
|---|---|---|---|
| PROJ-16 | 32b | Run: scan scaffold exits 0 with `?` marks; `decoy init --json` with no name exits 1 | none |
| PROJ-17 | 32b | Run: `decoy validate` exits 1 and lists each marked line | none |
| SCAN-12 | 32a | Run: regex default; classifier named with model id and version; NER without spaCy exits 1 with `provider.ner_spacy_not_installed` | none |
| SCAN-17 | 32a | Run: `decoy models list`; `decoy models install ner --yes` online | the offline `--from` install; the NER post-scan finding policy |
| RUN-12 | 38, 63 | Run on CSV: output in `.decoy/scratch/sample-<id>/`, `out/` untouched | delimited, fixed-width and Parquet |
| DLV-01 | 61 | Run: exit 3, `publication_failed`, delivery `strict` with outcome `nothing`, no parent output left | none |
| DLV-05 | 62, 66 | Run: `--result` writes `decoy-run-result/v1` | the comparison with the REL-GATE snapshot |
| EVD-07 | 37, 39 | Run: both records listed and shown | none |
| LIB-03 | 35 | Run: `fsck` exits 4 with `object_corrupt`; `list` still works | see section 5 |
| LIB-05 | 37 | Run: both records stored | the `--no-library` half |
| LIB-07 | 39 | Run: all six commands exit 0; export file is 0600 | the sweep |
| LIB-08 | 40 | Run: prune without `--yes` deletes nothing; records younger than an hour are kept; clean deletes scratch | a record held by a ref or a link |
| LIB-09 | 41 | Run: progress in a terminal; with `--json`, one JSON line on stdout and nothing on stderr | none |

PROJ-16 and PROJ-17 no longer test the wizard. Row 32b closed when the wizard was stopped (decided
2026-11-19); the checks now cover what 1.0 ships in its place, the scan scaffold and its `?` marks.

## 5. Differences from what the checklist expected

- LIB-03 expected the library to list records "in degraded mode" after a corrupt record. With one
  object file corrupted, `decoy library path` still reports `mode: normal`. The check now states
  what the command does. The owner confirms whether a corrupt object should switch the mode.
- The scan scaffold's comment says "use keep to leave the values alone". Writing `amount : keep`
  is refused with `lang.unknown_strategy`; `passthrough` works, and `keep` is a statement
  (`keep a, b`). The comment does not show which form is meant.

Both are in the roadmap inbox.
