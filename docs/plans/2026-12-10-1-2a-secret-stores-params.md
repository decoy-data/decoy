Status: plan

# Release 1.2a: secret stores and parameters (rows 83, PIPE-PARAMS with RUN-PARAMS, CLIENT-KEYS parts 1 and 2)

Release split: superseded (decided 2026-12-11), re-plan pending. PIPE-PARAMS moved from 1.2 to 1.1. This
plan was written for one release, so its parameter slices do not fit 1.1 as written:

- PP-C1 needs 83-C1 and the pin `repin-1.2a-1`, and both are 1.2a work.
- PP-C2 (`.decoy` grammar) and PP-C3 (result fields and user docs) are part of the 1.1 row, but this plan orders them after the 1.2a store slices.

The re-plan must give the parameter slices (PP-E1, PP-C1, PP-C1b, and the parameter parts of PP-C2 and
PP-C3) their own 1.1 lane, with an engine release and a pin that do not hold row 83. It must either
move the needed part of 83-C1 (`hold_secret_ref()` and the shape rule) into that lane or move the
`mask_secret_ref` position to 1.2 with CLIENT-KEYS. Until the re-plan passes, do not build a PP slice
from this file. The row 83 slices are not affected. The slice contents below are unchanged.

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
| 1.2a (this file) | 83, RUN-PARAMS, CLIENT-KEYS parts 1 and 2 (PIPE-PARAMS is in 1.1, decided 2026-12-11) | row 83: full plan. Parameter slices: release split superseded (decided 2026-12-11), re-plan pending | 10 |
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
3. A secret reference that a parameter supplies, and every store-scheme reference (on the flag or
   in the YAML), are used for admission only. They are in no config-derived public hash, no result,
   no evidence and no message. Two runs that differ only in that reference (any store, any locator;
   same key bytes, same key version) give byte-equal public documents, apart from the two fields
   that hash the pipeline file's own bytes when the author wrote the locator in that file
   (`config.file_sha256`, `pipeline_fingerprint`; section 16, V2-LOG). A literal `env:` or `file:`
   reference is outside this promise: it stays in the config as today, so no existing hash changes.
4. When a parameter supplies the secret reference, the key is admitted before any source is opened
   or read and before any data is staged. A command over many pipelines (`ci check`, `run --all`)
   admits the key of every selected pipeline before it works on the first one. A missing key stops
   the command there, and no other key is tried. Two checks can come first and are named in
   section 6: Click's existence check of an input path, and the `run` placement stat.
5. No writer writes onto the parameter file: not a final file, not a staged file, on success or on
   any failure, including a failure before the pipeline is loaded. `run --all` never starts two
   children that write one bound target.
6. A message names a parameter (`param:<name>`). It never prints the value the parameter resolved to.


Every item is opt-in. A pipeline that is valid in 1.1 keeps its results, except the named changes
in section 1.3.

### 1.2 Non-goals

- Leased or dynamic secrets, background renewal, 1Password, SOPS and systemd credentials.
- A value-free key identifier in evidence (`key_id`): sub-plan 1.2c.
- A shared key for listed columns across clients (CLIENT-KEYS part 4, Q8).
- Parameters in masking rules, strategies, caps or expressions. String interpolation of parameters.
- A change to the refusal order of a pipeline whose secret reference is a literal.
- Hiding a store locator that the author writes in the pipeline file itself: the file hash covers the file. A parameter or `--mask-secret` keeps it out.
- `--param` on `decoy scan` (it takes source files, not a pipeline) and on the removed `decoy plan`.
- The evidence section registry (EV-0): sub-plan 1.2d. 1.2a does not change the evidence manifest or `EvidencePayload`; parameters are recorded in the run result. The manifest gets them in 1.2d.
- Hostile in-process code (V1 threat model: accidental leaks only).

### 1.3 Named behavior changes (each gets a CHANGELOG line and a boundary cell)

| Change | Was | Becomes | Cell |
|---|---|---|---|
| `vault://` reference in the CLI | refused, `secret_provider_unknown` | resolved through Vault | AT-83-2 |
| CLI texts `INVALID`, `FLAG_HELP`, `UNKNOWN_PROVIDER` | name `env:` and `file:` only | name the store schemes; codes and exits do not change | AT-83-10 |
| top-level `params` key, a `{param: name}` value, `param` and `$name` in `.decoy` | refused | accepted | AT-PP-1, AT-PP-7 |
| run result | no `params`, no `params_fingerprint` | two optional fields; the manifest does not change | AT-PP-8, AT-PP-19 |
| a pipeline whose secret reference is a parameter | cannot exist | the key is admitted before sources are opened; a parameter there cannot have a default | AT-CK-2, AT-CK-3 |
| engine `SecretProviderRegistry.register` | accepts a provider named `param` or `store` | refuses both names (reserved for placeholders) | AT-83-13 |
| a store-scheme reference, on `--mask-secret` or in the YAML | refused | admitted; the config and its public hash hold the one fixed text `store:held`, for every store and every locator | AT-83-11 |
| `validate`, `validate compile`, `ci check` and the other binding commands on a pipeline whose secret reference is a parameter | cannot exist | each needs the key reference to resolve, because admission is one shared step | AT-CK-2 |

No other behavior changes. A pipeline with no parameter and an `env:` or `file:` reference is
proven the same by AT-PP-1, AT-PP-16 and AT-83-8.

Owner decisions of 2026-12-10 that this file follows: the recommended scope cuts are accepted
(remap apply, DRIFT-LIGHT sampling and CLIENT-KEYS part 4 are not in 1.2); the five behavior
changes of the first 1.2a draft are accepted (rows 1 to 4 and the first half of row 5 above: the
`vault://` reference, the three CLI texts, the parameter syntax, the run-result fields, the
parameter-bound secret rule); an old token vault needs `--legacy-vault` or a migrate (stub 1.2b).
The last three rows above came from review after that decision and are listed for the owner in
section 12 (Q18).

## 2. Established solutions (searched 2026-12-10, online and in both repos)

| Problem | Source followed | Use in this plan |
|---|---|---|
| Secret version pin | Vault KV v2 read API with `version=N`; AWS `GetSecretValue` (`VersionId`; with no version it returns `AWSCURRENT`); Google Secret Manager best practices ("reference secrets by their version number", not `latest`; verify `data_crc32c`); Azure Key Vault Get Secret (no version returns the latest) | every store reference must pin a version; an alias or a missing version is `bad_secret_ref`; the returned version must equal the pinned one |
| Parameters | Terraform variables and dbt vars: a declared name, command line over file over default; CloudFormation `Ref`: a typed whole-value reference | `params` block, `{param: name}`, three layers |
| A secret reference that must not appear in output | Terraform `sensitive` variables and Kubernetes `secretKeyRef`: the document holds a name, the value is resolved at the edge | after binding, the config holds a placeholder (`param:<name>` or `store:held`); the resolved reference goes to admission only |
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
  file exists, and (when the row says "before any source is opened") that the real command, run
  as a child process with a Python audit hook, made no `open` event on a source path. The hook is
  not the repo's file-access layer, so Click's own checks and bare `os` calls are seen too.
- A cell that needs two features belongs to the slice that merges second. Section 11 names it.

## 4. Shared design notes and choke points

**One admission.** `C:src/decoy/_mask_secret.py:201-209` (`_admitted`) is the one place a command
admits a secret. The store registry and the resolved reference of a parameter enter there and
nowhere else.

**One opening step.** The two loaders (`load_pipeline`, `C:src/decoy/_config_file.py:293`, and
`load_config_mapping`) have about 17 callers. They parse parameter declarations and leave each
reference unbound. Every command that binds calls one function, `open_pipeline()`, and nothing
else. It runs four things in a fixed order: `bind_params`, the shape rule, key admission (when a
parameter supplies the secret reference), and only then it returns the config that the command can
read sources with. No command binds or admits on its own, so no command can put a source read
between them. A sentry walks every loader caller (syntax tree, imports resolved): each one goes
through `open_pipeline()`, or is on the unbound-reader allowlist.

**One write guard, at the writer the repo already forces everyone through.** The CLI has one
atomic writer family: `C:src/decoy/_atomic.py`, `_atomic_batch.py` (the batch publish built on it)
and `_private_file.py` (file creation). The sentry G-ONE-ATOMIC-WRITER
(`C:tests/sentry/test_atomic_writer.py`) already fails when a move primitive (`os.replace`,
`os.rename`, `os.link`, `tempfile.mkstemp`, `shutil.move`) appears outside that family, with a
shrink-only allowlist of three files. So the guard goes there, not in any caller:

- `_atomic.protect(path)` records a file identity in a process-wide set. The shared
  `--param-file` option calls it in its own eager option callback, at command entry. This is
  before the command body, before `--notify` is parsed (`C:src/decoy/cli/run/_flow.py:183`) and
  before `open_pipeline()`. So an early refusal that still writes a result
  (`C:src/decoy/cli/run/_result.py:570`) is covered.
- Every entry of the family that names a final destination checks it against the set before it
  reserves, stages or publishes: the destination step of `_atomic` (`_classify`,
  `_atomic.py:414`, used by `write_atomic`, `write_local_target` and the staged forms), the
  resolve step of `_atomic_batch` (`_atomic_batch.py:479`, used by `publish_local_targets` and
  `publish_staged`) and the create functions of `_private_file`. The check uses the family's own
  identity rule (`file_id`, `_atomic_batch.py:113`), so a symlink and a hard link are the same file.
- Writers named by review and where they end: declared targets through `publish_one` and
  `publish_staged` (`C:src/decoy/cli/io/_batch.py:275`); `unmask --output` through
  `write_private_table` and the private staging writer (`C:src/decoy/cli/unmask.py:269`);
  `validate compile --output` through `write_local_target`
  (`C:src/decoy/cli/compile_explain.py:270`); `--result` and `--evidence-out`. PP-C1's first task
  is the full writer list: each one is traced to an entry of the family, or it gets a row here.
- Guard tests. (a) A table test calls every public entry of the three modules that takes a
  destination (the table is built from the modules' public names, so a new entry with no guard
  fails) with a protected path and its links: each refuses and the bytes are equal. (b)
  G-ONE-ATOMIC-WRITER stays the proof that no move happens outside the family; its three
  allowlisted files each get the guard call or a recorded reason. (c) The existing direct-write
  sentries (`tests/sentry/io_policy/test_target_writes.py`, `test_private_files.py`,
  `test_library_writer.py`) are checked in PP-C1 for `open(..., "w")` and `Path.write_*` outside
  the family; a gap there is closed in the same slice.

**One opening pass for many pipelines.** `ci check` and `run --all` work on several pipelines.
Each runs two passes. Pass one calls `open_pipeline()` for every selected pipeline. A binding or
admission refusal there ends the whole command; the CI adapter does not turn it into a per-check
failure (`C:src/decoy/ci/adapters.py:133`). Pass two does the work with the opened pipelines. So
no source of pipeline A is read before the key of pipeline B is admitted
(`C:src/decoy/ci/runner.py:83` validates one pipeline to the end today).

**One display form.** `open_pipeline()` returns, with the config, a display map: for each bound
position, the text `param:<name>`. Every message that names a bound location prints the display
form. The value-free sentry is generated from the list of binding commands, so each command's
stdout, stderr and `--json` are checked with a seeded credential and a marker in every bound
location; a new binding command is in the sentry without a hand edit.


**The placeholder, and who may issue it.** One function, `hold_secret_ref()` in
`src/decoy/secret_stores/`, takes a resolved reference out of the config. It returns the config
with a fixed placeholder in `global_settings.mask_secret_ref`, and a `HeldSecret` object (private
field, redacted `repr`) that only `_admitted` reads. Two callers issue placeholders:
`bind_params`, for a reference that a parameter supplies (`param:<name>`), and
`apply_mask_secret`, for the effective reference when its scheme is a store, from the flag or from
the YAML (the one fixed text `store:held`, the same for every store and every locator). A literal
`env:` or `file:` reference stays in the config as today, so every existing hash is unchanged.

The CLI shape rule trusts a placeholder only with its object. `mask_secret_ref_problem`
(`C:src/decoy/_mask_secret.py:72-95`) and its second call at `C:src/decoy/cli/run/_prepare.py:461`
take the `HeldSecret`; a placeholder passes only when it is the one that object issued. A typed
`param:client_key` or `store:held` in YAML or on the flag has no object and is refused with
`INVALID`. A binding command runs the shape rule after binding, so an unbound `{param:}` mapping
never reaches the string check. `BOTH_SET` is unchanged. `decoy.mask(config=dict, params=...)`
(`C:src/decoy/api.py:136`) binds through the same `bind_params`.

The engine gets the admitted provider, so it never resolves a placeholder ("a programmatic
key_provider wins", `E:src/decoy_engine/secret_providers/_preflight.py:389`). Its parser already
parses any well-formed `scheme:locator` (`E:src/decoy_engine/secret_providers/_types.py:94-101`).
83-E1 reserves both names: the registry refuses a provider called `param` or `store`
(`_registry.py:18`), so neither can ever resolve. Every public hash and every text that is built
from the config (`config.semantic_hash` at `C:src/decoy/cli/run/_result.py:214`, the
`decoy validate compile` artifact, the weak-secret refusal at `C:src/decoy/cli/extras.py:281`)
sees the placeholder by construction. "Public" means a value that leaves the process; the
engine's process-salted cache digest (`_preflight.py:239`) is not one.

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
(`_mask_secret.py:66-69`). The parser has one hard-coded store branch (`_types.py:126`). boto3 is in
the optional `cloud` extra of the engine and of the CLI (`C:pyproject.toml:233`); the CLI maps it to
that extra for install hints (`C:src/decoy/cli/extras.py:31`). No AWS, Google or Azure adapter exists.

**Behavior.**

- Reference forms. `vault://<mount>/<path>?version=<N>&field=<f>&encoding=<e>` (unchanged). `aws-sm://<region>/<secret-name>?version_id=<uuid>&encoding=<e>[&field=<f>]`, or the full ARN form `aws-sm:arn:aws:secretsmanager:<region>:<account>:secret:<name>?version_id=...` (the region comes from the ARN). `gcp-sm://<project>/<secret>?version=<N>&encoding=<e>`. `azure-kv://<vault-name>/<secret>?version=<32 hex>&encoding=<e>`.
- A version is required. `latest`, `AWSCURRENT`, `AWSPREVIOUS`, `0` and an empty version are `bad_secret_ref`. The adapter compares the version in the response with the pinned one. Google payloads are checked against `data_crc32c`.
- `key_version` is the pinned version (`v<N>`, the AWS UUID, or the Azure hex id). Each fits `KEY_VERSION_PATTERN` (`E:src/decoy_engine/keyprovider.py:274-276`).
- Credentials come from each SDK's default chain (Vault environment variables through `client_from_env`, the boto3 chain, Google ADC, `DefaultAzureCredential`). A reference holds no credential. The CLI adds no credential flag.
- The CLI builds one registry per command (`env`, `file`, and the store the reference names) and passes it to `admit_mask_key(registry=...)`. It does not change the process default registry. The store module is imported only when a reference names its scheme.
- The CLI scheme set comes from the registrar; the literal `_REF_SCHEMES` goes away. The hard-coded `vault:` test at `_mask_secret.py:92` becomes a lookup in the engine grammar table.
- One read per run, with a 10 second connect and read limit and at most two attempts.
- A missing SDK is `secret_provider_unavailable` with the install hint that the existing helper builds (`_MODULE_TO_EXTRA` and `install_line` in `C:src/decoy/cli/extras.py:31`). AWS reuses the existing `boto3` to `cloud` row; `hvac`, the Google and the Azure SDK add one row each. No second mapping is added. Every failure maps by exception type to a registered reason with fixed text. No reference, path, field, token or SDK message is printed.
- Every store-scheme reference, from `--mask-secret` or from the YAML, goes through `hold_secret_ref()` (section 4): the config and its public hash hold `store:held`. The text does not name the store, so a Vault run and a Google run with the same key bytes and version have equal public documents.

**Slices.**

| Slice | Repo | Content | Risk | Size (src + tests) |
|---|---|---|---|---|
| 83-E1 | engine | CI lane with a Vault dev server; the five live tests run and must pass with zero skips; fix what they find; replace the hard-coded branch with a scheme grammar table; the registry refuses providers named `param` and `store` | R2 | 150 + 250 |
| 83-C1 | CLI | per-command registry in `_admitted`; `hold_secret_ref()` and the `HeldSecret` shape rule; the `hvac` row in the install mapping; one registrar package (`src/decoy/secret_stores/`) that is the source of the scheme set, with a `PENDING_SCHEMES` list for engine schemes the CLI does not register yet; `hashicorp-vault` extra; `INVALID`, `FLAG_HELP` and `UNKNOWN_PROVIDER` texts; the pinned refusal test moves; `decoy explain keys`; docs | R2 | 180 + 300 |
| 83-E2 | engine | `aws_sm.py` adapter on boto3 `get_secret_value`, in the `cloud` extra; docs mark it "ready to test, not live-verified". Done-state: the merge adds an AWS item to the OPEN-LIVE-CHECKS list in the vault `OWNER-OPEN-DECISIONS.md` | R2 | 250 + 400 |
| 83-E3 | engine | `gcp_sm.py` and `azure_kv.py` adapters; two optional extras, exact pins, dependency review (license, provenance, `pip-audit`); Done-state: the Google live run is recorded in `docs/records/`, and the merge adds an Azure item to the OPEN-LIVE-CHECKS list in the vault `OWNER-OPEN-DECISIONS.md` (docs mark Azure "ready to test, not live-verified"); two PRs under this id (Google, then Azure), one lock change, one engine release | R2 | 450 + 650 |
| 83-C2 | CLI | register the three stores; the Google and Azure rows in the install mapping; the guide names which signed artifacts carry each SDK; `PENDING_SCHEMES` becomes empty and is deleted; extras; docs guide "Mask secret from a secret store"; QA rows | R2 | 120 + 250 |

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
| AT-83-11 | 83-C1, again at 83-C2 for the cloud stores | runs of one pipeline that differ only in the store reference give an equal `config.semantic_hash` and, for the flag form, byte-equal run result and manifest (run id and time normalized); for the YAML form the same holds apart from `config.file_sha256` and `pipeline_fingerprint`, which hash the file. Cases: two `vault://` locators with markers in mount and path; the flag form and the YAML form; and, at 83-C2, Vault against Google against AWS against Azure with the same key bytes and version (SDK-level fakes). A typed `store:held` is refused with `INVALID` |
| AT-83-12 | 83-C1 for `hvac`, 83-C2 for the rest: from a clean install with no extra, each store reference prints the remedy that `install_line` builds for `decoy-cli` and the right extra; the text is equal to the helper's output |
| AT-83-13 | 83-E1: registering a provider named `param` or `store` raises; every other name registers as today |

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
- The parameter file cannot be overwritten. Its identity is protected at command entry by the option callback, and the atomic writer family refuses it for every writer (section 4).
- Messages. A warning or refusal that names a bound location prints `param:<name>`, for example "`--source` differs from `param:orders_path`" in `report integrity` (today `C:src/decoy/cli/report/_integrity.py:156` prints the resolved path). The resolved value is in no message.
- A loader caller that is still on the ratchet list refuses a pipeline that declares parameters (`param.command_unsupported`), so no command accepts a bound secret before it has the opening step.
- Codes: `param.undeclared`, `param.missing`, `param.unused`, `param.duplicate`, `param.invalid_value`, `param.position_unsupported`, `param.secret_ref_default`, `param.file_unreadable`, `param.file_malformed`; warning `param.file_undeclared`.
- Load does not bind. The loaders return declarations and unbound references. `bind_params(pipeline, inputs)` returns the concrete config. A config with an unbound reference never reaches the engine.
- Commands that bind (they admit a secret or read sources): `run`, `validate`, `validate compile` (`compile_explain.py:178`; it writes the plan artifact, the top-level `decoy plan` is gone), `ci check` (`cli/gate/_layers.py:174`), `tokenize` (`tokenize.py:196`), `detokenize` (`tokenize.py:548`), `unmask` (`unmask.py:145`), `report vault` (`reports/_vault.py:108`), `subset` (`subset.py:157`), preflight (`preflight/__init__.py:194`), `report fidelity` (`report/_fidelity.py:253`), `report integrity` (`io/_integrity_report.py:292`) and `decoy.mask(params=...)` (`api.py:146`). `decoy scan` takes source files and no pipeline, so it has no parameters. A command added by a later sub-plan that loads a pipeline is caught by the sentry.
- Unbound readers (the allowlist): `decoy convert` and `decoy fmt` (`cli/lang/_convert.py:77`, `:165`), the scaffolds (`cli/lang/_scaffold.py:83`, `cli/gen/_scaffold.py:147`) and the name lookup in `cli/io/_placement.py:632`. They keep `param`, `$name` and `{param:}` as written.
- `.decoy` resolves `$name` through the name table that resolves `let` today; the table gains a second kind.
- `decoy run --all` passes one set of values to every pipeline. Pass one opens every pipeline (bind, shape, key admission) before the first child starts; a refusal ends the command. A name that no pipeline declares is an error and nothing runs. A name that only some declare is a warning for the others. The parent then compares the bound output destinations of all children with the existing placement identity rule (`_placement.py:145`); two children with one destination are refused before any child starts.
- Secret reference by parameter (CLIENT-KEYS part 1). The placeholder rule of section 4 holds: the resolved reference goes to admission only.
- Fail closed (CLIENT-KEYS part 2). A parameter at `mask_secret_ref` must have no default: `param.secret_ref_default` at bind, from PP-C1, the first slice in which such a binding works (Q7). No other key is tried. Admission is the third step of `open_pipeline()` on every binding command, so it comes before any source is opened or read and before any data is staged. The order per command:

| Command | Order for a parameter-bound reference | Changed from today |
|---|---|---|
| `run` | usage; the placement collision check (it stats source paths, `_placement.py:159`; no open); `open_pipeline()` (`param.*`, shape, key admission); source open, pre-scan, execution | admission moves ahead of the source checks and the pre-scan |
| `validate`, `validate compile`, preflight, `subset`, `report fidelity`, `report integrity` | usage; `open_pipeline()`; then source facts (a Parquet footer read at `C:src/decoy/cli/_sources.py:507` through `cli/gate/_validated.py:71`) and the command's work | these commands admit no key today; for a parameter-bound reference they now need it |
| `ci check`, `run --all` | usage; pass one: `open_pipeline()` for every selected pipeline; pass two: the checks or the children | every key is admitted before any pipeline's source is read |
| `tokenize` | usage; `open_pipeline()`; source load | admission moves ahead of the source load |
| `unmask`, `detokenize` | Click's `exists=True` check of the input path (`unmask.py:78`, `tokenize.py:482`; a stat); `open_pipeline()`; input read (`unmask.py:206`, `tokenize.py:664`) | a missing input file still wins over a missing key; admission moves ahead of the read of an existing input |
| `report vault` | usage; `open_pipeline()`; vault open | none |
| `decoy.mask()` | argument checks; `open_pipeline()`; then `data=` staging (`api.py:569`) | admission moves ahead of staging |

  A pipeline with a literal reference keeps the order it has today on every command.
- The weak-secret refusal names a literal `env:NAME` as today. For a parameter-bound reference it prints the fixed text only, because the config holds the placeholder.
- Records. The run result gains `params`: name and source (`cli`, `file` or `default`) for each one. A location parameter also records its value after the one redaction choke point (`C:src/decoy/safe_url.py`). A secret-reference parameter records name, source and the kind `secret_ref`; no scheme and no locator. `params_fingerprint` is the SHA-256 of the canonical redacted bindings; a secret-reference parameter adds its name and kind only. The evidence manifest does not change: the engine's `EvidencePayload` forbids extra fields (`E:src/decoy_engine/records/_payloads.py:126`), so the manifest gets these fields in 1.2d with that model. `pipeline_fingerprint` stays the hash of the file. Parameter values never go to logs. PP-C3 updates the parameterization doc to these rules.
- The guide says: a `--param` value is visible in the process list, so a location that holds a credential goes in an owner-only values file. It also says: compare outputs or use sub-plan 1.2c's `key_id` to confirm that two clients did not get one key.
- `${...}` stays refused.

**Slices.** Release split superseded (decided 2026-12-11), re-plan pending: the order and the
prerequisites in this table are for one 1.2 release. See the note at the top of this file.

| Slice | Repo | Content | Risk | Size |
|---|---|---|---|---|
| PP-E1 | engine | additive run-result fields `params` and `params_fingerprint` (`RunResult` forbids unknown keys, `E:src/decoy_engine/run_result/_model.py:242`); the location export pointer for `params[].value` in the result record kind (`E:src/decoy_engine/records/_kinds.py:131`); the `param.*` reasons | R2 | 90 + 180 |
| PP-C1 | CLI | after 83-C1, on the CLI pin `repin-1.2a-1` (engine release with 83-E1 and PP-E1). Unbound parse in the loaders; `bind_params` and `open_pipeline()` in a new `src/decoy/params/` package; YAML `params` and `{param:}`; `--param` and `--param-file` with the relative path rules on `run`, `validate` and `validate compile`, each through `open_pipeline()` with admission; the write guard in the atomic writer family with `protect()` in the option callback, and the writer list; the display map and the generated value-free sentry; `param.command_unsupported` for callers on the ratchet list; the placeholder through `hold_secret_ref()`; the no-default rule; position allowlist; codes; the caller sentry with the not-yet-moved callers on a ratchet list | R2 | 600 + 900; two PRs under this id (write guard, binder and options; then `open_pipeline()`, admission and the display map) |
| PP-C1b | CLI | `open_pipeline()` in the other ten callers; the two-pass opening in `ci check` and `decoy.mask(params=)`, with dict configs; `run --all` with the two-pass opening and the duplicate-destination check; the ratchet list shrinks to the five unbound readers; IC-1 | R2 | 250 + 500 |
| PP-C2 | CLI | `.decoy` `param` and `$name`: grammar, lowering, `decoy fmt`, `decoy convert` round trip that keeps references unbound; reuse of the `let` name table | R2 | 250 + 350 |
| PP-C3 | CLI | `params` and `params_fingerprint` in the run result (builder in `src/decoy/params/`); the default run stores, reads and exports the result record; CLI reference, `.decoy` language page, guides `docs/guides/parameters/` and `docs/guides/client-keys/`; QA rows | R2 | 180 + 350 |

**Acceptance tests.**

| Cell | Slice | Asserts |
|---|---|---|
| AT-PP-1 | PP-C1 | sameness: every pipeline in `examples/`, the packaged templates and the test corpus loads to an equal config and an equal `pipeline_config_hash` on the base head and on the slice head (snapshot recorded first) |
| AT-PP-2 | PP-C1 | `${...}` is still `config.variable_token` (the existing test, unchanged) |
| AT-PP-3 | PP-C1 | the worked example of the doc: three parameters, three sources, exact values |
| AT-PP-4 | PP-C1 | run against the installed pin `repin-1.2a-1`: each row of the errors table gives its registered `param.*` code from the engine, exit 1, no source opened, nothing written |
| AT-PP-5 | PP-C1 | the three relative-path rows |
| AT-PP-6 | PP-C1 | guard: a `{param:}` at a strategy field refuses. Mutation: remove one position check; the sentry turns red |
| AT-PP-7 | PP-C2 | parity: one pipeline as YAML and as `.decoy`, same inputs, equal bound config |
| AT-PP-8 | PP-C3 | records: a credential in a location value and a seeded marker reach no surface; a secret-reference parameter records name, source and kind only; the fingerprint is over redacted bindings; the manifest bytes are equal to a run with no parameter record (the manifest does not change) |
| AT-PP-9 | PP-C1 | hostile values: `{param: x}`, `$y`, `${z}`, a newline, a YAML document marker. Each stays a literal string |
| AT-PP-10 | PP-C1b | every binding command takes `--param` and `--param-file` (command-tree walk); `decoy scan` does not; without a value a required parameter is `param.missing` |
| AT-PP-11 | PP-C1b | `tokenize`, `detokenize`, `unmask` and `report vault` on a pipeline whose secret reference is a parameter: the same `--param` gives the same key as the run, and round trips recover the source |
| AT-PP-12 | PP-C2 | `decoy fmt` and `decoy convert` keep every declaration and reference unbound, YAML to `.decoy` and back |
| AT-PP-13 | PP-C1 | guard: every loader caller goes through `open_pipeline()` or is on the allowlist; no module outside `src/decoy/params/` calls `bind_params` or admits for a bound reference. Mutation: add a loader call that reads a source before `open_pipeline()`; the sentry turns red. A seeded bypass raises the count |
| AT-PP-14 | PP-C1b | `run --all` over two pipelines with a `--param` name that neither declares: error before either child starts; no output for either |
| AT-PP-15 | PP-C1, again at PP-C3 | reference-blind documents: runs that differ only in the bound reference give byte-equal `decoy validate compile --no-profile --format json` artifacts (exit 0, parsed), run results (run id and time normalized), `config.semantic_hash`, `params_fingerprint`, and refusal texts for a weak secret, a missing secret and a denied read. The cell varies the locator inside one scheme and the scheme itself (`env:`, `file:`, and from the IC-1 head `vault://`), with the same key bytes and version. No marker on any surface |
| AT-PP-16 | PP-C1 | order boundary: for a literal-reference pipeline with a missing source and a missing secret, the error that `run`, `tokenize` and `decoy.mask()` give is the one recorded on the base head; the weak-secret refusal still names a literal `env:NAME`; `unmask` and `detokenize` with a missing input still give the Click error first |
| AT-CK-1 | PP-C1b | two clients, one pipeline, one source value: the outputs differ. Inside one client two runs give equal output and a parent-child join holds |
| AT-CK-2 | PP-C1 for `run`, `validate`, `validate compile`; PP-C1b for `ci check`, `tokenize`, `detokenize`, `unmask`, `report vault`, `decoy.mask()` | the real command as a child process with an audit hook, a missing secret for a parameter-bound reference, `pre_scan` configured, once with existing inputs and once with a missing input: the error is the one the order table names; no `open` event on a source path and no staged data before the refusal; no output, vault or evidence. One named case: a local Parquet source, the variable unset, `decoy validate compile pipeline.yaml --no-profile --param client_key=env:DECOY_R2_ABSENT --output plan.json` gives the missing-key refusal, zero opens of the Parquet file and no `plan.json` |
| AT-CK-3 | PP-C1 | a default on a secret-reference parameter is `param.secret_ref_default`, from the first head on which the binding works |
| AT-CK-5 | PP-C1 | `--mask-secret` with a YAML reference bound by a parameter is still the `BOTH_SET` error |
| AT-PP-17 | PP-C1; the `unmask` case at PP-C1b | the parameter file survives every writer. Table test over every public destination entry of `_atomic`, `_atomic_batch` and `_private_file` (directly, through a symlink, through a hard link). Command cases: `--result`, `--evidence-out`, a declared target, `decoy validate compile pipeline.yaml --no-profile --format json --param-file nightly.params --output nightly.params`, `decoy run pipeline.yaml --param-file nightly.params --result nightly.params --notify bogus` (usage refusal), `decoy unmask pipeline.yaml masked.csv --param-file nightly.params --output nightly.params`; each with a good bind, a malformed file and a refused key. Every case refuses and the file bytes are equal before and after. Mutation: remove the check from one family entry; the table test fails |
| AT-PP-18 | PP-C1b | `run --all` over two pipelines whose target parameter binds to one absolute path: refused before either child starts; nothing is written |
| AT-PP-19 | PP-C3 | a default parameterized run stores its result record and its evidence record in the library; both read back; the result export carries the location pointer; no "store failed" warning |
| AT-PP-20 | PP-C1; PP-C1b for the API | the shape rule: a bound `{param: client_key}` passes on `run`; a typed `param:client_key` in YAML and on `--mask-secret` is `INVALID`; `decoy.mask(config=dict, params=...)` with a bound reference works and with a typed placeholder is refused |
| AT-PP-21 | PP-C1b | many pipelines: `decoy ci check ci.yaml --param-file nightly.params` with full validation, pipeline A's Parquet source present and pipeline B's bound key missing gives the key refusal, exit as a refusal (not a per-check failure), and zero source opens across both pipelines. The same for `run --all`: no child starts |
| AT-PP-22 | PP-C1 for `run`, `validate`, `validate compile`; PP-C1b for the rest | generated value-free sentry: for every binding command (from the command-tree walk of AT-PP-10) and every bound location, a seeded credential and marker in the resolved value reach no stdout, stderr or `--json`. Named case: `decoy report integrity masked.csv --source source.csv --config pipeline.yaml --param-file nightly.params` with a credential in the configured source URL prints `param:<name>` in the mismatch warning and no credential. Mutation: print the resolved path in one warning; the sentry fails |
| AT-PP-23 | PP-C1 | a command still on the ratchet list refuses a pipeline that declares parameters with `param.command_unsupported`, before any source is opened |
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
| `--result` or a target names the parameter file | the existing collision refusal; the parameter file is unchanged |
| two `--all` children bind one target | refused before any child starts |

**Depends on.** 83-C1 before PP-C1 (`hold_secret_ref()`, the shape rule and the writer order on `_mask_secret.py`). PP-E1 before PP-C3 (the fields). IC-1 runs at PP-C1b. decoy-web is
paused, so PP-C3 writes the guide text in this repo and the web page follows.

## 7. Class table

| # | Class | Closing structure | Sentry or property test | Mutation that must turn it red |
|---|---|---|---|---|
| 1 | Value-bearing output | fixed text per reason code; the placeholder keeps a bound reference out of every config-derived text and hash; one redaction choke point for locations | seeded markers on every surface: AT-83-3, IC-1, AT-PP-8, AT-PP-15, AT-PP-22 (generated over every binding command), AT-83-11 | put the resolved reference in the bound config; AT-PP-15 fails |
| 2 | Cleanup on an exit path | the write guard is inside the one atomic writer family and is armed at command entry, so every writer and every failure path is covered; admission keeps its `AdmissionScope` | AT-PP-17 (table over every family entry; early-failure case), G-ONE-ATOMIC-WRITER | remove the check from one family entry; AT-PP-17 fails |
| 3 | State machine and concurrency | `ci check` and `run --all` open every pipeline in pass one; `run --all` checks bound destinations across children before the first starts; binding is a pure function; the per-command registry is not shared | AT-PP-18, AT-PP-14, AT-PP-21 | remove the cross-child check; AT-PP-18 fails |
| 4 | Route parity and silent fallback | `open_pipeline()` is the one opening step, before a route is chosen and before any source read; every loader caller uses it or is allowlisted | AT-PP-13 caller sentry; AT-PP-10 command walk | add a loader caller with no bind; the sentry fails |
| 5 | Referential integrity | N/A: no slice changes FK execution | AT-CK-1 join cell | N/A: no FK code changes |
| 6 | Untrusted producer | SDK errors rebuilt from registered codes; the values file is parsed with a bounded line reader; a parameter value is never parsed again | AT-83-3, AT-PP-9 | pass an SDK message through; a marker test fails |
| 7 | Check then use (TOCTOU) | the `file:` secret keeps the check on the open descriptor; no new path check is added | existing `_mask_secret` tests, AT-83-8 | N/A: no new check-then-use site |
| 8 | Weak tests and overclaimed evidence | section 3 rules; the live lane fails on a skip; cross-feature cells belong to the later slice | AT-83-1 skip count; IC-1 placement | mark one live test skipped; the lane fails |
| 9 | Behavior-preserving refactor drift | the loader change is covered by a characterization snapshot first | AT-PP-1, AT-PP-16 | change one loader default; the snapshot fails |
| 10 | Frozen contract drift | additive optional fields and schemes only | run-result schema snapshot; AT-PP-8 manifest-equal cell; AT-PP-19 | make `params` required; the corpus fails |

## 8. Enumerations (from the code at the bases)

### Exit paths

- CLI exit codes: `EXIT_OK` 0, `EXIT_USAGE` 1, `EXIT_WARNINGS` 2, `EXIT_RUNTIME` 3, `EXIT_FINDINGS` 4, `EXIT_CAPACITY` 5, `EXIT_PARTIAL` 6 (`C:src/decoy/cli/exit_codes.py:45-107`). `exit_code_for` is the one map (`exit_codes.py:208`). New refusals add rows there.
- Secret admission: `AdmissionScope` closes on every exit (`C:src/decoy/_mask_secret.py:201-209`).
- Checked secret file: the descriptor closes in `finally` (`_mask_secret.py:194-199`).
- Bind refusals (new): every `param.*` error ends the command before admission and before sources.
- Writers that can reach the parameter file: `--result` (`C:src/decoy/cli/run/_result.py:473`, replace mode; `:570` on an early refusal), `--evidence-out` (`C:src/decoy/cli/run/_evidence.py:86`), declared targets (`C:src/decoy/cli/io/_batch.py:275`), `unmask --output` (`C:src/decoy/cli/unmask.py:269`), the compile artifact (`C:src/decoy/cli/compile_explain.py:270`). All end in the atomic writer family, where the guard is.

### Routes

- Run routes: resident, chunked, auto-chunk, out-of-core, sink. Binding and admission end before the route is chosen, so no route has its own parameter code.
- Keyed surfaces that admit the secret: `run`, `tokenize`, `unmask`, `report vault`, `decoy.mask()` (`_mask_secret.py:214-220`).
- Loader callers: the thirteen that bind and the five unbound readers, listed with file and line in section 6.
- Secret schemes today: `env`, `file`, `vault` (`_mask_secret.py:38`); new `aws-sm`, `gcp-sm`, `azure-kv`; reserved placeholders `param`, `store`.

### FK shapes

N/A for new execution code: no slice changes how a foreign key is masked. AT-CK-1 checks a
single-column parent-child join inside one client.

### Fields

- Manifest `cli-local-1`: 18 fields (`C:src/decoy/cli/evidence.py:105-123`). Unchanged; `EvidencePayload` forbids extras (`E:src/decoy_engine/records/_payloads.py:126`).
- `RunResult` (`E:src/decoy_engine/run_result/_model.py:242`, unknown keys forbidden). New optional: `params`, `params_fingerprint`.
- A `params` entry: `name`, `source`, and either `value` (a redacted location) or `kind: secret_ref`.
- `SecretRef`: `scheme`, `locator`, `encoding`, `key_version` (`E:src/decoy_engine/secret_providers/_types.py:64`). Unchanged.

### Output surfaces

- stdout and stderr (run card, warnings, refusals), `--json` objects and the error object.
- Files: outputs, the run vault, the token vault, the manifest, the run result.
- Logs, OpenTelemetry spans, notifications, the support bundle.
- Help and usage errors (a bad `--param` must not echo its value), `decoy explain` pages, the `decoy validate compile` artifact.
- Every hash that leaves the process (`config.semantic_hash`, `pipeline_fingerprint`, `params_fingerprint`).

## 9. Reuse inventory

| Need | Existing piece |
|---|---|
| secret contract, preflight, cache, error map | `E:src/decoy_engine/secret_providers/` (`admit_mask_key`, `SecretProviderRegistry`) |
| Vault adapter | `secret_providers/vault.py` |
| pipeline loaders | `C:src/decoy/_config_file.py` |
| `.decoy` name resolution | the `let` table in `C:src/decoy/lang/` |
| redaction of locations | `C:src/decoy/safe_url.py` |
| install hint for a missing SDK | `_MODULE_TO_EXTRA` and `install_line`, `C:src/decoy/cli/extras.py:31` |
| the one atomic writer family and its sentry | `C:src/decoy/_atomic.py`, `_atomic_batch.py`, `_private_file.py`; `C:tests/sentry/test_atomic_writer.py` |
| destination identity | `file_id`, `C:src/decoy/_atomic_batch.py:113`; `C:src/decoy/cli/io/_placement.py:145` for `run --all` |
| value-free text sentries | `C:tests/sentry/cli_text/` |
| reason registry | engine `reasons/`; the CLI `exit_code_for` map |
| leak sentries | `.semgrep/f13-secret-providers.yml`; the CLI text sentries in `tests/sentry/cli_text/` |

New machinery and its reason: the scheme grammar table (four stores need one parser rule each),
the parameter resolver (no binder exists), the placeholder (it removes a redaction step from every
call site).

## 10. Frozen contracts touched

| Contract | Change | Kind |
|---|---|---|
| `secret-provider/v1` | three new store schemes; the registry refuses the names `param` and `store` | additive, plus one named refusal |
| `decoy-run-result/v1` | optional `params`, `params_fingerprint` | additive |
| `cli-local-1` manifest, `EvidencePayload` | none | unchanged |
| pipeline config | `params`, `{param:}` | additive |
| `.decoy` grammar | `param`, `$name` | additive |
| CLI | new options `--param`, `--param-file` on the binding commands; new `params=` on `decoy.mask()` | additive |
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
| PIPE-PARAMS (1.1, decided 2026-12-11), RUN-PARAMS, CLIENT-KEYS parts 1 and 2 | PP-E1, PP-C1, PP-C1b, PP-C2, PP-C3. Release split superseded (decided 2026-12-11), re-plan pending | 5 |
| **1.2a** | | **10** |

About 2,520 source lines and 4,130 test lines, summed from the slice tables. These are estimates.

### Parallel order for two builders

Lane B is superseded (decided 2026-12-11), re-plan pending: the parameter slices move to a 1.1 lane.
Lane A (row 83) stands.

| Step | Lane A (stores) | Lane B (parameters) |
|---|---|---|
| 1 | 83-E1 | PP-E1 |
| release | engine release `1.2a-1` (the first one that holds both 83-E1 and PP-E1), then the CLI repin PR `repin-1.2a-1` (repin checklist, one full suite). The orchestrator does both | |
| 2 | 83-C1 (on `repin-1.2a-1`) | 83-E2 |
| 3 | PP-C1 (after 83-C1) | 83-E3 |
| 4 | PP-C1b | wait for `repin-1.2a-2`, then 83-C2 |
| 5 | PP-C3 | PP-C2 (after PP-C1) |

Lane A holds every writer of `_mask_secret.py` except 83-C2, which comes after PP-C1 by this table.

A third builder is not needed for 1.2a; it can start a stub sub-plan when that plan passes.

Engine releases and repins, by name. `1.2a-1`: 83-E1 and PP-E1 together, so the first CLI slice
that binds (PP-C1) runs on an engine that has the `param.*` reasons, the reserved names and the
run-result fields. No CLI slice of 1.2a starts before `repin-1.2a-1` merges. `1.2a-2`: 83-E2 and
83-E3 (the only release with a lock change), then `repin-1.2a-2`, then 83-C2. An engine release
that brings a grammar row before the CLI registers it does not fail a CLI slice (AT-83-7b).

### Shared-file notes (one writer at a time)

| File | Writers | Rule |
|---|---|---|
| `E:src/decoy_engine/secret_providers/_types.py`, `_registry.py` | 83-E1, 83-E2, 83-E3 | 83-E1 first (grammar table, reserved names) |
| `E:src/decoy_engine/run_result/_model.py`, `records/_kinds.py` | PP-E1 | alone in 1.2a; later sub-plans add their fields after it |
| `C:src/decoy/_mask_secret.py` | 83-C1, PP-C1, 83-C2 | 83-C1 first (registry), then PP-C1 (resolved reference), then 83-C2 |
| `C:src/decoy/_config_file.py` | PP-C1, PP-C1b, PP-C2 | in that order; PP-C2 starts after PP-C1 merges |
| `C:src/decoy/cli/run/_prepare.py`, `cli/tokenize.py`, `api.py` | PP-C1, PP-C1b | lane A only; `tokenize.py` has 779 lines, so the bind call is one line and its helper is in `src/decoy/params/` |
| `C:src/decoy/cli/project/_run_all.py`, `C:src/decoy/ci/runner.py`, `ci/adapters.py` | PP-C1b | lane A only |
| `C:src/decoy/_atomic.py`, `_atomic_batch.py`, `_private_file.py` | PP-C1 | the guard only; no other slice of 1.2a edits them |
| `C:src/decoy/cli/extras.py` (install mapping) | 83-C1, 83-C2 | one row each, keep both |
| `C:src/decoy/cli/exit_codes.py`, `CHANGELOG.md`, engine `reasons/` | all | keep both on merge |
| `E:pyproject.toml`, `uv.lock` | 83-E3 | one lock change; full suite |
| `C:docs/cli-reference.md` | every CLI slice with an option | generated; build it again at merge |

### Gates

Every slice is R2: two reviewers in order on the exact head. `/code-review` runs at `high` on the
secret lanes (83, PP-C1, PP-C1b). Full suite triggers: each repin (lock), 83-E3 (lock), PP-C1
(config loader), PP-E1 (frozen contract).

## 12. Owner questions (recommended answer first)

**Answered 2026-12-10 (owner): accept every recommended answer in this section, Q18 included (all three behaviors).**

- **Q4. Live checks for the cloud adapters (decided, owner 2026-12-10).** Build all three. Google Secret Manager gets its live check in 1.2: one recorded manual development run with the `decoy-test-ops` service account (GCP is allowed for development, not for running tests). AWS and Azure ship marked "ready to test, not live-verified". The owner runs those live checks later from the OPEN-LIVE-CHECKS list.
- **Q5. Which store SDKs go into the signed download and the image?** Recommended: `hvac` (pure Python) in every artifact. AWS works wherever the existing `cloud` extra is installed; put `cloud` in the signed download if it is not there already (83-C2 checks and the guide says which artifact carries what). The Google and Azure SDKs are pip extras in 1.2.
- **Q6. YAML parameter form `{param: name}`, whole value only?** Recommended: yes. No string interpolation, so a value cannot change the config around it.
- **Q7. A parameter at `mask_secret_ref` must have no default?** Recommended: yes. A default is a silent fallback to another client's key.
- **Q8. CLIENT-KEYS part 4 (a shared key for listed columns): decided, owner 2026-12-10.** Not in 1.2.
- **Q16. A parameter-bound reference and every store reference are in no public hash, so two clients' runs of one pipeline have an equal `config.semantic_hash`. The scheme is not recorded either.** Recommended: yes. The pipeline is the same; the key differs, and 1.2c records which key (`key_id`). The other choice puts a guessable hash of the vault path or variable name in public documents.
- **Q17. The weak-secret refusal does not name a parameter-bound reference.** Recommended: yes. It prints the fixed text; the operator knows which parameter they passed.
- **Q18. Three behaviors came from review after the owner's decision of 2026-12-10.** (a) The engine registry refuses providers named `param` and `store`. (b) A store reference is recorded as `store:held`, so the public documents do not say which store was used. (c) `validate`, `validate compile`, `ci check` and the other binding commands need the key when a parameter supplies the secret reference; a CI job that only validates such a pipeline must have the secret. Recommended: accept all three. For (c) the other choice is to let those commands read sources without the key, which breaks promise 4.

## 13. Pre-mortem

- **A store adapter passes on fakes and fails on the real wire.** Guard: the Vault lane is real; Google gets a recorded live run; AWS and Azure say "not live-verified" and are on the OPEN-LIVE-CHECKS list.
- **A parameter lets a caller change a masking rule.** Guard: the position allowlist and AT-PP-6; whole-value binding and AT-PP-9.
- **Client B runs with client A's key.** Guard: the no-default rule from the first binding slice (AT-CK-3), early admission (AT-CK-2).
- **The bound reference shows up in a hash or a message.** Guard: the placeholder, AT-PP-15.
- **A per-client pipeline cannot be unmasked.** Guard: every keyed command binds; AT-PP-11 and the caller sentry AT-PP-13.
- **Early admission changes an error that users see today.** Guard: it applies only to a parameter-bound reference; AT-PP-16 pins the old order.
- **The CLI or the engine refuses the placeholder.** Guard: the shape rule takes the `HeldSecret` (AT-PP-20, on the CLI and on the API with a dict config); the compile cell runs the real `decoy validate compile` and parses its artifact (AT-PP-15). Codex round 1 read the engine field and admission and found that the engine accepts `param:<name>`.
- **A run destroys its own parameter file, or two `--all` children share a target.** Guard: the write guard inside the atomic writer family, armed at command entry; AT-PP-17; AT-PP-18.
- **A same-class finding repeats at the gate.** Guard: the class table; a third finding of one class stops the slice and returns to this plan.

## 14. Not verified

- Nothing was run. Facts come from reading both repos at the bases named at the top.
- That the engine accepts a placeholder in `mask_secret_ref` when a provider is passed is from Codex round 1's reading (`config/_global_settings.py:120`, `_preflight.py:364`), not from a run.
- The loader-caller list is from a text search. The PP-C1 sentry walks the syntax tree and is the list of record.
- The lines cited for the run order and the new checks (`_prepare.py:461`, `:551`, `:561`, `tokenize.py:349`, `:482`, `unmask.py:78`, `api.py:136`, `:569`, `:639`, `_placement.py:145`, `:159`, `_run_all.py:219`, `_payloads.py:126`, `_kinds.py:131`, `_placement.py:406`, `_run_outputs.py:118`, `compile_explain.py:270`, `gate/_validated.py:71`, `_sources.py:507`, `unmask.py:206`, `tokenize.py:664`) are the ones the reviews cited. `_prepare.py`, `extras.py:31` and `_placement.py:299` were opened; the rest were not.
- Whether the signed download carries the `cloud` extra was not checked; 83-C2 checks it.
- That every writer ends in the atomic writer family was not traced call by call. The existing sentry proves it for move primitives; PP-C1's writer list and the direct-write sentries close the rest. The functions named for the guard (`_classify`, the batch resolve step, the `_private_file` create functions) were read by name and line only.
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

Codex round 1 on this file (`0e1e5bcc3`, 8 V1), closed in revision 2 of this file:

| # | Finding | How it closes |
|---|---|---|
| 1 | the CLI shape check refuses the placeholder | `HeldSecret` provenance in the one shape rule (section 4); AT-PP-20 on the CLI and the API |
| 2 | source access ahead of the key | the per-command order table (section 6): opens and staging come after admission, stats are named; AT-CK-2 runs the real command with an audit hook |
| 3 | a run can overwrite its parameter file | the write guard (revision 3); AT-PP-17 |
| 4 | `run --all` with two writers on one bound target | cross-child destination check; AT-PP-18 |
| 5 | the evidence library rejects the new fields | the manifest and `EvidencePayload` do not change in 1.2a; the fields are in the run result, with the export pointer in PP-E1; AT-PP-19 |
| 6 | two hash counterexamples | the scheme is not recorded or hashed; a store reference becomes one fixed placeholder (`store:held` since revision 3); AT-PP-15 varies the scheme; AT-83-11 |
| 7 | the PP-C1 gate uses the wrong commands | `decoy validate compile` is the compile consumer in PP-C1; `scan` and `plan` are out |
| 8 | the AWS install assumption | boto3 is in the `cloud` extra; the existing mapping and `install_line` are reused; AT-83-12 |

V2-LOG taken: 83-C1 is an explicit dependency of PP-C1; section 1.3 names the registry refusal;
"no public hash" is the wording.

Codex round 2 on this file (`f995a5f9c`, 4 V1), closed in revision 3 by one structure each:

| # | Finding | How it closes |
|---|---|---|
| 1 | a target or a compile artifact can overwrite `--param-file` | one write guard (moved into the atomic writer family in revision 4, section 4); AT-PP-17 with the target and the `validate compile --output` cases |
| 2 | a source read ahead of key admission on `validate` and `validate compile` | one opening step, `open_pipeline()`, that every binding command shares (section 4); the order table; the named Parquet case in AT-CK-2; the caller sentry AT-PP-13 |
| 3 | `store:<scheme>` contradicts the any-scheme promise | one fixed text `store:held` for every store, flag or YAML; AT-83-11 with cross-store equality; the pinned promise is unchanged |
| 4 | PP-C1 can ship against an engine without `param.*` reasons | engine release `1.2a-1` holds 83-E1 and PP-E1; no CLI slice starts before `repin-1.2a-1`; AT-PP-4 runs on that pin |

V2-LOG taken: the order table now says that admission moves ahead of the input read on `unmask`
and `detokenize`.

Codex round 3 on this file (`5f7ae7e0c`, 4 V1). Past the round cap, so each class is closed by a
structure, not by a path:

| # | Class | Structure |
|---|---|---|
| 1 | more than one writer; a failure before the guard exists | the guard is inside the one atomic writer family that G-ONE-ATOMIC-WRITER already forces every move through, and `protect()` runs in the option callback at command entry (section 4); AT-PP-17 is a table over every family entry plus the two commands from review |
| 2 | a source read before admission across many pipelines | a two-pass opening in `ci check` and `run --all`: every pipeline is opened before any is worked on, and a refusal is terminal (section 4); AT-PP-21. `open_pipeline()` stays for one-pipeline commands |
| 4 | a resolved value in a message | one display form, `param:<name>`, and a value-free sentry generated from the binding command list (section 4); AT-PP-22 with the `report integrity` case |

V2-LOG (orchestrator ruling, not a V1, no design change): finding 3. Change only the store locator
that an author wrote in the YAML file, with the same key bytes and version: `config.file_sha256`
(`C:src/decoy/cli/run/_result.py:212`) and `pipeline_fingerprint` (`C:src/decoy/cli/evidence.py:261`)
change, because they hash the file's bytes. They show that the file changed, not which store or
which secret. Promise 3 and AT-83-11 now say so. A parameter or the flag keeps the locator out of
the file.
file; B1, B4, H1, H2, H6 (b, c, d), H7 and H8 belong to the stubs.

## 17. Review record: the advisor redesign check

- **V1, `param.command_unsupported` too late for multi-pipeline commands on the PP-C1 head.** Closed by merge order. PP-C1 and PP-C1b are one stacked pair: one full suite on the stack top merged into main, then both merge in order in the same tick, with no CLI release or tag between them. So no released CLI accepts parameter declarations without the two-pass opening in `ci check` and `run --all`. A builder that cannot land PP-C1b in the same tick holds PP-C1.
- **The update-check cache write before `protect()`.** Orchestrator ruling: not a V1. It needs the user to name `update-check.json`, or a hard link to it, as the parameter file. V2-LOG: move the update-cache refresh after option parsing, or route it through the atomic writer family, in a later row.
