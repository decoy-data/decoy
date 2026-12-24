# Recently shipped

Reverse-chronological log of shipped work, moved off the roadmap so the roadmap
carries only current + next-up work. This is orientation context, not the
exhaustive record: the full dated history lives in the platform repo's `docs/archive/backlog-2026/sprint-ledger.md`, and each
program's own plan doc under the implementing repo's `docs/plans/` holds the
per-task gate detail.

Standing rule (dev-loop DOCUMENT phase): when a slice lands, move it here, update
the roadmap's current + next-up, and reconcile any trailing plan STATUS lines.

Status: record

## 2026-12-24

- Row NO-OWN-VALUE closed (2026-12-24). A masked value is never the source value itself, even when the domain is small. A composite member redraws once with a suffixed key when the first pick equals the source value, and the per-row member draw is registered in the native draw-site catalog. This changes masked output once for those strategies. Slices: engine #1074, #1075, #1081, #1088, #1107, #1140, #1154 and #1161. S3b (a person `sex` member and a pair check) is in 1.x as row NO-OWN-VALUE-S3b.
- Row PRE-FREEZE closed (2026-12-24). The breaking changes planned before the 1.0 freeze have all landed: the Python 3.12 floor, final reason-code names, rollout switches off the frozen `run_pipeline` signature, reserved `when:` names, one CSV line ending, and the CLI flag, exit-code and `--json` cleanups. Slices: engine #1058, #1078, #1079, #1080, #1084, #1085, #1097, #1120, #1149, #1151, #1153 and #1160, CLI #638, #642, #645, #648, #649, #650, #652, #654, #655, #683, #692 and #698.
- Engine #1160 (2026-12-24): The six rollout switch keywords are removed from `run_pipeline`. Set them through `tuning=RunTuning(...)` (PRE-FREEZE E2c-2).

## 2026-12-22

- Row ROUTE-OUTPUT-AGREE closed (2026-12-22). `--explain-plan` shows the initial route, and the run card route and the `native` block report what actually ran. Slices: E1 one route plan (engine #1095), E2 the result reports the route and backend that ran (engine #1102), E3 plan-only `explain_pipeline` (engine #1114), engine releases 0.28.18 and 0.28.19 (engine #1120, #1138), C1 the CLI reads the engine route view (CLI #696) and C2 `decoy run --explain-plan` prints the initial plan and stops (CLI #706).
- Row EXACT-PRODUCED-INTS closed (2026-12-22). Integers that a masking or generation step produces stay exact, also beside nulls. Slices: E1 `derived` (engine #1123), E4 `redact` and `joint_mask` (engine #1126), E5 faker pool picks (engine #1133), E6 `code_set` failed rows (engine #1134), E6b failed cells drained out of the frame (engine #1139), E7 `formula` results (engine #1141) and E8 nullable integer source columns (engine #1144). E2 (engine #1127) and E3 (engine #1131) closed NESTED-SOURCE-EXACT.
- CLI #701 (2026-12-22): `decoy run` prints one stderr notice with the lower bound, budget and host limit when memory fit is not proven (MEMLIMIT-REFUSE M5).
- Row MEMLIMIT-REFUSE closed (2026-12-22). A linked sequential job whose up-front floor is over the host or cgroup limit is refused before the read (engine #1115). For an uncounted CSV, the engine checks after the read and refuses before masking only if the proven floor is over the limit. When the fit is not proven (the 10M CSV case), the run continues and the CLI prints the notice unless `--quiet` is set. The refusal carries its three byte counts (engine #1116). Pricing an uncounted CSV before the read stays open as CSV-READ-ONCE-ESTIMATE (1.x).

## 2026-12-21 (merge catch-up)

Merges from 2026-12-18 to 2026-12-21 that had no entry yet, and six row closes. PR numbers overlap between repos, so each entry names its repo.

- Engine #1137 (2026-12-21): Nested columns join value-keyed masking (MASK-VALUE-KEYED S6, the last slice).
- Engine #1135 (2026-12-21): `formula` draws are keyed on the source value (MASK-VALUE-KEYED S5).
- Engine #1133 (2026-12-21): Faker pool integer picks stay exact (EXACT-PRODUCED-INTS E5).
- Engine #1134 (2026-12-21): `code_set` keeps failed-row integers exact (EXACT-PRODUCED-INTS E6).
- Engine #1130 (2026-12-21): Engine refusals carry only the registry summary (F31 V1 fix). It is in no release yet.
- CLI #694 (2026-12-21): Gate and loader refusals show only registered summaries (F31 V1 fix).
- Engine #1131 (2026-12-20): Nested integer types that were proven stay the same through a read (NESTED-SOURCE-EXACT E3).
- Engine #1132 (2026-12-20): `code_set` is keyed on the source value (MASK-VALUE-KEYED S4).
- Engine #1126 (2026-12-20): `redact` and `joint_mask` keep integers exact beside nulls (EXACT-PRODUCED-INTS E4).
- Engine #1129 (2026-12-20): Composite groups are value-keyed, and integer keys stay exact (MASK-VALUE-KEYED S3).
- Engine #1127 (2026-12-20): Integers in nested source columns stay exact (NESTED-SOURCE-EXACT E2).
- Engine #1128 (2026-12-20): A sentry approval is armed again when its decision text changes.
- Engine #1122 (2026-12-20): Gated text categoricals give one output type.
- Engine #1125 (2026-12-20): Test: the `c_hr_selfref` testflight golden that was recorded on Linux is restored.
- CLI #693 (2026-12-20): A URL glued to a bare share has its userinfo hidden (F31).
- Engine #1124 (2026-12-19): Companion CI fails a hung test by name.
- Engine #1123 (2026-12-19): `derived` integers stay exact (EXACT-PRODUCED-INTS E1).
- Engine #1121 (2026-12-19): Test: the native tests expect the witnessed backend after engine #1102. This fixed the red nightly companion run (3 CI-E2).
- Engine #1120 (2026-12-19): Engine release 0.28.18 (PRE-FREEZE).
- Engine #1119 (2026-12-19): Gated writes keep one safe column type.
- CLI #692 (2026-12-19): Python 3.10 and 3.11 compatibility code is removed (PRE-FREEZE C-PY-b).
- CLI #691 (2026-12-19): Test: the run boundary budget for ROUTE-OUTPUT-AGREE (REL-C1).
- CLI #690 (2026-12-19): Every CLI error sink takes typed text only (F31).
- CLI #688 (2026-12-18): Language, subset and compile refusals are typed (F31).
- CLI #689 (2026-12-18): Typed crash text; rejected names are no longer echoed (F31).
- CLI #687 (2026-12-18): `notify status` redacts the whole recipient list (F31).
- CLI #685 (2026-12-18): The last copies of exception text in CLI errors are typed (F31 AC3b).
- CLI #683 (2026-12-18): The CLI Python floor is 3.12 (PRE-FREEZE C-PY-a).
- CLI #684 (2026-12-18): Error locations hide namespace keys (KEY-ONE NS-LOC).
- CLI #682 (2026-12-18): Evidence manifest refusals print typed text (F31 AC3b).
- CLI #681 (2026-12-18): The run card and `decoy explain` name each column's draw (KEY-ONE C4).
- CLI #680 (2026-12-18): Pipeline, project and fit refusals print typed text (F31 AC3b).
- CLI #679 (2026-12-18): Roadmap: row status sync, and two exact-integer rows added.
- Engine #1045 (2026-12-18): `measure_checkpoint` measures one file (row 85, F23 resume, engine half).
- Engine #1118 (2026-12-18): Docs: secret, nested and namespace guidance for value-keyed masking (KEY-ONE E4b).
- Engine #1111 (2026-12-18): The value-keyed categorical follows one output-type rule (MASK-VALUE-KEYED S2).
- Engine #1117 (2026-12-18): Reference docs for value-keyed masking (KEY-ONE E4).
- Engine #1116 (2026-12-18): A memory refusal carries its counts (MEMLIMIT-REFUSE M5e).
- Engine #1115 (2026-12-18): A linked sequential job is refused before the whole read when it cannot fit (MEMLIMIT-REFUSE M4).
- Engine #1114 (2026-12-18): `explain_pipeline` is plan-only and never runs the probe (ROUTE-OUTPUT-AGREE E3).
- Engine #1102 (2026-12-18): The result reports the route and backend that actually ran (ROUTE-OUTPUT-AGREE E2).
- Rows KEY-ONE, VAULT-EXIT-ABORT, NESTED-SOURCE-EXACT, POST-VALIDATE-JSON and QA-BETA are closed (2026-12-21). KEY-ONE includes MASK-VALUE-KEYED S1 to S6, which ended with engine #1137. S2 to S6 reach CLI users with the repin to engine 0.28.19.
- Row 88 F44 CLI half is closed for 1.0 (2026-12-21). The upgrade preflight and `decoy upgrade --bundle` moved to Later row 78 (decided 2026-12-12).
- The 1.0 part of EXPR-ENGINE is logged as closed (engine #932 and #948, closed 2026-12-08). The rest stays in 1.x.
- NO-OWN-VALUE S3b (a person `sex` member and a pair check) moved to 1.x as a Later row (decided 2026-12-21). NO-OWN-VALUE and GEO-KEEP are now 1.0 rows in the masking group.

## 2026-12-17 (merge catch-up)

Merges that had no entry yet.

- Engine #1113 (2026-12-17): `auto` sequential foreign-key jobs are priced with a one-way floor against the host or cgroup limit (MEMLIMIT-REFUSE M3).
- CLI #678 (2026-12-17): The mask key is admitted before any source read, and template seeds are dropped (KEY-ONE C3).
- Engine #1058 (2026-12-17): The engine Python floor is 3.12 (PRE-FREEZE PF-2).
- Engine #1110 (2026-12-17): The source-read sentry parses each file once (NIGHTLY-SENTRY).
- Engine #1109 (2026-12-17): Test: the signed-evidence manifest records the #1087 digest.

## 2026-12-16 (merge catch-up)

Merges that had no entry yet, and three row closes.

- CLI #671 (2026-12-16): Roadmap: adds PATTERN-GEN and INIT-DDL as 1.x rows.
- CLI #667 (2026-12-16): Roadmap: adds the REPO-CLEANUP branch holds table.
- Engine #1097 (2026-12-16): Repeated Parquet names are refused alike on PyArrow 24 and 26 (PRE-FREEZE PF-1b).
- Engine #1107 (2026-12-16): One-to-one placement refuses excluded value ids (NO-OWN-VALUE).
- Engine #1108 (2026-12-16): Test: the keyed faker ignores the job seed.
- CLI #670 (2026-12-16): Typed error text for `tokenize`, `unmask` and `report vault`; no cell value, exception text or refused path reaches the output (F31 AC1h S3).
- CLI #672 (2026-12-16): The `vault`, `report` and `fit` commands keep a withheld file name or path out of their error text (F31 AC1h S4).
- CLI #282 (2026-12-16): The installer can verify release signatures with `ssh-keygen` when OpenSSL 3 is absent (MAC-V1a). A stock Mac also needs the published `.sshsig` files.
- CLI #673 (2026-12-16): Test only. One test no longer patches every file read, which left about 20 later tests in the same worker failing.
- Engine #1105 (2026-12-16): A linked job refused on its byte estimate now names the estimate, the estimate with the 30% margin, the budget and the host memory limit; when the host limit is unknown, the old message stays (MEMLIMIT-REFUSE M2).
- Engine #1095 (2026-12-16): One route plan, built before dispatch, feeds the explain block, the `route` progress event and a new `route_plan` quality metric (ROUTE-OUTPUT-AGREE E1).
- Row 24zo (CI-SELECT-GAP) is closed (2026-12-16): `engine-gate/verdict` is a required status check on engine main.
- Rows INIT-FK-KEYS and CSV-READ-ONCE are closed in 1.0 (2026-12-16). Their E1b and estimate parts moved to 1.x.
- CLI #663 (2026-12-16): Roadmap: row 94 names the post-publish docs check as its last step.
- Engine #1104 (2026-12-16): A linked job with no subset that falls back to the in-memory path reads each CSV once, not twice (CSV-READ-ONCE).
- Engine #1096 (2026-12-16): Engine release 0.28.17.
- CLI #660 (2026-12-16): Error text at CLI error sinks must be marked, and new unmarked text fails the sentry (F31 AC1h S0).
- CLI #662 (2026-12-16): Fixed fallback text in the CLI has its own checked type, `FallbackText` (F31 AC1h S1).
- CLI #661 (2026-12-16): Language refusals carry checked text from the point where the text is made (F31 AC1h S2).
- CLI #664 (2026-12-16): `decoy init` prints one counts-only line when it sets shared key groups to hash, so users know to check them (INIT-FK-KEYS C1a).
- Engine #1106 (2026-12-16): Each starter column gets a short note, and the header has a legend that explains each note kind once (INIT-REVIEW-QUIET E1).
- CLI #665 (2026-12-16): Roadmap: adds INIT-REVIEW-QUIET to 1.0.
- Engine #1103 (2026-12-16): One-to-one placement for value-keyed faker pools is added; nothing calls it yet (MASK-VALUE-KEYED S2b).
- Engine #1088 (2026-12-16): The positional faker draw moves into its own module (NO-OWN-VALUE R1a).
- CLI #657 (2026-12-15): The offline install bundle carries every optional extra, and every wheel passes a licence check before the bundle is built.
- CLI #656 (2026-12-15): Roadmap: ticks the 12-14 and 12-15 merges and logs shipped work.
- Engine #1094 (2026-12-15): macOS peak memory is read in bytes, and `openat2` test cases skip off Linux.
- Engine #1098 (2026-12-15): Deterministic faker name and email values are drawn from pools keyed on the mask key (MASK-VALUE-KEYED S1b).
- Engine #1093 (2026-12-15): The linked-job capacity refusals come from one factory, with the same codes (MEMLIMIT-REFUSE M1).
- Engine #1085 (2026-12-15): uint64 dictionary columns keep converting on both Arrow pins (PRE-FREEZE PF-1).
- CLI #658 (2026-12-15): QA-BETA: the matrix runner runs each cell in a sandbox with one layout inventory (S4).
- Engine #1100 (2026-12-15): In-memory Parquet reads use Arrow-owned buffers, which fixes a crash at interpreter exit (VAULT-EXIT-ABORT E2).
- CLI #647 (2026-12-14): The installer puts the `decoy` launcher on `PATH` through its own env files, without rewriting shell startup files.
- Engine #1086 (2026-12-14): The default `faker` rule is value-keyed, so one source value always masks to one output value (KEY-ONE E3).
- Engine #1089 (2026-12-14): Plan: memory-limit refusal and reading a CSV once.
- Engine #1084 (2026-12-14): `RunTuning` holds the six `run_pipeline` rollout switches in one options object (PRE-FREEZE E2a).
- CLI #642 (2026-12-14): The exit constant `EXIT_USAGE` is renamed `EXIT_INPUT`; the exit code stays 1 (PRE-FREEZE X-A0).
- Engine #1083 (2026-12-14): Test: the companion route-corpus golden is refreshed and hash equality is pinned.
- Engine #1090 (2026-12-14): Plan: route output agrees with what ran (ROUTE-OUTPUT-AGREE).
- CLI #641 (2026-12-14): Repin to decoy-engine 0.28.16.
- CLI #643 (2026-12-13): Language errors (`fmt`, `convert`, `check`) carry only checked text, so a config value cannot reach their messages (F31).
- Engine #1078 (2026-12-13): Two legacy reason codes get final names, `route.dispatcher_off` and a new `safe_output` code, and the old names stay as tombstones (PRE-FREEZE E1).
- Engine #985 (2026-12-10): Native runs use all usable CPUs by default, with at least 16,384 non-null rows per batch range (NATIVE-THREADS-DEFAULT S1b).
- Engine #1027 (2026-12-09): Positional faker draws come from a keyed row-number PRF, so a native run gives the same output at any thread count and chunk size (NATIVE-THREADS-DEFAULT S2c and S2d).
- CLI #559 (2026-12-08): Repin to decoy-engine 0.28.13.
- CLI #566 (2026-12-08): Record: how far `decoy run` streams and what it costs, measured from 1M to 16M rows (RUN-STREAM M1b).
- CLI #561 (2026-12-08): `decoy run --chunked` runs the same pipeline call as a plain run in strict stream mode, and the engine refuses before reading a row if it cannot stream the job (RUN-STREAM S2a).
- CLI #562 (2026-12-08): `decoy explain chunked` and the `--chunked` help describe the strict stream, and a new check guards the one-pipeline rule (RUN-STREAM S2b).
- Engine #1024 (2026-12-08): Engine release 0.28.13.
- Engine #1025 (2026-12-08): A safe failure renderer, `render_failure`, builds failure text from the registry and never quotes the exception (F31 AE1b3).
- CLI #565 (2026-12-08): Test: the chunked leak test matches leaked cells as whole tokens, which fixes a red main.
- Engine #1007 (2026-12-07): The last test-only re-exports leave the native dispatch module (24zk PROP-SHIMS), which closes that row.
- CLI #551 (2026-12-07): Roadmap: closes 24zk PROP-SHIMS and DATE-SHIFT-TYPED.
- CLI #553 (2026-12-07): Roadmap: closes BUCKET-TOPCODE-NATIVE.
- CLI #552 (2026-12-07): Roadmap: closes GEN-PER-COLUMN and RATCHET-GROWTH.
- Engine #996 (2026-12-06): Test: two tests expect mixed routing for a table with one Python-only column, which turns the native-companion job green.

## 2026-12-15

- Engine #1091 (`ff0f5ca6`, 2026-12-15): MASK-VALUE-KEYED S1: unseeded generation is deterministic; random output is opt-in.
- CLI #655 (`d057c7a1`, 2026-12-15): PRE-FREEZE X-B2: seven more flag-only checks move onto the `FLAG_RULES` table and exit 2 before any read.
- Engine #1092 (`1a7612d6`, 2026-12-15): The merge gate runs on Linux runners only (decided 2026-12-14). Maintenance, no row.

## 2026-12-14

- CLI #648 (`fdb749f0`, 2026-12-14): `decoy validate --json` and `validate config --json` write one document on every path (PRE-FREEZE VJ).
- CLI #649 (`2e83d7ee`, 2026-12-14): `--post-validate` is renamed `--check-output` with no alias (PRE-FREEZE F1).
- CLI #650 (`b61673ee`, 2026-12-14): Usage errors never echo typed values, and `--json` writes one document (PRE-FREEZE X-A3 S1a).
- CLI #651 (`d2f70f52`, 2026-12-14): Fresh-install smoke runbook, readiness rows and gates (row 93, GC-0b).
- CLI #652 (`731ca75e`, 2026-12-14): Every crash exits 3 with one document (PRE-FREEZE X-A2).

## 2026-12-12 (merge catch-up)

Merges that had no entry yet. No row closed in this pass.

- Engine #1068 (`4a53a09d`, 2026-12-12): Test: below-gate chunked tests state their undeclared-column policy.
- Engine #1065 (`45fbc833`, 2026-12-12): Leak scans read the source from before any quarantine.
- Engine #1066 (`2d999f41`, 2026-12-12): Test: native B tests share one undeclared-column opt-in.
- Engine #1063 (`c42f375a`, 2026-12-12): Split declines when a token vault writer is present.
- Engine #1064 (`ea95fe52`, 2026-12-12): Test: seed-plan callers state their undeclared-column policy.
- Engine #1059 (`285ef1f2`, 2026-12-12): Post-validation compares each masked cell with its own source cell.
- CLI #628 (`4c8b3515`, 2026-12-12): The offline bundle carries its SBOM and legal files.
- Engine #1062 (`d2b138ce`, 2026-12-12): Test: `when` write tests state the undeclared-column policy.
- CLI #626 (`1cdfb2ef`, 2026-12-12): QA-BETA: results sheets, the findings store and triage actions.
- CLI #627 (`e0be6407`, 2026-12-12): Test: random ids are cut before the file-mode check.
- CLI #622 (`169fd3d3`, 2026-12-12): Typed, value-free refusals for scan, init, upgrade and setup (F31).
- Engine #1061 (`e6cfb35b`, 2026-12-12): At GA, a surviving derive target counts as a declared output; the sequential route keeps a declared index level and drops an undeclared stored pandas index.
- CLI #625 (`9c3a2b1b`, 2026-12-12): Typed refusals for config, secret, fit and resource errors (F31).
- CLI #620 (`b09dedec`, 2026-12-12): Typed, value-free refusals for vault, tokenize, report and fit (F31).
- CLI #624 (`2f002187`, 2026-12-12): Install guide: every step runs as written against a signed fixture release (the public download works after publication).
- CLI #623 (`bd7b8340`, 2026-12-12): Record: the standard run record for the site.
- CLI #621 (`54900147`, 2026-12-12): QA-BETA: Dell proxy and sandbox probes for the tester session.
- CLI #619 (`320e5bfd`, 2026-12-12): Typed, value-free text for library, models, show and demo refusals (F31).
- Engine #1060 (`03004604`, 2026-12-12): Test: real corpus artifacts captured and the fixture policy pinned.

## 2026-12-11 (merge catch-up)

Merges that had no entry yet. No row closed in this pass.

- CLI #618 (`958a73f3`, 2026-12-11): Test: the CLI ratchet follows moved keys.
- CLI #613 (`f78014ff`, 2026-12-11): Typed refusals for layout, target, scan-set and DuckDB-source errors (F31).
- CLI #617 (`0e0d3006`, 2026-12-11): QA-BETA: pass setup and the checklist group mapping.
- CLI #615 (`473a9f50`, 2026-12-11): Pins decoy-engine 0.28.15.
- CLI #611 (`3fa5fe53`, 2026-12-11): Release: signs as `decoy-release@trydecoy.com`, and the install docs follow.
- CLI #610 (`7ae5dd12`, 2026-12-11): `decoy run --json --post-validate` writes typed report cells.
- CLI #616 (`e5d2d73b`, 2026-12-11): Roadmap: places backlog items into 1.x releases.
- CLI #612 (`5731aae4`, 2026-12-11): Release: signs the staged bundles into one release set.
- CLI #609 (`64c2b436`, 2026-12-11): Roadmap: adds rows for the run audit and routing gaps.
- CLI #608 (`7f8afabe`, 2026-12-11): Roadmap: splits the corrective backlog into one file per area.
- Engine #1055 (`cff935f5`, 2026-12-11): Test: the sentry move helper is typed and its except is narrowed.
- Engine #1034 (`ce18dbc1`, 2026-12-11): Release 0.28.15.
- CLI #606 (`680a9e61`, 2026-12-11): Roadmap: adds the feature and corrective backlogs.
- CLI #607 (`fb2dddfe`, 2026-12-11): Release check: a release set against caller-held expectations.
- CLI #605 (`681dae04`, 2026-12-11): Release check: version chain and signing key.
- Engine #1056 (`5f125f01`, 2026-12-11): Test: pins the position-mode digests before the KEY-ONE flip.
- CLI #604 (`dfa04272`, 2026-12-11): Roadmap: closes UPGRADE-KEY and records that the 1.0 part of EXPR-ENGINE closed on 2026-12-08; the rest stays for 1.x.
- CLI #603 (`3a38531c`, 2026-12-11): Test: the pre-scan year canary matches only a whole number.
- CLI #602 (`192e0bc1`, 2026-12-11): Compile, gate and preflight findings print typed, value-free text (F31 AC1c, AC1d).
- CLI #357 (`c4dde721`, 2026-12-11): QA-BETA S2: tester briefs and the launcher.
- CLI #601 (`5348505c`, 2026-12-11): The cockpit reads engine registries through public accessors.
- Engine #1052 (`760a2b65`, 2026-12-11): Vault segments are read without reader threads.

## 2026-12-10 (merge catch-up)

Merges that had no entry yet. No row closed in this pass.

- Engine #1047 (`b862d3de`, 2026-12-10): Run evidence carries the compiled pipeline fingerprint.
- CLI #600 (`0b2e9659`, 2026-12-10): Plan: release hygiene.
- Engine #1048 (`5309f84d`, 2026-12-10): Test: `global_settings.behavior_version` is refused.
- CLI #599 (`5a52229e`, 2026-12-10): Test: F31 canary cells for the remaining commands.
- CLI #598 (`4635d7f1`, 2026-12-10): Roadmap: adds rows for in-progress work that had none.
- Engine #1046 (`0ea6a1cd`, 2026-12-10): Nested `keep_bin` is found through the strategy-site walker.
- CLI #596 (`2832a7ea`, 2026-12-10): Roadmap: closes row 41 with the chunked progress witness.
- CLI #595 (`bf0c296a`, 2026-12-10): `decoy scan --save` saves scan records to the library.
- CLI #594 (`cb4f17d4`, 2026-12-10): `durable_copy` and a public folder lock for resume.
- Engine #1043 (`adf0c1c5`, 2026-12-10): Several rules can run on one nested column.
- CLI #592 (`728bc3fd`, 2026-12-10): Plan: the 1.2a secret stores and run parameters.
- CLI #591 (`125ee58b`, 2026-12-10): Plans: the four 1.1 plans with the owner answers.
- Engine #1041 (`9e43a411`, 2026-12-10): Ports card BIN keeping to FPE.
- Engine #1037 (`cc64002e`, 2026-12-10): The job seed is optional and defaults to 0.
- CLI #590 (`b329cafd`, 2026-12-10): Roadmap: adds the generation speed program rows.
- Engine #1038 (`913bc735`, 2026-12-10): Ports the generalization hierarchies to the anonymize module.
- CLI #589 (`58165330`, 2026-12-10): Test: F31 canary leak harness for the data commands.
- Engine #1036 (`6e5ff0e8`, 2026-12-10): Plan: generate speed catalog and build order.
- Engine #1035 (`611da73d`, 2026-12-10): Plan: routing 1.x native speed.
- CLI #587 (`4a9b789c`, 2026-12-10): Run-path refusals print typed text (F31 AC1b, AC1e).

## 2026-12-09 (merge catch-up)

Merges that had no entry yet. No row closed in this pass.

- CLI #588 (`fb039ea3`, 2026-12-09): Roadmap: states the limits of Rust date parsing.
- CLI #586 (`c9ac5021`, 2026-12-09): Sentry: the BD-C1 allow lists are pinned inside their guards.
- CLI #585 (`7cbcfc82`, 2026-12-09): Roadmap: cuts 1.x into four sections.
- CLI #584 (`a204725f`, 2026-12-09): Record: enterprise readiness reconciliation.
- CLI #583 (`c893f958`, 2026-12-09): Roadmap: places the TNR rows across 1.x.
- CLI #582 (`769b0d77`, 2026-12-09): Roadmap: closes the finished 1.0 rows.
- CLI #580 (`5d5679d4`, 2026-12-09): CLI error text goes through one safe-text check.
- Engine #1033 (`696a0b5c`, 2026-12-09): Starter review keeps join claims true.
- CLI #579 (`e9879c8f`, 2026-12-09): Sentry ratchet on CLI copies of exception text.
- CLI #577 (`bc907cb2`, 2026-12-09): Plan for pipeline parameters in 1.x.
- CLI #576 (`ba0c6feb`, 2026-12-09): The CLI pins the offline backup release key (UPGRADE-KEY).
- CLI #575 (`5df8ed8f`, 2026-12-09): One validated entry point for compile and config load.
- Engine #1032 (`34c43b94`, 2026-12-09): Release 0.28.14.
- Engine #1031 (`e38382bb`, 2026-12-09): One resolver for value-keyed mask draws.
- CLI #572 (`96d0d23d`, 2026-12-09): `decoy mask` example reads `DECOY_MASK_SECRET`.
- CLI #573 (`b71f20bf`, 2026-12-09): Roadmap: closes the merged 1.0 rows.
- Engine #1028 (`994dec8e`, 2026-12-09): Literal error messages are wrapped as safe text (F31 AE1c2).
- CLI #569 (`2cb242bc`, 2026-12-09): Adds the CLI feature-gap rows to the roadmap.

## 2026-12-08 (merge catch-up)

Merges that had no entry yet. No row closed in this pass.

- CLI #568 (`3a98188e`, 2026-12-08): Adds the KEY-ONE and multi-client refresh rows to the roadmap.

## 2026-12-10 (row closes): 24zc CERT-PIN-CVES, NATIVE-THREADS-DEFAULT, ORACLE-SINK-LEAK, 63a RUN-STREAM, 41 L5a-cli

Rows closed in this pass: 24zc CERT-PIN-CVES, NATIVE-THREADS-DEFAULT, ORACLE-SINK-LEAK, 63a RUN-STREAM and 41 L5a-cli. Each PR was checked as merged on GitHub. PR numbers are engine unless marked CLI.

- 24zc CERT-PIN-CVES: engine #1000 (E1, the certified DP stack row) and CLI #546 (C0b, `d54f49e5`, the four pins). The CLI pins decoy-engine 0.28.14 in CLI #578.
- NATIVE-THREADS-DEFAULT: S1 #905, S1b #985, S2a #998, S2t #1002, S2b #1017, S2c and S2d #1027, S2e #1030. S3 is dropped. S3-M measured the AES-CMAC gain on the Mac and the Dell, and both were under the 1.3x gate (vault record `native-threads-s3m-results-2026-12-06`).
- ORACLE-SINK-LEAK: S1 engine #997. It is the only merged slice in the engine log for this row.
- 41 L5a-cli (owner close, 2026-12-10, plan 1.1 section 4 and OQ-3): CLI #216 wired the engine `ProgressSink` into `decoy run`. The run boundary corpus scenario `chunked_progress_events` (CLI #593) records three `mask` phase starts and finishes in table order for a `--chunked` run, so PG1 changed no source beyond a stale comment in `_flow.py`.
- 63a RUN-STREAM (owner close, 2026-12-10): CLI #581 records the Mac native cells. With the companion, Parquet masking is 3.5 to 7.4 times faster than without it (16M rows: 9.8 s against 72.1 s), CSV about 1.9 times, and every cell streamed.

## 2026-12-09 (row closes): QA-MASK-1, QA-MASK-2, QA-MASK-5

Rows closed in this pass: QA-MASK-1, QA-MASK-2 and QA-MASK-5. Each PR was checked as merged on GitHub. PR numbers are engine unless marked CLI.

- QA-MASK-1: CLI #564 (2026-12-08). `decoy subset` resolves relative source paths from the pipeline folder, as `decoy run` does.
- QA-MASK-2: engine #1026 (2026-12-09). A street address that overlaps a phone or SSN span keeps its span.
- QA-MASK-5: engine #1029 (2026-12-09). `text_mask` gives a street address the same overlap fix.

## 2026-12-09 (slices): KEY-ONE C2, NATIVE-THREADS-DEFAULT S2e, QA-MASK-3 and 4

No row closed in this pass.

- KEY-ONE C2: CLI #570 (2026-12-09). Adds the positional word for the faker position draw.
- NATIVE-THREADS-DEFAULT S2e: engine #1030 (2026-12-09). Positional categorical draws go through the PRF. Masked values change for those columns.
- QA-MASK-3 and QA-MASK-4 (findings, not rows): CLI #571 (2026-12-09). Secret refusal messages name the env ref and the provider code.

## 2026-12-08 (row close): 24zj PROP-SURFACE

- 24zj PROP-SURFACE REPIN-02812: CLI #557 (2026-12-08), the last of 10 slices. The CLI pins decoy-engine 0.28.12, the release that carries W7 (engine #989).

## 2026-12-08 (release): engine 0.28.13

No row closed in this entry.

- Engine release 0.28.13: #1024 (2026-12-08, tag `v0.28.13`).

## 2026-12-08 (row close): 58 F25 scratch and orphan recovery

- 58 F25 S2c: engine #1023 (2026-12-08), the last of 23 slices. The subset stage stages its sources through the scratch arena. On the Windows stand-in, lazy subset inputs still refuse before any file is written.

## 2026-12-07 (shipped log catch-up, batch 6): slices merged but not yet listed

No row closed in this pass. Each PR was checked as merged on GitHub. All PR numbers are engine.

- 58 F25 S2a-1c-iii-a0: #991 (2026-12-07). `decoy_engine.fileaccess` exports the `ScratchDir` and `ScratchScope` protocols. `ScratchArena` satisfies both, and `connect_duckdb`, `scratch_arena` and the Arrow writers accept any `ScratchDir` or a `Path`. The Windows stage stand-in is not a `ScratchDir` and is refused with `TypeError` before it touches the disk.
- 58 F25 S2a-1c-ii-b: #1016 (2026-12-07). Multi-parent relation builds publish through the shared scratch step. The build writes an exclusive part file and renames it only after the whole build succeeds.
- NATIVE-THREADS-DEFAULT S2a: #998 (2026-12-07). A Python reference for the positional PRF, with a known-answer file. No run calls it yet, so no masked or generated output changes.
- 63a RUN-STREAM E7 follow-up: #1019 (2026-12-07). The release stamped `since` on the `native_off_requested` route reason, and a test still pinned the unreleased value. The test now checks only that `since` is set. Test only.
- F31-AUDIT AE1b2: #1005 (2026-12-07). Closed text sources for reason summaries and error labels. Only two named callers can mint them.
- RATCHET-BURNDOWN BD-E4: #1011 (2026-12-07). Public listings of mask strategies, checksum schemes and validators, so the CLI can stop importing private registries.
- Engine release 0.28.12: #1015 (2026-12-07).
- Testflight golden: #1014 (2026-12-07). The `c_hr_selfref` digests are re-recorded after the Faker pooling change. Test data only.
- Native text splice tests: #1009 (2026-12-07). Wheel builds in the test helpers take turns, which fixes a race on the shared build folder.
- 63a RUN-STREAM E8: #1003 (2026-12-07). A strict `stream` run refuses a job it cannot stream with `streaming_unavailable` before it reads any data. It now matches the base chunked run on string widths and on the `when` veto. New `stream_tables` option on `run_pipeline`.
- NATIVE-THREADS-DEFAULT S2b: #1017 (2026-12-07). The native companion has a Rust positional PRF kernel. It matches the Python reference and the same known-answer file. No run calls it yet, so no output changes.
- 58 F25 S2a-2: #1020 (2026-12-07). The batch FK joiners spill into their own child scratch folder, so a large FK join no longer shares the parent's spill space. Join errors name the key type only, never a data value.
- 58 F25 S2a-1c-iii-a: #1021 (2026-12-07). Scan spill can use the Windows scratch stand-in, but only for a live folder the engine issued. Any other folder is refused before DuckDB opens.
- F31 AC0a: #1022 (2026-12-07). `decoy_engine.safe_output` adds a public `strict_checks()` context manager and `strict_checks_enabled()`, so the CLI can turn on strict text checks in its tests. The mint registrar is renamed.

## 2026-12-07 (group QA passes): config, scan, mask, generate, trust

Five group QA passes ran on 2026-12-07 (Mac, CLI 0.1.0, no signed bundle). Each has a record on a `qa/<group>-2026-12-07` branch of the CLI repo. The one-line results are in each group file under its 1.0 table. Findings are in the vault `qa-findings-v1.md`. None blocks V1.

## 2026-12-07 (row close): BUCKET-TOPCODE-NATIVE

- BUCKET-TOPCODE-NATIVE: engine #1012 (A5b, 2026-12-07) after A1 #854, A2 #875, A3 #935 and A5a #999. `bucketize` and `top_code` run natively on the chunked route, and `bucketize` also on the mixed route.

## 2026-12-07 (row closes): GEN-PER-COLUMN, RATCHET-GROWTH

Rows closed in this pass. Each PR was checked as merged on GitHub.

- GEN-PER-COLUMN: engine #1008 (S2a, 2026-12-07) after S0a #990, S0b, S0c #988, S1 and CLI C1 #538. Generation picks a route per column for the common shapes. S2b, S3, S4 and S5 moved to 1.x (owner GPC-SCOPE, 2026-12-06).
- RATCHET-GROWTH: CLI #549 (RG-C1b, 2026-12-07) after RG-E1 #787, RG-E2 #801, RG-E3 #850 and RG-C1a (CLI #503, #504). A raised cap, a lowered floor or a dropped guard now counts as loosening and needs owner sign-off.
- CLI-REL S0a3a: CLI #550 (2026-12-07). The release tooling verifies a signed release set against an allowlist. Row 94 stays open.

## 2026-12-07 (row closes): 24zk PROP-SHIMS, DATE-SHIFT-TYPED

Rows closed in this pass. Each PR was checked as merged on GitHub.

- 24zk PROP-SHIMS: engine #992 (S2a1), #993 (S2a2), #1006 (S2b1) and #1007 (S2b2, 2026-12-07) move every importer to the real module and delete the re-export shims. The CLI half merged earlier (CLI #312, #313, #528).
- DATE-SHIFT-TYPED: engine #1010 (T3b, 2026-12-07) runs typed date columns on the native chunked route. Earlier slices: #849, #915, #949, #954, #970.
- BUCKET-TOPCODE-NATIVE A5a: engine #999 (2026-12-06). `top_code` runs on the chunked route. The row stays open for A5b.

## 2026-12-07 (row closes): SCAN-SHOW-LEAK

Row closed in this pass. Its PR was checked as merged on GitHub.

- SCAN-SHOW-LEAK: CLI #547 (2026-12-07). `scan show`, `fields` and `diff` print a redacted location, never the raw connection URL. `decoy init` hides it too.

## 2026-12-07 (shipped log catch-up, batch 5): slices merged but not yet listed

No row closed in this pass. Each PR was checked as merged on GitHub. PR numbers are engine unless marked CLI.

- 24zj PROP-SURFACE W7: engine #989 (2026-12-06). `register_secret_provider` and `ConnectorAuthError` leave the engine root. `register_secret_provider` is still importable from `decoy_engine.secret_providers`. `ConnectorAuthError` is removed.
- 24zk PROP-SHIMS E-S2a1: engine #992 (2026-12-06). The out-of-core importers take `LazySource` from its public path. The private `_source.py` shim is gone.
- 24zk PROP-SHIMS E-S2b1: engine #1006 (2026-12-06). Test-only re-exports leave the private execution modules. Callers import each name from the module that defines it.
- 58 F25 C-OR1: CLI #537 (2026-12-06). Scratch left by an interrupted run is reported. `run --all` shows the notice once, and `doctor` counts the leftover scratch.
- 58 F25 S2a-1c-ii-a: engine #994 (2026-12-06). Each out-of-core relation build spills into its own child folder, removed when the build ends. A failed rebuild keeps the earlier relation.
- BUCKET-TOPCODE-NATIVE A5a: engine #999 (2026-12-06). `top_code` runs natively on the chunked routes for int8 to int64, uint8 to uint32 and float64 columns. Output matches the pandas path. Other types stay on pandas.
- MAIN-RED companion-dispatcher: engine #773 (2026-11-23). Repairs the companion-only test reds on main. The companion tests now run on pushes to main. Also listed under 2026-11-23 above.
- ORACLE-SINK-LEAK S1: engine #997 (2026-12-06). A chunk with row errors no longer hands its source values to the sink.
- RUN-STREAM M1a: CLI #541 (2026-12-06). `decoy run` reports whether it gave the engine a target sink. The M1 measurement driver is added under `scripts/bench`. The same PR holds slice S1b-3.
- UPGRADE-KEY UK2a: CLI #539 (2026-12-06). The release signer can sign a key rotation statement. It refuses private key text and writes only after the pin check passes.
- UPGRADE-KEY UK2b: CLI #542 (2026-12-06). `sign_release.py check-keys` checks the release key pins before a release.

## 2026-12-06 (row closes): PER-COLUMN-ROUTING, TEXT-REDACT-RUST-SPLICE, PROP-FALLBACK

Rows closed in this pass: PER-COLUMN-ROUTING, TEXT-REDACT-RUST-SPLICE and 24zi PROP-FALLBACK. Each PR was checked as merged on GitHub. PR numbers are engine unless marked CLI.

- TEXT-REDACT-RUST-SPLICE S2a: engine #995 (2026-12-06). `text_mask` spans are spliced in Rust on every route.
- TEXT-REDACT-RUST-SPLICE S2b: engine #1004 (2026-12-06). The splice tests for spill and skew.
- PER-COLUMN-ROUTING S3: CLI #519 (2026-12-05). The chunked-route test for one table with native and Python columns. S2 moved to 1.x (PER-COLUMN-ROUTING-S2).
- UPGRADE-KEY UK2c: CLI #544 (2026-12-06). Drill tests for the key rotation and the interrupted states.
- UPGRADE-KEY UK3: CLI #543 (2026-12-06). The owner runbook, the contract rules and the `--replace` guide. The real backup public key is still open.
- 24zc CERT-PIN-CVES E1: engine #1000 (2026-12-06). One certified DP stack row for the CLI runtime profile. The CLI pin changes (C0b, C1) are not merged.
- GEN-PER-COLUMN S0a: engine #990 (2026-12-06). The table stage moves to `stream/_table_stage`.
- GEN-PER-COLUMN S0c: engine #988 (2026-12-06). IPC route digests recorded on main.
- 24zk PROP-SHIMS S2a2: engine #993 (2026-12-06). Drops the adapter and fk-key shims.

## 2026-12-06 (shipped log catch-up, batch 4): slices merged but not yet listed

No row closed in this pass. Each PR was checked as merged on GitHub. PR numbers are engine unless marked CLI.

- 24zi PROP-FALLBACK C-F1a2: CLI #533 (2026-12-06). An unknown `targets` table is refused before `decoy run` or `decoy compile` goes on.
- 24zj PROP-SURFACE C2: CLI #530 (2026-12-05). `decoy init` imports engine helpers from their public modules, not from the package root.
- 24zj PROP-SURFACE W3: engine #973 (2026-12-05). Moves engine names off the package root to their home modules, 57 names in all. Code that imports them from the root must switch to the home module.
- 24zj PROP-SURFACE W4: engine #973 (2026-12-05). Stacked slice of the same PR as W3.
- 24zj PROP-SURFACE W5: engine #973 (2026-12-05). Stacked slice of the same PR as W3.
- 24zj PROP-SURFACE W6: engine #973 (2026-12-05). Stacked slice of the same PR as W3.
- 24zk PROP-SHIMS C-S1b: CLI #528 (2026-12-05). The CLI reads its pinned engine names directly, with no probe step.
- 58 F25 G6-3: engine #974 (2026-12-05). The schema hold-back spills into a protected scratch area.
- 58 F25 G6-4: engine #981 (2026-12-05). The security docs record how each producer keeps scratch data at rest. A sentry check enforces the record.
- 58 F25 G7-2: engine #980 (2026-12-05). SFTP reads are capped at 1 MiB per request. Every SFTP error now has fixed text and a fixed kind.
- 58 F25 S2a-0: engine #977 (2026-12-06). Strict-mode memory failures in discovery now raise fixed text.
- 58 F25 S2a-1c-ii-guard: engine #975 (2026-12-05). Test guard only. A sentry flags code that drains a scalar fetch.
- 58 F25 S3a-read: engine #979 (2026-12-06). Eager Parquet reads in the isolated worker go through the file-access layer.
- 61 DELIV BE0-C: CLI #535 (2026-12-06). `decoy compile` refuses `best_effort` delivery before its other checks run.
- 63a RUN-STREAM E7: engine #982 (2026-12-05). The chunked lanes honor `native off`, so the Python path runs when asked for.
- 63a RUN-STREAM S2-0: CLI #531 (2026-12-05). Test only. Pins today's `--chunked` output before the stream move.
- CI COMPANION-COVER: engine #984 (2026-12-06). CI only. The companion lane runs the large_string slice tests.
- DATE-RANGE-SENTINEL S7: engine #955 (2026-12-04). Fitted datetime columns can declare sentinel dates.
- TYPE-ROUNDTRIP S2: engine #956 (2026-12-04). Typed columns stay typed through the pandas routes.
- DOCS roadmap-1205c: CLI #529 (2026-12-05). Closes DECOY-LANG and refreshes five 1.0 rows in the roadmap.
- DOCS roadmap-close-1205: CLI #521 (2026-12-05). Closes two finished rows and fixes stale row text in the roadmap.
- DOCS roadmap-close-1205b: CLI #524 (2026-12-05). Closes eleven finished rows and fixes stale row text in the roadmap.
- DOCS roadmap-close-1205c: CLI #525 (2026-12-05). Closes GEN-STREAM-ALL and GEN-VECTOR-STREAMS in the roadmap.
- DOCS shipped-1205d: CLI #526 (2026-12-05). This log lists the 2026-12-05 merges that were missing.
- DUTY-RELEASE 0.28.11: engine #967 (2026-12-05). Engine 0.28.11 is released.
- DUTY-RELEASE CLI-REPIN-0.28.10: CLI #506 (2026-12-04). The CLI pins decoy-engine 0.28.10.
- DUTY-RELEASE CLI-REPIN-0.28.9: CLI #501 (2026-12-04). The CLI pins decoy-engine 0.28.9.
- F31-AUDIT AC2: CLI #532 (2026-12-05). Engine log records no longer reach CLI output.
- F31-AUDIT AE1a2: engine #963 (2026-12-05). Engine names and paths in safe text are built only by listed callers.
- F31-AUDIT AE1b1: engine #983 (2026-12-06). Safe texts, counts and clipped values are composed by one helper.
- FIX tsr-released: engine #972 (2026-12-05). Test only. Splice-reason tests expect the released catalog version.
- GEN-PER-COLUMN C1: CLI #538 (2026-12-06). The generation card shows which held columns were declined.
- GEN-STREAM-ALL S1b-C: engine #971 (2026-12-05). Legacy Faker columns use a pool at any row count.
- PERF-GUIDE S3-publish: CLI #527 (2026-12-05). Checked benchmark attempts are published for the performance site.
- TEXT-REDACT-RUST-SPLICE S1c: engine #978 (2026-12-06). Text redaction splices spans in Rust on every route.

## 2026-12-06: four 1.0 rows closed

Rows closed: COMPANION-REQUIRED, ROUTE-LABEL-TRUTH, WHEN-READS-SOURCE and FAKER-MIGRATE.

- COMPANION-REQUIRED: CLI #515 (2026-12-05). A default `decoy run` refuses before any row is read when the native companion is missing or broken. It exits 1 with a `native_required_<reason>` code. `--no-native` runs the Python path.
- ROUTE-LABEL-TRUTH: the plan rev 6 slices are engine #884 (1b-i, 2026-12-01), engine #895 (1b-ii-a, 2026-12-01), engine #897 (1b-ii-b, 2026-12-02), CLI #479 (2-cli-a, 2026-12-02) and engine #936 (E-EV, 2026-12-03). Slices 1a, 1b-ii-d and 1c move to ROUTE-LABEL-TRUTH-HARDEN (1.x).
- WHEN-READS-SOURCE: engine #769 (S1, 2026-11-23) and engine #783 (S2, 2026-11-29).
- FAKER-MIGRATE: engine #926 (S2, the repin to Faker 40.54.0, shipped in engine 0.28.7) and CLI #490 (C1, the CLI repin, 2026-12-03). The CLI now pins decoy-engine 0.28.11 (CLI #519). Closed without INTL-IDS.3 by the owner decision of 2026-12-03 (vault `10_Projects/decoy/OWNER-QUESTIONS.md`, `FAKER-MIGRATE--C1`). INTL-IDS.3 moves to 1.x with INTL-IDS.

## 2026-12-05 (shipped log catch-up): slices merged but not yet listed

No row closed in this pass. Each PR was checked as merged.

- 24zi PROP-FALLBACK C-F1b-2: CLI #498 (2026-12-04). A refused or failed `decoy run` or `decoy tokenize` no longer leaves quarantined rows in the output folder when output goes straight to the folder. The rows stay in a private stage until the tables are written.
- 24zj PROP-SURFACE W2: engine #968 (2026-12-05). The 13 connector SDK names move off the `decoy_engine` root. They stay importable from the SDK module.
- 24zj PROP-SURFACE C1: CLI #523 (2026-12-05). The CLI imports engine names from the `decoy_engine` root where the root exports them. Imports only, no behavior change.
- 58 F25 G6-2: engine #969 (2026-12-05). Every scratch area is created through one entry point. A host with no protected scratch area refuses before it writes anything.
- 74 REPIN-02811: CLI #519 (2026-12-05). The CLI pins engine 0.28.11. No CLI behavior change.
- COMPANION-REQUIRED S1: CLI #515 (2026-12-05). A default `decoy run` or `decoy.mask()` refuses before any row is read when the native companion is missing or broken. It exits 1 with a `native_required_<reason>` code. `--no-native` or `native=False` runs on the Python path.
- DATE-SHIFT-TYPED T2: engine #954 (2026-12-04). `date_shift` on a `date32` source column runs on the native kernel on the sequential route. Output matches the pandas path.
- DATE-SHIFT-TYPED T3a: engine #970 (2026-12-05). The same native path now runs on the unified slice. A `date64` column or a `when:` predicate stays on pandas.
- PERF-GUIDE S3c: CLI #517 (2026-12-05). The benchmark checks a subset run's output in DuckDB before it records a time, and adds the calibration entry for the 1k subset reference digest. Dev-only, not shipped.

Already listed, no second entry: DATE-RANGE-SENTINEL S7 (#955) and TYPE-ROUNDTRIP S2 (#956), both in the batch 2 entry below.

## 2026-12-05 (roadmap close, batch 3): two generation rows closed

Two rows closed (each leaves its group file). Every slice in each plan is merged. Each listed PR was checked as merged. PR numbers are engine unless marked CLI.

- GEN-STREAM-ALL: S1a #813, S1b-A #865, S1b-B0 #869, S1b-B #878, S1b-C #971, S2a #870, S2b #877, S3a-1 #900, S3a-2 #917, S3b #918, S4a #950, S4b #960, GSA-TYPE-FIX #903 and S4-cli CLI #522. Every generate column type now runs on the streamed lane, so a generate job no longer drops to the slow path for a Faker, provider, lookup, statistical or inherit column. The run card shows a `Generation` fact, and `--json` has `generation_route`. S1b-C (#971, merged 2026-12-05) came after the 0.28.11 tag, so it ships in the next engine release.
- GEN-VECTOR-STREAMS: S1 #848, S2-lite #952 and S3 #959. Sequence, constant, distribution, `reference` random and foreign key columns draw in batches, with the same output bytes. Revision 7 of the plan replaced S2 with S2-lite. It moved the Arrow parent-key copy, categorical and weighted replay and the lookup array path to V2 (plan section 17.4).

The "rows block 1.0" count went from 44 (34 open) to 42 (32 open).

## 2026-12-05 (roadmap close, batch 2): eleven rows closed

Eleven rows closed (each leaves its group file). A planner checked that every slice in each plan is merged. Each listed PR was checked as merged. PR numbers are engine unless marked CLI.

- LARGE-STRING-CAST and UF-DOMAIN: UF-S1 #770, UF-S2 #864 and S3a #961. They ship in engine 0.28.11 with CLI repin #519. The old S3b moved to 1.x (plan section 11).
- TYPE-ROUNDTRIP: S0 #924, S1 #942, S2 #956, S3a #962 and S3b CLI #509. It ships in engine 0.28.11 with CLI repin #519.
- DATE-RANGE-SENTINEL: S1 #882, S2 #921, S3 #933, S4 #837, S5a-1a #863, S5a-1b #887, S5a-1c #920, S5a-2 #929, S5b #842, S6 #945, S7 #955, S8 CLI #510 and ASSEMBLER-LABELS #939. Released in engine 0.28.10 with CLI repin #506. DEP-FLOOR is half built: the pandas 2.0 floor (#915) is in, but the pyarrow-14 import check and the CI floor legs are not. It is tracked as a separate, older issue.
- 63 SAMPLE: SC0 CLI #225, SE1 #527, SE2 #547, SE3a #593, SE3b #595, SC1 CLI #365, SC2 CLI #449, SC3 CLI #450, SE4 #862 and the help-text unhide CLI #500.
- 74 F26: E1 #638, E2a #641, E3a-1 #873, E3a-2 #892, E3b-1 #898 and E3b-2 #919, with CLI repin #519. E2b and the cleanup work are row 74b.
- PRE-SCAN-RUN: C0 CLI #418, C1a CLI #457, C1 CLI #466, C1m CLI #484, C2 CLI #486 and engine #893.
- CLI-SPLIT: report CLI #411, fit CLI #413 and preflight CLI #488.
- 24p GEN-PROVIDERS: E1 #661, E2 #778 and E3 #866.
- EXPECT-OFF-ROUTE: S1 #774, S2 #812, S3 #855, and S4 engine #946 with CLI #492.
- FPE-CHECKSUM-NATIVE: S1 #803, S2a #815, S2b-core #859, S2b #867 and S3 #906. IBAN is a stated non-goal.
- EXPERIMENTAL-TIER: X0 #697, S0 #832 and S1 CLI #441.

The "rows block 1.0" count went from 55 (45 open) to 44 (34 open).

Other text fixed: RATCHET-GROWTH no longer says NOT STARTED (RG-E1 to RG-E3 and RG-C1a are merged, RG-C1b is not). Row 24zi lists only C-F1a2 as left (E-F1 and E-F2 are merged). DECOY-LANG says S1 to S6 are merged and S8 is left.

## 2026-12-05 (roadmap close): GEN-NONFAKER-DRAWS and NONFK-OOM closed

Two rows closed (each leaves its group file). Every listed PR was checked as merged.

- GEN-NONFAKER-DRAWS: engine #775 (2026-11-24, computed `uuid`, `random_int_range` and `random_choice` faker draws in mask), #797 (2026-11-27, computed faker draws on the sequential and out-of-core routes, `lorem_text` pooled) and #951 (2026-12-04, generated `uuid`, `int` and `choice` columns from one word stream). #951 is after the 0.28.9 tag, so it ships in the next engine release. Engine #965 (S1b, 2026-12-05) is logged in the batch below.
- NONFK-OOM: engine #719 (S1, resident lower bound), #717 (S4a, route split in `decide_route`), #725 (S2, carried passthrough columns), #735 (S3, masked hash, redact and faker int, decimal and binary stay chunked), #767 (S4b, a no-FK job that cannot fit is refused before it runs), #777 (S4c, a no-FK job is priced before its lazy read, with the transform copy and mixed decline) and #816 (S5, route docs and bench hooks). CLI #421 (2026-12-02) names `nonfk_full_frame_capacity_exceeded` under exit 5. The board slice `S6-measure` is parked and is not in the plan.

Closed with no roadmap row to remove:
- 24q GEN-TYPES and CODE-SET-NATIVE: already closed on 2026-12-03 (see that entry). Engine #467, #477, #501, #490 and #808, #912 are all merged.
- PREFLIGHT-ARROW-PROFILE: engine #796 (S1a, Arrow profiler moved to `profile.arrow`) and #805 (S1b, 2026-11-28, Arrow-backed sources profiled without pandas). The plan's S2 and S3 are covered by DATE-RANGE-SENTINEL: the engine now widens far dates and nanosecond times for every Parquet profile reader and removes the bounded recovery path (engine CHANGELOG, DATE-RANGE-SENTINEL). The roadmap has no row for it.
- INIT-SCAN-SCAFFOLD: engine #830 (E1) and #831 (E2), CLI #462 (C12), #467, #468, #469 (C3a to C3c), #470 (C5a) and #471 (C5b). The work is counted under DECOY-LANG S6. The roadmap group files have no row for it.

Other text fixed: the TEXT-REDACT-RUST-SPLICE, LARGE-STRING-CAST and F25 (row 58) states now list the merged slices and what is left. PARQUET-FIXEDLIST-NULL stays in the 2.0 list with its reason.

## 2026-12-05 (second batch): RATCHET-BURNDOWN BD-E3, RATCHET-GROWTH RG-C1a-1 and RG-C1a-2, GEN-VECTOR-STREAMS S2-lite

No row closed in this pass.

Merged slices:
- **CLI #504 (2026-12-04, `005354419`):** RATCHET-GROWTH RG-C1a-2: the ratchet reads every baseline and allowlist through one strict loader. A bad entry, such as a string count, stops the gate with exit code 2 and a clear message instead of a traceback.
- **Engine #957 (2026-12-04, `fb368dbd1`):** RATCHET-BURNDOWN BD-E3: engine modules that read a table's generated columns now call one helper, `generate_columns_of`. Behavior is the same.
- **Engine #952 (2026-12-04, `922062605`):** GEN-VECTOR-STREAMS S2-lite: a `reference` column with `distribution: random` draws its key indices in chunks of up to 4096, so generation is faster. The output bytes are the same.
- **CLI #503 (2026-12-04, `8aa8f24c0`):** RATCHET-GROWTH RG-C1a-1: the ratchet checker reports a bad sentry registry row, such as an unknown `kind`, or a rejected path as a named finding instead of a traceback.

## 2026-12-05: GEN-STREAM-ALL S4b, GEN-VECTOR-STREAMS S3 and NOTIFY-HOST-BARE S1

No row closed in this pass.

Merged slices:
- **Engine #960 (2026-12-04, `234df3c66`):** GEN-STREAM-ALL S4b: run metrics report the generation route and any declines for each run.
- **Engine #959 (2026-12-04, `ad1eb1f41`):** GEN-VECTOR-STREAMS S3: foreign key columns draw their keys in one batch call, with the same output bytes as before.
- **CLI #507 (2026-12-04, `46ea8385f`):** NOTIFY-HOST-BARE S1: notification logs, `--json` output and refusal lines show only the bare host name, and `target_host` no longer carries the port.

## 2026-12-04: RUN-STREAM, TYPE-ROUNDTRIP, DATE-RANGE-SENTINEL, LARGE-STRING-CAST and the ENV-FREEZE, FLAG-NAMES and VAR-TOKEN-REFUSE slices

No row closed in this pass. Rows that moved state are listed in the roadmap group files.

Merged slices:
- **CLI #508 (2026-12-04, `2eb474195`):** VAR-TOKEN-REFUSE S1: a `${...}` variable token in a pipeline file is refused with a coded reason, so it never runs as literal text. The row is added to the roadmap by docs PR #505, which is still open.
- **CLI #509 (2026-12-04, `1f79e79c9`):** TYPE-ROUNDTRIP S3: an end-to-end CLI test proves the engine type round-trip fixes.
- **CLI #510 (2026-12-04, `a36eabc41`):** DATE-RANGE-SENTINEL S8: `--preserve-date` on `fit` counts a placeholder date exactly.
- **CLI #511 (2026-12-04, `87167e7ce`):** RUN-STREAM S1b-1: resident tables stream through the target sink.
- **CLI #512 (2026-12-05, `49c3efe09`):** FLAG-NAMES C1: adds the `--out-dir`, `--output` and `-y` spellings. The plan keeps the old spellings as aliases. The row is added by docs PR #505, which is still open.
- **CLI #513 (2026-12-04, `d8ada1254`):** ENV-FREEZE C1: a test freezes the public `DECOY_*` environment names the CLI reads.
- **CLI #514 (2026-12-04, `b6d036ec8`):** RUN-STREAM S1b-2: tests for sink failures and fixed-folder runs.
- **Engine #941 (2026-12-04, `e07459965`):** PER-COLUMN-ROUTING S1: mixed native and Python columns route per column on the chunked lane.
- **Engine #961 (2026-12-04, `208be6bf1`):** LARGE-STRING-CAST S3a: targeted `large_string` columns run on the unified slice.
- **Engine #962 (2026-12-04, `534b2833d`):** TYPE-ROUNDTRIP S3a: removes an unused `Given exact output` part of the work order.
- **Engine #964 (2026-12-05, `82b31a6c5`):** TEXT-REDACT-RUST-SPLICE S1b: adds the checked Python boundary for the Rust splice in `text_redact`.
- **Engine #965 (2026-12-05, `cc6c634ad`):** GEN-NONFAKER-DRAWS S1b: exact-string computed faker draws run natively on the chunked lane.
- **Engine #966 (2026-12-04, `7e03036de`):** ENV-FREEZE E1: the engine freezes its `DECOY_*` names and drops two dead ones.

## 2026-12-03: 24q GEN-TYPES, CODE-SET-NATIVE, COLUMN-SHAPE-RULE and FIT-CODES-TEXT closed

Four rows closed (each leaves its group file):

- 24q (GEN-TYPES): engine #467 (`constant` and `uniform`), #477 (`output_type`), #501 (`lookup`) and #490 (`if()` in derived columns), all merged 2026-11-10 to 2026-11-12. The other distribution families stay in row 24qb (1.2).
- CODE-SET-NATIVE: engine #808 (2026-12-01) masks each distinct value once. Engine #912 (2026-12-02) keeps `code_set` on the out-of-core route only for sources proven to be text or null-free integers.
- COLUMN-SHAPE-RULE: the last slice is CLI #491 (2026-12-03), which pins `as date` for text sources and none for typed ones. Earlier slices: engine #745, #750, #751, #753, #762, #828 and #871, and CLI #454 and #473.
- FIT-CODES-TEXT: engine #765 (2026-11-23) and #851 (2026-11-30) make fit keep codes as text. Engine release 0.28.4 is #782 (2026-11-24). CLI #490 (2026-12-03) repins the engine to 0.28.8, which carries #851.

Merges added to the log on 2026-12-04:
- **CLI #488 (2026-12-03, `097fb112e`):** CLI-SPLIT S2: `preflight.py` becomes a package. Behavior is the same.
- **CLI #489 (2026-12-03, `dfea2864d`):** REL-PKG (row 94, S0a2): the release scripts stage and pack each target's bundle from checked inputs.
- **CLI #492 (2026-12-03, `89f39c8af`):** EXPECT-OFF-ROUTE S4: every `expect` check shows on the run card and in `--json`.
- **Engine #929 (2026-12-03, `dfe95f3b3`):** DATE-RANGE-SENTINEL S5a-2: a source date cell that no route can hold is refused on every route with `runtime/source_date_unrepresentable`. The error names the table and column and shows no value.
- **Engine #932 (2026-12-03, `677f576a2`):** EXPR-ENGINE P2: a mask `formula` column with a missing, blank or unusable formula is refused before any output. Before, it could reach the output unmasked.
- **Engine #933 (2026-12-03, `15c9eb7c3`):** DATE-RANGE-SENTINEL S3: `windowed_date` accepts `preserve_values`, a list of ISO sentinel dates such as `9999-12-31`. A row anchored on one keeps that date.
- **Engine #934 (2026-12-03, `d054b2001`):** BUCKET-TOPCODE-NATIVE S1g: shared ingest gates for `bucketize` and `top_code`. No job changes route.
- **Engine #935 (2026-12-03, `63402611f`):** BUCKET-TOPCODE-NATIVE S1d: operator diagnostics for `bucketize` and `top_code`. No job changes route.
- **Engine #936 (2026-12-03, `5ebd2b189`):** ROUTE-LABEL-TRUTH E-EV: route evidence records only calls the compiled kernel really ran. `text_redact` and `text_mask` report `rust_companion` only when it handled a batch.
- **Engine #938 (2026-12-03, `138045824`):** fixes engine main after #930. The FK hazard check now reads the schemas of tables from a `source_loader`. Main is green again.
- **Engine #939 (2026-12-03, `25c5b9e5d`):** fix to the pandas-compat assembler: converted columns are named by field, never by stored labels.
- **Engine #940 (2026-12-03, `542af47ba`):** ORACLE-SPEC: a null `group_by` value gets a null `group_key` on every route. Before, it shared a key with the text "None" or "nan".
- **Engine #942 (2026-12-03, `1874f3232`):** TYPE-ROUNDTRIP S1: shuffled columns on the allowlist keep their exact Arrow types.
- **Engine #945 (2026-12-03, `af92e990f`):** DATE-RANGE-SENTINEL S6: the post-mask identity count leaves declared date sentinels out.

Merges added to the log on 2026-12-04 (second batch, newest first):
- **CLI #497 (2026-12-04, `bdb423eed`):** `.github/PULL_REQUEST_TEMPLATE.md` is removed. It was a copy of `pull_request_template.md` whose name differed only in case. On a Mac disk the two names clashed and broke the full test suite. No code change.
- **Engine #953 (2026-12-04, `bc3cf1efb`):** DUTY-RELEASE: engine release 0.28.9. The changelog lists 4 breaks for consumers: drawing mask formulas, source dates outside years 1 to 9999, stored pandas labels, and null `group_key` values.
- **CLI #496 (2026-12-04, `eb714a2c9`):** 24zi C-F1b: `decoy run` and `decoy demo` refuse a declared target table that the engine did not return. The error is `target.table_missing` with exit 3. It names the missing tables and no path or value. When any table is missing, no table is written.
- **Engine #951 (2026-12-04, `2b0f52b4d`):** GEN-NONFAKER-DRAWS S3: generated `uuid`, `int` and `choice` columns draw from one seeded stream for each column. A value depends only on its row number, so batch layout does not change a column. The same seed gives new values for these shapes.
- **Engine #950 (2026-12-04, `338ef663a`):** GEN-STREAM-ALL S4a: each column the streamed generator declines now carries one registered `route.gen_legacy_*` reason code. Output bytes do not change.
- **Engine #949 (2026-12-04, `5534a17b9`):** DATE-SHIFT-TYPED S1: the native `date_shift` typed path runs through the `DatePartition` choke point. Output for a seed and input is unchanged. No route admits a typed column yet.
- **Engine #948 (2026-12-04, `6f7cdfc25`):** EXPR-ENGINE P1: a mask formula that calls `randint`, `random`, `choice` or `uniform` draws each row from the mask secret. The same input row gives the same value in any batch or route. A secret shorter than 32 bytes is refused with a coded error.
- **CLI #495 (2026-12-04, `277ce5f33`):** 24zi C-F1a1: `decoy run` always passes the four report settings to the engine, and the run card no longer prints the `Next: head <path>` hint. JSON output and exit codes are the same.
- **Engine #891 (2026-12-01, `4feaeb2a0`):** MAIN-RED bucket-parity: the bucket real-kernel parity tests now expect the `date_outside_strategy_range` refusal for a near-boundary date. Main was red on `core-companion-wide` until this merged. Test change only.
- **Engine #888 (2026-12-01, `cf8c459ad`):** DATE-SHIFT-FORMAT S1: `date_shift` on a text column with mixed UTC offsets shifts each cell in its own offset. Before, one offset applied to the whole column and moved some cells by the wrong number of hours.
- **Engine #887 (2026-12-01, `5badc44b9`):** DATE-RANGE-SENTINEL S5: the date-range check reads every declared source schema before a run starts. A date column that a date strategy cannot compute is refused up front on every route that reads source dates.
- **CLI #445 (2026-11-29, `19204b9af`):** DECOY-LANG S5: new commands `decoy fmt` and `decoy convert`. `fmt` prints a `.decoy` file in its standard layout, with `--write` and `--check`. `convert` turns `.decoy` into YAML and back. A new output file is owner-only (0600).

## 2026-12-02: CHUNKED-STRUCT closed, ROUTE-LABEL-TRUTH 1b-ii-b, F26 E3b-1, GEN-STREAM-ALL S3a-1 and GSA-TYPE-FIX, PROP-SURFACE W0d, DELIV C5, COLUMN-SHAPE-RULE C2, DECOY-LANG S6, FPE-CHECKSUM-NATIVE S3, UPGRADE-KEY UK1b

One row closed: CHUNKED-STRUCT (engine #754, CLI #387). Rows moved:

- ROUTE-LABEL-TRUTH (1b-ii-b): engine #897 (2026-12-02) makes `route_summary` name the first decline per table and the backends that ran.
- F26 (row 74, E3b-1): engine #898 (2026-12-02) adds `sweep_scratch(apply=False)`, a preview of a scratch arena sweep. The apply arm (E3b-2) is left.
- GEN-STREAM-ALL (S3a-1): engine #900 (2026-12-02) streams simple `statistical` columns with the same output bytes. GSA-TYPE-FIX: engine #903 (2026-12-02) gives every route the declared Arrow type.
- FPE-CHECKSUM-NATIVE (S3): engine #906 (2026-12-02) runs pan and NPI text_mask spans on the native FPE kernel.
- UPGRADE-KEY (UK1b): CLI #474 (2026-12-02) adds the key rotation resolver.
- CHUNKED-STRUCT: closed. CLI #387 (2026-11-29) holds the e2e test; engine #754 (2026-11-22) holds the fix.
- PROP-SURFACE (row 24zj, W0d): engine #901 (2026-12-02) adds a static check that the public census sees every package and `__all__` name. Tests only.
- PRE-SCAN-RUN (C1, C1m, C2): `decoy run` and `decoy.mask()` run the declared `pre_scan` at the start. When the pre-scan finds a flagged column that is not masked, `on_findings: fail` stops masking before masked output is published and `decoy run` exits 4. In `decoy.mask()` it raises `PreScanBlockedError`. The docs and language tests land with it.
- CLI delivery (row 61, C5): CLI #472 (2026-12-02) withholds a plain run on the engine's post-scan gate rule, as samples already do.
- COLUMN-SHAPE-RULE (C2): CLI #473 (2026-12-02) adds the `as <shape>` clause to `.decoy` column rules.
- DECOY-LANG (S6, INIT-SCAN-SCAFFOLD C5b): CLI #471 (2026-12-02) makes `decoy init --preset` and `decoy show template` write `.decoy` text by default.

Other merges:

- **Engine #902 (2026-12-02):** makes main green after #893 and stops the Faker lock timeout. Test only.
- **Engine #904 (2026-12-02):** fixes the cross-lane decline test on the companion lane. Test only.
- **Engine #909 (2026-12-02):** drops impossible positional named-field cases from a safe_output test. Test only.
- **Engine #916 (2026-12-02):** the native shadow tests for `date_shift` and `bucket_perturb` call the native ops with a production partition. Far dates moved from the parity corpora into refusal tests, and both sides must refuse the same count. Test only (DATE-RANGE-SENTINEL).
- **Engine #914 (2026-12-02):** `decoy_engine` exports `FileAccessDenied` and `FileAccessUnavailable` from the root, the same objects as in `decoy_engine.fileaccess` (PROP-SURFACE W0e).
- **Engine #910 (2026-12-02):** text columns travel as several Arrow chunks through the masking routes, so a text column past the 2 GiB string-offset limit no longer fails. Output bytes are unchanged when the text fits (TEXT-REDACT-RUST-SPLICE S1t).
- **Engine #905 (2026-12-02):** `run_mask_chunked` with no `native_threads` uses the usable cores, as `run_pipeline` does. Pre-GA breaking: the default was one thread (NATIVE-THREADS-DEFAULT S1).
- **Engine #911 (2026-12-02):** the native companion version is 0.2.0, so a `native-v0.2.0` tag passes the release check (ROUTE-LABEL-TRUTH N-ver).
- **Engine #882, #887, #888, #891, #880 (2026-12-01):** DATE-RANGE-SENTINEL S1 refuses a date a date strategy cannot compute (`date_outside_strategy_range`, unless the column lists it in `preserve_values`); S5a-1b judges every declared source schema before a run starts (#887); a text column that mixes UTC offsets shifts each cell in its own offset (#888); #891 and #880 align tests with the refusal.
- **CLI #463 (2026-12-01):** VALIDATE-SUBSET-EDGES closed. `decoy validate` and `decoy run` refuse a subset `follow` that names a link the config does not declare.

Later merges on 2026-12-02 (evening CST, recorded 2026-12-03). Rows moved:

- PRE-SCAN-RUN: C1 and C1m merged; C2 (docs) is still open. CLI #466 (2026-12-01, `eebaa30fb`) runs the pre-scan before any source read. CLI #484 (2026-12-02, `6a65fd466`, C1m) makes `decoy.mask()` run the declared pre-scan too and exports the pre-scan errors from the `decoy` package.
- UPGRADE-KEY (UK1c): CLI #475 (2026-12-02, `2b5e6d81f`) makes `decoy upgrade` and local activation refuse with a named reason when the release key has rotated, been revoked or does not match. UK1d: CLI #476 (2026-12-02, `5e5397640`) adds `install.sh --replace`, the recovery for a key or format change. It deletes nothing.
- ROUTE-LABEL-TRUTH (2-cli-a): CLI #479 (2026-12-02, `e1a4fc54c`) removes the CLI's copy of the native route rules, so the engine alone decides. Breaking: `validate preflight --json` no longer has `native_eligibility`.
- 63a RUN-STREAM (S1a): CLI #481 (2026-12-02, `4ccf6c876`) adds `TargetSink` over the engine's `DeliverySink`. The production run path does not call it yet. A nested relative target under `--chunked` now makes its folder first.
- PERF-GUIDE (S3b): CLI #482 (2026-12-02, `183449fa4`) adds result guards to every benchmark check except the subset ones. S3a-2: CLI #485 (2026-12-02, `bc07fd5ac`) adds the release entry of the campaign. Dev-only, not shipped.
- NONFK-OOM (C1-docs): CLI #421 (2026-12-02, `0b8b9f51c`) names `nonfk_full_frame_capacity_exceeded` under exit 5 in the docs. No code change.
- CODE-SET-NATIVE (S2): engine #912 (2026-12-02, `d2ac002e9`) keeps `code_set` on the out-of-core route only for sources proven to be text or null-free integers. Other sources decline with `runtime/out_of_core_code_set_source_not_text` on `auto` and are refused before any write on a forced run.
- GEN-STREAM-ALL (S3a-2): engine #917 (2026-12-02, `716dc8761`) streams null-masked, conditioned, string and bool statistical columns and the fidelity sample. S3b: engine #918 (2026-12-02, `b257ed27f`) streams cross-table `inherit` columns.
- DATE-SHIFT-TYPED (S1b-2 and S1b-2b): engine #915 (2026-12-02, `aba3db69c`) lets read-only consumers (scan, profile, checks, fidelity) read dates and times outside the nanosecond range widened and exact. `widened_columns` is exported from the engine root. The pandas floor moves from 1.5 to 2.0.
- F26 (row 74, E3b-2): engine #919 (2026-12-02, `1a7ee682c`) makes `sweep_scratch(apply=True)` remove dead scratch arenas and report each as `removed` or `failed`. A live arena, another user's arena and a folder without a valid marker are left alone.
- DATE-RANGE-SENTINEL (S2): engine #921 (2026-12-02, `67c47d59a`) lets `date_shift` take `preserve_values` together with `group_by`. S5a-1c: engine #920 (2026-12-02, `ff62b263f`) checks source dates before dedup, quarantine or a rewrite can drop the row that holds one.
- **Engine #922 (2026-12-02, `9df135bc1`):** corrects nine points in `docs/execution-backends.md` to match the code (DOCS-LANE). Docs only.

Merges added to the log on 2026-12-04:
- **CLI #483 (2026-12-02, `f72d61fde`):** roadmap update for the 2026-12-02 owner decisions: pandas is the proof of concept, not the contract, and completion moves to early 2027. Docs only.
- **CLI #486 (2026-12-02, `dd7fd6111`):** PRE-SCAN-RUN C2: the docs and language pins describe the pre-scan run and its exit code 4.
- **CLI #487 (2026-12-02, `f2ca77d21`):** Evening roadmap update for 2026-12-02. Docs only.
- **Engine #881 (2026-12-02, `f5c14d87e`):** TEST-SPEED: `GATES_LOG_DIR` lets gate logs live outside the test TMPDIR. Dev only.
- **Engine #923 (2026-12-02, `5605bb385`):** PROP-FALLBACK E-F2: the unified native slice reroutes to the oracle only on named errors, and a refusal carries the oracle's error text.
- **Engine #924 (2026-12-02, `a8afeaacb`):** TYPE-ROUNDTRIP S0: a round-trip matrix runs every mask strategy over every source type on each route and records the drift baseline. Test only.
- **Engine #925 (2026-12-02, `1221d5b11`):** ORACLE-SPEC OS-1: the docs define correct output by a written rule per mask strategy, not by the pandas route. Docs only.
- **Engine #926 (2026-12-02, `e205b57b3`):** FAKER-MIGRATE S2: Faker moves from 40.23.0 to 40.54.0, with the output lock rewritten.
- **Engine #927 (2026-12-02, `554ba5a8c`):** Engine release 0.28.7 (tag `v0.28.7`).
- **Engine #928 (2026-12-02, `fe8ad0754`):** ORACLE-SPEC: the test-flight golden fingerprints record a data-only digest, so a re-record cannot hide a value change behind a schema change. Test only.
- **Engine #930 (2026-12-02, `e68b94bd6`):** ORACLE-SPEC: a relationship job whose parent keys mask to different types stays off the out-of-core route on every auto path. Before, it could fail there.

## 2026-12-01: C4 delivery, PERF-GUIDE S2a to S2c, PRE-SCAN-RUN C1a, CODE-SET-NATIVE S1

No row closed. Rows moved:

- CLI delivery (row 61, C4): CLI #459 (2026-12-01) sends `decoy tokenize`, `decoy.mask()` and `decoy demo` through the same delivery sink as `decoy run`, so a failed job leaves no partial output. `mask()` refuses a config whose relative outputs would land in two different folders, before it writes anything.
- PRE-SCAN-RUN (C1a): CLI #457 (2026-11-30) runs every refusal that needs no rows before the first source read, on every path into the loader.
- PERF-GUIDE (S2a): CLI #456 (2026-11-30) adds the benchmark supervisor. It runs one scenario and records wall time, peak memory and how the run ended. Dev-only, not shipped.
- PERF-GUIDE (S2b): CLI #458 (2026-11-30) checks that a benchmark host matches its published size class before any timing counts. Dev-only, not shipped.
- PERF-GUIDE (S2c): CLI #460 (2026-12-01) adds the benchmark attempt lifecycle and the provisional entry point. A result counts only when the run succeeded and the harness counted the output rows itself. Dev-only, not shipped.
- CODE-SET-NATIVE (S1): engine #808 (2026-12-01) masks a code set once per distinct value and reuses the result for repeats, with a bounded memo. Output does not change. The timing test shows about 30 times faster on a repeat-heavy column. It waits on the next engine release.

Other merges:

- **CLI #461 (2026-12-01):** a test proves a chunked Parquet run that hits an all-empty chunk still writes. No product change.
- **Engine #880 (2026-12-01):** fixes main's red test after release 0.28.6. The test no longer pins the source date reasons as unreleased. Test only.

Later merges on 2026-12-01 (recorded 2026-12-03). Rows moved:

- FPE-CHECKSUM-NATIVE (S2b): engine #867 (2026-12-01, `6603fd89f`) runs checksum FPE (luhn, npi, ean13, gtin, isbn13, vin) in the native companion. Masked values, the inverse and the row error codes match the oracle. An overlength fixed-width value is refused with `fpe_checksum_unsupported` before the cell is copied. The companion ABI tag moves to `decoy-native-abi-4`.
- RATCHET-BURNDOWN: BD-E1: engine #876 (2026-12-01, `9f2b6868d`) opens the pool-quality pairs spool private, and the private-file sentry learns which writes are routed. BD-E2: engine #879 (2026-12-01, `5bb073d55`) gives one planner the Faker null mask and pins FK lane output byte for byte. BD-E1b: engine #889 (2026-12-01, `20b94b975`) writes the out-of-core spills in the one routed form. The baselines only shrink.
- COLUMN-SHAPE-RULE (E6): engine #871 (2026-12-01, `dabd10aa0`) lets `run_mask_chunked` take the caller's source schemas, so the shape rule can shape a table before its first chunk, and a job with zero chunks gets the same checks.
- GEN-STREAM-ALL: S1b-B: engine #878 (2026-12-01, `a487dfbfa`) lets 76 more Faker type and locale pairs use the shared value pool. A column that a foreign key references, or that inherits a key, is not pooled. S2b: engine #877 (2026-12-01, `10b16177f`) streams provider columns in batches when the bytes match the whole-table draw.
- ROUTE-LABEL-TRUTH: 1b-i: engine #884 (2026-12-01, `12bd7dde8`) gives native config gates a typed rejection and adds 83 route decline codes. No route decision changes. 1b-ii-a: engine #895 (2026-12-01, `2704644ba`) makes the slice and chunked lanes share one decline record for each cause.
- F26 (row 74, E3a-2): engine #892 (2026-12-01, `0c55a5b7c`) makes the scratch walker reclaim a dead directory only when it proves it is the one it walked, and keep the marker.
- PROP-SURFACE (row 24zj): engine #894 (2026-12-01, `fdeabe282`) merges the W0 train as one PR: dead engine surface removed (W0a, W0b), a route ledger behind `DECOY_ROUTE_LEDGER` (W0c1), and engine types exported from the package root (W0c2).
- FAKER-MIGRATE: S1b: engine #890 (2026-12-01, `bcb7c7230`) makes the Faker output lock cover the provider routes and the default mask pool in every harness locale. S0b: engine #907 (2026-12-01, `409348f00`) records the Faker 40.54.0 impact. The en_US outputs do not change; 17 adapter cells move in other locales. Owner sign-off Q12b is pending. Docs only.
- PRE-SCAN-RUN: C1: CLI #466 (2026-12-01, `eebaa30fb`) runs the config's `pre_scan` before `decoy run` reads a source. A blocking verdict under `on_findings: fail` stops the run before any load, key or write, with exit 4. C1-engine: engine #893 (2026-12-01, `b857eb6ab`) makes `decoy scan` and progress events name a pyarrow error by its exact class.
- INIT-SCAN-SCAFFOLD: C12: CLI #462 (2026-12-01, `a991c8289`) shows model evidence in `decoy scan` and pins engine 0.28.6. C3a: CLI #467 (2026-12-01, `cc5ac12f9`) makes `decoy init` scan its sources through the engine starter. C3b: CLI #468 (2026-12-01, `ecc55e8ea`) takes more source forms and refuses unsafe outputs. C3c: CLI #469 (2026-12-01, `fa7f78239`) deletes the old inference path. C5a: CLI #470 (2026-12-01, `1298706d4`) writes a reviewed `.decoy` scaffold by default. Breaking, pre-1.0: the default output changes from YAML to `.decoy`.

Merges added to the log on 2026-12-04:
- **Engine #885 (2026-12-01, `7a22de22a`):** TEST-SPEED: every gate run holds the host lock around its serial pass. Dev only.
- **Engine #886 (2026-12-01, `cbf45f8e8`):** TEST-SPEED G1: gate runs audit every skipped test against the skip rules. Dev only.

## 2026-11-30: POSTMASK-FAIL-CLOSED closed, SAMPLE SC2, SC3 and SE4, C2b-chunked, GEN-PROVIDERS E2

Row closed: POSTMASK-FAIL-CLOSED (engine #784, 2026-11-29). Some merges below landed on the evening of 2026-11-29 CST, after the previous update was cut; each line gives its own date. Rows moved:

- POSTMASK-FAIL-CLOSED (G8): engine #784 (2026-11-29, `1adadf34d`) makes the run ask one writer query, `written_columns_by_table`, and pass the answer to every post-scan gate call. A passthrough skips the source comparison only when no other writer owns its column. The query fails closed on an input it cannot read.
- CLI delivery (row 61, C2b-chunked): CLI #452 (2026-11-30, `71988453`) sends `decoy run --chunked` through the same sink and folder journal as the plain run. A leftover journal is recovered before evidence is written. A FIFO, device or fd-alias target is refused with exit 3, and a target in a new subfolder now works.
- SAMPLE CLI half (row 63): CLI #449 (2026-11-30, `d50dee0e`) adds `--result`, which writes the result document to a new path or replaces a file that starts with the writer's fixed bytes. CLI #450 (2026-11-30, `6236a885`) deletes a blocked sample and shows only the codes of its failed checks. Engine #862 (2026-11-29, `5054b098f`) sets the sample marker in `build_run_result`. All eight plan slices are merged.
- COLUMN-SHAPE-RULE (C1a): CLI #454 (2026-11-30, `e84ab205`) compiles `run`, `validate`, `validate compile` and `demo` with the footer schema of each local Parquet source. `bucketize` on a float column and `date_shift` on a date column need no declaration.
- GEN-STREAM-ALL (S1b-B0): engine #869 (2026-11-30, `bc1c895de`) moves generation preflight and key-column discovery out of `_streamed.py`. No behavior change.
- GEN-VECTOR-STREAMS (S1): engine #848 (2026-11-29, `62f46d3d2`) hands Arrow arrays to the assembler for the sequence, constant and distribution streams. Output bytes do not change. Some cases keep a list fallback, for example a sequence past the signed 64-bit limit.
- GEN-PROVIDERS (row 24p, E2): engine #778 (2026-11-29, `8c47c7465`) adds the composite person, name and email, city-state-ZIP, address and provider groups on `type: provider` columns.
- BUCKET-TOPCODE-NATIVE (A1): engine #854 (2026-11-29, `1fc7787e3`) adds the numeric source domain and the route code `source_type_not_numeric`. No operator is registered yet, so no run changes.
- EXPECT-OFF-ROUTE (S3): engine #855 (2026-11-29, `49cc40e94`) stops a `validators:` block from forcing the pandas route, and validators run through one validation point. The block can still change the route: a job that runs sequential without validators runs full_frame with them.
- DATE-RANGE-SENTINEL (S5a-1a): engine #863 (2026-11-30, `4b1345658`) adds checked Arrow ingestion for source dates. Nothing is wired into a route yet.
- FIT-CODES-TEXT (E): engine #851 (2026-11-30, `8fc9d137b`) makes fit and scan share one digit check and one leading-zero check.
- F25 (row 58, S2a-1c-ii-a0): engine #818 (2026-11-30, `51b09da96`) adds `ScratchArena.remove_tree`. Mount discovery fails closed.
- LARGE-STRING-CAST (UF-S2): engine #864 (2026-11-30, `18016e804`) writes an untouched column that pandas cannot hold unchanged on the unified slice. It replaces engine #856, which engine #860 reverted.
- DECOY-LANG (S4): CLI #446 (2026-11-29, `becb77d7`) lets a project member hold `pipeline.decoy`.
- CLI-REL (row 94, S0a1): CLI #437 (2026-11-30, `cd358639`) adds dependency lock files and a release-locks gate on how jobs use them. Release builds do not install from the locks yet.
- PERF-GUIDE: CLI #451 (2026-11-30, `10e1ad9e`) freezes the benchmark scenarios. CLI #453 (2026-11-30, `90aed60e`) makes the release smoke check remove its private temp root on every platform.

Other merges:

- **Engine #860 (2026-11-29, `10920e460`):** reverts #856 (UF-S2). Its native companion lane had gone red on main with 16 failures. #864 brings the change back.
- **Engine #868 (2026-11-30, `626e25ff2`):** fixes main's red sentry step: #818 added a regex, and a sentry from #824 allows regexes only in `_locator.py`. So `unescape` now decodes octal escapes with a plain character scan.

Merges added to the log on 2026-12-04:
- **CLI #455 (2026-11-30, `46d9a5dc7`):** Roadmap update for 2026-11-30. Docs only.
- **Engine #865 (2026-11-30, `85cb5bd69`):** GEN-STREAM-ALL S1b-A: the 135 locale pairs that may use the pool path come from the certified list, not a hand-written one.
- **Engine #866 (2026-11-30, `e9b8786d8`):** GEN-PROVIDERS E3: `composite_person` can emit `sex` and `age` when a generation group asks for them.
- **Engine #870 (2026-11-30, `5a1ab0107`):** GEN-STREAM-ALL S2a: generated `lookup` columns stream in batches, so the full table is no longer held in memory. Only lookups with the same output on both routes are admitted.
- **Engine #872 (2026-11-30, `5f60b7764`):** RATCHET-BURNDOWN MK-E1: the ratchet follows pure code moves and renames, so a moved finding is not a new exemption.
- **Engine #875 (2026-11-30, `5cb00ec53`):** BUCKET-TOPCODE-NATIVE A2: native scalar entries for `bucketize` and `top_code`, with their config declines. No route calls them yet.

## 2026-11-29 (later): C2b fixed-folder delivery, FPE S2b-core, FREEZE-OUTPUT and FIXED-LIST-NULL closed

Rows closed: FREEZE-OUTPUT (every slice merged; O2 was CLI #403, 2026-11-23) and FIXED-LIST-NULL (engine #781, 2026-11-24). Both were already merged and are now marked in the roadmap. Rows moved:

- CLI delivery (row 61, C2b): CLI #443 (2026-11-29, `f5748cc3`) makes a run into one fixed folder replace its files together or not at all. This covers `--out-dir` and a project whose file targets are absolute paths in one folder. Each output is written beside its target under a hidden stage name, then moved into place under a journal. If a replace fails, every old file comes back and the run exits 3. If the process dies part way, the next run restores the old files first, or refuses a journal it cannot trust.
- FPE-CHECKSUM-NATIVE (S2b-core): engine #859 (2026-11-29, `44bda3388`) adds a native checksum batch path. A known-answer test locks it in both directions. It waits on the next engine release.
- WHEN-READS-SOURCE (S2): engine #783 (2026-11-29, `a380fecfb`) makes a `when:` rule read the original value of every column it names. The row is not closed in the row state yet.
- EXPERIMENTAL-TIER (S1): CLI #441 (2026-11-29, `aab8a15e`) labels `decoy.mask`, `decoy.scan` and three error classes as experimental. No behavior changes.
- PERF-GUIDE (S1a): CLI #440 (2026-11-29, `83602db3`) adds a seeded fixture writer for the benchmark data.

Other merges:

- **CLI #439 (2026-11-29, `f0483eed`):** caps `duckdb` below 2.0 to match the engine pin. The Postgres source loads its extension offline and fails closed on a DuckDB version mismatch.
- **CLI #442 (2026-11-29, `0f91f04d`):** a test proves that plain and chunked runs write equal Parquet and CSV output.
- **CLI #444 and #445 (2026-11-29, `7cd08273` and `19204b9a`):** every config-error route is tested on `.decoy` and its YAML twin. `decoy fmt` and `decoy convert` are added.
- **Engine #861 (2026-11-29, `578cb6be0`):** a test fixture change. The error-text fixture names a declared table as its target. No product change.
- **Engine #856 (2026-11-29, `e7e3e1339`), being reverted:** UF-S2 kept untouched passthrough columns in Arrow. It turned the native companion tests red on main. Engine #860 reverts it, and the change returns on its own branch. Do not count it as shipped.

Merges added to the log on 2026-12-04:
- **CLI #447 (2026-11-29, `75f452473`):** Roadmap update for 2026-11-29. Docs only.
- **CLI #448 (2026-11-29, `67ec90f28`):** CLI-HELP-TRUTH S1: three `decoy run` help texts now say what the code does. For example, `--vault` no longer says it needs an extra.
- **Engine #824 (2026-11-29, `15927fba7`):** LOCATOR-CREDENTIALS E-S1: one recognizer finds passwords and tokens in file locations and URLs. A location shown in an error or log has its credential part redacted.
- **Engine #825 (2026-11-29, `b943fce90`):** PROP-FALLBACK E-F1: `geo_generalize`, targets and the DP import stop falling back without notice. Each refuses with a coded error.
- **Engine #850 (2026-11-29, `b2f349193`):** RATCHET-GROWTH RG-E3: the gate also runs the base branch's ratchet checker, so a change cannot loosen the checker that judges it.
- **Engine #857 (2026-11-29, `3f500786f`):** ENGINE-EXPORT-REMOTE-PATH E1: a default library export no longer leaks a URL, host, query token or user info. A path field keeps its file name only when it is a local path.
- **Engine #858 (2026-11-29, `4b58b443c`):** DuckDB is capped below 2.0, so a fresh install cannot pull an untested major version.

## 2026-11-29: DATE-SHIFT-TYPED S1b-1b, F31-AUDIT AE3, ENGINE-SELECT S1, TEST-SPEED E1 to E2

No row closed. All four are engine merges after the 0.28.5 pin, so each waits on the next engine release. Rows moved:

- DATE-SHIFT-TYPED (S1b-1b): engine #849 (2026-11-29, `866a2217a`) adds a sentry for the source-read boundary. An Arrow-to-pandas read outside the one conversion point now fails the check, however the call is spelled. Existing reads sit in a baseline that can only shrink.
- F31-AUDIT (AE3): engine #809 (2026-11-29, `327b78977`) adds a log filter on every engine handler. An exception in a log record prints as its type label, and a traceback prints file and line only, with no source lines or values. Text built before the log call (an f-string or `str(exc)`) is a known gap, held by an expected-fail test.
- ENGINE-SELECT (S1): engine #834 (2026-11-29, `e17eb1faa`) adds the tools that build and read a measured test impact map. Nothing uses the map yet. The map should let engine t1 run select far fewer tests than the import scan does now.

Other merges:

- **Engine #845 (2026-11-29, `afc27abb0`):** TEST-SPEED E1 to E2. Two slow test files do their setup once. The proof manifest test drops from about 9 minutes to under 1 on the Dell. The auto-chunk output test drops from about 38 minutes to 19.

## 2026-11-28: C2a project delivery, engine main green, spent census row removed

No row closed. Rows moved:

- CLI delivery (row 61, C2a): CLI #435 makes a project run deliver through the engine's strict stage on POSIX. The run stages its output, binds it, swaps `LATEST` and re-points `current` under one lock. A plain run outside a project uses the same delivery sink without the strict route.

Other merges:

- **Engine #789 (2026-11-28, `e37baf5b5`):** F25 G7-1 (row 58). Reading an S3 or GCS table no longer downloads the whole object. Parquet is read one column chunk per ranged request, and CSV streams in 1 MiB ranges. Each ranged read is pinned to the object version seen at open, so a changed object stops the read with `source_changed`. A GCS object stored gzip-compressed is refused. The memory target was not met: peak growth was 683 MiB against a target under 132 MiB, and the rest is logged for V2.
- **Engine #828 (2026-11-28, `8414da35c`):** COLUMN-SHAPE-RULE E5. Scan records each column's value shape, and the starter rules and the strategy catalog read it, so a rule is only suggested where the shape fits.
- **Engine #829 (2026-11-28, `12c7bd2a8`):** PER-COLUMN-ROUTING S0. Moves the chunked oracle step into its own module before per-column routing starts. No behavior change.
- **Engine #803 (2026-11-28, `7910475ed`):** FPE-CHECKSUM-NATIVE S1. Every route and the wrapper now ask one function whether an FPE checksum scheme can run natively. No behavior change: every scheme still declines as before.
- **Engine #837 (2026-11-28, `733342ce9`):** date-range sentinel S4. Text masking redacts a date span that a shift pushes past the calendar, and keeps four-digit years when a shifted span prints.
- **Engine #842 (2026-11-28, `e7e752396`):** date-range sentinel S5b. A plan now refuses fitted date bins that fall outside the sampled year range when it compiles, and every route uses the same live-bin year rule.
- **Engine #805 (2026-11-28, `9ab6058b3`):** PREFLIGHT-ARROW-PROFILE S1b. The bounded profile of a local, S3 or GCS Parquet source, or of a `pa.Table`, is computed from Arrow without pandas. A time value with nanoseconds, or a date outside years 1 to 9999, no longer makes `profile_source` or `estimate_job_capacity` fail on a valid file.
- **Engine #843 (2026-11-28, `550791eff`):** RATCHET-BURNDOWN BD-A0. Docs only. A ledger lists every sentry guard with its helper, current count and target floor, so each burndown slice has a signed target.
- **Engine #846 (2026-11-28):** engine main was red after #812. A validators entry refusal was built with `config_position`, which raises `TypeError` on a config root key (rule S7 from #807). The fix uses `config_root_position` for that one call and adds a regression test.
- **Engine #847 (2026-11-28):** removes the spent platform-census approval row for `_fdtree.py`. An approval row counts once, so the next raise of that cap needs a fresh row. Row 58 adds it. The cap does not change.

Merges added to the log on 2026-12-04:
- **CLI #416 (2026-11-28, `e0a8b6dd0`):** PROP-SHIMS: `decoy report diff` refuses a manifest output entry with no `format` (`target_format_unrecorded`) instead of guessing CSV or Parquet from the file suffix.
- **Engine #807 (2026-11-28, `ecb01f046`):** BUCKET-TOPCODE-NATIVE S1k: array kernel for `bucketize` and `top_code`. Nothing calls it yet.
- **Engine #812 (2026-11-28, `f388ed82e`):** EXPECT-OFF-ROUTE S2: `expect` validators run on the resident route that was chosen.
- **Engine #827 (2026-11-28, `eb6c6a986`):** RUN-STREAM: compressed CSV (gzip, bzip2, xz, zip, tar, zstd) gets the lazy CSV backend, and the run result gains an optional `route.sink`.

## 2026-11-27: six engine slices (TRS S1a, test-flight fix, F06, parquet S1, RG-E2, GEN-STREAM-ALL S1a)

No row closed. Rows moved:

- TEXT-REDACT-RUST-SPLICE (S1a): engine #806 (2026-11-27, `5d768b2c7`) adds the `text_span_splice` Arrow entry to the native companion, with a bound probe.
- TEST-FLIGHT-FIX (bucket_perturb dates): engine #819 (2026-11-27, `046d42950`) sets `date_format` on bucket_perturb text dates in the test flight and reports the error type when a flight fails.
- TEST-FLAKE (F06): engine #836 (2026-11-27, `c981c79ea`) makes the root-relative path test portable, so it passes on the Mac.
- PARQUET-CHUNKED-NULLABLE-INT (S1): engine #833 (2026-11-27, `2ee01100a`) makes chunked nullable-int Parquet output match the full-frame route, with a schema error that carries no values.
- RATCHET-GROWTH (RG-E2): engine #801 (2026-11-27, `564881a3e`) makes each ratchet bound carry a max or a min.
- GEN-STREAM-ALL (S1a): engine #813 (2026-11-27, `9812da814`) adds `pool_take` and makes the batch assembler accept Arrow arrays, the base for streamed generation.

Merges added to the log on 2026-12-04:
- **CLI #423 (2026-11-27, `f81b45256`):** CLI-PAR S1: the CLI test gate runs on pytest-xdist workers, in one parallel pass and one serial pass. Dev only.
- **CLI #429 (2026-11-27, `540a39416`):** DELIV BE0-C0: the language test fixtures use `delivery: strict`, because the engine now refuses `best_effort`. Test only.
- **CLI #432 (2026-11-27, `7bb704f45`):** moves the CLI to engine 0.28.5 (it replaces the 0.28.4 pin).
- **Engine #799 (2026-11-27, `7822182c5`):** DATE-SHIFT-TYPED S1b-1: a source column that pandas cannot hold fails with a coded error that names the table and column and shows no value.
- **Engine #810 (2026-11-27, `b0e2cefda`):** F31-AUDIT AE5: raise messages no longer copy the text of a wrapped exception. They name its type or use the registered reason summary.
- **Engine #811 (2026-11-27, `d1d7453ac`):** F31-AUDIT AE6: the engine canary corpus and a native canary. Both native translators now raise one shared error that shows no value.
- **Engine #830 (2026-11-27, `395c1c662`):** INIT-SCAN-SCAFFOLD E1: a detector list without `regex` is completed with regex, not refused, because regex always runs.
- **Engine #838 (2026-11-27, `c8fdcc6cc`):** DELIV BE0-E: config validation refuses `delivery: best_effort`.
- **Engine #840 (2026-11-27, `c786122fd`):** Engine release 0.28.5.

## 2026-11-30: engine 0.28.6 repin and scan model evidence (CLI)

- **CLI**: the engine repin to 0.28.6 (tag `v0.28.6`, `a17827133`). `requirements-certified.txt` keeps its 70 pins; fingerprint is now `1aa87845...`, a certified row in the engine. `decoy scan` shows model hits in the card, `--show-fields` and `--json`.

## 2026-11-27: engine 0.28.5 repin (CLI)

- **CLI**: the engine repin to 0.28.5 (tag `v0.28.5`, `c786122fd`). `requirements-certified.txt` keeps its 70 pins, `jsonpath-ng` included; fingerprint is now `4a1765c9...`, a certified row in the engine. The empty fixed-width parity test passes with no expected-fail mark.

## 2026-11-27: INIT-SCAN-SCAFFOLD E2, F31-AUDIT AE1a1, GEN-NONFAKER-DRAWS S2

No row closed. Rows moved:

- INIT-SCAN-SCAFFOLD (E2): engine #831 (2026-11-27, `8e4eb23ba`) makes the starter config from the init scan read the model detector hits. It also refuses column headers that look suspect.
- F31-AUDIT (AE1a1): engine #795 (2026-11-27, `8a580c8e8`) makes the safe-text sentry scan every `.const` and `.literal_template` call in every engine module. Before, it only scanned modules that mention SafeText.
- GEN-NONFAKER-DRAWS (S2): engine #797 (2026-11-27, `fd44de88b`) runs `uuid` and string `random_choice` on the sequential and out-of-core routes, and pools `lorem_text`. Its generated values change, so the change ships as a breaking entry in the changelog fragment.

## 2026-11-26: PROP-SURFACE E-S1a, DECOY-LANG S2, delivery C2p, PRE-SCAN-RUN C0, EXPERIMENTAL-TIER S0

No row closed. Rows moved:

- PROP-SURFACE (row 24zj, E-S1a): engine #822 (2026-11-26, `6d6e1aca3`) drops 21 root names that now import from their sub-packages, and removes `TelemetryClient`, `ExecutionEvent` and `event_to_legacy_dict` from the engine surface.
- CLI delivery (row 61, C2p): CLI #420 (2026-11-26, `43e1a070`) writes the `LATEST` run pointer through one module, `io/_pointer.py`, under the engine pointer lock. Windows keeps today's write. A new G-ONE-POINTER sentry stops a second pointer writer. C2a is next, after the engine 0.28.5 release and BE0.
- DECOY-LANG (S2): CLI #419 (2026-11-26, `a0bcd3a3`) reports `.decoy` findings on their source line in JSON and SARIF output. This unblocks S4, S6 and init C5a.
- PRE-SCAN-RUN (C0): CLI #418 (2026-11-26, `0179eb8b`) adds a test-only route manifest and the G-CONFIG-READER sentry, so every run path is proven to execute a pipeline's `pre_scan` block.
- EXPERIMENTAL-TIER (S0): engine #832 (2026-11-26, `f54ad388b`) moves the experimental-export check and tier key into `contracts.stability`, so the CLI census reads one source.

Other merges:

- **Engine #791 (2026-11-26, `3a9ecb2b1`):** EMPTY-LAYOUT-PARITY. An empty fixed-width read now takes its column types from the layout, the same as a non-empty one.
- **Engine #817 (2026-11-26, `843eae66b`):** C6C-I. A test fix: the mixed-hash call site passes table, columns and strategy as keywords.
- **CLI #428 (2026-11-26, `56f51406`):** a test fix. The pytest-timeout sentry no longer fails when the test machine is busy.
- **CLI #415 (2026-11-26, `7455f185`):** roadmap docs only. Adds the engine audit findings and STRUCTURE-REVIEW to 1.x.

Merges added to the log on 2026-12-04:
- **CLI #417 (2026-11-26, `37a363965`):** Roadmap update for 2026-11-25. Docs only.
- **Engine #816 (2026-11-26, `dce2e9a91`):** NONFK-OOM S5: docs, route contract entry and bench hooks for large jobs with no foreign keys. No behavior change.
- **Engine #820 (2026-11-26, `dd41849c6`):** TNR-RECORDS: adds the 2026-11-25 code-quality audit and its remediation register, and retires the old register. Docs only.

## 2026-11-25: CLI-SPLIT report and fit splits, FPE-CHECKSUM-NATIVE S2a

No row closed. Rows moved:

- CLI-SPLIT: CLI #411 (2026-11-25, `d0826aa9`) splits `cli/report.py` into a package. CLI #413 (2026-11-25, `cbee83af`) does the same for `cli/fit.py`. Left: `cli/preflight.py`.
- FPE-CHECKSUM-NATIVE: S2a is engine #815 (2026-11-25, `393f0d47c`): shared check-digit arithmetic in the native crate with known-answer tests.
- PROP-SURFACE (row 24zj): engine #821 (2026-11-25, `0952fbae2`) widens the plan to every name on the engine root. No code change.

Other merges:

- **Engine #814 (2026-11-24, `2b8a47fbe`):** a test fix tied to no row. It counts only the results a b6b run creates.
- **CLI #414 (2026-11-25, `3df9c13a`):** roadmap docs only.

Merges added to the log on 2026-12-04:
- **CLI #405 (2026-11-25, `6a6ad1804`):** corrects finding G7 in the findings register: the cloud connectors already stream. Docs only.

## 2026-11-24: row 24zf DUP-FREEZE closed

- Row 24zf (DUP-FREEZE): CL4 is CLI #406 (2026-11-24): one owner each for the duplicate exit codes and error emitters. With E1, E2, E3, E4 and CL0 to CL5 merged, every surface that freezes at REL-GATE has one owner.

## 2026-11-23: rows 27, 79, 56, NATIVE-MISSING-WARN, NESTED-FREEZE, CSV-WRITE-FAST and FAKER-NATIVE-WIDEN closed

Rows closed (each leaves its group file):

- Row 27 (SCAN-MULTI S1c-cli): S1c.2 is CLI #400 (2026-11-23, `87f87b59`): scan, demo and `decoy.scan()` share one gated scan call. S1c.1 was CLI #166.
- CSV-WRITE-FAST: CLI #397 (2026-11-23) writes Arrow CSV targets with pyarrow in bounded batches. Its one slice.
- FAKER-NATIVE-WIDEN: engine #776 (2026-11-23) runs the name, email, phone and address providers native (plan rev 6 plus A1; S0, S1 and S2 as one artifact). S3 moved to the new item FAKER-POOL-STREAMED-BUILD. The old wait on FAKER-MIGRATE no longer applies. CLI users get it with the next engine release and CLI repin.
- Row 56 (NAME-REMOVAL, CLI half): C3a and C3b are both merged in CLI #389 (2026-11-23).
- NESTED-FREEZE: engine #772 (2026-11-23, `9d7b9675d`) limits the nested `target` path to a closed JSONPath subset, checked at compile time. Its only slice.
- Row 79 (F09, 1.0 part): CLI #390 (2026-11-23) shows the v3 vault header and refuses a tampered vault, on engine 0.28.3. Every 1.0 part is merged. Rotation and remap stay in row 79b (1.2).
- NATIVE-MISSING-WARN: C1 is CLI #384 (2026-11-22): the CLI prints the engine's native fallback notice after a run. E1 was engine #758.

Other merges:

- **Engine #765 (FIT-CODES-TEXT, 2026-11-23):** `decoy fit` keeps zero-padded codes as text. The CLI picks it up with the engine 0.28.4 pin bump.
- **Engine #753 (COLUMN-SHAPE-RULE E3, 2026-11-23):** the column-shape rule for numeric strategies.
- **Engine #762 (COLUMN-SHAPE-RULE E2, 2026-11-23):** slice E2 of the column-shape rule. The row stays open.
- **Engine #768 (FAKER-DEFAULT-POOL, 2026-11-23):** a `faker` column with no `pool_size` takes the default of 10,000 on every route. Its one slice; the row stays in the mask group file with a CLOSED cell until the next close pass.
- **Engine #766 (DELIV E2f, 2026-11-23):** `publish_unit` binds nested and non-Parquet members under a closed stage. Row 61 stays open.
- **Engine #767 (NONFK-OOM S4b, 2026-11-23):** a no-FK full-frame job that cannot fit is refused before it opens an output (exit 5). Left: S4c and S5.
- **Engine #769 (WHEN-READS-SOURCE S1, 2026-11-23):** `source.` and `masked.` prefixes and backtick names in `when:`. S2 is in build.
- **Engine #771, #773 and #779 (2026-11-23):** CI and test fixes tied to no row. #771 runs the sentry gate step in parallel. #773 repairs companion-only test reds and runs the companion tests on pushes to main. #779 fixes a nested-child test after #772.

## 2026-11-22: roadmap catch-up for merges of 2026-11-21 to 2026-11-22

Rows closed (each leaves its group file):

- Row 24s (GEN-CATALOG): GC3 is CLI #373 (`c7ae0008`, 2026-11-21): `decoy list codesets`, `one_of` in the generate type listing.
- Row 24f (QA-FIT-REDACT): C1 is CLI #347 (`4de12ec5`, 2026-11-21): `--numeric-bins` on the plain fit, and the message says what it floors.
- Row 24e (CLI-QA1): DI-C1 is CLI #371 (`09b13b1c`, 2026-11-21): intended fidelity columns are marked, and the same-as-source rate is shown.
- Row 37 (L3a-cli): the evidence record is CLI #309 (`a4f57a67`, 2026-11-21) and the run-result record is CLI #367 (`f6e9904c`, 2026-11-21).
- DATE-SHIFT-FORMAT: CLI #376 (`7579fb81`, 2026-11-21): `decoy validate` hints at `date_format` when it refuses a `date_shift`.
- OUTPUT-METADATA-LEAK: C1 is CLI #375 (`f0e33f57`, 2026-11-21): every CLI Parquet write goes through the engine metadata allow-list.
- ENGINE-THREADS-DEFAULT: engine #729 (`667a5e082`, 2026-11-20), in engine 0.28.2. Plan `E:plan/engine-threads-default`. `run_mask_chunked` keeps `native_threads=1` by default (V2-LOG, owner Q1, recommended answer applied).
- HANDLER-ROW-COUNT: engine #744 (`9c301f518`, 2026-11-21), in engine 0.28.3. Plan `E:plan/handler-row-count`. Gap 2 of the vault data-flow note is closed.
- DOC-DRIFT-ROUTES: engine #755 (`222ea3536`, 2026-11-22): route tables, the cycle note, the byte-estimate rule, the out-of-core pool and the native module docs are corrected. Plan `E:plan/doc-drift-routes`; a route-table sentry is V2-LOG (Q1).
- Row 24zs (F26-RESERVED-NAME, slice E4): engine #756 (`19fbdf503`, 2026-11-22): reserved publication member names are refused (casefolded, suffix-derived names included) before `out.begin`. The list is `fileaccess.RESERVED_MEMBER_NAMES`.
- FREEZE-SURFACE: every slice is merged and signed off. E-DEAD is engine #760 (2026-11-22): `LicenseError`, `LicenseExpiredError`, `FlagPauseSignal`, `get_default_executor` and the `VALIDATION_CODES` re-export are removed (pre-GA, with a Breaking line). C-HIDDEN is CLI #381 (`9770d1cb`, 2026-11-22): the `scan` and `validate` flags and their `--json` shapes are frozen. DOCS is engine #761 (2026-11-22) and this change. Item 7 outcome: the owner did not approve the F22 names on 2026-11-12 (`CommitUncertain`, `LockUnavailable`, `LockTimeout`, `LeafTooLarge`), so F22 adds no public renames. The engine compatibility contract says so below its public renames table, and that table is the single owner of the renames behind rows 16, 56 and 59.

Other merges:

- **Engine 0.28.3 (#759, 2026-11-22):** the release folds COLUMN-SHAPE E1a and E1b, E0, PRE-SCAN-RUN E1, vault v3, the F26 reserved names, DOC-DRIFT-ROUTES, NONFK, DUCKDB2, HANDLER-ROW-COUNT, GEN-WINDOWED, DELIV E2a and NATIVE-MISSING-WARN E1.
- **Engine #748 (`54db2e5f`) and #749 (`7c9012f9`) (PRE-SCAN-RUN E1 and E2, 2026-11-21):** the `pre_scan.on_findings` switch and the pre-scan coverage verdict. The CLI run-start step is not merged.
- **Engine #750 (`03554338`, COLUMN-SHAPE E1a, 2026-11-21) and #751 (`ccf3f454d`, E1b, 2026-11-22):** column shapes are recorded in the profile and the plan. `date_shift` works on typed dates with no declaration and writes a typed output; an integer or naive-timestamp column is refused at compile as `column_shape_mismatch`. The draw-site catalogue is re-pinned.
- **Engine #752 (`713c047d`, ENGINE-ARCH LAYERS-FORBID, 2026-11-21):** a forbidden import-linter contract keeps the policy packages from importing I/O and backends.
- **Engine #754 (CHUNKED-STRUCT S1, 2026-11-22):** struct, list and map passthrough columns work in chunked runs (they raised `TypeError`).
- **Engine #757 (row 61, DELIV E2a, 2026-11-22):** pointer files are replaced durably on publish.
- **Engine #758 (NATIVE-MISSING-WARN E1, `b20578c08`, 2026-11-22):** `native_fallback_code` on the run result through `with_native_notice`; advisory, never fails the run.
- **Engine #746 (`49e5d815`, 2026-11-21):** the native parity tests run in the companion lane.
- **CLI #378 (row 61, DELIV C0, `b65c15e80`, 2026-11-22):** one-folder atomic batch publish with a backup ledger and settle-first cleanup; kept backups give `ATOMIC_ROLLBACK_INCOMPLETE`.
- **CLI #372 (row 63a, C1l, `c31eaee6`, 2026-11-21):** plain `decoy run` hands its sources to the engine lazily.
- **CLI #380 (LINTDEBT-A1, 2026-11-22):** the `lintdebt` step in `gates.sh` blocks new lint debt (owner 2026-11-22).
- **CLI #377 (`7aa69642`, 2026-11-21):** the journey test scopes its home snapshot to the CLI's own paths.

## 2026-11-21: merges of the day

- **Engine #747 (STAMP-IMPORT, `94ec3cb6`):** the release stamp no longer deletes the `UNRELEASED` import from a reason module, so a new unreleased code on a stamped module no longer fails at import. A sentry checks every reason module.
- **Engine #741 (row 79, F09 E1, `152de220`):** vaults are written as v3 with an authenticated, versioned header; v2 vaults open read-only. An older engine cannot open a v3 vault.
- **CLI #365 (row 63, SAMPLE SC1, `1c63fe74`):** the sample run writes into a staged folder and refuses unsafe output names before it writes.
- **Engine #745 (COLUMN-SHAPE-RULE E0, `5bc0227e`):** `bucket_perturb` never writes an unparsed date cell through unmasked.
- **CLI #368 (`0da58741`):** roadmap rows PRE-SCAN-RUN and HANDLER-ROW-COUNT.
- **Engine #684 (row 82, F07 E3b) not merged:** held as a draft until 1.1, because row 82 is a Later row.

## 2026-11-22: engine 0.28.3 repin (CLI)

- **CLI**: the engine repin to 0.28.3 (tag `v0.28.3`, `263e020b9`). `requirements-certified.txt` keeps its 70 pins; fingerprint is now `228ed71e...`, a certified row in the engine.

## 2026-11-21: engine 0.28.2 repin (CLI)

- **CLI**: the engine repin to 0.28.2 (tag `v0.28.2`, engine #740, `2bee0c523`). `requirements-certified.txt` keeps its 70 pins; fingerprint is now `44aaa90f...`, a certified row in the engine.

## 2026-11-21: roadmap catch-up for merges of 2026-11-13 to 2026-11-20

- Row 24zx (MAC-WHEEL-RUNNERS) is closed. Its only slice, E5 of the V1 fix batch, is engine #651 (2026-11-20): a PR that does not touch the native companion no longer waits for a macOS runner. The owner swapped the three required `companion-wheel-macos` checks for `companion-wheel-macos-ok` on 2026-11-20. Row 24zo (CI-SELECT-GAP) shares slice E5 (`engine-gate/verdict` status and the `verify` check) but stays open until the owner adds that status to the required checks. Earlier slices of the same batch: E1 #649 (row 24zp) and E2 #648 (row 24zu).
- Row 24zi (PROP-FALLBACK) stays open. E-F0 is engine #617 (2026-11-20): `text_mask` refuses detector and strategy pairs the engine cannot run, which closed a live leak. Slices E-F1, E-F2, C-F1a and C-F1b are not merged.
- FREEZE-SURFACE: S2 (CLI #343, hidden `decoy demo --ref` and `--rows` removed), S7b (CLI #341, CLI tag census) and the public renames table (engine #730) are merged. Every slice is now merged; the row waits only on a sign-off.
- FREEZE-OUTPUT: O1 (engine #702, 2026-11-19). `when:` compares integers exactly beyond 2**53, and one blank-row rule holds on every route. O2 is not merged.
- DATE-SHIFT-FORMAT: S4a (engine #721, `jitter_days` through one window resolver), S4b (engine #728, `date_format` required with a coded refusal, detected format in the starter) and C1 (CLI #342, `decoy init` writes `date_format`). Left: the engine release and the CLI repin.
- GEN-WINDOWED-BATCH S1 (engine #718, 2026-11-19): batched derive, parse, shift and format for `windowed_date`, same bytes.
- NONFK-OOM S1 (engine #719) and S4a (engine #717): the resident lower bound with its baseline, and the multi-table split decided in `decide_route`.
- OUTPUT-METADATA-LEAK: E0 (engine #692), E1 (engine #700) and E2 (engine #726, 2026-11-20). C1 (CLI targets) is in review.
- Row 74 (F26): E1 (engine #638) and E2a (engine #641), both 2026-11-20.
- Row 24p (GEN-PROVIDERS) E1 (engine #661, 2026-11-20). Row 24n (GEN-REL) slice 1 (engine #523, 2026-11-20). Row 24s (GEN-CATALOG) GC3-E (engine #643, 2026-11-20). Row 24f E2 (engine #732, 2026-11-20).
- Row 24e (CLI-QA1) DI close: E0 (engine #611), E1 (engine #615) and E2 (engine #736). Left: C1 and C2.
- Row 56: C1 (CLI #292), C1b (CLI #293) and C2 (CLI #304) of the retired-name removal. Left: C3.
- DECOY-LANG: the compiler, converter and formatter (CLI #333, 2026-11-20).
- Row 63a E5b (engine #605, 2026-11-16) and row 61 DELIV C1 (CLI #237, 2026-11-13).
- Rows 24zk and 24zl: C-S1a (CLI #312), C-G1 (CLI #318) and E-G1 (engine #688, 2026-11-20).
- QA-BETA S0 (CLI #356), S1a (CLI #358) and S1b (CLI #360), all 2026-11-20. The owner paused the program after S1b.
- Also merged on 2026-11-20: CLI #362 (the baseline ratchet gains owner-approved `approved_growth` rows) and engine #739 (contract checklist wording; docs only).

## 2026-11-20: `decoy.scan()` returns the scan document (FREEZE-SURFACE item 3)

- FREEZE-SURFACE item 3 (audit J2) is done. CLI C1 #354 put `decoy scan` and `decoy demo` behind one shared scan call, `decoy.cli.scanning.scan_descriptors`. C2 ports `decoy.scan()` onto it: it returns the value-free `scan-set/v1` document that `decoy scan --output` writes, with the CLI's input rules (a CSV states `has_header`, `.tsv` is tab-delimited, the default is 10,000 rows). This is a breaking Python API change, owner-approved before GA. A sentry now fails on any other first-party call of `scan_sources`, `scan_set_to_dict` or `profile_columns`, except `decoy init`.

## 2026-11-20: optional ML detectors in scans (row 32a)

- Row 32a (SCAN-ML) is closed. Engine: M0 #396, M1 #405, M5 #508, M4 #512 and M3a #602. CLI: C1 #298 (`decoy models`, the setup step, the model preflight and `decoy doctor` rows), C2a #301 (the run post-scan report and the exit 4 block) and C2b #351 (`decoy scan --detectors`; a model that is not installed is refused before any data is read). The last slice, M3b (classifier suggestions in a starter config), moves to the DECOY-LANG row as S8 (owner 2026-11-20), because the init wizard it was planned onto stopped on 2026-11-19.

## 2026-11-20: run result document and F29 remainder (rows 62 and 66)

- Row 62 (RESULT) is closed. Every slice of plan `result-remainder` is merged. Engine: E2a #535, E-CAP #536, E3a #538, E-OOM #544, E2b #543, E3b #552 and the exit 5 disk code #551, all in engine 0.28.1, which the CLI pins. CLI: C-EXIT #228, C-REASON #229, C-CAP #240, C-DOC1 #336, C-DOC2 #344 and C-DOC3 #350, which adds `--result PATH` to write the run result document.
- Row 66 (F29 remainder) is closed. Its CLI consumer work (C1) is the row 62 CLI work above, all merged, and C0 is engine #367. The F31 hook no longer applies: the owner closed F31 for CLI V1 on 2026-11-12.

## 2026-11-20: freeze slices S5 and S7a (engine)

- `when:` filters reserve `null`, `true`, `false`, `between`, `like`, `ilike`, `matches`, `startswith` and `endswith` as column names, so later grammar can use them (engine #722).
- A tag census classifies every `name/vN` constant in engine source as a frozen format, a derivation label, an internal tag or a declared casting format (engine #723).
- Engine 0.28.1 released (engine #706).

## 2026-11-20: library commands (rows 39 and 40)

- `decoy library list`, `show`, `diff` and `ref` (CLI #215) and `prune`, `clean` and `export` (CLI #219) are merged. Paths print as plain text, never as Rich markup.
- OS lanes: Linux and macOS ran. The Windows lane (`test_clean_with_a_file_held_open_on_windows`) is written and skip-marked; it runs with the Windows chain (row 89 WIN-FEAS).

Moved here from `decoy-platform/docs/backlog/RECENTLY-SHIPPED.md` on 2026-11-05 with the roadmap
([ROADMAP.md](ROADMAP.md)). The platform copy is frozen at that date. Entries below 2026-11-05 are
copied unchanged; paths in them are relative to the repo they name.

Last updated: 2026-11-20 (entries for 2026-10-27 to 2026-10-30 are not filled in here; see the repos'
git logs). Dates are the UTC merge dates from GitHub.

---

## 2026-11-20

- **Roadmap** (rows 24zb and 24b, both closed): row 24zb DATE-SHIFT-UNKEYED. An unkeyed `date_shift` is refused in V1. The engine deletes the MD5 offset path and pins the refusal (engine #612, `57f5d25f1`, 2026-11-16). CLI #346 (`be6e452e`, 2026-11-20) tests that `decoy run`, `decoy run --chunked` and `decoy.mask()` each refuse an unkeyed `date_shift` with `keyed_strategy_requires_secret` and write nothing. Row 24b QA-GATE: `decoy validate` refuses what `run` would refuse. A declared column missing from the source exits 1 at validate (CLI #300, `f7deac1e`, 2026-11-17). `fpe` with no namespace exits 1 at validate (engine #569, `e6eeea105`, 2026-11-13). A statistical column with no usable labels gives `statistical_stats_degenerate` at validate (engine #619, `b3206c042`, 2026-11-17; CLI test in #348, `73b85a43`, 2026-11-20). Remote s3 and gcs sources get a warning at validate, not an open, by design (CLI #300).
- **Roadmap** (row 84, closed): F24 engine half, the full-lifecycle job estimate. Its slices 84-E1 and 84-E2 shipped in engine 0.28.0, and the row closed once the CLI pinned that engine; it now pins 0.28.1. The plan has no CLI change.
- **Roadmap** (row 34, closed): L1b-cli, the local record store. Every slice is merged: L1b.1 shared atomic writer (#85, `c16a5fa`), L1b.2 store core (CLI #205, `16135525`), L1b.3 refs and retention (CLI #206, `f9f6b680`) and L1d library scratch (CLI #214, `b1478867`). Its Windows lane runs with the Windows chain (row 6) after the V1 build.
- **CLI** (CLI #340, stacked on #327): the CLI halves that wait on engine 0.28.1, closing four rows. PROFILE-SAMPLE-LABELS C1: `decoy scan` labels a sampled count (`10,000 of about 28,058 (sample, head)`), lists no key on a sample, and `--json` gains `basis`, `scanned_rows` and `row_count_exact` with `row_count` now the source count; `scan show` labels a sampled saved scan. Row 24zm C1: the `decoy.scan()` docstring says the saved profile is floored. Row 24z Z-C1: `decoy run --post-validate` prints a line for a deterministic `faker` column whose distinct sources merged. Row 24zu: a test pins that `decoy demo` then `decoy report integrity` exits 0.
- **CLI** (CLI #327): the engine repin to 0.28.1 (tag `v0.28.1`, carries 0.28.0). `requirements-certified.txt` has 70 pins (adds `joserfc`, `rfc8785` and `pynacl`) and fingerprint `b61dcfd6...`, which the engine lists as a certified row. Rows 24zp FIT-YEAR-CODING and 24zq NESTED-INIT-REG (engine halves merged) close with the pin. The CLI halves of rows 24zm, 24f, 24z, 24zu and PROFILE-SAMPLE-LABELS follow in a stacked change.
- **Roadmap**: row 32b INIT-WIZARD closed under the owner's 2026-11-19 decision to stop the guided wizard. 1.0 keeps today's `decoy init` (presets, and `decoy init <file>` with `# REVIEW:` comments) plus the engine pieces E3 (engine #407), E1 (engine #653, `56a06f1b3`, 2026-11-19: `column_entry` and `apply_review`) and E2 (engine #654, `40e2bb275`, 2026-11-19: `finding_edits`). E1 and E2 ship in the experimental tier. The rest of `C:plan/init-wizard-v1-rest` is stopped; pipeline authoring moves to DECOY-LANG.

## 2026-11-19

Engine 0.28.0 (tag `v0.28.0`, engine #698, `7dc9e30bd`) was cut at 00:45 UTC. The CLI pins 0.28.3 (CLI #327, then the 0.28.2 and 0.28.3 repins). Engine entries below 0.28.0 marked "after the tag" are in no release yet.

- **Engine** (`fa656aa23`, engine #700; `ce542ffaa`, engine #692, 2026-11-18): OUTPUT-METADATA-LEAK slices E0 and E1 (roadmap row OUTPUT-METADATA-LEAK, partly merged). E0 is the canary matrix across every output route. E1: published Parquet files carry only an allow-list of key/value metadata, through new `output_schema` and `output_table`. Extension-type columns are written as their storage type, except `arrow.uuid`, `arrow.bool8`, `arrow.json` and the pandas period and interval types. E2 (carrier sites) and C1 (CLI) are left.
- **Engine** (`cc0149152`, engine #707): PROFILE-SAMPLE-LABELS slice E0 (partly merged). `ProfileSource.sample_frame(n)` returns n rows unless the source ended. Cloud CSV scans now profile the requested 10,000 rows, so their null counts, distinct counts and profile hash can change.
- **Engine** (`7cf921365`, engine #704), (`208478504`, engine #699) and (`b25e5b71f`, engine #697) with **CLI** (`9a0874df`, CLI #325; `c76b2ca1`, CLI #326): freeze batch slices O3, S1, X0, S4 and S6. O3 (row FREEZE-OUTPUT, partly merged): pass-through `large_string` text narrows to `string` by one width state. S1 and S4 and S6 (row FREEZE-SURFACE, partly merged): the unused strategy base modules are removed; the ambiguous `--source` refusal is `report.source_ambiguous` and the gate and warning code sets are pinned by an exact snapshot; one `decoy._outbound.open_url` opens every CLI request, with fixed schemes and a redirect rule per purpose. X0 (row EXPERIMENTAL-TIER, partly merged): the stability registry with frozen, experimental and internal tiers.
- **Engine** (`4b45bf93f`, engine #701): EW1 (roadmap row 89, partly merged). Every open flag comes from `fileaccess/_osflags.py`, so the engine imports and opens files on Windows.
- **Engine** (`e744abe35`, engine #695; `9e6547298`, engine #696, 2026-11-18): FAKER-MIGRATE slices S1 and S0 (partly merged). S0 records what Faker 40.54.0 changes. S1 is the Faker output lock under 40.23.0.
- **Engine** (`305fd36ed`, engine #709): a test-only fix. The descriptor test counts only descriptors under its own root. No roadmap row.
- **CLI** (`fa242c2c`, CLI #328): UPGRADE-KEY slice UK1a (roadmap row UPGRADE-KEY, partly merged). Trust state, backup pin placeholder, key fingerprints, `keygen --encrypt` and `backup-check`. UK1b to UK1d are left; the real backup key is an owner task due 2026-11-28.
- **CLI** (`0c18778c`, CLI #331): rows 24zv and 24zw (both closed). `decoy report fidelity` prints `column <name>: <metric> goodness-of-fit unavailable (<reason>)` instead of the placeholder line, and the `decoy report vault` help says the vault opens under the mask secret and the seed is not key material.
- **CLI** (`ccc5540a`, CLI #318): PROP-GUARDS slice C-G1 (roadmap row 24zl, partly merged). Each sentry allowlist lives only in its baseline JSON; the sentry list is a glob; `ratchet_check.py` runs on pull requests.
- **CLI** (`8e98a836`, CLI #317, 2026-11-18): DUP-FREEZE slice CL5 (roadmap row 24zf, partly merged). The root crash guard prints an engine `EnvFlagError` through the one error emitter and exits 1.
- **CLI** (`0e8534dc`, CLI #313, 2026-11-18): PROP-SHIMS D6, saved-scan half (roadmap row 24zk, partly merged). `decoy demo` writes `scan-set/v1`, and the saved-scan reader refuses an untagged file with `scan.saved_scan_schema_unsupported`.
- **CLI** (`d8181e0f`, CLI #323, 2026-11-18): the Windows proof lane record `docs/records/2026-11-18-win-lane.md` (roadmap row 6, partly merged).
- **CLI** (`a081902e`, CLI #314, 2026-11-18): `decoy library path` no longer folds a long path across lines off a terminal. No roadmap row.

## 2026-11-18

All engine entries below merged before the 0.28.0 release prep (engine #698) and are in engine 0.28.0 (tag `v0.28.0`).

- **Engine** (`ad36687a6`, engine #658): F33 slices E1a and E1b (roadmap row 72, partly merged). The signed-evidence verifier moves into the engine. C1a, C1b and the release slice are left.
- **Engine** (`6e83a1dcb`, engine #664): F15 slice E2 (roadmap row 80, partly merged). `scan_baseline.sha256` pins the baseline bytes and `on_drift: fail` needs it (`config/scan_baseline_unbound`). E1 was engine #625.
- **Engine** (`2163ae1c8`, engine #668): DI-1b of the DRIFT plan (roadmap row 31, partly merged). The `post_scan.distribution` config block (`warn` only), gate glue and report section.
- **Engine** (`0a804752c`, engine #680): F24 slice 84-E2 (roadmap row 84, all slices merged). The lifecycle estimate covers generate-only and mixed jobs. 84-E1 was engine #635.
- **Engine** (`ff3d3efa0`, engine #681) and (`335c9fb23`, engine #683): F02 slices E1 and E6 (roadmap row 87, partly merged). One retry executor with S3 body resume; remote subset sources through local copies.
- **Engine** (`2b7bc8902`, engine #679) and (`cd45ad64a`, engine #682): F07 slices 82-E2a and 82-E3a (roadmap row 82, partly merged). Both are moves that change no behavior.
- **Engine** (`7fde782f3`, engine #693): F09 slice E0 (roadmap row 79, partly merged). `vault.py` becomes the `vault/` package, bodies unchanged.
- **Engine** (`9a2b3e836`, engine #665): row 24zm slice E1b (partly merged). A plain profile document floors every column the profiler did not flag at 10 rows.
- **Engine** (`584380a06`, engine #649) and (`074e7db9e`, engine #648): row 24zp E1 (all slices merged) and row 24zu E2 (partly merged). Datetime years in a plain fit snapshot are bottom and top coded; residual PII from name-hint-only detectors is graded by source identity.
- **Engine** (`05b5b2817`, engine #652): row 24zq slice E3 (all slices merged). Pure re-export `__init__` files are non-physical by rule.
- **Engine** (`f3c7ff9ab`, engine #645; `c67e60ac2`, engine #655): run warnings and every `QualityWarning` pass the evidence model, so out-of-core FK runs store an evidence record. No roadmap row.
- **Engine** (`bcb086de7`, engine #675; `69f19276d`, engine #674; `2c869dce6`, engine #666; `df8b15584`, engine #677): capped-worker fixes. One capped child env and memory-cap setter with a sentry; a Postgres connect fails as `source_unreachable` through libpq `connect_timeout`; BLAS thread pools stop in the capped child; the d4a perf test starts its worker with the capped env. No roadmap row.
- **Engine** (`73d38b12b`, engine #676): `redact_array` and `truncate_array` take the vectorized path for `large_string` input (plan row 24zy LARGE-STRING-FAST, which is not in the roadmap tables). `3ccde0bcf` (engine #669) splits `batch.rs` and `text_redact.rs` into submodules with no change in logic. `c4ee4d7bd` (engine #659) keeps the changelog link footer out of the 0.1.0 pin.

## 2026-11-17

- **Engine** (`80c1c9daf`, engine #622): F22 slice b2 (roadmap row 59, partly merged). `publish_unit` writes the vault first and binds the unit only after the vault is durable. W1 (Windows arm) is left.
- **Engine** (`e701c2826`, engine #639): SCAN-ML-MD M-2a2 (roadmap row 32c, partly merged). One not-installed message for a missing NER model on every surface, and the resolved NER model in the resume fingerprint. Earlier slices: M-1 (engine #616) and M-2a1 (engine #630). M-2a3, M-2b and M-3 are left.
- **CLI** (`d564f00f`, CLI #298): SCAN-ML C1 (roadmap row 32a, partly merged). `decoy models list`, `decoy models install ner`, a `models` step in `decoy setup`, the model-availability preflight in the shared gate and three `decoy doctor` rows. C2a is open as CLI #301.
- **Engine** (`a50dc56ce`, engine #633): F10 slice 78-E2 (roadmap row 78, partly merged). The synthetic probe and an optional `probe` field in `lock/v1`. 78-E1 was engine #618. The CLI slice 78-C1 waits on the engine release and repin.
- **Engine** (`50cc74827`, engine #631): F16 slice E2a (roadmap row 81, partly merged). The `policy` block models, selector grammar, 5-level precedence and `expand_policy`. Nothing calls it until E3.
- **Engine** (`2d01b91af`, engine #636): F07 slice 82-E1a (roadmap row 82, partly merged). The nested handler moved to `nested/_handler.py`; no handler line changed.
- **Engine** (`dd199b914`, engine #632): fit unflagged values slice E1 (roadmap row 24f, partly merged). A plain `decoy fit` snapshot floors every column the profiler did not flag at 10 rows, and is `distribution-snapshot/v2`. E0 was engine #609. C1 is left.
- **Engine** (`d3a160441`, engine #637): a one-time pre-GA exception that lets the release pin and the append-only reason check accept the corrected `rules` of eight connector reason codes. No roadmap row. Engine #634 (`f8eeec7c0`) repaired stale test fixtures after #624 and #630 in the same red-main fix.
- **Engine** (`db018471a`, engine #628) and (`80c381b5c`, engine #621): DUP-GUARDS slices G-E3 and G-E4 (roadmap row 24ze, partly merged). Draw-site call sites are keyed by function, not line, and release prep writes the DP certified rows.
- **Engine** (`98f281d6d`, engine #627): ENGINE-DOCS-TRUTH slice A-E1 (roadmap row 24za, closed). `docs/strategies.md` has a section for every mask strategy, and the keyed text names `mask_key`, not `job_seed`.
- **Engine** (`9df5582b2`, engine #620): FAKER-POOL-DISTINCT slice Z-E1 (roadmap row 24z, partly merged). `--post-validate` reports faker collisions per column. Z-C1 (CLI text) is left.
- **CLI** (`55cd4a05`, CLI #299; `419572a2`, CLI #302): GEN-CATALOG slices GC1 and GC2 (roadmap row 24s, partly merged). `decoy list generate-types` and `faker-types`, and six industry generate starter templates. GC3-E is open as engine #643.
- **CLI** (`7dcd32c5`, CLI #210; `b1478867`, CLI #214; 2026-11-16): LIB slices L1c.2 and L1d (roadmap rows 35 and 34, both closed). Earlier on 2026-11-15: L1b.3 (CLI #206, `f9f6b680`) and L1c.1 (CLI #209, `36d83877`). CLI #215 and #219 (L4a, L4b) are open.
- **CLI** (CLI #306, #307): CLI V1 journey and QA checklist exit column (roadmap rows 75 and 92a). `docs/qa/cli-v1-journey.md` holds twelve steps, CJ-01 to CJ-12, each with one e2e test and an exit code read from the document. CJ-12 stays an expected failure until row 61. Every one of the 204 checklist checks now names its exit code per command, and a sentry fails on a wrong cell count, an unknown code, a broken id sequence or a fixture value in a check cell.
- **Engine** (`68a0c1a47`, engine #626) and **CLI** (CLI #305): WF-R tombstones (roadmap row 17, closed). The three `WORKFLOW_*` reasons keep resolving and carry `deprecated_in=UNRELEASED` with a live replacement. Two explain-topic tests keep the old guide pointer and the workflow codes out of `decoy explain`.

## 2026-11-16

- **Engine** (`733a9e62a`, engine #607): F22 slice b1 (roadmap row 59, partly merged). Vault leaves are adopted durably and only the vault module issues a `VaultCommit`.
- **Engine** (`986793c27`, engine #558): F22 slice c2 (roadmap row 59, partly merged). The isolated subprocess route publishes through `publish_unit`, all-or-none. B1 and B2 (vault before output) and W1 (Windows arm) are left.
- **Engine** (`00e19eb10`, engine #604): RUN-STREAM E5a (roadmap row 63a, in progress). A lazy Parquet table with no sink reaches the collector lane, the collector spills under scoped engine scratch, and `bounded_admission` is the one bounded-route composition. E5b, C1l, C1a, C1b, C2 and M1 are left.
- **CLI** (`b272beb8`, CLI #255): CONFIG-EXPLICIT C1 (roadmap row 22, closed). Every CLI reader asks the engine to check source columns against the declared tables before it reads a data row, and a new sentry keeps new readers on that choke point.
- **Engine** (`9c666d6a1`, engine #603): F23 slice E2 (roadmap row 85, in progress). The `decoy-resume-run/v1` and `decoy-resume-table/v1` store records and `plan_resume`. The CLI slices wait on the engine release and repin.
- **Engine** (`b3117d5b3`, engine #599): REL-GATE slice RG-F1 (roadmap row 93, partly merged). `docs/frozen-surfaces.md` maps each frozen engine surface to its code and pinning test, a sentry checks it, and the `PipelineConfig` and `RunResult` JSON schemas are snapshotted.
- **Engine** (`4157ead6`, engine #541): F22 slice c1b (roadmap row 59, partly merged). Every route publishes through one all-or-none `publish_unit`, with reconcile and restart recovery. Slice c2 followed (engine #558).
- **Engine** (`2cce9c40`, engine #602): SCAN-ML M3a (roadmap row 32a, partly merged). Classifier and NER hits go into the pre-scan record. M3b waits on INIT-WIZARD E1.
- **Engine** (`368b3157`, engine #601): RUN-STREAM E5 (roadmap row 63a, in progress). A plain `auto` run reads lazy inputs whole when routing cannot stream them.
- **Engine** (`bcec31f7`, engine #522): F25 protected scratch stack (roadmap row 58, left open), merged as one unit. Engine #500, #502, #505, #507, #509, #513, #516 and #518 were closed into it.
- **Engine** (`12c2b8c3`, engine #532): F22 slice c1a (roadmap row 59, partly merged). The sink state table, and the write half split out.
- **CLI** (`39e60d26`, CLI #285): roadmap date fixes. **CLI** (`d27807b7`, CLI #284): post-1.0 plan, every V2 item classed 1.x or 2.0.
- **Engine** (`32ab8044`, engine #512): SCAN-ML M4 (roadmap row 32a, partly merged). Model findings join the post-scan. The post-scan report is now `post-scan-integrity/v3` (owner ruling 2026-11-16); the verdict reader still accepts v2. M3 is not on main yet.
- **Engine** (`dde37ca4`, engine #521): F22 slice A3 (roadmap row 59, partly merged). `publish_unit` judges and binds a publication unit under the destination lock.
- **Engine** (`1c8e413c`, engine #496): F22 slice A2 (roadmap row 59, partly merged). The v1 publication descriptor codec and receipt types.

## 2026-11-15

- **CLI** (`074e6256`, CLI #281): MAC-V1b (roadmap row 90, partly merged). The signer writes `.sshsig` sidecars with `ssh-keygen -Y sign` and checks the pinned key forms in `install.sh`. MAC-V1a, the verifier that stock macOS runs, is still open.
- **CLI** (`6a3adca5`, CLI #278): `decoy scan diff --strict` exits 4 on drift, the same code `decoy ci check` returns (REL-GATE plan Q8 (a), row 93). The flag is unreleased, so this sets the code.
- **CLI** (`06cf2cd7`, CLI #280): proportionality audit rows 24zi to 24zl added to the roadmap (not started). The 2026-11-15 audit report is in `docs/records/`.
- **CLI** (`d36ba1e4`, CLI #279): REL-WEB RW-C2a (roadmap row 91, partly merged). The update host moves to trydecoy.com, and pinned bundles resolve from GitHub releases under `DECOY_BUNDLE_BASE`.
- **Engine** (`a7f278eb`, engine #489): F22 slice A1b (roadmap row 59, partly merged). Publication units publish durably under a lock.
- **CLI** (`5f642e0f`, CLI #275): REL-GATE slice RG-R (row 93, partly merged). Release-readiness template and `scripts/release/readiness_check.py`. `--release` stays red until counsel confirms the licensor name.
- **CLI** (`de4cdeea`, CLI #277): REL-GATE slice RG-S (row 93, partly merged). `packaging_tools.candidate` writes `SHA256SUMS` and `candidate.json`, and `smoke_install.py` smokes a signed candidate on the host.
- **CLI** (`73482905`, CLI #276): REL-GATE slice RG-L, CLI half (row 93). Versioning policy rewritten; FSL-1.1-ALv2 in the license and install wording.
- **Engine** (`72ff5089`, engine #600): REL-GATE slice RG-L, engine half (row 93). The README says the engine ships inside the CLI bundle in V1.
- **CLI** (`e716f445`, CLI #274): REL-GATE slice RG-F3 (row 93, partly merged). `scripts/release/launch_pin_check.py` checks the engine pin against the engine tag.
- **CLI** (`4db0ec88`, CLI #273): REL-GATE slice RG-F2, CLI half (row 93, partly merged). Frozen-surface map and `--json` shape snapshots.
- **CLI** (`4f5887f3`, CLI #272): REL-WEB RW-C1 (roadmap row 91, partly merged). The update check sends a fixed header set and follows no redirect.
- **CLI** (`a2db34d9`, CLI #270): REL-GATE slice RG-X (row 93, in progress). `run --all` and `decoy ci` now use one exit-code order, 5, 3, 1, 6, 4, 2, 0, from `decoy.cli.exit_codes`; `run --all` keeps a child's exit 6. A crash still exits 1, now under a named constant, and the README and `decoy explain exit-codes` list 130 for Ctrl-C. A sentry keeps both docs in step with the code.
- **CLI** (`1825e45a`, CLI #269): CLI-QA-CHECKLIST (roadmap row 92a, now done). `docs/qa/cli-v1-checklist.md` lists each V1 CLI promise and its check by feature group, with a run template for the dated record. It is used after the V1 build, one complete group at a time; it has not been run yet.

## 2026-11-14

- **CLI** (`0d8f5b91`, CLI #253): PROJECT-LAYOUT P9 (roadmap row 24t, still partly merged). Side files and reports follow the run folder. P10 is in review as CLI #256.
- **CLI** (`ba7cdc7c`, CLI #252): SUB-RUN C1 (roadmap row 57, now closed). `decoy run` applies the subset block, and `--no-subset` turns it off.
- **CLI** (`49dac61a`, CLI #254): DUP-DEFECTS C1 (roadmap row 24zd, now closed). End-to-end tests prove the duplicated-logic fixes through the CLI.
- **CLI** (`1828b808`, CLI #250): PROJECT-LAYOUT P7 (roadmap row 24t). `decoy init` writes pipelines into the project, with paths relative to the YAML.
- **CLI** (`8477b345`, CLI #248): PROJECT-LAYOUT P8 (roadmap row 24t, still partly merged). `decoy run` with no argument runs the project's one pipeline; `decoy run --all` runs every pipeline in its own process and exits with the most serious child exit code.
- **CLI** (`f876137f`, CLI #246): DUP-FREEZE CL3 (roadmap row 24zf, partly merged). One config loader, one exception-to-exit-code map and one secret-ref rule.
- **CLI** (`41986152`, CLI #245): repin to engine 0.24.0. A vault is created only under its writer lock, a failed run removes only the vault it created, and layout refusals come before vault and source checks.
- **Engine** (`e5114b17`, engine #585): POSTSCAN-STREAM PS-11 (roadmap row 60, partly merged). Loader and transformed baselines are teed on the sequential route. It ships in the next engine release.
- **Engine** (`f298104e`, engine #584): LOADER-DROP (roadmap row 24zg, added and closed). A run refuses a declared table the plan would drop: `config/loader_table_undeclared` before any read, `config/declared_table_dropped` after the plan is built. It ships in the next engine release.
- **Engine** (`07763ff5`, engine #579): POSTSCAN-STREAM part PS-10 (roadmap row 60, still partly merged). Staged output is checked before commit on streamed routes. PS-11 merged later the same day (engine #585).
- **Engine** (`a43bdaa8`, engine #578): PS-9. An isolated post-scan block reports outcome `blocked`.
- **Engine** (`81dbfe00`, engine #570): PS-8. The post-scan gate runs on every no-sink route.
- **Engine** (`b1254eb1`, engine #581): DUP-FREEZE E1 (roadmap row 24zf, partly merged). One canonical JSON owner for digests and fingerprints. It ships in the next engine release.
- **Engine** (`8a77c8b6`, engine #580): DUP-FREEZE E3. One flag registry with two spelling sets.
- **Engine** (`61aa9d8e`, engine #577): DUP-FREEZE E4. One NER mismatch raise and one generated-at shape.
- **Engine** (`5aeda26f`, tag `v0.24.0`, engine #576): engine release 0.24.0. The CLI repin is CLI #245 (open).
- **Engine** (engine #563 `85d99c75`, #564 `de22841d`, #565 `63beef10`, 2026-11-13): DUP-DEFECTS E1 to E3 (roadmap row 24zd, now partly merged). One snapshot parse helper, one missing-cell rule for derived and formula, one text-type predicate for the chunked guard. All three are in 0.24.0.
- **CLI** (`af9b07fc`, #243): DUP-FREEZE CL2. One env flag rule and one JSON document writer.
- **CLI** (`50da81e6`, #244): DUP-FREEZE CL1. One error emitter and one `--json` error shape. CL0 (#242, `1f36e1ed`) merged 2026-11-13; CL3 is in review as #246.

## 2026-11-13

- **Engine** (`8c9c1162`, engine #562): F23 resume part E1 (roadmap row 85, now partly merged). Resume run fingerprint, `binding_digest`, the HMAC key check and the `decoy/resume_*` reason codes. Nothing calls it yet; it ships in the next engine release.
- **Engine** (`c86ca58d`, engine #559): B-6 vault core (roadmap row 12, now done). HKDF key derivation, scoped tokens and exclusive publish of the vault file. Pre-GA hard cut: no reader for old vaults. It merged after the `v0.23.0` tag, so it ships in the next engine release. The CLI handles `vault_exists` and `TokenVaultWriter.derivation_scope` at its next repin.
- **Engine** (`dac26109`, engine #548): POSTSCAN-STREAM part PS-7 (roadmap row 60). The post-scan gate core and its applies predicate.
- **Engine** (`efedebc0`, engine #560): perf test fix. The reorder memory tests pass the config to `run_fk_out_of_core`.
- **Engine** (`a2b2d77f`, engine #556, tag `v0.23.0`): engine release 0.23.0. The licence is FSL-1.1-ALv2 from this release. The CLI repin is CLI #233.
- **CLI** (`7850e217`, #233): repin to engine 0.23.0. The CLI now pins `decoy-engine==0.23.0`. Roadmap row 71 needs no further repin; row 67 (F34 E3 and its release) is done.
- **Engine** (`13778a0d`, engine #549): CLI-CLOUD part EC2a (roadmap row 64), merged 2026-11-12 and in 0.23.0. One S3 put path and SDK floors.
- **CLI** (`16135525`, #205): LIB part L1b.2 (roadmap row 34). The local record store core. L1b.3 remains.
- **CLI** (`048068a6`, #232): V2 rows VAULT-STREAM and TOKENIZE-CHUNKED added to `docs/roadmap/out-of-scope.md` (now in `docs/roadmap/post-1.0-plan.md`, as 1.x minor).

## 2026-11-12

- **Engine** (`7a0547ee`, engine #547): SAMPLE part SE2 (roadmap row 63, still partly merged). The sample stage runs inside the subset stage.
- **CLI** (`52a2399b`, #226): PROJECT-LAYOUT part P5 (roadmap row 24t, still open). Every command takes a pipeline name in place of its config path. P6 to P10 remain.
- **CLI** (`ae58f682`, #225): SAMPLE part SC0 (roadmap row 63). `decoy run --rows` refuses a run with quarantine on, and the quarantine path is passed to the engine explicitly.
- **CLI** (`62798427`, #224): CLI-QA1 part C3b (roadmap row 24e). `decoy validate` checks output targets. This is the last slice of `plan/cli-qa1`; the row stays open for its distribution-integrity QA items.
- **CLI** (`cf20450a`, #223): DELIV part CR (roadmap row 61). `decoy run --chunked` refuses `post_scan.integrity: true` with exit 1 instead of skipping the check.
- **CLI** (`8144c9e6`, #213): PROJECT-LAYOUT part P4 (roadmap row 24t). `validate`, `ci check` and `run` refuse an escaping or invalid output location before any source row is read; `--out-dir` is added.
- **Engine** (`c38f17cd`, engine #525): POSTSCAN-STREAM part PS-5 (roadmap row 60). Exact per-column facts for the post-scan column suite, computed over batches.
- **Engine** (`a8c6af73`, engine #519): DELIV part E1a (roadmap row 61). The delivery config and the pure `plan_delivery` decision.
- **Engine** (`105291d8`, engine #517): POSTSCAN-STREAM part PS-1 (roadmap row 60). Key facts and batch inputs for the streamed post-scan.
- **Engine** (`12bd94bf`, engine #515): SUB-RUN part E1 (roadmap row 57). Typed subset requests and one input seam.
- **Engine** (`426e6d05`, engine #491): CI-E2a (roadmap row 3). PR and nightly triggers are back for the lanes the self-hosted gate does not cover: certified-profile, DP and determinism on every PR; the full hosted suite, testflight and security nightly on main. `ci/required-jobs.toml` and `ci/unlaned.toml` say which job owns each test marker, and a lane sentry fails on a marker with no lane, a missing required job, or a PR workflow that cannot cancel its stale runs. One JUnit totals reader and one "the suite really ran" guard (`scripts/dev/junit_ran.py`). The substrate-matrix workflow is gone. Record: `E:docs/records/2026-11-12-ci-e2a-build.md`. Left: E2b, the merge-tier verifier.
- **Roadmap closures** (checked 2026-11-12 on engine main `426e6d05` and CLI main `e642d69`; every commit below is an ancestor of that main):
  - Row 24a VALUE-FREE-ERRORS, V1 slices: A1 and A2 engine #412 `bf15cd99` (2026-11-08), B1 engine #417 `38517493` (2026-11-09), A3 CLI #187 `ed39bb7d` (2026-11-11), B2 CLI #195 `68f90d0d` (2026-11-11). Both engine commits are in engine v0.22.0, which the CLI pins. B3 is V2 corrective.
  - Row 33 L1a-engine: L0.1 engine #403 `45553d7e` (2026-11-08), L0.2 engine #411 `942dae2d` (2026-11-08), L1a engine #444 `35370165` (2026-11-10); all in engine v0.20.0 and later. The CLI halves are row 34.
  - Row 5c CLI-MAC-TESTS: S1 CLI #110 `ec209ec6`, S2 CLI #112 `91d191b9`, bash 3.2 `gates.sh` CLI #115 `834ab996` (sentry `tests/sentry/test_bash32_compat.py`, no `mapfile` left in `scripts/`), last Mac failure CLI #118 `12fc2e62`, all 2026-11-08; engine mypy on macOS engine #404 `09376f24`. The last Mac full run (3108 passed, 0 failed) was on `12fc2e6`; none since.

## 2026-11-11

- **CLI** (`ac0cb686`, #204): F13 slice 5-v1, CLI half (roadmap row 73, now closed). One test, `tests/sentry/test_mask_secret_ref_shape.py::test_vault_ref_is_refused_without_echo`, runs `run`, `tokenize`, `unmask`, `report vault` and `decoy.mask()` with valid inputs and a `vault://` mask-secret reference carrying a canary path. Each refuses with `secret_provider_unknown` and the constant text in console, `--json` and `--verbose` modes, the canary appears in no output, and no file under the test directory changes. No logic changed. Closeout record `docs/records/2026-11-11-f13-5v1-closeout.md`: the six CLI F13 test modules, 192 passed on the Mac at engine 0.22.0.
- **Engine** (`c96e2855`, engine #487): F13 slice 5-v1, engine half (roadmap row 73). `docs/security/secret-providers.md` gains a Consumers section: every CLI keyed surface takes its secret from exactly one place and admits it once; `file:` first, `env:` for CI, `vault://` refused with constant text (direct adapters are row 83); platform provider injection is parked with Platform V1. Docs only.
- **Engine** (`0651d215`, engine #486): tooling. A main push skips the self-hosted gate only when its tree hash equals the head tree of a recent green owner dispatch of the gate in `full` mode with both shards passed (`scripts/dev/gate_tree_proof.py`, a hosted `tree-proof` job). Any other case, or a failed lookup, runs the gate as before. Manual dispatch takes `mode: baseline|full`. CI only.
- **CLI** (`a4109afe`, #200): PROJECT-LAYOUT part P3 (roadmap row 24t, still open). In a project with a `decoy.yaml` marker, `decoy run --evidence-out` records pipeline, source and output paths relative to the project root and adds `path_base: "project"`; paths outside the project, and every path without a marker, stay absolute. Sources are fingerprinted at the file the run read and outputs at the placed file in the run folder. `decoy report verify` and `decoy ci check` read manifests through one reader: a project manifest resolves from `report verify --project` or the marker above the manifest, never from `DECOY_PROJECT` or the working directory, and every stored path goes through one resolver, `resolve_manifest_path`, held by the AST sentry G-ONE-MANIFEST-PATH (with a registered allowlist for entries forwarded to helpers). A path that leaves the project, a manifest bound to another project, or a manifest with the wrong `schema_version`, `path_base` or field types is refused, naming the field but not its value. `report diff` now reads output formats from the resolved path. Logged to V2 under the V1 bar: V1-1 provenance (a manifest copied to the same relative place in another project binds to that project's files, since the marker has no project id). Next: P4 to P10; the engine slices E1 and E2 merged on 2026-11-09 (engine #423, #426).
- **Engine** (`a0338ea7`, engine #480): LAYOUT part E3 (roadmap row 7). An import-linter layer contract for the engine (`.importlinter`, 6 tiers, 42 measured ignores) and its sentry, run only in `.venv-layers` through a new `gates.sh` layers step and a layers-gate CI job. import-linter is a separate `layers` extra, so the certified install is unchanged.
- **CLI** (`f1f9a58e`, #199): LAYOUT part C3 (roadmap row 7, now closed). The CLI import-layer contract (7 tiers, 18 measured ignores, the flat `src/decoy/cli/` placed as one unit) and its sentry, with the same `.venv-layers` gate step and CI job; `requirements-dev.lock` gains import-linter 2.15. All six LAYOUT parts (E1 to E3, C1 to C3) are in.
- **CLI** (`6eb2080b`, #197): PROJECT-LAYOUT link fix (roadmap row 24t). The link to the last clean run is now `out/<name>/current`; the `LATEST` file is unchanged. `latest` collided with `LATEST` on case-insensitive filesystems (the macOS and Windows defaults), so on macOS the link was never made. A test that runs on every OS checks that no two names in the pipeline folder fold to the same name.
- **CLI** (`7d3ed44d`, #196): LAYOUT part C2 (roadmap row 7). CLI files under `src/`, `scripts/` and `packaging_tools/` are capped at 800 lines, with `report.py`, `scan.py`, `preflight.py` and `fit.py` exact and shrink-only; packages are capped at 25 modules, with `src/decoy/cli/` frozen at 30. The engine's E2 helpers are vendored and sha-pinned, the baseline ratchet checks a numeric `max`, and the sentry manifest walks nested folders. Tests only. Engine E3 (import layers) is next.
- **CLI** (`68f90d0d`, #195): VALUE-FREE-ERRORS part B2 (roadmap row 24a). CLI `re` validators anchor with `\Z` instead of `$`, so a trailing newline no longer passes, and a shrink-only ratchet holds `raise ... from None` inside an `except` block at its 37 sites. The scan is the engine's vendored `_defect_scan.py`. B3 (V2 corrective) waits for LAYOUT E3 and C3.
- **Engine** (`6e2e57bd`, engine #478): GEN-STRICT part D (roadmap row 24k, now closed). The generation sections of `docs/strategies.md`: a per-type option table that a test checks against `generate_option_catalog()`, which now lists `derived_aggregate`'s `op` and `column` as required (checked at plan compile, `required_at_plan`); the six missing-reference codes; and the memory floor with the `decoy validate` commands that check it. The editor schema allows `pooled` only on `faker`. The catalog and schema views moved to `config/_generate_option_catalog.py`. Not yet in a tagged engine release.
- **CLI** (`3f954118`, #193): PROJECT-LAYOUT part P2b (roadmap row 24t). `decoy run` and `decoy tokenize` write relative outputs into `out/<name>/<run-id>/` and move `latest` only after a clean run. The project marker and `latest` are read through one small-file reader that refuses symlinks, FIFOs and files swapped between check and open. Engine E2, then P3 to P10, remain.
- **Engine** (`66d0f879`, engine #479): LAYOUT part E2 (roadmap row 7). A package fan-out census: at most 25 modules per directory, with six oversize directories frozen at their count and shrink-only, one shared size and fan-out ratchet, and a numeric `max` in the baseline ratchet. Tests only. CLI C2 (the CLI census) is next.
- **Engine** (`82d00f4e`, engine #477): GEN-TYPES part E2 (roadmap row 24q). Generate columns take an `output_type`. Not yet in a tagged engine release.
- **CLI** (`475dfd30`, #192): QA-FK-FANOUT part C1 (roadmap row 24h, now closed). `decoy fit --fanout COLUMN` records per-key child counts in the snapshot, so a `reference` column with `distribution: fitted` keeps the source's fan-out shape. `--fanout` with `--epsilon` is refused before any read; success lines carry counts only.
- **CLI** (`b13f58bb`, #190): GEN-STRICT part C2 (roadmap row 24k). A generated table too large for memory exits 5 at `decoy validate` and before `decoy run` writes anything. Engine D (#478) is the row's last slice.
- **CLI** (`ed39bb7d`, #187): VALUE-FREE-ERRORS part A3 (roadmap row 24a). Every command that validates a pipeline config routes its errors through the engine's value-free parse: messages carry names and locations, never submitted values. B1 to B3 remain.
- **CLI** (`aa05799d`, #189): GEN-CLI part C3 (roadmap row 24o, now closed). Help panels with a sentry, `validate compile --explain` for generate tables, and explain topics `generation`, `transforms`, `pipeline` and `yaml`.
- **CLI** (`d0e8ba53`, #188): GEN-STRICT part C1 (roadmap row 24k). Tests hold `decoy validate` and `decoy run`'s pre-run gate to the engine's per-type generate-option checks: a typo, a negative or all-zero weight, an unknown faker type or locale, a bad formula and the other QA inputs fail `validate` with exit 1 and a code, and `run` stops at its gate before writing. No option value reaches the output. `decoy schema` closes every generate type.
- **CLI** (`3800e0ed`, #186): GEN-COND-CAP part C1 (roadmap row 24w, now closed). `decoy fit --joint-max-cells N` (default 25, at most 1000; without `--include-values` a raised cap works only on pairs of plain categorical columns). `fit` prints one `warning:` line per truncated pair on stderr and `--json` gains `warnings`; the run summary names the generation fallback. Names and counts only.
- **CLI** (`7e29f5fe`, #182): GEN-CLI part C2 (roadmap row 24o). `decoy run --rows N` previews a generate pipeline and writes nothing, `decoy init -o -` writes to stdout, and `decoy init <csv> --preset generate` writes a snapshot and config pair published together.
- **CLI** (`03b3dd2d`, #185): pytest-timeout in the `dev` extra with a 300 s per-test default, so a hung test fails with a stack dump instead of stalling a suite. No roadmap row.
- **CLI** (`990199ef`, #184): repin to `decoy-engine==0.22.0` (`v0.22.0`), with the certified DP stack moved to row `d5898d1f`. `validate` and `run` now refuse generate columns with unknown faker types or locales and formulas the runtime cannot evaluate (GEN-STRICT E2); `decoy fit` profiles every row it fits on in seconds.

## 2026-11-10

- **CLI** (`581844b6`, #183): LAYOUT part C1 (roadmap row 7). The CLI "Where Things Go" map in CODEMAP.md (five columns, 27 rows) and the path guard `tests/sentry/layout/test_codemap_paths.py`, which fails when a listed path does not exist.
- **Engine** (`8a9b5f00`, engine #471): CONFIG-EXPLICIT part E2c (roadmap row 22). `run_pipeline` and the other source readers refuse a source column or table the config does not declare, before any data row is read. Breaking pre-GA, no shim. Merged after the `v0.22.0` tag, so it ships with the next release.
- **CLI** (`3b44dbbb`, #180): PROJECT-LAYOUT part P1b (roadmap row 24t). The one project-root finder (`decoy.yaml` marker, `kind: decoy-project/v1`), pipeline names, claims, run ids and run folders, `out/.gitignore` and the `layout.*` codes. No command uses them yet.
- **CLI** (`6fafa5cd`, #181): CLI-QA1 part C1 (roadmap row 24e). No-profile compiles carry the config's relationships, so `validate compile` orders parents first and reports a relationship it cannot resolve; in `decoy validate`, a `capacity.plan_uncompilable` row that repeats a compile error becomes a warning.
- **CLI** (`ccddb1f6`, #179): RUN-SPLIT (roadmap row 95, now closed). `src/decoy/cli/run.py` (1737 lines) becomes the package `src/decoy/cli/run/`; behavior and help text unchanged. Owner-approved one-off split.
- **Engine** (`98670941`, engine #472): engine `v0.22.0` release prep and tag, same steps as 0.21.0 (#466). Folds five fragments (one breaking: GEN-STRICT E2) and adds two certified DP rows; registry pin unchanged at 1.22.0. Carries #465, #467, #468, #469 and #470. The CLI pins it since CLI #184 (`990199ef`).
- **Engine** (`45533490`, engine #467): GEN-TYPES part E1 (roadmap row 24q). New generate types `constant` and `distribution` (the `uniform` family only, from a new `dist` RNG family); the other families are refused at compile with `generate_option_value_unknown` and move to E1b.
- **Engine** (`bbc96dc8`, engine #470): QA-FK-FANOUT part D (roadmap row 24h). `docs/strategies.md` documents fitted reference fan-out and every refusal code. Docs only.
- **Engine** (`59a9b8f3`, engine #469): GEN-COND-CAP follow-up (roadmap row 24w). `MAX_CONTINGENCY_TOP_K` is exported from `decoy_engine.quality` for the CLI.
- **CLI** (`c9f97494`, #175): FIT-ROWS (roadmap row 24x, now closed). `decoy fit` reads at most `fit.max_rows` (default 1,000,000) or `--rows N`; a larger file is fitted on a seeded sample from the whole file and the summary says `fitted on N of M rows`. DP mode never samples, and `--rows` with `--epsilon` is refused.
- **CLI** (`cf4df70d`, #173): GEN-FIT-SHAPE part C1 (roadmap row 24l, now closed). `decoy fit` shows null rates in its summary and `--json` (`null_rates`), `report fidelity` adds a Nulls column when rates drift, and both CSV writers keep nullable integers whole.
- **Engine** (`defe89c2`, engine #465): GEN-STRICT part E2 (roadmap row 24k). One compile-time check, `check_generate_columns`, refuses generate configs that would fail or silently fall back at run (unknown faker provider, locale or kwarg, unevaluable formulas, forward `derived` references, `group_by` equal to `order_by`, a weights length mismatch). Value-free messages. Breaking: configs that used to fail at run or fall back now fail at compile.
- **Engine** (`4d18a3f8`, engine #468): whole-frame profiling speed (roadmap row 24f follow-up). Detectors, datetime sniffing, k-anonymity and the sentinel scan work on distinct values, so `decoy fit` can profile every row: 1M rows x 8 columns went from 298 s to 7 s with the same results.
- **CLI** (`40f464b1`, #176): GEN-UNIQUE part C1 (roadmap row 24m, now closed). `decoy run` and the pre-run gate map the engine's `uniqueness_impossible` refusal (a `unique` column or `unique_together` pair the data cannot satisfy) to exit 1 instead of 3, before any output is written, and `generation_budget_exceeded` to exit 5 (`--json` carries `error_kind: capacity`). Messages name the table and column with counts, never a value. New topic `decoy explain unique`.
- **CLI** (`e6bfb00c`, #177): QA-SCAN-REDACT slice C (roadmap row 24c, now closed). `decoy demo` writes `scan.json` through the engine's `profile_document`, so sensitive columns carry `[redacted]` and the file lists `redacted_columns`. `decoy explain security` and the `decoy.scan()` docstring say `decoy scan --output` files hold no cell values and a plain `decoy fit` snapshot withholds sensitive columns' values unless `--include-values` is passed. A new `io_policy` sentry fails if a CLI module writes a raw `profile.to_dict()`. No scan opt-in flag (plan Q1 (a)).
- **CLI** (`38cdb695`, #174): GEN-CLI part C1 (roadmap row 24o). Relative YAML source and output paths resolve against the config file's folder in `run`, `tokenize`, `validate`, `preflight`, `demo` and `decoy.mask()`, through one call that a sentry checks. `decoy run` prints engine warnings and per-table lines, warns when no seed is set, and refuses `--fidelity` (exit 1) on a config with no mask table. Breaking pre-GA: a relative path no longer follows the shell's working directory.
- **CLI** (`50c4af33`, #172): QA-DP-GATED CLI half (roadmap row 24g, now closed). `decoy fit --epsilon` reads only the CSV header, runs the column-name checks and the engine's `check_dp_fit_request`, then reads the body. An uncertified install exits 3 with a plain message and a hint that names `--include-values` first; bad `--epsilon`, `--delta` and `--numeric-bins` keep their codes.
- **CLI** (`02d278fd`, #171): QA-FIT-REDACT CLI half (roadmap row 24f, now closed). `decoy fit` writes its snapshot through the engine's `distribution_snapshot_document`, profiling the whole file: flagged columns keep no cell values, a number column keeps one range and a date column keeps years. The file carries `value_policy: flagged-redacted/v1` and `redacted_columns`, `fit` prints the withheld column names (never values), and `--json` gains both keys. `--include-values` keeps every column's values and prints a warning. Breaking pre-GA.
- **Engine** (`b63c0fb9`, engine #464): GEN-UNIQUE part D1 (roadmap row 24m). User guide for `unique` and `unique_together` on generate columns, including the refusals and `pooled`. Docs only; merged after the `v0.21.0` tag, so it ships with the next release.
- **CLI** (`488823ac`, #169): repin to `decoy-engine==0.21.0` (`v0.21.0`). Breaking for consumers: `contingency_top_k` takes only an int from 1 to 1000, and a cap above the default is refused in a plain snapshot when a joint column is numeric, datetime, freetext, empty or `high_cardinality`. Fitted number columns keep their shape through a quantile grid, so generated numbers differ from 0.20.0, and tables with two or more parents generate parents first. No CLI flag or verb changes.
- **Engine** (`57d44a9a`, engine #463): GATE-SELECT option C (owner 2026-11-10), no roadmap row. PR gates keep name-based test selection and always add a declared set of output-pinning tests (`scripts/dev/gate_pins.txt`: route baselines, determinism goldens, byte pins, the H-1 definition-owner test). A sentry fails if the list goes stale. The main full run stays the backstop.
- **Engine** (`b1e4aa9a`, engine #466): engine `v0.21.0` release prep and tag, same steps as 0.20.0 (#457). Folds the changelog fragments into the 0.21.0 section, bumps the version, pins reasons at 1.22.0, refreezes FR0 and adds two certified DP stack rows. One breaking entry: `contingency_top_k` takes only an int from 1 to 1000. Carries #456, #458, #459, #460, #461 and #462. The CLI pins it since CLI #169 (`488823ac`).
- **CLI** (`f32834bb`, #166): SCAN-MULTI part S1c.1 (roadmap row 27). `decoy scan` takes several files and writes one value-free scan-set core (`scan-set/v1`) through the engine's `scan_sources`. Saved scans load through one reader, `load_scan_set`, which accepts the new core or a strict legacy single-table file and drops every value-bearing member. `fields`, `show` and `diff` gain `--table`. CSV scans now need `--has-header` or `--no-header`. Breaking pre-GA: `--output` holds the value-free core, and `scan show` no longer prints top values or sentinels. S1c.2 has `--config`, `--table` on scan, `--column-names-file`, `--skip-integrity` and the integrity block.
- **Engine** (`1155b20c`, engine #461): GEN-COND-CAP part E1b (roadmap row 24w). When a conditional `statistical` column draws from its overall counts because the `condition_on` parent value was never seen in the fit, generation raises one `warning.generation_condition_parent_unseen` per column per run (registry 1.22.0). It reaches `on_warning` and `ExecutionResult.warnings` with counts only, no cell value. Generated bytes do not change.
- **Engine** (`fad62a69`, engine #459): RUN-STREAM part E3 (roadmap row 63a). `route_summary(quality_metrics)` returns a frozen `RouteSummary`: the route and why it ran, the native status, the input and output modes, and the thread and memory caps the route applied. A configured cap without evidence is never shown as applied. The caller passes the cap source labels. The out-of-core resources block also records `memory_cap_bytes`.
- **Engine** (`2aec8be8`, engine #462): main test fix after #460, no roadmap row. The definition-owner fixture lists `generation_order`, and the mixed-backend witness reads the new `_generate` return (tables plus warnings). Test seam and fixture only; assertions unchanged.
- **CLI** (`a14ed8ca`, #165): RUN-STREAM part C3 (roadmap row 63a). `decoy run --max-memory` and `--threads`, `DECOY_MAX_MEMORY` and `DECOY_THREADS`, and `$DECOY_HOME/settings.json` set the run's memory and CPU threads. Each key resolves on its own: flag, then environment, then the file, then `auto` (the engine's usable CPU count and its conservative out-of-core budget, 25% of the memory ceiling). A new `decoy setup` step writes the file atomically with mode 0600 under a settings lock, rereads it under the lock and keeps every other section and key, and replaces a file it cannot read. Reads accept unknown minors and keys and refuse an unknown major, a file over 64 KiB, a duplicate key, a wrong type or NaN with a value-free message (exit 1). `decoy doctor` lists each value with its source and warns when the file is group or world writable; `decoy run --json` gains a `resources` record. `--chunked` ignores the settings until C2.
- **Engine** (`4694c91f`, engine #460): GEN-CLI part E1 (roadmap row 24o). A new `base_dir` keyword on `compile_plan`, `run_config_only_checks`, `run_pipeline`, `run_pipeline_isolated`, `validate_plan`, the pinned compiles, the estimators and `capture_physical_plan_inputs` makes a relative `snapshot_file` and `quarantine.output_path` resolve against the config file's folder through one join, `fileaccess.config_relative`; without it nothing changes, and config hashes, plan bytes and output bytes are the same from any folder. `pin_and_check_snapshots` replaces the two duplicate snapshot blocks in compile. The generation fidelity gate hands a `QualityWarning` (`warning.generation_fidelity_below_threshold`) to a new `on_warning` keyword and into `ExecutionResult.warnings`, and it now also warns when one comparable column scores below `fidelity_warn_threshold` (default 0.8 unchanged; `detail` carries `trigger` and `below_columns`). `generation_order(config)` gives both generation routes one table order (parents first, then declaration and first-reference order), independent of `PYTHONHASHSEED`. `config.generate_option_catalog()` lists each generate type's options for CLI help. Codes are registered in 1.22.0 (`warning.seed_ignored_with_master_key` added for hosts to raise); no version change.
- **CLI** (`620290a4`, #164): repin to `decoy-engine==0.20.0` (`v0.20.0`), with the lock, CI, release smoke, fresh-install smoke and certified DP stack (fingerprint `725f80a3`) moved to it. Generated output goes through `decoy_engine.generated_table_to_pandas`, so a generated integer column that holds nulls writes whole numbers in CSV (`1001`, not `1001.0`) and `decoy.mask()` returns a nullable integer dtype; a masked int column with nulls in CSV output also prints `1` instead of `1.0`. The shape-and-privacy guide's DP page installs engine 0.20.0.
- **Engine** (`86a28222`, engine #458): GEN-NUM-SHAPE (roadmap row 24u). A fitted number column keeps its shape: one with 30 or fewer distinct values stores those values (`stats.exact_values`, each held by at least 10 source rows) and generates them at their source shares; one with at least 100 values and more than 30 distinct values stores a quantile grid (`stats.quantile_grid`) in place of ten equal-width bins, so one extreme value no longer spreads rows across the range and skewed columns keep their median. Every interval and tail holds at least 10 source rows, and the snapshot loader validates the stored mass (capped at 2**40 rows). A redacted fit withholds both keys; snapshots fitted earlier generate as before. Reaches CLI users with the next engine release.
- **Engine** (`217ff0e8`, engine #456): GEN-COND-CAP part E1 (roadmap row 24w). `contingency_top_k` on the snapshot builders takes an int from 1 to 1000 (`quality.contingency_top_k_invalid` otherwise), and a cap above the default is refused in a plain snapshot when a joint column would hold raw values (`quality.contingency_top_k_kind_unsupported`). Dropped cells collapse into the joint's `other_count`. New public `snapshot_joint_warnings(doc, contingency_top_k=...)` returns one `QualityWarning` (`warning.fit_joint_cells_truncated`) per truncated joint, names and counts only. Registry 1.22.0. E1b waits on GEN-CLI E1.
- **Engine** (`fb28bb68`, engine #457): engine `v0.20.0` release prep and tag. Folds the changelog fragments into the 0.20.0 section with its breaking-for-consumers list and recertifies the DP stack (distribution-set fingerprint `725f80a3`). The CLI pins it since CLI #164 (`620290a4`).
- **Engine** (`53632b57`, engine #455): FID-RANGE docs follow-up (roadmap row 24v). The distribution-integrity guide `extending.md` marks QA defect C3 fixed by #454, and the plan moves to `docs/plans/2026-11-10-fid-range.md`. Docs only.
- **Engine** (`c15f1c37`, engine #454): FID-RANGE (roadmap row 24v). Numeric column similarity now divides the quantile error by the source interquartile range (p75 - p25) instead of the min-to-max range, so one extreme value no longer hides a wrong shape. When that range is 0 it uses p95 - p05, then max - min. A constant column scores 1 when the output quantiles match it and 0 otherwise, and the old 1.0 floor is gone, so scores no longer depend on the column's units. The report shape and method name do not change. Breaking: scores drop for skewed or drifted columns; re-check `fidelity_warn_threshold` and policy floors.
- **Engine** (`1a5b36e5`, engine #445): GEN-C2 (roadmap row 24j). Generated numeric columns are typed int64/float64 instead of text: an unformatted `sequence` and a faker provider that returns an int or a float. `derived` arithmetic and `grouped_series` ordering now work on numbers, and Parquet output has numeric columns. A column stays text when its values cannot be proven to fit int64 or when a reader of it needs text (formula references, group labels, window anchors, statistical conditioning, a string comparison in a `derived` expression). New `decoy_engine.generated_table_to_pandas` converts with nullable integer dtypes; the CLI must switch to it when it takes this engine, or nullable integer columns print as `1.0`.
- **Engine** (`97a1cbbd`, engine #442): RUN-STREAM part E1b (roadmap row 63a). `decoy_engine.detect_usable_cpus` moves the platform's cgroup-aware core count into the engine (tightest cgroup v1 or v2 quota, capped by CPU affinity). `run_pipeline(out_of_core_threads=...)` caps the DuckDB threads of the out-of-core route, and DuckDB thread sizing uses usable CPUs instead of `os.cpu_count()`; the applied settings are returned in `quality_metrics["resources"]["out_of_core"]`. `resolve_conservative_ooc_budget_bytes` returns 25% of the memory ceiling, and the memory budget now finds its cgroup through mountinfo. Registry 1.21.0 adds `runtime.cpu_detection_failed`. The CLI half waits for the engine release.
- **Engine** (`35370165`, engine #444): LIB part L1a (roadmap row 33). `decoy_engine.records` holds the shared `decoy-record/v1` envelope with one canonical JSON form and content-addressed ids, a kind registry (`evidence`, `run-result`, `sample-run/v1`, `scan-set`; `publication` and `checkpoint` reserved), the `decoy-library-export/v1` codec and the `decoy-job-log/v1` header and reader. An unknown kind or a later major decodes to an opaque record or `RecordNeedsNewer`. Registry 1.20.0 adds `runtime.record_invalid`, `runtime.record_corrupt`, `runtime.record_kind_reserved`, `warning.library_write_failed`, `warning.job_log_write_failed`, `warning.library_degraded` and `warning.library_delete_skipped`. The CLI halves (L1b on) wait for the engine release and repin.
- **Engine** (`1c0d3553`, engine #448): FK-FANOUT part E2a (roadmap row 24h). A `reference` column with `distribution: fitted` has its `snapshot_file` read once and pinned in the plan. Compile, `run_config_only_checks` and `plan_from_yaml` refuse a fitted column with no `snapshot_file`, an unreadable snapshot, no fan-out for the source column (every DP snapshot), an invalid fan-out block, or `weights`, `min_per_parent` or `max_per_parent` set. One wrapper, `check_generate_snapshot_columns`, runs the statistical and fitted checks at all three sites. No registry change.
- **Engine** (`dd9a4e4c`, engine #453): distribution-integrity developer guides under `docs/distribution-integrity/` (index, statistical generation, snapshot and fidelity, differential privacy, extending), re-checked against main. `extending.md` lists the QA defects fixed on main and points the open ones at roadmap rows 24u, 24v and 24w. Docs only.
- **Engine** (`cfef8a6e`, engine #452): FK-FANOUT part E2b (roadmap row 24h). A fitted `reference` column gives each parent a child count drawn from the fitted degree histogram in the pinned snapshot, in place of independent uniform picks; the column takes the whole-table route. A fitted column with no pinned fan-out stops with `plan.reference_fanout_missing`, and child rows against an empty parent pool stop with `plan.reference_parent_pool_empty`. Other distributions generate the same cells as before. Merged before E2a (#448).
- **Engine** (`5c24a75e`, engine #450): REG-RELEASE part E1. Changelog fragments: a PR that changes behavior adds one `changelog.d/<slug>.md` file instead of editing `CHANGELOG.md`, which keeps an empty `[Unreleased]` heading. Release prep compiles the fragments into the dated section with `scripts/release/stamp_release.py` and deletes them; a release is refused while fragments remain. PRs get a fragment check. E2 (registry stamping at release) waits on owner question R1.
- **Engine** (`f3816b81`, engine #441): CONFIG-EXPLICIT part E2a (roadmap row 22). The declared-columns module (`source_columns`, `declared_columns`, `check_columns_declared`, `prepare_declared_sources`) and the `config_explicit` codemod modes `declare-columns` and `source-schema`. Registry 1.19.0 adds `source_file.undeclared_column` and `source_file.undeclared_table`. No run route calls the check yet, so runs are unchanged.
- **Engine** (`937d9e53`, engine #446): GEN-UNIQUE part E2 (roadmap row 24m). `unique: true` works on faker, categorical and reference generate columns, and a table can declare `unique_together` column pairs. A domain too small for the row count is refused with the E0 codes. Faker retries reseed and stop at 1,000 attempts for each row. Nested values (such as dict parents) are matched by equality. Unique plans run resident; the pinned route refuses `unique_together`. Columns without `unique` generate the same cells as before.
- **Engine** (`125f479b`, engine #447): SIZE-CEIL (roadmap row 7, owner rule 2026-11-10). Module-size pins are ceilings: each census entry is the file's lines plus 20, capped at 700, and a ceiling more than 40 above the file fails until it is lowered. Files already over 700 stay exact and may only shrink. Test-only.
- **Engine** (`e82b89b8`, engine #451): main fix. The H-1 owner fixture lists `parent_keys` (added by #440) under its owner file, so the wave-b owner coverage test passes again.
- **Engine** (`d43e2845`, engine #449): main fix. Two r3 route baseline scenarios re-pinned for the `value_similarity` and `missing_value_similarity` keys #438 added; no existing value changed.

## 2026-11-09

- **Engine** (`fbc42f14`, engine #439): RUN-STREAM part E1a (roadmap row 63a). `run_pipeline(execution_mode="stream")` is a strict switch: a strict preflight either confirms the run can stream or refuses it with `runtime.streaming_unavailable`. Registry 1.18.0 adds that code. There is no size threshold.
- **Engine** (`9257cdff`, engine #443): CI. A push to a feature branch runs a fast hosted check (environment, ruff, format, mypy, sentries). The self-hosted gate runs on dispatch (impact-selected tests in 2 shards; the baseline reruns only the branch's failures) and on main pushes (full suite in 2 shards). Owner-approved 2026-11-09 to stop gate queueing.
- **Engine** (`79d5ded7`, engine #438): GEN-FIT-SHAPE part E3 (roadmap row 24l). `report fidelity` column entries gain `value_similarity` and `missing_value_similarity`, so null-rate drift lowers the score; DP snapshots report the null rate without scoring it. Six fidelity goldens re-pinned for the two new keys.
- **Engine** (`84f4290d`, engine #440): GEN-UNIQUE part E1 (roadmap row 24m). Groundwork for `unique` with nothing wired to it yet: config checks, the shared parent key list and one uniqueness refusal builder. A golden test pins that existing configs generate the same bytes.
- **Engine** (`35719f55`, engine #437): RUN-STREAM part E2 (roadmap row 63a). `CsvLazySource` reads CSV in chunks through the one CSV reader, checks the header before counting, and checks file identity around facts and batches.
- **Engine** (`6bdd4840`, engine #436): GEN-FIT-SHAPE part E2 (roadmap row 24l). The statistical sampler reads the snapshot's `cell_format` block: generated columns keep the source null rate (unless `null_probability` is set, `0` included), the freetext blank fraction, the decimal places (whole numbers come out as `int`) and the datetime resolution (day resolution emits `datetime.date`, Parquet `date32`). An all-null source column generates all nulls. A malformed block is refused with `plan.statistical_cell_format_invalid`. Snapshots without the block, and DP snapshots, generate the same bytes as before. The `gen.statistical_per_row` draw-site entry is re-pinned.
- **Engine** (`ad0e6683`, engine #435): GEN-UNIQUE part E0 (roadmap row 24m). Registry 1.17.0 adds `config.generate_unique_conflict`, `config.generate_unique_domain_too_small`, `config.generate_unique_unsupported` and `plan.pinned_unique_pair_unsupported`. Nothing raises them yet; E1 and E2 add the checks.
- **Engine** (`5a7f14dc`, engine #434): GEN-FIT-SHAPE part E1 (roadmap row 24l). `compute_distribution_snapshot(..., cell_format=True)` adds a `cell_format` block per column (decimal places, datetime resolution, blank count), and `decoy fit` writes it. The block holds counts and fixed names only, so redacted fits carry it for sensitive columns too. Generation reads it from E2.
- **Engine** (`881095b7`, engine #433): GEN-FIT-SHAPE part E0 (roadmap row 24l). Registry 1.16.0 adds `plan.statistical_cell_format_invalid`. The plan doc landed with it.
- **Engine** (`858e50a1`, engine #409): CONFIG-EXPLICIT part E1 (roadmap row 22). A CSV source must set `has_header`; without it validation fails with `source_file.has_header_required`. New `column_names_file` reads header names from a file through the file-access policy, capped at 1 MiB. `resolve_csv_dialect` and `build_profile_source` are file-access entry points. Registry 1.15.0 adds three config reasons. Pre-GA breaking: the physical plan hash moves for CSV configs; `pipeline_config_hash` and output bytes do not. Gate: Dennis GO, Codex GO at r2.
- **CLI** (`9f752825`, #151): CLI-QA1 part C5 (roadmap row 24e). `decoy run` reports only the paths it published. A chunked CSV stream that writes nothing is no longer counted as a written file. The card shows Tables, Rows and Files, and `--json` gains `tables`.
- **Engine** (`7b5f120d`, engine #431): the sentry ratchet counts permitted keys per site. Re-keying a site passes with a review line. Growth or a new site still fails.
- **CLI** (`a565bded`, #150): CLI-QA1 part C3a (roadmap row 24e). The `command` field in `--json` output says `validate compile` and `validate preflight`. A new sentry checks each `command` value against the visible command tree.
- **Engine** (`f118ee02`, engine #428): QA-FK-FANOUT part E1 (roadmap row 24h). The snapshot carries a fan-out degree histogram, with a decoder and a degree allocator. The fan-out block stays on columns flagged sensitive.
- **Engine** (`325703f3`, engine #430): GEN-STRICT part E1 (roadmap row 24k). A generate column accepts only the option keys its type reads, and static values are checked at config parse. A duplicate generate column name is refused.
- **CLI** (`d5ff37dd`, #149): CLI-QA1 part C2b (roadmap row 24e). Old-engine refusal texts for run, tokenize and `decoy.mask()` live in `_mask_secret_guidance.py`. A new sentry checks user-visible text for internal names.
- **Engine** (`9bc86d24`, engine #427): QA-FK-FANOUT part E0 (roadmap row 24h). Six fan-out reason codes. Compile and plan load refuse `distribution: fitted` on a reference column when the pipeline declares DP.
- **Engine** (`97545972`, engine #425): GEN-STRICT part E0 (roadmap row 24k). Nineteen value-free reason codes for generate-column options and plan checks.
- **CLI** (`6a175432`, #148): CLI-QA1 part C0b (roadmap row 24e). `validate preflight` records an uncompilable plan as a capacity FAIL with the engine code, not a traceback.
- **Engine** (`3b1b285d`, engine #429): CLI-QA1 engine part (roadmap row 24e). `decoy_engine.profile.profile_relationships_from_config` is public. Importing the engine attaches a NullHandler to its logger.
- **Engine** (`98551956`, engine #423): PROJECT-LAYOUT part E1 (roadmap row 24t). Optional `name:` on the pipeline config, one shared name rule, and the `config.pipeline_name_invalid` reason code.
- **Engine** (`67fe6d45`, engine #424): GEN-STRICT part E3 (roadmap row 24k). A resident generate run whose output cannot fit in detected memory is refused up front with `generation_budget_exceeded`, before any provider runs; `estimate_job_capacity` returns INSUFFICIENT for it. Skipped when a byte budget is set, when the plan streams to a bounded sink, or when memory cannot be detected.
- **CLI** (`4eb43a52`, #147): CLI-QA1 part C4 (roadmap row 24e). Report-mode fidelity no longer prints PASS beside a failing grade. `report integrity` lists each residual-PII finding. `decoy scan` shows reid risk as `x / 100`.
- **CLI** (`df418657`, #145): CLI-QA1 (roadmap row 24e). The root app turns an unexpected exception into one line, `error: internal error (<ClassName>)`, with exit 1. `--verbose` adds the traceback.
- **Engine** (`38517493`, engine #417): CLASS-SWEEP part B1. Sixteen internal `re` patterns end with `\Z` instead of `$`, so a trailing newline no longer matches; this includes the S3 endpoint check. `decoy_engine.reasons` exports `COUNT_KEYS`, `MAX_COUNTS` and `is_count`. Two new ratchet sentries keep both classes from coming back. Gate: Dennis GO, Codex GO; full suite 0 new failures; T1 on the main merge green.
- **Engine** (`24796b0f`, engine #421): GEN-C1 (roadmap row 24i). Generated columns with identical settings no longer repeat each other: each column's draw stream now derives from the job seed, the strategy config and the column identity (table plus column name). Output changes for existing seeds (accepted pre-GA). Lands before GEN-C2. Gate: Dennis GO, Codex GO.
- **Engine** (`3af398d5`, engine #420): QA-FIT-REDACT parts E1, E3 and E2 (roadmap rows 24f and 24g, engine half). `decoy fit` snapshots no longer carry raw values of sensitive columns by default: numeric ranges become one coarse bin, datetime bounds pad to whole years, categorical top values empty into `other_count`. The document carries `value_policy` and `redacted_columns`. Generation refuses sampling or `condition_on` that would read hidden values. `check_dp_fit_request` is public. `profile_row_cap=0` now raises. The CLI half is next. Gate: Dennis GO at r2, Codex GO at r3; T1 on the main merge 6643 passed.
- **Engine** (`1e8739ae`, engine #419): QA-FK-FANOUT part E1b (roadmap row 24h). The derived, formula and reference generators moved from `synthesize.py` to `_synthesize_derived.py`, byte for byte, with no behavior change. E0 and E1 are in review; E2b, E2a, D, R and C1 are to come. Gate: Dennis GO at r2, Codex GO; T1 9668 passed.
- **CLI** (`0e8ae59d`, #141): PROJECT-LAYOUT part P1a (roadmap row 24t). New `_atomic.replace_symlink` swaps a link under a temp name and renames it over the old one; the install link swap in `distribution/layout.py` uses it, so the G-ONE-ATOMIC-WRITER allowlist drops from four entries to three.
- **CLI** (`b03fb261`, #143): PROJECT-LAYOUT part P2a (roadmap row 24t). `owning_run(path, ref)` in `cli/io/_targets.py` lets `input_format` treat a file inside a run folder (`out/<name>/<run-id>/`, `latest` followed) as the declared target. No caller passes `ref` yet, so behavior is unchanged until P9.
- **Engine** (`368abe0e`, engine #422): SCAN-MULTI part S1b (roadmap row 26). The `scan-set/v1` document now carries integrity facts for declared relationships. Relationships are parsed through the value-free config parse (new `decoy_engine.config.parse_relationship_config`), and scan refusals are value-free. Ships with S1a in the next engine release; the CLI half (S1c) waits for the repin. Gate: Dennis GO, Codex GO, including the ratchet root-cause fix round; full suite on the stack head 0 failing; PR CI gate passed.
- **Engine** (`809c2218`, engine #416): F25 part S1a-0 (roadmap row 58). Stage directories and private stage files made through `RootedFileAccess` keep their owner bits under any umask (directories 0700, private files 0600). The scratch ownership check compares with the effective user id. Gate: Dennis GO, Codex GO; full suite 0 new failures; T1 on the main merge green; PR CI gate passed.
- **Engine** (`046887e9`, engine #414): SCAN-MULTI part S1a (roadmap row 25). `scan_sources` runs one scan over several sources and returns the new `scan-set/v1` document, with classified scan errors and masked suspect headers. Gate: Dennis, then Codex GO at r3; full suite 0 failing (+66 collected); PR CI gate passed.

- **CLI** (`6cff2cd`, #137): X7c part S3 (roadmap row 24, now DONE). The private-file sentry classifies every watched file sink in the CLI as private, staged, public or read; private writes must go through `_private_file`. Import aliases are resolved, a staged row must write the stager's temp path, and a swallowed chmod failure is red. Census: 48 watched sinks, 13 private entries. Gate: Dennis GO, Codex GO after 3 design fixes; full suite on the merge head 0 failing (3224 collected). The plan's S3 file list missed `tests/sentry/_baseline_sources.py`, which gained a `data_file` field.
- **CLI** (`99c400a`, #135): X7c part S2 (roadmap row 24). `validate compile --output`, the token vault and the `decoy.mask()` spool are written through `_private_file`: 0600 files, 0700 for a new vault parent; a compile write failure exits 3 with `atomic_write_failed`; `tokenize --vault` refuses a symlink at the vault path. Part S3 (sentry) is next. Gate: Dennis GO with fixes (applied), Codex GO; full suite on the main merge 0 failing (+37 tests).
- **Engine** (`44d6afe2`, engine #415): QA-SCAN-REDACT engine part S1 (roadmap row 24c). Scan documents no longer carry raw cell values (top values and sample text) for sensitive columns unless the caller opts in. The CLI half comes with the next engine repin. Gate: Dennis GO, Codex GO; T1 green; PR CI gate passed.
- **Engine** (`1bf9e7f8`, engine #418): QA-SHUFFLE-DET (roadmap row 24d). `shuffle` without `deterministic: true` drew from an unseeded generator, so two runs with the same config, seed and secret differed. It now draws from the mask key with the job seed and the table and column names bound in, and repeats across processes. Output changes once (pre-GA, owner OK); one new determinism golden. Gate: Dennis GO, Codex GO; full suite clean apart from one unformatted test file, fixed before merge; PR CI gate passed.
- **CLI** (`0fafd0a`, #132): X7c part S1 (roadmap row 24). Private output files are created and chmodded through one helper, `_private_file`, so every CLI write gets owner-only permissions the same way; staging temps no longer read the mode back. Parts S2 (move the remaining call sites) and S3 (sentry) are next. Gate: Dennis GO, Codex GO; full suite on the main merge 0 failing against the `b1a6350f` baseline (3,159 collected, +25).

## 2026-11-08

- **Engine** (`bf15cd99`, engine #412): VALUE-FREE-ERRORS parts A1 and A2 (roadmap row 24a). One converter turns every config error into problem codes that name keys, tables, columns and files but never a data value or secret; new exports `ConfigProblem`, `ConfigRuleError` and `parse_pipeline_config`. Part A3 (route wiring, engine release) is next. Gate: Dennis GO, Codex GO; full suite at the tested head 37,125 passed, 0 failed, 0 new failures (42,429 collected, +53).
- **Engine** (`c9064cbc`, engine #413): the test gate keeps its pytest temp root under a short /tmp path and the shared `root_dir` fixture uses the short path, so the file-access socket test no longer fails under a long temp path. Test tooling only. Gate: Codex to the cap, Dennis verified the fix (GO with fixes, applied); full suite 37,089 passed, 0 failed, 0 new failures.
- **Engine** (`942dae2d`, engine #411): LIB L0.2, run row dirs use the issued scratch root. Every row directory the engine creates during a run now comes from the one scratch root issued for that run, so out-of-core and isolated runs leave no scratch folder behind after success or failure; caller-named roots are left alone. Unblocks the F25 protected-scratch build (roadmap row 58). Gate: Dennis GO, Codex GO (lib-l02-r1), PR CI gate passed; full suite on test-6 at the tested head 37,089 passed, 0 failed, 0 new failures against the main baseline (42,393 collected, +17).
- **Engine** (`a5eb66e2`, engine #408): derived expression visibility (roadmap row 13). A `derived` expression reads exactly the columns it names, by real name; a failure on one row no longer echoes the cell value; a source with repeated field names is refused at every public entry with `duplicate_source_field_names`. Declared sources are read under their own config key through one helper, and one shared scan finds repeated names at each boundary. Registry 1.9.0. Gate: Dennis BLOCK r1 (wrong file-access key at run entry), GO r2 and r3; Codex NO-GO r1 (design: a second scan, a flat test folder), GO r2. Full suite: one failure, an edit to a released CHANGELOG section, fixed before merge; a fresh main baseline is being written.
- **Engine** (`33d05c90`, engine #407): init wizard part E3. `keyed_columns_for_config` and `KeyedColumn` list each config column that needs the mask secret, so the wizard asks for a key only when the config needs one. `secret_requirements_for_config` shares the same walk and keeps its result. Gate: Dennis GO, Codex GO; full suite 0 failing (42,148 collected), promoted as the main baseline.
- **CLI** (`e7bdae0`, #122): the CI step that fetches a pinned binary retries a timeout, a reset, a DNS try-again or a 5xx up to three times, and never retries a permanent failure. Gate: Codex GO r2, Dennis GO.
- **Engine** (`4acac80a`, engine #406): value-free discovery, subset-seed and filter errors (roadmap row 14). A subset filter literal that does not match the column type, a discovery read failure, and several FK-key and pandas-ingest errors now name the table and column only and carry no chained library error that could quote a cell. Gate: Codex GO r2, Dennis GO; full suite on the merge head 0 failing (42,028 collected), promoted as the main baseline.
- **CLI** (`e9df7b1`, #120): init wizard Phase 1a plan (`docs/plans/2026-11-08-init-wizard-phase-1a.md`). Twelve CLI slices and engine parts E1 and E3; adds one CLI-wide reason-code registry in W1a.0. Plan gate: Dennis NO-GO r1, GO r2, then Codex fix to GO.
- **Engine** (`38951412`, engine #405): SCAN-ML M1. Config fields for the pre-scan and post-scan detectors, model status and loading, NER on free-text columns only at `NER_MIN_RATE` 0.211, and the classifier wired in (off by default). Reason manifest 1.8.0. Gate: Dennis GO, Codex GO; full suite 0 failing (41,909 collected).
- **CLI** (`08124b5`, #119): init wizard spec v3, applying the 2026-11-08 spec review (Phase 1a and 1b split; section mode is `decoy edit`).
- **CLI** (`12fc2e6`, #118): `--verbose` tracebacks keep each frame header on one line under a long directory, which was the last Mac-only CLI failure. A Mac full suite on that main then ran 3108 passed, 7 skipped, 0 failed.
- **Engine** (`09376f24`, engine #404): the `openat2` binding's type annotations pass mypy on macOS too, so the Mac engine gate is clean.
- **CLI** (`834ab99`, #115): CLI-BASELINE. `gates.sh` can write a stored failing-id baseline on main (`--write-baseline`) and compare a branch against it (`--baseline-file`), refusing a file whose head does not share main's tree. The first CLI main baseline was written the same day (0 failing, 3054 collected), so a CLI full merge test is one suite run instead of two. Gate: Dennis GO r3, Codex GO r3; full suite on the merge head green on decoy-test-6.
- **Engine** (`45553d7e`, engine #403): LIB L0.1. The protected directory allocator under `fileaccess`, the first piece of the L1a records module and the first user of REG-RENUMBER. Gate: Dennis GO, Codex GO; full suite green on decoy-test-6; Mac gate green.
- **CLI** (`6694c8e`, #114): `decoy init` writes the source path into the first source entry only, keeps a trailing comment, and exits with a clear error when a preset template has no `path` under `sources:`.
- **CLI** (`91d191b`, #112): CLI-MAC-TESTS S2. All stderr output goes through one soft-wrapped console and tracebacks print through one helper, so long paths in error text stay whole on any terminal width. A sentry pins the single console. Gate: Dennis GO r2, Codex GO r2; full suite on the merge head green on decoy-test-6.
- **CLI** (`9ecf445`, #111): init wizard spec v2 (UX-reviewed with the owner) and its spec-review handoff, linked from roadmap row 32b.
- **CLI** (`ec209ec`, #110): CLI-MAC-TESTS S1. The DP tests take the refusal code the host earns from the engine reason registry, and the install and upgrade tests serve the host target, so seven Mac-only failures pass on macOS with Linux results unchanged.
- **CLI** (`92cdcac`, #109): `decoy run` prints error text unfolded with markup off, so long paths and bracketed text in errors are no longer cut or eaten.
- **CLI** (`8ac0f8d`, #107): VALIDATE-ALWAYS Part 2. `decoy run` runs the whole `decoy validate` check (config, compile, preflight) through the shared gate before it reads any source rows; an error stops the run with validate's exit code (1, or 5 for a capacity refusal), warnings are counted on stderr, and `--json` refusals add `error_kind` and `messages`. A missing source now exits 1 instead of 3. The gate adds about 0.8 s per run. Known follow-ups: a `--duckdb-source` relation is staged before the gate (FU-2) and a non-UTF-8 config still exits 3 (FU-7). Gate: Dennis GO r1, Codex GO r2.

## 2026-11-07

- **CLI** (`4cd24dd`, #105): ATOMIC-OUTPUT. Every CLI table write (CSV, Parquet, compressed CSV, chunked output) is staged in a temp file beside the output and replaces it in one rename, so a failed or interrupted run keeps the old file or writes none. An existing output keeps its mode bits. `unmask` and `detokenize` write owner-only (0600) on Linux and macOS, including a stdout redirected to a file. Closes row 61a (chunked partial target). Gate: Dennis GO r2, Codex GO r3.
- **CLI** (`ff82bc9`, #101 to #103): CLI-FMT. Every file target is written in its declared format
  (csv, parquet, fixed width) through one writer module, `cli/io/_targets.py`; before this, Parquet and
  fixed-width targets could come out as CSV. A format that contradicts the suffix, or a compression
  suffix on a Parquet or fixed-width target, exits 1 before any write; a fixed-width value that does
  not fit exits 3 with no file. A2 adds the G-ONE-TARGET-WRITE sentry and a shared scanner for the
  read and write sentries, and `validate` / `ci check` report the contradiction. Part B reads
  CLI-written files back by declared format (detokenize, unmask, `report diff`), records format and
  layout in the evidence manifest, and makes unmask fail closed when its input has none of the
  configured columns. One T3 on the stack top (2612 passed, 0 branch-only failures), then merged in
  order. Dennis GO and Codex GO on each part (A and B at round 2, A2 at round 2).
- **Engine** (`b5b1ad16`, #402): ENGINE-PAR P2. The gate's test step runs under pytest-xdist
  (`GATES_WORKERS`, default auto) with tests marked `serial` in a second plain pass; stored-baseline
  writes and compares stay serial. A collection guard refuses test ids that carry a memory address,
  which made every worker collect different ids (one test on main fixed). Mac full suite went from
  24 to about 13 minutes. Dennis GO, Codex GO; the id guard closed at the 3-round cap by owner call.
- **CLI** (`586eb18`, #99): CLI-DIALECT Part C. Every CSV read (run plain and chunked, tokenize,
  demo, init, the `data=` override, both report verbs) goes through the engine 0.19.0 reader with
  the source's declared `has_header`, `column_names` and `delimiter`; before this `decoy run`
  ignored them. Repins `decoy-engine==0.19.0`. Sentry G-ONE-CSV-READ keeps reads on one reader. A
  chunked run failing after chunk one can still leave a partial target (strict xfail, row 61a).
- **Engine** (`4a0d5b1f`, #399): R-c, engine `v0.19.0` release prep and tag.
- **Engine** (`2335fcce`, #400): init-wizard slice E0. `decoy_engine.strategy_catalog()` returns one
  `StrategyInfo` row per scalar strategy with its options, for the CLI wizard.
- **Engine** (`d46dbc85`, #398): REG-RENUMBER. `scripts/dev/registry_renumber.py` moves a branch's
  reason-registry version to the next free number after a merge race; `--check` for the merge gate.
  Version policy lives in one module, with a sentry against copies.
- **Engine** (`4c6ca215`, #397): RESULT E1. The frozen `decoy-run-result/v1` document, one record per
  `decoy run`; `derive_outcome` is the one place that maps failure category, delivery state and
  blocking check to run status and exit code.
- **Engine** (`ab7a36fc`, #396): SCAN-ML M0. The `ner` extra declares click (spaCy needs it), the
  model wheel is pinned by version and sha256 (`NER_MODEL_WHEELS`), and a `ner-gate` CI job runs the
  NER tests with the extra installed.
- **Engine** (`dd31ea91`, #401): a flaky secret-provider test checks the refused mode only in the
  error text.
- **CLI** (#95 to #98): ledger re-point at engine main, and roadmap text (SCAN-ML-MD, REL-IMAGE).
- **Engine** (`79f229d0`, #393): ENGINE-PAR P1. `scripts/dev/gates.sh` can store main's failing test
  ids once (`--write-baseline`) and compare each candidate against that file (`--baseline-file`), so
  a full merge test is one suite run instead of two. One strict reader (`load_baseline`) refuses a
  stale or shrunken baseline. Port of platform #156; P2 adds parallel workers.
- **Engine** (`cf68a280`, #394): CI-E1s. Eight locked packages move to the lowest release that clears
  their advisories (anyio, certifi, cryptography 50.0.0, pyasn1, setuptools, soupsieve, urllib3
  2.8.0, werkzeug); `pyproject.toml` ranges are unchanged. The DP certified-stack table gains one
  3.10.20 row. The audit step can no longer be hidden or narrowed. CHANGELOG notes the urllib3 2.8
  proxy TLS change for S3 and GCS users behind an HTTPS proxy.
- **Engine** (`b2ee6502`, #392): CLI-DIALECT Part E. The engine reads CSV with the declared
  `has_header`, `column_names` and `delimiter` on every route (whole file, chunked, strict
  file-access policy). Defaults live in `CSV_DIALECT_DEFAULTS`; parser failures under a strict
  policy are value-free coded refusals. Pydantic error locations naming config keys moved to
  VALUE-FREE-ERRORS (row 24a, owner 2026-11-06). The CLI side follows the `0.19.0` release.
- **Engine** (`b4c6915d`, #395): the merge gate runs on any self-hosted runner labelled
  `decoy-gate` (the Mac and the Linux runner on decoy-test-1). Plan, V2 and V1+ branches skip the
  gate queue; `main` never does. The owner-approved docs-only skip is not built, because sentries
  read `docs/` and `*.md` and path filters stop at 3,000 files; a sentry pins that no path filter
  exists. Record: `E:docs/records/2026-11-07-ci-gate-any-runner.md`.

---

## 2026-11-06

- **CLI** (`c16a5fa`, #85): LIB L1b.1, one shared atomic file writer (`src/decoy/_atomic.py`) with
  `write_atomic` for library-controlled names and `write_local_target` for user-chosen paths, on one
  write, move and fsync core. CREATE_ONCE never overwrites a competing writer. Windows reserved names
  follow CPython. `cli/ci.py`, `ci/debug.py`, the installer trust-state write and the `run.py`
  directory fsync use it, and the G-ONE-ATOMIC-WRITER sentry blocks new inline copies (allowlist 5).
  Dennis GO, Codex GO, full suite 0 branch-only. Follow-up: the Windows behavior needs a run on the
  Windows lane (WIN-RUNNER).

- **Engine** (`2986fd5a`, #388): CI-E1. Engine CI installs from the lock with `uv sync --frozen`;
  stale bench kwargs fixed, sphinx `-W` cross-refs, a truthful `pip-audit`, and two sentries that
  refuse unlocked installs and hidden CI failures. Audit-guard gaps followed in CI-E1s (#394).
- **Engine** (`adc212f3`, #389): SUB-STOP. A pipeline with a `subset:` the run path does not apply is
  refused before any read (`config.subset_run_unsupported`, registry 1.6.0) instead of masking the
  full sources. Record: `E:docs/records/2026-11-06-sub-stop-build.md`.
- **Engine** (`d9e18fa6`, #390) and **CLI** (`d60d1fa`, #93): CI-X and CI-L1. Both CI lock-install
  sentries parse shell through one shared core (`tests/sentry/ci_scan`), so both repos refuse the
  same install forms. CLI CI installs through the lock, which fixed the red CLI main (the smoke job
  now clears `output.csv` before its `git init`). Both shared-file ledgers then point at main
  commits (engine #391 `3c01f877`, CLI #94 `be5ba11`).
- **CLI** (`4ab55d4`, #88): VALIDATE-ALWAYS part 1. The validate checks live in `src/decoy/cli/gate/`,
  `decoy validate` uses them, a unique column is a validate warning (owner Q1), and a sentry keeps
  every pre-run check behind the gate. Part 2 wires the gate into `decoy run`.
- **Docs**: engine #387 points the engine docs at the roadmap in this repo; CLI #86, #87 and #89 to
  #92 are roadmap text (atomic writer shipped, V1 row status, V2 and V3 candidates, RUN-STREAM rows,
  SCAN-ML and INIT-WIZARD rows).

---

## 2026-11-03 to 2026-11-05 (summary, from the roadmap main-tips rows)

Re-read from each repo's `origin/main` on 2026-11-05. One line per merge group; detail is in each PR.

- **Engine** (`41a86f47`): H-1 E0 pure-move checker and Wave B sentries (#372 to #375); F31 E0c
  registry 1.5.0 (#377); X0a ratchet and manifest (#378, #379); X0a self-hosted gate (#380); H-1 E5
  (#381); X7b isolated-run payload as a private file (#382); CI-E0 golden suite repair and tokenize
  coverage (#383); X4d GCS client timeouts and the outbound client construction sentry (#384, #385);
  H-1 E3 module splits (#386).
- **CLI** (`8fba6af`): F30 C1a OTel exporter (#80); CLI X0a ratchet, every sentry gated and
  baselines shrink-only (#81), CLI allowlists registered in the ratchet (#82).
- **Platform** (`73a0bfca`): user role builds and runs pipelines (#164); B-10 S1b (#165); F21 s1b
  layout authoring (#170); credential cascade on user delete (#171); RBAC S0-pre shared route walk
  (#173); X0b (#178); X0a gate CI (#180); X0a-h plan (#181); X7a (#182, #183); deactivation S1 and
  S1b (#184, #193); test trust (#185, #186); CI lanes plan (#187); X5b (#188, #189); password-reset
  token fix (#192); pipeline baseline (#194); X2a FK delete policy (#195, #196).


## 2026-11-01 evening (merges after R-a)

Re-read from each repo's `origin/main` on 2026-11-02. Gate verdicts are from the gate ledger; test counts are
worker-reported unless marked.

- **Platform #131** (`32b4149f`, `fix/key-restore-output`): key restore returns only `which`,
  `restart_required` and `message`; the three 422 refusals use fixed text with no cause or context;
  `KeyDurabilityError` no longer chains the `OSError`; the SSO discovery test returns no URL or error text.
  Canary tests fail on the old behavior. Gate: argon text-only GO.
- **Platform #132** (`584a15a7`): roadmap currency, Phase 0 evening update.
- **Engine #359** (`a3fe49e8`, `fix/sbom-polish`): SBOM generator failures use fixed messages, raw `uv`
  and CycloneDX output is replaced by fixed lines unless `DECOY_SBOM_DEBUG=1`, `PIP_*` and `PYTHON*` scrubbed by
  allowlist. Gate: argon text-only GO-WITH-FIXES. Known follow-ups: `sbom.sh` line 96 `cd` stderr can name
  the caller path; lock-mode refusal still prints lock package names.
- **Platform #133** (`2d40c9a5`, `feat/di1-gof-build`): DI1 goodness-of-fit measurement. Main merged in with
  one docs-header conflict (main's header kept). Suites: no new failing id against main.
  `api/quality/runner_hook.py` is now 710 lines (main was 631).
- **CLI #76** (`57e8b81`, `chore/repin-engine-0.17.0`): repin to engine 0.17.0 (split renames,
  `version: 2` configs, keyed mask secret on `report vault` and `unmask`, rule-code allowlist derived lazily
  from the engine reason registry, per-route keyed-secret guidance). 1979 tests pass on 3.10, 3.11 and 3.12
  against 1866 on the previous main. Gate: argon text-only GO.

## 2026-11-01 (engine release R-a, platform remainder)

Re-read from each repo's `origin/main` on 2026-11-01. Worker-reported test counts are from `uv.lock` or
`requirements-dev.lock` venvs and were not rerun by the orchestrator.

- **Engine release R-a:** annotated tag `v0.17.0` at `1132d29e` (R-a prep merge: version single
  source 0.17.0, `docs/records/release-ra-facts.md`, `scripts/release/cut-release.sh`, reason-release pin
  tooling, differential-privacy rows re-pinned). Carries the STORM close-out, F13 slices 0-2, the OOC
  correctness harvest, the main-health fixes, the B-2 release script fixes and the SBOM generator.
- **Platform #130** (`19b50071`, `fix/platform-remainder`): the suite is green apart from a known list.
  Str-valued enums format as their value on every Python (59 enums, one base class, a sentry);
  24 mutating routes classified for audit coverage with a test that every listed helper writes audit;
  `hash_csv_file` handles NUL on 3.10; `/api` router wiring moved to `api/api_router.py` with an
  identical route table; stale tests corrected; the slow h5 test sized for the row-framed reader
  (about 156 s down to 7 s alone). Worker-reported on 3.10: 15 failures left, all known (13 P6
  parquet-size drift, one p6b golden case kept red for BLOCKER-2, one flaky genapi_1f test).

---

## 2026-10-31 evening (all repos): main-health fixes, release script, SBOM generators

Merge commits re-read from each repo's `origin/main` on 2026-11-01. Tests quoted here were run by the
workers on `uv.lock`/`requirements-dev.lock` venvs, not rerun by the orchestrator.

- **Engine #352** (`0090f6f9`): main-health fixes (module-size census, 3.12 f-string and fd fixes, mypy
  16 to 0, numpy timedelta, `type` added to the frozen `when` reserved names). **Engine #353**
  (`78b78e2d`): the native companion release workflow and its checks script (relative key paths survive
  the `cd`, five-field wheel names, anchored platform regexes, pinned version, checksum parsing like
  `sha256sum --check`); unexercised, Actions is billing-blocked. **Engine #354** (`1491c7fa`): OOC
  correctness harvest. **Engine #355** (`1ee89e68`): CycloneDX SBOM generation from `uv.lock` in a
  hash-pinned tool environment. Engine main worker-reported: 0 failures on 3.10, one known failure on
  3.12 (`test_skewed_weights_skew_cdf`, `899999 == 900000`). Released as `v0.17.0` on 2026-11-01 (R-a).
- **Platform #128** (`4077fa21`): canary-check ownership checked against the caller, `create_job`
  passes the authorized pipeline id, snapshot-less canary-check refused (409), `run_job` persists the
  snapshot atomically with pending to running, log-key contracts. **Platform #129** (`c7bc3dc4`): main
  imports and collects again (storm consumer migration, duplicate catalog keys removed, mypy and ruff
  clean, route-template label under FastAPI 0.162, new engine-import-surface sentry). Worker-reported
  full suite on the #129 branch: 41 failures remain (13 P6 parquet-size drift, 28 other groups).
- **CLI #74** (`8834ab9`): AST sentry forbidding private `decoy_engine` references outside an exact,
  counted allowlist. **CLI #75** (`df4c069`): CycloneDX SBOM generation for the CLI runtime pins.

Not shipped from this day, still open: the OOC temporal FK seam (built, round 2), A-4 (Codex NO-GO,
round 3), the B-6 batch writer (not gated), release R-a (prep running), the platform remainder.

## 2026-10-31 (all repos): STORM close-out, F13 slices 0-2, R1-a closed, health records

Merge commits re-read from each repo's `origin/main` on 2026-10-31.

- **Engine #339** (`6ce435ce`): F13 secret provider, engine slices 0-2 (secret-provider/v1 contract,
  before-read admission, Vault KV v2 adapter; 7 `runtime` reason identities). Slices 3-5 are next.
- **Engine #349** (`6d82517f`): STORM close-out. Profiling/verification split, F29 registry
  unification, v0.16.0 identities kept as tombstones. Registry on main after #339 and #349: 891
  identities, 14 namespaces, 2 tombstones (counted with `uv run --frozen` from `uv.lock`). Not yet
  released; the latest engine tag is still v0.16.0.
- **Engine #350** (`79b5c264`): engine main health record (survey only). **Engine #351**
  (`545d913c`): per-column routing performance concept (docs, not gated).
- **Platform #124** (`aad2de7`, 2026-10-30 23:50 -0500): roadmap branch register. **Platform #125**
  (`b31bbaa`): cross-model audit packets 11-20. **Platform #126** (`a4f5857`): platform main
  health record (survey only).
- **CLI #71** (`850fd92`): dead engine substrate plumbing removed and an engine import-surface
  sentry added; closes R1-a. Breaking, pre-GA. **CLI #72** (`8b4353b`): CLI main health record.
  **CLI #73** (`c459758`): `decoy init` wizard spec, registered Post-V1 on demand.

Main was red in all three repos on 2026-10-31 (engine module-size sentry, platform `api.main`
import, CLI e2e until #71). Fixes are in flight and not shipped, so they are not logged here.

## Older entries

Entries dated 2026-10-26 and earlier, and the program-level history, are in
[archive/](archive/README.md).
