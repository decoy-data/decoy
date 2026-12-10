Status: proposal

# 1.2b stub: token vault MAC and optional encryption (row TOKEN-VAULT-MAC)

This is a stub, not a plan. It is not ready for review or for a builder. The plan author turns it
into a full plan (`docs/plans/`, `plan-lint plan` OK) and that plan is reviewed alone.

Starting text: section 9 of revision 2 (`git show b63dd820:docs/plans/2026-12-10-1-2-secrets-keys-proof.md`), with the Dennis round 1 fixes H1 and H6 (c, d)
already in it. Index and round 2 map: [1.2a plan](../2026-12-10-1-2a-secret-stores-params.md).

## Simpler behavior already chosen

1. **The caller chooses the format. The file's own tag never does (decided, owner 2026-12-10).** Every command opens a token
   vault as version 2 with the mask secret. A version 1 vault is opened only with an explicit
   `--legacy-vault` option, which prints a warning that the file has no tamper check. A file
   whose tag says 1 and that is opened without the option is refused. This is a named behavior
   change for 1.1 users: `tokenize` and `detokenize` on an old vault need the option or a migrate.
   The owner accepted it. It replaces the revision 2 text "old vaults do not change" (Q10).
2. **A rekey always inherits the source mode.** `decoy vault migrate` from an encrypted version 2
   vault always writes an encrypted vault. `--encrypt` can only add encryption (version 1 or
   MAC-only to encrypted). No option removes it.
3. **Version refusals print fixed text.** No value read from the database is put in a message
   (today `C:src/decoy/cli/_token_vault.py:274-285` prints the stored version).

## Open V1 findings the plan must answer (Codex round 2)

| # | Finding | Required answer |
|---|---|---|
| 6 | A MAC-only version 2 vault holds the clear fields the version 1 reader needs, so a downgraded tag skips the MAC | choice 1 above, with cells: a downgraded MAC-only vault on read and on append, with and without the secret |
| 6 | The 1.1 writer takes its create or append branch before the version check (`_token_vault.py:215`) | define what a base-head writer does to a version 2 file; test with the real base-head writer; the fixture stays usable and unchanged. Candidate: version 2 rows are in tables the 1.1 writer does not know, and a version 2 open refuses a file with a non-empty `token_map` |
| 7 | A rekey of an encrypted vault can write cleartext | choice 2, with a cell that scans the destination `.db` and its SQLite side files for a seeded plaintext when `--encrypt` is left out |
| 7 | AT-TV-2 compares tokens across two vaults | hold `derivation_scope` equal in that cell; two vaults with different scopes give different tokens by design (`E:src/decoy_engine/execution/_strategies/_tokenize.py:48`) |

## Also carry

- One key check (`E:src/decoy_engine/internal/crypto.py:61`), labels in `DERIVATION_LABELS`; seal
  and open only in `E:src/decoy_engine/vault/_format.py`; HKDF from `determinism/_hkdf.py:77`.
- Only `tokenize.py` opens the token vault. `detokenize` moves into `cli/token_vault/`.
- After a re-seal, the vault's sealing key and the key era that made a stored token can differ
  (the engine returns a stored token before it derives one, `_tokenize.py:219`). Say which one
  each recorded field means. Sub-plan 1.2c reads this.
- Owner questions Q10 (MAC by default) and Q11 (cipher) from revision 2.

Depends on: nothing in 1.2a. Size: about 3 slices (TV-E1, TV-C1, TV-C2).
