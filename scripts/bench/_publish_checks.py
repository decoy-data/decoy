"""Record checks for the benchmark publisher (PERF-GUIDE S3).

Not shipped in the wheel. `timed_set` validates the whole recorded sequence of an attempt before
the publisher reduces anything: one successful warmup then the timed runs, in that order; the
candidate's identity on every invocation; one observed route over the timed runs (the full route,
before any field is projected); equal delivered rows. A reason read from a record is published
only when it matches a known shape (`safe_reason`).
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable, Mapping, Sequence
from typing import Any, get_args

from decoy_engine.run_result import NativeRoute, RunResult
from scripts.bench import _limits, scenarios

UNUSABLE = "attempt record unusable"
RUN_UNUSABLE = "timed run record unusable"
SEQUENCE = "invocation sequence is not one warmup then 5 timed runs"
IDENTITY = "invocation identity differs from the candidate"
PRE_SCAN_ABSENT = "pre-scan not in this release"
IdentityCheck = Callable[[str, str], bool]  # (cli_version, engine_version) -> accepted


_IDS = sorted(
    {n for names in scenarios.REQUIRED_CHECKS.values() for n in names} | {"guard", "facts"}
)
_ID = "(?:" + "|".join(_IDS) + ")"
_CODE = "(?:" + "|".join(sorted(_limits.CLASS_FAILURE_CODES)) + ")"
_REASON = re.compile(
    "runtime error|result unusable|unknown exit|disk short|fixture differs from its pins"
    r"|refused to start \(usage error\)|did not finish in 2 h"
    r"|killed by signal \d{1,3} \(cause not confirmed\)"
    f"|class check: {_CODE}(?:, {_CODE})*"
    f"|guard failed: {_ID}|required check {_ID} missing"
)
_PRE_SCAN_MISSING = f"required check {scenarios.PRE_SCAN_CHECK_ID} missing"
PREFLIGHT = re.compile(
    r"disk short|fixture differs from its pins|class check: .*"
)  # shapes checked by _REASON


class Unqualified(Exception):
    """One cell is not measured, with the reason to publish."""


def safe_reason(text: object, scenario: str) -> str | None:
    """`text` when it has a known shape, else None. A missing pre-scan check reads as absent."""
    if not isinstance(text, str) or _REASON.fullmatch(text) is None:
        return None
    return PRE_SCAN_ABSENT if text == _PRE_SCAN_MISSING and scenario == "MASK-SCAN" else text


def count(value: object, *, minimum: int) -> int | None:
    """An int that is not a bool and at least `minimum`, else None. NaN and floats are None."""
    return value if type(value) is int and value >= minimum else None


def timed_run(run: object, scenario: str) -> dict:
    """One timed invocation, validated: its figures, route, delivered table and checks."""
    if not isinstance(run, dict):
        raise Unqualified(RUN_UNUSABLE)
    if run.get("state") != "ok":
        raise Unqualified(safe_reason(run.get("reason"), scenario) or RUN_UNUSABLE)
    wall, peak = count(run.get("wall_ns"), minimum=1), count(run.get("peak_rss_bytes"), minimum=1)
    checks, delivered, route = run.get("checks"), run.get("delivered"), run.get("route")
    tables = scenarios.SCENARIOS[scenario].delivered
    if (
        wall is None or peak is None or not isinstance(checks, dict)
        or not isinstance(delivered, dict) or set(delivered) != set(tables)
    ):  # fmt: skip
        raise Unqualified(RUN_UNUSABLE)
    for name in scenarios.REQUIRED_CHECKS[scenario]:
        if name not in checks:
            raise Unqualified(
                safe_reason(f"required check {name} missing", scenario) or RUN_UNUSABLE
            )
    bad = next((n for n, passed in checks.items() if passed is not True), None)
    if bad is not None:
        raise Unqualified(safe_reason(f"guard failed: {bad}", scenario) or RUN_UNUSABLE)
    rows, sizes = {}, {}
    for table in tables:
        entry = delivered[table]
        if not isinstance(entry, dict):
            raise Unqualified(RUN_UNUSABLE)
        n_rows, size = count(entry.get("rows"), minimum=0), count(entry.get("bytes"), minimum=1)
        if n_rows is None or size is None:
            raise Unqualified(RUN_UNUSABLE)
        rows[table], sizes[table] = n_rows, size
    return {
        "wall": wall, "peak": peak, "route": route_view(route), "observed_route": route,
        "rows": rows, "bytes": sizes,
    }  # fmt: skip


def _words(annotation: object) -> tuple[str, ...]:
    """Every string of a `Literal`, also when it is optional."""
    found = [a for a in get_args(annotation) if a is not type(None)]
    return tuple(w for a in found for w in ((a,) if isinstance(a, str) else _words(a)))


# The words the engine writes, read from its result model, so none is copied here.
_ROUTE: Any = RunResult.model_fields["route"].annotation
_EXECUTION_MODES = _words(_ROUTE.model_fields["execution_mode"].annotation)
_NATIVE_STATES = _words(NativeRoute.model_fields["state"].annotation)
_SAFE_REF = re.compile(r"[a-z][a-z0-9_.]{0,63}")


def _one_of(value: object, allowed: Sequence[str]) -> bool:
    return value is None or (isinstance(value, str) and value in allowed)


def _flag(value: object) -> bool:
    return value is None or type(value) is bool


def route_view(route: object) -> dict | None:
    """The public part of an observed route: the four fields the page shows, each checked.

    A field the engine adds later is dropped, not copied and not refused. Raises `Unqualified`
    when a shown field has the wrong type. `None` stays `None` (no route observed).
    """
    if route is None:
        return None
    native = route.get("native") if isinstance(route, dict) else None
    reason = route.get("route_reason") if isinstance(route, dict) else None
    if (
        not isinstance(route, dict)
        or not _one_of(route.get("execution_mode"), _EXECUTION_MODES)
        or not (reason is None or (isinstance(reason, str) and _SAFE_REF.fullmatch(reason)))
        or not _flag(route.get("chunked"))
        or not (native is None or isinstance(native, dict))
        or (native is not None and not (_flag(native.get("applicable")) and _one_of(native.get("state"), _NATIVE_STATES)))
    ):  # fmt: skip
        raise Unqualified(RUN_UNUSABLE)
    view = {k: route.get(k) for k in ("execution_mode", "route_reason", "chunked")}
    view["native"] = None if native is None else {k: native.get(k) for k in ("applicable", "state")}
    return view


def timed_set(doc: Mapping[str, Any], scenario: str, identity: IdentityCheck | None) -> list[dict]:
    """The five timed runs of an attempt, after every check on the whole recorded sequence.

    `identity` is None for a provisional attempt, which has no candidate to match.
    """
    invocations = doc.get("invocations")
    if not isinstance(invocations, list) or not all(isinstance(i, dict) for i in invocations):
        raise Unqualified(UNUSABLE)
    kinds = [i.get("kind") for i in invocations]
    if kinds.count("timed") != scenarios.TIMED_RUNS:
        raise Unqualified("timed runs missing")
    if kinds != ["warmup", *["timed"] * scenarios.TIMED_RUNS]:
        raise Unqualified(SEQUENCE)  # a warmup is never one of the timed runs
    if invocations[0].get("state") != "ok":
        raise Unqualified(safe_reason(invocations[0].get("reason"), scenario) or SEQUENCE)
    ids = [i.get("invocation_id") for i in invocations]
    if any(not isinstance(n, str) or not n for n in ids) or len(set(ids)) != len(ids):
        raise Unqualified(RUN_UNUSABLE)  # a copied invocation is not another measurement
    if identity is not None:
        for run in invocations:
            cli, engine = run.get("cli_version"), run.get("engine_version")
            if not (isinstance(cli, str) and isinstance(engine, str) and identity(cli, engine)):
                raise Unqualified(IDENTITY)
    runs = [timed_run(run, scenario) for run in invocations[1:]]
    # The whole observed route, before projection: a field the page does not show still
    # separates two routes.
    if len({json.dumps(r["observed_route"], sort_keys=True) for r in runs}) != 1:
        raise Unqualified("route changed between runs")
    if len({tuple(sorted(r["rows"].items())) for r in runs}) != 1:
        raise Unqualified("delivered rows changed between runs")
    return runs
