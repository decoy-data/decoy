# 1.x Section 3: Breadth (about 1.6 to 1.13)

Status: plan

The per-release detail of Section 3. The overview, the section tables and the rules are in
[releases-1x.md](../releases-1x.md#release-schedule).

## 1.6: generate completeness and identifiers

Theme: synthetic and masked data that looks like the business, in more countries.

| Row or item | Group | What is left | Slices |
|---|---|---|---|
| 24r GEN-INHERIT | [generate](../groups/generate.md) | CLOSED (merged #596); kept here as history | 0 |
| 24n GEN-REL, Later part | [generate](../groups/generate.md) | parent-anchored date windows, per-parent aggregates, self-reference as a hierarchy. CLOSED (every slice merged, 2026-11-21); kept here as history | 0 |
| 24qb GEN-TYPES E1b | [generate](../groups/generate.md) | the other `distribution` families; needs a portable-sampling design (moved from 0.1.0, decided 2026-11-22) | about 2 |
| FIT-DATE-SHAPE (backlog M3) | [releases-1x.md](../releases-1x.md) | fitted dates keep the month and weekday mix, not only the year mix (66.5% January became 8.4%). Opt-in through BEHAVIOR-VERSION | about 2 |
| FIDELITY-ONE-INFERENCE (backlog M5) | [releases-1x.md](../releases-1x.md) | one column-kind inference for `run --fidelity` and `report fidelity`. Opt-in through BEHAVIOR-VERSION | about 2 |
| INTL-IDS.2 | [mask](../groups/mask.md) | port | 1 |
| INTL-IDS.3 | [mask](../groups/mask.md) | port; it changes the Faker capability rows and run-metadata hashes in this minor, not in the 0.1.0 act ([Flagged items](../releases-1x.md#flagged-items)) | 1 |
| EDGE-CASES.1 | [generate](../groups/generate.md) | port | 1 |
| FB-018 generate columns on a masked table | [generate](../groups/generate.md), candidate in [feature-backlog.md](../feature-backlog.md) | add generated columns beside masked ones in one table; placed here on 2026-12-11 (decided). Prerequisites are in the [placement table](section-5.md#corrective-themes-placed-elsewhere). No plan and no row yet | not sized |

Moved on 2026-12-10: this theme was 0.1.2. 79b F09 rotation and remap stayed in 0.1.2, because
CLIENT-KEYS needs its `key_version`. RUST-DATE-TEXT moved to the speed program in Section 1, because
all speed work comes before the benchmark sweep. INTL-IDS.3 joined from 0.1.0. 24r and 24n are closed,
so their slices left the estimate.

Fill: FB-007 temporal and decimal Faker sources (placed 2026-12-11, see the [placement table](section-5.md#corrective-themes-placed-elsewhere)); the generate candidates for per-provider options and `unique`, and HC5-FIT-CLI; the
corrective-backlog minors on `condition_on` with a renamed parent, number-type inference for computed
columns, and `unique_together` on a subset of a composite key.

Depends on: row 24n (closed); INTL-IDS.1 and BEHAVIOR-VERSION (0.1.1). FIT-DATE-SHAPE and
FIDELITY-ONE-INFERENCE change output, so a config without the new behavior version keeps the 0.1.0 output.
They were standby items of the V2-to-V1 cut; they were put in 1.x, decided 2026-11-22.

## 1.7: joint-distribution synthesis

Theme: synthetic tables that keep the correlations between columns. Was 1.6.

| Item | Group | What is left | Slices |
|---|---|---|---|
| COPULA.1 to COPULA.3 | [generate](../groups/generate.md) | review, port and merge (or land dark earlier) | about 3 |
| COPULA.6 | [generate](../groups/generate.md) | plan and build config and CLI wiring | not sized |
| COPULA.5 | [generate](../groups/generate.md) | plan after a survey; the DP route is chosen in the plan (decision 2) | not sized |

Fill: F48 statistical synthesis; the certified DP stack candidate if COPULA.5 is built.

## 1.8: more file sources and formats

Theme: read files from where they are, in the format they are in. Was 0.1.4.

| Row or item | Group | What is left | Slices |
|---|---|---|---|
| 87 F02 | [connect](../groups/connect.md) | E2 to E5, release, C1 to C4 | about 9 |
| AVRO-ORC.1 | [connect](../groups/connect.md) | port, code review, compatibility check | 2 |
| AVRO-ORC.2 | [connect](../groups/connect.md) | plan and build the CLI half | about 2 |
| FB-033 subset from non-Parquet sources | [run](../groups/run.md), candidate in [feature-backlog.md](../feature-backlog.md) | `decoy subset` on CSV and other sources; it is a row since 2026-12-11 (decided), because its importance is H; see the [placement table](section-5.md#corrective-themes-placed-elsewhere). No plan and no row yet | not sized |

Fill: SFTP host-key pinning; the corrective-backlog minor
on one engine retry choke point (F02's retry executor is the same work). Once row 87 ships, DRIFT-LIGHT
(0.1.2) can take cloud inputs.

Depends on: 0.1.1 (CLI-CLOUD, for F02).

## 1.9: policy and date options

Theme: governance. A security team states rules once and keeps the intervals between one patient's
dates. Was 1.7. The masks that keep part of a value (MASK-KEEP) moved to 0.1.1 on 2026-12-11.

| Row or item | Group | What is left | Slices |
|---|---|---|---|
| 81 F16, with 24zt | [mask](../groups/mask.md) | E1, E3, release, C1, C2 (E2b is merged) | 4 |
| DATE-ENTITY.1 | [mask](../groups/mask.md) | port and re-review | about 3 |

Moved on 2026-12-11: MASK-KEEP.1 to .3 to 0.1.1.

Moved on 2026-12-10: row 83 F13 external adapters moved to 0.1.2. Nothing moved back in its place. If
1.9 does not fit the budget, DATE-ENTITY.1 moves to 1.10 as fill.

Fill: F17 portable disguise bundles.

Depends on: the 0.1.0 part of row 79 (the vault header) and 79b (0.1.2).

## 1.10: quality contracts and privacy risk

Theme: say what "good output" and "safe enough to share" mean, and have the run check both. Was 1.9.

| Row or item | Group | What is left | Slices |
|---|---|---|---|
| 69 F35 | [trust](../groups/trust.md) | E1a onward, plan rev 4 passed | about 4 |
| 68 F36 | [trust](../groups/trust.md) | finish and entry slices; plan rev 8 passed. The slice 4 registry is in 1.11, after F32 E1b | about 4 |
| ANON.1 to ANON.6 | [trust](../groups/trust.md) | review and port (or land dark earlier) | about 6 |
| ANON.7 to ANON.9 | [trust](../groups/trust.md) | plan and build the config, planner, evidence and CLI wiring; the ANON.9 release freezes `risk-utility-report/v1` and captures its compat corpus | about 3 to 5 |

F35 goes first, and before F32 in 1.11 (Q5, decided 2026-11-08). The registry chain order is F35 E1a,
then F32 E1b, then F36 slice 4 (decided 2026-11-03), so F36 slice 4 waits for 1.11. The anonymity stack is the delivery of
F37 (post-mask privacy risk) and X-12.

Fill: F12 customer regression suites; the generate candidate F46.

## 1.11: evidence, the rest

Was 1.10, "evidence you can hand to an auditor".

| Row | Group | What is left | Slices |
|---|---|---|---|
| 78 F10 | [trust](../groups/trust.md) | 78-C1, the `decoy upgrade` preflight and `decoy upgrade --bundle` | 1 for 78-C1; upgrade work not sized |
| 70 F32 remainder | [trust](../groups/trust.md) | E1b to E3, C0, C1, C1b | 6 |
| 68 F36, slice 4 registry | [trust](../groups/trust.md) | after F32 E1b (registry chain order, decided 2026-11-03) | 1 |

Moved on 2026-12-10: row 72 F33 moved to 0.1.2. The F36 slice 4 registry moved in from 1.10, to keep
the registry chain order.

Fill: a Parquet support bundle; F39 OpenLineage export. Depends on: F32 E1b on F35 E1a (1.10).

## 1.12: scan baselines and drift

Was 1.8.

| Row | Group | What is left | Slices |
|---|---|---|---|
| 31 DIST-INTEGRITY | [scan](../groups/scan.md) | DI-2 and the CLI half | about 3 |
| 80 F15 | [scan](../groups/scan.md) | the slices after E2 and the CLI half | about 3 |

Moved on 2026-12-10: rows 30 SCAN-LIB and 32 DRIFT moved to 0.1.2 with DRIFT-LIGHT. Nothing moved back
in their place.

Fill: DETECT-PROFILES, X-09, trend and drift analytics, the detector set version field.

Depends on: rows 29 and 36 (0.1.1); rows 30 and 32 (0.1.2).

## 1.13: nested data

Was 1.11, "nested data and application-ready databases".

| Row or item | Group | What is left | Slices |
|---|---|---|---|
| 82 F07 | [connect](../groups/connect.md) | E2b, E4a, E4b, E5 (E3b is merged) | 4 |
| NESTED-NATIVE | [connect](../groups/connect.md) | plan with row 82; the fail-closed refusal is 0.1.0 row NESTED-FREEZE (b) | about 3 |

Moved on 2026-12-10: row 86 F01 moved to Section 4. Nothing moved back in its place.

Fill: X-02 if F07 lands early. Depends on: 0.1.0 row NESTED-FREEZE (the path grammar).
