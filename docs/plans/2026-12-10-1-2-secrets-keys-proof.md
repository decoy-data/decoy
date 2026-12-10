Status: plan

# Release 1.2: secrets, keys and proof (rows 83, 79b, PIPE-PARAMS, CLIENT-KEYS, TOKEN-VAULT-MAC, crypto inventory, 72, 30, 32, DRIFT-LIGHT)

Owner: Cam. Author: Fable (Architect). Date: 2026-12-10. Risk: R2 (secrets, crypto, stored formats,
frozen contracts). Bases: CLI `origin/main` `c893f958`, engine `origin/main` `696a0b5c0` (0.28.14).

Rules consulted: `/home/cam/dev-rules/README.md`, `00-universal.md`, `risk-and-exceptions.md`,
`development-loop.md` (PLAN), `security.md`, `config-secrets-and-supply-chain.md`,
`api-and-compatibility.md`, `data-and-migrations.md`, `cross-cutting-concerns.md`, `reuse-first.md`,
`testing.md` (Test depth); vault `Decoy-Plan-Contract-and-Defect-Catalog.md`; CLI `CODEMAP.md`
"Where Things Go".

Sources: section layout `C:docs/roadmap/releases-1x/section-2.md` and the group rows on branch
`docs/roadmap-1x-sections` (PR #585); the fact-checked record
`C:docs/records/2026-12-10-enterprise-readiness-reconciliation.md` (PR #584), sections E2 and E3;
the gated plans `E:plan/f09-domain-version` (F09) and `E:plan/f33-v1` (F33);
`C:docs/roadmap/pipeline-parameterization.md`. `E:` is the engine repo, `C:` is this repo.

## 0. Summary for the owner

| Part | Rows | Slices | With the two cuts (Q2, Q14) |
|---|---|---|---|
| Keys | 83, 79b, PIPE-PARAMS with RUN-PARAMS, CLIENT-KEYS, TOKEN-VAULT-MAC, crypto inventory, one shared preparation slice | 24 | 22 |
| Proof | 72, 30, 32, DRIFT-LIGHT | 13 | 11 |
| Total | 10 rows | 37 | 33 |

The roadmap sized the known parts at about 15 slices and left five items not sized. The full count
is 37. Three builders can run three lanes of 11 to 13 slices each (section 19). The proof part
shares two files with the keys part and no design, so it can move to 1.4 as one unit (Q1).
Revision 2 (2026-12-10) answers Dennis round 1: 4 blockers, 8 high findings and 13 logged items.

Row 72 confirmed: no engine route writes a signed bundle, so three producer slices come with the
two verifier slices. Row 83 confirmed NOT STARTED. Row 32 is closer than its row says: the engine
drift verdict exists, and the CLI does not call it yet.

## 1. Frame

### 1.1 What 1.2 promises (pinned)

1. A mask secret can come from HashiCorp Vault KV v2, AWS Secrets Manager, Google Secret Manager or Azure Key Vault. The reference pins one version. The masked output is byte-equal to a run that reads the same bytes from `file:`.
2. Every keyed run records which key era made each keyed column, and a value-free key identifier. An operator can preview what a key change breaks before the change.
3. One reviewed pipeline runs for many clients with declared parameters. Each client can have its own mask key, and a missing key stops the run before any source is read.
4. A new token vault detects edits. The operator can also encrypt it.
5. One page lists each cryptographic primitive, where Decoy uses it and its standard.
6. A run can write a signed evidence bundle, and `decoy report verify-signed` checks it offline.
7. A run can compare its sources with a scan baseline: a full drift check (row 32) and a cheap structure check that reads no data rows (DRIFT-LIGHT).

Every item is opt-in. A pipeline and a vault that are valid in 1.1 keep their results, except the
named changes in section 1.3.

### 1.2 Non-goals

- Leased or dynamic secrets, background renewal, 1Password, SOPS and systemd credentials.
- KMS-held signing keys, key revocation tooling, the platform release gate (F33 platform slices).
- A shared key for listed columns across clients (CLIENT-KEYS part 4, Q8).
- Parameters in masking rules, strategies, caps or expressions. String interpolation of parameters.
- A FIPS 140 validation. The inventory page says so.
- Cloud inputs and cloud baselines for DRIFT-LIGHT (row 87, 1.8).
- Rows 80 (F15 publication block) and 31 (DIST-INTEGRITY). They stay in 1.12.
- Defending against an attacker who replaces a whole token vault file with an older copy.
- Hostile in-process code (V1 threat model: accidental leaks only).

### 1.3 Named behavior changes (each gets a CHANGELOG line)

| Change | Was | Becomes |
|---|---|---|
| `vault://` reference in the CLI | refused, `secret_provider_unknown` | resolved through Vault |
| top-level `params` key and a `{param: name}` value | refused as unknown config | accepted |
| `scan_baseline.sha256` set and the file differs | run passes | run stops, `baseline_digest_mismatch` |
| `scan_baseline.on_drift` set | warning `DRIFT_NOT_CHECKED`, no check | the check runs; `fail` can stop the run |
| a new token vault | schema 1, no MAC | schema 2 with a MAC; `detokenize` on it needs the mask secret (AT-TV-4) |
| append to a version 2 vault after a key rotation | version 1 reused the stored tokens under any key (`C:src/decoy/cli/_token_vault.py:23-25`) | refused, `vault_key_mismatch`, until `decoy vault migrate` re-seals it (AT-TV-10) |
| CLI texts `INVALID`, `FLAG_HELP`, `UNKNOWN_PROVIDER` | name `env:` and `file:` only | name the store schemes; codes and exits do not change (AT-83-10) |
| any `scan_baseline` block, with or without `on_drift` | not opened by a run | bound at run start; an unreadable file with no pin is a new warning (AT-30-6) |
| evidence manifest and run result | no `domains`, `key_id`, `params`, `scan_baseline`, `drift`, `structure` | optional new fields |

No other behavior changes. Each row names the boundary test that proves the rest is the same.

## 2. Established solutions (searched 2026-12-10, online and in both repos)

| Problem | Source followed | Use in this plan |
|---|---|---|
| Secret version pin | Vault KV v2 read API with `version=N`; AWS `GetSecretValue` (`VersionId`; with no version it returns `AWSCURRENT`); Google Secret Manager best practices ("reference secrets by their version number", not `latest`; verify `data_crc32c`); Azure Key Vault Get Secret (no version returns the latest) | every store reference must pin a version; an alias or a missing version is `bad_secret_ref`; the returned version must equal the pinned one |
| Key derivation and key check | HKDF-SHA256, RFC 5869, through the engine's `hkdf_sha256` (`E:src/decoy_engine/determinism/_hkdf.py:77`). Key check value (payment HSM practice, PKCS#11 `CKA_CHECK_VALUE`): the engine's one `key_check_value`, an HMAC-SHA256 of a fixed label cut to 16 hex (`E:src/decoy_engine/internal/crypto.py:61`), guarded by `E:tests/sentry/test_one_key_check.py`, labels frozen in `DERIVATION_LABELS` (`E:src/decoy_engine/contracts/stability.py:180`) | token-vault keys come from `hkdf_sha256` with registered labels; the evidence key identifier and the token-vault key check are `key_check_value` calls with registered labels. No second key check exists |
| Row MAC | HMAC-SHA256, FIPS 198-1 and RFC 2104; test vectors RFC 4231 | token-vault row and header tags |
| Lookup on an encrypted field | blind index (CipherSweet) and beacons (AWS Database Encryption SDK): an HMAC of the plaintext under its own key is the lookup key | the encrypted token vault finds a row by `HMAC(index key, namespace, plaintext)` |
| Authenticated encryption with random nonces | libsodium XChaCha20-Poly1305 through PyNaCl (already the engine's `decoy-vault/v3`); AES-GCM limit of 2^32 random nonces per key (NIST SP 800-38D, section 8.3) | row sealing (Q11) |
| Signed evidence | detached JWS, RFC 7515; JCS, RFC 8785; ES256, FIPS 186-5 and RFC 7518; thumbprint, RFC 7638; the in-toto and TUF pinned-policy pattern; Sigstore signer seam. All are in the engine (`E:docs/security/signed-evidence.md`) | the producer calls `sign_evidence`; it adds no format |
| Parameters | Terraform variables and dbt vars: a declared name, command line over file over default; CloudFormation `Ref`: a typed whole-value reference | `params` block, `{param: name}`, three layers |
| Structure check without data | Parquet footer schema (`pyarrow.parquet.read_schema`, `read_metadata`); dbt model contracts (names and types before the build) | DRIFT-LIGHT reads the footer or the header line only |
| Rotation and domain identity | the F09 plan section 3 (searched 2026-11-15) | reused, not searched again |

Custom code that remains: the per-store adapters (thin maps from an SDK call to the
`secret-provider/v1` contract), the token-vault row encoding, the parameter resolver, and the
statement builder for a run. No cipher, MAC, KDF or signature is written by Decoy.

## 3. Acceptance tests (red first): shared rules

Each row lists its cells. These rules hold for every cell.

- A cell is written before the code and fails on the base head. The builder records the red run.
- A sameness claim names a boundary test. The test records its expected bytes on the base head first (a characterization snapshot), then runs on the slice head.
- A leak cell seeds a unique marker in every value-bearing input and checks every surface in section 16. Each check has a non-empty proof (the marker is found in the source file itself).
- No test commits private key material. Signing keys and mask secrets are made at run time in `tmp_path`. Stored fixtures hold synthetic values only. No new key file enters either repo.
- A refusal cell checks four things: the code, the exit code, that no output, vault or evidence file exists, and that the source was not opened when the row says "before any source is read".

## 4. Shared design notes and choke points

**EV-0, evidence sections (CLI, R1, first slice).** Six rows add a field to the evidence manifest.
`C:src/decoy/cli/evidence.py` has 771 lines, and the cap is 800. EV-0 moves the file into a package
`src/decoy/cli/evidence/` as a pure move, then adds one registry: a section is one module that
contributes its own `_Rule` and its builder. `_FIELDS` is built from the registry, so no second
table exists. A later row adds a module, not an edit to a shared file. The registry refuses a
section key that is in `_MANIFEST_HASH_STRIP_FIELDS` or that another section holds; `key_id` is
checked against `signature_key_id` there. Principle: open-closed, for the concrete pain of six
writers on one file. Sameness proof: the manifest bytes for the existing evidence test corpus are
equal before and after, the public import `decoy.cli.evidence` keeps every name (import snapshot
test), and `manifest_hash` verifies on old manifests. Guard: a sentry fails when a top-level
manifest key has no registered section. Mutation: delete one registration; the sentry turns red.

**One admission.** `C:src/decoy/_mask_secret.py:201-209` (`_admitted`) is the one place a command
admits a secret. The store registry (row 83), the bound parameter (CLIENT-KEYS) and the key
identifier all enter there. No second read of a secret exists anywhere (AT-79-1 counts provider
calls).

**One binder.** The two loaders (`load_pipeline`, `C:src/decoy/_config_file.py:293`, and
`load_config_mapping`) have about 17 callers. They parse parameter declarations and leave each
reference unbound. `bind_params()` is the one place that binds. A sentry walks every loader caller
(syntax tree, imports resolved): each one binds, or is on the unbound-reader allowlist (section 7).

**One key check.** Every key identifier is a `key_check_value` call with a label registered in
`DERIVATION_LABELS`. `PreparedSecret.key_check_value(label, context)` is a thin public wrapper
over it with `prepared.mask_key`. `test_one_key_check.py` keeps it the only one.

**Additive fields only.** Run result `decoy-run-result/v1` and manifest `cli-local-1` gain optional
fields. A field is left out when unset, so an old document keeps its bytes.

**Where each new fact is recorded (one place).** Store reference grammar: one scheme table in
`E:src/decoy_engine/secret_providers/_types.py`. Parameter positions: one allowlist in the CLI
resolver. Token-vault row encoding: one engine module. Crypto inventory: one registry file that the
page is built from.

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
| 83-C1 | CLI | per-command registry in `_admitted`; one registrar package that is the source of the scheme set; `hashicorp-vault` extra; `INVALID`, `FLAG_HELP` and `UNKNOWN_PROVIDER` texts; the pinned refusal test moves; `decoy explain keys`; docs | R2 | 180 + 300 |
| 83-E2 | engine | `aws_sm.py` adapter on boto3 `get_secret_value`; docs mark it "ready to test, not live-verified". Done-state: the merge adds an AWS item to the OPEN-LIVE-CHECKS list in the vault `OWNER-OPEN-DECISIONS.md` | R2 | 250 + 400 |
| 83-E3 | engine | `gcp_sm.py` and `azure_kv.py` adapters; two optional extras, exact pins, dependency review (license, provenance, `pip-audit`); Done-state: the Google live run is recorded in `docs/records/`, and the merge adds an Azure item to the OPEN-LIVE-CHECKS list in the vault `OWNER-OPEN-DECISIONS.md` (docs mark Azure "ready to test, not live-verified"); two PRs under this id (Google, then Azure), one lock change, one engine release | R2 | 450 + 650 |
| 83-C2 | CLI | register the three stores; extras; docs guide "Mask secret from a secret store"; QA rows | R2 | 120 + 250 |

**Acceptance tests.**

| Cell | Asserts |
|---|---|
| AT-83-1 | the Vault lane runs the five live tests against a real server over TLS with a namespace; the job fails if any test is skipped |
| AT-83-2 | sameness of output: `decoy run` with a `vault://` reference gives output bytes equal to the same run with `file:` holding the same bytes and `key_version=v<N>` |
| AT-83-3 | each refusal (extra missing, unreachable, denied, version missing, leased, bad material, time limit): fixed text, exit code, no output, vault or evidence file; seeded markers in mount, path, field, token and secret bytes reach no surface. Run twice: with a literal reference, and with the reference bound through a parameter |
| AT-83-4 | `latest`, an alias, `0` and a missing version are `bad_secret_ref` for all four schemes |
| AT-83-5 | a response with another version is `secret_version_unavailable`; a Google payload with a wrong CRC is `secret_material_invalid` |
| AT-83-6 | a run with an `env:` reference imports no store SDK module and opens no socket (subprocess check) |
| AT-83-7 | guard: the CLI scheme set equals the registrar's keys, and each key is a scheme in the engine grammar table and has a docs row. Mutation: add a scheme to the engine table with no registrar; the guard turns red |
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

**Depends on.** Nothing. CLIENT-KEYS uses it for cloud stores. Live checks: Q4 (decided).

## 6. Row 79b: rotation and remap (F09)

**User goal.** "When I change a key, tell me first which joins and outputs break. Record which key
made each output."

**Today.** The 1.0 part shipped: `decoy-vault/v3` and its tamper refusal
(`E:src/decoy_engine/vault/_format.py`). `key_check_value` exists
(`E:src/decoy_engine/internal/crypto.py:61`). The slices after E1 are not built: no
`plan/domains/` package, no `domains` field in the run result. The plan is gated
(`E:plan/f09-domain-version`, `docs/plans/2026-11-15-f09-domain-version-rotation.md`, sections 4.3
to 4.6, 8 and 13). It was written at engine `dcc4bcb3`; one re-anchor pass comes before 79b-E2.
That pass rewrites F09 section 4.1 and cell VH-12 to the one key check: the public accessor is
`PreparedSecret.key_check_value(label, context)`, a wrapper over `internal/crypto.py:61` with
`prepared.mask_key`, and each label is registered in `DERIVATION_LABELS`.

**Behavior.** As the F09 plan pins it. In short: a `DomainVersion` per keyed column whose id
changes when any bound field or the key changes; `preview_rotation` in three modes that reads no
source, output or vault; a value-free remap manifest; `apply_remap` for string `fpe` columns and
vaulted columns on the full-frame route; `ExecutionResult.domains` stamped once at the final
`run_pipeline` return. This plan adds the two CLI commands that F09 Q5 left to a later row:

- `decoy domains preview PIPELINE --mode preserve|new_version|remap --target-mask-secret REF [--dataset TABLE]...` prints the affected fields, joins and counts, and `--json`.
- `decoy remap PIPELINE --manifest FILE --target-mask-secret REF` applies a manifest. Refused cases write nothing.

**Slices.**

| Slice | Repo | Content | Risk | Size |
|---|---|---|---|---|
| 79b-E2 | engine | F09 E2: `plan/domains/`, traits, `DomainVersion`, builder, drift compare, sentries | R2 | 660 + 480; two PRs under this id (types and traits, then builder and walker) |
| 79b-E5 | engine | F09 E5: additive `ExecutionResult.domains` and run-result `domains` | R2 | 70 + 120 |
| 79b-E3 | engine | F09 E3: `preview_rotation` and `RemapManifest` | R2 | 460 + 400 |
| 79b-E4 | engine | F09 E4: `apply_remap`, `unmask.reversal_method` | R2 | 380 + 620 |
| 79b-C1 | CLI | copy `domains` into the run result and a `domains` evidence section | R2 | 150 + 250 |
| 79b-C2 | CLI | `decoy domains preview` in a new `cli/domains/` package | R2 | 250 + 350 |
| 79b-C3 | CLI | `decoy remap` | R2 | 300 + 450 |

**Acceptance tests.** The F09 cells DV-, RM- and E5 (plan section 8) are the engine set. CLI cells:

| Cell | Asserts |
|---|---|
| AT-79-1 | a keyed run copies the engine `domains`; the secret provider is called once (call counter); an unkeyed run has no `domains` |
| AT-79-2 | sameness of masked bytes: the engine golden gate (`scripts/test_flight.py`) and the keyed determinism goldens pass unchanged on E2, E3, E4 and E5 |
| AT-79-3 | preview reads no source: a file-access spy denies the source role and the preview still succeeds; seeded markers reach no surface |
| AT-79-4 | `rotation_key_not_preserved`, `rotation_target_unchanged`, `rotation_dataset_unknown` each refuse with fixed text |
| AT-79-5 | remap of a string `fpe` column equals a fresh mask of the source under the new key, byte for byte; every other column is byte-equal to its input; a refused remap writes no file |
| AT-79-6 | a run result and a manifest without `domains` still load and verify (compatibility corpus) |

**Failure modes.** The F09 plan section 5 list holds. CLI additions: target secret missing
(`missing_mask_secret`, nothing read); manifest `config_hash` differs from the pipeline
(`remap_manifest_mismatch`); output path exists (refused, file unchanged).

**Depends on.** Row 79 (in 1.0). CLIENT-KEYS needs 79b-E2 and 79b-E5. Q2 and Q3.

## 7. PIPE-PARAMS with RUN-PARAMS

**User goal.** "One reviewed pipeline runs each night on a dated file, and once per client. I pass
the paths and the key reference when I start the job."

**Today.** PLANNED, nothing built. The loader refuses `${...}` with `config.variable_token`
(`C:src/decoy/_config_file.py:264-314`). `.decoy` has `let` (`C:src/decoy/lang/_parse.py:493`).
The design and the user text are in `C:docs/roadmap/pipeline-parameterization.md`; its syntax is
marked illustrative, so this plan fixes it.

**Behavior.**

- Declare. YAML: a top-level `params` map, `params: {orders_path: {}, qa_path: {default: "qa.csv"}}`. `.decoy`: `param orders_path` and `param qa_path = "qa.csv"`.
- Use. YAML: the mapping `{param: orders_path}` as the whole value of a field (Q6). `.decoy`: `$orders_path`. A parameter replaces one whole value. It is never joined into a longer string and never parsed again, so a value cannot add config.
- Allowed positions (one allowlist): source locations, target locations and `global_settings.mask_secret_ref`. Any other position is `param.position_unsupported`.
- Supply. Repeatable `--param NAME=VALUE` and one `--param-file PATH`. Command line, then file, then default. The file format, the relative path rules and the errors table are those of the parameterization doc. The two options are defined once and attached to every command that binds.
- Codes: `param.undeclared`, `param.missing`, `param.unused`, `param.duplicate`, `param.invalid_value`, `param.position_unsupported`, `param.file_unreadable`, `param.file_malformed`; warning `param.file_undeclared`. Each stops before a source is read.
- Load does not bind. The loaders return declarations and unbound references. `bind_params(pipeline, inputs)` returns the concrete config. A config with an unbound reference never reaches the engine.
- Commands that bind (they admit a secret or read sources): `run`, `validate`, `plan`, `scan`, `ci check` (`cli/gate/_layers.py:174`), `tokenize` (`tokenize.py:196`), `detokenize` (`tokenize.py:548`), `unmask` (`unmask.py:145`), `report vault` (`reports/_vault.py:108`), `subset` (`subset.py:157`), preflight (`preflight/__init__.py:194`), `explain compile` (`compile_explain.py:178`), `report fidelity` (`report/_fidelity.py:253`), `report integrity` (`io/_integrity_report.py:292`) and `decoy.mask(params=...)` (`api.py:146`). So `unmask` and `detokenize` of a per-client pipeline take the same `--param` as the run.
- Unbound readers (the allowlist): `decoy convert` and `decoy fmt` (`cli/lang/_convert.py:77`, `:165`), the scaffolds (`cli/lang/_scaffold.py:83`, `cli/gen/_scaffold.py:147`) and the name lookup in `cli/io/_placement.py:632`. They keep `param`, `$name` and `{param:}` as written.
- `.decoy` resolves `$name` through the name table that resolves `let` today; the table gains a second kind.
- `decoy run --all` passes one set of values to every pipeline. A name that one pipeline does not declare is a warning there (the values-file rule); a name that no pipeline declares is an error.
- Records. The run result and the manifest gain `params`: name and source (`cli`, `file` or `default`) for each one. A location parameter also records its value after the one redaction choke point (`C:src/decoy/safe_url.py`). A `mask_secret_ref` parameter records name, source and scheme only; its mount, path or variable name is recorded nowhere. `params_fingerprint` is the SHA-256 of the canonical redacted bindings. `pipeline_fingerprint` stays the hash of the file. Parameter values never go to logs. PP-C3 updates the parameterization doc to this rule.
- The guide says: a `--param` value is visible in the process list, so a location that holds a credential goes in an owner-only values file.
- `${...}` stays refused.

**Slices.**

| Slice | Repo | Content | Risk | Size |
|---|---|---|---|---|
| PP-E1 | engine | additive run-result fields `params`, `params_fingerprint` and `key_id` (`RunResult` forbids unknown keys, `E:src/decoy_engine/run_result/_model.py:242`); the `param.*` reasons in the registry | R2 | 80 + 150 |
| PP-C1 | CLI | unbound parse in the loaders; `bind_params` in a new `src/decoy/params/` package; YAML `params` and `{param:}`; the shared option pair on `run`, `validate`, `plan`, `scan`; position allowlist; codes; the caller sentry with the not-yet-bound callers on a ratchet list | R2 | 450 + 600 |
| PP-C1b | CLI | bind in the other eleven callers and `decoy.mask(params=)`; `run --all`; the ratchet list shrinks to the five unbound readers | R2 | 200 + 450 |
| PP-C2 | CLI | `.decoy` `param` and `$name`: grammar, lowering, `decoy fmt`, `decoy convert` round trip that keeps references unbound; reuse of the `let` name table | R2 | 250 + 350 |
| PP-C3 | CLI | `--param-file`; relative paths; `params` evidence section and fingerprint; CLI reference, `.decoy` language page, guide page text for decoy-web; QA rows | R2 | 250 + 400 |

**Acceptance tests.**

| Cell | Asserts |
|---|---|
| AT-PP-1 | sameness: every pipeline in `examples/`, the packaged templates and the test corpus loads to an equal config and an equal `pipeline_config_hash` on the base head and on the slice head (snapshot recorded first) |
| AT-PP-2 | `${...}` is still `config.variable_token` (the existing test, unchanged) |
| AT-PP-3 | the worked example of the doc: three parameters, three sources, exact values |
| AT-PP-4 | each row of the errors table: its code, exit 1, no source opened (spy), nothing written |
| AT-PP-5 | the three relative-path rows |
| AT-PP-6 | guard: a `{param:}` at a strategy field refuses. Mutation: remove one position check; the sentry turns red |
| AT-PP-7 | parity: one pipeline as YAML and as `.decoy`, same inputs, equal bound config |
| AT-PP-8 | evidence: a credential in a location value and a seeded marker reach no surface; a secret reference bound through a parameter records name, source and scheme only, and markers in its mount and path reach no surface; the fingerprint is over redacted bindings (a DSN password does not change it and is not in it); an edit to the values file after the run does not change `decoy report verify` |
| AT-PP-9 | hostile values: `{param: x}`, `$y`, `${z}`, a newline, a YAML document marker. Each stays a literal string |
| AT-PP-10 | every binding command takes `--param` and `--param-file` (command-tree walk); without a value a required parameter is `param.missing` |
| AT-PP-11 | `tokenize`, `detokenize`, `unmask` and `report vault` on a pipeline whose secret reference is a parameter: the same `--param` gives the same key as the run, and round trips recover the source |
| AT-PP-12 | `decoy fmt` and `decoy convert` keep every declaration and reference unbound, YAML to `.decoy` and back |
| AT-PP-13 | guard: every loader caller binds or is on the allowlist. Mutation: add a loader call that compiles without `bind_params`; the sentry turns red. A seeded bypass raises the count |

**Failure modes.** The errors table of the doc, plus: values file missing or not UTF-8
(`param.file_unreadable`); a line with no `=` (`param.file_malformed`); the same parameter used in
two positions with different rules (`param.invalid_value`, names the parameter and both fields).

**Depends on.** Nothing. CLIENT-KEYS needs PP-C1 and PP-C1b. decoy-web is paused, so PP-C3 writes the guide
text in `docs/guides/parameters/` and the web page follows when that repo restarts.

## 8. CLIENT-KEYS

**User goal.** "I mask the same schema for many clients. The same person must not get the same
masked value in two clients' data."

**Today.** NOT STARTED, no plan. One `mask_secret_ref` per pipeline; the flag and the YAML both set
is an error (`C:src/decoy/_mask_secret.py:98-125`). The manifest has `key_label` and no key
identifier (`C:src/decoy/cli/evidence.py:105-123`).

**Behavior.**

1. `mask_secret_ref` takes a parameter (from PP-C1). Each client's run passes its own reference.
2. Fail closed. A parameter used at `mask_secret_ref` must have no default; a default there is `param.secret_ref_default` at validate (Q7). A missing secret for the resolved reference stops the run before any source is read. No other key is tried.
3. Evidence. The run result and the manifest gain `key_id`: `kid1_` plus `PreparedSecret.key_check_value("decoy-evidence-key-id/v1", context=key_version)`, 16 hex, with `key_version` beside it. The label is registered in `DERIVATION_LABELS`. The mask root already binds the version (`E:src/decoy_engine/keyprovider.py:168`); the context makes it explicit. Two runs have an equal `key_id` only when the key bytes and the version are equal (Q9).
4. A shared key for listed columns is not in 1.2 (Q8).

**Slices.**

| Slice | Repo | Content | Risk | Size |
|---|---|---|---|---|
| CK-C1 | CLI | the no-default rule; the read-order proof; `key_id` evidence section; two-client end-to-end test; guide `docs/guides/client-keys/` | R2 | 150 + 350 |

**Acceptance tests.**

| Cell | Asserts |
|---|---|
| AT-CK-1 | two clients, one pipeline, one source value: the outputs differ. Inside one client two runs give equal output and a parent-child join holds |
| AT-CK-2 | a missing secret for client B: refusal, zero source opens (spy), no output, vault or evidence |
| AT-CK-3 | a default on a secret-reference parameter is `param.secret_ref_default` |
| AT-CK-4 | `key_id` is equal for two runs with one key, differs across clients and is absent for an unkeyed run; old manifests verify |
| AT-CK-5 | `--mask-secret` with a YAML reference bound by a parameter is still the `BOTH_SET` error |
| AT-CK-6 | sameness: a config with one literal reference gives equal output bytes and an equal manifest, apart from the new `key_id` field (golden from the base head) |

**Failure modes.** Parameter not passed (`param.missing`); reference malformed (`INVALID`, the
existing text); store denies the read (row 83 reasons); two clients given the same reference by
mistake (not detectable by one run; the guide tells the operator to compare `key_id` across runs).

**Depends on.** PP-C1, PP-C1b, PP-E1 (the `key_id` field), 79b-E2 (the public key check on `PreparedSecret`), 79b-C1, EV-0. Row 83 for
cloud stores.

## 9. TOKEN-VAULT-MAC

**User goal.** "If someone edits the token vault, Decoy must refuse it. If someone copies it, they
must not read the originals."

**Today.** NOT STARTED, no plan. The vault is a SQLite file, cleartext, mode 0600, with no tamper
check (`C:src/decoy/cli/_token_vault.py:28-35`). Its format tag is `meta.schema_version = 1`
(`_token_vault.py:87`); a reader refuses another version (`_token_vault.py:274-285`).
`decoy detokenize` reads it without the mask secret. Owner 2026-11-24: keyed MAC, encryption
optional.

**Behavior.**

- New tag `schema_version = 2` beside the version 1 reader. A version 1 vault is read and appended as version 1. A run never upgrades a vault in place.
- Keys. Three keys from the admitted mask secret through `hkdf_sha256` (`E:determinism/_hkdf.py:77`), salt = the vault's `derivation_scope`, labels `decoy/token-vault/mac/v2`, `.../index/v2`, `.../seal/v2`. The key check uses `key_check_value` with the label `decoy-token-vault-key-check/v2`. All four labels are registered in `DERIVATION_LABELS`. The engine owns the derivation and the row encoding; the CLI stores bytes.
- Row tag. HMAC-SHA256 over a length-prefixed encoding of the tag, namespace, plaintext field and token. Each read checks the tag in constant time.
- Header tag. HMAC over schema version, scope, mode, `key_version`, key check value and row count. The row count changes in the same SQLite transaction as the rows. Open checks the header tag and that the stored count equals `COUNT(*)`.
- Pinned guarantee: a row that is returned was written by a holder of the key for that namespace and token, and the row count is one a key holder wrote. Not covered: replacing the whole file with an older copy.
- Encryption (opt-in when the vault is made, `--vault-encrypt`; the mode is in the header tag and cannot change in place). The plaintext column becomes a blind index (HMAC under the index key) and a sealed value (AEAD with namespace and token as associated data). Tokens and namespaces stay clear: they are in the output files already.
- Only `tokenize.py` opens the token vault (`tokenize`, `C:src/decoy/cli/tokenize.py:356`, and `detokenize`, `:689`). A version 2 vault needs the mask secret on both. No secret: `token_vault_requires_secret`. Wrong key, or an append after a rotation: `vault_key_mismatch`, before any row is read. Version 1 reused its stored tokens under any key; version 2 needs a migrate first.
- `decoy vault migrate SRC DST --mask-secret REF [--new-mask-secret REF] [--encrypt]` writes a new version 2 file and leaves the source unchanged. It serves the version 1 upgrade and the re-seal after a key rotation. `DST` exists: refused.

**Slices.**

| Slice | Repo | Content | Risk | Size |
|---|---|---|---|---|
| TV-E1 | engine | row tag, header tag, blind index and encoding in `vault/_token_rows.py`; seal and open in `vault/_format.py`, the only module that may import `nacl` (`E:tests/sentry/test_vault_crypto_choke_point.py`); four registered labels; new frames in `E:tests/sentry/test_secret_material_census.py`; known-answer vectors | R2 | 220 + 350 |
| TV-C1 | CLI | first commit: pure move of `_token_vault.py` and the `detokenize` body into `cli/token_vault/`. Then the version 2 MAC format beside version 1, the secret rule for readers, the new refusals, docs | R2 | 300 + 500 |
| TV-C2 | CLI | opt-in encryption and `decoy vault migrate` | R2 | 300 + 500 |

**Acceptance tests.**

| Cell | Asserts |
|---|---|
| AT-TV-1 | sameness for version 1: a version 1 vault made by the base-head writer opens, reverses and appends with equal results and stays version 1; a read-only command leaves the file hash unchanged |
| AT-TV-2 | sameness of tokens: one input and one secret give equal tokens and an equal output file with a version 1 and a version 2 vault |
| AT-TV-3 | tamper matrix on version 2: edit a token, edit a plaintext, swap two tokens, move a row to another namespace, insert a row, delete a row, edit each header field, truncate the file. Each is `vault_tampered`, returns no row, prints no value |
| AT-TV-4 | wrong key is `vault_key_mismatch`; no secret is `token_vault_requires_secret` |
| AT-TV-5 | encrypted mode: seeded plaintext markers are absent from the raw bytes of the `.db`, `-wal` and `-journal` files; lookup and reverse work; a changed mode is refused |
| AT-TV-6 | exit-path matrix: a run killed between the row insert and the commit leaves a vault that opens with the old count |
| AT-TV-7 | migrate: version 1 to version 2 keeps every mapping; the source hash is unchanged; an existing `DST` is refused; re-seal from an old key to a new key |
| AT-TV-8 | vectors: RFC 5869 and RFC 4231 vectors for the primitives; frozen vectors for the row encoding |
| AT-TV-9 | speed: tokenize rows per second on the existing bench fixture, base head against slice head, same machine. More than 15 percent slower with MAC only stops the slice for owner direction |
| AT-TV-10 | rotation boundary: a version 1 vault still appends under a rotated key with its stored tokens; a version 2 vault refuses with `vault_key_mismatch` and the migrate remedy; after `decoy vault migrate` the append works |

**Failure modes.** Header tag wrong or count wrong (`vault_tampered`); key rotated without a
migrate (`vault_key_mismatch` with the migrate remedy); a version 2 vault opened by a 1.1 CLI
(`vault_schema_mismatch`, the existing refusal); disk full during migrate (no `DST`, source
unchanged); two writers (`vault_busy`, the existing lock).

**Depends on.** Nothing for MAC. The re-seal case reads 79b's rotation terms. Q10, Q11.

## 10. Crypto inventory

**User goal.** "Show my reviewer every algorithm you use and its standard, on one page."

**Today.** Facts are spread over `E:docs/security/` (`key-derivation.md`, `token-vault.md`,
`de-01-ff1-adoption.md`, `signed-evidence.md`). No single page exists.

**Behavior.** One page, `E:docs/security/crypto-inventory.md`, built from one registry file. The
CLI docs and `SECURITY.md` link to it. Columns: primitive, library and pin, where Decoy uses it,
standard, approved-algorithm status. The first paragraph says: this is an inventory; Decoy is not a
FIPS 140 validated module; XChaCha20-Poly1305 is not a FIPS-approved algorithm. Candidate rows, to
confirm by census in the slice: HKDF-SHA256 (RFC 5869), HMAC-SHA256 (FIPS 198-1), SHA-256
(FIPS 180-4), FF1 (NIST SP 800-38G), XChaCha20-Poly1305 secretstream (libsodium), ECDSA P-256
(FIPS 186-5), JWS and JCS (RFC 7515, RFC 8785), Ed25519 for the download bundle (RFC 8032,
FIPS 186-5), Fernet in the old vault reader, AES-GCM key material checks, and TLS through the SDKs.

**Slices.**

| Slice | Repo | Content | Risk | Size |
|---|---|---|---|---|
| CI-E1 | engine | registry file, the page, a census sentry over crypto imports in `src/` only; the label rows are generated from `DERIVATION_LABELS` | R1 | 40 + 150, page |
| CI-C1 | CLI | CLI rows (bundle verify, manifest hash, token vault), the links, the same sentry for `src/decoy` | R1 | 20 + 100 |

**Acceptance tests.** AT-CI-1: guard, a module that imports `hashlib`, `hmac`, `cryptography`,
`nacl` or `joserfc` and has no registry row fails. Mutation: delete one row; the guard turns red.
AT-CI-2: every row's standard cell is a document id from a closed list. AT-CI-3: the page is equal
to the output of the generator (no hand edit).

**Failure modes.** A new primitive lands with no row (AT-CI-1 fails the build). A row claims a
validation the library build does not have (the status column allows three values only: approved
algorithm, not approved, legacy read-only).

**Depends on.** It runs last, after TV-E1 and 72-P-E1, so it lists their uses.

## 11. Row 72: signed evidence (F33)

**User goal.** "An auditor who does not trust the machine that ran the job must be able to check
what the job did, offline."

**Today.** The engine verifier, the statement, the envelope and `sign_evidence` shipped in engine
0.28.0 (`E:src/decoy_engine/signed_evidence/`). `E:docs/security/signed-evidence.md` says: "no
engine route writes a signed bundle yet" and "there is no signing CLI". The CLI has no
`verify-signed` command. The CLI manifest uses an unkeyed hash
(`C:src/decoy/cli/evidence.py:152-165`). The certified set already pins `joserfc` and `rfc8785`
(`C:requirements-certified.txt:75`, `:105`), so the repin slice of the row appears done; the first
slice confirms it. The verifier plan is gated (`E:plan/f33-v1`, section 12, slice C1, cells AT-C1
to AT-C11).

**Behavior, verifier.** As F33 section 1.2 pins it: `decoy report verify-signed DIR --trust-policy
FILE --trust-policy-sha256 HEX --expect FILE --expect-sha256 HEX`; exit 0, 4 or 1; one fixed
message per result class; no network.

**Behavior, producer (new).**

- Config: an `evidence.sign` block with `key_ref` (a `file:` path to a P-256 private key in PEM), `signer`, `key_version` and `tenant`; and `decoy run --evidence-bundle DIR`.
- The key file must be owner-only. The CLI checks the open descriptor with the one owner-only file helper: 72-P-C1 moves `_open_checked` (`C:src/decoy/_mask_secret.py:146-168`) into `C:src/decoy/_private_file.py`, and the mask secret and the signing key both call it. The key enters the engine's `LocalEs256Signer`. Other key stores come later through the `ResolvedSigner` seam (Q13).
- Order: stage the outputs, hash the staged files, build the statement, sign, then publish. One owner publishes: the engine bundle writer, through its file-access transaction, puts the outputs under `DIR/artifacts/` with `evidence.json` and `evidence.sig.json`. The CLI calls it and writes nothing in `DIR` itself. A signing failure publishes nothing. No unsigned fallback exists.
- The statement comes from the run result: job, attempt (run id), tenant, signer, engine version, source fingerprints, pipeline and parameter fingerprints, row counts, one artifact entry per output, the catalog reference and the check outcomes.
- Checks. The engine refuses a catalog with no required check. A run can state a check only when it computed the outcome with its coverage. So signing needs a configured post-scan; with none, the run refuses `signing_requires_check` (Q12). The shipped catalog `cli-run/v1` is fixed in 72-P-E1 from the engine's closed check vocabulary. Its first task is to read whether the post-scan result carries completion and coverage per detector (the engine doc says it does not yet); the catalog asks for no more than the run records.
- The run also writes an expectations document next to the bundle and prints its SHA-256 in the run summary and `--json`. The operator carries that digest to the auditor by another channel. `decoy report trust-policy --public-key FILE ...` writes a trust policy and prints its SHA-256.
- Routes: the resident and chunked routes with local file targets. A cloud target or another route refuses `signing_route_unsupported` with a registered reason.
- The docs and release notes call evidence "signed" only after AT-72-P1 passes on the release head.

**Slices.**

| Slice | Repo | Content | Risk | Size |
|---|---|---|---|---|
| 72-C1a | CLI | `cli/evidence_verify/` package, lazy engine import, the input loop, `exit_code_for` row, registration | R2 | 300 + 350 |
| 72-C1b | CLI | bundle helper for tests (keys made at run time), JSON shapes, one epilog sentence (AT-C9), CLI reference, CHANGELOG | R2 | 150 + 300 |
| 72-P-E1 | engine | `build_run_statement`, the `cli-run/v1` catalog, a PEM signer loader, the bundle writer that owns the publish | R2 | 350 + 500 |
| 72-P-C1 | CLI | `evidence.sign` block, `--evidence-bundle`, the one owner-only file helper, the call to the engine writer, refusals, expectations document | R2 | 300 + 500 |
| 72-P-C2 | CLI | `decoy report trust-policy`; auditor guide; QA rows; the docs wording gate | R2 | 150 + 250 |

**Acceptance tests.** Verifier: AT-C1 to AT-C11 and the CLI cells of AT-E14 and AT-E15 from the
F33 plan. Producer:

| Cell | Asserts |
|---|---|
| AT-72-P1 | round trip: `decoy run --evidence-bundle`, then `decoy report verify-signed` with out-of-band digests only, exit 0 |
| AT-72-P2 | a flipped output byte, an edited statement and a swapped signature each give exit 4 |
| AT-72-P3 | signing failures (key missing, not owner-only, wrong curve, bad PEM, signer mismatch): nothing published, fixed text; the PEM body of the run-time key reaches no surface and no traceback local |
| AT-72-P4 | sameness: a run with no `evidence.sign` block gives outputs and a `cli-local-1` manifest equal to the base head (run id and timestamps normalized) |
| AT-72-P5 | route matrix: each route either signs or refuses with the registered reason; no silent unsigned run |
| AT-72-P6 | exit-path matrix: gate refusal, crash, cancel, signing error, publish error. No partial bundle remains |
| AT-72-P7 | field walk over the statement with seeded data markers: no data value in any field |
| AT-72-P8 | independent check: the signature verifies with OpenSSL over the JWS signing input (P1363 changed to DER), without Decoy code |

**Failure modes.** No post-scan (`signing_requires_check`); a required check is inconclusive (the
bundle is written and verification gives exit 4, by design); `DIR` exists and is not empty
(refused); clock far wrong (`created_at` is signer-asserted text; the verifier uses its own time).

**Depends on.** EV-0. 72-P-C1 uses 72-C1a for the round trip. Q12, Q13.

## 12. Row 30: SCAN-LIB (the remainder)

**User goal.** "The evidence must show which scan baseline this run was built from."

**Today.** `scan-set/v1` and the `scan_baseline` block exist. `bind_baseline` hashes the file,
compares the digest and only then parses it (`E:src/decoy_engine/profiling/bound_baseline.py`).
The CLI run does not bind the baseline and records nothing about it. Row 36 (1.1) puts snapshots in
the library.

**Behavior.** When `scan_baseline` is set, run start calls `bind_baseline`. The run result and the
manifest gain `scan_baseline`: the schema tag, SHA-256 of the bytes read, and `bound`
(true when the config pins `sha256`). A pinned digest that does not match stops the run
(`baseline_digest_mismatch`). With no pin and no `on_drift`, an unreadable baseline is a recorded
warning. The recorded path is in the run result's existing `links.baseline` (`C:src/decoy/cli/run/_result.py:298`) and in no second field.

**Slices.**

| Slice | Repo | Content | Risk | Size |
|---|---|---|---|---|
| 30-E1 | engine | additive run-result fields `scan_baseline`, `drift` and `structure` (one PR, used by rows 30, 32 and DRIFT-LIGHT) | R2 | 80 + 150 |
| 30-C1 | CLI | bind at run start; `scan_baseline` evidence section; the library-path case | R2 | 150 + 300 |

**Acceptance tests.** AT-30-1: sameness, a pipeline with no `scan_baseline` gives equal outputs and
an equal manifest (base-head golden), and the baseline file is not opened (spy). AT-30-2: the
recorded digest equals `sha256sum` of the file; `bound` follows the pin. AT-30-3: a pinned digest
with a changed file stops the run before any source is read; nothing is written. AT-30-4: a
baseline inside the `.decoy/` library resolves and records its library path. AT-30-5: the baseline
path and bytes reach no log line; `links.baseline` follows the `path_base` rules. AT-30-6: boundary for the new bind, a `scan_baseline` with no pin and no `on_drift` gives equal outputs, and only the new section and (for an unreadable file) one warning differ from the base head.

**Failure modes.** Baseline missing with a pin (`baseline_unreadable`, stop); a duplicate key or a
non-finite number in the file (`baseline_unreadable`); baseline of another schema (config error).

**Depends on.** Row 36 for AT-30-4. EV-0.

## 13. Row 32: DRIFT

**User goal.** "Stop the run when the source no longer looks like the data I reviewed."

**Today.** The engine has the verdict: `evaluate_drift` takes a bound baseline and a fresh scan and
returns names and drift kinds only (`bound_baseline.py`). `on_drift: fail` needs `sha256`. The CLI
does not call it: a run with `on_drift` set adds the warning `DRIFT_NOT_CHECKED`
(`C:src/decoy/cli/run/_pre_scan.py:40-42`, `:169-174`). No CLI module references `evaluate_drift`.

**Behavior.** With `on_drift` set, run start scans the sources once (the pre-scan result is reused
when `pre_scan` is configured), calls `evaluate_drift`, and records the verdict. `warn`: the run
continues and lists each finding by table, column and kind. A column name is printed only when it is in the declared set or in the baseline; any other column is named by position (B4, as DRIFT-LIGHT). `fail`: the run stops before execution
with the same exit as a pre-scan block. The check runs before any target write on every route. The
`DRIFT_NOT_CHECKED` warning goes away.

**Slices.**

| Slice | Repo | Content | Risk | Size |
|---|---|---|---|---|
| 32-C1 | CLI | the run-start check, scan reuse, the stop | R2 | 200 + 400 |
| 32-C2 | CLI | `drift` evidence section, `--json`, run card, `decoy explain drift`, docs, QA rows | R1 | 120 + 250 |

**Acceptance tests.** AT-32-1: sameness, no `on_drift` means no extra scan (call counter) and equal
outputs and manifest. AT-32-2: `warn` completes and lists findings; `fail` stops with zero outputs.
AT-32-3: each engine drift kind, and `no_common_table`, gives its finding. AT-32-4: `fail` with no
`sha256` is the existing config error. AT-32-5: seeded data markers, and a headerless file with markers in row 1, reach no finding and no
surface. AT-32-6: route matrix (resident, chunked, auto-chunk, out-of-core, sink): the check ends
before the first target write (spy). AT-32-7: `DRIFT_NOT_CHECKED` is no longer emitted. AT-32-8:
with `pre_scan` configured the source is scanned once.

**Failure modes.** Scan cannot read a source (the existing source error, stop); a detector model is
missing (the existing model refusal); the baseline was made with other detectors (the engine
verdict reports it; the run does not guess).

**Depends on.** 30-E1, 30-C1.

## 14. DRIFT-LIGHT

**User goal.** "Before every client's run, check in a second that the tables and columns are the
ones I reviewed. Do not read the data for that."

**Today.** NOT STARTED, no plan. An undeclared source column already fails a run
(`source_file.undeclared_column`). No check compares a source with a baseline without a scan.

**Behavior.**

- New optional key `scan_baseline.structure: warn | fail`.
- It reads the Parquet footer or the header line of a delimited file through the engine's `source_columns()` (`E:src/decoy_engine/profile/_declared_columns.py:124`), with a size limit on both. It reads no data row. Other formats: `structure_format_unsupported`.
- It compares with the baseline through the presence diff of `E:src/decoy_engine/profiling/scan_diff.py` (`table_added` and the other existing kinds). DL-E1 adds only the size limit and `column_type_changed` (Parquet only).
- It runs first at run start, before the pre-scan and row 32. `fail` stops the run with a coded reason that names the table and the column.
- A header line can hold data when a file has no header; the engine boundary names positions only for that reason (`_declared_columns.py:1-5`). A column name is printed only when it is in the declared set or in the baseline. Any other column is named by position.
- The verdict is recorded as `structure` with the label `structure_only`. It is not a drift pass.
- Sampling (optional, `scan_baseline.sample_rows: N`): read the first N rows of each table, run the baseline's detectors, compare, and record `sampled: true` and the sample size.
- Cloud sources and a cloud baseline refuse `structure_source_unsupported` until row 87.

**Slices.**

| Slice | Repo | Content | Risk | Size |
|---|---|---|---|---|
| DL-E1 | engine | the size limit on `source_columns()`, `column_type_changed`, the config key, reasons; no new reader and no new diff | R2 | 180 + 350 |
| DL-C1 | CLI | run-start gate, `structure` evidence section, docs | R2 | 180 + 350 |
| DL-E2 | engine | sampled detector compare | R2 | 200 + 350 |
| DL-C2 | CLI | sampling wiring, evidence, docs, QA rows | R1 | 100 + 250 |

**Acceptance tests.**

| Cell | Asserts |
|---|---|
| AT-DL-1 | no data read: a read spy shows at most the footer bytes for Parquet and the header limit for a delimited file; a 10 GB sparse file finishes in under one second; the spy saw at least one read |
| AT-DL-2 | each finding kind; `fail` stops with zero target writes; `warn` continues |
| AT-DL-3 | hostile corpus: a footer length of 2 GiB, a cut footer, a header with one million columns, NUL bytes, a file with no header whose first row holds seeded markers, under `warn` and under `fail`. Each ends with a coded result, bounded memory, and no marker on any surface |
| AT-DL-4 | sameness: with the key unset no extra file open happens (spy) and outputs are equal |
| AT-DL-5 | a source that passes the structure check and fails row 32 shows both verdicts; the structure verdict is labeled `structure_only` |
| AT-DL-6 | sampling stops after N rows (spy) and records the size and `sampled: true` |
| AT-DL-7 | route matrix as AT-32-6; a multi-table source gives findings per table |
| AT-DL-8 | a cloud source refuses or warns with the registered reason |

**Failure modes.** Footer larger than the limit (`structure_footer_too_large`); file changes
between the check and the read (the run's own source checks still apply; the structure verdict
records the file fingerprint it saw); delimiter differs from the baseline (reported as a column
change).

**Depends on.** Row 32 (30-E1, 32-C1). Row 87 for cloud. Q14.

## 15. Class table

| # | Class | Closing structure | Sentry or property test | Mutation that must turn it red |
|---|---|---|---|---|
| 1 | Value-bearing output | fixed text per reason code; evidence sections take typed, value-free inputs; a column name outside the declared set and the baseline is a position; a secret-reference parameter records its scheme only | seeded markers on every surface: AT-83-3, AT-PP-8, AT-72-P3, AT-72-P7, AT-DL-3 | print the reference in one refusal; a marker test fails |
| 2 | Cleanup on an exit path | stage, sign, then one engine-owned publish; SQLite transaction for rows and count; create-exclusive migrate | exit-path matrices AT-72-P6, AT-TV-6, AT-TV-7 | publish outputs before signing; AT-72-P6 fails |
| 3 | State machine and concurrency | token-vault mode and version fixed in the header tag; one writer lock (existing) | AT-TV-3 header cells, AT-TV-5 mode cell | drop the mode from the header tag input; the mode cell fails |
| 4 | Route parity and silent fallback | one run-start gate before every route; signing refuses unsupported routes with a registered reason | route matrices AT-32-6, AT-DL-7, AT-72-P5 | skip the gate on the chunked route; the matrix fails |
| 5 | Referential integrity | N/A for new code: no slice changes FK execution. Remap keeps the F09 refusal of composite-FK groups | AT-CK-1 join cell; F09 cells RM- | N/A: covered by the F09 plan mutations |
| 6 | Untrusted producer | bounded footer and header parsing; SDK errors rebuilt from registered codes; strict JSON for baselines and policies | hostile corpus AT-DL-3; AT-83-3; F33 corpus | remove the footer limit; AT-DL-3 fails |
| 7 | Check then use (TOCTOU) | key and secret files are checked on the open descriptor and read from it | AT-72-P3 owner-only cell with a path swap; existing `_mask_secret` tests | check the path, then reopen it; the swap cell fails |
| 8 | Weak tests and overclaimed evidence | section 3 rules; "signed" wording gate; live lane fails on a skip | AT-83-1 skip count; AT-72-P1 on the release head | mark one live test skipped; the lane fails |
| 9 | Behavior-preserving refactor drift | pure moves first, alone in a commit (EV-0, TV-C1), with characterization snapshots | manifest byte snapshot; import snapshot; AT-TV-1 | change one moved line; the snapshot fails |
| 10 | Frozen contract drift | additive optional fields; new stored-format tag beside the old reader | schema snapshot tests; compatibility corpus AT-79-6, AT-TV-1 | make one new field required; the corpus fails |

## 16. Enumerations (from the code at the bases)

### Exit paths

- CLI exit codes: `EXIT_OK` 0, `EXIT_USAGE` 1, `EXIT_WARNINGS` 2, `EXIT_RUNTIME` 3, `EXIT_FINDINGS` 4, `EXIT_CAPACITY` 5, `EXIT_PARTIAL` 6 (`C:src/decoy/cli/exit_codes.py:45-107`). `exit_code_for` is the one map (`exit_codes.py:208`). New refusals add rows there, not a new map.
- Secret admission: `AdmissionScope` closes on every exit (`C:src/decoy/_mask_secret.py:201-209`).
- Checked secret file: the descriptor closes in `finally` (`_mask_secret.py:194-199`).
- Token vault: `commit`, `discard_unwritten`, `close`, `__exit__` (`C:src/decoy/cli/_token_vault.py:348-386`).
- Signed bundle (new): gate refusal, crash, cancel, signing error, publish error (AT-72-P6).
- Drift and structure gates (new): pass, warn, stop; each ends before the first target write.

### Routes

- Run routes: resident, chunked, auto-chunk, out-of-core, sink (F09 plan section 6a "Routes").
- Run-start steps today: `run_pre_scan` (`C:src/decoy/cli/run/_pre_scan.py:177`). New order: structure, baseline bind, pre-scan, drift.
- Keyed surfaces that admit the secret: `run`, `tokenize`, `unmask`, `report vault`, `decoy.mask()` (`_mask_secret.py:214-220`). Row 83 covers all five through the one admission.
- Loader callers: the fifteen that bind and the five unbound readers, listed with file and line in section 7.
- Secret schemes today: `env`, `file`, `vault` (`_mask_secret.py:38`); new `aws-sm`, `gcp-sm`, `azure-kv`. The set comes from the registrar after 83-C1.

### FK shapes

N/A for new execution code: no slice changes how a foreign key is masked. Two places touch FK
behavior and reuse existing rules. Remap refuses composite-FK groups (F09 plan section 6a).
AT-CK-1 checks a single-column parent-child join inside one client.

### Fields

- Manifest `cli-local-1` today (`C:src/decoy/cli/evidence.py:105-123`): `schema_version`, `producer`, `path_base`, `project_manifest`, `run_id`, `run_timestamp`, `cli_version`, `engine_version`, `pipeline_path`, `pipeline_fingerprint`, `input_fingerprints`, `output_fingerprints`, `row_counts`, `key_label`, `warnings`, `timings`, `strategies`, `manifest_hash`.
- New optional manifest and run-result fields: `domains`, `key_id`, `params`, `params_fingerprint`, `scan_baseline`, `drift`, `structure`.
- `ScanBaselineConfig`: `path`, `schema`, `on_drift`, `sha256` (`E:src/decoy_engine/config/_scan_baseline.py:30-43`); new `structure`, `sample_rows`.
- Token vault `meta` keys: `schema_version`, `derivation_scope` (`_token_vault.py:87-94`); new in version 2: `mode`, `key_version`, `key_check`, `row_count`, `header_tag`.
- `EvidenceStatementV1`: 18 members (`E:src/decoy_engine/signed_evidence/_statement.py:154-172`). The producer fills each one; it adds none.

### Output surfaces

- stdout and stderr (run card, warnings, refusals), `--json` objects and the error object.
- Files: outputs, the run vault, the token vault, the manifest, the run result, the signed bundle, the expectations document, the trust policy, the remap manifest.
- Logs, OpenTelemetry spans, notifications, the support bundle.
- Help and usage errors (a bad `--param` must not echo its value), `decoy explain` pages.
- Tracebacks and their locals.

## 17. Reuse inventory

| Need | Existing piece |
|---|---|
| secret contract, preflight, cache, error map | `E:src/decoy_engine/secret_providers/` (`admit_mask_key`, `SecretProviderRegistry`) |
| Vault adapter | `secret_providers/vault.py` |
| key check value | `E:src/decoy_engine/internal/crypto.py:61` (the only one) |
| HKDF | `E:src/decoy_engine/determinism/_hkdf.py:77` `hkdf_sha256` |
| source column names without data rows; presence diff | `E:src/decoy_engine/profile/_declared_columns.py:124`; `E:src/decoy_engine/profiling/scan_diff.py` |
| AEAD library | PyNaCl, through `E:src/decoy_engine/vault/_format.py` only |
| signing and verification | `E:src/decoy_engine/signed_evidence/` (`sign_evidence`, `LocalEs256Signer`, both verifier entries) |
| baseline bind and drift verdict | `E:src/decoy_engine/profiling/bound_baseline.py` |
| owner-only file check on a descriptor | one helper in `C:src/decoy/_private_file.py` (moved from `_mask_secret.py` in 72-P-C1) |
| atomic publish | CLI `_atomic.py` for CLI files; the engine file-access transaction for the signed bundle |
| `.decoy` name resolution | the `let` table in `C:src/decoy/lang/` |
| redaction of locations | `C:src/decoy/safe_url.py` |
| pipeline loader | `C:src/decoy/_config_file.py` |
| reason registry | engine `reasons/`; the CLI `exit_code_for` map |
| leak sentries | `.semgrep/f13-secret-providers.yml`; the CLI text sentries in `tests/sentry/cli_text/` |
| bounded Parquet footer read | the F22 bound (confirm the helper name in DL-E1) |

New machinery and its reason: the scheme grammar table (four stores need one parser rule each),
the evidence section registry (six writers), the parameter resolver (no binder exists), the
token-vault row helper (the CLI must hold no crypto).

## 18. Frozen contracts touched

| Contract | Change | Kind |
|---|---|---|
| `secret-provider/v1` | three new schemes; no member changes | additive |
| `decoy-run-result/v1` | optional `domains`, `key_id`, `params`, `scan_baseline`, `drift`, `structure` | additive |
| `cli-local-1` manifest | the same optional sections; `manifest_hash` covers them on new manifests | additive |
| pipeline config | `params`, `{param:}`, `evidence.sign`, `scan_baseline.structure`, `scan_baseline.sample_rows` | additive |
| `.decoy` grammar | `param`, `$name` | additive |
| token vault stored format | tag 2 beside the tag 1 reader (compatibility contract 4.2) | new tag |
| `decoy.evidence.statement/v1`, the JWS envelope | none; the producer fills the existing schema | unchanged |
| `scan-set/v1`, `decoy-vault/v3` | none | unchanged |
| CLI commands | new `decoy domains preview`, `decoy remap`, `decoy vault migrate`, `decoy report verify-signed`, `decoy report trust-policy`; new flags `--param`, `--param-file`, `--evidence-bundle`, `--vault-encrypt` | additive |
| exit codes | no new code; new rows in `exit_code_for` | unchanged set |

## 19. Slices, size and parallel order

### Placement

| New file or package | Directory | CODEMAP row | Beside |
|---|---|---|---|
| `src/decoy/cli/evidence/` (EV-0) | `src/decoy/cli/` sub-package | Command-private helpers | `cli/report/` |
| `src/decoy/secret_stores/` (83-C1) | `src/decoy/` sub-package (the flat folder is at 25 modules) | Private shared primitives | `_mask_secret.py` |
| `src/decoy/cli/domains/` (79b-C2, C3) | `src/decoy/cli/` sub-package | Command module (new commands go in a sub-package) | `cli/library/` |
| `src/decoy/params/` (PP-C1) | `src/decoy/` sub-package | Private shared primitives | `_config_file.py` |
| `src/decoy/cli/token_vault/` (TV-C1) | `src/decoy/cli/` sub-package | Command-private helpers | `cli/tokenize.py` |
| `src/decoy/cli/evidence_verify/` (72-C1a) | `src/decoy/cli/` sub-package | Command module | `cli/report/` |
| `docs/guides/parameters/`, `client-keys/`, `secret-stores/`, `signed-evidence/` | `docs/guides/<topic>/` | Task-oriented user guides | `shape-and-privacy/` |
| engine: `secret_providers/aws_sm.py`, `gcp_sm.py`, `azure_kv.py`; `plan/domains/`; `vault/_token_rows.py`; `signed_evidence/_run_statement.py`; no new module for DRIFT-LIGHT | per `E:CODEMAP.md` | checked in each engine slice | the modules named in sections 5 to 14 |

The flat `src/decoy/cli/` is at its 25-module cap, so no slice adds a flat module there.
`cli/tokenize.py` has 779 lines; TV-C1 moves `detokenize` out of it and adds code in `cli/token_vault/`.

### Size per row

| Row | Slices | Count |
|---|---|---|
| shared | EV-0 | 1 |
| 83 | 83-E1, 83-C1, 83-E2, 83-E3, 83-C2 | 5 |
| 79b | 79b-E2, E5, E3, E4, C1, C2, C3 | 7 (5 with Q2) |
| PIPE-PARAMS with RUN-PARAMS | PP-E1, C1, C1b, C2, C3 | 5 |
| CLIENT-KEYS | CK-C1 | 1 |
| TOKEN-VAULT-MAC | TV-E1, C1, C2 | 3 |
| Crypto inventory | CI-E1, CI-C1 | 2 |
| **Keys part** | | **24** (22) |
| 72 | 72-C1a, C1b, P-E1, P-C1, P-C2 | 5 |
| 30 | 30-E1, 30-C1 | 2 |
| 32 | 32-C1, 32-C2 | 2 |
| DRIFT-LIGHT | DL-E1, C1, E2, C2 | 4 (2 with Q14) |
| **Proof part** | | **13** (11) |
| **Total** | | **37** (33) |

The proof part alone is 13 slices: 9 CLI and 4 engine. Two of them (72-C1a, 72-C1b) have a gated
plan. It needs EV-0 from the keys part and nothing else. Estimated size of the proof part: about
2,500 source lines and 4,400 test lines. These are sums of the slice tables, not measurements.

### Parallel order for three builders

| Step | Lane A (custody) | Lane B (keys and parameters) | Lane C (proof) |
|---|---|---|---|
| 1 | 83-E1 | EV-0 | 30-E1 |
| 2 | 83-C1 | 79b-E2 | 30-C1 |
| 3 | 83-E2 | 79b-E5 | 32-C1 |
| 4 | 83-E3 | PP-E1 | 32-C2 |
| 5 | 83-C2 | PP-C1 | DL-E1 |
| 6 | PP-C2 | PP-C1b | DL-C1 |
| 7 | TV-E1 | PP-C3 | 72-P-E1 |
| 8 | TV-C1 | 79b-C1 | 72-P-C1 |
| 9 | TV-C2 | CK-C1 | 72-P-C2 |
| 10 | 72-C1a | 79b-E3 | DL-E2 |
| 11 | 72-C1b | 79b-C2 | DL-C2 |
| 12 | CI-E1 | 79b-E4 | |
| 13 | CI-C1 | 79b-C3 | |

Hard order: EV-0 before any CLI evidence section. 79b-E2, 79b-E5, PP-E1 and PP-C1b before CK-C1.
PP-C1 before PP-C2. 30-C1 before 32-C1 before DL-C1. 72-C1a before the round trip in 72-P-C1; if
lane A is late, lane C takes 72-C1a at step 7. CI-E1 after TV-E1 and 72-P-E1.

Engine releases (not slices; they are cut freely). One release per consumer, so no CLI slice waits
for an unrelated engine slice: 30-E1 then 30-C1; 83-E1 then 83-C1; 83-E2 with 83-E3 then 83-C2 (the
only release with a lock change for the new extras); 79b-E2, 79b-E5 and PP-E1 then 79b-C1 and
CK-C1; TV-E1 then TV-C1; DL-E1 then DL-C1; 72-P-E1 then 72-P-C1; 79b-E3 then 79b-C2; 79b-E4 then
79b-C3; DL-E2 then DL-C2. Each CLI repin runs the repin checklist and one full suite.

### Shared-file notes (one writer at a time)

| File | Writers | Rule |
|---|---|---|
| `E:src/decoy_engine/run_result/_model.py`, `_build.py` | 30-E1, 79b-E5, PP-E1 (`params`, `params_fingerprint`, `key_id`) | in that order; the model forbids unknown keys, so every new field lands in one of these three; additive fields, keep both on merge |
| `C:src/decoy/cli/evidence/` | 79b-C1, PP-C3, CK-C1, 30-C1, 32-C2, DL-C1, 72-P-C1 | after EV-0 each adds its own module; the registry line is keep-both |
| `C:src/decoy/_mask_secret.py` | 83-C1, 83-C2, CK-C1, 72-P-C1 (reads the file check) | lane A first; CK-C1 rebases |
| `C:src/decoy/cli/run/_pre_scan.py`, `_flow.py`, `_prepare.py` | 30-C1, 32-C1, DL-C1, PP-C1, 72-P-C1 | lane C owns the run-start order; PP-C1 touches the loader only |
| `C:src/decoy/_config_file.py` | PP-C1, PP-C1b, PP-C2 | lane B only |
| `C:src/decoy/cli/exit_codes.py`, `__main__.py` | every slice with a new refusal or command | one-line rows, keep both |
| `E:src/decoy_engine/secret_providers/_types.py` | 83-E1, 83-E2, 83-E3 | lane A only |
| `E:src/decoy_engine/config/_scan_baseline.py`, `_pipeline.py` | DL-E1, DL-E2, PP-E1 | lane C first |
| engine `reasons/` registries, sentry ledgers, `CHANGELOG.md`, engine `__init__` exports | all | keep both on merge |
| `E:pyproject.toml`, `uv.lock` | 83-E3 (two new extras) | full suite; one lock change, in the 83-E2 and 83-E3 release |
| `C:docs/cli-reference.md` | every CLI slice with a flag | generated; build it again at merge |

Two builders never write in one worktree. Each lane has its own engine and CLI worktrees.

### Gates

Every R2 slice: two reviewers in order on the exact head. R1 slices: one. `/code-review` runs at
`high` on vault and masking lanes (83, TV, 79b). Full suite triggers in this plan: each repin
(lock), 83-E3 (lock), EV-0 and the TV-C1 move (moved files), PP-C1 (config loader, shared
fixtures), the run-result slices (frozen contract), 72-P-E1 (serialization).

## 20. Owner questions (recommended answer first)

- **Q1. Does the proof part stay in 1.2?** Recommended: yes, when three builders are free for the whole minor; lane C then ends with the other lanes. With two builders, move the proof part (72, 30, 32, DRIFT-LIGHT; 13 slices) to 1.4 as one unit before lane C starts. EV-0 stays in 1.2.
- **Q2. Does remap apply (79b-E4, `decoy remap`) ship in 1.2?** Recommended: no. Keep the domain version, the evidence and `decoy domains preview`. Move remap apply to 1.4 beside VAULT-STREAM: it is full-frame only, and F09 Q7 gave the same advice. This saves 2 slices.
- **Q3. `key_version` on the Plan?** Recommended: no, as F09 Q3 says. The plan compiles before the secret is admitted. The key version is in the domain versions and the evidence. The row text changes to match.
- **Q4. Live checks for the cloud adapters (decided, owner 2026-12-10).** Build all three. Google Secret Manager gets its live check in 1.2: one recorded manual development run with the `decoy-test-ops` service account (GCP is allowed for development, not for running tests). AWS and Azure ship marked "ready to test, not live-verified". The owner runs those live checks later from the OPEN-LIVE-CHECKS list.
- **Q5. Which store SDKs go into the signed download and the image?** Recommended: `hvac` (pure Python) and AWS (boto3 is already a base dependency). The Google and Azure SDKs are pip extras in 1.2.
- **Q6. YAML parameter form `{param: name}`, whole value only?** Recommended: yes. No string interpolation, so a value cannot change the config around it.
- **Q7. A parameter at `mask_secret_ref` must have no default?** Recommended: yes. A default is a silent fallback to another client's key.
- **Q8. CLIENT-KEYS part 4 (a shared key for listed columns)?** Recommended: not in 1.2. It ends the one-key-per-run rule and belongs with candidate 3 (cross-job joinable masking).
- **Q9. Is the evidence key identifier a key check value (the engine's one KCV: an HMAC-SHA256 of a registered label, 16 hex)?** Recommended: yes, the same answer as F09 Q1.
- **Q10. New token vaults get the MAC by default?** Recommended: yes. Then `detokenize` on a new vault needs the mask secret. Old vaults do not change.
- **Q11. Cipher for the optional vault encryption?** Recommended: XChaCha20-Poly1305 through PyNaCl, the same library and module as the run vault. Its 192-bit random nonces need no per-key message count. It is not a FIPS-approved algorithm, and the inventory says so. The other option is AES-256-GCM: an approved algorithm, where random 96-bit nonces limit one key to 2^32 messages.
- **Q12. Signing needs a configured post-scan?** Recommended: yes. A signed bundle with no check claims more than the run proved, and the engine refuses an empty catalog. 72-P-E1 first confirms what completion data the post-scan records per detector; if it records none, this question comes back with that fact.
- **Q13. Signing key in 1.2 is an owner-only PEM file; KMS signers later?** Recommended: yes.
- **Q14. DRIFT-LIGHT sampling in 1.2?** Recommended: no. Ship the structure check; sampling moves with the cloud inputs (1.8). This saves 2 slices.
- **Q15. `on_drift: fail` starts to stop runs that 1.1 only warned about.** Recommended: accept, with a CHANGELOG line. The 1.0 warning already says the check is not done yet.

## 21. Pre-mortem

- **A store adapter passes on fakes and fails on the real wire.** Guard: the Vault lane is real; Google gets a recorded live run; AWS and Azure say "not live-verified" and sit on the OPEN-LIVE-CHECKS list.
- **A parameter lets a caller change a masking rule.** Guard: the position allowlist and AT-PP-6; whole-value binding and AT-PP-9.
- **Client B runs with client A's key.** Guard: Q7 rule, AT-CK-2, AT-CK-3, and `key_id` in every manifest.
- **The token vault MAC breaks old vaults.** Guard: the version 1 reader stays; AT-TV-1 and AT-TV-2 run on a vault made by the base-head writer.
- **The docs say "signed" before a run can sign.** Guard: the wording gate in 72-P-C2 and AT-72-P1 on the release head.
- **A drift or structure finding prints a data value from a headerless file.** Guard: names only from the declared set or the baseline, positions otherwise; AT-DL-3 and AT-32-5.
- **A per-client pipeline cannot be unmasked.** Guard: every keyed command binds; AT-PP-11 and the caller sentry AT-PP-13.
- **Six slices fight over the evidence file.** Guard: EV-0 first.
- **The minor grows past its size.** Guard: Q1, Q2 and Q14 are decided before step 1; a slice that passes its stated size by half stops and reports.
- **A same-class finding repeats at the gate.** Guard: the class table; a third finding of one class stops the slice and returns to this plan.

## 22. Not verified

- Nothing was run. Facts come from reading both repos at the bases named at the top.
- The F09 and F33 plans were read on their branches; their line numbers are from older bases.
- `PreparedSecret` has no public key check member on engine main. 79b-E2 adds the wrapper named in section 4.
- Which F09 C1 cells (CV-1 to CV-6) shipped with CLI #390 was not checked cell by cell.
- The engine's closed check vocabulary was not read. 72-P-E1 fixes the `cli-run/v1` catalog.
- The exit code of a pre-scan block was not traced; 32-C1 reads it from `exit_code_for`.
- The F22 footer bound helper was named from the catalog, not opened. The caller list in section 7 is from a text search; the PP-C1 sentry walks the syntax tree and is the list of record.
- The SDK calls for the three cloud stores are from vendor documents, not from a test.
- Slice sizes are estimates.

## 23. Builder brief (each slice)

Read the rules at the top and `TEST-RUNBOOK.md`. Write the slice's cells red first and record the
red run. Name the class of each finding. Attack your own diff and run the listed mutation. Compare
with a baseline from the same environment (`uv.lock`). Never widen a threshold, loosen a test or
skip one. Stop and report if a catalogued class repeats or the size passes the plan by half. Test
depth: T0 per edit, T1 per commit and slice head; the gate runs T2 on the exact head. Never put key
material or a data value in a log, a fixture or a doc. Commits: Conventional Commits subject, no
body unless it explains why, final line `cam`.
