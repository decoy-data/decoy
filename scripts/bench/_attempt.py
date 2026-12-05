"""One benchmark attempt: start marker, invocations, result read, records (PERF-GUIDE S2c).

Not shipped in the wheel. An attempt is one cell key (campaign, scenario, size, class, host). It
runs `decoy validate` once, one untimed warmup, then the timed invocations, each in its own new
folder under the scratch root. The write order is the contract the publisher reads:

1. `started.json`, created with the cell folder (an exclusive create: a second start is refused).
2. `commands.txt`, before the first command runs.
3. `attempt.json`, last. It is the completion marker; `started.json` without it means interrupted.

Delivered paths and rows follow binding B16. The result document is read through the engine's
public `RunResultRead`. Each expected table must be `delivered` with a non-null `output` that
resolves inside `--out-dir` to a file; rows come from the harness's own count of that file, never
from `rows_out`. Records hold counts, times, digests and check ids only. No child output, source
value or key reaches them, because every reason below is fixed text.
"""

from __future__ import annotations

import json
import re
import secrets
import shutil
import subprocess
from collections.abc import Callable, Iterator, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

from scripts.bench import _limits, _supervise, fixtures, scenarios
from scripts.qa import io as qa_io

RECORD_SCHEMA = 1
STARTED, COMMANDS, ATTEMPT = "started.json", "commands.txt", "attempt.json"
OK, REFUSED, TIMEOUT, NOT_MEASURED, FAILED = "ok", "refused", "timeout", "not_measured", "failed"
UNUSABLE = "result unusable"

ResourceCheck = Callable[[Mapping[str, object]], list[str]]
IdentityCheck = Callable[[str, str], bool]  # (cli_version, engine_version) -> accepted
FACT_KEYS = frozenset({"config_sha256", "subset_digest"})
_HEX64 = re.compile(r"[0-9a-f]{64}")


@dataclass(frozen=True)
class AttemptContext:
    """What a guard may know about the invocation it checks. Built by `run_attempt` per run.

    `seen_ids` holds the invocation ids of every earlier invocation in this attempt, warmup
    included. `identity` is None in provisional mode; the release entry (S3a-2) sets it.
    """

    scenario: str
    rows: int  # rows per fixture table (the generated count for GENERATE)
    fixture_dir: Path
    pipeline: Path  # the rendered pipeline file this attempt runs
    seen_ids: tuple[str, ...] = ()
    identity: IdentityCheck | None = None


@dataclass(frozen=True)
class GuardOutcome:
    """One guard result: a pass or fail per check id, and the allowlisted facts it computed."""

    checks: Mapping[str, bool]
    facts: Mapping[str, str] = field(default_factory=dict)


GuardCheck = Callable[[Path, AttemptContext], GuardOutcome]


class AttemptRefused(RuntimeError):
    """The attempt must not start or continue. The text is fixed, never a value."""


class ResultUnusable(ValueError):
    """The result document or a delivered file is unusable."""


class CleanupFailed(AttemptRefused):
    """Output or scratch could not be removed, so no completion record is written."""


def _remove(path: Path) -> bool:
    """Remove a tree; False when something is left behind."""
    try:
        shutil.rmtree(path)
    except FileNotFoundError:
        return True
    except OSError:
        return False
    return not path.exists()


def current_commit() -> str:
    """The checkout's commit for `started.json`; "unknown" outside a git checkout."""
    done = subprocess.run(["git", "rev-parse", "HEAD"], capture_output=True, text=True)
    return done.stdout.strip() if done.returncode == 0 else "unknown"


def _write_json(path: Path, doc: Mapping[str, object]) -> None:
    qa_io.publish_private_once(path, (json.dumps(doc, indent=2, sort_keys=True) + "\n").encode())


def cell_folder(root: Path, key: Mapping[str, str]) -> Path:
    """`<campaign>/<scenario>/<size>/<class>/<host>` under the records root."""
    return root.joinpath(*(key[k] for k in ("campaign", "scenario", "size", "cls", "host")))


def start_attempt(
    root: Path, key: Mapping[str, str], *, commit: str, now: datetime | None = None
) -> Path:
    """Create the cell folder exclusively and write `started.json`; refuse a second attempt."""
    folder = cell_folder(root, key)
    folder.parent.mkdir(parents=True, exist_ok=True)
    try:
        folder.mkdir(mode=0o700)
    except FileExistsError:
        raise AttemptRefused("one attempt per cell key; a retry needs a new campaign") from None
    stamp = (now or datetime.now(timezone.utc)).strftime("%Y-%m-%dT%H:%M:%SZ")
    _write_json(folder / STARTED, {"schema": RECORD_SCHEMA, "started": stamp, "commit": commit})
    return folder


# --- result and delivered files (B16) ----------------------------------------------------------


def _read_document(path: Path) -> dict:
    from decoy_engine.run_result import RunResultRead

    try:
        read = RunResultRead.model_validate(json.loads(path.read_text()))
        return read.model_dump(mode="json", by_alias=True)
    except (OSError, ValueError):
        raise ResultUnusable(UNUSABLE) from None


def read_result(path: Path, out_dir: Path, expected: Sequence[str]) -> dict:
    """The facts of one run result, or `ResultUnusable`. Delivered rows are counted here."""
    import pyarrow as pa
    import pyarrow.parquet as pq

    doc = _read_document(path)
    if doc.get("exit_code") != 0 or doc.get("status") != "succeeded":
        raise ResultUnusable(UNUSABLE)
    by_name = {t.get("name"): t for t in doc.get("tables", ())}
    base = out_dir.resolve()
    delivered: dict[str, dict[str, int]] = {}
    for name in expected:
        delivery = (by_name.get(name) or {}).get("delivery") or {}
        output = delivery.get("output")
        if delivery.get("state") != "delivered" or not isinstance(output, str):
            raise ResultUnusable(UNUSABLE)
        target = (base / output).resolve()
        if not target.is_relative_to(base) or not target.is_file():
            raise ResultUnusable(UNUSABLE)
        try:
            rows = pq.ParquetFile(target).metadata.num_rows
        except (OSError, pa.ArrowException):
            raise ResultUnusable(UNUSABLE) from None
        delivered[name] = {"rows": rows, "bytes": target.stat().st_size}
    producer = doc.get("producer") or {}
    return {
        "invocation_id": doc.get("invocation_id"),
        "cli_version": producer.get("cli_version"),
        "engine_version": producer.get("engine_version"),
        "route": doc.get("route"),
        "delivered": delivered,
    }


# --- one invocation ----------------------------------------------------------------------------


def _outcome(command: str, run: _supervise.Supervised) -> tuple[str, str | None]:
    """(state, reason) of a finished process. Exit 0 gives (OK, None)."""
    kind = _supervise.classify(run)
    if kind == _supervise.OK:
        return OK, None
    if kind == _supervise.REFUSED:
        codes = _supervise.default_capacity_codes()
        return REFUSED, _supervise.capacity_code(command, run.stdout, codes)
    if kind == _supervise.TIMEOUT:
        return TIMEOUT, "did not finish in 2 h"
    if kind == _supervise.SIGNAL:
        return NOT_MEASURED, f"killed by signal {run.signal} (cause not confirmed)"
    if kind == _supervise.RUNTIME:
        return NOT_MEASURED, "runtime error"
    if (
        run.returncode == _supervise.EXIT_USAGE
    ):  # e.g. the CLI refuses to start without its native companion
        return NOT_MEASURED, "refused to start (usage error)"
    return NOT_MEASURED, "unknown exit"


def _resources(stdout: str) -> Mapping[str, object]:
    try:
        payload = json.loads(stdout)
    except ValueError:
        return {}
    resources = payload.get("resources") if isinstance(payload, dict) else None
    return resources if isinstance(resources, dict) else {}


def run_arguments(scenario_id: str, pipeline: Path) -> list[str]:
    """The `decoy run` arguments after the launcher. Output goes to `--out-dir out` (kind A)."""
    args = ["--no-update-check", "run", str(pipeline), "--json", "--result", "result.json"]
    args += ["--out-dir", "out"]
    if scenarios.SCENARIOS[scenario_id].mode == "generate":
        args += ["--mode", "generate"]
    return args


def run_invocation(
    kind: str,
    folder: Path,
    command: Sequence[str],
    env: Mapping[str, str],
    expected: Sequence[str],
    *,
    timeout_s: float,
    check: GuardCheck,
    context: AttemptContext,
    resource_check: ResourceCheck | None = None,
) -> dict:
    """Run `command` in `folder`, then read it outside the timer. The record holds no output."""
    if (folder / "result.json").exists():
        raise AttemptRefused("result path exists before spawn")
    run = _supervise.supervise(command, env=env, cwd=folder, timeout_s=timeout_s)
    state, reason = _outcome("run", run)
    record: dict = {
        "kind": kind,
        "wall_ns": run.wall_ns,
        "peak_rss_bytes": run.peak_rss_bytes,
        "missed_samples": run.missed_samples,
        "state": state,
        "reason": reason,
    }
    if state != OK:
        return record
    try:
        record.update(read_result(folder / "result.json", folder / "out", expected))
    except ResultUnusable as problem:
        return {**record, "state": NOT_MEASURED, "reason": str(problem)}
    failed = resource_check(_resources(run.stdout)) if resource_check else []
    if failed:
        return {**record, "state": NOT_MEASURED, "reason": "class check: " + ", ".join(failed)}
    return _apply_guard(record, check, folder, context)


def _apply_guard(record: dict, check: GuardCheck, folder: Path, context: AttemptContext) -> dict:
    """Run the guard and fail closed: every required id must be present and True."""
    try:
        outcome = check(folder, context)
        checks = dict(outcome.checks)
        facts = dict(outcome.facts)
    except Exception:  # fixed text only: the message may hold a source value
        return {**record, "state": NOT_MEASURED, "reason": "guard failed: guard"}
    if not _facts_allowed(facts):
        return {**record, "state": NOT_MEASURED, "reason": "guard failed: facts"}
    record["checks"], record["facts"] = checks, facts
    for name in scenarios.REQUIRED_CHECKS[context.scenario]:
        if name not in checks:
            return {**record, "state": NOT_MEASURED, "reason": f"required check {name} missing"}
        if checks[name] is not True:
            return {**record, "state": NOT_MEASURED, "reason": f"guard failed: {name}"}
    bad = next((name for name, passed in checks.items() if passed is not True), None)
    if bad is not None:
        return {**record, "state": NOT_MEASURED, "reason": f"guard failed: {bad}"}
    return record


def _facts_allowed(facts: Mapping[object, object]) -> bool:
    return all(
        key in FACT_KEYS and isinstance(value, str) and _HEX64.fullmatch(value) is not None
        for key, value in facts.items()
    )


# --- one attempt -------------------------------------------------------------------------------


def _preflight(
    key: Mapping[str, str],
    fixture_dir: Path,
    scratch: Path,
    rows: int,
    class_failures: Sequence[str],
    expected_sha256: Mapping[str, str] | None = None,
) -> str | None:
    """A refusal reason before any timing, or None. Fixed text: no path or value."""
    if class_failures:
        return "class check: " + ", ".join(class_failures)
    scenario = scenarios.SCENARIOS[key["scenario"]]
    try:
        if scenario.tables:
            pins = fixtures.fixture_pins()
            fixtures.verify_fixture(
                fixture_dir,
                pins,
                tables=scenario.tables,
                rows=rows,
                expected_sha256=dict(expected_sha256) if expected_sha256 is not None else None,
            )
        budget = scenarios.disk_budget(key["scenario"], rows)
        fixtures.check_disk(
            [
                fixtures.DiskNeed(scratch, budget["output"]),
                fixtures.DiskNeed(scratch, budget["check_temp"]),  # the checks' DuckDB spill
            ]
        )
    except fixtures.DiskShort:
        return "disk short"
    except fixtures.FixtureError:
        return "fixture differs from its pins"
    return None


@dataclass(frozen=True)
class Prepared:
    """A set-up attempt: the child env, the rendered pipeline and the two commands.

    `refusal` is the fixed preflight reason, or None when the attempt may run.
    """

    scratch: Path
    fixture_dir: Path
    env: Mapping[str, str]
    pipeline: Path
    validate: list[str]
    run: list[str]
    refusal: str | None


@contextmanager
def prepared_attempt(
    key: Mapping[str, str],
    *,
    fixture_dir: Path,
    scratch: Path,
    launcher: Sequence[str],
    rows: int,
    class_failures: Sequence[str] = (),
    expected_sha256: Mapping[str, str] | None = None,
    base_env: Mapping[str, str] | None = None,
    mask_key: str | None = None,
) -> Iterator[Prepared]:
    """Fresh home, child env, per-run mask key, rendered pipeline and preflight, in one place.

    `run_attempt` and `calibrate.py` both start here, so the lifecycle exists once. `scratch` must
    not exist; only scratch this call made is removed, on every exit path, and a removal that
    leaves something behind raises `CleanupFailed` (unless another exception is already leaving).
    The mask key is made per call, lives in memory and reaches the child through one env var.
    """
    fixture_dir = fixture_dir.resolve()  # the child runs from scratch, so a relative path breaks
    created = False
    try:
        home = _limits.fresh_home(scratch)
        created = True
        key_hex = mask_key or secrets.token_hex(scenarios.KEY_BYTES)
        env = _limits.child_env(home, base=base_env, mask_key=key_hex)
        pipeline = scratch / "pipeline.decoy"
        text = scenarios.render_pipeline(key["scenario"], src=fixture_dir, out=Path("."), rows=rows)
        pipeline.write_text(text)
        refusal = _preflight(key, fixture_dir, scratch, rows, class_failures, expected_sha256)
        yield Prepared(
            scratch,
            fixture_dir,
            env,
            pipeline,
            [*launcher, "--no-update-check", "validate", str(pipeline), "--json"],
            [*launcher, *run_arguments(key["scenario"], pipeline)],
            refusal,
        )
    finally:
        cleaned = _remove(scratch) if created else True
    if not cleaned:
        raise CleanupFailed("cleanup failed")


def validate_pipeline(ready: Prepared, timeout_s: float) -> tuple[str, str | None]:
    """Run `decoy validate` once. (OK, None) or (FAILED or another state, fixed reason)."""
    checked = _supervise.supervise(
        ready.validate, env=ready.env, cwd=ready.scratch, timeout_s=timeout_s
    )
    state, reason = _outcome("validate", checked)
    return (FAILED if state == NOT_MEASURED else state), reason


def run_attempt(
    root: Path,
    key: Mapping[str, str],
    *,
    fixture_dir: Path,
    scratch: Path,
    launcher: Sequence[str],
    commit: str,
    provisional: bool,
    rows: int,
    host_facts: Mapping[str, object] | None = None,
    class_failures: Sequence[str] = (),
    check: GuardCheck,
    resource_check: ResourceCheck | None = None,
    identity: IdentityCheck | None = None,
    release: Mapping[str, str] | None = None,
    expected_sha256: Mapping[str, str] | None = None,
    timed_runs: int = scenarios.TIMED_RUNS,
    timeout_s: float = scenarios.TIMEOUT_SECONDS,
    base_env: Mapping[str, str] | None = None,
    mask_key: str | None = None,
) -> dict:
    """Run one cell key start to finish and write its records; returns the `attempt.json` data.

    `scratch` must not exist; it is removed on every exit path. `class_failures` come from the
    class check (S2b): any of them refuses the attempt before timing.

    Release mode (S3a-2) passes `identity` (checked per result by the guard), `release` (the
    candidate block written to the record) and `expected_sha256` (the campaign's digest per fixture
    file name, checked in preflight). Provisional mode leaves all three out.
    """
    scenario = scenarios.SCENARIOS[key["scenario"]]
    folder = start_attempt(root, key, commit=commit)
    invocations: list[dict] = []
    inputs: list[dict] = []
    state, reason = OK, None
    with prepared_attempt(
        key,
        fixture_dir=fixture_dir,
        scratch=scratch,
        launcher=launcher,
        rows=rows,
        class_failures=class_failures,
        expected_sha256=expected_sha256,
        base_env=base_env,
        mask_key=mask_key,
    ) as ready:
        if ready.refusal is not None:
            state, reason = REFUSED, ready.refusal
        else:
            if scenario.tables:
                inputs = fixtures.describe_inputs(ready.fixture_dir, scenario.tables)
            lines = "\n".join(" ".join(c) for c in (ready.validate, ready.run)) + "\n"
            qa_io.publish_private_once(folder / COMMANDS, lines.encode())
            state, reason = validate_pipeline(ready, timeout_s)
        for number, kind in enumerate(["warmup", *["timed"] * timed_runs]):
            if state != OK:
                break
            inv = ready.scratch / f"inv-{number}"
            (inv / "out").mkdir(parents=True)
            seen = tuple(r["invocation_id"] for r in invocations if r.get("invocation_id"))
            context = AttemptContext(
                key["scenario"], rows, ready.fixture_dir, ready.pipeline,
                seen_ids=seen, identity=identity,
            )  # fmt: skip
            record = run_invocation(
                kind, inv, ready.run, ready.env, scenario.delivered,
                timeout_s=timeout_s, resource_check=resource_check, check=check, context=context,
            )  # fmt: skip
            invocations.append(record)
            if not _remove(inv / "out"):  # the output is not evidence and must not stay
                raise CleanupFailed("cleanup failed")
            state, reason = record["state"], record["reason"]
    doc = {
        "schema": RECORD_SCHEMA,
        "provisional": provisional,
        "cell": {**key, "rows": rows},
        "host": dict(host_facts or {}),
        "input": inputs,
        "pipeline_sha256": scenarios.pipeline_sha256(key["scenario"]),
        "release": dict(release) if release is not None else None,
        "state": state,
        "reason": reason,
        "invocations": invocations,
    }
    _write_json(folder / ATTEMPT, doc)
    return doc
