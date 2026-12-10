Status: plan

# INIT-RULES: rule sets that override what `decoy init` suggests (1.x)

Owner: Cam. Author: Fable (planner). Date: 2026-12-10. Risk: R2 (data handling: a rule changes the
strategy that a scaffold writes for a column; a public engine package grows).
Bases: CLI `origin/main` `99a96e34` (pin `decoy-engine==0.28.14`), engine `origin/main`
`adf0c1c5e`. Engine code was read with `git show origin/main:<path>`. Nothing was run for this plan.
Revision 1 (2026-12-10): plan review round 1, five fixes (the load-time round trip, the flatten
as the inverse of `_place`, `apply_rules` as a file-access entry point, no client area without a
project marker, the rule note is put before the existing note).
Revision 2 (2026-12-10): Codex round 1, twelve fixes (rule files are protected inputs, a URL in
`--rules`, the policy exports, all matches kept, the canary test, the catalog test split, a YAML
value error, exit 1, the format tag, the stability registry, a fragment for each engine slice,
the checked docs surfaces).
Revision 3 (2026-12-10): Codex round 2, seven fixes (per-column match records, where the format
tag is registered, a reserved namespace in a rule, the shared-key membership rule, the command
name in a refusal, two tests moved to the slice that can pass them). Owner answers to Q1 to Q7.
Owner direction 4: a fixed project layout with `layouts/` (D11, slice L1, slice group LY).
Revision 4 (2026-12-10): review of the layout change, two fixes (the doctor row never raises and
keeps main's exit code; the folder list leaves `.decoy/` to its one owner and never makes
`.decoy/library`).
Revision 5 (2026-12-10): Codex round 3 on the layout change, six fixes (who may name the folder
constants, a file that sits where a folder goes, the repair hint names the root, a root that
cannot be listed, a path that cannot be resolved, what the records keep of a named layout).
Revision 6 (2026-12-10): Codex round 4, two fixes (the folder list goes in `_member_file.py` and
no allowance moves; only the three new names get the soft finding).

Rules consulted: dev-rules `README.md`, `00-universal.md`, `risk-and-exceptions.md`,
`development-loop.md` (PLAN), `reuse-first.md`, `proportionality.md`, `scope-discipline.md`,
`architecture.md`, `cross-cutting-concerns.md`, `api-and-compatibility.md`, `testing.md` (Test
depth), `security.md`, `documentation.md`; both repos' `CODEMAP.md`.

Notation: `E:` is the engine repo, and an `E:` path with no folder prefix is under
`src/decoy_engine/`. `C:` is this repo.

## 0. The request, and the design in one paragraph

Owner, 2026-12-10, three statements:

1. "init scan finds `*_id` columns and instead of suggesting a mask/gen strategy, it just catches
   the rule that the dev set up so the ID column gets a specified mask strategy, just like names,
   dates, etc. so that way the init scan isn't just decoy best effort, but decoy best effort that
   is OVERRIDDEN by user rules."
2. "we're assuming we're able to construct a perfect .decoy file. it should be best effort based
   on scan... we should just have a broad 'looks like this I guess' from the scan and users are
   expected to review themselves."
3. "as far as rule sets, I'd like to keep things organized. So users should have clean areas in
   their decoy library to store global rules or client specific rules, along with their parameter
   files and the rest."

4. "since decoy is creating files for the user, it should have an expected/mandatory structure."

The design: a rule is a selector and a column decision, in the rule model the engine already has
for the pipeline `policy` block (F16, row 81). Rules are kept in two areas: a global area in the
decoy home, and a client area in the project folder (a project is already "one folder per
client"). `decoy init` scans and builds the starter config as today. Then one new engine function
applies the rule sets to that starter, as if a reviewer had edited each matched column by hand.
It does this through the existing review function `apply_review`, so every check a hand edit
gets, a rule gets. Client rules override global rules, and both override decoy's best effort. The
output marks each column's source. Nothing reads a cell value.

## 1. What the code does today

- `decoy init SOURCES...` scans once and calls the engine's `starter_config`
  (`C:src/decoy/cli/project/_scan_scaffold.py`, `_starter`). There is no `src/decoy/cli/wizard`
  package on main. The scan path of `decoy init` is the only caller.
- `starter_config` (`E:profiling/_starter_config.py`) decides each column: a declared key, a
  confident regex match, a high-band classifier hit, the integer-key rule, then the `redact`
  fallback. The shared key rule of INIT-FK E1 (`E:profiling/starter/_keys.py`, on main, not in
  tag `v0.28.14`) then gives same-named key columns `hash` in one namespace.
- INIT-FK E1b (branch `feat/init-fk-e1b`, not merged) is alert-only by the owner decision of
  2026-12-10 15:30 CST: a likely unique key gets a review note and no strategy change. Rewrites
  are the job of this row.
- Each detector's starter choice is in `recommendations.DETECTOR_DESCRIPTORS`.
  `DEFAULT_STRATEGY_BY_DETECTOR` is derived from it. A custom detector id misses the table by
  design (`get_default_strategy`).
- `validation/starter_review.py` has `apply_review(starter, decisions)`. An `EDIT` decision writes
  a column entry through `column_entry`, which checks the strategy and each option against the
  strategy catalog. A declared key keeps its relationship namespace and takes only a join-safe
  strategy. A `hash` edit with no namespace on a shared key member keeps the group namespace. The
  result passes config validation and the profile-free plan checks. `shared_keys` and the join
  claims are rebuilt from the final config. Every refusal names a table, a column or an option
  key, never a value.
- `E:config/policy/` (F16 E2a and E2b, merged) has the rule model, and nothing calls it in
  production yet: `PolicyRule` (an `id`, a `select`, the decision keys `strategy`, `provider`,
  `provider_config`, `namespace`, `deterministic`, `allow_collisions`, and `why`), the closed
  `Selector` (keys `table`, `column`, `classification`, `tag`, `logical_type`, `role`; `table` and
  `column` are case-sensitive `fnmatchcase` globs; `classification` must be a registered detector
  id), `selector_level` (the one precedence registry) and `expand_policy`. Refusals are fixed
  registry text.
- `profile_columns(custom_detectors=...)` (`E:profiling/profiler.py`) runs caller regex patterns
  over cell values (`CustomDetectorSpec`, `E:detection/types.py:58`). `scan_sources` does not
  pass them.
- **Project.** A project is a folder with `decoy.yaml` (`kind: decoy-project/v1`). The CLI help
  says "one folder per client, holding pipelines, outputs and records". `decoy project new DIR`
  makes `decoy.yaml`, `pipelines/`, `out/` and `.decoy/`. `find_project` is the one root finder
  (`--project`, `DECOY_PROJECT`, or a walk up). `decoy project list DIR` lists the projects
  directly under a folder. `decoy project new` inside another project makes the project and warns
  (`layout.project_nested`).
- **Library.** Today "library" names the record library: `<project>/.decoy/library`, a
  content-addressed store of records that commands write (run evidence, run results, saved
  scans). Only `C:src/decoy/cli/library/_fs.py` writes under it (sentries G-LIB-WRITER and
  G-LIB-FS). `library.yaml` beside it is the retention policy. Rows 36, 38 and 42 of
  [library](../roadmap/groups/library.md) add scan snapshots, sample-run records and job logs to
  it. No user-authored file is kept in it.
- **Decoy home.** `decoy_home()` (`C:src/decoy/distribution/layout.py`) is `$DECOY_HOME`, default
  `~/.decoy`. It holds the managed runtime and `settings.json` (this box's settings,
  `decoy setup`).
- **Parameter files.** The 1.2a plan (`2026-12-10-1-2a-secret-stores-params.md`, PP-C1) adds
  `--param-file PATH`. The file can be anywhere. A relative path in it resolves from the file's
  own folder. No folder is set aside for parameter files.
- The CLI has one trusted reader for its own small YAML files: `read_owned_yaml`
  (`C:src/decoy/cli/io/_project.py`, exported from `decoy.cli.io`). It refuses links, pipes and
  devices, caps the size, and refuses a file another user owns.
- `decoy scan` prints PII candidates. It prints no strategy, so it has nothing for a rule to
  override.
- `decoy init --json` reports `suggestion_counts` from a CLI tuple of five `decided_by` values.
  INIT-FK C1 (part P) replaces the tuple with the engine's `DECIDED_BY`. That slice is not merged.

## 2. Pinned guarantee

For `decoy init SOURCES...` with one or more rule files in effect:

1. **A rule overrides decoy's suggestion.** For each scanned column, the rule chosen by the
   precedence chain (D3) decides the column entry. The entry is the one a reviewer would get from
   an `EDIT` of that column with the rule's decision.
2. **Client over global.** A client rule that matches a column decides it, whatever global rules
   match.
3. **A column no rule matches is unchanged.** Its entry and its note are byte-equal to a run with
   no rules. One exception: when a rule takes a column out of an inferred shared key group, the
   join claim in the notes of the other members is rewritten to the new group (the existing
   review behavior).
4. **Each column has a marked source.** `client` or `global` (a user rule of that area decided
   it), `decoy` (decoy's best-effort rules decided it: regex, classifier, a key rule, the
   integer-key rule) or `none` (no suggestion: the `redact` fallback). The source is in the note
   of a rule column, in the summary and in `--json`.
5. **A declared relationship key is never changed by a rule.** Its note says a rule matched.
6. **A bad rule file stops `decoy init` before any source is read.** Nothing is written.
7. **Value-free.** Rule matching reads table names, column names and detector ids. Notes,
   messages, JSON and logs hold rule ids, area names, file names, table and column names,
   strategy names, level names and counts. They never hold a cell value, a `provider_config`
   value or the text of a rule's `why`. A rule's option value is written in one place only: the
   column entry it sets, as a hand edit would write it.
8. **No rule file, no change.** Every output of `decoy init` is byte-equal to today.

### Non-goals

A review finding outside the guarantee is a follow-up item, not a blocker. The review bar for
every slice (owner 2026-12-10): block only on a regression against main, a crash or a value leak.
A suggestion that could be better does not block.

- A perfect scaffold. Rules and decoy's suggestions are a starting point that the user reviews.
- Rules at `decoy run`, `decoy validate` or compile time. A scaffold is an explicit pipeline, and
  the run reads only that file. Run-time rules are the pipeline `policy` block of F16 (row 81,
  release 1.9). This row reads the same rule model at scaffold time only.
- `prohibit`, `default` and `disguise` in a rule file. The file refuses them (D2).
- Custom detectors (a user regex over cell values). See Q3.
- Matching on type, tag or role. See D4.
- A `.decoy` syntax for rules. See Q1.
- Rules on `decoy scan`, on `decoy init --preset` and on generate tables.
- Foreign key discovery by trial joins. See section 12.
- Moving decoy's built-in detector table into rule files. See D8.
- Checking that a rule's strategy can read a column's stored type. See risk R3.
- Moving any file that has a place today. Pipelines, outputs, records and saved scans stay where
  they are (D1). Decoy never moves a user's file to fit the layout (D11).
- A layout check in `decoy validate` or `decoy run` (D11).

## 3. Established solutions

- **Git config scopes** (system, global, local): the same keys in three places, and the nearest
  scope wins. The global and client areas follow this, with two scopes.
- **dbt `dbt_project.yml` config hierarchy and CSS specificity.** Inside one scope, a more
  specific selector wins. F16 already follows them (`E:config/policy/_precedence.py`), and this
  plan reuses that registry.
- **AWS Lake Formation LF-tag expressions, Kubernetes `matchLabels`.** Keys AND, list values OR,
  no negation. This is the F16 `Selector`, reused unchanged.
- **Git `safe.directory`.** A config file another user owns is not trusted. `read_owned_yaml`
  already applies it.
- **SDV metadata detection.** Detected metadata is a draft that the user corrects by hand or by
  an update call. Same model here: decoy suggests, the user's rule corrects.
- **dbt project layout** (`models/`, `seeds/`, `target/`): authored folders with fixed names
  beside one machine-written folder. The project layout of D1 follows it.
- **In the engine:** `PolicyRule`, `Selector`, `selector_level`, `apply_review`, `column_entry`.

Custom code that remains: one rule-pick function (about 40 lines), one flatten of a decision into
review options (about 25 lines), one apply function (about 110 lines), the file model (about 30
lines) and the CLI lookup and commands. No library applies rules to a `StarterConfig`.

## 4. Decisions

Tech choices take the recommended option. Product choices are in section 13.

### D1. Where things are kept: two areas, built from the concepts that exist

The owner's "decoy library" is the organized place for a user's decoy files. Two concepts on main
already cover it: the project (one client) and the decoy home (this user, every client). This
plan adds named folders to both. It adds no third concept.

```text
$DECOY_HOME/                 this user, every client (default ~/.decoy; exists today)
  settings.json              this box's settings (exists)
  rules/*.yaml               GLOBAL rules (new, read-only for decoy)

<project>/                   one client (exists today)
  decoy.yaml                 the project marker (exists)
  pipelines/<name>/          pipelines (exists)
  rules/*.yaml               CLIENT rules (new, read-only for decoy)
  params/                    parameter files for this client (new, slice L1)
  layouts/                   fixed-width layouts and CSV column lists (new, L1 and group LY)
  out/                       masked output (exists)
  .decoy/library/            records that commands write: runs, saved scans (exists)
```

This folder set is fixed (D11): `decoy project new` makes all of it, and decoy reports a project
that lacks a part.

- **Authored files and records stay apart.** `rules/` and `params/` hold files a person writes
  and commits. `.decoy/library` holds records that commands write, and only `_fs.py` writes
  there. A rule file inside the record store would break that sentry and would be hidden by the
  `.decoy/.gitignore` habits. So the rule areas sit beside the record library, not in it.
- **A rule area is every `*.yaml` file directly in the folder**, in name order, at most 32 files.
  One file can hold all rules, or a team can keep one file per topic (`keys.yaml`, `pii.yaml`).
- **Client area.** `<project root>/rules/`, and only when `find_project` finds a project marker.
  A folder with no marker has no client area: on main `decoy init -o FILE` works in any folder,
  and a `rules/` folder there can belong to another tool. A `LayoutError` from the lookup on the
  `-o` path also gives no client area, as that path ignores it today. The lookup starts where
  the other commands start: `--project` or `DECOY_PROJECT`, else the current folder. The folder
  of `-o` is not used.
- **Global area.** `decoy_home() / "rules"`. `DECOY_HOME` already moves it. A team shares global
  rules by keeping that folder as a checkout or a synced folder. The other candidate, a workspace
  folder above the client projects, needs a new marker kind and a change to the project walk. See
  Q6.
- **`decoy init --rules PATH`** uses that one file and no area. **`--no-rules`** uses none.
- **Parameter files.** `params/` is where a client's values files go. 1.2a's `--param-file PATH`
  takes any path and does not change. Slice L1 adds the folder to `decoy project new` and to the
  docs. Nothing has to move: no parameter file has a set place today.
- **Saved scans, run records and job logs** keep their place in `.decoy/library` (rows 36, 38,
  42). Pipelines keep `pipelines/`.

Each read goes through `read_owned_yaml` with a 64 KiB cap per file. A file that is a link, too
large, not YAML or owned by another user is refused with fixed text. A rule can only change a
suggestion in a scaffold that the user reviews, so the trust class is the same as the project
marker.

### D2. The file format: the F16 rule model in YAML, no new format

```yaml
kind: decoy-rules/v1
rules:
  - id: ids
    select: {column: "*_id"}
    strategy: hash
    namespace: ids
  - id: bare-id
    select: {column: id}
    strategy: hash
    namespace: ids
  - id: emails
    select: {classification: email}
    strategy: faker
    provider: person_email
    deterministic: true
```

- `rules` is a list of the engine's `PolicyRule`, validated by that model. The decision keys are
  the keys of a pipeline column entry, so a user who can write a column can write a rule.
- The engine model `ProjectRules` is strict: `kind` must be `decoy-rules/v1`, at most 200 rules
  (the existing `MAX_RULES`), unknown keys refused. The engine is the only place that spells the
  tag. The CLI never writes the literal: it passes the parsed mapping to `parse_rule_set`. E1
  registers the tag in two places: the fenced tag block of the engine compatibility contract,
  section 3.1 (the tag census reads its classes from that block, through
  `tests/sentry/release/_tags.py`), and the matching format-tag row of
  `docs/frozen-surfaces.md`. `test_tag_census.py` and `test_frozen_surface_map.py` are run to
  check it; neither is edited. The format is pre-GA, and the entry says so. So `prohibit`, `default` and `disguise` are refused today and stay free
  for a later row.
- A rule id is unique inside one area (across its files). A client rule may use the id of a
  global rule. Output always names the area with the id (`client:ids`).
- One rule format in both places means a later row can let a pipeline `policy` block load the
  same file with no translation.

### D3. The precedence chain

| Order | Level | Source | Conflict rule at this level |
|---|---|---|---|
| 1 (wins) | Pipeline | the pipeline file after the user's review. A scaffold is explicit, so nothing overrides it at run time | none: one entry per column |
| 2 | Client rules | `<project>/rules/` | most specific rule wins; equal level and different decisions is an error |
| 3 | Global rules | `$DECOY_HOME/rules/` | the same |
| 4 | Decoy best effort | regex, classifier, key rules, integer-key rule (`starter_config`) | decoy's own fixed order |
| 5 | No suggestion | the `redact` fallback | none |

No separate pipeline-level rule set is needed now. The pipeline file is that level. The F16
`policy` block adds rules inside a pipeline in 1.9.

**Between areas: the nearer area wins outright.** If any client rule matches a column, the client
area decides it, and global rules are not consulted for that column. A client's broad glob beats
a global exact rule. This is the owner's statement ("a client's rules override the global ones")
and the git scope model. The note of the column lists the global rules that matched and lost.

**Inside one area: most specific wins**, by the existing registry `selector_level`:

| Level | A rule whose selector is | Example |
|---|---|---|
| 1 `exact_field` | a literal `table` and a literal `column`, nothing else | `{table: orders, column: customer_id}` |
| 2 `exact_object_or_classification` | a literal `table` alone, a `classification` alone, or both | `{classification: email}` |
| 3 `scoped_pattern` | anything else: a glob, or a `column` with no `table` | `{column: "*_id"}` |

Two matching rules of one area at the best level that give different decisions are a conflict.
`decoy init` stops and names the area, both rule ids, the column and the level
(`config.policy_rule_conflict`, the F16 code and text). Two rules that give the same decision
merge. A conflict inside the global area does not stop the run for a column that a client rule
decides.

Why not first-match-wins inside an area:

- The engine has one precedence registry and says so. A second order for the same rule model
  would make one file mean two things.
- The result does not depend on file order or line order, so several files and several authors
  cannot change a decision without a visible conflict.
- A conflict is reported, not settled by position.

The cost: a `classification` rule (level 2) beats a name glob (level 3) in the same area. A
column named `customer_id` that the scan reads as `mrn` takes a `{classification: mrn}` rule over
`{column: "*_id"}`. The note lists the rules that matched and lost, and a level 1 rule settles
any one column.

Difference from F16: a rule that matches no column is not an error here. A rule area is written
once and used on many scans. The commands of D10 report the match count of each rule.

### D4. What a selector can match at scaffold time: an allowlist of three keys

| Key | The fact it reads |
|---|---|
| `table` | the scanned table name |
| `column` | the column name |
| `classification` | the detector id of decoy's own suggestion for the column (`ColumnSuggestion.detector_id`): the regex match or the classifier hit that decided it. Empty for the fallback, the integer-key rule and a key rule, so those columns match by name only |

A rule that uses `tag`, `logical_type` or `role` is refused when the file is loaded, with fixed
text that names the rule id and the key. The reason: a scanned column has no tag and no declared
type, and `decoy init` passes no relationships. A key that can never match would fail silently.
The refusal is an allowlist in `ProjectRules`. A later row that has the fact adds the key.

Type matching is left out on purpose. The selector key `logical_type` means the type a column
declares (F06). A scan has only an inferred type, and a numeric CSV column is text at run time.
Matching a declared-type key against an inferred type would make one rule mean two things.

### D5. How a rule is applied: as a review edit

One new engine function, `apply_rules(starter, rule_sets)`, in `E:validation/starter_rules.py`.
`rule_sets` is ordered, nearest area first. Each `RuleSet` has an area name (a slug: `client`,
`global` or `file`) and its parsed files.

1. For each column of the starter config it builds the facts of D4. It asks `pick_rule` (D6) for
   each rule set in order and takes the first set that has a matching rule.
2. A column of a declared relationship is skipped. Its note gets the sentence of section 5.
3. Each other decided column becomes one `ReviewDecision` with the verdict `EDIT`. The entry is
   the rule's strategy, its namespace, and its decision flattened into review options. The
   flatten is the exact inverse of `_place` in `starter_review.py`, driven by each catalog
   option's `location`: a `column` option reads the decision member of that name, a
   `provider_config` option reads that key, and a `provider_config.ner` option named `ner_<k>`
   reads `provider_config["ner"][<k>]`. A decision member is passed only when it differs from
   the `ColumnDecision` default, so `deterministic: false` is the same as leaving it out. A
   decision member or `provider_config` key that no catalog option of the strategy reads is a
   refusal (the option is not offered).
4. One call of `apply_review` applies all decisions. So a rule gets the catalog check, the
   namespace rule (the column name when the strategy needs one and the rule gives none), the
   shared-key group rule, config validation and the profile-free plan checks.
5. It writes the rule note on each rule column (section 5) and returns a `RulesOutcome`: the new
   `StarterConfig`; one record for each column (its source, the area-qualified ids of the rules
   that decided it, and the area-qualified ids of every rule that matched and lost, with no
   limit); and the match count of each rule. `decoy rules explain` and `--json` read the
   records. The four-id limit is applied only when a scaffold note is formatted.

`apply_review` is a file-access entry point (`@entry_point`, listed in `ENTRY_POINTS` of
`E:fileaccess/__init__.py`), and `E:tests/sentry/test_file_access_entry_points.py` fails on a
public callable that reaches it without being one. So the signature is
`apply_rules(starter, rule_sets, *, file_access=None, base_dir=None)`, it carries `@entry_point`,
it passes both values to `apply_review`, and E2 adds its `ENTRY_POINTS` row. `parse_rule_set`
calls `column_entry` only, which is not on that call graph; the E1 builder confirms it with the
same sentry.

Load-time check. `parse_rule_set(area, files)` validates each file's model, checks that ids are
unique in the area, and then calls `column_entry` once for each rule with a fixed column name. It
then checks a round trip: the entry `column_entry` built, cut down to the `ColumnDecision` fields
(the `_own_decision` pattern of `_expand.py`, because the entry also holds `name`) and parsed with
`strict=False`, must equal `rule.decision()` with one allowed difference, the namespace
`column_entry` fills in (the column name) when the rule gives none and the strategy needs one.
An explicit namespace is also checked with the existing public
`decoy_engine.config.refuse_namespace_placeholder`, because `column_entry` checks only that it is
not blank and a reserved name (`decoy-set-namespace-...`) would fail after the scan. A rule that names an unknown strategy, a strategy the review does not offer, an
unknown option, a wrong type or a missing required option is refused there, with the area and the
rule id. So a rule can write exactly what a reviewer can write by hand, and nothing else. All
problems of an area are reported together.

Why not inside `starter_config`: `profiling` is below the catalog in the import layers, and
`_starter_config.py` is at 599 lines against the 600 line goal. Why not a second writer: the
review is the one place that edits a starter entry, and a rule is an edit.

### D6. One ranking of rule candidates

`pick_rule(rules, facts)` is a new public function of `E:config/policy`. It always returns the
ids of every rule that matched, collected before the ranking (as `_Expansion._field` counts
matches before it ranks). With them it returns either a pick (the decision, the level, the ids
of the agreeing rules) or a structured conflict (the two rule ids and the level). The conflict
text stays in the one template table of `_expand.py`. `apply_rules` calls it for every area on
every column, so match counts and the "matched and lost" lists are complete, also for an area
that a nearer area overrides. Only the conflict of the area that decides the column is raised.

E1 also exports `FieldFacts` and `selector_level` from `decoy_engine.config.policy`: `apply_rules`
builds the facts, and each parsed rule stores its level for `decoy rules list`. Validation
imports only that facade. `_Expansion._field` in `_expand.py` has the same ranking today (best level, then a clash
test on the canonical decision). E1 moves those lines into one private function that both use.
The F16 tests T1 to T5 cover the move. There is no second copy of the ranking.

### D7. Source marking

- The engine owns the vocabulary. A column's source is the area name of the rule set that
  decided it (`client`, `global`, or `file` for `--rules PATH`), or `decoy`, or `none`. `none` is
  a column whose suggestion has `decided_by == "fallback"`. `decoy` is every other `decided_by`.
  The mapping is one function beside `apply_rules`.
- Note of a rule column (fixed text, section 5). The notes of `decoy` and `none` columns do not
  change: they already say "The scan ...", and the fallback note already says that the scan did
  not flag the column. So no golden moves for a run with no rules.
- `decoy init --json` gains `source_counts` (one count for each source) and `rules` (for each
  area: its name, its file names, and for each rule its id, level name and match count). Both
  are additive. They are absent when no rule file is read, so guarantee 8 holds for JSON too.
- A `.decoy` scaffold keeps the `?` review mark on a rule column. See Q4.

### D8. Decoy's built-in rules and the rule format

Owner, 2026-12-10: built-in rules can be framed as a broad internal ruleset in the format the
user writes, shipped as best effort, and user rules override it.

They unify in precedence and in vocabulary, and this plan uses that:

- The F16 registry already has the two lower levels: `classification_default` and
  `global_default`. The detector descriptors (`DETECTOR_DESCRIPTORS`, from which
  `DEFAULT_STRATEGY_BY_DETECTOR` is derived) are a classification default. The `redact` fallback
  is the global default. User rules sit above both. So "user rules override decoy's best effort"
  is the order the registry already states, and rows 4 and 5 of the D3 chain are those two
  levels.
- A `StarterChoice` and a rule decision are both a strategy, a provider and a `provider_config`.

They do not unify as one data file today, and this plan does not move the table:

- A descriptor carries two things a rule cannot say: the review text, and `detected_date_format`
  (the starter writes the date format the scan found in that column; a rule has one fixed
  `provider_config`).
- The key rules and the integer-key rule read uniqueness and stored type. A selector reads names
  and labels only.
- `DEFAULT_STRATEGY_BY_DETECTOR` is pinned by a platform fixture, and the starter decision has a
  parity fixture.

Follow-on item BUILTIN-RULESET (section 12): express the descriptors as a shipped ruleset below
the global area when F16 E1 rewrites the disguise bundles in the column vocabulary. That slice
already builds `decision_for(disguise, classification)`, the same shape.

### D9. Declared keys, shared keys and E1b

| Column | What a matching rule does |
|---|---|
| Key of a declared relationship | Nothing. The declared namespace stays (INIT-FK D6: declared input wins). The note says the rule matched and was not applied |
| Member of an inferred shared key group (E1) | The rule wins. The column stays a member when its final entry is `hash` in the group's namespace: a `hash` rule with no namespace (the existing review rule fills in the group namespace) or a `hash` rule that names that namespace. Any other final entry takes the column out of the group. `apply_review` rebuilds `shared_keys` and the join claims from the final config |
| Likely unique key with the E1b alert | The rule wins. The rule sentence comes first and the alert text follows it after `Decoy's note:`. With no matching rule the E1b alert stays as it is |
| Fixed-width column, or any other | The rule is applied as written |

E1b is alert-only, so a rule is the only thing that rewrites a key. The rule is applied after
`starter_config` returns, so this table does not depend on the final text of the E1b alert.

### D10. Commands: which rules are in effect, and which rule set each column

A new command group `decoy rules`, in `C:src/decoy/cli/rules/`:

| Command | What it does |
|---|---|
| `decoy rules list` | The areas in effect for the current project, nearest first: each area's folder, its files, and each rule's id, level name and selector keys. No scan. `--json` |
| `decoy rules check` | Loads and checks every file of both areas (`parse_rule_set`). Exit 0, or exit 1 with every problem. No scan |
| `decoy rules explain SOURCES...` | Scans as `decoy init` would and prints one line for each column: its source (`client:ids`, `global:emails`, `decoy`, `none`), the strategy, and the rules that matched and lost. Writes nothing. Takes the scan flags of `decoy init`. `--json` |

"In effect for a run": rules act at `decoy init` only. After that the pipeline file is the
record, and the `# REVIEW:` note above each column says which rule set it. `decoy rules explain`
answers the question again later for the same sources. `decoy run` reads no rule.

`decoy rules explain` and `decoy init` build the result through one function (`_starter` in
`_scan_scaffold.py`), so they cannot disagree.

The shared refusal helper `refuse` and the detector `preflight` call in `_scan_scaffold.py` write
`"command": "init"` today. C2 passes the invoking command through both, with `init` as the
default for the existing caller, so a refusal from `rules check` or `rules explain` names its
own command in `--json` (the error schema defines `command` as the one the user typed).

### D11. The project layout is fixed, and decoy reports a project that does not match

Owner, 2026-12-10: "since decoy is creating files for the user, it should have an
expected/mandatory structure."

| Path | Holds | Who writes it | On main |
|---|---|---|---|
| `decoy.yaml` | the project marker | `decoy project new` | yes |
| `pipelines/` | one folder for each pipeline | `decoy init`, the user | yes |
| `rules/` | client rule files | the user | new (C1 reads it, L1 makes it) |
| `params/` | parameter files | the user | new (L1) |
| `layouts/` | fixed-width layouts and CSV column lists | the user | new (L1 makes it, group LY reads it) |
| `out/` | masked output | `decoy run` | yes |
| `.decoy/` with `library/` | records | decoy commands | yes |

One constant, `PROJECT_FOLDERS` in `C:src/decoy/cli/io/_member_file.py` (the leaf that owns
`PIPELINES_DIR` and is exempt from the member-name scan), exported through `decoy.cli.io`, lists the five folders `decoy project new` makes and the check reads: `pipelines`,
`rules`, `params`, `layouts`, `out`. It reuses the existing name constants. No second list. Three ownership rules keep the
existing guards true:

- The `rules` name is defined in `_member_file.py` from C1 on (C1 adds that one constant; L1 adds
  the list). `_areas.py` imports it. The C1 guard `test_rule_area_reader.py` therefore guards
  the act, not the name: it fails when a module other than `_areas.py` lists or reads files
  under a `rules` folder, or joins `decoy_home()` with the name.
- `PIPELINES_DIR` is guarded by `tests/sentry/io_policy/project_layout/test_member_file_names.py`
  with an allowance for `create_project` in `tests/sentry/baselines/member-name-sites-allow.json`.
  The ratchet refuses a moved allowance, and a snapshot pins the entry. So nothing moves:
  `create_project` keeps its `PIPELINES_DIR` use for `pipelines/`, and no allowance changes.
- `out` is still made through `prepare_out` (it checks containment and writes the `.gitignore`).
  The list names the folder; it does not replace that maker.

`.decoy/` is not in the list. `ensure_decoy_dir` in the same module stays its one maker, and the
G-LIB-WRITER sentry allows `DECOY_DIR` only there and in `cli/library/`. `.decoy/library` is
never made by `decoy project new`: the library store makes it owner-only on the first record, and
a plain `mkdir` first would leave it at the umask mode. A new 1.0 project has no `.decoy/library`
either, so the check never reports it.

- **`decoy project new`** makes the whole set. It already fills in what is missing when it is
  run again in a project ("Run it again later to fill in anything missing"), so
  `decoy project new .` is the repair command. No new `fix-layout` command is added. It makes
  folders only. It never moves or renames a file. This holds for the three new names only: when `rules`,
  `params` or `layouts` is already taken by something that is not a folder (a plain file in a
  1.0 project), it is left as it is, the command makes the other folders, reports the taken path
  as a soft finding and exits 0, as main does for that project today. A plain file at
  `pipelines` or `out` is refused with exit 1, as on main.
- **The check.** One function, `layout_findings(project)`, returns: each missing folder of the
  set, and each top-level folder that is not in the set. If the root cannot be listed (a root
  the user may enter but not list, which main can still show), it returns one soft finding,
  "could not list the project folders", and no error. `decoy project show` prints them with
  its existing warning list, and `decoy doctor` gets one `layout` row. The codes are
  `Descriptor`s in `io/_layout_errors.py` with a path slot, so a folder name is shown through the
  existing display boundary.
- **The doctor row never raises and never changes the exit code.** `decoy doctor` does no
  project lookup on main. The row builder, `layout_doctor_row()` in `decoy.cli.io` (the pattern
  of `scratch_doctor_row`), catches `LayoutError`, `OSError` and the `RuntimeError` that `Path.resolve()`
  raises for a link loop on Python 3.10 to 3.12. A lookup that fails (a missing `DECOY_PROJECT`
  folder, a link loop, a marker of another kind or owner) is a soft row with status `warn`
  that names the layout code. A folder with no marker is a soft `pass` row, "not in a project".
  Missing or unexpected folders are a soft row. No case is a hard requirement. A missing folder says
  `run decoy project new . in <root> to add it`, with the root that was selected, because the
  command works on the current folder and the project may have been found from a child folder
  or by `--project`. `decoy doctor` selects the project the way `decoy project show` does. An unexpected folder is a note, not a fault: a project
  also holds the user's source data, a `.git` folder and their own docs. Hidden folders and
  plain files at the top level are not reported.
- **`decoy validate` and `decoy run` do not report layout.** A warning there can change an exit
  code that a 1.0 job depends on. The check stays in the two commands a person runs to look at
  a project.
- **Existing 1.0 projects.** Nothing breaks and nothing moves. A missing `rules/` is an empty
  area. A layout file or a parameter file that sits elsewhere still works by its path. The
  project shows three missing folders in `project show` and `doctor` until the user runs
  `decoy project new .`. The exit code of `decoy doctor` on such a project is what it is on
  main (a soft row).
- **A folder with no marker** has no layout to check, as today.

### D12. Named layouts (slice group LY, outline)

Today a pipeline writes a fixed-width layout inline (`FileSource.layout`, a `FixedWidthLayout`:
`columns` and `exact_record_width`, and a column can carry a type, pad and align), and a CSV column list inline (`column_names`) or as a path
(`column_names_file`). Only `decoy scan --layout PATH` and `decoy init --layout PATH` read a
separate layout file (`C:src/decoy/cli/scanning/_layout.py`).

The group lets a pipeline name a layout that is kept in `layouts/`:

```
mask people from fixed_width("people.txt", layout: "acme-people") to ...
```

- **File format: the existing ones.** `layouts/<name>.yaml` holds what the inline `layout` key
  holds, and is validated by the engine's `FixedWidthLayout` model, so nothing is dropped
  (`_parse_layout` of `--layout` keeps only `columns`; the companion plan says how the two meet). A CSV column list is the existing one-record
  header file of `column_names_file`, kept as `layouts/<name>.csv`. No new format.
- **A name is a slug** with no path separator and no extension. It is looked up in the
  project's `layouts/` only. A name with no project marker is refused.
- **Where it is resolved: in the CLI, at the one pipeline loader, before the engine sees the
  config.** The loader replaces the name with the inline layout (or with the resolved
  `column_names_file` path). So the engine gets the explicit config it gets today. The name
  is resolved for that one invocation. The run's records do not keep the resolved layout: the
  CLI fingerprints the pipeline file as written, and the manifest holds that fingerprint, not
  the layout. To repeat a run, the user needs the pipeline and the layout file as they were, so
  both belong in git. Whether a record should also keep the resolved layout is a decision for
  the companion plan. The engine does not change: an unresolved name never reaches it, because the engine's `FileSource` refuses an
  unknown key.
- **YAML form:** `layout_name: acme-people` in a file source, in place of `layout`.
  **`.decoy` form:** a text value for the `layout:` option of `fixed_width(...)`, and a
  `columns: "name"` option for a headerless CSV.
- **`decoy scan --layout` and `decoy init --layout`** also take a name. `decoy init` then writes
  the name into the scaffold, not the inline list.
- **Commands that do not resolve** (`decoy fmt`, `decoy convert`) keep the name as written. This
  is the "load does not bind" split of the 1.2a parameter design, and the resolve step goes in
  the same opening step (`open_pipeline()`, 1.2a PP-C1).

This is an outline. LY stands on `open_pipeline()`, which is not merged, so its two slices get a
one-page companion plan and one review round before they are built. The rule slices E1 to C2 do
not depend on it.

## 5. Behavior

### Notes (fixed text; names, ids and strategy words only)

Rule column:

> Set by {area} rule {id} ({file}). The scan suggested {suggested}.{lost} Edit the rule or this
> line to change it.

- `{area}`: `client`, `global` or `file`. `{file}`: the file name only (`keys.yaml`), never a
  folder.
- `{suggested}`: the strategy of the starter entry the rule replaced.
- `{lost}`: ` Rules that also matched and lost: {ids}.` when there are any, each as `area:id`
  (at most four, then `and N more`). Empty otherwise.
- When two rules agree, `{id}` lists both.
- The rule sentence is put before a note that exists; it never replaces one. `StarterConfig.notes`
  holds one joined string for each column and has no separate parts, so no part is picked out.
  After the rule sentence comes: the note `apply_review` returned for the column, when there is
  one (the join claim of a member that stays in its group); else, for a column in
  `starter.shared_facts` that the rule took out of its group, the stored note without its join
  claim (`shared_facts[slot][0]`), so no stale claim is kept; else the column's whole starter
  note, word for word. The last two come after the fixed label `Decoy's note:`. That note is value-free today, and
  it keeps the leading-zero warning and the model evidence.

Declared key that a rule matched, added to the end of its note:

> {area} rule {id} matched this column and was not applied: it is a key of a declared
> relationship.

No new control-character fold is added. The rule sentence is fixed text plus slugs (rule ids and
area names, by the model), strategy names and a file name. `rule_areas` refuses a file name
that is not printable when it lists the area. The kept note was folded when it was written.

### CLI

- Lookup: `--rules PATH` (that file alone, area `file`), else the client area (only with a
  project marker, D1) then the global area, else no rules. `--no-rules` skips all. `--rules` with `--no-rules`, or either with
  `--preset`, is a usage error (the existing `SCAN_FLAG_WITH_PRESET` pattern).
- An area folder that does not exist is an empty area. It is not an error.
- `--rules` and `--no-rules` are not scan flags: they are not added to
  `ScanOptions.given_flags`, so `classify_tokens` reads tokens as today. The `--preset` refusal
  is its own check. The help text of `--rules` does not start like the pipeline argument's help
  (the G-ONE-PIPELINE-ARG sentry matches on that text).
- A `classification` selector is checked before the scan against the built-in detector ids.
- The files are read and checked before the scan starts.
- Every rule file that was read is a protected input. `rule_areas` returns the paths it read, and
  `decoy init` adds them to `protected_inputs` (`C:src/decoy/cli/project/_init_writes.py`) before
  the destination check and carries the list to the final write. So `-o` on a rule file is
  refused, also with `--yes`.
- The raw `--rules` argument goes through the same URL check as the source, layout and output
  arguments (`C:src/decoy/cli/init.py`), before a `Path` is made. A URL gets the fixed URI
  refusal, so a credential in it reaches no message.
- `_parse_marker` in `_project.py` catches `yaml.YAMLError`, `UnicodeDecodeError` and
  `RecursionError`. PyYAML raises a plain `ValueError` for a bad unquoted date
  (`why: 2026-02-30`). C1 adds `ValueError` to that one handler, so the file is refused as
  `rules.unreadable`. The project marker and `library.yaml` get the same fix.
- Summary, only when a rule file was read:
  `Rules: C columns set by client rules, G by global rules. Decoy best effort: D. No suggestion: F.`
  With `--rules PATH` the line is `Rules: R columns set by PATH-NAME. Decoy best effort: D. No suggestion: F.`
- Exit codes: every handled refusal here goes through the existing `refuse`, whose default is
  `EXIT_USAGE` (1): a rule file problem (with the problem lines), a conflict found after the
  scan, a reviewed config that fails validation (with the engine's value-free summary) and the
  flag conflicts. Exit 2 stays what it is today (warnings, and Click's own parser errors).

### Refusals

| Case | Code | Text holds |
|---|---|---|
| A file is a link, too large, not YAML, or another user's; over 32 files in an area | `rules.unreadable` (CLI, fixed text) | the area and the file name |
| `--rules PATH` names no file | `rules.not_found` | fixed text and the file name only, through the existing display boundary (`shown_path`) |
| `--rules` is a URL | the existing fixed URI refusal | nothing the user typed |
| Wrong `kind`, unknown key, bad id, over 200 rules, an id used twice in an area | `config.policy_block_invalid` | the area, the file name, the location (`rules[3].id`) |
| Bad selector, or a key outside the D4 allowlist | `config.policy_selector_invalid` | the area, the rule id and the key |
| Unknown detector id in `classification` | `config.policy_unknown_classification` | the area and the rule id |
| Unknown or not offered strategy, bad option, a reserved namespace | `config.entry_invalid` | the area, the rule id and the option name |
| Two rules of one area decide one column differently | `config.policy_rule_conflict` | the area, both rule ids, `table.column`, the level |
| The reviewed config fails validation | `config.entry_invalid` | problem codes and locations |

No new engine reason code. The two `rules.*` codes are CLI codes in
`C:src/decoy/cli/rules/_errors.py`.

## 6. Failure modes

| Case | What happens |
|---|---|
| No rule file in any area | No change at all (guarantee 8) |
| A rule matches no column | Not an error. Match count 0 |
| A file with an empty `rules` list | Valid. Nothing is applied. `source_counts` is still reported |
| A client rule and a global rule match one column | The client rule decides. The note lists the global rule as lost |
| A conflict in the global area on a column a client rule decides | No error for that column |
| A bad file in the global area | `decoy init` stops for every project, and names the area and the file. `--no-rules` or a fix gets past it. This is fail closed: a rule a team relies on is never skipped silently |
| A rule's strategy cannot read the column's stored type (`hash` on a float key) | The scaffold holds the rule's entry. `decoy validate` or `decoy run` reports it, as for a hand edit. Risk R3 |
| A `date_shift` rule with no `date_format` | Refused at load if the catalog requires the option. A rule cannot take the format the scan found; that stays with decoy's own date choice |
| A glob rule matches a declared key | Skipped, with the note |
| A rule makes a keyed entry in a scaffold that had none | The header shows the existing mask-secret block. No new text |
| A rule drops a shared key member out of its group | `apply_review` rebuilds the groups. A group left with one table is gone, and its join claim with it |
| Two rules of one area, same decision | Merged. Both ids in the note |
| A table or column name with a control character | Refused by the CLI as today, before any note is written |
| A header-suspect scan | Refused as today, before rules are applied |
| A file changes between the check and the scan | Each file is read once, before the scan. The parsed rules are what is applied |
| `DECOY_HOME` is not set and the home folder cannot be found | The global area is empty |
| No project marker, and a `rules/` folder of another tool in the current folder | Not read. The output equals main (IR-C18) |
| A broken project marker above the folder, with `-o FILE` | No client area, as today's `-o` path ignores the marker error. The global area still applies |
| 2 areas of 200 rules and thousands of columns | One pass, `fnmatchcase` on names. No value is read |

## 7. Acceptance tests (written first, red first)

Fixtures are written by the tests into `tmp_path`: `customers.csv` (`id`, `name`, `email`,
`signup_date`), `orders.csv` (`order_id`, `customer_id`, `amount`), 30 and 60 rows. Every cell of
the canary tests holds a seeded marker. CLI tests set `DECOY_HOME` to a folder under `tmp_path`.

### Engine

`E:tests/unit/config/policy/test_project_rules.py` (new) and
`E:tests/unit/validation/test_starter_rules.py` (new).

| Test | Input | Expected |
|---|---|---|
| IR-E1 `test_a_name_glob_rule_decides_the_column` | the two tables, one area, rule `{column: "*_id"}` to `hash` in `ids` | `orders.order_id` and `orders.customer_id` are `{"name": ..., "strategy": "hash", "namespace": "ids"}`; their source is the area name; `customers.id` is unchanged |
| IR-E2 `test_columns_no_rule_matches_are_byte_equal` | the same | every other entry and note equals `starter_config` with no rules |
| IR-E3 `test_a_classification_rule_reads_the_scan_detector` | rule `{classification: email}` to `faker` `person_email` | `customers.email` has that entry; a column with no detector does not match |
| IR-E4 `test_most_specific_rule_wins_inside_an_area` | three rules of one area on `orders.customer_id`: level 1, level 2 and level 3, different decisions | the level 1 decision; the note lists the two that lost. With the level 1 rule removed, level 2 wins |
| IR-E5 `test_equal_level_conflict_names_the_area_and_both_rules` | two level 3 rules of one area, different decisions, one column | `config.policy_rule_conflict` with the area, both ids, `orders.customer_id` and `scoped_pattern`; no `StarterConfig` |
| IR-E6 `test_equal_decisions_merge` | two level 3 rules, the same decision | applied; both ids in the note |
| IR-E7 `test_unmatched_rule_is_not_an_error` | a rule that matches nothing | no error; its match count is 0 |
| IR-E8 `test_declared_key_is_never_changed` | a declared relationship on `customer_id` with namespace `cust`, rule `*_id` to `redact` | both keys stay `hash` in `cust`; each note ends with the not-applied sentence; source is `decoy` |
| IR-E9 `test_hash_rule_without_namespace_keeps_the_shared_group` | `customer_id` in two tables (an E1 group), rule `*_id` to `hash` with no namespace; then the same rule with the group's namespace written out | in both cases both stay in the group namespace; `shared_keys` has the group; source is the area |
| IR-E10 `test_a_rule_can_take_a_member_out_of_a_group` | the same scan, level 1 rule on `orders.customer_id` to `redact` | that column is `redact`; `shared_keys` is empty; the other member's note has no join claim; the rule column's note does not hold `keeps the join` |
| IR-E11 `test_load_refuses_each_bad_rule_with_its_id` | parametrized: unknown strategy, a strategy not offered in the review, unknown option, wrong option type, missing required option, `tag` key, `logical_type` key, `role` key, unknown classification, an id twice in one area (in two files), a namespace with the reserved prefix, wrong `kind`, `prohibit` key, 201 rules | one error that lists every problem; each names the area and the rule id or the location; the code of the table in section 5 |
| IR-E12 `test_rule_flatten_round_trips_the_catalog` (E1) | for each strategy the catalog offers, a rule with each catalog option set | the rule loads; the flatten then `column_entry` gives an entry that, cut to the `ColumnDecision` fields, equals the rule's decision (with the filled-in namespace). Covers the `ner_` options of `text_mask` and `text_redact`, and a rule with no namespace on `hash` and `faker`. Nothing is applied to a starter here |
| IR-E12b `test_a_rule_equals_a_hand_edit` (E2) | for each offered strategy: `apply_rules` with one level 1 rule, and `apply_review` with the same `EDIT`, on one starter in one environment | the same entry, or the same coded refusal (a numeric strategy that needs a type declaration on a text column, an NER strategy with no model installed). No case is required to succeed |
| IR-E13 `test_output_is_value_free` | three different markers: one in every cell, one in a rule's `why`, one as the value of an offered text option (`redact_with` on a `redact` rule); one bad rule file with a marker in a strategy name | the option marker is in the config at that one field and nowhere else. The cell and `why` markers are nowhere. No marker is in a note, the sources, the match counts, any error text, or the log records of the call |
| IR-E14 `test_sources_cover_every_column` | a scan with a regex column, a fallback column, a key column, a client rule column and a global rule column | the source map has every `(table, column)`; values are `decoy`, `none`, `decoy`, `client`, `global` |
| IR-E15 `test_pick_rule_and_expand_policy_agree` | for a grid of selectors and two decisions: `pick_rule` and `expand_policy` on a one-column config with the same rules | the same decision, level and conflict result. The grid uses only rules that match the column, because `expand_policy` refuses an unmatched rule and `pick_rule` does not. Pins D6 |
| IR-E16 `test_a_rule_note_is_one_line` | a shared key whose table name holds a tab; a rule set with a printable file name | the kept note has a space in place of the tab, as today; no rule note has a line break |
| IR-E17 `test_nearer_area_wins_outright` | client: `{column: "*_id"}` to `redact`. global: `{table: orders, column: customer_id}` to `hash` (level 1) | `orders.customer_id` is `redact`, source `client`; the note lists `global:` and the lost id. With the client set removed, the global rule decides |
| IR-E18 `test_a_global_conflict_under_a_client_rule_is_not_an_error` | two conflicting global rules on `orders.customer_id`, one client rule on it; then the same with no client rule | applied with no error; then `config.policy_rule_conflict` naming `global`. With a third global rule that matches and agrees with neither: all three have match count 1 and all three are in the client column's lost list |
| IR-E19 `test_same_id_in_two_areas_loads` (E1) | `ids` in client and in global | both areas load |
| IR-E19b `test_same_id_in_two_areas_is_named_with_its_area` (E2) | the same, applied | notes, column records and match counts name `client:ids` and `global:ids` |

### CLI

`C:tests/e2e/init_scan/test_init_rules.py` and `C:tests/e2e/rules/test_rules_commands.py` (new).
Each test runs the command through the `CliRunner`. Line checks are exact matches on the named
lines.

| Test | Command | Expected |
|---|---|---|
| IR-C1 `test_client_rules_set_the_id_columns` | a project with `rules/keys.yaml` (the `ids` and `bare-id` rules of D2); `init customers.csv orders.csv --has-header -o p.decoy` | the lines `    id : hash in ids ?`, `    order_id : hash in ids ?`, `    customer_id : hash in ids ?`; the line above each starts with `    # REVIEW: Set by client rule` and names `keys.yaml` |
| IR-C2 `test_yaml_scaffold_has_the_same_entries` | the same, `-o pipeline.yaml` | the loaded YAML has the three `hash` entries in `ids`; the first line of the comment block above each starts with `      # REVIEW: Set by client rule` (a long note wraps) |
| IR-C3 `test_run_on_the_scaffold_keeps_the_join` | the IR-C1 and IR-C2 scaffolds, marks removed; `validate config`, then `run --mask-secret` | both exit 0; every masked `orders.customer_id` is in the masked `customers.id` set; one source key maps to one masked key in both files. This is the INIT-FK-Q2 layout |
| IR-C4 `test_no_rules_changes_nothing` | the same sources with empty areas; then `--no-rules` with files in both areas | the scaffold bytes and the `--json` object equal a run on main (no `source_counts`, no `rules`) |
| IR-C5 `test_rules_flag_names_one_file_and_skips_the_areas` | `--rules other.yaml`, with files in both areas | only `other.yaml` is applied; the note says `file rule`; `--rules missing.yaml` is exit 1 with the fixed text of section 5 and no output file |
| IR-C6 `test_bad_rule_file_stops_before_the_scan` | a client file with two bad rules (one is a reserved namespace); the sources replaced by a path that would fail the scan | exit 1; both problems printed with `client` and the file name; no scan error; nothing written |
| IR-C7 `test_conflict_is_reported_with_both_rule_ids` | two level 3 client rules that differ | exit 1; `config.policy_rule_conflict`; `client`, both ids and `orders.customer_id`; nothing written |
| IR-C8 `test_json_reports_sources_and_rule_matches` | IR-C1 with `--json` | `source_counts` has `client == 3` and sums to the column count; `rules` has the client area with `keys.yaml`, `ids` (match count 2, `scoped_pattern`) and `bare-id` (1) |
| IR-C9 `test_summary_line` | IR-C1, human output | the `Rules:` line of section 5 with the same numbers |
| IR-C10 `test_untrusted_or_linked_rule_file_is_refused` | a symlink in `rules/`; a file over 64 KiB; 33 files; a file whose name holds a newline | exit 1, `rules.unreadable`, fixed text, nothing written |
| IR-C11 `test_no_value_in_any_output` | the three markers of IR-E13 | the cell and `why` markers are in no stdout, stderr, `--json` or scaffold, for `init` and for `rules explain`. The option marker is only in the scaffold, as the option of that one column |
| IR-C12 `test_rules_flags_with_preset_are_refused` | `--preset x --rules f`; `--rules f --no-rules` | exit 1, usage text |
| IR-C13 `test_client_rule_overrides_global_rule` | global `rules/keys.yaml` under `DECOY_HOME`: `*_id` to `hash` in `ids`. Client: `{column: customer_id}` to `hash` in `customers` | `customer_id : hash in customers ?` under a `Set by client rule` note that lists `global:ids` as lost; `order_id : hash in ids ?` under a `Set by global rule` note |
| IR-C14 `test_global_rules_apply_in_every_project` | two projects, one global area | both scaffolds have the global rule's entries |
| IR-C15 `test_rules_list_shows_both_areas` | `decoy rules list` and `--json` in the IR-C13 project | the client area first, then the global area; each with its files and rule ids, level names and selector keys; no `why` text |
| IR-C16 `test_rules_check_reports_every_problem` | `decoy rules check` with one bad rule in each area | exit 1; both problems, each with its area and file; with `--json` the error has `"command": "rules check"`; with good files exit 0. A `rules explain --json` preflight failure has `"command": "rules explain"` |
| IR-C17 `test_rules_explain_matches_init` | `decoy rules explain customers.csv orders.csv --has-header --json` in the IR-C13 project, then `init --json` | one entry for each column with its source and strategy; the same sources and strategies as the `init` scaffold; no file written. With five global rules that lose on one column, all five ids are in that column's entry (the scaffold note lists four and `and 1 more`) |
| IR-C19 `test_a_rule_file_is_never_the_output` | `init a.csv --has-header --rules keys.yaml -o keys.yaml --yes`; then `-o rules/keys.yaml --yes` in a project whose client area holds that file | exit 1 both times; the rule file's bytes are unchanged |
| IR-C20 `test_a_url_in_the_rules_flag_shows_no_credential` | `--rules https://user:pw@host/r.yaml`, human and `--json` | the fixed URI refusal; `user` and `pw` are in no output |
| IR-C21 `test_a_bad_yaml_date_is_a_refusal` | a rule file with `why: 2026-02-30` unquoted; `rules check`, then `init` | exit 1, `rules.unreadable`, no traceback, nothing written |
| IR-C18 `test_a_folder_with_no_marker_has_no_client_area` | an unmarked folder that holds `rules/x.yaml` with content of another tool (not `decoy-rules/v1`); empty global area; `init a.csv --has-header -o p.yaml` | exit 0; the scaffold bytes and the `--json` object equal main |

### Fail-before proof

IR-E1, IR-C1 and IR-C3 run red on the bases. Expected red for IR-C3 without rules:
`customers.id` and `orders.customer_id` are in different namespaces (or `orders.customer_id` is
`redact`), so no masked order key is in the masked customer set. The builder records the red
output in the slice report.

### Mutations

| Mutation | Test that goes red |
|---|---|
| Apply rules in file order (first match wins) | IR-E4 |
| Break a tie by file order | IR-E5 |
| Merge both areas and rank by specificity only | IR-E17, IR-C13 |
| Raise a global conflict for a column a client rule decides | IR-E18 |
| Let a rule edit a declared key | IR-E8 |
| Give a `hash` rule the column name as namespace on a group member | IR-E9 |
| Skip the load-time catalog check | IR-E11 |
| Write the rule decision with `build_entry` only, with no review | IR-E11 (not offered strategy), IR-E8 |
| Accept `tag` in a selector | IR-E11 |
| Put the rule's `why` in the note or in `rules list` | IR-E13, IR-C11, IR-C15 |
| Put the file's full path in the note | IR-C1 |
| Change the note of a column no rule matched | IR-E2, IR-C4 |
| Report `source_counts` when no file was read | IR-C4 |
| Read the rule files after the scan | IR-C6 |
| Read the areas when `--rules PATH` is given | IR-C5 |
| Read `rules/` in a folder with no project marker | IR-C18 |
| Leave the rule files out of `protected_inputs` | IR-C19 |
| Print the raw `--rules` argument in the not-found refusal | IR-C20 |
| Flatten every `provider_config` key by name (no `ner_` inverse) | IR-E12 |
| Apply a rule by another path than the review `EDIT` | IR-E12b |
| Call `apply_review` from a function that is not an entry point | `tests/sentry/test_file_access_entry_points.py` |
| Keep a second ranking in `pick_rule` that differs from `_expand.py` | IR-E15 |
| Build `rules explain` from its own decision code | IR-C17 |

### Class table

| # | Class | Where it applies | Structure that closes it | Proof |
|---|---|---|---|---|
| 1 | Value-bearing output | rule notes, refusals, `--json`, `rules list`, logs | notes are fixed text plus slugs, names and strategy words; refusals come from the registry and from `ReviewInputError`, which hold no value; `why` and `provider_config` are never formatted | IR-E13, IR-C11, IR-C15 |
| 2 | Cleanup on an exit path | none added: files are read once into memory; `decoy init` still writes once, last | n/a | IR-C6, IR-C7 (nothing written) |
| 3 | State and concurrency | none: a pure function of a `StarterConfig` and rule sets | n/a | n/a |
| 4 | Route parity | the YAML and `.decoy` scaffolds; `init` and `rules explain` | both scaffolds render the one reviewed `StarterConfig`; both commands call `_starter` | IR-C1, IR-C2, IR-C17 |
| 5 | Referential integrity | declared keys and shared key groups | declared keys are skipped; groups are rebuilt by `apply_review` | IR-E8, IR-E9, IR-E10, IR-C3 |
| 6 | Untrusted producer | rule files; names from file headers | `read_owned_yaml`; the strict model; the control-character fold | IR-C10, IR-E11, IR-E16 |
| 7 | Check then use | rule files | read once before the scan; the parsed object is what is applied | IR-C6 |
| 8 | Weak tests | tests that only see that a note exists | exact entries and lines; IR-C3 reads the masked files of a real run | the mutation table |
| 9 | Refactor drift | the ranking moved out of `_Expansion._field` | one function, two callers | F16 T1 to T5, IR-E15 |
| 10 | Frozen contract drift | engine public names, scaffold goldens, `--json`, the project layout | section 10 | the public census and signature sentries, IR-C4 |

## 8. Design notes, choke points and placement

- **Principle and pain.** One writer for an edited starter entry. Without it a rule path and the
  review path would each decide namespaces and key safety, and they would drift.
- **Pattern followed.** `finding_review.py`, which also turns a list of verdicts into review
  decisions and calls into the starter review. For the areas: git config scopes.
- **One place per fact.** The rule model and selector: `config/policy`. The precedence inside an
  area: `selector_level`. The ranking: one function in `_expand.py`. The area order: the order of
  the `rule_sets` argument, built in one CLI function. The entry shape: `column_entry` and
  `build_entry`. The selector-key allowlist: one constant in `ProjectRules`. The folder name
  `rules`: one constant in `C:src/decoy/cli/io/_member_file.py` (D11). The file count cap and the
  byte cap: one constant each in `C:src/decoy/cli/rules/_areas.py`. The `kind` tag and the rule cap: the engine.
- **Choke point.** `apply_rules` is the only function that applies a rule to a starter, and it
  edits only through `apply_review`. `rule_areas(project)` in `_areas.py` is the only function
  that finds and reads rule files. `decoy init`, `rules list`, `rules check` and `rules explain`
  all call it.
- **Guard.** IR-E12 and IR-E12b walk the strategy catalog, so a new strategy or option is covered when it is
  added. The YAML read is covered by the existing
  `C:tests/sentry/io_policy/test_config_load_choke_point.py`: rule files are read through
  `read_owned_yaml`, the reader that sentry already lists. A second `yaml.safe_load` turns it
  red. A new sentry test `C:tests/sentry/io_policy/test_rule_area_reader.py` walks the syntax
  tree and fails when a module other than `_areas.py` lists or reads files under the `rules`
  folder constant or joins `decoy_home()` with it (D11 says why the name itself may be imported). Mutation: read `rules/` in `_scan_scaffold.py` directly.

| New file | Directory | Beside |
|---|---|---|
| `E:config/policy/_project_rules.py` (`ProjectRules`, the selector-key allowlist) | `config/policy/` (7 modules after it) | `_policy.py` |
| `E:validation/starter_rules.py` (`parse_rule_set`, `apply_rules`, `RuleSet`, `RulesOutcome`) | `validation/` | `starter_review.py`, `finding_review.py` |
| `E:tests/unit/config/policy/test_project_rules.py`, `E:tests/unit/validation/test_starter_rules.py` | existing test folders | the F16 and review tests |
| `E:changelog.d/init-rules-model.md` (E1), `E:changelog.d/init-rules.md` (E2) | `changelog.d/` | other fragments. The fragment gate needs one in each feature PR |
| `C:src/decoy/cli/rules/__init__.py`, `_areas.py` (lookup and trusted read), `_errors.py`, `_commands.py` (`list`, `check`, `explain`) | `cli/rules/` (new package, placed by the existing "Command module" row of `C:CODEMAP.md`; C1 adds the literal path `src/decoy/cli/rules/` to a cell of that row, which the package map sentry looks for; no new row, so the `KINDS` check of `tests/sentry/layout/test_codemap_paths.py` does not move) | `cli/project/`, `cli/library/` |
| `C:tests/e2e/init_scan/test_init_rules.py`, `C:tests/e2e/rules/test_rules_commands.py`, `C:tests/sentry/io_policy/test_rule_area_reader.py` | existing test folders, and `tests/e2e/rules/` | `test_init_decoy.py` |
| `C:docs/guides/rules/README.md` | `docs/guides/rules/` | the other topic folders of `docs/guides/` |

Changed: `E:config/policy/_expand.py` (the ranking function and `pick_rule`, about 45 lines; the
file is 503 lines), `E:config/policy/__init__.py` and `E:validation/__init__.py` (exports), `E:fileaccess/__init__.py`
(the `ENTRY_POINTS` row for `apply_rules`, in E2),
`E:contracts/stability.py` (each new `config.policy` and `validation` name is listed one by one in
`EXPERIMENTAL_OBJECTS`, with the docstring marker that registry needs; a package with no entry is
internal by default), `docs/compatibility-contract.md`, `docs/frozen-surfaces.md`, `E:CODEMAP.md`; `C:src/decoy/cli/project/_scan_scaffold.py` (the call,
the counts, the summary; about 50 lines), `C:src/decoy/cli/init.py` (two options), the CLI app
module that registers command groups, `C:CHANGELOG.md`, `C:docs/cli-reference.md`,
`C:CODEMAP.md`. In L1: `C:src/decoy/cli/io/_member_file.py` (`PROJECT_FOLDERS`), `io/_project.py`
(`layout_findings`, `layout_doctor_row`; the file is 251 lines), `io/_layout_errors.py` (the codes), `io/__init__.py`
(exports), `C:src/decoy/cli/project/_new.py`, `_show.py`, `C:src/decoy/cli/cockpit.py` (one line
for the doctor row), `tests/e2e/project_layout/test_init_project.py`,
`test_no_stray_files.py` and `test_project_group.py` (they pin what `project new` makes and repairs), and the layout docs. If L1 adds a
member to the `--json` of `project new` or `project show`, it regenerates
`tests/fixtures/release_freeze/json-shapes.json` and adds the `CHANGELOG.md` line that
`scripts/release/check_shape_changelog.py` needs.

`starter_review.py` (553 lines) and `_starter_config.py` (599 lines) are not edited. If the
builder finds it must edit either, it stops and reports.

Imports. `validation/starter_rules.py` imports `config.policy`, `profiling` (public names) and
`validation.starter_review`. It imports no private module of another package. `config.policy`
does not import `validation` or `profiling`. `cli/rules` imports `decoy.cli.io` and
`decoy.distribution.layout.decoy_home`.

New public names. Engine: `ProjectRules`, `pick_rule`, `RulePick` (`config.policy`);
`parse_rule_set`, `apply_rules`, `RuleSet`, `RulesOutcome` (`validation`). Each of these
names is marked experimental by its own `EXPERIMENTAL_OBJECTS` entry (row EXPERIMENTAL-TIER),
because F16 E3 has not shipped. `FieldFacts` and `selector_level` join the `config.policy`
exports. CLI: the options `--rules` and `--no-rules`, the command group `decoy rules`
with three commands, the JSON members `source_counts` and `rules`, the folder name `rules/` in a
project and in the decoy home, two `rules.*` codes. In L1: the folder names `params/` and `layouts/`, the `layout` doctor row. In LY: the
config key `layout_name` and the `.decoy` option values.

## 8a. Enumerations

### Exit paths

- `parse_rule_set`: the parsed set, or one error that lists every problem of the area.
- `apply_rules`: a `RulesOutcome`, a rule conflict (one error with every conflicting column), or
  the `ReviewInputError` of `apply_review` (a reviewed config that fails validation).
- `decoy init`: exits as today, plus exit 1 (`EXIT_USAGE`) for a rule file problem (before the
  scan) and for a conflict or a failed reviewed config (after the scan, before the write).
- `decoy rules list` and `check`: exit 0, or exit 1 for a rule file problem. `explain`: the exits
  of the scan path of `decoy init`, with no write.

### Routes

- One applier: `apply_rules`. One CLI caller: `_starter` in `_scan_scaffold.py`, reached by
  `decoy init` and by `decoy rules explain`.
- One finder and reader of rule files: `rule_areas` in `cli/rules/_areas.py`, with four callers.
- Two renderers of one reviewed config: `render_scaffold` (YAML) and `decoy_scaffold` (`.decoy`).
- Not touched: `decoy init --preset` (no scan), `decoy scan`, `decoy run`, `decoy.mask()`.

### FK shapes

- A declared relationship key: never changed (D9).
- An inferred shared key group: a rule wins; the group is rebuilt.
- A key and its referrers under different names (`id`, `customer_id`): joined when the rules give
  them one namespace (IR-C3).
- Composite keys and self-references: each column is matched alone. No composite rule.

### Fields

- Read: `StarterConfig.config`, `.notes`, `.suggestions` (`table`, `column`, `detector_id`,
  `decided_by`, `is_key`, `strategy`), `.shared_keys`. Rule fields: `id`, `select`, the decision
  keys.
- Never formatted into output: `PolicyRule.why`, `provider_config` values.
- Not read: any cell value, `FieldStats`, samples.
- New: `RulesOutcome.starter`, `.columns` (the per-column records), `.matches`.

### Output surfaces

- The scaffold text (YAML and `.decoy`): the entry and note of a rule column, and the added
  sentence on a declared key.
- `decoy init` human summary (one line) and `--json` (`source_counts`, `rules`).
- `decoy rules list`, `check`, `explain`: human and `--json`.
- Refusal text on stderr. Engine log lines: none added.
- Masked output files: no change.

## 8b. Reuse inventory

| Need | Reused | New |
|---|---|---|
| The rule model, its strict checks, the caps | `PolicyRule`, `ColumnDecision`, `Selector` (`E:config/policy`) | `ProjectRules`: `kind`, the list, the selector-key allowlist |
| Matching a rule to a column | `matches`, `FieldFacts` (`_selectors.py`) | none |
| Precedence inside an area | `selector_level` (`_precedence.py`) | none |
| Best level and clash test | the ranking lines of `_Expansion._field`, moved into one function | `pick_rule`, a thin public caller |
| Writing an edited column entry | `apply_review` with `EDIT`, `column_entry`, `build_entry` | the flatten of a decision into review options, the inverse of `_place`, driven by the catalog `location` |
| Declared key safety, shared key groups, join claims | `apply_review` (`pin_key_entry`, `_derived_groups`, `_write_join_claims`) | none |
| Validation of the result | `check_starter_config`, `run_config_only_checks` (inside `apply_review`) | none |
| Refusal codes and text | `config.policy_*`, `config.entry_invalid` | two CLI codes, `rules.unreadable` and `rules.not_found` |
| The client area's root | `find_project` | the folder name `rules` |
| The global area's root | `decoy_home()` | none |
| A trusted read of a small YAML file | `read_owned_yaml` | none |
| The scan and the scaffold for `rules explain` | `build_scaffold` and `_starter` | a per-column table printer |
| Control characters in a note | the fold `_starter_config.py` already applied to the kept note; slugs and a printable file name in the rule sentence | none: no third copy of the regex |

## 9. Slices

| # | Repo | What | Size (source + tests) | Depends on | Full suite |
|---|---|---|---|---|---|
| E1 | engine | `ProjectRules`; the ranking function and `pick_rule`; `parse_rule_set` with the load-time catalog check and the per-area id check; IR-E11, IR-E12, IR-E15, IR-E19; exports, stability entries, the format tag rows; its own fragment `changelog.d/init-rules-model.md` | about 190 + 300 | none | yes: a public package grows |
| E2 | engine | `apply_rules` over ordered rule sets, the notes, `RulesOutcome` and the source map; IR-E1 to IR-E10, IR-E12b, IR-E13, IR-E14, IR-E16 to IR-E18, IR-E19b; its own fragment `changelog.d/init-rules.md`; the CODEMAP row | about 200 + 420 | E1; INIT-FK E1b merged (its alert is in the notes that E2 keeps) | yes: public names and an entry point are added. One suite for both if E1 and E2 merge as one train |
| - | engine | release and repin by the engine repin checklist | - | E2 | - |
| C1 | CLI | `cli/rules/_areas.py` and `_errors.py` (both areas, the trusted read, the caps), the two `init` options, the call in `_starter`, `source_counts`, `rules`, the summary line; the area-reader sentry; IR-C1 to IR-C14, IR-C18 to IR-C21 (the `rules check` half of IR-C21 is in C2); `CHANGELOG.md` | about 260 + 480 | the engine release; INIT-FK C1 merged (it owns part P and the same lines of `_scan_scaffold.py`) | yes if it carries the pin |
| C2 | CLI | `decoy rules list`, `check`, `explain`; IR-C11 (explain half), IR-C15 to IR-C17; the guide `docs/guides/rules/README.md`, the CLI reference, a `decoy rules` example in the root help and a row in the README command table (both are checked by `tests/unit/test_surface_docs_consistency.py`), the roadmap row | about 200 + 300 | C1 | no |
| L1 | CLI | the layout slice (D11): `PROJECT_FOLDERS`; `decoy project new` makes `rules/`, `params/` and `layouts/` too; `layout_findings`; the `layout` row of `decoy doctor` and the findings in `decoy project show`, which also shows the global area's folder; the layout docs. No file moves. IR-L1 to IR-L5 | about 120 + 220 | C1 | no |
| LY-C1 | CLI | named layouts in YAML (D12): `layout_name`, the resolve step at the loader, `--layout NAME` on `scan` and `init`, the refusals | about 220 + 350 | L1; 1.2a PP-C1 (`open_pipeline()`); a one-page companion plan | no |
| LY-C2 | CLI | named layouts in `.decoy`: the text value of `layout:`, `columns: "name"`, `fmt` and `convert` keep the name; the language guide | about 150 + 250 | LY-C1 | no |

Order: E1, E2, release, C1, C2, then L1, then LY-C1 and LY-C2. E1 and E2 are one slice if the builder's source size is
320 lines or fewer. Stop rule: a slice that passes its source size by half stops and reports.

L1 is separate on purpose. It is the only slice that changes what a 1.0 command writes
(`decoy project new` makes three more folders) and prints (`project show`, `doctor`). The rule
areas work without it: an area folder is made by the user, and a missing folder is an empty
area. L1 no longer waits for 1.2a: it makes folders and reports, and reads no parameter.

L1 acceptance tests, in `C:tests/e2e/project_layout/test_fixed_layout.py` (new):

| Test | Command | Expected |
|---|---|---|
| IR-L1 `test_project_new_makes_the_whole_layout` | `decoy project new acme` | `pipelines`, `rules`, `params`, `layouts` and `out` exist (the five names are written in the test, not read from `PROJECT_FOLDERS`), and `.decoy/` as today; `.decoy/library` does not exist |
| IR-L2 `test_project_new_fills_in_an_old_project` | a project with only the 1.0 folders and a file in each; `decoy project new .`. Then, for each of `rules`, `params`, `layouts`: a 1.0 project where that name is a plain file | the three new folders exist; every old file has the same bytes and path; exit 0. In the second case the file keeps its bytes, the other two folders are made, the taken path is reported, exit 0. A plain file at `pipelines` or at `out`: the file keeps its bytes and the exit is 1, as on main |
| IR-L3 `test_show_and_doctor_report_missing_folders` | `project show` and `doctor` in a 1.0 project, human and `--json` | each missing folder is named with the `decoy project new .` hint and the project root; the exit code of each command equals main's on the same project. Also run from `pipelines/orders/` and with `--project` from another folder: the hint names the selected root. Also with a root that can be entered but not listed (POSIX only): a soft "could not list" finding, no traceback, main's exit code |
| IR-L3b `test_doctor_survives_a_broken_project_lookup` | `doctor` with `DECOY_PROJECT` set to a missing folder; then set to a link loop; then from a folder under a `decoy.yaml` with `kind: other/v1` | no traceback; the exit code, `hard_failed` and overall status equal main; the `layout` row is soft |
| IR-L4 `test_an_unexpected_folder_is_a_note` | a project with `data/`, `.git/` and `notes.txt` | `data` is listed as a note; `.git` and `notes.txt` are not; exit codes as on main |
| IR-L5 `test_validate_and_run_do_not_report_layout` | `validate config` and `run` in a 1.0 project | stdout, stderr, `--json` and the exit code equal main |

Mutations: drop a folder from `PROJECT_FOLDERS` (IR-L1); move a file in `project new`
(IR-L2); report layout from `validate` (IR-L5); list hidden folders (IR-L4); let the doctor
row raise on a `LayoutError` (IR-L3b); make `.decoy/library` in `project new` (IR-L1).

Masked output from this row: none. No strategy changes what it writes.

Every brief carries: sections 2, 4, 5, 7 and 8 of this plan; the review bar of section 2
(regression, crash or value leak only); the commit rules; the test scope block of `testing.md`;
a pointer to `TEST-RUNBOOK.md`. Builders run T0 and T1 on a test node, never on the devbox.

```text
E1  Tiers: T0, T1, T3 because public package surface
    Named tests: tests/unit/config/policy/, tests/unit/validation/test_starter_review.py
    Guards: tests/sentry/release/test_public_census.py, test_public_signatures.py,
            tests/sentry/layout/test_package_fanout.py, tests/sentry/test_module_size.py,
            tests/sentry/release/test_tag_census.py, test_frozen_surface_map.py,
            the import-layer test, scripts/dev/check_fragment.py
E2  Tiers: T0, T1, T3 because public names and a file-access entry point
    Named tests: tests/unit/validation/, tests/unit/profiling/starter/,
                 tests/unit/profiling/test_starter_config.py
    Guards: tests/sentry/test_file_access_entry_points.py,
            tests/sentry/release/test_public_census.py, test_public_signatures.py
C1  Tiers: T0, T1, T3 if it carries the pin
    Named tests: tests/e2e/init_scan/, tests/e2e/test_init_scaffold_roundtrip.py,
                 tests/unit/cli_lang/test_scaffold.py
    Guards: tests/sentry/scan/test_one_scan_call.py,
            tests/sentry/io_policy/test_config_load_choke_point.py,
            tests/sentry/io_policy/test_rule_area_reader.py, tests/sentry/layout/
C2  Tiers: T0, T1
    Named tests: tests/e2e/rules/, tests/e2e/init_scan/test_init_rules.py
    Guards: tests/sentry/scan/test_one_scan_call.py, tests/sentry/release/ (command census),
            tests/unit/test_surface_docs_consistency.py
L1  Tiers: T0, T1
    Named tests: tests/unit/project_layout/, tests/e2e/project_layout/
    Guards: tests/sentry/io_policy/test_layout_errors.py, test_pipeline_argument.py,
            test_library_writer.py (G-LIB-WRITER),
            tests/sentry/io_policy/project_layout/test_member_file_names.py
LY  set by its companion plan
```

## 10. Frozen contracts and goldens

| Surface | Moves? |
|---|---|
| Masked output, determinism goldens, testflight fingerprints | no |
| The pipeline config schema and its snapshot | no. A rule file is not a pipeline config |
| `starter_config` and its parity fixture | no. It is not edited |
| `expand_policy` behavior | no. One private function is extracted; F16 T1 to T5 and IR-E15 hold it |
| Engine public names | additive; each new name has its own experimental entry in `contracts/stability.py` |
| The engine tag census and frozen-surface map | one new tag, `decoy-rules/v1`, registered in E1 |
| Engine reason registry | no new code |
| `C:tests/fixtures/init_scaffold/three-sources.*` | no (no rule file in that test; the test harness sets `DECOY_HOME`, so no global area leaks in. C1 checks this and sets it in the fixture if it is not set) |
| `decoy init --json` | two members, present only when a rule file is read |
| `decoy init` options; the command list | two new options; one new command group. The command census and the CLI reference move, by design |
| The project layout that `decoy project new` writes | L1 only: three more folders (owner 2026-12-10) |
| `decoy project show` and `decoy doctor` output | L1: layout findings. Exit codes do not move. A changed `--json` shape moves the release-freeze shapes file, with a CHANGELOG line |
| The pipeline config schema as the CLI reads it | LY only: `layout_name` and the text `layout:` value, resolved before the engine. The engine schema does not move |
| The record library (`.decoy/library`) and its sentries | no |
| The decoy home | read only. No new home write, so the home-write snapshot test (AT-J7) does not move |
| The `.decoy` grammar | no |

Anything else that moves is a stop and a report.

## 11. Risks

| # | Risk | Likelihood | Answer |
|---|---|---|---|
| R1 | A user expects a name glob to beat a detector rule in the same area | medium | D3: the note lists the rules that lost; a level 1 rule settles it; `rules explain` shows it before any file is written; the guide has this exact case |
| R2 | One namespace for every id column gives equal tokens to equal values of unrelated keys (order 5 and customer 5) | certain when the user writes that rule | The guide says so and shows the other form: one rule and one namespace for each key family. No source value is exposed either way |
| R3 | A rule's strategy cannot read a column's stored type, or two files store one key as text and as an integer, so `hash` gives different tokens | medium for mixed CSV and Parquet | Not checked here (non-goal). `decoy validate` and `decoy run` report a type that cannot be read. The guide names the mixed-type case. The INIT-FK 1.x item for a shared type-family rule covers it |
| R4 | A strategy the review does not offer cannot be a rule target | low | By design (D5: an allowlist). The refusal names the rule. Offering a strategy in the review offers it to rules. Today no strategy offers `allow_collisions`, so a rule that sets it to true is refused; the guide says so |
| R5 | A rule file is later wanted as a pipeline `policy` source and the formats have drifted | low | D2: the rule is the F16 `PolicyRule` itself, not a copy |
| R6 | F16 work edits `_expand.py` at the same time | low: E2a and E2b are merged; E3 edits `_pipeline.py` | The extraction is one hunk; the second to merge rebases |
| R7 | INIT-FK C1 and this C1 both edit `_scan_scaffold.py` | certain | Order: INIT-FK C1 first (it is 1.0). This C1 reads the engine's `DECIDED_BY` that part P brings |
| R8 | A global rule changes a scaffold and the user does not know the global area exists | medium | Every rule note names the area and the file; the summary line counts global columns; `rules list` shows the folder; `--no-rules` turns it off |
| R9 | The same sources give different scaffolds on two boxes with different global areas | medium | By design for a per-user scope. The scaffold's notes record which rules decided. A team that needs one result keeps the rules in the client area, which is in the project's git. Q6 covers a shared global area |
| R10 | "Library" now means two things in talk: the record library and the owner's wider sense | medium | The docs keep "record library" for `.decoy/library` and say "rule areas" and "project folders" for the rest. Q6 asks the owner about the name |

### Pre-mortem

"The row shipped and a team's `*_id` rule did nothing." Likely causes: the column
names use another case (`Customer_ID`; the glob is case-sensitive, as in F16), a
`classification` rule at level 2 won, or the file was in a folder that is not an area. All three
show in `decoy rules list` and `decoy rules explain`. The guide says to run them first.

## 12. Follow-on items (not in this row)

- **INIT-FK-DISCOVER.** Foreign key discovery by trial joins across the scanned files, on DuckDB
  (already an engine dependency): for each pair of key-named columns, count how many distinct
  child values are in the parent. Output is value-free: table and column names, distinct counts
  and a containment ratio in buckets. The result is a review note and a suggested shared
  namespace, never a declared relationship. It sits in the decoy best-effort level, so a user
  rule still wins over it. It needs its own plan: the survey in
  `E:docs/plans/2026-11-05-scan-multi-fk-discovery.md` section 7 is the start, and Rostin et al.
  (WebDB 2009) warn that small surrogate keys match by accident.
- **BUILTIN-RULESET.** D8: the detector descriptors as a shipped ruleset, with F16 E1.
- **INIT-RULES-LANG.** A `.decoy` spelling for rules, planned with the F16 CLI work so the
  pipeline `policy` block and the rule areas get one syntax (Q1).
- **DETECT-PROFILES.** Custom detectors in a rule area (Q3).
- **PARAMS-BY-NAME.** `--param-file NAME` found in `<project>/params/`, the same way group LY
  finds a layout by name, and a global `params/` area if a use appears. It belongs to the 1.2a
  work, after PP-C1.
- **A global `layouts/` area** in the decoy home, if a use appears.
- **A shared global area** above the client projects (Q6).
- **Scaffold-time type matching**, once a scanned column has a declared-type fact (D4).
- **Rules in `decoy scan` output**, if scan ever prints a suggested strategy.

## 13. Questions for the owner

Q1 to Q7 are answered (owner, 2026-12-10, about 16:20 CST): the recommended option for each,
and for Q6 "home folder plus project folders". The text of each is kept as the record. Q8 and
Q9 are open, each with a recommended answer that the plan is written to. None blocks E1.

- **Q1. Are rule files YAML or `.decoy`?** Recommended: YAML now, in the existing engine rule
  model, and a `.decoy` spelling as the follow-on INIT-RULES-LANG. Reason: the rule model, its
  checks and its precedence exist and are tested. A `.decoy` rule file needs new grammar (a file
  that is not a pipeline, a `rule` statement, a selector form), and the F16 CLI slices must give
  the `policy` block a `.decoy` form anyway. Doing both at once gives one syntax. Cost of the
  other answer: about 2 more CLI slices in this row, and a second syntax change if F16 picks a
  different form.
- **Q2. Does INIT-RULES replace INIT-FK-Q2 (`customers.id` joined to `orders.customer_id`)?**
  Recommended: yes for the explicit case, and INIT-FK-Q2 closes as "answered by INIT-RULES". Two
  rules with one namespace (D2 example) hash a key and every column that refers to it together,
  and IR-C3 proves the join on a real run. What it does not do is guess the pair with no rule.
  That guess is INIT-FK-DISCOVER, a separate item, and by the owner direction of 2026-12-10 it is
  an alert for review, not a rewrite.
- **Q3. Are custom detectors (an organization's own value patterns) part of this row?**
  Recommended: no. They are the DETECT-PROFILES item. A custom detector runs a user regex over
  cell values, so it needs bounds on the pattern and its own leak review. This row reads names
  and detector ids only, which is what keeps it value-free by construction. The engine pieces
  exist (`CustomDetectorSpec`, `profile_columns(custom_detectors=...)`), so the later row is
  plumbing through `scan_sources` plus letting a `classification` selector name a detector the
  same area defines. Estimated 2 slices.
- **Q4. Does a rule column keep the `?` review mark in a `.decoy` scaffold?** Recommended: yes.
  The owner said human review is expected, and the scaffold's own mark count check stays as it
  is. The other answer (no mark on a rule column, so a fully ruled scaffold runs at once) is a
  small change in `decoy.cli.lang` and can follow.
- **Q5. Where does it go in 1.x?** Recommended: E1, E2, C1 and C2 in release 1.1 as fill, row
  INIT-RULES in the 1.x table of [config](../roadmap/groups/config.md). L1 and group LY in
  release 1.2, with PIPE-PARAMS: L1 makes the `params/` folder, and LY uses the opening step
  that PIPE-PARAMS builds. Reasons: it is the first 1.x row after
  INIT-FK-KEYS and answers its open question; it needs nothing from the 1.9 policy release,
  because the rule model it reuses is already on engine main. Fill never delays a release, so if
  1.1 is full the four slices move to 1.2. It should not wait for 1.9: F16 there is the run-time
  policy, a larger and separate thing.
- **Q6. Where is the global area, and what is "the library"?** Recommended: the global area is
  `$DECOY_HOME/rules/` (per user, every client on this box), and the word "library" keeps its
  1.0 meaning (the record library in `.decoy/library`). The other answer is one library folder
  that holds a `rules/` area and the client projects under it (`~/clients/rules/`,
  `~/clients/acme/`), which a team can keep in one git repository. That needs a new marker kind,
  a change to `find_project` (it stops at the project root today) and a decision on what the 1.0
  `library` commands are called. It changes 1.0 names, so it is not done silently. If the owner
  wants it, it is its own plan, and the area order of D3 already has room for it (one more rule
  set between client and global).
- **Q7. May `decoy project new` make `rules/` and `params/` (slice L1)?** This changes what a 1.0
  command writes: two more empty folders. Recommended: yes, in 1.2, as an additive change with a
  CHANGELOG line. It moves nothing, and a project made by 1.0 works the same with or without the
  folders. The other answer: no new folders, and the docs tell the user to make them.

- **Q8. Is an unexpected top-level folder in a project a warning or a note?** Recommended: a
  note in `decoy project show` and `decoy doctor`, never a fault and never a changed exit code.
  A client folder also holds source data, a `.git` folder and the user's own files. The other
  answer (a warning) would flag most real projects on day one.
- **Q9. Is `decoy project new .` the repair command, or is there a new `decoy project
  fix-layout`?** Recommended: `decoy project new .`. It already says "run it again later to
  fill in anything missing", so a second command would do the same thing under another name.
  It makes folders and never moves a file.

## 14. Steps for the orchestrator

1. Record the answers to Q1 to Q7, and ask Q8 and Q9. Add row INIT-RULES to the 1.x table of `docs/roadmap/groups/config.md` and
   to the 1.1 fill list of `docs/roadmap/releases-1x/section-1.md` (L1 and group LY in
   `releases-1x/section-2.md`, 1.2), with a line in `decisions.md`. Close INIT-FK-Q2 by the
   answer to Q2. Add the section 12 items to the inbox.
2. Brief E1 (it can start now). Brief E2 after INIT-FK E1b merges. Red tests first.
3. Engine release and repin. INIT-FK C1 merges first.
4. Brief C1, then C2. Close the row when IR-C3 has no new failing id on the merge head. L1
   can follow C1 at once. Group LY gets its companion plan after 1.2a PP-C1 merges.
