Status: proposal

# 1.2d stub: evidence registry, signed evidence and the crypto inventory (EV-0, row 72)

This is a stub, not a plan. It is not ready for review or for a builder. The plan author turns it
into a full plan (`docs/plans/`, `plan-lint plan` OK) and that plan is reviewed alone.

Starting text: sections 4 (EV-0), 10 and 11 of revision 2 (`git show b63dd820:docs/plans/2026-12-10-1-2-secrets-keys-proof.md`), and the gated F33 plan
`E:plan/f33-v1`. Index and round 2 map: [1.2a plan](../2026-12-10-1-2a-secret-stores-params.md).

## Simpler behavior already chosen

1. **The verifier ships first and alone.** `decoy report verify-signed` (72-C1a, 72-C1b) has a
   gated plan and no open finding. It does not wait for the producer.
2. **The producer waits for facts.** A run can sign only a check whose result and coverage it
   records. The engine does not record per-detector completion yet
   (`E:docs/security/signed-evidence.md`, "Scope of this release"). So the first producer slice is
   an engine slice that records those facts for the post-scan. No signing slice is scheduled
   before it, and the docs do not say "signed" before the round trip passes.
3. **One publication owner: the existing delivery.** The signed bundle is a destination of the
   delivery path that exists (`C:src/decoy/cli/io/_delivery.py:575`,
   `E:src/decoy_engine/publication/_stage.py:397`). The statement, the signature and the
   expectations document are staged with the outputs under one commit decision. The expectations
   document is inside the bundle directory, not next to it. `--evidence-bundle` is refused with
   `--all`.
4. **A core section owns the checksum.** In the EV-0 registry one core section owns
   `manifest_hash` and the other hash-strip fields. An extension section cannot claim them.

## Open V1 findings the plan must answer (Codex round 2)

| # | Finding | Required answer |
|---|---|---|
| 10 | The registry forbids every hash-strip field, and `manifest_hash` is one and is required (`C:src/decoy/cli/evidence.py:95`, `:123`) | choice 4, with cells: old manifests still need and verify the checksum; deleting its registration fails the guard; an extension that claims it is refused |
| 11 | No check can give `PASS` for the round trip; the catalog name `cli-run/v1` fails the validator (`E:src/decoy_engine/signed_evidence/_catalog.py:146`) | choice 2; name the exact check, subject, coverage and completion facts; catalog id `cli-run`, version `v1`; cells: full coverage gives exit 0, incomplete coverage gives exit 4 |
| 12 | A new bundle writer overlaps `DeliverySink.deliver` and `DeliveryStage.deliver`, which own the vault-before-output rule, the pointer and interrupt handling | choice 3; say what happens to configured target paths, `--vault` and `LATEST`; inject a signing failure and an expectations-write failure and check the state at every destination |
| 9 | The lane table put the signed round trip before its verifier | choice 1 fixes the order |

## Also carry

- Dennis round 1 H7 (one publish owner) and H8 (`_FIELDS` built from the registry; `key_id`
  checked against `signature_key_id`).
- One owner-only file helper in `C:src/decoy/_private_file.py` for the mask secret and the
  signing key. No private key file in either repo; tests make keys at run time.
- The crypto inventory (CI-E1, CI-C1) runs last: census of crypto imports in `src/` only; label
  rows from `DERIVATION_LABELS`.
- 1.2a records `params` and `params_fingerprint` in the run result only. The manifest gets them
  here: extend the engine `EvidencePayload` (`E:src/decoy_engine/records/_payloads.py:126`, it
  forbids extra fields) and its export rules in an engine slice, release it, then add the CLI
  section. A default run must still store, read and export both library records.
- Owner questions Q12 (signing needs a configured post-scan) and Q13 (owner-only PEM key in 1.2).

Depends on: nothing in 1.2a. Size: about 8 slices (EV-0, two verifier, three producer, two
inventory), plus the producer-facts slice.
