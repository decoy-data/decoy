Status: record

# The seed and the mask key: one thing to learn for masking (2026-12-09)

Owner, 2026-12-09: a user who masks data should not have to choose both a seed number and a mask
key, and the same person should get the same fake name on every run. This must be addressed in V1.
This record states the problem, what the code does today, the proposed change and what is not yet
known. It is the input for the plan of row KEY-ONE ([mask](../roadmap/groups/mask.md)). No code
was changed.

Read at engine `main` as cloned on 2026-12-09 and CLI `c1fcb89`. `E:` is the engine repo.

## The problem

A masking user meets three settings that all sound like "the thing that decides the output":

| Setting | What it is | Secret | Controls |
|---|---|---|---|
| `global_settings.mask_secret_ref` | a reference to a secret of 32 bytes or more | yes | every keyed strategy: `hash`, `fpe`, `date_shift`, `code_set`, `joint_mask`, `shuffle`, deterministic `faker` and `categorical`, the token vault |
| `global_settings.seed` | an integer | no | the draws that are random by row position: default `faker` and `categorical`; all of generation |
| `namespace` on a column rule | a label | no | which columns give the same output for the same source value |

The namespace is a real choice: it is how a user joins columns on purpose. The other two are the
problem.

1. **The seed is required.** `E:src/decoy_engine/config/_global_settings.py:114` declares
   `seed: int` with no default, and the `.decoy` language refuses a pipeline without one
   (`SEED_MISSING`, `src/decoy/lang/_lower.py:126`). Every user must pick a number, including a
   user whose pipeline has no random draw.
2. **The default `faker` and `categorical` are not keyed by value.** A column rule's
   `deterministic` field defaults to `False` (`E:src/decoy_engine/config/_tables.py:90`). In that
   mode the value is drawn by row position under the seed
   (`E:docs/strategies.md`, "faker"; `E:docs/determinism.md`, "What is deterministic"). The same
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

`shuffle` already shows the target shape: in both of its modes it draws from the mask key, with
the seed only bound in (`E:docs/strategies.md`, "shuffle").

## Proposed change

The target model, in one sentence: **the mask key controls every masked value, and namespaces
control which columns agree.** The seed becomes an optional variation knob.

| # | Change | Effect on a config that is valid today |
|---|---|---|
| P1 | `seed` becomes optional. With no seed the engine uses a fixed, documented default. `decoy init` stops writing one, and the `.decoy` language stops refusing its absence | none: a config that sets a seed keeps its output. Turns a refusal into a success |
| P2 | For masking, `faker` and `categorical` are keyed by value unless the rule says otherwise. The position mode stays, under an explicit spelling | **output changes** for every `faker` and `categorical` rule that does not set `deterministic` |
| P3 | Where a mask key is present, the remaining random draws of a mask run derive from the mask key, with the seed bound in (the `shuffle` pattern). Where no keyed strategy is used, they derive from the seed as today | **output changes** for those draws in a run that has a mask key |
| P4 | The examples, templates, starter config, guides and `decoy explain` teach the one-sentence model. The run card and `plan --explain` say, per column, whether a value is keyed by value or drawn by position | text only |

P1 is small and additive. P2 is the change that fixes the user's problem. P3 is optional if P2
lands: after P2 few masking draws are left on the seed. Its plan must show it is worth a second
byte change.

Two consequences of P2 need a decision in the plan, not here:

- **A value-keyed `faker` needs the mask key.** Today a pipeline of only default `faker` rules
  runs with no secret. After P2 it would be refused with `keyed_strategy_requires_secret` until
  the user supplies one. That is a new refusal of something that works today. The alternatives are
  to key by value from the seed when no secret is given (weaker: the seed is not secret, so the
  mapping can be reproduced by anyone who reads the config) or to keep the position mode as the
  default only when no secret is configured (two defaults, which is the confusion this record is
  about). The first alternative reopens the DE-02 finding and should be refused.
- **A value-keyed `faker` is not unique.** Two source values can draw the same fake value, and
  equal source values always collide, which is the point. The cardinality modes (`reuse`,
  `unique`, `match_source_cardinality`, `scale_source_cardinality`) are defined for the position
  mode; the plan states what each means under the new default.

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
- Speed: a keyed draw costs one HMAC per distinct value; the position draw is an index. Not
  measured.
- The platform repo's use of the flag and of the seed. It was not read.
- Generation. This record covers masking. `--mode generate` keeps the seed, the master key and
  the key label as they are; whether the seed should be optional there too is P1's question.
- How established tools set this default. From memory, not checked for this record: tools in this
  field differ, with some making consistent (value-keyed) output a per-column opt-in and others
  making it the default under an environment key. The plan must survey them and cite the pattern
  it follows, per the established-methodology rule in both repos' `CLAUDE.md`.

## Open owner calls

1. P2's default with no mask secret: refuse and ask for a secret (recommended), or one of the two
   alternatives above.
2. The spelling of the position mode once it is no longer the default: keep
   `deterministic: false`, or a named mode that says what it does.
3. Whether P3 is in scope, or P1, P2 and P4 are enough.
4. Whether `categorical` moves with `faker`. It keeps the column's value mix in the position mode;
   keyed by value it maps each source category to one output category, which changes the mix. It
   may need to stay as it is, with only the documentation changed.
