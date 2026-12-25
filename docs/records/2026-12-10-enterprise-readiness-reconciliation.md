Status: record

# Enterprise readiness after 1.5: reconciliation with the roadmap (2026-12-10)

Part of the roadmap: [ROADMAP.md](../ROADMAP.md). Path shorthand (`E:`, `C:`, `P:`) is defined there.

This record compares one question with the roadmap as it stands on 2026-12-10: if releases 1.0 to 1.5
ship as [releases-1x.md](../roadmap/releases-1x.md) describes, what stops an enterprise from adopting
Decoy? It lists eight findings, E1 to E8. Each has four parts: the problem, why it is a problem, the
solution, and why the solution is correct and sound.

It is a proposal for triage. It changes no row, release or decision. A fact check on 2026-12-10
found wrong facts in the first draft; this version corrects them and lists the changes in
[Corrections after the fact check](#corrections-after-the-fact-check). The owner's direction of
2026-12-10 is at the end, and it overrides the proposals it names. The one inbox line that points
here is in [inbox.md](../roadmap/inbox.md).

Method: read the roadmap index, the group files, `releases-1x.md`, `post-1.0-plan.md`,
`2.0-holding.md` and `platform-parked.md`, then spot-check the claims against CLI and engine source and
the engine security docs. Nothing was run. The platform repo was not read. See
[Not verified](#not-verified).

## Summary

| Finding | Gap at 1.5 | Proposed change | Contract effect |
|---|---|---|---|
| E1 | Databases can be read but not written | Row 86 (F01) stays late (decided 2026-12-10); plan new databases as sources first; add Azure Blob | 1.x minor (new target types) |
| E2 | Secrets come from `env:` or `file:` only; the token vault is cleartext | Move row 83 to 1.2 beside 79b; slot CLIENT-KEYS and TOKEN-VAULT-MAC; publish a consolidated crypto inventory | 1.x minor (new providers, new vault tag) |
| E3 | Evidence is unsigned; no per-run comparison with a previous scan | Slot a signed-bundle producer first, then the row 72 verifier; slot DRIFT-LIGHT with row 32 | 1.x minor |
| E4 | No multi-user control; the platform has no restart date | Keep the CLI single-user; publish a reference deployment; add a dated review of the restart beside the existing trigger | none (docs and scheduling) |
| E5 | Vault and tokenize runs must fit in memory; chunked runs cannot write to a bucket | Slot VAULT-STREAM, TOKENIZE-CHUNKED and CLOUD-CHUNKED in 1.3 and 1.4 | 1.x minor (refusal becomes success) |
| E6 | Only the newest minor gets security fixes; the certified stack is on an end-of-life Python | Support the previous minor too; certify a row on a supported Python; write the re-certification runbook | none (policy), 1.x minor (a newly certified interpreter turns a refusal into a success) |
| E7 | Licensor, commercial contact and support are not in place; the image license check conflicts with the licence FAQ | Close R1-c; ask the owner whether to keep the row 90a image check; document the bundle check for Windows | none before the freeze |
| E8 | Custom providers run any Python; the connector SDK may change in any minor | Pin provider files by digest; plan the minor where the SDK becomes stable | 1.x minor (opt-in pin) |

## E1. Databases can be read but not written

**Problem.** PostgreSQL becomes a source in 1.1 (row 64b). MySQL or SQL Server and Snowflake become
sources in 1.5 (DB-NEXT, SNOWFLAKE). The PostgreSQL write target (row 86, F01) is 1.11. DuckDB
write-back is only fill in 1.5. Cloud storage is S3 and GCS; no row with a release covers Azure Blob
storage, and the roadmap names no Azure storage item at all.

**Why it is a problem.** The 1.5 section of `releases-1x.md` says "database to database is the most
common test-data use". At 1.5 a team can pull masked rows out of a database but must write its own
loader to put them into the test database. That loader has to restore constraints, indexes and
sequences and publish atomically, which is the hard half of the job. A buyer comparing tools sees
half a connector. An organization on Azure has no object-store target at all.

**Solution.**

1. Keep row 86 (F01) in 1.11. The first draft moved it to 1.5; the owner decided on 2026-12-10 that
   write-back stays late (see [Owner direction](#owner-direction-2026-12-10)).
2. Write the DB-NEXT plan for reading first. State in the release notes that database write-back for
   the new databases comes later.
3. Add a candidate row for Azure Blob storage as a source and target, through the object-store client
   seam that CLI-CLOUD built (one client per store, classified connector errors).

**Why this is correct and sound.**

- Row 86 is listed after the Phase 2 rows and F22, not only after 64b and the Postgres CI lane. A
  later move would have to check those first.
- The design question is already answered. The E0 spike exists (engine draft #667) and the owner
  decided the statement-bound design (a watchdog session, decision 4 in `releases-1x.md`).
- The method follows the delivery contract's stage-then-publish model for files and buckets. A
  staging-schema publish is a Decoy design choice. `pg_restore` normally restores straight into the
  named database, and one transaction needs `--single-transaction`, so PostgreSQL does not supply
  this order.
- It keeps the contract. A new target type is an addition; every config valid in 1.0 gives the same
  result.
- With row 86 staying in 1.11, E1 asks for no swap. Azure Blob is a new candidate and has no size yet.

## E2. Key custody and the token vault

**Problem.** Four gaps remain at 1.5.

1. The CLI resolves the mask secret from `env:NAME` or `file:/PATH` only
   (`C:src/decoy/_mask_secret.py`). The external adapters (row 83: HashiCorp Vault, AWS and GCP Secret
   Manager, Azure Key Vault) are 1.7.
2. CLIENT-KEYS (one mask key per client) has no release. Its own row says that with one shared secret
   the same source value masks to the same output for every client, which links people across clients.
3. The CLI token vault is a SQLite file that is cleartext at rest and has no tamper check
   (`C:src/decoy/cli/_token_vault.py`, finding G9). TOKEN-VAULT-MAC has no release.
4. No consolidated document states which cryptographic primitives Decoy uses and their standards status.

**Why it is a problem.** A security review asks three questions first: where do keys live, who can
read them, and what happens if a file is stolen. Today the answers are an environment variable or an owner-only
file (the CLI checks the permission bits of a `file:` secret), and, for the SQLite token vault, a
readable copy gives every tokenized value back. The vault holds plaintext mappings, and `decoy
detokenize` looks them up by namespace and token without the mask secret. Only the encrypted
`decoy run --vault` artifact needs the mask secret. A secret in an environment variable is
visible to the process tree and often to CI logs. Many enterprises forbid long-lived secrets outside
their secret store, so the review fails before any masking is evaluated. Rotation (row 79b) ships in
1.2, but rotation without a store to rotate in is a manual file edit.

**Solution.**

1. Move row 83 from 1.7 to 1.2, beside 79b. Start with the HashiCorp Vault adapter, then the three
   cloud stores.
2. Slot CLIENT-KEYS with PIPE-PARAMS in the same or the next minor.
3. Slot TOKEN-VAULT-MAC no later than 1.3. Write a new stored-format tag for the token vault with a
   keyed MAC; keep the reader for the current format. Encryption stays optional, as the owner decided
   on 2026-11-24. Say so in the row.
4. Publish a one-page consolidated crypto inventory: each primitive, where it is used, and its standard. State
   plainly that it is an inventory and not a FIPS 140 validation.
5. Document the de-tokenize control for the CLI as key custody: whoever can read the SQLite token
   vault can reverse a token today, and after TOKEN-VAULT-MAC with encryption, whoever holds the key
   and the vault file can. Policy on who may de-tokenize stays a platform feature.

**Why this is correct and sound.**

- Row 83 is NOT STARTED, but its base is built. The F13 preflight and the `secret-provider/v1`
  contract are shipped (`E:docs/security/secret-providers.md`), and a HashiCorp Vault KV v2 adapter
  exists (`E:src/decoy_engine/secret_providers/vault.py`). The engine documents the adapter as an
  optional dependency and does not claim live-Vault verification. The CLI scheme allowlist in
  `C:src/decoy/_mask_secret.py` already accepts `vault:`; the default engine registry registers
  only the `env` and `file` providers. The work is registering the provider, live checks, and three
  more adapters.
- The contract already protects determinism. A `vault:` reference must pin a version; `latest` and
  aliases are rejected, and leased or dynamic secrets fail closed. So a secret store cannot silently
  change masked output between runs. That is the property that makes a secret store safe for a
  deterministic tool.
- Rotation and custody belong together. Row 79b adds `key_version` to the plan and the evidence; the
  provider contract derives `key_version` from the pinned store version. Shipping them in one minor
  gives an auditor one answer to "which key made this output".
- TOKEN-VAULT-MAC can reuse what the engine already trusts. The run vault (`decoy-vault/v3`) is one
  libsodium secretstream (XChaCha20-Poly1305) through PyNaCl, with the header bound to every segment
  (`E:docs/security/token-vault.md`). Decoy defines the outer file framing (magic bytes and length
  prefixes), so a token-vault format needs its own framing review. The provider contract validates
  `aes-gcm-v1` and `hmac-sha256-v1` key material only; it supplies no encrypted SQLite format. No
  cipher is written by Decoy, which is the repo's own rule.
- It keeps the contract. The vault format is fixed for the life of 1.x, and the rule for stored
  formats is a new tag beside the old reader (compatibility contract 4.2). A new token-vault tag
  follows that rule exactly.
- The inventory consolidates facts that are partly documented already. The engine records FF1's
  standard and validation status in `E:docs/security/de-01-ff1-adoption.md`. HKDF-SHA256 is
  specified in RFC 5869 (NIST SP 800-56C has a narrower key-establishment scope); FF1 is NIST SP 800-38G; Ed25519 is in FIPS 186-5. XChaCha20-Poly1305 is not a
  FIPS-approved algorithm, and the page should say so. Stating this early is cheaper than a customer
  finding it in review.
- Item 5 is honest about the boundary. `SECURITY.md` says the CLI has no auth boundary. A CLI flag
  that claimed to authorize de-tokenize would be a control the user can bypass by reading the file.

## E3. Evidence an auditor can check arrives late

**Problem.** At 1.5 a run writes a local evidence manifest that is not signed in the CLI. The signed
evidence verifier in the CLI (row 72, F33) is 1.10. Scan baselines and drift are 1.8, and DRIFT-LIGHT,
the cheap check before every run, has no release. Quality contracts and privacy-risk metrics are 1.9.

**Why it is a problem.** Masked data is used because an auditor or a data-protection officer accepts
that it is safe. Unsigned evidence proves nothing to a third party: anyone who can write the output
can write the manifest. A source column the pipeline does not declare already fails the run with
`source_file.undeclared_column`; the engine checks the source schema before it reads rows, and the
chunked entries check each chunk. What is missing is a comparison with a previous scan: the CLI
reports that it does not yet compare `scan_baseline.on_drift` at run start. A declared column whose values
change in meaning but still pass the current type and shape checks is therefore not caught. `E:docs/what-we-cannot-prove.md` is clear that masked output carries no formal bound on
re-identification, so signed evidence of what was done is the main assurance the product can offer
until the 1.9 metrics ship.

**Solution.**

1. Do not move row 72 alone. Its three remaining slices (C1a, C1b and the release repin) deliver CLI
   verification. No engine route writes a signed bundle, and the signed-evidence scope excludes a
   signing CLI, so a verifier in 1.1 would have nothing to verify. The CLI manifest today uses an
   unkeyed hash. Slot a signed-bundle producer first; the verifier follows it. F10 and F32 stay in
   the 1.10 evidence theme.
2. Slot DRIFT-LIGHT together with row 32 DRIFT, which it depends on even for local inputs; cloud
   inputs also need row 87. Moving DRIFT-LIGHT alone to 1.4 would leave row 32 in 1.8.
3. Leave the anonymity stack and quality contracts in 1.9. Link `what-we-cannot-prove.md` from the
   public docs so the limit is stated before a customer asks.

**Why this is correct and sound.**

- Part of row 72 is merged. The engine verifier (E1a, E1b) shipped in engine 0.28.0. The certified
  dependency set already carries `joserfc` and `rfc8785`, so signing uses JSON Web Signature over the
  JSON Canonicalization Scheme (RFC 7515 and RFC 8785), both published standards. The producer is
  the missing half, and no row sizes it yet.
- The theme fits 1.1 ("run in production pipelines") only once a producer exists. Until then the
  verifier stays with the 1.10 evidence theme.
- DRIFT-LIGHT builds on a shipped config block. The engine already has
  `scan_baseline: {path, schema, on_drift, sha256}` (`E:src/decoy_engine/config/_scan_baseline.py`).
  The row adds a structural comparison that reads a Parquet footer or a file header and reports table
  and column names only. Its optional detector sampling does read data rows, so the sample size is
  recorded and the leak review covers that part.
- Failing closed on a structure change is the conservative default for this class of tool. It is
  opt-in strict mode, so no run that passes in 1.0 is refused, which keeps it 1.x.
- Item 3 costs nothing and prevents an over-claim. The document exists and is accurate.

## E4. No multi-user control, and no date for the product that has it

**Problem.** The CLI is single-user by design and has no auth boundary. Roles, single sign-on,
multi-factor login, schedules, approvals and team records are Platform V1, which is parked. Its
restart trigger is "CLI V1 has shipped", but the 1.x program then schedules eleven minors on the same
engine and CLI. The parked list also records a live defect: single sign-on can resolve to the wrong
account and does not bind the issuer (X3a fixes it).

**Why it is a problem.** An enterprise needs separation of duties: the person who writes a masking
config should not be the only person who approves it, and the person who runs it should not hold the
key. Through 1.5 the product gives no answer and no date. A buyer who needs the paid product cannot
plan around "after V1" when 1.x has a full schedule of its own.

**Solution.**

1. Do not add users or roles to the CLI.
2. Publish a reference deployment for 1.1: the orchestrator or CI system owns identity and approval
   (protected branches for the pipeline file, a reviewed merge to change it), the secret store owns
   the key (E2), the CLI runs as a service identity and returns its exit code and result document,
   and the evidence is the record. Until E3's producer ships, that record is the unsigned manifest.
3. Add a dated review of the platform restart in `releases-1x.md`, beside the existing trigger. The
   trigger stays: it was decided on 2026-11-05, by the owner, that the platform work starts once CLI V1 is out. The
   review date only gives the owner a point to confirm or move the restart.
4. Open decision (for the owner to make): put X3a first on restart. The recorded order is a reassessment, then
   X1a part B, then X3a, so X3a first would change it.

**Why this is correct and sound.**

- It follows the product split the roadmap already states: "The CLI is single-user and does not
  self-orchestrate; it returns exit codes and a result document. The platform adds teams,
  orchestration and records." Access control inside a local tool that runs with the user's own
  privileges is not enforceable, so building it would be a false control.
- The reference deployment uses controls enterprises already operate and audit. Version control
  review, CI service identities and a secret store are the standard way to get separation of duties
  around a command-line tool. Nothing new has to be trusted.
- It needs no code beyond E2 and E3, and it turns the CLI's limits into a documented design.
- A dated review removes a planning conflict rather than adding work. The engine contracts are kept
  platform-ready by rule (roadmap section 2), so the cost of waiting is drift in the platform, which
  grows with each minor.
- Fixing the identity defect first is the safety test the roadmap itself uses: a wrong account is a
  confidentiality bug.

## E5. Scale ceilings on the features enterprises use most

**Problem.** At 1.5:

1. A reversible-vault run (`decoy run --vault`) and a `decoy tokenize` job must fit in memory.
   VAULT-STREAM and TOKENIZE-CHUNKED are in the pool after 1.11.
2. A chunked or out-of-core run cannot write to S3 or GCS. CLOUD-CHUNKED has no release.
3. Composite multi-hop foreign-key chains and foreign-key cycles are declined on the bounded routes.
4. Resume (row 85) is per table: a failed large table starts again from its first row.

**Why it is a problem.** Enterprise tables are the large ones, and regulated data is where
tokenization and reversibility are asked for. The current limits meet exactly there: the biggest
tables, in the cloud, with a vault. Each case is a refusal, which is safe, but a refusal on the
customer's main table ends an evaluation.

**Solution.**

1. Slot VAULT-STREAM and TOKENIZE-CHUNKED (with TOKENIZE-BATCH) in 1.3, beside CHUNK-PARALLEL.
2. Slot CLOUD-CHUNKED in 1.4, beside row 87.
3. Leave multi-hop chains, cycles and chunk-level resume in the pool, and publish the limits in the
   PERF-GUIDE capacity page so a customer can check fit before a trial.

**Why this is correct and sound.**

- Each item already has a named design in its row, and each design is an established pattern.
  VAULT-STREAM is a staged two-step publish: hold the output unreadable, make the vault durable,
  then release. That is write-ahead ordering, the same order the delivery contract uses.
  CLOUD-CHUNKED is a multipart upload per table and then one conditional pointer write. The engine has
  a conditional object-store write primitive, but the CLI's published-output type is local-only and
  its cloud gate still refuses GCS, so the CLI half is open work. TOKENIZE-BATCH speeds an existing
  full-frame path with dictionary encoding, one vault call per distinct value.
- VAULT-STREAM, CLOUD-CHUNKED and TOKENIZE-CHUNKED are additions by the roadmap's own test: each turns a coded refusal into a success, and the
  speed-slot rule (same input, same seed, same output) still holds because the routes change, not
  the derivations.
- The slots match the work in flight. 1.3 already carries the chunked engine work, and 1.4 already
  carries cloud file work, so the same code is open.
- Item 3 is the right choice for the rest. The row for bounded cross-table cycles records a job-wide
  memory rule as a prerequisite; the composite multi-hop row lists none. Publishing the limits is
  correct until each row has its plan.

## E6. Support window and the pinned runtime

**Problem.**

1. `SECURITY.md` says only the most recent minor receives security fixes. The program plans eleven
   minors.
2. The certified differential-privacy stack is an exact pin of 70 packages on CPython 3.10.20, Linux
   x86-64 (`C:requirements-certified.txt`). CPython 3.10 reached end of life in October 2026.
   Python 3.13 is a candidate in 1.3.
3. Changing any pin drops the environment out of the certified row. The file's own history shows
   this happened when `certifi`, `cryptography`, `pyasn1` and `urllib3` moved past advisories.
4. The Faker release is fixed for the life of 1.x.

**Why it is a problem.** Enterprises qualify a version and stay on it for months. With an
only-the-newest policy, every security fix forces a feature upgrade and a new qualification. A
vulnerability scanner flags an end-of-life interpreter on day one, and flags each pinned package as
advisories appear. If re-certification has no stated turnaround, a customer using the certified stack
must choose between a known advisory and an uncertified fit that refuses to run.

**Solution.**

1. Change the policy to: security fixes for the newest minor and the one before it. Optionally name
   long-support minors (for example 1.1 and 1.5) with a longer window.
2. Certify a second stack row on a supported CPython and move PY-VERSIONS ahead of 1.3.
3. Write the re-certification runbook with a target turnaround, and run it on every advisory that
   touches a pin.
4. Take the Faker pool snapshot candidate into a release, so Faker itself can be upgraded.

**Why this is correct and sound.**

- A two-minor window is the common practice for tools with frequent minors, and the compatibility
  contract makes it cheap here. The contract guarantees a 1.0 config keeps its result in every 1.x
  release, so most customers can upgrade, and the backport set is small: only security fixes, only
  one extra branch.
- The certification mechanism already supports more than one row. `_CERTIFIED_STACKS` is a manifest
  of fingerprints. Adding a row for a supported interpreter is the designed use, and it does not
  touch the existing row, so no current user loses certification.
- A runbook turns an event that has already happened several times into a process with a known
  length. The file's history is the evidence that it will recur.
- The Faker snapshot is the fix `2.0-holding.md` itself names: a 1.x Faker upgrade is possible only
  if Decoy first ships its own copy of the pools it uses. Output bytes stay the same because the
  pools are the same.

## E7. Commercial and legal readiness

**Problem.**

1. `LICENSING.md` carries counsel TODOs, a licensor entity that is not yet formed, and no contact
   for a commercial license. Finding G10 is open. Security reporting already has a channel (GitHub
   private reporting, acknowledgment in 3 business days, first assessment target of 7); the public security
   contact belongs to row 92.
2. No support offer or service level is stated anywhere.
3. Row 90a says the container image is "a public image that refuses to run without a valid license".
   `LICENSING.md` says "No fee and no sign-up are needed". No license check was found in the CLI
   source.
4. Windows ships in 1.0.1 without code signing. The owner decided this on 2026-12-04: no
   certificate, because the CLI is free.

**Why it is a problem.** Procurement cannot sign with an entity that does not exist, and legal teams
that cannot approve FSL have no address to write to. A license check in the image contradicts the
published terms, and the first customer to hit it will read it as a hidden condition. Unsigned
Windows binaries are blocked by application-control policies in many managed environments. The
decision stands, so the install docs must say so plainly.

**Solution.**

1. Close R1-c before the 1.0 release as already gated: form the licensor, complete the counsel and
   license review, and handle the signing key. Add the commercial contact.
2. Open decision (for the owner to make): keep or remove the license check in the row 90a image. The owner
   decided on 2026-11-08 that the public image refuses to run without a valid license. This record
   does not recommend reversing that. It records the conflict with `LICENSING.md` ("No fee and no
   sign-up are needed" for internal use) so the owner can decide with it in view.
3. Publish a paid support offer, even a simple one, with the support window from E6.
4. Windows signing is closed (2026-12-04). Document in the install docs that the Windows binary is
   unsigned and how to verify the Ed25519 bundle with the existing check.

**Why this is correct and sound.**

- Item 1 is not new scope. It is an existing gate; this finding only records that it is a hard
  dependency for any enterprise sale.
- FSL is a use restriction enforced by the license text, not by a key. A runtime check in the image
  is an extra condition that the FAQ does not state. The owner may still want it for the public
  image, so this is a question, not a fix.
- `SECURITY.md` promises no telemetry phone-home. An offline license check does not need telemetry
  or account registration by itself. The tension is narrower: row 90a needs a valid license, and the
  FAQ says internal use needs no sign-up. An air-gapped bundle (the F44 platform half) would need
  key distribution for any offline check.
- Decoy already verifies its own bundles with Ed25519 (`C:src/decoy/distribution/`). Documenting that
  check for Windows fits the 2026-12-04 decision, because it proves the same thing to the user,
  though it does not satisfy the operating system's policy. The docs should say so.

## E8. Extension points

**Problem.** Custom provider files load at start and run with the user's privileges. The Python API,
custom providers and the connector SDK are labelled experimental and may change in any 1.x minor
(`2.0-holding.md`, "Not frozen in 1.x").

**Why it is a problem.** Enterprises extend: an in-house identifier format, an internal store. A
provider file that anyone can edit is unreviewed code running next to the mask key. An SDK with no
stability promise means every minor may break the customer's connector, which pushes them to stay on
an old minor and into the support gap of E6.

**Solution.**

1. Add an opt-in pin: the pipeline lists each provider file with a SHA-256 digest, and a run refuses
   a file whose digest does not match.
2. Plan the minor at which the connector SDK leaves the experimental tier. Do not tie it to 1.5 yet:
   the roadmap leaves the DB-NEXT choice to its plan.
3. Keep "hostile in-process hardening" as 1.x only in the form that leaves providers working.

**Why this is correct and sound.**

- Digest pinning is a pattern the engine already uses: `scan_baseline.sha256` pins the baseline
  bytes, and bundles are verified before install. It makes provider code change through the same
  review as the pipeline file, which is the control E4 relies on.
- It is opt-in, so configs valid today are unchanged and it stays 1.x.
- It does not claim a sandbox. In-process Python cannot be sandboxed reliably, and `2.0-holding.md`
  already records that restricting providers would be a 2.0 break. A pin controls which code runs,
  which is achievable; it does not claim to control what that code does.
- Freezing the SDK after first-party connectors have used it is the right order. The roadmap does not
  yet show five distinct SDK consumers: DB-NEXT is left to its plan, and DuckDB attach may supply its
  implementation. The experimental label is accurate today.

## Proposed order

The changes are swaps inside the existing minors, but Snowflake and several added rows have no size
yet, so equal capacity is not shown. Moving row 83 from 1.7, or any other row of the 2026-11-22
sequence, reopens that decision. The first draft also moved row 86 to 1.5; the owner direction below
removes that move.

| Release | Add | Move back to make room |
|---|---|---|
| 1.1 | Reference deployment docs (E4); a signed-bundle producer (E3), if it is wanted by the owner before 1.10 | SEAM-REASONS, as the release section already allows |
| 1.2 | Row 83, first adapter, beside 79b | Part of the generate fill |
| 1.3 | TOKEN-VAULT-MAC; VAULT-STREAM; TOKENIZE-CHUNKED with TOKENIZE-BATCH | L3b and L5b if the library tier is not settled |
| 1.4 | CLOUD-CHUNKED; Azure Blob candidate | AVRO-ORC.2 |
| 1.5 | CLIENT-KEYS with PIPE-PARAMS; SDK stability planned | none |
| 1.6 onward | Copula, the remaining policy and masking options, DRIFT-LIGHT with row 32 (1.8), privacy risk, nested data | unchanged in order |

Policy and legal items (E6 items 1 and 3, E7) have no slice cost in a minor; E7 item 1 is before 1.0.

## Not verified

- Nothing was built or run. Row states are as written in the roadmap files on 2026-12-10.
- The platform repo was not read. Every platform statement comes from `platform-parked.md`.
- Slice counts for the moved rows are the roadmap's own estimates. Rows marked "no plan yet"
  (CLIENT-KEYS, TOKEN-VAULT-MAC, CLOUD-CHUNKED, DRIFT-LIGHT, VAULT-STREAM, TOKENIZE-CHUNKED) are not
  sized, so the proposed order is a direction, not a fitted schedule.
- E3 relies on the engine compatibility contract for `source_file.undeclared_column`. No run tested it.
- "No license check in the CLI" is a text search of `src/decoy` for the word, not a review of the
  packaging tools or the image build, which does not exist yet.
- "No Azure storage item" is a text search of the connect group file and the expansion candidates.
- The crypto standards status in E2 is stated from the published standards, not from a validation of
  the libraries Decoy links.

## Corrections after the fact check

A fact check on 2026-12-10 of the first draft led to these fixes:

- E1: row 86 lists the Phase 2 rows and F22 as prerequisites; the `pg_restore` comparison is corrected.
- E2: shell access alone does not open a `file:` secret; the SQLite token vault gives mappings back
  without the mask secret; row 83 is NOT STARTED and the default engine registry has no `vault` provider; the
  inventory is a consolidation; Decoy owns the vault framing; HKDF cites RFC 5869.
- E3: an undeclared column already fails; the gap is comparison with a previous scan. Row 72 delivers
  a verifier but no producer, so it is no longer moved alone. DRIFT-LIGHT needs row 32.
- E4: the dated review supplements the "CLI V1 has shipped" trigger. X3a first is an open question.
- E5: the CLI half of bucket publication is open; the memory rule is recorded for cycles only.
- E6: support for a newly certified interpreter is a minor, not a patch.
- E7: Windows signing is closed (2026-12-04). The row 90a image check was decided on 2026-11-08; whether to keep it is an open
  question. The security channel exists; the commercial contact is missing.
- E8: five SDK consumers are not established.

## Owner direction (2026-12-10)

- The owner takes enterprise readiness as a post-V1 goal, except database write-back. Row 86 (F01)
  stays late. Reading from databases is the start.
- The 1.x roadmap is being cut into four sections: Fast and solid, Enterprise ready, Breadth and
  Later. That work is on a separate docs branch.
- Row 86 stays late; the proposed order table above no longer moves it. Everything else in it is still
  a proposal for triage.
