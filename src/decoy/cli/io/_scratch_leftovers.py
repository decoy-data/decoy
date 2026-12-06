"""Count scratch folders an interrupted run left behind, without touching them.

`decoy doctor` and the start of `decoy run` import `leftover_scratch` from `decoy.cli.io`, never
from this module. The count is the engine's `eligible` figure from a preview sweep: a folder it
can prove no live process holds. Live, foreign, unproven, kept and lock-less entries are never
counted, so the notice cannot point a user at a run that is still working.

The pass is read-only on purpose. Nothing here removes a folder, and the text built from it
names no folder pattern and no delete step: a user may have a folder with a matching name that
the engine keeps because it is not empty and has no valid marker, and a pattern would send them
to delete it.
"""

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class LeftoverScratch:
    """What one preview sweep found.

    `dead` counts folders the engine proved dead. `unchecked` is true when the root could not be
    judged at all (unusable root, a strict file access policy, a root that cannot be listed), so
    `dead` says nothing.

    The temp variable that chose the root is not named: the engine does not report it, and the
    CLI may not read the environment for it (the env-reads baseline only shrinks).
    """

    dead: int = 0
    unchecked: bool = False


def leftover_scratch() -> LeftoverScratch:
    """Preview the scratch root and report; never raises for a root that cannot be checked."""
    from decoy_engine.fileaccess import FileAccessUnavailable, sweep_scratch

    try:
        report = sweep_scratch(apply=False)
    except FileAccessUnavailable:
        # Covers ScratchRootUnusable (a subclass) and a strict policy that refuses the sweep.
        return LeftoverScratch(unchecked=True)
    if report.scope_unavailable:
        return LeftoverScratch(unchecked=True)
    return LeftoverScratch(dead=report.eligible)


def doctor_row(found: LeftoverScratch) -> dict[str, str]:
    """The `scratch` row of `decoy doctor`. A soft row: it never changes the exit code."""
    if found.unchecked:
        status, note = "warn", "scratch folder could not be checked"
    elif found.dead == 0:
        status, note = "pass", "no leftover scratch"
    else:
        status, note = "warn", notice_text(found)
    return {"name": "scratch", "kind": "soft", "status": status, "note": note}


def notice_text(found: LeftoverScratch) -> str:
    """The sentence shared by the doctor row and the run-start line (no folder name in it)."""
    return (
        f"{found.dead} leftover scratch folder(s) from an interrupted run under the temp "
        "folder (TMPDIR, TEMP, TMP or the system default); they may hold source data"
    )


def run_start_line(found: LeftoverScratch) -> str | None:
    """The one line `decoy run` prints before it makes scratch, or None when there is nothing."""
    if found.unchecked or found.dead == 0:
        return None
    return (
        f"{notice_text(found)}. Run decoy doctor to see the count; "
        "see 'Leftover scratch' in docs/install.md."
    )
