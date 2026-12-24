# 1.x program: no guessing, no pandas, no legacy paths

Status: plan

Part of the roadmap: [ROADMAP.md](../ROADMAP.md). The rows below are 1.x rows. They are ranked first in
1.x planning after V1 ([releases-1x.md](releases-1x.md)). Path shorthand (`E:`, `C:`) is defined in the
roadmap.

## Goal

As Decoy moves into 1.x, remove the legacy and prototype paths and remove pandas (decided 2026-12-22).
Make every path as fast as it can be. Odd values must not be able to slow or break a run.

The rule (decided 2026-12-22): the program never guesses a type or the meaning of a value at run
time. The user declares it. When a declaration is missing, the engine refuses with a clear "declare
this" message that names the column.

Allowed:
- A setup suggestion that the user reviews before it is used (`scan`, `init`). `init` writes the
  suggestion with `?`.
- A configured detector verdict on a finding. It cannot set a type, a layout or a routing fact.
- Reading a compression codec from the declared file name.
- NER and detector models inside the `text_mask` strategy. The user declares the strategy.

Python API (decided 2026-12-22): DataFrame input stays as an optional install, `decoy[pandas]`. One
small converter at the API edge turns a DataFrame into Arrow using the declared column types only. It
never infers a type. An undeclared column is refused. pandas never runs inside the engine, and the base
install has no pandas.

## Census (origin/main, 2026-12-22)

Pandas imports:
- Engine: 175 of 1,158 source files import pandas. They hold about 52,000 lines.
- CLI: 8 source files import pandas, including the eager import in `C:api.py`.
- Tests stay out of scope. pandas can stay a test-only dependency as a cross-check.

Where the engine imports are:

| Package | Files | Role of pandas |
|---|---|---|
| `execution/_strategies` | 29 | one pandas handler per strategy (the full-frame route) |
| `execution` sequential, chunked oracle, adapter core, native edges, post_scan | 29 | the in-memory frame, the sequential route, the chunked reference copy |
| `generation`, `generators` | 28 | generation frames and draws |
| `profiling`, `profile` | 33 | scan profile, sampling, CSV and cloud readers |
| `internal`, `contracts`, `transforms` | 30 | frame helpers, value kinds, date and numeric conversion |
| `verification`, `quality`, `anonymize`, `detection` | 19 | post-mask checks, fidelity report, k-anonymity |
| `io`, `fileaccess`, `validators`, `safe_output`, `plan` | 7 | readers, date checks, file metadata |

Run-time inference: 25 mechanisms. Each use gets one policy:
- Replace: the date validator that picks a parser from the first cell, output types taken from the
  cells, key domains from `infer_dtype`, the null-chunk schema, `decoy fit` CSV typing, report-verb CSV
  typing, and the quality metrics that coerce columns.
- Keep for reviewed setup suggestions only: date-shape sniffing, scan classification and the sentinel
  date fallback.
- Keep as is: configured detector scoring, the closed ISO date grammar of `windowed_date`, codec
  detection from the file name, and NER at run time.
- Already declared, move to Arrow only: `bucketize` and `top_code` numeric parsing.

Legacy: 18 items, each with its own caller and compatibility gate. They are the planner routing switch,
the mixed-route switch, six `RunTuning` switches, the legacy chunked lane, `pandas_fallback`, the
sequential route, the chunked pandas oracle, the whole-table generator, the companion-missing pandas
fallback, the pandas adapter and its public exports, the legacy integer view, the shadow coordinator,
the out-of-core autodetect decline, the pandas-only date formats, the degenerate type pin, the
out-of-core decline list and the `auto_chunk` keywords. A remaining supported caller keeps the
implementation or a compatible shim until it moves.

About 80 engine files had no row before this program. The new rows cover them.

## Row sequence

Sizes: S is 1 to 2 slices, M is 2 to 4, L is 5 or more. Release and deletion gates take precedence over
the order. Rows marked after V1 touch active V1 work and wait for V1 integration and QA.

| Order | Row | Scope | After | Status |
|---|---|---|---|---|
| 0 | NO-INFER-SENTRY | Two shrink-only sentries in both repos. They fail on a new pandas import or a new inference call. | none | done (engine #1152, CLI #708) |
| 0 | NO-INFER-DATES | Bind parent start, parent end and child date columns separately from their Arrow types. Refuse numeric fields without a declared unit. Check text `bucket_perturb` layouts at compile. | none | done (engine #1150, merged 2026-12-23) |
| 1 | OOC-QUARANTINE, then OOC-DATE-BUCKET and OOC-FROM-PARENT | Linked jobs run out of core with the same results and within budget. Includes the typed-date executor fix. | V1 | planned |
| 2 | FK-CHUNKED-HASH-CHILD, FK-CHUNKED-NATIVE | Non-key columns of FK tables run native on the chunked lane. | V1, PER-COLUMN-ROUTING S1 | planned |
| 3 | FF-NATIVE-SEAM with PER-COLUMN-ROUTING-S2 | The full-frame route calls the Rust kernels. | V1 | planned |
| 4 | IO-ARROW-CSV | One bounded Arrow CSV reader with the declared dialect, compression and projection. Run reads move to it after parity. Plan: `E:docs/plans/2026-12-24-io-arrow-csv.md` (slices S0 to S7; S0 and S1 are built and held until 1.0.0). | V1 | planned |
| 4b | DETOKENIZE-ARROW | Reverse tokenize on Arrow across CSV, Parquet and fixed width. Atomic private publication. A token miss leaves the target unchanged. | row 4 | planned |
| 5 | OUTPUT-SCHEMA | One declared output type per handler that compile, generation and every executor use. Replaces output type inference. Plan: `E:docs/plans/2026-12-24-output-schema.md` (a census of published types first; the declaration is planned on its evidence). | EXACT-PRODUCED-INTS, NO-OWN-VALUE S2, GEO-KEEP G2 | planned |
| 6 | SEQ-RETIRE | Retire the sequential route in steps, with parity and budget checks on the same fixtures. The explicit spelling stays through 1.x with a warning. | row 1 and the OOC chain | planned |
| 7 | RUST-DATE-TEXT | Date parse and format in Rust for declared layouts. | row 3 | planned |
| 8 | ARROW-MOVE, WHOLE-COLUMN-KERNELS, TOKENIZE-BATCH, NESTED-JSON-NATIVE, MIXED-ARROW-ECHO | The remaining named pandas exceptions in masking. | row 5 for MIXED-ARROW-ECHO | planned |
| 9 | EXPR-ENGINE rest, GEN-EXPR-ENGINE | `formula`, `derived`, `derived_aggregate`, `grouped_series` and `windowed_date` on DuckDB ([expr-engine.md](expr-engine.md)). | ARROW-MOVE, ORACLE-SPEC | planned |
| 10 | KEYED-ID-NATIVE and the GEN program | Generation on Arrow and Rust. | NO-OWN-VALUE S3a, GEO-KEEP G2 | planned |
| 11 | GEN-LEGACY-RETIRE | Delete the whole-table generator. | rows 9 and 10 | planned |
| 12 | NO-INFER-FIT | `decoy fit` reads declared types. Every undeclared column is refused with a count and the flags to add; the column name follows in S4-N. | none | planned |
| 13 | NO-INFER-REPORTS | Report verbs and quality metrics use declared types. | row 4 | planned |
| 14 | PROFILE-NATIVE | In-run routing and pre-scan use declarations or physical types. CSV stays text until declared. Reviewed setup suggestions and detector verdicts stay. | row 4 | planned |
| 15 | POSTCHECK-ARROW | Post-mask validation, fidelity report, DP and attack checks and k-anonymity on Arrow or DuckDB. | row 5 | planned |
| 15b | API-PANDAS-EDGE | Additive Arrow input and return path. Resolve each DataFrame schema once, from physical dtypes and declarations, before admission and staging. | additive engine exports | planned |
| 16 | FF-ARROW | Full-frame inputs, outputs, work order and row-error plumbing on Arrow. Removes the pandas adapter after its callers move. | rows 3, 5, 7 to 9 | planned |
| 17 | COMPANION-REQUIRED | Compatible companion wheels on every supported target, including Windows. Then the pandas fallback can go. | Windows packaging | planned |
| 18 | KILL-SWITCH-RETIRE | One route decider and no rollout switches. | PRE-FREEZE E2c, ROUTING-END-STATE, row 6 | planned |
| 19 | PANDAS-DEP-DROP | Remove pandas from the base runtime after the installed-bundle gates pass. | all rows above | planned |

Release order. First publish an additive engine version with the Arrow APIs and the working legacy
exports. Then ship a compatible CLI with a minimum engine pin. Remove old exports and switches only after
installed callers use their replacements. Remove the last fallback only after row 17.

## End-state checks

1. A pandas import sentry in both repos. It scans every file under `src/` and flags every form of pandas
   import. The baseline JSON is the only allowlist and it can only shrink. At row 19 the baselines are
   empty except for the optional DataFrame edge.
2. A run-time inference sentry in both repos. It bans `pd.to_numeric`, format-less `pd.to_datetime`,
   `infer_dtype`, `infer_objects`, `convert_dtypes`, `csv.Sniffer`, the `mixed` and `ISO8601` formats,
   untyped `read_csv` and untyped Arrow conversions in the run-time packages. Setup suggestion entry
   points are the only callers allowed to sniff.
3. A schema check before delivery. Each published table matches its compiled schema, including empty,
   all-failed, generated and gated columns. Value and row parity checks stay.
4. An installed-bundle gate for row 19. Lock both shipped profiles for each target. Install each in a clean
   environment and confirm pandas is absent. Run the CLI, the Arrow API, pinned generation, lazy-source
   routing, CSV, Parquet and fixed-width I/O, and detokenize. Repeat the DataFrame API cases with the
   optional extra. Certify the DP stack for the base and extra closures. Old pinned generations replay in
   their matching runtime and get a versioned refusal in the new one.

## Open points

- EXACT-READ has no row on the roadmap. Confirm its file set before row 4 starts.
- OOC-WHOLE-COLUMN has no row yet and SEQ-RETIRE needs it.
- NO-INFER-FIT takes the place of the missing TYPES-DECLARED row. Add it to
  [groups/generate.md](groups/generate.md).
