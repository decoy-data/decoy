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
Revision 2 (2026-12-09): Codex plan review, seven fixes (the CLI count table and the first pin
that carries E1, the stored type of a key, a reserved namespace, `pk` and `rowid`, the summary
and evidence text, the `starter` package exports, reuse of `tokenize_header`).
Revision 3 (2026-12-09): Codex round 2. D8 is now an allowlist: the join is promised only for
all-text or all-integer keys. Also the final-strategy check, the namespace allocator, and a
part P that the first pin can pass alone.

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
- `hash` encodes its input by stored type (`E:src/decoy_engine/generation/pool/_canonicalize.py:13`):
  text as UTF-8, an integer as a length-prefixed number, and a float or a timestamp with no
  zone is a hard error at run time. A CSV column is text at run time, also when the profile
  calls it `integer`. The scan records the stored type in `FieldStats.shape`
  (`E:src/decoy_engine/profiling/scan_set.py:392`, `E:src/decoy_engine/profiling/types.py:171`).
- A namespace that starts with `decoy-set-namespace-` is reserved and does not validate
  (`E:src/decoy_engine/config/_namespaces.py:22`).
- The engine has a header tokenizer, `profiling.features.tokenize_header`
  (`E:src/decoy_engine/profiling/features/builder.py:96`). It splits on `_`, `-`, `.`, `/`,
  spaces and camel case, and lower-cases.
- A public package with no `__all__` fails `E:tests/sentry/release/test_public_census.py:97`.
- The CLI builds its `suggestion_counts` from its own tuple of `decided_by` values and indexes
  it with the engine's value (`C:src/decoy/cli/project/_scan_scaffold.py:88` and `:392`). An
  engine value the tuple lacks raises `KeyError` and `decoy init` fails.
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
   equal masked values in each table, so the join holds after `decoy run`. This is promised only
   when every column of the group is stored as text, or every one as an integer (D8). For any
   other mix the columns still share the namespace, and the review line says the join could
   not be confirmed. An inferred key column whose stored type `hash` cannot read never gets
   `hash`.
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

- **Key-named.** The name is split by the engine's `tokenize_header` (reused, not copied). The
  name is key-named when its last token is one of `id`, `key`, `uuid`, `guid`.
  `customer_id`, `CustomerID`, `customerId`, `order key` pass. `paid`, `valid`, `name`, `status`,
  `phone_number`, `zip_code` do not. `tokenize_header` also splits on `.` and `/`. D1 keeps the
  narrower separator set (`_`, `-`, space, camel case): a name that holds `.` or `/` is not
  key-named and joins no group. That check, the key words and the generic names stay in the
  starter rule.
- **Shared key rule uses the name only.** It does not need uniqueness. `orders.customer_id` and
  `invoices.customer_id` must agree even when `customers` was not scanned. Uniqueness is used in
  the note, to name the likely parent.
- **Unique key rule uses both.** A key name and `FieldStats.is_likely_unique` (the same field
  the integer-key rule reads). A key name here is a key-named column, or a bare generic name
  (next bullet). `pk` and `rowid` do not end in a key word, so the unique rule tests the
  generic list too. Uniqueness alone is not enough: a unique free-text `notes` column
  must stay `redact`.
- **Generic names are never shared.** `id`, `key`, `uuid`, `guid`, `pk`, `rowid` name each
  table's own key, so `people.id` and `customers.id` are not grouped. The unique key rule
  covers all six: a name whose tokens, joined, equal one of them is a key name for the unique
  rule.

Rejected: uniqueness only (a wrong match on any unique text column). Rejected: name only for the
unique rule (it would hash a low-cardinality `status_id` that the user may want kept).

### D2. Name matching: exact after a trivial normalization

Two names match when their `tokenize_header` tokens, joined, are equal. That is the name
lower-cased with `_`, `-` and spaces removed. So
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

One exception. A name that starts with the reserved prefix `decoy-set-namespace-` cannot be a
namespace: the config would not validate and `decoy init` would exit 3. For an inferred key
(shared or unique) the namespace is then `key-<column name>`.

One allocator in `starter/_keys.py` gives the namespace of every inferred key, once per scan.
Every inferred namespace goes through it, the ordinary column-name candidate included. It
first reserves each declared relationship namespace. A candidate that is already taken, by a
declared relationship or by an earlier inferred group, gets `-2`, `-3` and so on until it is
free, and is then reserved too. So a declared relationship on `account_id` with the namespace
`customer_id`, plus a `customer_id` column in two other tables, gives the inferred group
`customer_id-2`: unrelated equal values do not get the same token.

A fallback candidate (`key-<column name>`) is also checked against every column name of the
scan, because a column name can be a namespace by today's rule. So the groups
`decoy-set-namespace-customer_id` and `key-decoy-set-namespace-customer_id` in one scan get
two namespaces: `key-decoy-set-namespace-customer_id-2` and
`key-decoy-set-namespace-customer_id`. The allocator reads `NAMESPACE_PLACEHOLDER_PREFIX` from
`config`. Columns that are not inferred keys keep today's rule (section 12 lists the same gap
for them).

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

Cost: one engine release and one pin bump (D9 says what the first pin must carry).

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

The model evidence sentence must not say "regex kept" for an inferred key. Today `_evidence`
adds "regex kept" when a model hit names another detector than the confident regex match,
except on a declared key (`E:src/decoy_engine/profiling/_starter_config.py:488`). For a shared
or unique key the regex choice was not kept: the key rule replaced it. So the exception covers
every key rule, declared or inferred. The sentence then lists both views ("<model> says X,
regex says Y") and nothing more. The lead sentence already says what the scan suggested.

One vocabulary for `decided_by`. The engine publishes the ordered values as
`profiling.DECIDED_BY`: `regex`, `classifier`, `declared_key`, `shared_key`, `unique_key`,
`integer_key`, `fallback`. It is defined beside the `decided_by` property, and a unit test
fails when the property's `Literal` and the tuple differ. The CLI builds its zero counts from
`DECIDED_BY` and deletes its own tuple. A later engine value then needs no CLI change.

Consumers: the CLI reads `DECIDED_BY` and `decided_by` for `suggestion_counts`, and
`shared_keys` for `link_candidate_count` and the summary line. `link_candidate_count` is
always 0 today, with a comment that a later slice fills it. It becomes the number of shared
key groups. D9 says which CLI commit carries the count change.

### D8. Stored types: an allowlist for the promise, a denylist for `hash`

The profile's `inferred_type` is not enough: a numeric CSV key is text at run time, and `hash`
encodes by stored type. The rules read `FieldStats.shape`, the stored type the scan recorded.
Review found a new failing type pair in each round (float, decimal scale, date and text,
unknown). So the plan does not try to prove which pairs encode the same. It lists the two
cases that are known to, and promises nothing else.

**Confirmed families (the allowlist).** A shared key group is *confirmed* only when every
member's `shape` is `text`, or every member's `shape` is `integer`. The canonicalizer encodes
text as NFC UTF-8 and an integer of any width as the same bytes
(`E:src/decoy_engine/generation/pool/_canonicalize.py:86-91` and the default branch). Nothing
else is on the list: not decimal (the bytes depend on the scale), not date, not timestamp, not
boolean, not a mix, not `other`, not `unknown`.

**Not hashable.** `float` and `timestamp_naive`. The canonicalizer raises for both, so `hash`
fails the run.

Both sets are constants in `starter/_keys.py`. There is no shape-to-class mapping.

| Group | What the starter writes |
|---|---|
| Confirmed (all text, or all integer) | `hash` in one namespace. The lead says the join is kept |
| Any other mix of hashable shapes | `hash` in one namespace on every member: each table is still masked safely, and the keys match if the encodings happen to. The lead says the join could not be confirmed and asks the user to check. No claim that the join fails |
| A member is not hashable | That column is left out of the group. It never gets `hash` (final-strategy check below). Its note says why. The other members form the group if two tables remain |

**The final-strategy check.** It runs last, on every inferred-key column: a member of a
shared-name group (before any member is left out), or a column with a key name and unique
values. If the column's shape is not hashable and the final strategy is `hash`, from any rule,
the entry becomes `redact` with the not-hashable sentence. This covers a high-band classifier
hit whose starter is `hash` (`mrn`, `E:src/decoy_engine/profiling/recommendations.py:236`) and
the integer-key rule. If the final strategy is not `hash`, it stays, with the sentence. The
replacement is a regex-source live suggestion, as in D7; `decided_by` is `fallback`.

No case refuses the scaffold. `SharedKey` carries `confirmed: bool`.

Not built here: a rule that proves two different stored types, or two decimal scales, encode
the same. That is 1.x. The chunked FK check already has a scale-aware family rule
(`E:src/decoy_engine/execution/_chunked_fk_vocab.py:99`); the 1.x work makes that rule a shared
engine contract and the starter reads it.

### D9. Which CLI commit carries the count change

The count change is small: read `DECIDED_BY` from the engine, delete the CLI tuple, set
`link_candidate_count`, update the key-set assertion of `test_scaffold_sources.py` to read
`DECIDED_BY`, and add AT-C9. It is named **part P** (about 30 lines). AT-C9 reads only what
part P writes: the `suggestion_counts` keys and their order, the shared and unique column
counts, and `link_candidate_count`. The unconfirmed count and the summary lines are C1 work
and C1 tests (AT-C10, AT-C11). So a C0 or KEY-ONE C3 first pin passes AT-C9 alone.

Part P ships in the first CLI commit that pins an engine containing E1, whichever slice that
is. Without it, the first shared or unique key column raises `KeyError` and `decoy init`
fails on CLI main.

- The normal order: C1 carries the pin and part P.
- If the pin moves to its own slice C0 (section 8): C0 carries part P.
- If KEY-ONE C3 is the first pin past E1 (section 9): KEY-ONE C3 carries part P. The
  orchestrator adds part P and AT-C9 to that brief.
- Any other repin that lands first (for example the AC0b release) and contains E1: that
  repin carries part P.

The engine repin checklist gets one line in E1's fragment: "the first CLI pin past this
release must read `profiling.DECIDED_BY`". Part P imports a name that the old engine does not
have, so it cannot merge before the pin either. It moves with the pin, in one commit.

## 4. Behavior

### The notes (fixed text; names and strategy words only, never a value)

Shared key:

Confirmed group (D8):

> Likely shared key: {columns} have the same column name{parent}. hash with one namespace keeps
> the join after masking; the scan suggested {suggested}. Check the relationship. Change this
> line if the columns are not related.

Group that is not confirmed (D8). The lead makes no promise:

> Likely shared key: {columns} have the same column name{parent}. They get hash with one
> namespace, but the scan could not confirm that the join is kept: the stored types are
> {types}. Run the pipeline on a sample and check that the masked keys match. The scan
> suggested {suggested}. Change this line if the columns are not related.

- `{columns}`: `table.column` for each member in scan order, comma-separated. More than four:
  the first four, then `and N more`.
- `{parent}`: `, and the values look unique in <table>` when exactly one member is likely unique.
  Empty otherwise.
- `{suggested}`: the strategy today's decision chose for this column.
- `{types}`: `table: shape` for each member, in scan order.
- The not-hashable sentence (D8), on a column that was left out of a group or that the unique
  rule skipped: `This looks like a key{shared}, but it is stored as {shape} and hash cannot
  read that type, so the key is not kept. Store the key as text or as a whole number, then run
  decoy init again.` `{shared}` is ` shared with {columns}` for a group member, else empty.

Unique key:

> Likely key: the column name is a key name, and the values look unique in the
> scanned rows. hash keeps one output for each key; the scan suggested {suggested}, which makes
> different keys equal. Replace with passthrough if the key is not sensitive.

For a not-hashable column the unique rule does not fire, and the final-strategy check of D8
adds the not-hashable sentence.

Model evidence, the placeholder note and the leading-zero note are appended as today, with one
change: the evidence sentence of an inferred key never says "regex kept" (D7).
`_starter_config.py` applies its existing `_CONTROL` fold to the note text it gets from
`starter/_keys.py`, so a table or column name cannot break the line. The fold stays in one place. The CLI still
refuses a name with a control character before it writes anything.

### CLI

- `suggestion_counts` keys: the engine's `DECIDED_BY`, in its order. `shared_key` and
  `unique_key` count columns.
- `link_candidate_count`: `len(starter.shared_keys)`. It counts groups, not columns.
- `link_candidate_unconfirmed_count` (new, additive, C1): the groups with `confirmed` false.
- Human summary, only when there is a group. It names groups and columns, so it agrees with
  the two JSON counts:
  `G shared key(s) (C columns) set to hash in one namespace. Check their # REVIEW: lines.`
  For the row's example: `1 shared key(s) (2 columns) set to hash in one namespace. Check
  their # REVIEW: lines.`
- One more line when a group is not confirmed:
  `M shared key(s) could not be confirmed to join. Read their # REVIEW: lines.`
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
| The stored types are not all text or all integer (a numeric key as text in CSV and as an integer in Parquet; decimals; dates; an unknown type) | `hash` in one namespace on every hashable member. The review line and the second summary line say the join could not be confirmed and ask the user to check. No promise and no claim of failure (D8) |
| An inferred key stored as float, or as a timestamp with no zone | Never `hash`, whatever rule chose it (also a classifier `mrn` hit). The entry stays runnable: today's strategy, or `redact` if that was `hash`. The note says why (D8) |
| A key column whose name starts with `decoy-set-namespace-` | The namespace is `key-<column name>`, made free of every namespace in use, so two groups never share one. The scaffold validates (D3) |
| A unique text column named `pk` or `rowid` with an ICD-10 or ZIP match | `hash`, by the unique key rule (D1) |
| A CLI that pins an engine with E1 but lacks part P | Cannot happen by the D9 rule: part P is in the same commit as the first such pin. AT-C9 fails on any head that breaks it |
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
| AT-E6 `test_unique_key_never_gets_a_strategy_that_makes_keys_equal` | orders alone; then one table for each of the names `pk`, `rowid`, `id`, `key`, `uuid`, `guid`, with unique ICD-10-shaped text (`C001` to `C030`) | `order_id` is `hash` in `order_id`, `decided_by == "unique_key"`, the note starts with `Likely key:`. The same for each bare generic name, in a namespace equal to the name |
| AT-E7 `test_non_unique_key_in_one_table_is_unchanged` | orders alone | `customer_id` equals today's entry and note |
| AT-E8 `test_case_and_separator_differences_match` | customers and accounts | `customers.customer_id` and `accounts.CustomerID` both `hash` in `customer_id` |
| AT-E9 `test_prefix_and_suffix_differences_do_not_match` | tables with `cust_id`, `customer_id_fk`, `customers_id` | no group |
| AT-E10 `test_declared_relationship_wins` | customers, orders, a declared relationship with namespace `cust` | both keys `hash` in `cust`, `decided_by == "declared_key"`, no `shared_keys` |
| AT-E11 `test_only_all_text_or_all_integer_groups_are_confirmed` | a two-table `customer_id` group, parametrized over shape pairs: text and text; integer and integer; text and integer (both with `inferred_type` integer); decimal and decimal; date and text; integer and unknown | the first two: the confirmed lead (`keeps the join after masking`) and `confirmed` true. Every other pair: both entries `hash` in `customer_id`, the lead holds `could not confirm that the join is kept` and the `{types}` list, the note does not hold `keeps the join`, and `confirmed` is false |
| AT-E12 `test_starter_with_shared_keys_validates_and_compiles` | customers, orders, invoices | `check_starter_config` passes and `compile_plan` accepts the config (the helper `_compile` of `test_starter_config.py`) |
| AT-E13 `test_notes_and_config_are_value_free` | customers, orders with a canary in every cell | no canary in the config, the notes or `shared_keys` |
| AT-E14 `test_review_keeps_shared_keys` (`E:tests/unit/validation/test_starter_review.py`) | `apply_review` that confirms every column | the returned `StarterConfig` has the same `shared_keys` |
| AT-E15 `test_a_control_character_in_a_name_is_folded_in_the_note` | a shared key whose table name holds a tab | the note has a space in its place and is one line |
| AT-E16 `test_unique_key_rule_covers_the_classifier_path` | a key-named, likely-unique column with no confident regex match and a high-band classifier hit whose starter is `truncate` or `redact`, built with the `_classifier` helper of `test_starter_model_hits.py`; one case for each such detector in `DETECTOR_DESCRIPTORS` | the entry is `hash` in `<column>`; `decided_by == "unique_key"`; `live` is true; `source == "regex"`; `model` and `band` are `None`; the note holds the model evidence sentence |
| AT-E17 `test_a_not_hashable_key_never_gets_hash` | parametrized over `float` and `timestamp_naive`: two tables with a shared key-named column of that shape; one table with a unique key-named column; a key-named column with a high-band `mrn` classifier hit (starter `hash`, the `_classifier` helper); a likely-unique integer-typed profile with that shape (the integer-key rule) | no entry is `hash`; the `mrn` and integer-key cases are `redact`; each note holds `hash cannot read that type`; no `shared_keys` item. With three tables where one member is float: the other two form the group and the float column is left out with its sentence |
| AT-E18 `test_the_shape_lists_match_the_canonicalizer` | every member of `ColumnShape`, with one sample value of that shape passed to `_canonicalize_source` | the not-hashable set is exactly the shapes whose value raises (`float`, `timestamp_naive`); the confirmed families are exactly `text` and `integer`; an int32 and an int64 of one value give the same bytes |
| AT-E19 `test_reserved_prefix_names_get_valid_and_distinct_namespaces` | one scan with two shared key groups, named `decoy-set-namespace-customer_id` and `key-decoy-set-namespace-customer_id`; then a unique key with the reserved name; then a declared relationship on `account_id` with the namespace `customer_id`, in a scan where two other tables share a `customer_id` column | the two groups get two different namespaces, neither with the reserved prefix (`key-decoy-set-namespace-customer_id-2` and `key-decoy-set-namespace-customer_id`); `parse_pipeline_config` accepts the config as written (no placeholder swap). In the declared case the `account_id` keys are `hash` in `customer_id` and the inferred `customer_id` group is `hash` in `customer_id-2` |
| AT-E20 `test_inferred_key_evidence_does_not_say_regex_kept` | a key-named unique column with a confident `icd10` regex match and a classifier hit for another detector (the `_classifier` helper); the same for a shared key | the entry is `hash`; the note holds `regex says icd10` and does not hold `regex kept`. A column that is not a key keeps `regex kept`, as today |
| AT-E21 `test_decided_by_values_are_published_once` | `profiling.DECIDED_BY` | it equals the `Literal` values of `ColumnSuggestion.decided_by`, in the order of D7; every suggestion of AT-E2 has a value from it |
| AT-E22 `test_names_with_a_dot_or_slash_join_no_group` | `a.customer_id` and `a/customer_id` in two tables each | no group, and the unique rule does not fire on them |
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
| AT-C9 `test_json_counts_the_shared_keys` (part P, D9) | AT-C1 with `--json` | exit 0; `suggestion_counts.shared_key == 2` (columns), `suggestion_counts.unique_key == 1`, `link_candidate_count == 1` (groups); the key order equals the engine's `DECIDED_BY`. It reads nothing that C1 adds |
| AT-C10 `test_summary_names_groups_and_columns` | AT-C1, human output and `--json` | the line `1 shared key(s) (2 columns) set to hash in one namespace. Check their # REVIEW: lines.`; no "could not be confirmed" line; `link_candidate_unconfirmed_count == 0` |
| AT-C11 `test_csv_text_key_and_parquet_integer_key_are_not_promised` (real files, next to AT-C8) | `customers.csv` with `customer_id` 1 to 30 and `orders.parquet` with an int64 `customer_id`; both kinds; then `validate config` and `run` | both `customer_id` lines are `hash in customer_id`; each REVIEW line holds `could not confirm that the join is kept: the stored types are customers: text, orders: integer` and does not hold `keeps the join`; the summary has `1 shared key(s) could not be confirmed to join.`; `link_candidate_unconfirmed_count == 1`; `validate` and `run` exit 0. The test makes no claim about the masked sets |
| AT-C12 `test_float_parquet_keys_get_no_hash_and_still_run` (real files) | `a.parquet` and `b.parquet`, each with a float64 `account_id`; both kinds; then `validate config` and `run` | no `account_id` line holds `hash`; each REVIEW line holds `hash cannot read that type`; `link_candidate_count == 0`; `validate` and `run` exit 0, with no `float_canonicalization_unsupported` |
| AT-C13 `test_reserved_prefix_headers_scaffold_and_validate` | two CSV files that each have both headers `decoy-set-namespace-customer_id` and `key-decoy-set-namespace-customer_id` (`C001` to `C030`); `-o p.yaml` and `-o p.decoy` | `decoy init` exits 0 for both kinds (not 3); the two keys have two different namespaces, the same pair in YAML and in `.decoy`; `validate config` exits 0 after the marks are removed |

`C:tests/e2e/init_scan/test_scaffold_sources.py:100` is edited in part P: the key set is read
from the engine's `DECIDED_BY`, not typed again. Line 106 stays `link_candidate_count == 0` (its fixture has no shared key).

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
| Test only the last token in the unique rule (drop the generic list) | AT-E6 (`pk`, `rowid`) |
| Read `inferred_type`, not `shape`, for the confirmed test | AT-E11 (text and integer pair), AT-C11 |
| Add `decimal` to the confirmed families | AT-E11, AT-E18 |
| Skip the final-strategy check for a classifier `hash` | AT-E17 (`mrn` case) |
| Give the fallback namespace with no reservation | AT-E19, AT-C13 |
| Check reservations only for a fallback, not for the ordinary candidate | AT-E19 (declared case) |
| Give `hash` to a float key | AT-E17, AT-C12 (the run fails) |
| Use the column name as the namespace with no prefix check | AT-E19, AT-C13 |
| Keep "regex kept" for an inferred key | AT-E20 |
| Keep the CLI's own `decided_by` tuple | AT-C9 on the first pin past E1 (`KeyError`) |
| Count columns in the summary's group number | AT-C10 |
| Require uniqueness for the shared rule | AT-E2 (the run without customers) |

### Class table

The ten defect classes of the plan contract, and what closes each one here.

| # | Class | Where it applies | Structure that closes it | Proof | Mutation that must turn it red |
|---|---|---|---|---|---|
| 1 | Value-bearing output | the two new notes, the summary line, `shared_keys` | notes are fixed text plus table names, column names, strategy words and type words; the summary line has a count only | AT-E13 (canary in every cell), AT-C10 | put `FieldStats.min_value` in the shared note: AT-E13 red |
| 2 | Cleanup missing on an exit path | N/A: the rule adds no exit path, no file and no handle; `decoy init` still writes once, after the text is built | n/a | n/a | n/a |
| 3 | State machine and concurrency | N/A: a pure function of one `ScanSet`; no shared state and no ordering beyond scan order | n/a | n/a | n/a |
| 4 | Route parity and silent fallback | the two scaffold kinds (YAML and `.decoy`) read one config | both renderers take the same `StarterConfig`; the CLI adds no rule | AT-C1 and AT-C2 on one input, AT-C3 on both kinds | rewrite an entry in the YAML renderer only: AT-C2 red |
| 5 | Referential integrity | key columns that share a name across scanned tables | one namespace for each shared name; the "makes keys equal" test reads the strategy label; the join is promised only for the two allowlisted families, and `hash` is never written for a not-hashable key (D8) | AT-E1, AT-E11, AT-E17, AT-E18, AT-C8, AT-C11 and AT-C12 (real runs), G1 | give each table its own namespace: AT-E1 and AT-C8 red; add `decimal` to the allowlist: AT-E11 red |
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
- **One vocabulary.** `DECIDED_BY` is defined once in the engine and read by the CLI. The
  header tokenizer is `profiling.features.tokenize_header`, not a second one.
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
| `E:src/decoy_engine/profiling/starter/__init__.py` (a docstring, the re-exports and an explicit `__all__`) | `profiling/starter/` (new sub-package) | a new "Where Things Go" row, added in E1 (text below) | the sub-packages `profiling/pre_scan/`, `profiling/features/` |
| `E:src/decoy_engine/profiling/starter/_keys.py` | `profiling/starter/` | the same new row | - |
| `E:tests/unit/profiling/starter/test_keys.py` (with `__init__.py`) | `tests/unit/profiling/starter/` | the same new row's Tests cell | `tests/unit/profiling/test_starter_config.py` |
| `E:changelog.d/init-fk-keys.md` | `changelog.d/` | `changelog.d/README.md` | other fragments |
| `C:tests/e2e/init_scan/test_shared_keys.py` | `tests/e2e/init_scan/` | the folder of the init scan tests | `test_init_decoy.py` |

Consumer pairs (a slice that merges before its consumer): `StarterConfig.shared_keys`,
`DECIDED_BY` and the two `decided_by` values are added in E1. They are first read in part P,
which is in the first CLI pin past E1 (D9), and in C1. Both land before the row closes.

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

The package surface. `profiling/starter/__init__.py` declares `__all__` and re-exports the
names its parent uses: `SharedKey`, `KeyRules` (the lookup built once per scan) and `key_rules`
(its builder). `_starter_config.py` imports them from `decoy_engine.profiling.starter`. Nothing
reaches into `starter._keys`. A package with no `__all__` would fail
`tests/sentry/release/test_public_census.py:97`, and `NO_ALL_PACKAGES` stays at 23. E1 gives
each exported name its tier in `_stability.py`, the tier `profiling.starter_config` has.

Imports. `starter/_keys.py` imports `contracts.distribution_behavior`, `contracts.column_shape`,
`config.NAMESPACE_PLACEHOLDER_PREFIX`, `profiling.features.tokenize_header` and the scan types.
It does not import `_starter_config.py`, so there is no cycle. `features.builder` imports
pandas and the detectors, which `profiling` loads already; the builder confirms that no new
third-party import is added. `SharedKey` and `DECIDED_BY` are exported from
`profiling/__init__.py`.

Size of `_starter_config.py`. It is 538 lines, and the aim of `tests/sentry/test_module_size.py`
is 600. The hook is at most 45 lines: the two dataclass fields, the `decided_by` branch, the
lookup call, and the wrap of the two return paths. The grouping, the name test, the guard
function and all note text are in `starter/_keys.py`. `_starter_config.py` must end at 600
lines or fewer, with no new size-census entry. If the builder cannot keep it there, the builder
stops and reports. Growth of a ceiling needs the owner.

### Size

Public names added: `SharedKey` and `DECIDED_BY` (engine `profiling`); `SharedKey`, `KeyRules`
and `key_rules` (engine `profiling.starter`); the fields `StarterConfig.shared_keys` and
`ColumnSuggestion.inferred_key`; two `decided_by` values. CLI: the JSON member
`link_candidate_unconfirmed_count`. Nothing else.

## 7a. Enumerations

### Exit paths

- `starter_config` success: the config, the notes, the suggestions, `shared_keys`.
- `starter_config` refusals, all unchanged: a header-suspect scan
  (`E:src/decoy_engine/profiling/_starter_config.py:265`), a relationship that does not fit, two
  namespaces on one declared key, two tables with one target, a config that fails validation.
- The new rules add no refusal. A group that cannot be formed is no group.
- CLI: `decoy init` exits as today. The `counts[suggestion.decided_by]` line
  (`C:src/decoy/cli/project/_scan_scaffold.py:392`) would raise on an unknown value, so C1 adds
  part P in the same commit as the first pin past E1 (D9).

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
- Read, not changed: `FieldStats.name`, `is_likely_unique`
  (`E:src/decoy_engine/profiling/types.py:81`) and `shape` (`types.py:171`); `TableScan.name`.
  `inferred_type` is not read by the key rules (D8).
- `SharedKey.confirmed`: new. Read by the CLI.
- Not read: any value, `min_value`, `max_value`, samples.

### Output surfaces

- The scaffold text, YAML and `.decoy`: the strategy and note of a shared or unique key column.
- The scaffold header: the existing keyed block appears when a key column becomes `hash`.
- `decoy init --json`: `suggestion_counts` (two keys), `link_candidate_count`,
  `link_candidate_unconfirmed_count`.
- The human summary: one line for the groups, and one more when a group is not confirmed.
- Masked output files: no change from this row. The pin can change them (section 8, "What the
  pin carries").

## 7b. Reuse inventory

| Need | Reused | New |
|---|---|---|
| One namespace for a key across tables | the declared-key path of `_decide` and `hash` | none |
| The entry form | `build_entry`, `_needs_namespace` | none |
| "This strategy makes keys equal" | `distribution_behavior_for` (`contracts/distribution_behavior.py`) | none |
| "The values look unique" | `FieldStats.is_likely_unique` | none |
| Splitting a header into words | `profiling.features.tokenize_header` (`features/builder.py:96`, exported in `features/__init__.py`) | none; the starter rule adds only the `.` and `/` exclusion, the key words and the generic names |
| The `*_id` convention | the idea of `walks.inference`; not importable from `profiling` | the last-token test, about 10 lines |
| The stored type of a column | `FieldStats.shape` and `ColumnShape` | two small constants (the confirmed families, the not-hashable shapes); no mapping |
| The reserved namespace prefix | `config.NAMESPACE_PLACEHOLDER_PREFIX` | none |
| The `decided_by` vocabulary in the CLI | the engine's `DECIDED_BY` | none; the CLI tuple is deleted |
| Grouping names across tables | nothing in `profiling` | one pass, about 40 lines |
| Control characters in a note | the `_CONTROL` fold of `_starter_config.py` | none |
| The `.decoy` and YAML text | `convert_config`, `render_scaffold` | none |
| The count in `--json` | the existing `link_candidate_count` member | none |
| A join check on masked files | the run helpers of `tests/e2e/init_scan/test_init_decoy.py` and the `mask_secret` fixture | none |

## 8. Slices

| # | Repo | What | Files | Size | Depends on | Masked bytes | Full suite |
|---|---|---|---|---|---|---|---|
| E1 | engine | The shared key rule, D3, D8, the notes, the new fields, `DECIDED_BY`, the `starter` package, the engine tests of section 6 that E1b does not hold, the shared half of G1, the fragment, the CODEMAP row, a dated pre-GA entry in the compatibility contract | `src/decoy_engine/profiling/starter/__init__.py` and `starter/_keys.py` (new), `_starter_config.py`, `profiling/__init__.py`, `validation/starter_review.py` (only if `apply_review` builds its result field by field), `tests/unit/profiling/starter/test_keys.py` (new), `tests/unit/profiling/test_starter_config.py` and `tests/unit/validation/test_starter_review.py` (fallout and AT-E14), `changelog.d/init-fk-keys.md`, `CODEMAP.md` (the new "Where Things Go" row), `_stability.py` (tiers of the new names), `docs/compatibility-contract.md` | ~340 | none | none | yes: a public type grows and the compatibility contract gets an entry (frozen contract surface) |
| E1b | engine | The unique key rule (step 4 of D6) on both return paths of `_decide`; AT-E6, AT-E7, AT-E16, the unique cases of AT-E17, AT-E19 and AT-E20, the unique half of G1; one line added to E1's fragment | `src/decoy_engine/profiling/starter/_keys.py`, `_starter_config.py`, `tests/unit/profiling/starter/test_keys.py`, `changelog.d/init-fk-keys.md` | ~130 | E1 | none | no: no new public name, no contract entry; T1 and the gate set. It rides E1's full suite if they merge as one train |
| - | engine | Release and repin by the engine repin checklist | - | - | E1b | - | - |
| C1 | CLI | The pin with part P (D9: `DECIDED_BY`, `link_candidate_count`, AT-C9), unless an earlier pin carried them; `link_candidate_unconfirmed_count` and the two summary lines; AT-C1 to C13; `CHANGELOG.md`; the `decoy init` section of `docs/cli-reference.md`; the roadmap row | `pyproject.toml` and the pin files, `src/decoy/cli/project/_scan_scaffold.py`, `tests/e2e/init_scan/test_shared_keys.py` (new), `tests/e2e/init_scan/test_scaffold_sources.py`, `CHANGELOG.md`, `docs/cli-reference.md`, `docs/roadmap/groups/config.md` | ~400 | the engine release | **none from this row. The pin carries what engine `main` holds at the cut (below)** | yes: version pin |

Order: E1, E1b, release, C1. E1 and E1b are one slice if the builder's size is 400 lines or fewer.

The E1b split. With the revision 2 work E1 is about 470 lines, over the 400 line aim. So the
unique key rule is its own slice E1b (about 130 lines) that merges right after E1, before the
release. E1 (about 340 lines) holds the shared key rule, D3, D8, the notes, `DECIDED_BY` with
both new values, the package and the CODEMAP row. E1b holds step 4 of D6 and everything that
tests it: AT-E6, AT-E7, AT-E16, the unique cases of AT-E17, AT-E19 and AT-E20, and the unique
half of G1 (regex and classifier). E1 keeps the shared half of G1. So E1 passes with no unique
rule, and no E1 test waits for E1b. The builder may keep one slice if the real size is 400
lines or fewer. The release is cut after E1b.

Stop rules. If E1 or E1b passes about 450 lines, the builder stops and reports. If the fallout in existing engine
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
  first, and C1 keeps only this row's work. C0 then pins an engine with E1, so C0 carries part
  P and AT-C9 (D9). `decoy init` must not fail on CLI main between C0 and C1.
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
            tests/sentry/release/test_public_census.py,
            tests/sentry/test_module_size.py, tests/sentry/release/test_public_signatures.py,
            tests/sentry/test_public_import_boundary.py, the import-layer test
    Mutations: section 6 table
C1  Tiers: T0, T1, T3 because version pin
    Named tests: tests/e2e/init_scan/, tests/e2e/test_init_scaffold_roundtrip.py,
                 tests/e2e/test_keyed_secret_guidance.py, tests/unit/cli_lang/test_scaffold.py
    Guards: tests/sentry/scan/test_one_scan_call.py, tests/sentry/layout/
First CLI head that pins an engine with E1 (C1, C0 or KEY-ONE C3):
    Named tests: tests/e2e/init_scan/test_shared_keys.py::test_json_counts_the_shared_keys,
                 tests/e2e/init_scan/test_scaffold_sources.py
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
| `C:src/decoy/cli/project/_scan_scaffold.py` | not in its file sets, unless C3 is the first pin past E1 (then part P, D9) | C1 | none in the normal order |

Everything else is disjoint. This plan touches no language file, no `demo.py`, no template, no
`_mask_secret_guidance.py`, no gate file.

Order rule. This row goes before KEY-ONE: E1 can start now, and no KEY-ONE engine slice has
merged. Other rows' engine changes are already on `main` and ride the same release (section 8,
"What the pin carries").
The engine release for this row is cut only while no KEY-ONE engine slice is on engine `main`.
If one is already there when E1 is ready, there is no separate release: C1 merges right after
KEY-ONE C3, on the KEY-ONE pin, and loses its pin part. KEY-ONE C3 is then the first pin past
E1, so it carries part P and AT-C9 (D9); the orchestrator adds them to the C3 brief, and C3
edits `_scan_scaffold.py` and `test_scaffold_sources.py` for it (then this row does not trigger a full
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
| `decoy init --json` scan output | two new `suggestion_counts` keys; `link_candidate_count` can be above 0; the new member `link_candidate_unconfirmed_count`. Additive. In `CHANGELOG.md` |
| `E:` public packages (`tests/sentry/release/test_public_census.py`) | one new public package, `profiling.starter`, with `__all__`; `NO_ALL_PACKAGES` stays 23; the new names get a tier |
| Scaffold text for an input with a shared or unique key-named column | changes, by design. In `CHANGELOG.md` with the before and after lines of the row's example |
| The `.decoy` grammar and `decoy convert` | no |

## 11. Risks

| # | Risk | Likelihood | Answer |
|---|---|---|---|
| R1 | A false group: a key-named column shared by tables that are not related | medium | The result is still a safe mask. The note asks for a check. A `.decoy` scaffold cannot run until the `?` is removed |
| R2 | A scaffold that needed no secret now needs one, because a `redact` or `truncate` became `hash` | medium | The header already explains it and the run refusal names the fix. `CHANGELOG.md` says it |
| R3 | The same key is stored as types that encode differently, and the hashes differ | low for CSV with CSV (all text), real for CSV with Parquet, for decimals and for dates | The scaffold promises the join only for all-text and all-integer groups (D8). Every other group says the join could not be confirmed. AT-E11 and AT-C11 pin it. Proving more pairs is 1.x |
| R11 | A pin past E1 lands with no part P and `decoy init` fails on a shared key | closed by rule | D9; AT-C9 in the first-pin test scope; the line in E1's fragment |
| R12 | Importing `profiling.features` from the starter path makes `import decoy_engine.profiling` slower | low | `features.builder` imports only what `profiling` loads already; the builder checks and reports |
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

- Value-based foreign key discovery.
- A rule that confirms more type pairs (two decimal scales, a date and its text, text and
  integer), or one `hash` encoding for them. The chunked FK check's scale-aware family rule
  (`E:src/decoy_engine/execution/_chunked_fk_vocab.py:99`) is the future shared contract: 1.x
  makes it public and the starter reads it, with no second copy.
- The reserved-prefix namespace for columns that are not inferred keys (a `date_shift` column
  named `decoy-set-namespace-...` still gets its name as the namespace, as today).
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
2. Brief E1, then E1b, with sections 3 to 8 and the test scope block. Red tests first.
3. Engine release and repin, unless the order rule of section 9 says to wait for KEY-ONE. At
   the cut, list the fragments between the old and the new pin tag and decide which case of
   "What the pin carries" applies.
4. Brief C1. Check D9 first: name the CLI commit that is the first pin past E1, and put part P
   and AT-C9 in that brief. Close the row when AT-C8 has no new failing id on the merge head.

## Build notes (E1, 2026-12-09)

- A column from a fixed-width source never joins a shared-key group: its scanned shape is not the stored type, and a 64-character hash does not fit the copied layout (Codex R1 on E1). Those columns keep the pre-E1 suggestion.

### Build note 2026-12-09: allowlisted group members (E1 review round 2, Fable advisor)

Codex round 2 found three more cases of one class: a member that cannot produce identical tokens joins a group (fixed-width target, mixed text and integer, a review edit that drops the namespace). The design changes to an allowlist.

- A member is eligible only when its source format and its resolved target format are both `csv` or `parquet`, and its shape is TEXT or INTEGER. A missing target format (database target) is not eligible.
- A group forms only when eligible members span 2 or more tables and all share one shape. Otherwise every column keeps the single-table result.
- `starter_config` resolves targets before key inference.
- D8's "any other mix" row is removed. Unconfirmed groups, `SharedKey.confirmed`, AT-E11's mixed cases, `link_candidate_unconfirmed_count` and the second summary line are removed. C1's AT-C11 becomes "no group, run exits 0".
- Review: a `hash` edit with no namespace on a grouped member keeps the group namespace. After the edits, `shared_keys` is rebuilt from the final config, and a group left with fewer than 2 tables disappears.
