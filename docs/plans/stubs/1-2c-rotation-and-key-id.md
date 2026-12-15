Status: proposal

# 1.2c stub: rotation, remap and the evidence key identifier (row 79b, CLIENT-KEYS part 3)

This is a stub, not a plan. It is not ready for review or for a builder. The plan author turns it
into a full plan (`docs/plans/`, `plan-lint plan` OK) and that plan is reviewed alone.

Starting text: sections 6 and 8 (item 3) of revision 2 (`git show b63dd820:docs/plans/2026-12-10-1-2-secrets-keys-proof.md`), and the gated F09 plan
`E:plan/f09-domain-version`. Index and round 2 map: [1.2a plan](../2026-12-10-1-2a-secret-stores-params.md).

## Simpler behavior already chosen

1. **A preview of a pipeline with `tokenize` columns needs the vault.** `decoy domains preview`
   takes `--vault PATH` and reads only the vault's scope from its verified header. With no
   `--vault` it refuses with `tokenize_vault_scope_required`. The claim "the preview opens no
   vault" holds only for a pipeline with no `tokenize` column.
2. **`key_id` names the run's mask key and nothing else.** It does not claim which key made a
   token that a vault already held. A tokenize domain is marked vault-authoritative and carries
   the vault id.
3. **Remap apply is not in 1.2** (revision 2 Q2, F09 Q7; decided, owner 2026-12-10): the domain version, the evidence and the
   preview stay; `apply_remap` and `decoy remap` move to 1.4.

## Open V1 findings the plan must answer (Codex round 2)

| # | Finding | Required answer |
|---|---|---|
| 8 | F09 needs the executing vault's scope for tokenize domains; the CLI has no source for it | choice 1, with a cell for a per-client tokenize pipeline and a cell for the missing scope |
| 8 | `domains preview` and `remap` load a pipeline and a secret but are not binding commands | both take the shared `--param` and `--param-file` options from 1.2a; the 1.2a caller sentry fails until they bind |
| 8 | Evidence after a re-seal mixes the sealing key and the minting key era | choice 2, with the field meanings written down |
| 2 | The remap manifest exports the semantic config hash | it is built from the bound config, which holds the 1.2a placeholder (`param:<name>` or `store:held`); keep a cell that varies only the bound reference |

## Also carry

- Dennis round 1 B1: one key check. `PreparedSecret.key_check_value(label, context)` is a thin
  wrapper over `E:src/decoy_engine/internal/crypto.py:61` with `prepared.mask_key`; the label
  `decoy-evidence-key-id/v1` is registered in `DERIVATION_LABELS`; the re-anchor pass rewrites
  F09 section 4.1 and cell VH-12.
- `RunResult` forbids unknown keys: `domains` and `key_id` each need an engine slice, after
  1.2a's PP-E1 in writer order.
- The manifest fields go through the EV-0 registry of 1.2d when it exists, or directly if 1.2c
  lands first (`evidence.py` is at 771 of 800 lines; check before adding).
- Owner questions Q3 (`key_version` on the Plan: no) and Q9 (`key_id` is a key check value).

Depends on: 1.2a (parameters, for the per-client case). Size: about 6 slices, 4 without remap apply.
