Status: plan

# Release 1.2a: secret stores and parameters (rows 83, PIPE-PARAMS with RUN-PARAMS, CLIENT-KEYS parts 1 and 2)

Owner: Cam. Author: Fable (Architect). Date: 2026-12-10. Risk: R2 (secrets, config loader, frozen
contracts). Bases: CLI `origin/main` `c893f958`, engine `origin/main` `696a0b5c0` (0.28.14).

Rules consulted: `/home/cam/dev-rules/README.md`, `00-universal.md`, `risk-and-exceptions.md`,
`development-loop.md` (PLAN, REMEDIATE), `security.md`, `config-secrets-and-supply-chain.md`,
`api-and-compatibility.md`, `cross-cutting-concerns.md`, `reuse-first.md`, `testing.md` (Test
depth); vault `Decoy-Plan-Contract-and-Defect-Catalog.md`; CLI `CODEMAP.md` "Where Things Go".

Sources: `C:docs/roadmap/releases-1x/section-2.md` and the group rows on branch
`docs/roadmap-1x-sections` (PR #585); the record
`C:docs/records/2026-12-10-enterprise-readiness-reconciliation.md` (PR #584), section E2;
`C:docs/roadmap/pipeline-parameterization.md`. `E:` is the engine repo, `C:` is this repo.

## 0. Why this file exists, and the other sub-plans

The one-file 1.2 plan (37 slices, revision 2 at commit `b63dd820`) reached its review cap: Dennis
round 1 and Codex round 2 were both NO-GO, with new V1 findings in unrelated areas. Under the loop
rules the plan is now split. Each sub-plan is reviewed alone.

| Sub-plan | Rows | State | Slices |
|---|---|---|---|
| 1.2a (this file) | 83, PIPE-PARAMS with RUN-PARAMS, CLIENT-KEYS parts 1 and 2 | full plan, ready for review | 10 |
| [1.2b](stubs/1-2b-token-vault-mac.md) | TOKEN-VAULT-MAC | stub | about 3 |
| [1.2c](stubs/1-2c-rotation-and-key-id.md) | 79b, CLIENT-KEYS part 3 (`key_id`) | stub | about 6 (4 without remap apply) |
| [1.2d](stubs/1-2d-evidence-and-signing.md) | EV-0 evidence registry, 72, crypto inventory | stub | about 8, plus a producer-facts slice |
| [1.2e](stubs/1-2e-scan-baseline-and-drift.md) | 30, 32, DRIFT-LIGHT | stub | about 6 |

A stub lists the open V1 findings its plan must answer and the simpler behavior already chosen. Its
starting text is the matching section of revision 2 (`git show b63dd820:docs/plans/2026-12-10-1-2-secrets-keys-proof.md`).
1.2a needs nothing from the other four. Section 16 maps each round 2 finding to the file that
closes it. The 1.2 release can ship 1.2a alone; each other sub-plan joins when its plan passes.

## 1. Frame

### 1.1 What 1.2a promises (pinned)

1. A mask secret can come from HashiCorp Vault KV v2, AWS Secrets Manager, Google Secret Manager or
   Azure Key Vault. The reference pins one version. The masked output is byte-equal to a run that
   reads the same bytes, with the same key version, from `file:`.
2. One reviewed pipeline runs for many clients with declared parameters for source locations,
   target locations and the mask secret reference.
3. When a parameter supplies the secret reference, the reference is used for admission only. It is
   in no hash, no result, no evidence and no message. Two runs that differ only in that reference
   (same key bytes, same key version) give byte-equal public documents.
4. When a parameter supplies the secret reference, the key is admitted before the first source
   access. A missing key stops the command with no source opened and no other key tried.

Every item is opt-in. A pipeline that is valid in 1.1 keeps its results, except the named changes
in section 1.3.

### 1.2 Non-goals

- Leased or dynamic secrets, background renewal, 1Password, SOPS and systemd credentials.
- A value-free key identifier in evidence (`key_id`): sub-plan 1.2c.
- A shared key for listed columns across clients (CLIENT-KEYS part 4, Q8).
- Parameters in masking rules, strategies, caps or expressions. String interpolation of parameters.
- A change to the refusal order of a pipeline whose secret reference is a literal.
- The evidence section registry (EV-0): sub-plan 1.2d. 1.2a adds two manifest fields directly.
- Hostile in-process code (V1 threat model: accidental leaks only).

### 1.3 Named behavior changes (each gets a CHANGELOG line and a boundary cell)

| Change | Was | Becomes | Cell |
|---|---|---|---|
| `vault://` reference in the CLI | refused, `secret_provider_unknown` | resolved through Vault | AT-83-2 |
| CLI texts `INVALID`, `FLAG_HELP`, `UNKNOWN_PROVIDER` | name `env:` and `file:` only | name the store schemes; codes and exits do not change | AT-83-10 |
| top-level `params` key, a `{param: name}` value, `param` and `$name` in `.decoy` | refused | accepted | AT-PP-1, AT-PP-7 |
| run result and manifest | no `params`, no `params_fingerprint` | two optional fields | AT-PP-8 |
| a pipeline whose secret reference is a parameter | cannot exist | the key is admitted before sources; a parameter there cannot have a default | AT-CK-2, AT-CK-3 |

No other behavior changes. A pipeline with no parameter and an `env:` or `file:` reference is
proven the same by AT-PP-1, AT-PP-16 and AT-83-8.

## 2. Established solutions (searched 2026-12-10, online and in both repos)

| Problem | Source followed | Use in this plan |
|---|---|---|
| Secret version pin | Vault KV v2 read API with `version=N`; AWS `GetSecretValue` (`VersionId`; with no version it returns `AWSCURRENT`); Google Secret Manager best practices ("reference secrets by their version number", not `latest`; verify `data_crc32c`); Azure Key Vault Get Secret (no version returns the latest) | every store reference must pin a version; an alias or a missing version is `bad_secret_ref`; the returned version must equal the pinned one |
| Parameters | Terraform variables and dbt vars: a declared name, command line over file over default; CloudFormation `Ref`: a typed whole-value reference | `params` block, `{param: name}`, three layers |
| A secret reference that must not appear in output | Terraform `sensitive` variables and Kubernetes `secretKeyRef`: the document holds a name, the value is resolved at the edge | after binding, the config holds the placeholder `param:<name>`; the resolved reference goes to admission only |
| Complete mediation for a rule with many call sites | one choke point plus a guard that walks the real artifact (`cross-cutting-concerns.md`) | `bind_params` and the loader-caller sentry |

Custom code that remains: the per-store adapters (thin maps from an SDK call to the
`secret-provider/v1` contract) and the parameter resolver. No cipher, MAC, KDF or signature is
written or changed by 1.2a.

## 3. Acceptance tests (red first): shared rules

Each row lists its cells. These rules hold for every cell.

- A cell is written before the code and fails on the base head. The builder records the red run.
- A sameness claim names a boundary test. The test records its expected bytes on the base head
  first (a characterization snapshot), then runs on the slice head.
- A leak cell seeds a unique marker in every value-bearing input and checks every surface in
  section 8. Each check has a non-empty proof (the marker is found in the input itself).
- No test commits key material. Mask secrets are made at run time in `tmp_path`.
- A refusal cell checks four things: the code, the exit code, that no output, vault or evidence
  file exists, and (when the row says "before any source access") that a spy on the file-access
  layer saw no open, no stat and no staging call on a source.
- A cell that needs two features belongs to the slice that merges second. Section 11 names it.

## 4. Shared design notes and choke points

**One admission.** `C:src/decoy/_mask_secret.py:201-209` (`_admitted`) is the one place a command
admits a secret. The store registry and the resolved reference of a parameter enter there and
nowhere else.

**One binder.** The two loaders (`load_pipeline`, `C:src/decoy/_config_file.py:293`, and
`load_config_mapping`) have about 17 callers. They parse parameter declarations and leave each
reference unbound. `bind_params()` is the one place that binds. A sentry walks every loader caller
(syntax tree, imports resolved): each one binds, or is on the unbound-reader allowlist.

**The placeholder.** When a parameter supplies `mask_secret_ref`, `bind_params` returns two things:
the concrete config, in which `global_settings.mask_secret_ref` is the fixed text `param:<name>`,
and the resolved reference in a private field with a redacted `repr`. Only `_admitted` reads that
field. The engine gets the admitted provider, so it never resolves the placeholder ("a programmatic
key_provider wins", `E:src/decoy_engine/secret_providers/_preflight.py:389`). The engine parser already
parses any well-formed `scheme:locator` (`E:src/decoy_engine/secret_providers/_types.py:94-101`), and no
provider answers `param`. PP-E1 reserves the name: the registry refuses to register it, so it can never resolve. So every hash and every
text that is built from the config (`config.semantic_hash` at `C:src/decoy/cli/run/_result.py:214`,
`decoy plan --json`, the weak-secret refusal at `C:src/decoy/cli/extras.py:281`) sees the
placeholder by construction. No call site needs a redaction step.

**Where each new fact is recorded (one place).** Store reference grammar: one scheme table in
`E:src/decoy_engine/secret_providers/_types.py`. The CLI scheme set: the registrar's keys.
Parameter positions: one allowlist in the resolver. The shared `--param` and `--param-file`
options: one definition.

## 5. Row 83: secret stores

**User goal.** "My security team forbids long-lived secrets outside our secret store. Decoy must
read the mask secret from the store."

**Today.** NOT STARTED. The engine has the contract, the preflight and a Vault KV v2 adapter
(`E:src/decoy_engine/secret_providers/vault.py`). The adapter needs the optional `hvac==2.4.0`
extra and is not live-verified (`E:docs/security/secret-providers.md`, "Not live-verified": five
live tests are skipped and were never run). The default registry holds `env` and `file` only
(`E:src/decoy_engine/secret_providers/_registry.py:45-53`). The CLI allowlist accepts `vault`
(`C:src/decoy/_mask_secret.py:38`) and then refuses it with `secret_provider_unknown`
(`_mask_secret.py:66-69`). The parser has one hard-coded store branch (`_types.py:126`). boto3 is a
base engine dependency. No AWS, Google or Azure adapter exists.

**Behavior.**

- Reference forms. `vault://<mount>/<path>?version=<N>&field=<f>&encoding=<e>` (unchanged). `aws-sm://<region>/<secret-name>?version_id=<uuid>&encoding=<e>[&field=<f>]`, or the full ARN form `aws-sm:arn:aws:secretsmanager:<region>:<account>:secret:<name>?version_id=...` (the region comes from the ARN). `gcp-sm://<project>/<secret>?version=<N>&encoding=<e>`. `azure-kv://<vault-name>/<secret>?version=<32 hex>&encoding=<e>`.
- A version is required. `latest`, `AWSCURRENT`, `AWSPREVIOUS`, `0` and an empty version are `bad_secret_ref`. The adapter compares the version in the response with the pinned one. Google payloads are checked against `data_crc32c`.
- `key_version` is the pinned version (`v<N>`, the AWS UUID, or the Azure hex id). Each fits `KEY_VERSION_PATTERN` (`E:src/decoy_engine/keyprovider.py:274-276`).
- Credentials come from each SDK's default chain (Vault environment variables through `client_from_env`, the boto3 chain, Google ADC, `DefaultAzureCredential`). A reference holds no credential. The CLI adds no credential flag.
- The CLI builds one registry per command (`env`, `file`, and the store the reference names) and passes it to `admit_mask_key(registry=...)`. It does not change the process default registry. The store module is imported only when a reference names its scheme.
- The CLI scheme set comes from the registrar; the literal `_REF_SCHEMES` goes away. The hard-coded `vault:` test at `_mask_secret.py:92` becomes a lookup in the engine grammar table.
- One read per run, with a 10 second connect and read limit and at most two attempts.
- A missing SDK is `secret_provider_unavailable` with the install hint (`pip install "decoy[<extra>]"`). Every failure maps by exception type to a registered reason with fixed text. No reference, path, field, token or SDK message is printed.

**Slices.**

| Slice | Repo | Content | Risk | Size (src + tests) |
|---|---|---|---|---|
| 83-E1 | engine | CI lane with a Vault dev server; the five live tests run and must pass with zero skips; fix what they find; replace the hard-coded branch with a scheme grammar table | R2 | 150 + 250 |
| 83-C1 | CLI | per-command registry in `_admitted`; one registrar package (`src/decoy/secret_stores/`) that is the source of the scheme set, with a `PENDING_SCHEMES` list for engine schemes the CLI does not register yet; `hashicorp-vault` extra; `INVALID`, `FLAG_HELP` and `UNKNOWN_PROVIDER` texts; the pinned refusal test moves; `decoy explain keys`; docs | R2 | 180 + 300 |
| 83-E2 | engine | `aws_sm.py` adapter on boto3 `get_secret_value`; docs mark it "ready to test, not live-verified". Done-state: the merge adds an AWS item to the OPEN-LIVE-CHECKS list in the vault `OWNER-OPEN-DECISIONS.md` | R2 | 250 + 400 |
| 83-E3 | engine | `gcp_sm.py` and `azure_kv.py` adapters; two optional extras, exact pins, dependency review (license, provenance, `pip-audit`); Done-state: the Google live run is recorded in `docs/records/`, and the merge adds an Azure item to the OPEN-LIVE-CHECKS list in the vault `OWNER-OPEN-DECISIONS.md` (docs mark Azure "ready to test, not live-verified"); two PRs under this id (Google, then Azure), one lock change, one engine release | R2 | 450 + 650 |
| 83-C2 | CLI | register the three stores; `PENDING_SCHEMES` becomes empty and is deleted; extras; docs guide "Mask secret from a secret store"; QA rows | R2 | 120 + 250 |

**Acceptance tests.**

| Cell | Asserts |
|---|---|
| AT-83-1 | the Vault lane runs the five live tests against a real server over TLS with a namespace; the job fails if any test is skipped |
| AT-83-2 | sameness of output: `decoy run` with a `vault://` reference gives output bytes equal to the same run with `file:` holding the same bytes and `key_version=v<N>` |
| AT-83-3 | each refusal (extra missing, unreachable, denied, version missing, leased, bad material, time limit): fixed text, exit code, no output, vault or evidence file; seeded markers in mount, path, field, token and secret bytes reach no surface.. The same cells with a parameter-bound reference are IC-1, owned by PP-C1b |
| AT-83-4 | `latest`, an alias, `0` and a missing version are `bad_secret_ref` for all four schemes |
| AT-83-5 | a response with another version is `secret_version_unavailable`; a Google payload with a wrong CRC is `secret_material_invalid` |
| AT-83-6 | a run with an `env:` reference imports no store SDK module and opens no socket (subprocess check) |
| AT-83-7a | guard, from 83-C1: every registrar key is a scheme in the engine grammar table and has a docs row. Mutation: register a scheme the engine does not parse; the guard turns red |
| AT-83-7b | guard, from 83-C1: every engine store scheme is a registrar key or is on `PENDING_SCHEMES`, so an engine repin that brings a new grammar row does not fail a CLI slice. At the 83-C2 head and at the release gate the list must be empty. Mutation: add a store scheme to the engine table only; the guard turns red |
| AT-83-8 | sameness of `env:` and `file:`: `tests/sentry/test_mask_secret_ref_shape.py` (all cells but the one Vault refusal cell) and the keyed determinism goldens pass unchanged |
| AT-83-9 | AWS, Google and Azure adapters against SDK-level fakes (botocore `Stubber`, fake transports): mapping, version check, lease-free rule, error map |
| AT-83-10 | text boundary: a snapshot of every CLI refusal text shows that only `INVALID`, `FLAG_HELP` and `UNKNOWN_PROVIDER` changed; codes and exit codes are equal |

**Failure modes.**

| Case | Result |
|---|---|
| store unreachable, or the time limit passes | `secret_provider_unavailable`; nothing written |
| credentials missing or the policy denies the read | `secret_access_denied` |
| pinned version destroyed or disabled | `secret_version_unavailable` |
| a rotated secret with an unchanged reference | the pinned version is still read; output does not change |
| secret shorter than 32 bytes or wrong encoding | `weak_mask_secret` or `secret_material_invalid` |
| SDK raises an unknown exception | `secret_provider_unavailable`; the exception text is dropped |

**Depends on.** Nothing. Live checks: Q4 (decided).
## 6. PIPE-PARAMS with RUN-PARAMS, and CLIENT-KEYS parts 1 and 2

**User goal.** "One reviewed pipeline runs each night on a dated file, and once per client. I pass
the paths and the key reference when I start the job. The same person must not get the same masked
value in two clients' data."

**Today.** PLANNED, nothing built. The loader refuses `${...}` with `config.variable_token`
(`C:src/decoy/_config_file.py:264-314`). `.decoy` has `let` (`C:src/decoy/lang/_parse.py:493`).
One `mask_secret_ref` per pipeline; the flag and the YAML both set is an error
(`C:src/decoy/_mask_secret.py:98-125`). A run checks sources and runs the pre-scan before it admits
the key (`C:src/decoy/cli/run/_prepare.py:551`, `:561`); `tokenize` (`C:src/decoy/cli/tokenize.py:349`)
and `decoy.mask()` (`C:src/decoy/api.py:639`) load sources before admission. The design text is in
`C:docs/roadmap/pipeline-parameterization.md`; its syntax is marked illustrative, so this plan
fixes it.

**Behavior.**

- Declare. YAML: a top-level `params` map, `params: {orders_path: {}, qa_path: {default: "qa.csv"}}`. `.decoy`: `param orders_path` and `param qa_path = "qa.csv"`.
- Use. YAML: the mapping `{param: orders_path}` as the whole value of a field (Q6). `.decoy`: `$orders_path`. A parameter replaces one whole value. It is never joined into a longer string and never parsed again, so a value cannot add config.
- Allowed positions (one allowlist): source locations, target locations and `global_settings.mask_secret_ref`. Any other position is `param.position_unsupported`.
- Supply. Repeatable `--param NAME=VALUE` and one `--param-file PATH`, both from PP-C1. Command line, then file, then default. The file format, the relative path rules and the errors table are those of the parameterization doc.
- Codes: `param.undeclared`, `param.missing`, `param.unused`, `param.duplicate`, `param.invalid_value`, `param.position_unsupported`, `param.secret_ref_default`, `param.file_unreadable`, `param.file_malformed`; warning `param.file_undeclared`.
- Load does not bind. The loaders return declarations and unbound references. `bind_params(pipeline, inputs)` returns the concrete config. A config with an unbound reference never reaches the engine.
- Commands that bind (they admit a secret or read sources): `run`, `validate`, `plan`, `scan`, `ci check` (`cli/gate/_layers.py:174`), `tokenize` (`tokenize.py:196`), `detokenize` (`tokenize.py:548`), `unmask` (`unmask.py:145`), `report vault` (`reports/_vault.py:108`), `subset` (`subset.py:157`), preflight (`preflight/__init__.py:194`), `explain compile` (`compile_explain.py:178`), `report fidelity` (`report/_fidelity.py:253`), `report integrity` (`io/_integrity_report.py:292`) and `decoy.mask(params=...)` (`api.py:146`). A command added by a later sub-plan that loads a pipeline (for example `decoy domains preview`) is caught by the sentry.
- Unbound readers (the allowlist): `decoy convert` and `decoy fmt` (`cli/lang/_convert.py:77`, `:165`), the scaffolds (`cli/lang/_scaffold.py:83`, `cli/gen/_scaffold.py:147`) and the name lookup in `cli/io/_placement.py:632`. They keep `param`, `$name` and `{param:}` as written.
- `.decoy` resolves `$name` through the name table that resolves `let` today; the table gains a second kind.
- `decoy run --all` passes one set of values to every pipeline. All pipelines are bound before the first one starts. A name that no pipeline declares is an error and nothing runs. A name that only some declare is a warning for the others.
- Secret reference by parameter (CLIENT-KEYS part 1). The placeholder rule of section 4 holds: the resolved reference goes to admission only.
- Fail closed (CLIENT-KEYS part 2). A parameter at `mask_secret_ref` must have no default: `param.secret_ref_default` at bind, from PP-C1, the first slice in which such a binding works (Q7). For such a pipeline the order on every binding command is: usage errors, `param.*` errors, key admission, then source access, pre-scan and execution. A missing or refused key stops the command before any source access. No other key is tried. A pipeline with a literal reference keeps the order it has today.
- The weak-secret refusal names a literal `env:NAME` as today. For a parameter-bound reference it prints the fixed text only, because the config holds the placeholder.
- Records. The run result and the manifest gain `params`: name and source (`cli`, `file` or `default`) for each one. A location parameter also records its value after the one redaction choke point (`C:src/decoy/safe_url.py`). A `mask_secret_ref` parameter records name, source and scheme only. `params_fingerprint` is the SHA-256 of the canonical redacted bindings. `pipeline_fingerprint` stays the hash of the file. Parameter values never go to logs. PP-C3 updates the parameterization doc to these rules.
- The guide says: a `--param` value is visible in the process list, so a location that holds a credential goes in an owner-only values file. It also says: compare outputs or use sub-plan 1.2c's `key_id` to confirm that two clients did not get one key.
- `${...}` stays refused.

**Slices.**

| Slice | Repo | Content | Risk | Size |
|---|---|---|---|---|
| PP-E1 | engine | additive run-result fields `params` and `params_fingerprint` (`RunResult` forbids unknown keys, `E:src/decoy_engine/run_result/_model.py:242`); the `param.*` reasons; the reserved `param` scheme: `SecretProviderRegistry.register` refuses it (`_registry.py:18`) | R2 | 90 + 180 |
| PP-C1 | CLI | unbound parse in the loaders; `bind_params` in a new `src/decoy/params/` package; YAML `params` and `{param:}`; `--param` and `--param-file` with the relative path rules on `run`, `validate`, `plan`, `scan`; the placeholder; the no-default rule; early admission on `run`; position allowlist; codes; the caller sentry with the not-yet-bound callers on a ratchet list | R2 | 500 + 700; two PRs under this id if over 600 source lines (binder and options, then placeholder and early admission) |
| PP-C1b | CLI | bind and early admission in the other eleven callers and `decoy.mask(params=)`; `run --all`; the ratchet list shrinks to the five unbound readers; IC-1 | R2 | 250 + 500 |
| PP-C2 | CLI | `.decoy` `param` and `$name`: grammar, lowering, `decoy fmt`, `decoy convert` round trip that keeps references unbound; reuse of the `let` name table | R2 | 250 + 350 |
| PP-C3 | CLI | `params` and `params_fingerprint` in the run result and the manifest (two rows in `_FIELDS`, builder in `src/decoy/params/`); CLI reference, `.decoy` language page, guides `docs/guides/parameters/` and `docs/guides/client-keys/`; QA rows | R2 | 200 + 350 |

**Acceptance tests.**

| Cell | Slice | Asserts |
|---|---|---|
| AT-PP-1 | PP-C1 | sameness: every pipeline in `examples/`, the packaged templates and the test corpus loads to an equal config and an equal `pipeline_config_hash` on the base head and on the slice head (snapshot recorded first) |
| AT-PP-2 | PP-C1 | `${...}` is still `config.variable_token` (the existing test, unchanged) |
| AT-PP-3 | PP-C1 | the worked example of the doc: three parameters, three sources, exact values |
| AT-PP-4 | PP-C1 | each row of the errors table: its code, exit 1, no source access, nothing written |
| AT-PP-5 | PP-C1 | the three relative-path rows |
| AT-PP-6 | PP-C1 | guard: a `{param:}` at a strategy field refuses. Mutation: remove one position check; the sentry turns red |
| AT-PP-7 | PP-C2 | parity: one pipeline as YAML and as `.decoy`, same inputs, equal bound config |
| AT-PP-8 | PP-C3 | evidence: a credential in a location value and a seeded marker reach no surface; a secret-reference parameter records name, source and scheme only; the fingerprint is over redacted bindings; an edit to the values file after the run does not change `decoy report verify`; old manifests verify |
| AT-PP-9 | PP-C1 | hostile values: `{param: x}`, `$y`, `${z}`, a newline, a YAML document marker. Each stays a literal string |
| AT-PP-10 | PP-C1b | every binding command takes `--param` and `--param-file` (command-tree walk); without a value a required parameter is `param.missing` |
| AT-PP-11 | PP-C1b | `tokenize`, `detokenize`, `unmask` and `report vault` on a pipeline whose secret reference is a parameter: the same `--param` gives the same key as the run, and round trips recover the source |
| AT-PP-12 | PP-C2 | `decoy fmt` and `decoy convert` keep every declaration and reference unbound, YAML to `.decoy` and back |
| AT-PP-13 | PP-C1 | guard: every loader caller binds or is on the allowlist. Mutation: add a loader call that compiles without `bind_params`; the sentry turns red. A seeded bypass raises the count |
| AT-PP-14 | PP-C1b | `run --all` over two pipelines with a `--param` name that neither declares: error before either child starts; no output for either |
| AT-PP-15 | PP-C1, again at PP-C3 | reference-blind documents: two runs that differ only in the bound reference (two `env:` names, then two store paths with markers; same key bytes and version) give byte-equal `plan --json`, run result and manifest (run id and time normalized), an equal `config.semantic_hash`, and equal refusal texts for a weak secret, a missing secret and a denied read. No marker on any surface |
| AT-PP-16 | PP-C1 | order boundary: for a literal-reference pipeline with a missing source and a missing secret, the error that `run`, `tokenize` and `decoy.mask()` give is the one recorded on the base head; the weak-secret refusal still names a literal `env:NAME` |
| AT-CK-1 | PP-C1b | two clients, one pipeline, one source value: the outputs differ. Inside one client two runs give equal output and a parent-child join holds |
| AT-CK-2 | PP-C1 for `run`; PP-C1b for `tokenize`, `detokenize`, `unmask`, `report vault`, `decoy.mask()` | a missing secret for a parameter-bound reference, with `pre_scan` configured: refusal before any source access (open, stat, metadata, staging); no output, vault or evidence |
| AT-CK-3 | PP-C1 | a default on a secret-reference parameter is `param.secret_ref_default`, from the first head on which the binding works |
| AT-CK-5 | PP-C1 | `--mask-secret` with a YAML reference bound by a parameter is still the `BOTH_SET` error |
| IC-1 | PP-C1b (after 83-C1) | the AT-83-3 refusal cells with a `vault://` reference bound through a parameter: markers in mount, path and field reach no surface; fixed text; nothing written |

**Failure modes.**

| Case | Result |
|---|---|
| a required parameter has no value | `param.missing`, before any source access |
| values file missing, not UTF-8, or a line with no `=` | `param.file_unreadable` or `param.file_malformed` |
| one parameter used in two positions with different rules | `param.invalid_value`, names the parameter and both fields |
| a bound reference is malformed | the existing `INVALID` text; the reference is not printed |
| the store denies the read for one client | the row 83 reason; no source opened |
| two clients are given one reference by mistake | not detectable by one run; the guide says how to compare |
| the engine is asked to resolve `param:<name>` (a bug) | `secret_provider_unknown`; the run stops |

**Depends on.** PP-E1 before PP-C1 merges (the reserved name) and before PP-C3 (the fields). 83-C1 before PP-C1b (IC-1). decoy-web is
paused, so PP-C3 writes the guide text in this repo and the web page follows.

## 7. Class table

| # | Class | Closing structure | Sentry or property test | Mutation that must turn it red |
|---|---|---|---|---|
| 1 | Value-bearing output | fixed text per reason code; the placeholder keeps a bound reference out of every config-derived text and hash; one redaction choke point for locations | seeded markers on every surface: AT-83-3, IC-1, AT-PP-8, AT-PP-15 | put the resolved reference in the bound config; AT-PP-15 fails |
| 2 | Cleanup on an exit path | N/A for new owners: no slice adds a file or state owner. Admission keeps its `AdmissionScope`; a refusal before sources writes nothing | AT-CK-2, AT-PP-4 (nothing written) | N/A: the existing scope tests cover the close |
| 3 | State machine and concurrency | N/A: binding is a pure function before any work starts; the per-command registry is not shared | AT-83-6 (no process default change) | N/A: no shared state is added |
| 4 | Route parity and silent fallback | binding and admission happen before a route is chosen; every loader caller binds or is allowlisted | AT-PP-13 caller sentry; AT-PP-10 command walk | add a loader caller with no bind; the sentry fails |
| 5 | Referential integrity | N/A: no slice changes FK execution | AT-CK-1 join cell | N/A: no FK code changes |
| 6 | Untrusted producer | SDK errors rebuilt from registered codes; the values file is parsed with a bounded line reader; a parameter value is never parsed again | AT-83-3, AT-PP-9 | pass an SDK message through; a marker test fails |
| 7 | Check then use (TOCTOU) | the `file:` secret keeps the check on the open descriptor; no new path check is added | existing `_mask_secret` tests, AT-83-8 | N/A: no new check-then-use site |
| 8 | Weak tests and overclaimed evidence | section 3 rules; the live lane fails on a skip; cross-feature cells belong to the later slice | AT-83-1 skip count; IC-1 placement | mark one live test skipped; the lane fails |
| 9 | Behavior-preserving refactor drift | the loader change is covered by a characterization snapshot first | AT-PP-1, AT-PP-16 | change one loader default; the snapshot fails |
| 10 | Frozen contract drift | additive optional fields and schemes only | run-result schema snapshot; AT-PP-8 old-manifest cell | make `params` required; the corpus fails |

## 8. Enumerations (from the code at the bases)

### Exit paths

- CLI exit codes: `EXIT_OK` 0, `EXIT_USAGE` 1, `EXIT_WARNINGS` 2, `EXIT_RUNTIME` 3, `EXIT_FINDINGS` 4, `EXIT_CAPACITY` 5, `EXIT_PARTIAL` 6 (`C:src/decoy/cli/exit_codes.py:45-107`). `exit_code_for` is the one map (`exit_codes.py:208`). New refusals add rows there.
- Secret admission: `AdmissionScope` closes on every exit (`C:src/decoy/_mask_secret.py:201-209`).
- Checked secret file: the descriptor closes in `finally` (`_mask_secret.py:194-199`).
- Bind refusals (new): every `param.*` error ends the command before admission and before sources.

### Routes

- Run routes: resident, chunked, auto-chunk, out-of-core, sink. Binding and admission end before the route is chosen, so no route has its own parameter code.
- Keyed surfaces that admit the secret: `run`, `tokenize`, `unmask`, `report vault`, `decoy.mask()` (`_mask_secret.py:214-220`).
- Loader callers: the fifteen that bind and the five unbound readers, listed with file and line in section 6.
- Secret schemes today: `env`, `file`, `vault` (`_mask_secret.py:38`); new `aws-sm`, `gcp-sm`, `azure-kv`; reserved `param`.

### FK shapes

N/A for new execution code: no slice changes how a foreign key is masked. AT-CK-1 checks a
single-column parent-child join inside one client.

### Fields

- Manifest `cli-local-1` today: 18 fields (`C:src/decoy/cli/evidence.py:105-123`). New optional: `params`, `params_fingerprint`.
- `RunResult` (`E:src/decoy_engine/run_result/_model.py:242`, unknown keys forbidden). New optional: `params`, `params_fingerprint`.
- A `params` entry: `name`, `source`, and either `value` (a redacted location) or `scheme` (a secret reference).
- `SecretRef`: `scheme`, `locator`, `encoding`, `key_version` (`E:src/decoy_engine/secret_providers/_types.py:64`). Unchanged.

### Output surfaces

- stdout and stderr (run card, warnings, refusals), `--json` objects and the error object.
- Files: outputs, the run vault, the token vault, the manifest, the run result.
- Logs, OpenTelemetry spans, notifications, the support bundle.
- Help and usage errors (a bad `--param` must not echo its value), `decoy explain` pages, `decoy plan --json`.
- Every hash that leaves the process (`config.semantic_hash`, `pipeline_fingerprint`, `params_fingerprint`).

## 9. Reuse inventory

| Need | Existing piece |
|---|---|
| secret contract, preflight, cache, error map | `E:src/decoy_engine/secret_providers/` (`admit_mask_key`, `SecretProviderRegistry`) |
| Vault adapter | `secret_providers/vault.py` |
| pipeline loaders | `C:src/decoy/_config_file.py` |
| `.decoy` name resolution | the `let` table in `C:src/decoy/lang/` |
| redaction of locations | `C:src/decoy/safe_url.py` |
| reason registry | engine `reasons/`; the CLI `exit_code_for` map |
| leak sentries | `.semgrep/f13-secret-providers.yml`; the CLI text sentries in `tests/sentry/cli_text/` |

New machinery and its reason: the scheme grammar table (four stores need one parser rule each),
the parameter resolver (no binder exists), the placeholder (it removes a redaction step from every
call site).

## 10. Frozen contracts touched

| Contract | Change | Kind |
|---|---|---|
| `secret-provider/v1` | three new store schemes and the reserved `param` scheme; no member changes | additive |
| `decoy-run-result/v1` | optional `params`, `params_fingerprint` | additive |
| `cli-local-1` manifest | the same two optional fields; `manifest_hash` covers them on new manifests | additive |
| pipeline config | `params`, `{param:}` | additive |
| `.decoy` grammar | `param`, `$name` | additive |
| CLI | new options `--param`, `--param-file`; new `params=` on `decoy.mask()` | additive |
| `pipeline_config_hash` | unchanged for every config that is valid today (AT-PP-1) | unchanged |
| exit codes | no new code; new rows in `exit_code_for` | unchanged set |

## 11. Slices, size and parallel order

### Placement

| New file or package | Directory | CODEMAP row | Beside |
|---|---|---|---|
| `src/decoy/secret_stores/` (83-C1) | `src/decoy/` sub-package (the flat folder is at its cap) | Private shared primitives | `_mask_secret.py` |
| `src/decoy/params/` (PP-C1) | `src/decoy/` sub-package | Private shared primitives | `_config_file.py` |
| `docs/guides/parameters/`, `client-keys/`, `secret-stores/` | `docs/guides/<topic>/` | Task-oriented user guides | `shape-and-privacy/` |
| engine `secret_providers/aws_sm.py`, `gcp_sm.py`, `azure_kv.py` | `E:src/decoy_engine/secret_providers/` | the engine CODEMAP row for secret providers; each engine slice cites the row in its PR | `vault.py` |

### Size

| Row | Slices | Count |
|---|---|---|
| 83 | 83-E1, 83-C1, 83-E2, 83-E3, 83-C2 | 5 |
| PIPE-PARAMS with RUN-PARAMS, CLIENT-KEYS parts 1 and 2 | PP-E1, PP-C1, PP-C1b, PP-C2, PP-C3 | 5 |
| **1.2a** | | **10** |

About 2,440 source lines and 3,930 test lines, summed from the slice tables. These are estimates.

### Parallel order for two builders

| Step | Lane A (stores) | Lane B (parameters) |
|---|---|---|
| 1 | 83-E1 | PP-E1 |
| 2 | 83-C1 | PP-C1 |
| 3 | 83-E2 | PP-C2 |
| 4 | 83-E3 | PP-C1b (after 83-C1) |
| 5 | 83-C2 | PP-C3 |

A third builder is not needed for 1.2a; it can start a stub sub-plan when that plan passes.

Engine releases (cut freely), one per consumer: 83-E1 then 83-C1; PP-E1 then PP-C1; 83-E2 with
83-E3 then 83-C2 (the only release with a lock change). Each CLI repin runs the repin checklist
and one full suite. An engine release that brings a grammar row before the CLI registers it does
not fail a CLI slice (AT-83-7b).

### Shared-file notes (one writer at a time)

| File | Writers | Rule |
|---|---|---|
| `E:src/decoy_engine/secret_providers/_types.py` | 83-E1, 83-E2, 83-E3 | lane A only; PP-E1 edits `_registry.py` |
| `E:src/decoy_engine/run_result/_model.py` | PP-E1 | alone in 1.2a; later sub-plans add their fields after it |
| `C:src/decoy/_mask_secret.py` | 83-C1, PP-C1, 83-C2 | 83-C1 first (registry), then PP-C1 (resolved reference), then 83-C2 |
| `C:src/decoy/_config_file.py` | PP-C1, PP-C1b, PP-C2 | lane B only |
| `C:src/decoy/cli/run/_prepare.py`, `cli/tokenize.py`, `api.py` | PP-C1, PP-C1b | lane B only; `tokenize.py` has 779 lines, so the bind call is one line and its helper is in `src/decoy/params/` |
| `C:src/decoy/cli/evidence.py` | PP-C3 | two rows in `_FIELDS`; 771 lines today, cap 800 |
| `C:src/decoy/cli/exit_codes.py`, `CHANGELOG.md`, engine `reasons/` | all | keep both on merge |
| `E:pyproject.toml`, `uv.lock` | 83-E3 | one lock change; full suite |
| `C:docs/cli-reference.md` | every CLI slice with an option | generated; build it again at merge |

### Gates

Every slice is R2: two reviewers in order on the exact head. `/code-review` runs at `high` on the
secret lanes (83, PP-C1, PP-C1b). Full suite triggers: each repin (lock), 83-E3 (lock), PP-C1
(config loader), PP-E1 (frozen contract).

## 12. Owner questions (recommended answer first)

- **Q4. Live checks for the cloud adapters (decided, owner 2026-12-10).** Build all three. Google Secret Manager gets its live check in 1.2: one recorded manual development run with the `decoy-test-ops` service account (GCP is allowed for development, not for running tests). AWS and Azure ship marked "ready to test, not live-verified". The owner runs those live checks later from the OPEN-LIVE-CHECKS list.
- **Q5. Which store SDKs go into the signed download and the image?** Recommended: `hvac` (pure Python) and AWS (boto3 is already a base dependency). The Google and Azure SDKs are pip extras in 1.2.
- **Q6. YAML parameter form `{param: name}`, whole value only?** Recommended: yes. No string interpolation, so a value cannot change the config around it.
- **Q7. A parameter at `mask_secret_ref` must have no default?** Recommended: yes. A default is a silent fallback to another client's key.
- **Q8. CLIENT-KEYS part 4 (a shared key for listed columns)?** Recommended: not in 1.2. It ends the one-key-per-run rule and belongs with cross-job joinable masking.
- **Q16. A parameter-bound secret reference is in no hash, so two clients' runs of one pipeline have an equal `config.semantic_hash`.** Recommended: yes. The pipeline is the same; the key differs, and 1.2c records which key (`key_id`). The other choice puts a guessable hash of the vault path or variable name in public documents.
- **Q17. The weak-secret refusal does not name a parameter-bound reference.** Recommended: yes. It prints the fixed text; the operator knows which parameter they passed.

## 13. Pre-mortem

- **A store adapter passes on fakes and fails on the real wire.** Guard: the Vault lane is real; Google gets a recorded live run; AWS and Azure say "not live-verified" and are on the OPEN-LIVE-CHECKS list.
- **A parameter lets a caller change a masking rule.** Guard: the position allowlist and AT-PP-6; whole-value binding and AT-PP-9.
- **Client B runs with client A's key.** Guard: the no-default rule from the first binding slice (AT-CK-3), early admission (AT-CK-2).
- **The bound reference shows up in a hash or a message.** Guard: the placeholder, AT-PP-15.
- **A per-client pipeline cannot be unmasked.** Guard: every keyed command binds; AT-PP-11 and the caller sentry AT-PP-13.
- **Early admission changes an error that users see today.** Guard: it applies only to a parameter-bound reference; AT-PP-16 pins the old order.
- **The engine refuses the placeholder at config validation.** Guard: PP-C1's first task is a probe on the pinned engine that validates and runs a config holding the placeholder with a provider passed in. If the probe fails, PP-E1 grows by the fix and PP-C1 waits for that release.
- **A same-class finding repeats at the gate.** Guard: the class table; a third finding of one class stops the slice and returns to this plan.

## 14. Not verified

- Nothing was run. Facts come from reading both repos at the bases named at the top.
- Whether engine config validation accepts an unregistered scheme in `mask_secret_ref` when a provider is passed was not traced. The parser docstring says it parses; the PP-C1 probe confirms the rest.
- The loader-caller list is from a text search. The PP-C1 sentry walks the syntax tree and is the list of record.
- The lines cited for the run order (`_prepare.py:551`, `:561`, `tokenize.py:349`, `api.py:639`) are the ones Codex round 2 cited; `_prepare.py` was checked, the other two were not opened.
- The SDK calls for the three cloud stores are from vendor documents, not from a test.
- The count of flat modules in `src/decoy/` was given as 25 by review; a listing shows 24 `.py` files. New modules go in sub-packages in either case.
- Slice sizes are estimates.

## 15. Builder brief (each slice)

Read the rules at the top and `TEST-RUNBOOK.md`. Write the slice's cells red first and record the
red run. Name the class of each finding. Attack your own diff and run the listed mutation. Compare
with a baseline from the same environment (`uv.lock`). Never widen a threshold, loosen a test or
skip one. Stop and report if a catalogued class repeats or the size passes the plan by half. Test
depth: T0 per edit, T1 per commit and slice head; the gate runs T2 on the exact head. Never put key
material, a secret reference bound by a parameter, or a data value in a log, a fixture or a doc.
Commits: Conventional Commits subject, no body unless it explains why, final line `cam`.

## 16. Review record: where each round 2 finding closes

| Codex round 2 finding (V1) | Closed in | How |
|---|---|---|
| 2. A second public hash of the bound secret reference; the weak-secret text names it | 1.2a | the placeholder (section 4), AT-PP-15, Q16, Q17. The F09 remap manifest hash is built from the same config, so it holds the placeholder too; 1.2c keeps a cell for it |
| 3. Run order breaks zero-read guarantees (client key half) | 1.2a | early admission for a parameter-bound reference on run, tokenize, detokenize, unmask, report vault and the API; AT-CK-2 with `pre_scan` on; AT-PP-16 for the old order |
| 3. Run order (baseline pin half) | 1.2e stub | pin check before any source access |
| 9. Slice gates need later features | 1.2a | IC-1 belongs to PP-C1b; AT-83-7a and 7b with `PENDING_SCHEMES`; both options in PP-C1; the no-default rule in PP-C1; AT-PP-14 for `--all`. The verifier-before-producer part is in the 1.2d stub |
| 1. A baseline can put a name in a finding | 1.2e stub | positions only |
| 4. `links.baseline` cannot hold a path | 1.2e stub | record id for a library baseline, no path otherwise |
| 5. DRIFT-LIGHT has no comparable types | 1.2e stub | presence only in 1.2 |
| 6. The file's own tag can bypass the MAC | 1.2b stub | the caller chooses the format |
| 7. Rekey can write cleartext | 1.2b stub | a rekey inherits the source mode |
| 8. Rotation CLI lacks F09 inputs | 1.2c stub | `--vault` for the scope, or a refusal; both commands bind |
| 10. EV-0 registry rejects `manifest_hash` | 1.2d stub | a core section owns the checksum |
| 11. No passing check for the signed round trip | 1.2d stub | a producer-facts slice first; catalog id `cli-run`, version `v1` |
| 12. The bundle writer overlaps the publication owner | 1.2d stub | the bundle is a destination of the existing delivery |

Round 2 V2-LOG items: the promise now says "same bytes, with the same key version" (section 1.1);
every row of section 1.3 names its cell; the placement table names the engine row rule. Dennis
round 1 blockers B2 and B3 and highs H3, H4 (the two parameter fields) and H5 are kept in this
file; B1, B4, H1, H2, H6 (b, c, d), H7 and H8 belong to the stubs.
