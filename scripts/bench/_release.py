"""The benchmark release entry: campaign manifest and a verified install (PERF-GUIDE S3a-2).

A release attempt times only the bundle `verified_install` lays down from a signed candidate, and
only for a cell the campaign manifest lists. The manifest is read strictly (duplicate keys refused,
exact field sets) and must repeat every frozen value of `fixtures.py` and `scenarios.py`, so a
manifest cannot quietly change what is measured. Every refusal below happens before `started.json`
and carries fixed text: no path, digest or value.

Order of `run_release`: read the manifest, check the host is this machine and the cell key, check
the candidate record, enter `verified_install` (which owns and removes its
temporary root), compare the installer's own record with the manifest, take the launcher and bundle
Python from the install (both must resolve inside its root), run the host class check, prepare
the fixture, check the output disk of the real workdir (after the install has taken its space),
run the attempt.
"""

from __future__ import annotations

import argparse
import dataclasses
import hashlib
import re
import shutil
import socket
import sys
import tempfile
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from packaging_tools import candidate as cand
from packaging_tools import verified_install as vi
from scripts.bench import _attempt, _guard, _limits, fixtures, scenarios

_HEX64 = re.compile(r"[0-9a-f]{64}")
_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}")  # a path component of the records tree
SUBSET_SCENARIO = "SUBSET-MASK"
TOP_FIELDS = {
    "schema", "campaign", "candidate", "fixture_pins", "pipelines", "required_checks", "classes",
    "cells", "timed_runs", "timeout_s", "fixture_sha256", "subset_references",
}  # fmt: skip
CELL_FIELDS = {"scenario", "size", "class", "host"}
EXIT_REFUSED, EXIT_CLEANUP = 2, 3


class ManifestRefused(ValueError):
    """The manifest is unusable. The text is a fixed code, never a value from the file."""


@dataclass(frozen=True)
class Manifest:
    campaign: str
    candidate: dict[str, str]
    cells: frozenset[tuple[str, str, str, str]]  # (scenario, size, class, host)
    fixture_sha256: dict[str, dict[str, str]]  # size -> physical file name -> sha256
    subset_references: dict[str, str]  # SUBSET-MASK size -> digest
    sha256: str  # of the manifest file bytes


def fixture_files() -> frozenset[str]:
    """The physical fixture file names a manifest may pin: what `fixtures` writes."""
    return frozenset(fixtures.PARQUET_FILES.values())


def same_json(left: object, right: object) -> bool:
    """Equality that keeps JSON types apart (`True` is not `1`), at every depth."""
    if type(left) is not type(right):
        return False
    if isinstance(left, dict) and isinstance(right, dict):
        return left.keys() == right.keys() and all(same_json(v, right[k]) for k, v in left.items())
    if isinstance(left, list) and isinstance(right, list):
        return len(left) == len(right) and all(same_json(a, b) for a, b in zip(left, right))
    return left == right


def frozen_values() -> dict[str, Any]:
    """What a manifest must repeat, as JSON-comparable values."""
    return {
        "fixture_pins": fixtures.fixture_pins(),
        "pipelines": {name: scenarios.pipeline_sha256(name) for name in scenarios.SCENARIOS},
        "required_checks": {k: list(v) for k, v in scenarios.REQUIRED_CHECKS.items()},
        "classes": {k: dataclasses.asdict(v) for k, v in scenarios.CLASSES.items()},
        "timed_runs": scenarios.TIMED_RUNS,
        "timeout_s": scenarios.TIMEOUT_SECONDS,
    }


def _digests(value: object) -> dict[str, str]:
    if not isinstance(value, dict) or not all(
        isinstance(v, str) and _HEX64.fullmatch(v) for v in value.values()
    ):
        raise ManifestRefused("manifest_digest")
    return value


def _cell(entry: object) -> tuple[str, str, str, str]:
    if not isinstance(entry, dict) or set(entry) != CELL_FIELDS:
        raise ManifestRefused("manifest_cell")
    scenario, size, cls, host = (entry[k] for k in ("scenario", "size", "class", "host"))
    known = scenarios.SCENARIOS.get(scenario) if isinstance(scenario, str) else None
    if (
        known is None
        or size not in known.sizes
        or not isinstance(cls, str)
        or cls not in scenarios.CLASSES
        or not isinstance(host, str)
        or not _NAME.fullmatch(host)
    ):
        raise ManifestRefused("manifest_cell")
    return scenario, size, cls, host


def read_manifest(path: Path) -> Manifest:
    """The strict reader. Any difference from the frozen values refuses, with a fixed code."""
    try:
        data = path.read_bytes()
        doc = cand.strict_json(data)
        if not isinstance(doc, dict) or set(doc) != TOP_FIELDS or not same_json(doc["schema"], 1):
            raise ManifestRefused("manifest_fields")
        candidate = cand.check_candidate(doc["candidate"])
        campaign = doc["campaign"]
        if not isinstance(campaign, str) or not _NAME.fullmatch(campaign):
            raise ManifestRefused("manifest_campaign")
        for name, value in frozen_values().items():
            if not same_json(doc[name], value):
                raise ManifestRefused(f"manifest_differs: {name}")
        if not isinstance(doc["cells"], list) or not doc["cells"]:
            raise ManifestRefused("manifest_cell")
        cells = frozenset(_cell(e) for e in doc["cells"])
        sha = doc["fixture_sha256"]
        if not isinstance(sha, dict) or not set(sha) <= set(scenarios.SIZES):
            raise ManifestRefused("manifest_digest")
        fixture_sha = {size: _digests(files) for size, files in sha.items()}
        if any(not set(files) <= fixture_files() for files in fixture_sha.values()):
            raise ManifestRefused("manifest_digest")
        refs = _digests(doc["subset_references"])
        if set(refs) != {size for s, size, _, _ in cells if s == SUBSET_SCENARIO}:
            raise ManifestRefused("manifest_subset_reference")
    except ManifestRefused:
        raise
    except (OSError, ValueError, KeyError):  # includes UnicodeDecodeError and bad JSON
        raise ManifestRefused("manifest_unreadable") from None
    return Manifest(campaign, candidate, cells, fixture_sha, refs, hashlib.sha256(data).hexdigest())


def _identity(record: Mapping[str, str]):
    def accepted(cli_version: str, engine_version: str) -> bool:
        return cand.identity_matches(
            dict(record),
            cli_version=cli_version,
            engine_version=engine_version,
            sha256sums_sha256=record["sha256sums_sha256"],
        )

    return accepted


def _refuse(code: str) -> int:
    print(f"refused: {code}", file=sys.stderr)
    return EXIT_REFUSED


def run_release(args: argparse.Namespace) -> int:
    """One release attempt; returns the process exit code."""
    scenario_id, size = args.cell
    host = socket.gethostname()
    if args.host is not None and args.host != host:
        return _refuse("host is not this machine")
    try:
        manifest = read_manifest(args.manifest)
    except ManifestRefused as refusal:
        return _refuse(str(refusal))
    if (scenario_id, size, args.cls, host) not in manifest.cells:
        return _refuse("cell is not in the manifest")
    try:
        record = cand.read_candidate(args.candidate)
    except (OSError, ValueError):
        return _refuse("candidate unreadable")
    if record != manifest.candidate:
        return _refuse("candidate differs from the manifest")
    scenario = scenarios.SCENARIOS[scenario_id]
    pinned = manifest.fixture_sha256.get(size, {})
    expected = {fixtures.table_file(t): pinned.get(fixtures.table_file(t)) for t in scenario.tables}
    if any(digest is None for digest in expected.values()):
        return _refuse("manifest has no fixture digest for this cell")
    steps: dict[str, str] = {}
    # `verified_install` owns this folder from here: it removes it and records a failed
    # removal in `steps`.
    install = vi.VerifiedInstall(
        dist=args.dist,
        candidate_path=args.candidate,
        pubkey_path=args.pubkey,
        target=args.target,
        root=Path(tempfile.mkdtemp(prefix="decoy-bench-release-")),
    )
    code = EXIT_REFUSED
    with vi.verified_install(install, steps) as ok:
        code = _attempt_in_install(args, manifest, install, ok, expected, host)
    if steps.get("cleanup") == "fail":
        print("cleanup failed: install root left", file=sys.stderr)
        return EXIT_CLEANUP
    return code


def _attempt_in_install(
    args, manifest: Manifest, install: vi.VerifiedInstall, ok: bool, expected, host_name: str
) -> int:
    if not ok:
        return _refuse("install failed")
    if install.record != manifest.candidate:  # the record the installer verified, not a re-read
        return _refuse("installed candidate differs from the manifest")
    try:
        launcher, python = install.launcher(), install.bundle_python()
    except vi.StepFailed:
        return _refuse("installed launcher or bundle python missing")
    scenario_id, size = args.cell
    rows = scenarios.SIZES[size]
    machine = scenarios.CLASSES[args.cls]
    facts = _limits.read_host(sys.platform)
    failures = _limits.check_host(machine, facts)
    if failures:
        return _refuse("class check: " + ", ".join(failures))
    workdir = Path(tempfile.mkdtemp(prefix="decoy-bench-"))
    try:
        host, resource_check = _limits.class_check(machine, facts, python, workdir)
        fixture = args.fixtures.resolve()
        if scenarios.SCENARIOS[scenario_id].tables:
            try:
                fixture = fixtures.write_fixture(
                    fixture,
                    scenarios.SCENARIOS[scenario_id].tables,
                    rows,
                    expected_sha256=expected,
                )
            except fixtures.DiskShort:
                return _refuse("disk short")
            except fixtures.FixtureError:
                return _refuse("fixture differs from its pins")
        output = scenarios.disk_budget(scenario_id, rows)["output"]
        try:  # the one release-side check, last, so a shortage never spends the cell
            fixtures.check_disk([fixtures.DiskNeed(workdir / "attempt", output)])
        except fixtures.DiskShort:
            return _refuse("disk short")
        key = {
            "campaign": manifest.campaign,
            "scenario": scenario_id,
            "size": size,
            "cls": args.cls,
            "host": host_name,
        }
        try:
            doc = _attempt.run_attempt(
                args.records,
                key,
                fixture_dir=fixture,
                scratch=workdir / "attempt",
                launcher=[str(launcher)],
                commit=_attempt.current_commit(),
                provisional=False,
                rows=rows,
                host_facts=host,
                resource_check=resource_check,
                check=_guard.make_check(
                    scenario_id, subset_reference=manifest.subset_references.get(size)
                ),
                identity=_identity(manifest.candidate),
                release={
                    "cli_version": manifest.candidate["cli_version"],
                    "engine_tag": manifest.candidate["engine_tag"],
                    "sha256sums_sha256": manifest.candidate["sha256sums_sha256"],
                    "manifest_sha256": manifest.sha256,
                },
                expected_sha256=expected,
            )
        except _attempt.AttemptRefused as refusal:
            return _refuse(str(refusal))
    finally:
        _remove_tree(workdir)
    print(
        f"{scenario_id}/{size}/{args.cls}: {doc['state']}"
        + (f" ({doc['reason']})" if doc["reason"] else "")
    )
    return 0 if doc["state"] == _attempt.OK else 1


def _remove_tree(path: Path) -> None:
    shutil.rmtree(path, ignore_errors=True)
