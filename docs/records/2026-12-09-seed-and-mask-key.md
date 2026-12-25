Status: record

# The seed and the mask key: one thing to learn for masking (2026-12-09)

Decided 2026-12-09: a user who masks data should not have to choose both a seed number and a mask
key, and the same person should get the same fake name on every run. This must be addressed in V1.
This record states the problem, what the code does today, the proposed change and what is not yet
known. It is the input for the plan of row KEY-ONE ([mask](../roadmap/groups/mask.md)). No code
was changed. The four calls it first left open are answered in
[The four questions, answered](#the-four-questions-answered), and the scope table after them is the
one to build from.

Read at engine `main` as cloned on 2026-12-09 and CLI `c1fcb89`. `E:` is the engine repo. After a
review the same day, the statements about current behavior were checked again against engine
`origin/main` `d5804602` and corrected. Where a correction changes the reason given for one of the
owner's answers, the answer stays and the case is listed in
[Open for the owner](#open-for-the-owner).

## The problem

A masking user meets three settings that all sound like "the thing that decides the output":

| Setting | What it is | Secret | Controls |
|---|---|---|---|
| `global_settings.mask_secret_ref` | a reference to a secret of 32 bytes or more | yes | every keyed strategy: `hash`, `fpe`, `date_shift`, `code_set`, `joint_mask`, `shuffle`, deterministic `faker` and `categorical`, the token vault. Also the default `categorical` draw when a secret is admitted |
| `global_settings.seed` | an integer | no | the default `faker` draw by row position; the build of every `faker` value pool, in both modes; the default `categorical` draw when no secret is admitted; all of generation |
| `namespace` on a column rule | a label | no | which columns give the same output for the same source value |

The namespace is a real choice: it is how a user joins columns on purpose. The other two are the
problem.

1. **The seed is required.** `E:src/decoy_engine/config/_global_settings.py:114` declares
   `seed: int` with no default, and the `.decoy` language refuses a pipeline without one
   (`SEED_MISSING`, `src/decoy/lang/_lower.py:126`). Every user must pick a number, including a
   user whose pipeline has no random draw.
2. **The default `faker` and `categorical` are not keyed by value.** A column rule's
   `deterministic` field defaults to `False` (`E:src/decoy_engine/config/_tables.py:90`). In that
   mode the value is drawn by full-table row number. For `faker` the draw is a keyed function of
   the row number under the seed (`E:src/decoy_engine/execution/_strategies/_faker.py:209-220`,
   `_faker_positional.py:62-83`). For `categorical` it is the same function under the mask key
   (`_categorical.py:280-310`), and the mask key falls back to the seed only when the plan has no
   keyed strategy and no secret is admitted (`E:src/decoy_engine/keyprovider.py:241-243`). The same
   patient gets a different fake name when the file is reordered, when only changed rows are sent,
   or in a second table. The user's natural expectation, that masked values stay the same, holds
   only after an opt-in that nothing points to.
3. **The shipped examples teach the surprising mode.** The bundled example and template pipelines
   hold 20 `faker` rules and none sets `deterministic: true`. The starter config that
   `decoy init` writes from a scan never sets it either
   (`E:src/decoy_engine/profiling/_starter_inference.py:67`: "`deterministic` is always False
   today").

The result is a model the user cannot state in one sentence. Today it is: the mask key controls
some columns by value, the seed controls other columns by position, and which is which depends on
a per-column flag whose default is the less useful one.

The burden is not the same for every user. A pipeline of only default `faker` rules is not keyed,
so it runs with the seed alone. A user meets both settings when the pipeline also has a keyed
strategy.

## Why the two exist

These reasons are real, and none of them needs the user to choose a number.

- A pipeline with no keyed strategy (redact, truncate, bucketize) runs with no secret to manage.
  The seed is what makes its random parts repeat.
- The seed may be written in the config and shown in evidence. A secret may not.
- Keyed strategies once drew from the seed. That was a security finding (DE-02 and F13): an 8-byte
  number in a config file is not a key. They moved to the mask key; the seed stayed for the random
  draws (`E:docs/security/key-derivation.md`).
- Generation uses the seed, and has its own master key for output that is identical across
  machines.

`shuffle` already shows the target shape: in both of its modes it draws from the mask key. Only
the default (non-deterministic) mode also binds the seed into the draw; the deterministic mode does
not use the seed (`E:src/decoy_engine/execution/_strategies/_shuffle.py:57-74`).

## Proposed change

The target model, in one sentence: **the mask key controls every masked value, and namespaces
control which columns agree.** The seed becomes an optional variation knob.

| # | Change | Effect on a config that is valid today |
|---|---|---|
| P1 | `seed` becomes optional. With no seed the engine uses a fixed, documented default. `decoy init` stops writing one, and the `.decoy` language stops refusing its absence | none: a config that sets a seed keeps its output. Turns a refusal into a success |
| P2 | For masking, `faker` and `categorical` are keyed by value unless the rule says otherwise. The position mode stays, under an explicit spelling | **output changes** for every `faker` and `categorical` rule that sets neither `deterministic` nor `allow_collisions`. `allow_collisions: true` already compiles to deterministic `reuse` (`E:src/decoy_engine/plan/_seed_envelope.py:196-214`) |
| P3 | Where a mask key is present, the remaining random draws of a mask run derive from the mask key, with the seed bound in (the `shuffle` pattern). Where no keyed strategy is used, they derive from the seed as today | **output changes** for those draws in a run that has a mask key |
| P4 | The examples, templates, starter config, guides and `decoy explain` teach the one-sentence model. The run card and `plan --explain` say, per column, whether a value is keyed by value or drawn by position | text only |

P1 is small and additive. P2 is the change that fixes the user's problem. P3 is optional if P2
lands: after P2 few masking draws are left on the seed. Its plan must justify a second
byte change.

Three consequences of P2 need a decision in the plan, not here:

- **A value-keyed `faker` needs the mask key.** Today a pipeline of only default `faker` rules
  runs with no secret. After P2 it would be refused with `keyed_strategy_requires_secret` until
  the user supplies one. That is a new refusal of something that works today. The alternatives are
  to key by value from the seed when no secret is given (weaker: the seed is not secret, so the
  mapping can be reproduced by anyone who reads the config) or to keep the position mode as the
  default only when no secret is configured (two defaults, which is the confusion this record is
  about). The first alternative reopens the DE-02 finding and should be refused.
- **A value-keyed `faker` needs a namespace.** The compiler refuses `deterministic: true` (and
  `allow_collisions: true`) on a rule with no `namespace`, with `DETERMINISTIC_NAMESPACE_MISSING`
  (`E:src/decoy_engine/providers_v2/identifiers/_validate.py:36-61`). A mask secret alone does not
  make a rule value-keyed. The bundled example's `first_name` rule (`examples/mask_example.yaml:44`)
  has no namespace, like most `faker` rules today. The plan decides what an omitted namespace
  means under the new default.
- **A value-keyed `faker` is not unique, and the cardinality modes change.** Two source values can
  draw the same fake value, and equal source values always collide, which is the point. Today the
  sampler refuses `deterministic: true` with `cardinality_mode: unique`
  (`E:src/decoy_engine/generation/pool/_sampler.py:293-303`). For a pooled provider with
  `match_source_cardinality` or `scale_source_cardinality`, the deterministic path returns `reuse`
  semantics, because it goes to the deterministic draw before it reads the mode
  (`_sampler.py:270-275` and `280-304`). A computed provider (`uuid`, `random_int_range`,
  `random_choice`) refuses any mode other than `reuse` at compile, in both modes, with
  `computed_draw_mode_unsupported` (`E:src/decoy_engine/plan/checks/_computed_draw.py:61-67`). So after P2 a valid pooled
  `faker` rule with `unique` and no `deterministic` would be refused, and a pooled rule with
  `match` or `scale` would lose its cardinality with no error. The plan states what each mode
  means under the new default.

## Why this is V1

The contract rule ([post-1.0-plan.md](../roadmap/post-1.0-plan.md)) says a changed default or a
changed output for a config that is valid today is a 2.0 change, "or before 1.0 freeze if it can
be done now". P2 and P3 are exactly that. After the freeze the only 1.x route is an opt-in behind
BEHAVIOR-VERSION (1.1), which would leave the confusing default in place for every 1.0 user and
every 1.0 example for the life of 1.x. The engine is still pre-GA (`is_pre_ga()`), so the change is
a hard cut with no adapter.

## Size, as far as it was measured

| Measure | Count | How |
|---|---|---|
| Engine source files that mention `deterministic` | 245 | `grep -l` over `E:src/decoy_engine` |
| Engine sites that read the flag with a default | 13 | `grep '.get("deterministic"'` |
| Engine test files that mention `faker` | 426 | `grep -l` over `E:tests` |
| Engine test files that mention `deterministic` | 498 | `grep -l` over `E:tests` |
| Bundled example and template files with a `faker` or `categorical` rule | 5 (20 `faker` rules, 0 set `deterministic`) | `grep` over `examples/` and `src/decoy` |

These are upper bounds from text search, not an impact analysis. A test that names `faker` may
already set the flag.

## Not verified

- How many tests and committed fingerprints (the testflight goldens, the parity suites, the
  determinism lane) change under P2. This decides the slice count.
- Whether the native routes admit value-keyed `faker` and `categorical` everywhere they admit the
  position mode. `E:docs/execution-backends.md` says a deterministic `categorical` runs natively
  out of core and a non-deterministic one is declined there, and that out-of-core `faker` needs
  deterministic `reuse`; the sequential, chunked and unified routes were not checked. If the new
  default lands on a slower route for some shape, V1's "fastest path by default" rule is affected.
- Speed. Both `faker` draws are a keyed function per row, in one batch call. The value-keyed draw
  passes every non-null row to the batch kernel, not one call per distinct value
  (`E:src/decoy_engine/generation/pool/_sampler.py:398-410`). The position draw passes every
  full-table row number (`_faker_positional.py:62-83`). The cost difference is not measured.
- The platform repo's use of the flag and of the seed. It was not read.
- Generation. This record covers masking. `--mode generate` keeps the seed, the master key and
  the key label as they are; whether the seed should be optional there too is P1's question.
- How established tools set this default. From memory, not checked for this record: tools in this
  field differ, with some making consistent (value-keyed) output a per-column opt-in and others
  making it the default under an environment key. The plan must survey them and cite the pattern
  it follows, per the established-methodology rule in both repos' instruction files.

## The four questions, answered

The first version of this record left four calls open. At the request of the owner they were reviewed and
answered on 2026-12-09. The answers below set the scope of row KEY-ONE. Where an answer changes the
proposal table above, the answer wins.

### 1. A pipeline with value-keyed `faker` and no mask secret: refuse

The run refuses with `keyed_strategy_requires_secret` before any source is read, as every keyed
strategy does today. There is no fallback to the seed.

- Keying by value from the seed would bring back the DE-02 finding: the seed sits in the config, so
  anyone who reads the config can rebuild the mapping from source value to fake value.
- Keeping the position mode as the default only when no secret is set would give one rule two
  defaults, which is the confusion this record is about.
- The refusal already has a tested remedy on every surface (`src/decoy/_mask_secret_guidance.py`):
  the run error, the `decoy init` hint and the comment block a keyed scaffold carries all name the
  one-line fix (`export DECOY_MASK_SECRET=$(openssl rand -hex 32)`). After P2 a scaffold with a
  `faker` rule counts as keyed, so `decoy init` writes that comment and
  `mask_secret_ref: "env:DECOY_MASK_SECRET"` for it.

Work this adds to the row: `decoy demo` and every bundled example and template with a `faker` rule
must run from a fresh install, so each needs a secret path. How `decoy demo` supplies one today was
not checked.

### 2. `categorical` does not move

`categorical` keeps its position mode as the default. Only `faker` changes.

- Its purpose is to write a configured mix: `categories` with `weights`, or the profiled
  distribution (`from_profile`). Keyed by value, the weights still apply, but to distinct source
  values, not to rows: each distinct value maps to a bucket, and the cumulative weights pick its
  category (`E:src/decoy_engine/execution/_strategies/_categorical.py:299-314`). Every row with
  source value A then gets the same category. So the output row mix depends on how often each
  source value repeats, and on a column with few distinct values it can be far from the configured
  weights. The position mode applies the weights to rows.
- On a low-cardinality column a value-keyed map is a fixed substitution. Counting how often each
  output appears recovers the source category. The position mode breaks that link.
- A user who wants the join-preserving form sets `deterministic: true`, as today.

So the default differs by strategy, on purpose: `faker` stands in for an identity (a name, an
email), where "the same person, the same value" is the expectation; `categorical` stands in for a
distribution. P4 states this in the strategy reference and on the run card. `shuffle` is not
touched: both of its modes already draw from the mask key (only the default mode also binds the
seed).

### 3. P3 is out of scope

The random draws that remain after P2 (default `categorical`, `faker` in the explicit position
mode, the whole-column cardinality modes) stay on the seed. Correction against the code: the
default `categorical` draw already uses the mask key when a secret is admitted
(`E:src/decoy_engine/execution/_strategies/_categorical.py:299-310`,
`E:src/decoy_engine/keyprovider.py:241-243`), and it uses the seed only when none is. The `faker`
pool build, the position-mode `faker` draw and the non-deterministic whole-column `faker` modes
use the seed (`E:src/decoy_engine/execution/_strategies/_faker.py:178-197`, `209-238`).

- P1 already removes the user's burden: nobody has to choose a seed.
- Most of those draws ignore the source value, so rebuilding them from a public seed reveals
  nothing about the source. `match_source_cardinality` and `scale_source_cardinality` do not: they
  map the sorted distinct source values to pool values chosen from the seed
  (`E:src/decoy_engine/generation/pool/_sampler.py:448-470`). A reader who knows the seed can
  learn something about where each source value falls in that sorted list. The information is
  partial: when the rounded target is smaller than the number of distinct source values, the pool
  values repeat in turn, so with four distinct values and
  `scale: 0.5` the output is A, B, A, B and ranks 1 and 3 look the same. For those two modes, the claim that the mask
  key adds no protection is not shown.
- It would be a second output change before the freeze, and it would make a pipeline of only
  `categorical` or redaction rules need a secret, a new refusal with no gain for the user.

The one-sentence model is therefore: **the mask key controls every value that is masked by its
source value, namespaces control which columns agree, and random draws repeat without the user
choosing anything.**

One fact the sentence leaves out: a value-keyed `faker` value from a pooled provider depends on
the seed too. The seed builds the value pool, and the mask key and namespace pick an index into it
(`E:src/decoy_engine/execution/_strategies/_faker.py:178-197`, `225-238`). Changing the seed
changes the fake value for the same source value, mask key and namespace. With P1, a user who
omits the seed gets the fixed default, so the output repeats. What builds the pool when the seed is
omitted is a design point for the plan. A computed provider such as `uuid` builds no pool, so its
deterministic draw depends on the source value, mask key and namespace, and not on the job
seed (`_faker.py:109-140`).

### 4. Keep the spelling `deterministic` in V1

The field keeps its name and both explicit values keep their meaning. Only the `faker` default
changes: an omitted `deterministic` on a `faker` rule means `true`.

- The name is imprecise (both modes repeat), but a rename before the freeze touches the same
  several hundred files as P2 for no change in behavior, on a build that is already late.
- A clearer spelling can be added in 1.x as a new key beside the old one, which the contract
  allows. Removing `deterministic` would be 2.0, and nothing needs that.
- P4 carries the clarity: the docs and the run card say "by value" and "by position" in words.

The engine defines `deterministic` and `cardinality_mode` as two separate fields
(`E:src/decoy_engine/config/_tables.py:87-90`), but not every combination works today.
Deterministic with `unique` is refused. For a pooled provider, deterministic with
`match_source_cardinality` or `scale_source_cardinality` runs as `reuse`
(`E:src/decoy_engine/generation/pool/_sampler.py:270-304`). A computed provider refuses every mode
but `reuse` at compile (`E:src/decoy_engine/plan/checks/_computed_draw.py:61-67`).
So the cardinality modes need a design call under the new `faker` default. See P2's consequences
above.

## Scope of row KEY-ONE after the answers

| Part | In V1 | What it is |
|---|---|---|
| P1 | yes | `seed` optional, with a fixed documented default; `decoy init` stops writing one; the `.decoy` language stops refusing its absence |
| P2 | yes, `faker` only | an omitted `deterministic` on a masking `faker` rule means `true`; no secret means the existing refusal. Open design points: what an omitted `namespace` means (the compiler requires one for deterministic rules today); what `unique`, `match_source_cardinality` and `scale_source_cardinality` mean under the new default (today deterministic `unique` is refused; for a pooled provider deterministic `match` and `scale` run as `reuse`, and a computed provider refuses every mode but `reuse` at compile); and what builds the pool of a pooled `faker` provider when the seed is omitted |
| P3 | no | closed, see answer 3 |
| P4 | yes | examples, templates, starter config, `decoy demo`, guides, `decoy explain keys`, the strategy reference and the run card |

Still to measure before the plan is written, from "Not verified" above: the tests and committed
fingerprints that change, the routes that admit value-keyed `faker`, the speed of the keyed draw,
the platform repo's use of the default, and the survey of established tools.

## Open for the owner

A review on 2026-12-09 checked this record against engine `d5804602`. These corrections change the
reason given for an answer. The answers are unchanged until the owner says otherwise.

1. **Answer 2 (`categorical` does not move).** The record said value-keyed `categorical` ignores the
   configured weights. The code applies the weights to each distinct source value, so the output
   row mix follows how often source values repeat. The answer still holds on the other reasons: the
   output mix drifts from the configured weights on repeated values, and a fixed map on a column
   with few values can be read back by counting.
2. **Answer 3 (P3 closed).** The record said the remaining random draws stay on the seed and ignore
   the source value. In the code, default `categorical` already uses the mask key when a secret is
   given, and the `match` and `scale` cardinality modes map sorted source values, so the seed can
   reveal partial rank information about the source values. The answer still holds on the other reasons (nobody has
   to choose a seed, and a second output change before the freeze), but the "no protection lost"
   reason does not hold for those two modes. The decision entry's words "stay on the seed" are kept
   as the owner wrote them.
3. **The one-sentence model (with answer 3).** The record said the mask key controls every value
   masked by its source value. For value-keyed `faker` with a pooled provider the seed also counts,
   because it builds the value pool. A computed provider such as `uuid` builds no pool and does
   not depend on the seed. The model holds when the seed is left at its default; a user who changes the seed
   gets different fake values.
4. **Answer 4 (keep `deterministic`), cardinality note.** The record said every combination of
   `deterministic` and `cardinality_mode` already has a meaning. In the code, deterministic `unique`
   is refused. For a pooled provider deterministic `match` and `scale` run as `reuse`; for a
   computed provider (`uuid`, `random_int_range`, `random_choice`) they are refused at compile. The answer about the name still
   holds; the cardinality behavior under the new `faker` default is a new design point for the
   plan.
