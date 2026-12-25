Status: proposal

# TNR-REASON-CATALOG stub: declare each reason code once

This is a stub, not a plan. It is not ready for review or for a builder. It holds the FRAME for row
TNR-REASON-CATALOG ([health group](../../roadmap/groups/health.md)) and an outline for the plan author, who turns it into a full plan in
`docs/plans/` and has that plan reviewed alone. Counts are from engine `2e1a8bd` and CLI `22d343a`
and must be measured again on fresh `main`. Source: the [structure review record](../../records/2026-12-23-structure-review-pass-2.md). Repo:
engine. Paths: `E:` is `decoy-engine/src/decoy_engine/`, `C:` is `decoy/src/decoy/`.

## FRAME

**Problem.** `E:reasons/` is 73 files and 10,598 lines. A code is typed three times: a string in
`__all__`, a constant name, and the code string passed to `_d(...)`. About half of the summaries
repeat the code, for example `RELATIONSHIP_CYCLE = _d("relationship_cycle", "Relationship cycle.")`
(`reasons/runtime/_part2.py`). Large namespaces are cut alphabetically into `_part1.py` to
`_part3.py`, whose only docstring is "Catalog of the `runtime` namespace, part 2". The cuts exist to
hold the module size cap.

**Done when.** A code is typed once. `__all__` is derived. A summary is written only when it says more than
the code. Catalog files are grouped by the feature that owns the codes.

**Boundaries.** No code, namespace, version, release marker or summary text that a user can see changes. The
registry, the record type and `reason_adapter.py` are not redesigned. No code is added or retired.

**Risk.** R2: the reason registry is an append-only, versioned public contract with its own merge
order.

**Rules to read.** dev-rules `00-universal.md`, `risk-and-exceptions.md`, `development-loop.md`, `refactoring.md`, `proportionality.md`, `reuse-first.md`, `testing.md`, `cross-cutting-concerns.md`, `api-and-compatibility.md`.

**Reuse checked.** `reasons/_registry.py` and `_catalog.py` stay as they are. Files that are already grouped by
feature (`plan/_f06.py`, `_secret_provider.py`) are the model. The registry pin tests and the
REG-RENUMBER check stay the proof.

## PLAN outline

**Approach.**

1. Tests only: dump the full registry (namespace, code, summary, version, release state) to a
   golden file. Every later step keeps it byte-equal.
2. Derive `__all__` from the declarations in one namespace. Confirm every sentry that parses the
   lists still passes or is updated to read the registry.
3. Default the summary from the code where the two match today, so the golden file does not change.
4. Regroup the `_partN.py` files by owning feature, one namespace per slice.

**Must not change.** The golden registry dump. Every import path that other packages use for a reason constant.

**Failure modes.**

- A sentry or a platform tool parses `__all__` as text. Find them before step 2.
- The derived summary differs by punctuation or case from the hand-written one. Step 3 changes a code
  only when the derived text is byte-equal.
- A regroup moves a constant and breaks an import by path. Each regroup slice keeps the namespace
  package as the only import surface.

**Acceptance tests.**

- The golden dump is byte-equal after every slice.
- The registry and release-pin tests pass with no baseline change.

**Prevention (choke point and guard).** Rule: a code is declared once, in a catalog file, and everything else is derived. Guard: a
sentry that fails on a hand-written `__all__` in a catalog module and on a `_partN.py` file name.
Mutation that must turn it red: add a `_part4.py`. To remove the cause, the module size census treats a
pure declaration table as data, with a stated ceiling, so a growing namespace is not cut by
alphabet.

**Size and placement.** Touches the catalog files under `reasons/` and their sentries. Adds no public name. Expected:
3,000 to 4,000 lines removed (estimate from the count of repeated summaries and `__all__` entries).

**Open questions for the plan.**

- Does any code have a summary that repeats the code on purpose, as frozen text?
- Does the size census allow a data-table exemption, or does that need a decision by the product owner under
  RATCHET-GROWTH?

**Still owed by the full plan.** The "Rules consulted" line, the established-solutions search, the
placement table against CODEMAP, line counts before and after for each file, and design notes.
