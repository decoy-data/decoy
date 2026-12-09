Status: plan

# INIT-FK-KEYS: `decoy init` keeps shared key columns joinable (1.0 row)

Owner: Cam. Author: Fable (Architect). Date: 2026-12-09. Risk: R2 (data handling: the starter
suggestion for key columns changes; a public engine type grows).
Row INIT-FK-KEYS in [config](../roadmap/groups/config.md). Decision entry 2026-12-09 in
[decisions](../roadmap/decisions.md).
Base: CLI `origin/main` `2cb242bc`, engine `origin/main` `d5804602`. The CLI pin is the tag
`v0.28.13`. Engine `main` is four commits past that tag (section 8, "What the pin carries").
Revision 1 (2026-12-09): plan review round 1, three fixes (placement in a sub-package, the
pin's masked-output changes, the classifier path of the unique key rule).

Rules consulted: `/home/cam/dev-rules/README.md` (routing table), `00-universal.md`,
`risk-and-exceptions.md`, `development-loop.md` (PLAN), `testing.md` (rules, Test depth, merge
trains), `cross-cutting-concerns.md`, `proportionality.md`, `reuse-first.md`, `architecture.md`,
`api-and-compatibility.md`; both repos' `CLAUDE.md`; both `CODEMAP.md`; engine
`changelog.d/README.md` and the starter entries of `docs/compatibility-contract.md`.

Notation: `E:` engine repo, `C:` this repo. Engine code was read with
`git show origin/main:<path>` at `d5804602`, not from the local checkout.

## 0. What the code does today

- `decoy init FILES...` scans once and calls the engine's `starter_config`
  (`C:src/decoy/cli/project/_scan_scaffold.py:448`). It passes no `relationships`.
- The engine decides each column alone (`E:src/decoy_engine/profiling/_starter_config.py`,
  `_decide`). The order is: a declared relationship key, a confident regex match, a high-band
  classifier hit, then the fallback.
- A declared key gets `hash` with the relationship's namespace. This is the only cross-table rule,
  and `decoy init` never reaches it.
- A likely-unique integer with no detector match gets `hash` with `namespace: <column name>`
  (`E:src/decoy_engine/profiling/_starter_inference.py:206`). A text key gets no such rule.
- So `customers.customer_id` (`C001`, an ICD-10 match) gets `truncate(length: 3)`. The row says
  `orders.customer_id` gets `redact`. The same values match `_ICD10_RE`
  (`E:src/decoy_engine/detection/_patterns.py:69`) in both files, so `orders` likely gets
  `truncate` too. Either way the join is lost and nothing warns.
- A high-band classifier hit returns from `_decide` before the regex and fallback path
  (`E:src/decoy_engine/profiling/_starter_config.py:276-308`). `ColumnSuggestion` refuses a
  live suggestion whose source is not `regex`, and `decided_by` tests the classifier source
  first (lines 127-141).
- `profiling/` holds 25 direct modules, the cap of
  `E:tests/sentry/layout/test_package_fanout.py:27`. It is not in `FANOUT_ALLOWLIST`, so a
  26th module fails the sentry.
- The `.decoy` form of a namespaced hash exists already: `customer_id : hash in customer_id ?`
  (`C:tests/fixtures/init_scaffold/three-sources.decoy`).
- The engine has one label per strategy for what it does to a column's values
  (`E:src/decoy_engine/contracts/distribution_behavior.py`). `truncate` is `coarsens`, `redact` is
  `collapses`, `hash` is `preserves_cardinality_only`.

Nothing was run for this plan. The "today" lines of the example come from the roadmap row and
from reading the code. The builder's red run confirms them (section 6).

## 1. Pinned guarantee

After this row, for a starter config built from a scan of one or more tables:

1. **Shared key.** A column name that is key-named (D1) and appears in two or more scanned
   tables gets `hash` with one namespace in every one of those tables. Equal source values give
   equal masked values in each table, so the join holds after `decoy run`.
2. **Review line.** Each such column carries a `# REVIEW:` note that lists the columns that
   share the name and says which table looks like the parent, when exactly one does.
3. **Unique key.** A key-named column whose values look unique never gets a strategy that makes
   different keys equal (`truncate`, `redact`, or any strategy labeled `coarsens` or `collapses`).
   It gets `hash` instead. This holds for one file and for many.
4. **No relationship is written.** The `relationships` block stays empty. The scan suggests a
   strategy. It does not declare a foreign key.
5. Every other column keeps the suggestion and the note it has today, byte for byte.

### Non-goals

- Value-based foreign key discovery (inclusion checks). It stays a scan candidate.
- Keys with different names: `customers.id` to `orders.customer_id`, `cust_id` to
  `customer_id`, plurals, prefixes. See owner question Q2.
- A non-unique key-named column that appears in one scanned table only. It keeps today's
  suggestion.
- A warning from `decoy validate` or `decoy run` for a hand-written config that redacts a key.
- Composite keys.
- Writing a `link` statement or a `relationships` entry.
- Platform changes.

A review finding outside this guarantee is a follow-up row, not a blocker.

## 2. Established solutions

Search run on 2026-12-09 (web search, two queries), plus the survey in
`E:docs/plans/2026-11-05-scan-multi-fk-discovery.md` section 7 (2026-11-05), plus the engine code.

- **SDV `Metadata.detect_from_dataframes`.** The default foreign key inference algorithm is
  `column_name_match`: it pairs a foreign key with a primary key that has the same column name.
  Value matching (`data_match`) is a separate, heavier option. The docs say the result can be
  corrected by hand (https://docs.sdv.dev/sdv/concepts/metadata/metadata-api). This plan follows
  the same rule: same name, shown for review.
- **SDV HMA1 keyed pseudonym rule.** Same key in, same token out across tables. The engine's
  declared-key rule already cites it (`_starter_config.py` module docstring). The shared key
  reuses that rule: `hash` in one namespace.
- **SchemaCrawler weak associations, Informatica TDM.** Name-based suggestions, shown as
  suggestions and never as declared constraints. The search did not find SchemaCrawler's exact
  matching rule, so this plan does not claim to copy it.
- **Rostin et al., WebDB 2009.** Name similarity is one of the most selective features for a
  real foreign key. Small surrogate keys and boolean columns cause false matches on values, which
  is one more reason to keep value checks out of this row.
- **In the engine:** `walks.inference.infer_edges` uses the `*_id` convention and is
  conservative on purpose. `profiling` cannot import `walks` (layer order in `E:.importlinter`),
  so the name test is a new small function in `profiling`. It does not copy the table-name
  matching of `walks`.

Custom code that remains: one name test and one grouping pass, about 140 lines. No library does
this on a `ScanSet`.

## 3. Decisions

Tech choices take the recommended option.

### D1. How "key" is judged: name pattern and profiled uniqueness, each where it fits

- **Key-named.** Split the column name on `_`, `-`, space and lower-to-upper case changes. The
  name is key-named when the last part, lower-cased, is one of `id`, `key`, `uuid`, `guid`.
  `customer_id`, `CustomerID`, `customerId`, `order key` pass. `paid`, `valid`, `name`, `status`,
  `phone_number`, `zip_code` do not.
- **Shared key rule uses the name only.** It does not need uniqueness. `orders.customer_id` and
  `invoices.customer_id` must agree even when `customers` was not scanned. Uniqueness is used in
  the note, to name the likely parent.
- **Unique key rule uses both.** Key-named and `FieldStats.is_likely_unique` (the same field
  the integer-key rule reads). Uniqueness alone is not enough: a unique free-text `notes` column
  must stay `redact`.
- **Generic names are never shared.** `id`, `key`, `uuid`, `guid`, `pk`, `rowid` name each
  table's own key, so `people.id` and `customers.id` are not grouped. The unique key rule still
  covers them.

Rejected: uniqueness only (a wrong match on any unique text column). Rejected: name only for the
unique rule (it would hash a low-cardinality `status_id` that the user may want kept).

### D2. Name matching: exact after a trivial normalization

Two names match when they are equal after lower-casing and removing `_`, `-` and spaces. So
`customer_id`, `Customer_ID`, `CustomerID` and `CUSTOMER-ID` are one name. A group is key-named
when any member is. Anything else stays out: `cust_id`, `customer_id_fk`, `customers_id`, `id`.

Reason: case and separator differences are export noise, and one function removes them. Prefix
and suffix differences need a judgment, which belongs with value-based discovery.

### D3. The namespace name: the column name

The namespace is the column name as written in the first scanned table that has it (tables in
the order the user gave them). For `customer_id` it is `customer_id`.

Reasons: it is the convention the starter already uses (`namespace: <column name>` for every
namespaced strategy). It is plain text the user can read. A reserved or generated name would be
a second convention. A declared relationship with its own namespace still wins (D6).

### D4. Where the rule lives: the engine, in `starter_config`

`starter_config` is the one builder of a starter column entry. The rule goes there, in a new
module `E:src/decoy_engine/profiling/starter/_keys.py` that `_starter_config.py` calls once per
scan. `profiling/` is at its 25-module cap, so the module goes in a new sub-package,
`profiling/starter/`, the home for new starter rule modules (Placement, section 7). The CLI adds no rule. It reads the result.

Reasons: the CLI rule says data behavior goes in the engine. A CLI-side rewrite of the config
after `starter_config` would be a second place that decides a strategy, and the suggestion
counts would disagree with the text. Passing guessed `relationships` from the CLI was rejected:
a relationship has a direction and run-time meaning, and this row must not declare one. The
engine module reads a `ScanSet` only, so it knows nothing about its caller.

Cost: one engine release and one pin bump.

### D5. The `.decoy` form: the existing statement, no grammar change

```
# REVIEW: <note>
customer_id : hash in customer_id ?
```

The YAML form is the existing entry:

```yaml
      # REVIEW: <note, wrapped>
      - name: customer_id
        strategy: hash
        namespace: customer_id
```

No `link` statement is written. A link is a declared relationship, and the scan did not find
one. No language file changes.

### D6. Order of rules for one column

1. A declared relationship key (today's rule). A shared-name group that has any declared member
   is dropped, so declared input always wins.
2. A shared key (new).
3. Today's decision: regex, classifier, integer key, fallback.
4. The unique key rule (new) replaces the result of step 3 only when the column is key-named,
   looks unique, and the chosen strategy is labeled `coarsens` or `collapses`.

Step 3 has two return paths in `_decide`: the early return for a high-band classifier hit, and
the regex and fallback return. Step 4 wraps both. `_decide` computes the step 3 suggestion from
either path, then passes it through one function of `starter/_keys.py` before it returns. A
classifier hit whose starter is `truncate` or `redact` (or the `redact` that a date hit with no
format gets) is replaced the same way as a regex choice.

The "makes keys equal" test reads `distribution_behavior_for`. It is not a list kept in the new
module, so a new strategy is covered when it gets its label.

### D7. What the suggestion reports

`ColumnSuggestion` gets one field, `inferred_key: Literal["shared", "unique"] | None = None`.
`decided_by` returns `shared_key` or `unique_key` for it. `StarterConfig` gets
`shared_keys: tuple[SharedKey, ...] = ()`, one item per group (`namespace`, `columns`). Both are
additive.

A shared key or unique key suggestion is always a regex-source, live suggestion: `source` is
`regex`, `live` is true, and `model`, `band`, `detector_id` and `confidence_bucket` are
cleared. This holds also when the replaced suggestion came from a classifier. A fixed rule
decided, and `ColumnSuggestion.__post_init__` refuses a live suggestion with any other source.
`decided_by` tests `inferred_key` right after `is_key` and before the classifier source, so the
result is `unique_key` or `shared_key`, never `classifier`. The model hit still shows in the
note's "Model evidence" sentence.

Consumers: the CLI reads `decided_by` for `suggestion_counts` and `shared_keys` for
`link_candidate_count` and the summary line (slice C1). `link_candidate_count` is always 0 today,
with a comment that a later slice fills it. It becomes the number of shared key groups.

## 4. Behavior

### The notes (fixed text; names and strategy words only, never a value)

Shared key:

> Likely shared key: {columns} have the same column name{parent}. hash with one namespace keeps
> the join after masking; the scan suggested {suggested}. Check the relationship. Change this
> line if the columns are not related.

- `{columns}`: `table.column` for each member in scan order, comma-separated. More than four:
  the first four, then `and N more`.
- `{parent}`: `, and the values look unique in <table>` when exactly one member is likely unique.
  Empty otherwise.
- `{suggested}`: the strategy today's decision chose for this column.
- When the members' inferred types differ, one more sentence: `The scanned types differ
  ({table: type, ...}); check that the hashed values still match.`

Unique key:

> Likely key: the column name ends in id, key, uuid or guid, and the values look unique in the
> scanned rows. hash keeps one output for each key; the scan suggested {suggested}, which makes
> different keys equal. Replace with passthrough if the key is not sensitive.

Model evidence, the placeholder note and the leading-zero note are appended as today.
`_starter_config.py` applies its existing `_CONTROL` fold to the note text it gets from
`starter/_keys.py`, so a table or column name cannot break the line. The fold stays in one place. The CLI still
refuses a name with a control character before it writes anything.

### CLI

- `suggestion_counts` keys, in order: `regex`, `classifier`, `declared_key`, `shared_key`,
  `unique_key`, `integer_key`, `fallback`.
- `link_candidate_count`: `len(starter.shared_keys)`.
- Human summary, only when the count is above 0:
  `N shared key column(s) set to hash in one namespace. Check their # REVIEW: lines.`
- A scaffold that had no keyed strategy before can now have one. Then the header shows the
  existing "Keyed: a mask secret is REQUIRED" block. No new text.

## 5. Failure modes

| Case | What happens |
|---|---|
| A shared key-named column that is not a join key (two unrelated `account_id` columns) | Both get `hash` in one namespace. Each table is still masked safely. Equal source values give equal tokens across the two tables. The note asks the user to check. No data is lost |
| A shared name that is not key-named (`name`, `status`, `email`) | No group. Today's suggestion stays |
| Every table has its own `id` | No group (generic name). Each `id` keeps today's rule |
| A key-named shared column that holds detected PII (`national_id` with SSNs) | `hash` in one namespace. The note names what the scan suggested. `hash` is keyed, so no value leaks |
| A key-named unique column where the scan chose `faker` or `fpe` | Unchanged. The unique rule fires only for `coarsens` and `collapses` |
| The first rows look unique and later rows repeat | The column gets `hash` anyway. Harmless |
| The types differ across tables (text in CSV, integer in Parquet) | `hash` in one namespace, plus the type sentence in the note. Equal hashing across types is not promised (risk R3) |
| A caller passes declared relationships | Declared keys win. A group with a declared member is dropped |
| Two columns of one table normalize to one name, with no other table | No group (it needs two tables) |
| A column name with a control character | The CLI refuses as today (`init.unsafe_name`). The engine folds it to a space in the note |
| A header-suspect scan | Refused as today, before any rule runs |
| No mask secret at run time | `decoy run` refuses with `keyed_strategy_requires_secret`, as for any keyed scaffold. The scaffold header already says how to set it |
| A `ScanSet` with thousands of columns | One pass over the names. No value is read |

## 6. Acceptance tests (written first, red first)

Fixtures, written by the tests into `tmp_path` (no checked-in data files):

- `customers.csv`, 30 rows: `customer_id` (`C001` to `C030`), `name`, `email`, `status`, `paid`.
- `orders.csv`, 60 rows: `order_id` (`ORD-0001` to `ORD-0060`), `customer_id` (each customer
  twice), `amount`, `status`, `paid`.
- `invoices.csv`, 40 rows: `invoice_id` (1 to 40), `customer_id` (20 customers, twice each),
  `order_id` (40 distinct orders), `total`.
- `accounts.csv`, 30 rows: `CustomerID` (`C001` to `C030`), `tier`.

### Engine, in `E:tests/unit/profiling/starter/test_keys.py` (new)

| Test | Input | Expected |
|---|---|---|
| AT-E1 `test_shared_key_hashes_in_one_namespace_in_two_tables` | scan of customers and orders | both `customer_id` entries are `{"name": "customer_id", "strategy": "hash", "namespace": "customer_id"}`; `decided_by == "shared_key"`; `shared_keys` has one item with both columns; `relationships == []` |
| AT-E2 `test_shared_key_in_three_tables` | customers, orders, invoices; then orders and invoices only | three `customer_id` entries in namespace `customer_id`; `orders.order_id` and `invoices.order_id` in namespace `order_id`; two `shared_keys` items. With customers left out, `customer_id` is still shared by the two tables where it is not unique |
| AT-E3 `test_shared_note_names_the_columns_and_the_parent` | customers, orders | the note of each column starts with `Likely shared key: customers.customer_id, orders.customer_id have the same column name, and the values look unique in customers.` and holds `the scan suggested truncate` for customers |
| AT-E4 `test_shared_name_that_is_not_a_key_is_left_alone` | customers, orders | the `name`, `email`, `status`, `paid` and `amount` entries and notes equal those of `starter_config` on each table alone |
| AT-E5 `test_generic_id_is_not_shared` | two tables that each have `id` | no `shared_keys`; both notes are today's notes |
| AT-E6 `test_unique_key_never_gets_a_strategy_that_makes_keys_equal` | orders alone | `order_id` is `hash` in `order_id`, `decided_by == "unique_key"`, the note starts with `Likely key:` |
| AT-E7 `test_non_unique_key_in_one_table_is_unchanged` | orders alone | `customer_id` equals today's entry and note |
| AT-E8 `test_case_and_separator_differences_match` | customers and accounts | `customers.customer_id` and `accounts.CustomerID` both `hash` in `customer_id` |
| AT-E9 `test_prefix_and_suffix_differences_do_not_match` | tables with `cust_id`, `customer_id_fk`, `customers_id` | no group |
| AT-E10 `test_declared_relationship_wins` | customers, orders, a declared relationship with namespace `cust` | both keys `hash` in `cust`, `decided_by == "declared_key"`, no `shared_keys` |
| AT-E11 `test_type_difference_adds_the_type_sentence` | `customer_id` text in one table, integer in the other | the note holds `The scanned types differ` |
| AT-E12 `test_starter_with_shared_keys_validates_and_compiles` | customers, orders, invoices | `check_starter_config` passes and `compile_plan` accepts the config (the helper `_compile` of `test_starter_config.py`) |
| AT-E13 `test_notes_and_config_are_value_free` | customers, orders with a canary in every cell | no canary in the config, the notes or `shared_keys` |
| AT-E14 `test_review_keeps_shared_keys` (`E:tests/unit/validation/test_starter_review.py`) | `apply_review` that confirms every column | the returned `StarterConfig` has the same `shared_keys` |
| AT-E15 `test_a_control_character_in_a_name_is_folded_in_the_note` | a shared key whose table name holds a tab | the note has a space in its place and is one line |
| AT-E16 `test_unique_key_rule_covers_the_classifier_path` | a key-named, likely-unique column with no confident regex match and a high-band classifier hit whose starter is `truncate` or `redact`, built with the `_classifier` helper of `test_starter_model_hits.py`; one case for each such detector in `DETECTOR_DESCRIPTORS` | the entry is `hash` in `<column>`; `decided_by == "unique_key"`; `live` is true; `source == "regex"`; `model` and `band` are `None`; the note holds the model evidence sentence |
| G1 `test_no_key_candidate_gets_a_key_destroying_strategy` | for each detector id in `DETECTOR_DESCRIPTORS` and for the fallback: a key-named unique column, and a key-named shared column, with that detector confident as a regex match, and again as a high-band classifier hit with no regex match | the entry's strategy label is never `coarsens` or `collapses` |

### CLI, in `C:tests/e2e/init_scan/test_shared_keys.py` (new)

Each test runs `decoy init ... --has-header -o <file>` through the `CliRunner`. Line checks are
exact string matches on the lines named. No new whole-file golden is added (section 10).

| Test | Command | Expected |
|---|---|---|
| AT-C1 `test_decoy_scaffold_keeps_the_shared_key` | `init customers.csv orders.csv -o p.decoy` | the line `    customer_id : hash in customer_id ?` appears twice; the line above each starts with `    # REVIEW: Likely shared key: customers.customer_id, orders.customer_id have the same column name, and the values look unique in customers.`; no line holds `customer_id : truncate` or `customer_id : redact`; `orders` has `    order_id : hash in order_id ?` under a `# REVIEW: Likely key:` line |
| AT-C2 `test_yaml_scaffold_keeps_the_shared_key` | same, `-o pipeline.yaml` (the command of the row) | the loaded YAML has `{"name": "customer_id", "strategy": "hash", "namespace": "customer_id"}` in both tables; the comment block above each starts with `      # REVIEW: Likely shared key:`; the text has no `relationships:` key |
| AT-C3 `test_three_files_share_two_keys` | customers, orders, invoices, both kinds | three `customer_id` statements in `customer_id`; two `order_id` statements in `order_id` |
| AT-C4 `test_shared_non_key_names_are_not_forced_to_hash` | customers, orders, both kinds | the `name`, `status` and `paid` statements and their REVIEW lines equal the ones from `init customers.csv` and `init orders.csv` run alone |
| AT-C5 `test_case_difference_is_one_key` | customers, accounts, `.decoy` | `    customer_id : hash in customer_id ?` and `    CustomerID : hash in customer_id ?` |
| AT-C6 `test_single_file_without_a_key_is_unchanged` | one file with `email`, `dob`, `notes` only | the three statements and their REVIEW lines equal the same lines of `three-sources.decoy`, which also stays byte-equal (section 10) |
| AT-C7 `test_single_file_unique_key_is_hashed` | `init customers.csv` | `    customer_id : hash in customer_id ?` under a `# REVIEW: Likely key:` line |
| AT-C8 `test_run_on_the_scaffold_keeps_the_join` | AT-C1 and AT-C2 scaffolds; remove the `?` marks from the `.decoy` text; `validate config` then `run --mask-secret` | both exit 0; `customers.masked.csv` has 30 distinct `customer_id` values, none equal to a source value; every `customer_id` in `orders.masked.csv` is in `customers.masked.csv`; row by row, one source key maps to one masked key in both files |
| AT-C9 `test_json_counts_the_shared_keys` | AT-C1 with `--json` | `suggestion_counts.shared_key == 2`, `suggestion_counts.unique_key == 1`, `link_candidate_count == 1` |
| AT-C10 `test_summary_names_the_count` | AT-C1, human output | the line `1 shared key column(s) set to hash in one namespace. Check their # REVIEW: lines.` |

`C:tests/e2e/init_scan/test_scaffold_sources.py:100` is edited: the key set gains `shared_key`
and `unique_key`. Line 106 stays `link_candidate_count == 0` (its fixture has no shared key).

### Fail-before proof

AT-E1, E6, C1, C2 and C8 run red on the base commits. Expected red for AT-C1: the `customers`
line is `customer_id : truncate(length: 3) ?`. The `orders` line is `customer_id : redact ?` by
the row, or `customer_id : truncate(length: 3) ?` if the ICD-10 match is confident there too
(likely, section 0). AT-C8 red: every masked customer key is `C00`, and every order key is
`REDACTED` or `C00`. The builder records the red output in the slice report, with the actual
`orders` suggestion on the base. The expected text after the change does not depend on
it, except the `{suggested}` word in the orders note.

### Mutations

| Mutation | Test that goes red |
|---|---|
| Remove the shared key step in `_decide` | AT-E1, G1 |
| Remove the unique key step | AT-E6, G1 |
| Apply step 4 only after the fallthrough (leave the classifier early return as it is) | AT-E16, G1 (classifier half) |
| Give each table its own namespace (`<table>.<column>`) | AT-E1, AT-C8 |
| Drop the generic-name exclusion | AT-E5 |
| Make the key-name test `name.endswith("id")` | AT-E4 (the `paid` column) |
| Require uniqueness for the shared rule | AT-E2 (the run without customers) |

### Class table

The ten defect classes of the plan contract, and what closes each one here.

| # | Class | Where it applies | Structure that closes it | Proof | Mutation that must turn it red |
|---|---|---|---|---|---|
| 1 | Value-bearing output | the two new notes, the summary line, `shared_keys` | notes are fixed text plus table names, column names, strategy words and type words; the summary line has a count only | AT-E13 (canary in every cell), AT-C10 | put `FieldStats.min_value` in the shared note: AT-E13 red |
| 2 | Cleanup missing on an exit path | N/A: the rule adds no exit path, no file and no handle; `decoy init` still writes once, after the text is built | n/a | n/a | n/a |
| 3 | State machine and concurrency | N/A: a pure function of one `ScanSet`; no shared state and no ordering beyond scan order | n/a | n/a | n/a |
| 4 | Route parity and silent fallback | the two scaffold kinds (YAML and `.decoy`) read one config | both renderers take the same `StarterConfig`; the CLI adds no rule | AT-C1 and AT-C2 on one input, AT-C3 on both kinds | rewrite an entry in the YAML renderer only: AT-C2 red |
| 5 | Referential integrity | key columns that share a name across scanned tables | one namespace for each shared name; the "makes keys equal" test reads the strategy label | AT-E1, AT-C8 (the join after a real run), G1 | give each table its own namespace: AT-E1 and AT-C8 red |
| 6 | Untrusted producer | column and table names from a file header reach a note | the control-character fold in the engine; the CLI name check refuses before a write; a header-suspect scan is refused first | the existing `init.unsafe_name` tests, AT-E15 | skip the fold for names in the note: AT-E15 red |
| 7 | Check then use (TOCTOU) | N/A: the groups are computed once from the scan and read in the same call; nothing is checked at one time and used at another | n/a | n/a | n/a |
| 8 | Weak tests and overclaimed evidence | tests that only check that a note exists, or that two outputs agree with each other | exact entries and exact lines; AT-C8 reads the masked files of a real run; AT-E4 compares with the one-table result | AT-E1, AT-E4, AT-C1, AT-C8 | the section 6 mutation table |
| 9 | Refactor drift | the hook in `_decide` and the column loop of `starter_config` | every column outside the two rules keeps its entry and note | AT-E4, AT-E7, the three-source goldens, the existing `test_starter_config.py` | apply the unique key rule to a column that is not key-named: AT-E4 red |
| 10 | Frozen contract drift | the engine public types, the scaffold goldens, the CLI JSON output | section 10 lists each surface and its expected move; anything else that moves is a stop | `tests/sentry/release/test_public_signatures.py`, the three-source golden tests, AT-C9 | remove the default of `shared_keys`: the signature sentry red |

## 7. Design notes, choke point and guard

- **Principle and pain.** Single responsibility: "which columns are keys" changes for different
  reasons than "which detector maps to which strategy". So it gets its own module, and
  `_starter_inference.py` (the per-column detector decision, with a parity fixture) is not
  touched.
- **Pattern followed.** The declared-key path in `_starter_config.py`: a lookup built once per
  scan (`declared_key_namespaces`), read per column in `_decide`. The new lookup has the same
  form.
- **One place per fact.** The key words and the generic names are two constants in
  `starter/_keys.py`. The "makes keys equal" test is `distribution_behavior_for`. The note text is
  in `starter/_keys.py`. The namespace rule is one function.
- **Choke point.** `starter_config` is the only function that builds a starter column entry
  (`build_entry` is the one writer of its form). Every caller gets the rule by calling it. There
  is no helper a caller must remember.
- **Guard.** G1 walks every detector descriptor, so a new detector whose starter choice is
  `truncate` or `redact` cannot reach a key candidate. The list comes from
  `DETECTOR_DESCRIPTORS`, not from the test. Mutation: remove the unique key step; G1 goes red
  for `icd10`, the ZIP detector and the fallback.
- **CLI.** No rule. `C:tests/sentry/scan/test_one_scan_call.py` already keeps the scan to one
  call. The acceptance tests fail if a CLI change rewrites an entry.

### Placement

| New file | Directory | CODEMAP line | Beside |
|---|---|---|---|
| `E:src/decoy_engine/profiling/starter/__init__.py` (a docstring only) | `profiling/starter/` (new sub-package) | a new "Where Things Go" row, added in E1 (text below) | the sub-packages `profiling/pre_scan/`, `profiling/features/` |
| `E:src/decoy_engine/profiling/starter/_keys.py` | `profiling/starter/` | the same new row | - |
| `E:tests/unit/profiling/starter/test_keys.py` (with `__init__.py`) | `tests/unit/profiling/starter/` | the same new row's Tests cell | `tests/unit/profiling/test_starter_config.py` |
| `E:changelog.d/init-fk-keys.md` | `changelog.d/` | `changelog.d/README.md` | other fragments |
| `C:tests/e2e/init_scan/test_shared_keys.py` | `tests/e2e/init_scan/` | the folder of the init scan tests | `test_init_decoy.py` |

Consumer pairs (a slice that merges before its consumer): `StarterConfig.shared_keys` and the
two `decided_by` values are added in E1 and first read in C1. C1 lands before the row closes.

Why a sub-package. `profiling/` has 25 direct modules, and the cap of
`E:tests/sentry/layout/test_package_fanout.py` is 25. `profiling` is not in `FANOUT_ALLOWLIST`,
so a 26th module turns the sentry red. The allowlist is not touched. The name `starter` fits the
three existing modules (`_starter_config.py`, `_starter_inference.py`, `_starter_targets.py`).
They do not move in this row: a move is a refactor with its own importers and a parity fixture.

The map change, stated here because the map does not place the new folder today. E1 adds one
row to the "Where Things Go" table of `E:CODEMAP.md`:

> | Starter config rules (which strategy a scanned column gets) | `src/decoy_engine/profiling/starter/` for new rule modules; `src/decoy_engine/profiling/` is at its fan-out cap. Today's exceptions: `src/decoy_engine/profiling/_starter_config.py`, `src/decoy_engine/profiling/_starter_inference.py`, `src/decoy_engine/profiling/_starter_targets.py` | `src/decoy_engine/profiling/starter/_<rule>.py`: `src/decoy_engine/profiling/starter/_keys.py` | `tests/unit/profiling/starter/`, `tests/unit/profiling/test_starter_config.py` | `tests/sentry/layout/test_package_fanout.py` |

Every path in the row exists on the E1 head, so `tests/sentry/test_package_map_paths.py` passes.
E1 also adds the file to the directory map row of `_starter_config.py` and to
`src/decoy_engine/_MAP.md` if that file lists `profiling` modules.

Imports. `starter/_keys.py` imports `contracts.distribution_behavior` and the scan types only.
It does not import `_starter_config.py`, so there is no cycle. `_starter_config.py` imports it.
`SharedKey` is defined in `starter/_keys.py` and exported from `profiling/__init__.py`.

Size of `_starter_config.py`. It is 538 lines, and the aim of `tests/sentry/test_module_size.py`
is 600. The hook is at most 45 lines: the two dataclass fields, the `decided_by` branch, the
lookup call, and the wrap of the two return paths. The grouping, the name test, the guard
function and all note text are in `starter/_keys.py`. `_starter_config.py` must end at 600
lines or fewer, with no new size-census entry. If the builder cannot keep it there, the builder
stops and reports. Growth of a ceiling needs the owner.

### Size

Public names added: `SharedKey` (engine `profiling`), the field `StarterConfig.shared_keys`, the
field `ColumnSuggestion.inferred_key`, two `decided_by` values. Nothing else.

## 7a. Enumerations

### Exit paths

- `starter_config` success: the config, the notes, the suggestions, `shared_keys`.
- `starter_config` refusals, all unchanged: a header-suspect scan
  (`E:src/decoy_engine/profiling/_starter_config.py:265`), a relationship that does not fit, two
  namespaces on one declared key, two tables with one target, a config that fails validation.
- The new rules add no refusal. A group that cannot be formed is no group.
- CLI: `decoy init` exits as today. The `counts[suggestion.decided_by]` line
  (`C:src/decoy/cli/project/_scan_scaffold.py:392`) would raise on an unknown value, so C1 adds
  the two keys in the same slice as the pin.

### Routes

- One builder: `starter_config`. One CLI caller: `_starter`
  (`C:src/decoy/cli/project/_scan_scaffold.py:448`).
- Two renderers of one config: `render_scaffold` (YAML) and `decoy_scaffold` (`.decoy`).
- Engine readers of a built starter: `validation/starter_review.py` (`apply_review`) and
  `validation/finding_review.py`. They read `declared_key_namespaces` only, so a shared key can
  be changed in a review like any other column.
- The preset path of `decoy init` (`--preset`) does not scan and is not touched.

### FK shapes

- One parent and one child with the same key name: covered (AT-E1).
- One parent and several children, or children only: covered (AT-E2).
- Two shared keys in one table (`customer_id` and `order_id` in `invoices`): two namespaces.
- A self-reference (`employee_id` and `manager_id` in one table): different names, not covered.
- A composite key: each part is judged alone; no composite rule (non-goal).
- Different names for one key: not covered (Q2).
- A declared relationship: today's rule, unchanged; it wins over a group.

### Fields

- `ColumnSuggestion.inferred_key`: new, default `None`. Read by `decided_by`.
- `StarterConfig.shared_keys`: new, default `()`. Read by the CLI.
- Column entry fields written for a key: `name`, `strategy`, `namespace`, through `build_entry`.
- Read, not changed: `FieldStats.name`, `inferred_type`, `is_likely_unique`
  (`E:src/decoy_engine/profiling/types.py:81`); `TableScan.name`.
- Not read: any value, `min_value`, `max_value`, samples.

### Output surfaces

- The scaffold text, YAML and `.decoy`: the strategy and note of a shared or unique key column.
- The scaffold header: the existing keyed block appears when a key column becomes `hash`.
- `decoy init --json`: `suggestion_counts` (two keys), `link_candidate_count`.
- The human summary: one count line.
- Masked output files: no change from this row. The pin can change them (section 8, "What the
  pin carries").

## 7b. Reuse inventory

| Need | Reused | New |
|---|---|---|
| One namespace for a key across tables | the declared-key path of `_decide` and `hash` | none |
| The entry form | `build_entry`, `_needs_namespace` | none |
| "This strategy makes keys equal" | `distribution_behavior_for` (`contracts/distribution_behavior.py`) | none |
| "The values look unique" | `FieldStats.is_likely_unique` | none |
| The `*_id` convention | the idea of `walks.inference`; not importable from `profiling` | a name test of about 15 lines |
| Grouping names across tables | nothing in `profiling` | one pass, about 40 lines |
| Control characters in a note | the `_CONTROL` fold of `_starter_config.py` | none |
| The `.decoy` and YAML text | `convert_config`, `render_scaffold` | none |
| The count in `--json` | the existing `link_candidate_count` member | none |
| A join check on masked files | the run helpers of `tests/e2e/init_scan/test_init_decoy.py` and the `mask_secret` fixture | none |

## 8. Slices

| # | Repo | What | Files | Size | Depends on | Masked bytes | Full suite |
|---|---|---|---|---|---|---|---|
| E1 | engine | The two rules, the notes, the new fields, AT-E1 to E16, G1, the fragment, the CODEMAP row, a dated pre-GA entry in the compatibility contract | `src/decoy_engine/profiling/starter/__init__.py` and `starter/_keys.py` (new), `_starter_config.py`, `profiling/__init__.py`, `validation/starter_review.py` (only if `apply_review` builds its result field by field), `tests/unit/profiling/starter/test_keys.py` (new), `tests/unit/profiling/test_starter_config.py` and `tests/unit/validation/test_starter_review.py` (fallout and AT-E14), `changelog.d/init-fk-keys.md`, `CODEMAP.md` (the new "Where Things Go" row), `docs/compatibility-contract.md` | ~400 | none | none | yes: a public type grows and the compatibility contract gets an entry (frozen contract surface) |
| - | engine | Release and repin by the engine repin checklist | - | - | E1 | - | - |
| C1 | CLI | The pin; the two `suggestion_counts` keys, `link_candidate_count`, the summary line; AT-C1 to C10; `CHANGELOG.md`; the `decoy init` section of `docs/cli-reference.md`; the roadmap row | `pyproject.toml` and the pin files, `src/decoy/cli/project/_scan_scaffold.py`, `tests/e2e/init_scan/test_shared_keys.py` (new), `tests/e2e/init_scan/test_scaffold_sources.py`, `CHANGELOG.md`, `docs/cli-reference.md`, `docs/roadmap/groups/config.md` | ~330 | the engine release | **none from this row. The pin carries what engine `main` holds at the cut (below)** | yes: version pin |

Order: E1, release, C1. Two slices, because the row is small and each slice has a fixed cost.

Stop rules. If E1 passes about 450 lines, the unique key rule (step 4 of D6, AT-E6, E7) moves to
a slice E1b that merges right after E1, before the release. If the fallout in existing engine
tests passes about 40 lines, the builder stops and reports: it would mean more tests build two
tables with a shared `*_id` name than this plan found.

Masked output from this row: none. No strategy changes what it writes. Only the suggestion for
some columns changes.

### What the pin carries

The plan does not assume that masked bytes stay the same through the pin. An engine release is
cut from engine `main`, so the pin of C1 carries every engine change between the old pin and the
new one. On `d5804602`, engine `main` already holds these unreleased changes after `v0.28.13`
(`5c93d5a20`):

| Engine change | Fragment | Effect on CLI output |
|---|---|---|
| #1027 NATIVE-THREADS-DEFAULT S2d | `changelog.d/ntd-s2d-prf-switch-faker.md` (`Breaking:`) | positional `faker`, `random_int_range` and `random_choice` columns get new masked values for every seed; the testflight fingerprints moved |
| #1026 QA-MASK-2 | `changelog.d/qa-mask-2-street-span.md` | `text_redact` now redacts a street address that partly overlaps a phone number or SSN |
| #1025 F31 AE1b3 | `changelog.d/f31-ae1b3-render.md` | new `safe_output` names; no output change |

More can land before the cut. Other engine releases may also be cut first (for example the
AC0b release after AE1c2 merges).

Rules for C1:

- **If a separate CLI repin lands first (recommended when one is planned),** C1 bumps the pin
  only across the INIT-FK-KEYS release. The earlier repin owns the output changes above and
  their `Breaking:` line. C1 then says "Output does not change" for the pin, if the fragments
  between the two pins say so.
- **If C1 is the first repin past `v0.28.13`,** C1 is a full repin by the engine repin
  checklist. Its `CHANGELOG.md` entry lists each engine change the pin carries, with a
  `Breaking:` line for #1027 (positional `faker`, `random_int_range`, `random_choice` values
  change; re-mask stored output) and a line for #1026, plus any later one. Test fallout from
  those changes is part of the repin, and it does not count against the 330 lines of this
  row. If that fallout passes about 150 lines, the pin moves to its own slice C0 that merges
  first, and C1 keeps only this row's work.
- **Stop rule.** The builder reads every `changelog.d` fragment between the old pin tag and
  the new one. Only an output, golden or test expectation that one of those fragments explains
  may move. Anything else that moves is a stop and a report, before review.
- The C1 brief names the old tag, the new tag and the list of fragments between them. The
  orchestrator fills this in at the cut, because the list above can grow.

### Test scope for the briefs

Every brief carries the test scope block of `testing.md`, the commit rules, and a pointer to
`TEST-RUNBOOK.md`. Builders run T0 and T1 on a test node, never on the devbox.

```text
E1  Tiers: T0, T1, T3 because frozen contract surface
    Named tests: tests/unit/profiling/starter/test_keys.py, tests/unit/profiling/test_starter_config.py,
                 test_starter_inference.py, test_starter_model_hits.py, test_starter_shape.py,
                 tests/unit/validation/test_starter_review.py, test_post_scaffolding.py
    Guards: tests/sentry/layout/test_package_fanout.py, tests/sentry/test_package_map_paths.py,
            tests/sentry/test_module_size.py, tests/sentry/release/test_public_signatures.py,
            tests/sentry/test_public_import_boundary.py, the import-layer test
    Mutations: section 6 table
C1  Tiers: T0, T1, T3 because version pin
    Named tests: tests/e2e/init_scan/, tests/e2e/test_init_scaffold_roundtrip.py,
                 tests/e2e/test_keyed_secret_guidance.py, tests/unit/cli_lang/test_scaffold.py
    Guards: tests/sentry/scan/test_one_scan_call.py, tests/sentry/layout/
```

## 9. KEY-ONE: shared files and order

KEY-ONE (`origin/plan/key-one`, `docs/plans/2026-12-09-key-one.md`) also changes starter configs.
Its slices E1 (no `seed` in a starter config) and C3 (the pin, the scaffold goldens lose their
`seed` line) are the ones that meet this plan.

| File | KEY-ONE slice | This plan | Conflict |
|---|---|---|---|
| `E:src/decoy_engine/profiling/_starter_config.py` | E1: the `seed` parameter and the `global_settings` dict | E1: `_decide`, the column loop, two dataclass fields | different hunks; the second to merge rebases |
| `E:tests/unit/profiling/test_starter_config.py` | E1: the seed test | E1: fallout only | small |
| `E:docs/compatibility-contract.md` | E3: a dated entry | E1: a dated entry | both append |
| `C:pyproject.toml` and the pin files | C3 | C1 | one pin per engine release (rule below) |
| `C:CHANGELOG.md` | C1, C3 | C1 | keep both |
| `C:tests/fixtures/init_scaffold/three-sources.*` | C3 (the `seed` line goes) | not touched | none |
| `C:tests/e2e/init_scan/` | AT-C5, a new test | a new file | none |
| `C:src/decoy/cli/project/_scan_scaffold.py` | not in its file sets | C1 | none expected |

Everything else is disjoint. This plan touches no language file, no `demo.py`, no template, no
`_mask_secret_guidance.py`, no gate file.

Order rule. This row goes before KEY-ONE: E1 can start now, and no KEY-ONE engine slice has
merged. Other rows' engine changes are already on `main` and ride the same release (section 8,
"What the pin carries").
The engine release for this row is cut only while no KEY-ONE engine slice is on engine `main`.
If one is already there when E1 is ready, there is no separate release: C1 merges right after
KEY-ONE C3, on the KEY-ONE pin, and loses its pin part (then this row does not trigger a full
suite for C1). The new CLI tests assert lines, not whole files, so the `seed` line change of
KEY-ONE does not move them.

## 10. Frozen contracts and goldens

| Surface | Moves? |
|---|---|
| Masked output bytes, determinism goldens, testflight fingerprints | not by this row's code. Through the pin: the positional `faker` family and `text_redact` on overlapping spans change if C1 is the first repin past `v0.28.13` (section 8, "What the pin carries"); the engine fingerprints already moved in #1027 |
| The config schema and the frozen schema snapshot | no |
| `E:` public signatures: `ColumnSuggestion` and `StarterConfig` get one defaulted field each; `SharedKey` is new | additive. No `Breaking:` line. The fragment names the two new `decided_by` values so a consumer with a closed list can add them |
| `E:docs/compatibility-contract.md` | one dated pre-GA entry: the starter now suggests `hash` for shared and unique key-named columns |
| The parity fixture of `infer_starter_strategy` | no: `_starter_inference.py` is not touched |
| `C:tests/fixtures/init_scaffold/three-sources.decoy` and `.yaml` | no. `people.id` and `customers.id` are generic names and already `hash`. `orders.customer_id` is in one table and not unique. If either file moves, the builder stops and reports |
| `C:tests/fixtures/release_freeze/json-shapes.json` | no: its `init` entry covers the preset output only |
| `decoy init --json` scan output | two new `suggestion_counts` keys; `link_candidate_count` can be above 0. Additive. In `CHANGELOG.md` |
| Scaffold text for an input with a shared or unique key-named column | changes, by design. In `CHANGELOG.md` with the before and after lines of the row's example |
| The `.decoy` grammar and `decoy convert` | no |

## 11. Risks

| # | Risk | Likelihood | Answer |
|---|---|---|---|
| R1 | A false group: a key-named column shared by tables that are not related | medium | The result is still a safe mask. The note asks for a check. A `.decoy` scaffold cannot run until the `?` is removed |
| R2 | A scaffold that needed no secret now needs one, because a `redact` or `truncate` became `hash` | medium | The header already explains it and the run refusal names the fix. `CHANGELOG.md` says it |
| R3 | The same key is text in one file and a number in another, and the hashes differ | low for CSV (all text), possible for CSV with Parquet | The type sentence in the note. A real fix is with value-based discovery (1.x) |
| R4 | The key-name test misses common names (`order_no`, `account_number`, `sku`, `code`) | medium | Kept narrow on purpose: those words also name phone numbers and ZIP codes. Listed for 1.x. The declared-relationship path covers them today |
| R5 | A consumer outside the CLI has a closed list of `decided_by` values | low (the platform is parked) | The fragment names the new values. The CLI is updated in C1 with the pin |
| R6 | Existing engine tests build two tables with a shared `*_id` name and expect `redact` | medium | The 40 line stop rule in section 8 |
| R7 | The rule hides a PII type the scan found on a key column | low | The note names the scan's suggestion. `hash` is keyed and one-way |
| R8 | KEY-ONE lands on engine `main` first and the release order changes | medium | The order rule in section 9 |
| R9 | The pin carries engine output changes that are not this row's (#1027, #1026, later ones) and they are read as this row's regressions, or go out with no `Breaking:` line | high if C1 is the first repin | Section 8, "What the pin carries": the list, the CHANGELOG rule and the stop rule |
| R10 | A classifier hit on a key column skips the unique key rule | closed by design | Step 4 wraps both return paths; AT-E16 and the classifier half of G1 |

### Pre-mortem

"The row shipped and a join still broke." The likely causes: the keys had different names
(`customers.id` and `orders.customer_id`, Q2), or the user ran `decoy init` on the files one at
a time (a non-unique child column scanned alone stays `redact`). The docs change of C1 names
both and tells the user to scan related files in one `decoy init`.

## 12. What stays 1.x

- Value-based foreign key discovery, with the type check that R3 needs.
- Keys with different names: the `<table>_id` to `<table>.id` convention, prefixes, plurals.
- More key words (`no`, `number`, `code`, `sku`, `ref`).
- A `decoy validate` warning when a config redacts or truncates a column that another table also
  has (hand-written configs).
- A non-unique key-named column scanned alone.
- Composite keys.
- Writing a suggested `link` statement for the user to confirm.

## 13. Questions for the owner

Both have a recommended answer, and the plan is written to it. Neither blocks E1.

- **Q1. Does the unique key rule apply to a one-file `decoy init`?** Recommended: yes. The row
  says the scaffold "never suggests `truncate` or `redact` for a likely-unique key", and
  `decoy init customers.csv` turns every key into `C00` today. The cost: a one-file scaffold
  changes for a key-named unique column that got `truncate` or `redact`. One-file scaffolds
  with no such column do not change (AT-C6). The other answer is a one-line condition (apply the
  rule only when two or more tables are scanned).
- **Q2. Is `customers.id` to `orders.customer_id` in 1.0?** This is the other common layout,
  and it has the same silent break today. Recommended: no, first 1.x row. It needs a table-name
  match and a rule for which namespace two different names share, and it moves the three-source
  goldens. Estimated cost if pulled into 1.0: about 150 more lines in E1 and one golden update.

## 14. Steps for the orchestrator

1. Plan review. The review depth is the orchestrator's call under the proportion rule. This
   plan rates itself R2 with data handling (the suggested strategy of a key column changes), so
   the default is the two-reviewer path for E1 and one reviewer for C1.
2. Brief E1 with sections 3 to 8 and the test scope block. Red tests first.
3. Engine release and repin, unless the order rule of section 9 says to wait for KEY-ONE. At
   the cut, list the fragments between the old and the new pin tag and decide which case of
   "What the pin carries" applies.
4. Brief C1. Close the row when AT-C8 has no new failing id on the merge head.
