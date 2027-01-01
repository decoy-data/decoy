# 1.x program and release schedule

Status: plan

Part of the roadmap: [ROADMAP.md](../ROADMAP.md). Path shorthand (`E:`, `C:`, `P:`, vault) is defined there.

(decided 2026-12-26) The first release is 0.1.0. "1.x" is the name of the program that follows it. The
[decisions of 2026-11-22](#decided-2026-11-22) below keep the old numbers: see
[release names](../ROADMAP.md#release-names).

Rules consulted: dev-rules `00-universal.md`, `development-loop.md` (PLAN), `scope-discipline.md`,
`proportionality.md`, `api-and-compatibility.md`, `release-and-rollback.md`, `documentation.md`.

Decided 2026-11-22: all work that was built or planned on a branch under the labels "V1+" or
"V2" is now 1.x work. This page sorts that work into categories. It puts each category into a 1.x
release. It says what each item needs before it lands, so that no built work is lost.

This page also carries forward the 0.1.1 to 1.9 order from CLI PR #321 (branch
`docs/roadmap-1x-schedule`). The order is updated to the roadmap as it is on 2026-11-22. This page
replaces #321, which is closed.

Rule decided 2026-11-22: a common use case does not wait for 2.0 when it could ship in V1. A separate
evaluation is under way (vault `V2-TO-V1-EVALUATION-2026-11-22.md`). This page does not move items into
0.1.0. INTL-IDS.3 was a planned exception ([Decided 2026-11-22](#decided-2026-11-22), decision 3), but
FAKER-MIGRATE closed without it on 2026-12-03. It is now a normal 1.x item.

The facts about the branches come from two read-only inventories taken on 2026-11-22 from the origin
refs (engine main `8c2a194a3`, CLI main `2dfc0233`). No test, build or CI run was made for this page.
Conflict counts are from `git merge-tree` against engine main on that day; they grow as main moves.

## Contents

1. [Names](#names)
2. [The land rule](#the-land-rule)
3. [Alias table](#alias-table)
4. [Categories and releases](#categories-and-releases)
5. [Items](#items)
6. [Flagged items](#flagged-items)
7. [Decided 2026-11-22](#decided-2026-11-22)
8. [Cleanup for the orchestrator](#cleanup-for-the-orchestrator)
9. [Release schedule](#release-schedule)
10. [The upgrade path](#the-upgrade-path)
11. [Corrective backlog by bucket and theme](#corrective-backlog-by-bucket-and-theme)
12. [Not verified](#not-verified)

## Names

| Name | Meaning | Old name |
|---|---|---|
| 0.1.0 | Blocks the 0.1.0 release. The 0.1.0 tables of the group files. | v1 |
| 1.x | Keeps the contract. A 1.x minor adds; a 1.x patch fixes. | v1+, and V2 for work built or planned on a branch |
| 2.0 | Breaks the contract. Waits in [2.0-holding.md](2.0-holding.md). Nothing is scheduled. | v2 |

The contract and the four tests that decide the bucket are in [post-1.0-plan.md](post-1.0-plan.md).

Some names keep "V2" because they name a thing, not a bucket. They do not mean 2.0:

- `V2-LOG`: the tag on a review note that does not block 0.1.0. Triage gives it a bucket.
- Source files: the platform "V2 candidate plan" (`P:docs/backlog/v2-candidate-plan.md`), the vault
  file `handoffs/V2-CORRECTIVE-BACKLOG.md`, the platform branch `plan/v2-duckdb-plans` and the vault
  folder `v2/duckdb/`.
- Engine branch names such as `feat/v2-3.1-generalization-hierarchies`. Branches are not renamed. The
  alias table below maps each one to its 1.x id.
- The placement tags in [v2-v3-expansion-candidates.md](v2-v3-expansion-candidates.md) are now Near,
  Mid and Far (they were V1+, V2 and V3). They say how big a candidate is, not its bucket.

## The land rule

Nothing in this program lands before the 0.1.0 release. This is the build-ahead rule of 2026-11-18,
repeated 2026-11-22. Draft PRs stay draft. No branch is rebased for landing until 0.1.0
ships.

The pre-freeze breaking changes (decided 2026-12-11) are 0.1.0 work and are not part of this program;
see decision 5 in [future-work.md](future-work.md).

There is no exception. Decision 3 planned to land INTL-IDS.3 (Faker locale capability rows) before
the 1.0 freeze, together with row FAKER-MIGRATE, so that the capability rows and run-metadata hashes
changed once, before the freeze. FAKER-MIGRATE closed without it on 2026-12-03. INTL-IDS.3 is
now a 1.x item with INTL-IDS.1 and INTL-IDS.2. It changes the capability rows and run-metadata hashes
in its own 1.x minor ([Flagged items](#flagged-items)).

After 0.1.0, each item goes through the normal dev loop ([working-rules.md](working-rules.md)): a plan
review where the plan has no recorded pass, the port or rebase, the gates, then the merge. An item that
changes a default, an output, a run-metadata hash or a frozen surface needs a new decision first.
The decisions made so far are in [Decided 2026-11-22](#decided-2026-11-22).

**Dark landing (allowed after 0.1.0, decision 6).** An item that is a library only (no config key, CLI
flag, reachable reason code or report tag) may merge after 0.1.0 and before its release slot. It ships
in the next engine release, but no config can reach it. Before it merges, its new package or names are
marked private or experimental (row EXPERIMENTAL-TIER), so they are not frozen by accident. They stay so
until the release that wires them. This keeps built branches from drifting further from main. The
items that can land dark are marked "yes" in the Dark column of the tables below.

## Alias table

Engine branches unless marked. "Plan branch" is the `plan/` branch of the same name.

| Old name | Branch | PR | 1.x id |
|---|---|---|---|
| V1P-2.1 | `feat/v1plus-p2.1-check-digit-schemes` | #671 (draft) | INTL-IDS.1 |
| V1P-2.3 | `feat/v1plus-p2.3-national-id-generators` | none | INTL-IDS.2 |
| V1P-2.4 | `feat/v1plus-p2.4-faker-locales` | none | INTL-IDS.3 |
| V1P-3.1 | `feat/v1plus-p3.1-email-keep-domain` | none | MASK-KEEP.1 |
| V1P-3.3 | `feat/v1plus-p3.3-card-keep-bin` | #1041 (merged) | MASK-KEEP.2 |
| V1P-3.4 | `feat/v1plus-p3.4-ip-keep-prefix` | none | MASK-KEEP.3 |
| V1P-4.1 | `feat/v1plus-p4.1-avro-orc` | none | AVRO-ORC.1 |
| V1P-4.2 | not built | none | AVRO-ORC.2 |
| V2-2.1 | `feat/v2-2.1-entity-date-offset` | none | DATE-ENTITY.1 |
| V2-3.1 | `feat/v2-3.1-generalization-hierarchies` | #672 (draft) | ANON.1 |
| V2-3.2 | `feat/v2-3.2-anonymity-metrics` | #673 (draft) | ANON.2 |
| V2-3.3 part A | `feat/v2-3.3a-anonymity-models` | #687 (draft) | ANON.3 |
| V2-3.3 part B | `feat/v2-3.3-enforcement-search` | #689 (draft) | ANON.4 |
| V2-3.4 | `feat/v2-3.4-microaggregation` | #690 (draft) | ANON.5 |
| V2-3.5 | `feat/v2-3.5-risk-utility-report` | #694 (draft) | ANON.6 |
| V2-3.1b (config) | not built | none | ANON.7 |
| V2-3.3 slice 2 (config, planner, reason codes) | not built | none | ANON.8 |
| V2-3.5 slice 2 (evidence and CLI) | not built | none | ANON.9 |
| V2-4.2 step 1 | `feat/v2-4.2-copula-foundations` | #703 (draft) | COPULA.1 |
| V2-4.2 and 4.3 | `feat/v2-4.2-4.3-gaussian-copula` | #705 (draft) | COPULA.2 |
| V2-4.4 | `feat/v2-4.4-copula-quality-report` | none | COPULA.3 |
| V2-4.1 (snapshot extension) | not built; not needed (decision 5) | none | COPULA.4 |
| V2-4.5 or DPS-4 (DP on the joint model) | not built | none | COPULA.5 |
| (no old name) copula config and CLI wiring | not built | none | COPULA.6 |
| V2-5.4 | `feat/v2-5.4-edge-case-providers` | none | EDGE-CASES.1 |
| F07 82-E3b | `feat/f07-e3b` | #684 (draft), merged as #1043 | 82-E3b (row 82) |
| native nested column masking | CLI `docs/roadmap-native-nested-mask` | CLI #385 (closed, folded into #386) | NESTED-NATIVE |
| F01 E0 | `feat/f01-e0` | #667 (draft) | 86-E0 (row 86) |
| V2 warehouse, engine half | warehouse sources and tokenization vault (`2d8d7b21`) | none | WAREHOUSE.1 |
| V2 warehouse, platform half | platform warehouse sources and tokenization vault (`40c435cf`) | none | WAREHOUSE.2 |
| DuckDB plans | platform `plan/v2-duckdb-plans` | none | WAREHOUSE.3 |

Each built item had a plan branch (`plan/v1plus-*`, `plan/v2-*`). The feat branch carries the same
plan at a later revision. Fourteen plan branches are deleted. Two are kept because they hold commits
their feat branches lack ([Cleanup](#cleanup-for-the-orchestrator)).

## Categories and releases

| Category | 1.x ids | Group file | Release | Expansion candidate |
|---|---|---|---|---|
| Identifiers and generators | INTL-IDS.1 to .3, EDGE-CASES.1 | [mask](groups/mask.md), [generate](groups/generate.md) | 0.1.1 (INTL-IDS.1), 1.6 (INTL-IDS.2, INTL-IDS.3, EDGE-CASES.1) | X-08, X-17 |
| Masking options | MASK-KEEP.1 to .3, DATE-ENTITY.1 | [mask](groups/mask.md) | 0.1.1 (MASK-KEEP.1 to .3), 1.9 (DATE-ENTITY.1) | X-10, X-13 |
| Formats and sources | AVRO-ORC.1, .2 | [connect](groups/connect.md) | 1.8 | X-01 |
| Anonymity and privacy | ANON.1 to .9 | [trust](groups/trust.md) | 1.10 | X-12, F37 |
| Nested data | 82-E3b, NESTED-NATIVE | [connect](groups/connect.md) | 0.1.0 (NESTED-FREEZE, the refusal half), 0.1.1 (82-E3b), 1.13 (NESTED-NATIVE) | X-02, F07 |
| Joint-distribution generation | COPULA.1 to .6 | [generate](groups/generate.md) | 1.7 | X-14, F48 |
| Connectors and warehouse | 86-E0, WAREHOUSE.1 to .3 | [connect](groups/connect.md), [platform-parked](platform-parked.md) | 0.1.5 (WAREHOUSE.1, .3, with 64b, DB-NEXT and SNOWFLAKE), Section 4 (86-E0 with row 86, WAREHOUSE.2 with the platform restart) | X-06, DuckDB 11 to 13 |

Why these slots (the numbers below are from 2026-11-22; on 2026-12-10 1.x was cut into four
sections and the minors moved, see [Release schedule](#release-schedule)):

- Each category joins the #321 release whose theme it fits: identifiers with generate completeness
  (0.1.2), Avro and ORC with file sources (0.1.4), masking options with policy (1.7), anonymity with quality
  contracts (1.9, where #321 already had F37 and X-12 as fill). The numbers are after the reorder of
  2026-11-22 ([Release schedule](#release-schedule)).
- INTL-IDS.1 needs only a clean merge of main and is small, so it is fill in 0.1.1. 82-E3b is held "until 0.1.1" by the
  decision of 2026-11-21 ([decisions.md](decisions.md)), so it is fill in 0.1.1 too.
- The copula and warehouse work has no #321 release that fits. Each gets a new minor. A decision moved
  both early on 2026-11-22: the databases and warehouse release is 0.1.5 and the copula is 1.6.
- INTL-IDS.3 was planned for 0.1.0 with FAKER-MIGRATE (decision 3). FAKER-MIGRATE closed without it on
  2026-12-03, so it is in 1.6 with INTL-IDS.2. The refusal half of NESTED-NATIVE is in 0.1.0, as row
  NESTED-FREEZE (b) (decision 7).
- The library-only parts of anonymity and copula can land dark after 0.1.0 and before their release
  (decision 6).

## Items

State is one of: "built, merge as-is", "built, merge main and review" (a clean merge of main, then the
review the branch has not had), "built, port to current main" (rebase or re-apply on main and fix
conflicts), "re-plan, old branch as reference" (main moved too far; write a fresh plan that reuses the
branch), or "not built". Ahead and behind are commits against engine main.
Size is added lines, source / tests, against the merge base.

### Identifiers and generators

| Id | Branch, PR | State | Conflicts | Plan and code review | Size | Dark |
|---|---|---|---|---|---|---|
| INTL-IDS.1 | `feat/v1plus-p2.1-check-digit-schemes`, #671; 9 ahead, 93 behind | built, merge main and review | 0 | plan rev 2 and code passed review with notes. Visible CI green; ruff, mypy, regression, layers and prove-regression were skipped (draft), so their result is unknown | 177 / 334; S, 1 slice | yes |
| INTL-IDS.2 | `feat/v1plus-p2.3-national-id-generators`, no PR; 10 ahead, 331 behind | built, port to current main | 5 files, 1 source (`execution/native/_draw_sites_provider_backed.py`); the rest are generated or ledger files | plan rev 2 and code passed review, notes handled. Last CI 2026-11-06 | 617 / 658 (includes old INTL-IDS.1 commits); S | no (new providers a config can name) |
| INTL-IDS.3 | no PR; 4 ahead, 331 behind | built, port to the current default branch; 1.x (1.6), since FAKER-MIGRATE closed without it (decided 2026-12-03) | 3 files, no source | n/a | 354 / 336; S | no (changes capability rows) |
| EDGE-CASES.1 | `feat/v2-5.4-edge-case-providers`, no PR; 8 ahead, 329 behind | built, port to current main | 6 files, 1 source (the same draw-site catalog file as INTL-IDS.2) | plan rev 3; code passed review with advisory notes. Not run: a second review and the full suite | 862 / 707; S | no |

What each does. INTL-IDS.1 adds nine national check-digit schemes (gb_nhs, ca_sin, in_aadhaar, au_tfn,
de_idnr, fr_nir, es_dni, es_nie, it_codice_fiscale) to `checksums.validate` and `calc_check_digit`
through python-stdnum. FPE checksum mode keeps its 7 schemes and refuses the new ones at compile.
INTL-IDS.2 adds nine `decoy_native` providers (`synthetic_gb_nhs` and the rest) whose values pass those
schemes, for `strategy: faker`. The native and out-of-core routes do not admit them yet; they fall back
to Python with a reason code. INTL-IDS.3 makes the capability rows of the 19 Faker providers list only
the locales that work, and maps Faker's two locale failures to `provider.unsupported_locale`.
EDGE-CASES.1 adds edge-case test-data providers (boundary strings, injection strings, odd values) to
the default provider registry, opt-in by name.

Not built: X-08 region disguises (UK GDPR, PIPEDA, LGPD, APPI, DPDP) and detectors for these
identifiers. They stay candidates.

Landing steps:

1. INTL-IDS.3 (1.6, after 0.1.0): port onto current main. Regenerate the locale table against the
   Faker release that 0.1.0 ships (FAKER-MIGRATE moved 0.1.0 to Faker 40.54.0; the branch table is for
   40.23.0). The inbox item of 2026-11-18 (it_IT `address_city` not deterministic across processes)
   bears on which locales the table may list. Move the CHANGELOG entry to `changelog.d`. Run a code
   review (none is recorded), the compatibility check in [Flagged items](#flagged-items), then the
   gates. The original plan to merge it with FAKER-MIGRATE before the freeze lapsed on 2026-12-03.
2. INTL-IDS.1 (after 0.1.0): merge main into #671 (93 behind). Run the gates that the draft skipped:
   ruff, mypy, regression, layers and prove-regression. Check that a config that names a new scheme
   under FPE checksum mode gets the same reason code as today (`plan/_checks.py` reads
   `_KNOWN_SCHEMES`). Mark the nine new scheme names experimental (row EXPERIMENTAL-TIER) if it lands
   dark before 0.1.1. Then review, then the full gate, then merge.
3. INTL-IDS.2: rebase onto the INTL-IDS.1 head (`53db68113` fixes the calculator-fault path), regenerate
   the proof manifest and the draw-site catalog pins, move the CHANGELOG entry to `changelog.d`.
4. EDGE-CASES.1: rebase after INTL-IDS.2, regenerate the same catalog pins and move the CHANGELOG entry
   to `changelog.d`. Then the second review and the full suite, which were not run.

INTL-IDS.1 and the 0.1.0 row FPE-CHECKSUM-NATIVE both touch `transforms/_fpe_checksum.py`. Whichever
lands second rebases.

### Masking options

| Id | Branch, PR | State | Conflicts | Plan and code review | Size | Dark |
|---|---|---|---|---|---|---|
| MASK-KEEP.1 | `feat/v1plus-p3.1-email-keep-domain`, no PR; 6 ahead, 318 behind | built, port to current main | 20 files, 7 source. `execution/_distribution_behavior.py` moved to `contracts/distribution_behavior.py` (engine #611), so one edit has no target | plan rev 2 and code passed review with notes. No CI run ever | 887 / 1319; M | no |
| MASK-KEEP.2 | `feat/v1plus-p3.3-card-keep-bin`, ported in #1041 | merged: engine #1041 and #1046 (2026-12-10) | 6 files, 3 source | plan rev 2 and code passed review; notes fixed, one declined | 383 / 1100; S to M | no |
| MASK-KEEP.3 | `feat/v1plus-p3.4-ip-keep-prefix`, no PR; 9 ahead, 318 behind | built, port to current main | 19 files, 6 source | plan rev 2 passed with notes; code review findings fixed; no re-review recorded | 713 / 1643; M | no |
| DATE-ENTITY.1 | `feat/v2-2.1-entity-date-offset`, no PR; 6 ahead, 318 behind | built, port to current main | 19 files, 8 source; touches the chunked and multi-table paths that 0.1.0 changed | plan rev 2 passed; code review finding fixed, "awaiting re-review" | 965 / 1776; M to L | no |

What each does. MASK-KEEP.1 is an opt-in email mask that keeps the domain or its class (free mail or
corporate). MASK-KEEP.2 is a `keep_bin` option on Luhn checksum FPE: the card BIN stays and the output
stays Luhn-valid. MASK-KEEP.3 is an opt-in `ip_prefix` strategy (Crypto-PAn style) that keeps the subnet
prefix, with residual-PII and leak-check changes for it. DATE-ENTITY.1 adds `entity_key` to
`date_shift`, so all dates of one entity move by the same offset. All four are opt-in: a config that
does not use them gives the same bytes. They add reason codes (the registry is append-only; use
`since=UNRELEASED`).

Not built: series noise for numeric time series (the rest of X-13), and V2-2.2 DICOM, which needs
DATE-ENTITY.1 (candidate X-21).

Landing steps:

1. MASK-KEEP.2 is merged. Port the .1 and .3 branches, in that order, in release 0.1.1 (decided
   2026-12-11; they were in 1.9). They share the reason registry, draw-site and sentry churn.
   INTL-IDS.1 touches `transforms/_fpe_checksum.py`, which MASK-KEEP.2 changed, so it rebases.
2. MASK-KEEP.1: its first CI run (the branch has never had one).
3. MASK-KEEP.3: a re-review after the fix (none is recorded). Check that the residual-PII verifier
   output does not change for configs that do not use `ip_prefix`.
4. DATE-ENTITY.1 stays in 1.9: port, re-run against the current chunked and multi-table routes, then the re-review
   the branch is waiting for.

### Formats and sources

| Id | Branch, PR | State | Conflicts | Plan and code review | Size | Dark |
|---|---|---|---|---|---|---|
| AVRO-ORC.1 | `feat/v1plus-p4.1-avro-orc`, no PR; 7 ahead, 318 behind | built, port to current main | 15 files, 7 source (`config/_sources.py`, `config/_targets.py`, `fileaccess/adapters/arrow.py`, `profile/_readers.py`, reasons, `run_result/_model.py`). `fileaccess` changed a lot since | plan rev 2 passed re-review; code review not done ("awaiting code review") | 1790 / 4907; M | no |
| AVRO-ORC.2 | not built | not built | n/a | no plan | CLI wiring; S to M (estimate) | no |

AVRO-ORC.1 adds Avro and ORC file sources and targets to the engine: its own Avro container reader
with block caps, ORC through pyarrow. The plan adds no dependency, and `pyproject.toml` and `uv.lock`
show no change on the branch. It adds a field to the run-result model, which needs a compatibility check
([Flagged items](#flagged-items)).

Landing steps: port AVRO-ORC.1 onto the current `fileaccess` package, then its code review, then the
compatibility check, then plan and build AVRO-ORC.2 (the CLI half) after the engine release.

### Anonymity and privacy

One stack. Each branch contains its parent; the GitHub PR bases already follow this order:
main, ANON.1 (#672), ANON.2 (#673), ANON.3 (#687), ANON.4 (#689), ANON.5 (#690), ANON.6 (#694).
CI passed on every PR head (against old bases). No PR has a review or a comment on GitHub.

| Id | Branch, PR | State | Conflicts | Plan and code review | Size (cumulative) | Dark |
|---|---|---|---|---|---|---|
| ANON.1 | `feat/v2-3.1-generalization-hierarchies`, #672; 10 ahead, 93 behind | built, merge main and review | 0 | plan rev 2: review findings folded in. No passed plan recorded | 1162 / 1323; S | yes |
| ANON.2 | `feat/v2-3.2-anonymity-metrics`, #673; 27 ahead | built, merge main and review | 0 | plan rev 3: review findings folded in. No passed plan recorded. The plan links a stale CLI branch | 2290 / 2676; S | yes |
| ANON.3 | `feat/v2-3.3a-anonymity-models`, #687; 32 ahead | built, port to current main | 2: `.importlinter`, `tests/sentry/layout/test_import_layers.py` | V2-3.3 plan rev 3: review findings folded in. No passed plan for this half | 2752 / 3063; S to M | yes |
| ANON.4 | `feat/v2-3.3-enforcement-search`, #689; 41 ahead | built, port to current main | the same 2 (from ANON.3) | plan rev 3; code-review gaps fixed in `5b339739`. No passed review recorded | 3546 / 4783; M | yes |
| ANON.5 | `feat/v2-3.4-microaggregation`, #690; 45 ahead | built, port to current main | the same 2 | plan header says "revision 1 (awaiting plan review)" but a code-review fix commit exists (2026-11-07); header is stale. No passed plan | 4049 / 5574; S | yes |
| ANON.6 | `feat/v2-3.5-risk-utility-report`, #694; 54 ahead | built, port to current main without the freeze edits (decision 1) | 5: `.importlinter`, `docs/frozen-surfaces.md`, `compat_corpus/regenerate.py`, `compat_corpus/test_compat_corpus.py`, `test_import_layers.py`. The port drops the edits to the last three, so 2 are left | plan rev 4: the review of rev 1 passed with notes; code review record 2026-11-12. No passed plan | 4790 / 7515; M | yes, once the freeze edits are dropped |
| ANON.7 | not built (V2-3.1b) | not built | n/a | no plan found | config for hierarchies; size not known | no |
| ANON.8 | not built (V2-3.3 slice 2) | not built | n/a | outlined in the V2-3.3 plan | config keys, planner, reason codes; M (estimate) | no |
| ANON.9 | not built (V2-3.5 slice 2) | not built | n/a | outlined in the V2-3.5 plan | evidence and CLI wiring; M (estimate) | no |

What it does. ANON.1: per-quasi-identifier generalization hierarchies and the lattice of level vectors.
ANON.2: k-anonymity, l-diversity and t-closeness measurement, value-free. ANON.3: privacy-model
descriptors, frequency sets, and a new bottom-tier private package `decoy_engine._value_family`
(main's layer contract forbids the back edge otherwise). ANON.4: the least-information-loss lattice
search with a suppression budget. ANON.5: MDAV microaggregation for numeric quasi-identifiers.
ANON.6: the `risk-utility-report/v1` document (prosecutor, journalist and marketer risk as ARX computes
them, information loss, rows suppressed). ANON.1 to ANON.6 are library only. Without ANON.7 to ANON.9 no
config can reach them. The public names `decoy_engine.anonymize` and `quality.anonymity` need the
EXPERIMENTAL-TIER marking before any of them lands dark.

Landing steps:

1. A fresh plan review for ANON.1 to ANON.6, since no plan is recorded as passed. Check that each folded finding
   is closed. Fix the stale CLI-branch links in the ANON.2 plan and the stale header in the ANON.5 plan.
2. Merge main into ANON.1, then ANON.2 (both clean). Re-run the layer sentry. Review each.
3. Mark `decoy_engine.anonymize` and `quality.anonymity` private or experimental (row EXPERIMENTAL-TIER)
   before the first item lands dark.
4. Fix the two layer-contract conflicts once at ANON.3 (register `_value_family` in the bottom tier of
   main's current contract) and carry the fix up the stack. This is cheaper than a fix per branch.
5. ANON.4: re-capture the dark golden literals against current main.
6. ANON.5, then ANON.6. The ANON.6 port drops its edits to `docs/frozen-surfaces.md`, the compatibility
   contract and the compat corpus, so ANON.6 lands dark and `risk-utility-report/v1` is not frozen yet.
7. Plan and build ANON.7, ANON.8 and ANON.9 for release 1.10 (1.9 before 2026-12-10). The release that ships ANON.9 (the first use
   a user can reach) freezes `risk-utility-report/v1`: it adds the tag to `docs/frozen-surfaces.md` and
   the compatibility contract (contract 3.1), and captures the compat corpus for it (decision 1).

### Nested data

| Id | Branch, PR | State | Conflicts | Plan and code review | Size | Dark |
|---|---|---|---|---|---|---|
| 82-E3b | `feat/f07-e3b`, #684; 20 ahead, 14 behind | merged: engine #1043 (2026-12-10) | 5 files, 3 source (plan checks moved on main) | plan `E:plan/f07-path-discovery` rev 3; review findings fixed, with no 0.1.0 findings left. CI: one failure (companion wheel, Linux 3.11 aarch64), cause not read | 2202 / 1307; S | no (new `rules` key) |
| NESTED-NATIVE | none (candidate from CLI #385) | not built | n/a | no plan | not sized | no |

82-E3b lets a `nested` column carry `provider_config.rules`, a list of `{target, strategy,
strategy_config, namespace?}`. The single-rule form does not change. NESTED-NATIVE is masking fields
inside native Parquet and Arrow struct, list and map columns (`address.street`, `tags[*]`). Today such a
column can only pass through or be dropped. Its first step, from #385, was to confirm and test that a
native struct, list or map column fails closed. That refusal half is now 0.1.0 row NESTED-FREEZE (b) in
[connect](groups/connect.md) (decision 7). NESTED-NATIVE keeps the masking half, in 1.x.

82-E3b is merged (engine #1043). NESTED-NATIVE needs a plan; it uses the same path selector as X-02
and F07, so plan it with the rest of row 82 for 1.13 (1.11 before 2026-12-10).

### Joint-distribution generation

A second stack: main, COPULA.1 (#703), COPULA.2 (#705). COPULA.3 was built on an older copula state
(merge base with #705 is `7a43b04c`) and must be rebased onto the COPULA.2 head.

| Id | Branch, PR | State | Conflicts | Plan and code review | Size | Dark |
|---|---|---|---|---|---|---|
| COPULA.1 | `feat/v2-4.2-copula-foundations`, #703; 6 ahead, 73 behind | built, merge main and review | 0 | plan `plan/v2-4.2-4.3-gaussian-copula` rev 3: review findings and the decisions on them folded in. No passed plan | 905 / 5115; S | yes |
| COPULA.2 | `feat/v2-4.2-4.3-gaussian-copula`, #705; 24 ahead | built, port to current main | 2, both list appends (`scripts/dev/sentry_registry.toml`, `tests/sentry/secret_material_census.json`); keep both sides | same plan | 1656 / 6645 (cumulative); S | yes |
| COPULA.3 | `feat/v2-4.4-copula-quality-report`, no PR; 20 ahead, 329 behind | built, port to current main | 3 (`CODEMAP.md`, `docs/methodology-registry.yaml`, the census file), plus the rebase onto COPULA.2 | plan rev 2 (revised after review of rev 1); code review and re-review recorded 2026-11-08 | 2686 / 8153 cumulative; about 4 quality modules of its own; M | yes |
| COPULA.4 | not built (V2-4.1) | not needed: standalone model kept (decision 5) | n/a | none; `distribution-snapshot/v1` does not change | n/a | n/a |
| COPULA.5 | not built (V2-4.5 or DPS-4) | not built | n/a | route chosen at the COPULA.5 plan, after a survey (decision 2) | not sized | no |
| COPULA.6 | not built | not built | n/a | no plan. The copula plan adds no config key and no strategy, so a config cannot reach the copula until this is planned | not sized | no |

What it does. COPULA.1: the copula model object, disclosure floors, nearest-correlation fix and normal
numerics. COPULA.2: `fit_gaussian_copula` (marginals from a caller's snapshot, correlation from the
frame) and `sample_gaussian_copula`, with categorical, null-as-state and mixed columns, and seed-wipe
discipline. It adds exactly the two `seed` census rows approved on 2026-11-19. COPULA.3: a
value-free quality report for copula output (marginal fit, pairwise correlation and contingency
similarity, distance to closest record), with every real-data statistic passing the disclosure floors.
The public name `generation.copula` needs the EXPERIMENTAL-TIER marking before COPULA.1 lands dark.

Landing steps:

1. A fresh plan review for COPULA.1 and COPULA.2 (no passed plan recorded).
2. Mark `generation.copula` private or experimental (row EXPERIMENTAL-TIER).
3. Merge main into COPULA.1 (clean); review; merge.
4. COPULA.2: resolve the two append conflicts, re-run the census sentry and confirm exactly two new
   rows, send the mutation table for sign-off, as the 2026-11-19 reply asks.
5. COPULA.3: rebase onto the COPULA.2 head, drop its two seed census rows with empty reasons (they
   duplicate the approved rows), move the CHANGELOG entry to `changelog.d`, re-capture
   `tests/unit/generation/copula/quality/_dark_golden.json`, fix the plan's stack line, open the PR,
   review.
6. Plan COPULA.5 (survey of established tools first; the DP route is chosen in that plan) and COPULA.6
   for release 1.7 (1.6 before 2026-12-10). COPULA.4 is not needed (decision 5).

### Connectors and warehouse

| Id | Branch, PR | State | Conflicts | Plan and code review | Size | Dark |
|---|---|---|---|---|---|---|
| 86-E0 | `feat/f01-e0`, #667; 9 ahead, 94 behind | built; a record, not a feature | 0 | spike against plan the `f01-postgres-target` plan (2026-11-17) rev 3. pg-gate: 71 pass, 4 fail. Cell e fails on all four statement paths: a real negative result (DuckDB `interrupt()` does not cancel the server statement). It needs an expected-fail marker. Fallback cell e2 passes | 1 / 510, record 37 lines | n/a |
| WAREHOUSE.1 | engine warehouse and tokenization work at `2d8d7b21`, no PR; 11 ahead, 467 behind | re-plan, old branch as reference | 9 files, 7 source (`_tokenize.py`, `_pipeline.py`, adapters, `connectors/postgres_snapshot.py`, draw-site inventory) | no plan review found | 1365 / 1732 including the tokenize part; L | no |
| WAREHOUSE.2 | platform warehouse and tokenization work at `40c435cf`, no PR; 22 ahead, 312 behind | re-plan, old branch as reference; parked with the platform | 36 files, nearly all in the vault | none found | about 3.5k added lines outside the vault | no |
| WAREHOUSE.3 | platform `plan/v2-duckdb-plans`, no PR; 32 ahead, 59 behind | built (docs), merge as-is | 0 | 17 plan drafts, an audit and a master note; review state per plan not checked | 5353 doc lines | n/a |

86-E0 tests the F01 Postgres write design. Cell e: `interrupt()` on the DuckDB connection does not cancel
a running `postgres_query` or `postgres_execute` and does not stop a connect. Cell e2 shows that
`pg_cancel_backend(pid)` from a second session works, and cell h shows that `PGCONNECT_TIMEOUT` bounds a
connect. Q15 is decided (decision 4): F01 uses a watchdog session with `pg_cancel_backend`, plus
`statement_timeout`, `lock_timeout` and `PGCONNECT_TIMEOUT`.

WAREHOUSE.1 holds the DuckDB attach core, the catalog browser and the DuckDB-file source
(`connectors/duckdb_attach/`), the multi-part Parquet export reader (`connectors/parquet_dataset.py`) and
a warehouse export fidelity record. It also holds the `tokenize` strategy and `token_vault_writer`,
which main now has in another form (B-6). WAREHOUSE.2 holds the platform DuckDB sources (fence, file
provider, catalog endpoint, `/from-database` route, source picker, multi-part staging, a guide) and the
vault work, which main has as B-6. None of the DuckDB or warehouse parts exist on main.

Landing steps:

1. 86-E0: mark cell e expected-fail (it records that DuckDB `interrupt()` does not cancel the server
   statement), then merge #667 as a record (decision 4). F01 (row 86) is 1.x, in Section 4 (decided 2026-12-10; it was 1.11, and 1.9
   before the reorder of 2026-11-22), with the watchdog design.
2. WAREHOUSE.3: merge as docs whenever a platform docs merge is allowed. It is the input to the plans.
3. WAREHOUSE.1 (release 0.1.5, with DB-NEXT and SNOWFLAKE): write a fresh plan for the DuckDB attach (the multi-part Parquet reader moved to SRC-PREFIX in 0.1.1, decided 2026-12-14) on the current
   connectors and `fileaccess`, using the branch as reference. Leave out every tokenize and vault commit.
4. WAREHOUSE.2: the same for the platform half, when the platform restarts ([platform-parked.md](platform-parked.md)).

## Flagged items

The rule: additive or opt-in work goes in a 1.x minor. An item that changes a default, existing output,
run-metadata hashes or a frozen surface is flagged here with what it needs.

| Id | What changes | Needs |
|---|---|---|
| INTL-IDS.3 | The capability rows that the cockpit and platform read, the run-metadata hashes, and the error a bad-locale config gets. Data output stays byte-identical per the plan (not checked against the frozen-surface docs) | Decision 3 (land before the 1.0 freeze with FAKER-MIGRATE) lapsed: FAKER-MIGRATE closed without it on 2026-12-03. It now changes these in its own 1.x minor (1.6). Needs a compatibility check before that minor: the changed run-metadata hashes and the bad-locale error must fit the 1.x rules, or a new decision is made |
| ANON.6 | Would add the frozen output tag `risk-utility-report/v1` to `docs/frozen-surfaces.md`, the compatibility contract (contract 3.1) and the compat corpus. Additive, but permanent for 1.x once released | Decided (decision 1): ANON.6 lands dark without these edits; the release that ships ANON.9 freezes the tag |
| AVRO-ORC.1 | Adds a field to the run-result model and new reason codes | A compatibility check, not a decision: 1.x if the field is optional and absent for other formats, else 2.0 |
| MASK-KEEP.3 | Touches the residual-PII verifier | A check that verifier output does not change for configs without `ip_prefix` |
| EDGE-CASES.1 | Adds providers to the default registry (an approved exception). No existing output changes | Nothing more; noted because the names become reserved |
| COPULA.2 | Adds two `seed` rows to the secret-material census | Already approved (2026-11-19) |

## Decided 2026-11-22

"Go with recommended on all of it", decided 2026-11-22. These are now decisions, recorded in
[decisions.md](decisions.md).

1. **`risk-utility-report/v1` (ANON.6).** Freeze the tag only in the release that ships ANON.9 (the
   first use a user can reach). ANON.6 lands dark without the edits to `docs/frozen-surfaces.md`, the
   compatibility contract and the compat corpus. That release adds them.
2. **Copula DP route (COPULA.5).** Decide at the COPULA.5 plan, after the survey of established tools
   the dev rules ask for. The two routes are DPCopula style (the old V2-4.5 outline: noise on the
   correlation release of this model) and PrivBayes (DPS-4): a DP mutual-information greedy build of a Bayesian network over candidate pairs, then 2- and 3-way marginals measured under a Gaussian mechanism with an RDP or zCDP path in `PrivacyBudget`, then a sampler that conditions on k parents (the engine has a single-parent `condition_on` sampler). Start it only when joint-distribution DP is confirmed as a buyer priority. COPULA.1 to COPULA.3 do not depend on it.
3. **Faker locales (INTL-IDS.3).** Land it before the 1.0 freeze, together with FAKER-MIGRATE, which
   already regenerates the goldens. This is a named exception to the land rule. (Lapsed:
   FAKER-MIGRATE closed without INTL-IDS.3 on 2026-12-03. It is a 1.x item in 1.6.)
4. **Q15 (#667, row 86 F01).** The F01 publisher bounds a statement with a watchdog session that calls
   `pg_cancel_backend` (cell e2), plus `statement_timeout` and `lock_timeout`, and `PGCONNECT_TIMEOUT`
   for connect (cell h). #667 merges as a record, with cell e marked expected-fail. Row 86 is 1.x (1.9).
5. **Copula snapshot (COPULA.4).** Keep the standalone copula model. `distribution-snapshot/v1` does not
   change, so COPULA.4 is not needed.
6. **Dark landing.** Library-only items (INTL-IDS.1, ANON.1 to ANON.6, COPULA.1 to COPULA.3) may merge
   after 1.0.0 and before their release slot. Their new names are marked private or experimental (row
   EXPERIMENTAL-TIER) until the release that wires them.

The V2-to-V1 evaluation was then decided (vault `V2-TO-V1-EVALUATION-2026-11-22.md`) on the
same day. The rule behind it: a common use case does not wait for 2.0 when it could ship in V1.

7. **New 1.0 rows (evaluation ranks 2 to 4).** NESTED-FREEZE in [connect](groups/connect.md), 2 slices:
   (a) the nested `target` path is limited to a closed RFC 9535 subset, checked at compile; (b) a native
   struct, list or map column with no rule fails with a coded reason. FIT-CODES-TEXT in
   [generate](groups/generate.md), 1 slice: `decoy fit` keeps zero-padded codes such as ZIPs as text.
   NESTED-NATIVE stays 1.x for masking inside native nested columns.
8. **The 3 standby items are 1.x, not 1.0.** FIT-DATE-SHAPE (backlog M3) and FIDELITY-ONE-INFERENCE
   (backlog M5) go to 1.2, opt-in through BEHAVIOR-VERSION. TARGET-DUP-REFUSE goes to 1.1 as a warning,
   pending a check: if main (engine #589) still loses data when two tables write to one target, it moves
   to 1.0.
9. **1.x reorder.** 64b moves to 1.1. One more database (DB-NEXT: MySQL or SQL Server) and Snowflake
   come in 1.5, before the copula and anonymity releases. The copula moves from 1.10 to 1.6. One
   behavior-version key (BEHAVIOR-VERSION) for generation, detection and profiling goes in 1.1. The
   other themes keep their order ([Release schedule](#release-schedule)).

## Cleanup for the orchestrator

Done on 2026-11-22:

- Deleted 14 engine plan branches. Each feat branch carries the same plan at a later revision.
- Deleted the merged CLI branches `docs/v1x-v2-classification` (#284) and `docs/v2-vault-streaming-rows`
  (#232).
- Closed engine #333, and CLI #321 (replaced by this page) and #385 (folded into #386).
- Retitled the 11 draft engine PRs (#671, #672, #673, #687, #689, #690, #694, #703, #705, #684, #667)
  with the prefix "1.x". New PRs for this program use the same prefix.

Still to do:

1. Two engine plan branches are kept, because they hold commits that their feat branches lack:
   `plan/v2-3.3-enforcement-search` and `plan/v2-3.5-risk-utility-report`. Fold those commits into the
   feat branch at the ANON.4 and ANON.6 plan review, or keep the branch. Then delete it.
2. Drop the tokenize and vault halves of the warehouse work (`2d8d7b21` in engine,
   platform) when WAREHOUSE.1 and WAREHOUSE.2 are re-planned. Keep the branch as reference until then
   (the branch holds in the private companion repo mark it high lost-work risk).
3. Update the vault `BRANCH-LIST.md` and the memory note on V1+ and V2 branches to the 1.x ids.
4. Rename `v2-v3-expansion-candidates.md` to `expansion-candidates.md`. Not done here because the archive
   snapshot, the 2026-11-18 handoff and a 2026-11-08 record link to the old name.
5. Platform branch `fix/file-access-authz-v2`: an old plan-doc branch (4 commits, 2026-10-02, plan rev 1
   to 3.1 of the `file-access-authz-engine-platform` plan (2026-10-02)). Main has the same plan file
   at a later revision, so the branch holds no lost work. It is not part of this program. Delete it with
   the next platform branch cleanup.

Related open PR: CLI #361 adds row STRUCTURE-REVIEW, the end-of-1.x structure review, to the health
group. It is the last 1.x item and merges on its own.

## Release schedule

Carried from #321, updated on 2026-11-22 and cut into four sections on 2026-12-10 (decided,
[decisions.md](decisions.md)). Section 5 was added on 2026-12-11. Changes from #321: rows 24p, 24q and 24s left 0.1.2 (24p and 24q became
0.1.0 rows on 2026-11-19, and 24s closed); row 84 closed; the named speed slots of 2026-11-19
([post-1.0-plan.md](post-1.0-plan.md)) are placed; the seven categories above are slotted; two new
minors (databases and copula) were added on 2026-11-22.

Order history. On 2026-11-22, after the V2-to-V1 evaluation (vault
`V2-TO-V1-EVALUATION-2026-11-22.md`), 64b moved to 0.1.1, put one more database and Snowflake
before the copula and anonymity releases, and moved the copula from 1.10 to 1.6. On 2026-12-10 the
releases were cut into the four sections below. Each section says which rows moved.
(decided 2026-12-22) PIP-NATIVE-EXTRA and PYPI left 0.1.3 and wait for a customer request; installs are
the curl download and the container image.

The no-guessing program (remove pandas, retire legacy paths, stop run-time type inference) has its rows
in [no-guessing.md](no-guessing.md). They are ranked first in 1.x planning after V1 (decided 2026-12-22).

The releases after 0.1.0 come in five sections. Sections 1 to 4 are in this order; Section 5 runs beside
them:

| Section | Releases | What it holds |
|---|---|---|
| [1. Fast and solid](#section-1-fast-and-solid-fix-releases-and-011) | fix releases and 0.1.1 | Windows, the fix releases, the routing and native-speed program, 0.1.1 run in production pipelines. The final benchmark sweep (step 6) runs when the speed program is done, not after every 0.1.1 row; the launch benchmark runs earlier, at step 3a |
| [2. Enterprise ready](#section-2-enterprise-ready-about-012-to-015) | about 0.1.2 to 0.1.5 | secrets and keys, proof, larger runs with vaults and buckets, Azure Blob, install methods and support policy, database and warehouse sources (read only) |
| [3. Breadth](#section-3-breadth-about-16-to-113) | about 1.6 to 1.13 | generate completeness, joint-distribution synthesis, file formats, masking options and policy, quality contracts and privacy risk, the rest of the evidence work, scan baselines, nested data |
| [4. Later](#section-4-later) | after Section 3 | database write-back and application-ready databases, the platform restart, the pool, 2.0 |
| [5. Backlog releases](#section-5-backlog-releases) | beside Sections 1 to 4 as fill, then after Section 4 | the feature-backlog items with no release and the corrective themes that no scheduled row needs first, in parallel lanes |

The sections and their order were decided 2026-12-10; Section 5 was decided 2026-12-11. The minor numbers inside a section
may still shift: under the pre-release rule, no product decision is locked until the release is
called.

Rules for Sections 1 to 4:

- The TNR placement of 2026-12-10 (CLI #583) stands. The TNR rows are fill. STRUCTURE-REVIEW comes
  last, after every other 1.x item.
- There are two benchmarks (decided 2026-12-11). Step 3a is the launch benchmark. It runs after QA and
  before V1 is complete, measures V1 as shipped, fills the website tables, and makes no
  strategy-by-route claims. Step 6 is the final sweep. It waits for the speed work to be complete, not
  for every 0.1.1 row: 0.1.1 rows that are not speed work do not hold it.
- Section 2 reads databases. It does not write to them. Database write-back waits for Section 4.

How to read it:

- A minor has one headline group from Later, a time budget, and fill: first from that group's
  candidates, then small rows from other groups. Fill that does not fit stays in the pool. It never
  delays the release.
- Size is in slices. A slice is one reviewed pull request of about 800 hand-written lines or fewer
  ([working-rules.md](working-rules.md), 4.2). The numbers are rough.
- "Engine release" says whether the minor needs engine code that is not yet in a release. If so, the
  CLI half waits for the engine release and the repin.
- Before a minor is planned, check each item against [2.0-holding.md](2.0-holding.md).
- Inside a section, the order is a recommendation by user value and dependency. A user request can
  move a theme earlier. Moving one is an edit here plus a line in [decisions.md](decisions.md).
- When a move empties part of a minor, the minor's section says what moved in or back.
- Dates are not given. A minor is planned as two to three weeks of work.

0.1.0 itself is not 1.x. The V2-to-V1 cut added the 0.1.0 rows NESTED-FREEZE and FIT-CODES-TEXT. No built
item of this program is in 0.1.0: INTL-IDS.3 did not land with FAKER-MIGRATE (decided 2026-12-03) and is
now a 1.x item in 1.6.

Dependencies across the sections:

- 0.1.1 holds BEHAVIOR-VERSION, which 1.6 (FIT-DATE-SHAPE, FIDELITY-ONE-INFERENCE) needs.
- 0.1.1 holds row 64 CLI-CLOUD, which 0.1.4 (CLOUD-CHUNKED, Azure Blob) and 1.8 (87 F02) need.
- 0.1.1 holds row 36 L2-cli, which row 30 SCAN-LIB (0.1.2) needs.
- 0.1.2 holds 79b, whose `key_version` CLIENT-KEYS (0.1.2) and the policy rows of 1.9 need.
- 0.1.1 holds PIPE-PARAMS, which CLIENT-KEYS (0.1.2) and RUN-PARAMS (0.1.2) need.
- 0.1.2 holds row 32 DRIFT, which DRIFT-LIGHT (0.1.2) needs. DRIFT-LIGHT on cloud inputs also needs row
  87 (1.8), so its local inputs come first.
- 0.1.5 holds 64b and its Postgres CI lane, which row 86 F01 (Section 4) needs.
- 1.10 holds F35, which comes before F32 in 1.11 (Q5, decided 2026-11-08). F36 slice 4 comes after F32
  E1b, so it is in 1.11 too (registry chain order, decided 2026-11-03).
- 1.13 (82 F07, NESTED-NATIVE) uses the path grammar that 0.1.0 row NESTED-FREEZE fixes.
- The copula (1.7) depends on no other 1.x release. The anonymity stack (1.10) needs only F35, which
  is in the same release.

### Section 1: Fast and solid (fix releases and 0.1.1)

| Release | Theme | Headline rows and 1.x items | Size (slices) | Engine release |
|---|---|---|---|---|
| a later 0.1.x release | Windows | 89 WIN-FEAS, 6 WIN-RUNNER (decided 2026-12-04) | see [release](groups/release.md) | only if a fix is in the engine |
| fix releases | Fixes and small speed work | Maintenance rows, patch entries of the corrective backlog; TNR-TEST-SIZE, TNR-REL-FALLBACK, TNR-API-MANIFEST as fill | 1 to 4 each | only if a fix is in the engine |
| fix releases and 0.1.1 | The speed program | the routing 1.x plan (in review) and the generate speed catalog (planned); CHUNK-PARALLEL, RUST-DATE-TEXT, FK-CHUNKED-HASH-CHILD | not sized; set by the two plans | yes |
| 0.1.1 | Run in production pipelines | memory work (DECIMAL-CHUNKED, CALC-CHUNKED, QUARANTINE-CHUNKED, linked jobs on disk); 64, 85, BEHAVIOR-VERSION, SEAM-REASONS, PIPE-PARAMS, MASK-KEEP.1 to .3, SRC-PREFIX, INIT-RULES, OUTPUT-CASE, CELL-SCAN; scope cut: 36, then 29, 32c (opt-in model), LANG-SIDECAR; fill 82-E3b, INTL-IDS.1, TARGET-DUP-REFUSE | about 29, plus INIT-RULES about 5, plus PIPE-PARAMS, SRC-PREFIX, OUTPUT-CASE and CELL-SCAN not sized | yes |
| end of Section 1 | Final benchmark sweep (step 6) | every mask strategy and generate provider on every route | n/a | no |

Detail for each release: [section-1.md](releases-1x/section-1.md).

### Section 2: Enterprise ready (about 0.1.2 to 0.1.5)

Source: the enterprise readiness record, findings E1 to E8 (CLI
commit `c2c5dc3d`,
`docs/records/2026-12-10-enterprise-readiness-reconciliation.md`, pending merge; a fact check asked
for corrections). This section takes the items placed by decision on 2026-12-10. It does not take the
record's "Proposed order" table. Two parts of the record are not in this section: the database write
target of E1 (Section 4) and the platform restart date of E4 (Section 4).

| Release | Theme | Headline rows and 1.x items | Size (slices) | Engine release |
|---|---|---|---|---|
| 0.1.2 | Secrets, keys and proof | WHOLE-COLUMN-PREPASS; 83, 79b, RUN-PARAMS, CLIENT-KEYS, TOKEN-VAULT-MAC, a crypto inventory; 72, 30, 32, DRIFT-LIGHT; plus placed backlog items ([placement table](releases-1x/section-5.md#corrective-themes-placed-elsewhere)) | about 16, plus 10 rows not sized | yes |
| 0.1.3 | Container image and support policy | CHECKS-CHUNKED, LINKED-CHECKS-BOUNDED, VAULT-STREAM; 90a, 38, 42; candidate PY-VERSIONS; scope cut: 58b, 61b, 74b; plus placed backlog items ([placement table](releases-1x/section-5.md#corrective-themes-placed-elsewhere)); the support window (the certified row on a supported Python moved to 0.1.0 as PY-FLOOR, decided 2026-12-11) | about 11, plus placed backlog items not sized | yes |
| 0.1.4 | Larger runs with vaults and buckets | SORT-DEDUPE-DISK, GEN-CHUNKED, TOKENIZE-CHUNKED, CLOUD-CHUNKED, Azure Blob storage | not sized; needs plans | yes |
| 0.1.5 | Database and warehouse sources, read only | GEN-UNIQUE-STREAM; 64b, DB-NEXT (MySQL or SQL Server), SNOWFLAKE; WAREHOUSE.1, WAREHOUSE.3; digest pins for custom providers | not sized; needs plans | yes |

Detail for each release: [section-2.md](releases-1x/section-2.md).

### Section 3: Breadth (about 1.6 to 1.13)

The decision named six themes for this section: generate completeness, joint-distribution synthesis,
more file formats, quality contracts and privacy risk, scan baselines, and nested data. They keep that
order. Two old themes that the 2026-12-10 decision does not name stay in this section, next to their
old neighbours: masking options and policy (old 1.7) and the rest of the evidence work (old 1.10).
So the section runs to 1.13 for now. The decision said "about 1.6 to 1.10".

| Release | Theme | Headline rows and 1.x items | Size (slices) | Engine release |
|---|---|---|---|---|
| 1.6 | Generate completeness and identifiers | 24qb, FIT-DATE-SHAPE, FIDELITY-ONE-INFERENCE; INTL-IDS.2, INTL-IDS.3, EDGE-CASES.1 (24r and 24n are closed); plus placed backlog items ([placement table](releases-1x/section-5.md#corrective-themes-placed-elsewhere)) | about 10, plus placed backlog items not sized | yes |
| 1.7 | Joint-distribution synthesis | COPULA.1 to COPULA.3, COPULA.5, COPULA.6 (COPULA.4 not needed); candidate F48 | about 10 (COPULA.5 and .6 not sized) | yes |
| 1.8 | More file sources and formats | 87; AVRO-ORC.1, AVRO-ORC.2; plus placed backlog items ([placement table](releases-1x/section-5.md#corrective-themes-placed-elsewhere)) | about 13, plus placed backlog items not sized | yes |
| 1.9 | Policy and date options | 81 with 24zt; DATE-ENTITY.1 | about 8 | yes |
| 1.10 | Quality contracts and privacy risk | 69, 68 (without its slice 4 registry); ANON.1 to ANON.9 | about 17 | yes |
| 1.11 | Evidence, the rest | 78, 70, then the 68 F36 slice 4 registry | about 9 | yes |
| 1.12 | Scan baselines and drift | 31, 80 | about 6 | yes |
| 1.13 | Nested data | 82; NESTED-NATIVE | about 7 | yes |

Detail for each release: [section-3.md](releases-1x/section-3.md).

### Section 4: Later

Decided 2026-12-10: database writes wait for a while. Reading comes first (Section 2).

Detail for each release: [section-4.md](releases-1x/section-4.md).

### Section 5: Backlog releases

Decided 2026-12-11: work both backlogs, slot each item where it makes sense, and group the items so that
the work flows and can run in parallel. Section 5 holds the feature-backlog items with no release and
the corrective themes that no scheduled row needs first. The work is cut into lanes by code area, each
lane into ordered steps (fix first, then build), and a release batch takes the next step from several
lanes. A batch ships as fill in an earlier minor or as its own minor after Section 4. It never delays a
row of Sections 1 to 4. The backlog items that belong earlier moved into Sections 1 to 3 on the same
day ([decisions.md](decisions.md)); Section 5 is what is left. No Section 5 release is called.

Detail: [section-5.md](releases-1x/section-5.md).

## The upgrade path

On the website install, `decoy upgrade` swaps the whole managed runtime (CLI and its pinned engine) to a
newer signed bundle and keeps the old one on disk. To go back, run `decoy upgrade --version X.Y.Z` with
the number of the earlier release. Every 1.x release must keep:

| Keep | Rule | Where it is stated |
|---|---|---|
| Config schema additive only | A config valid in 1.x loads in every later 1.x. New keys are optional. From the stable 1.0 on it also gives the same result. Before that the output may change, and the changelog names it. | [post-1.0-plan.md](post-1.0-plan.md); `E:docs/compatibility-contract.md` sections 3.4 and 4.1 |
| Exit codes and reason strings stable | An exit code keeps its meaning. The reason registry is append-only. | [post-1.0-plan.md](post-1.0-plan.md); [2.0-holding.md](2.0-holding.md) |
| Report tags versioned | A new report shape is a new tag. From the stable 1.0 on, a reader for every tag stays. | `E:docs/compatibility-contract.md` sections 3.1 and 4.2 |
| The engine compatibility contract | Artifact formats, the vault, determinism and Faker data within a major, the public API, disguises. | `E:docs/compatibility-contract.md` sections 3, 4 and 8 |

Three points these rules do not cover yet (found 2026-11-18 by #321):

1. **Going back must be safe.** A newer minor may write a new artifact version (a library record, a
   resume store, a scan set, a risk-utility report). Write it only when the new feature is used, and
   make an older 1.x refuse an unknown version with a coded reason.
2. **Later engine code already on main ships in 0.1.0.** Engine slices of 1.x rows that merge before the
   engine release that 0.1.0 pins (F16 E2a, F23 E1 and E2, F10 E1 and E2) ship with 0.1.0. Each must stay
   unreachable from the frozen surface, or be added to the frozen surface map on purpose at REL-GATE
   (row 93). Dark landing (decision 6) is the same case after 0.1.0.
3. **The local record library is a stored format.** 1.0 freezes the record layout under `.decoy/` (row
   37). Later minors add record kinds and never change an existing one.

The update channel point from #321 is now 0.1.0 row UPGRADE-KEY ([release](groups/release.md)).

## Corrective backlog by bucket and theme

The current corrective backlog is in [corrective-backlog.md](corrective-backlog.md), one file per area in [corrective/](corrective/).
Where each theme goes, and the counts by bucket, are in the [placement table](releases-1x/section-5.md#corrective-themes-placed-elsewhere).

## Not verified

- The ahead and behind counts are from 2026-11-22. Since the audit of 2026-12-10, MASK-KEEP.2 and
  82-E3b have merged. That audit found that none of the built 1.x work was merged: the drafts and
  branches date from 2026-11-06 to 2026-11-22 and are 410 to 670 commits behind main.
- No branch was tested or built against current main. Branches with no PR have no recent CI: MASK-KEEP,
  AVRO-ORC.1 and DATE-ENTITY.1 have no CI run at all; INTL-IDS.2, INTL-IDS.3 and EDGE-CASES.1 only runs
  from 2026-11-06 and 2026-11-07.
- CI on the anonymity and copula PRs ran against old bases. It says nothing about a merge with current
  main.
- Whether any folded plan-review finding is still open. No plan in the anonymity or copula stacks
  records a final pass.
- Whether new reason codes and strategy names fit the frozen-surface rules without a registry bump.
- Whether INTL-IDS.3 keeps data output byte-identical (the plan says so; not checked).
- The cause of the #684 aarch64 wheel failure.
- #333 against main line by line (it was closed on 2026-11-22 as superseded), and the review state of
  each of the 17 DuckDB plans.
- From the V2-to-V1 evaluation, not checked here: whether a native nested column with no rule already
  fails closed (NESTED-FREEZE (b)), and whether main refuses two tables written to one target
  (TARGET-DUP-REFUSE).
- Slice counts for unbuilt items (AVRO-ORC.2, ANON.7 to ANON.9, COPULA.5, COPULA.6, WAREHOUSE, DB-NEXT, SNOWFLAKE, BEHAVIOR-VERSION and the
  standby items) are
  estimates or not given.
