"""The benchmark release entry: campaign manifest and a verified install (PERF-GUIDE S3a-2).

A release attempt times only the bundle `verified_install` lays down from a signed candidate, and
only for a cell the campaign manifest lists. The manifest is read strictly (duplicate keys refused,
exact field sets) and must repeat every frozen value of `fixtures.py` and `scenarios.py`, so a
manifest cannot quietly change what is measured. Every refusal below happens before `started.json`
and carries fixed text: no path, digest or value.

Order of `run_release`: read the manifest, check the cell key, check the candidate record, enter
`verified_install`, take the launcher and bundle Python under its root, run the host class check,
run the attempt, leave the context (which removes the root).
"""

from __future__ import annotations

import argparse
import dataclasses
import hashlib
import re
import sys
import tempfile
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from packaging_tools import _verified_install as vi
from packaging_tools import candidate as cand
from scripts.bench import _attempt, _guard, _limits, fixtures, scenarios

_HEX64 = re.compile(r"[0-9a-f]{64}")
_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}")  # a path component of the records tree
FIXTURE_FILES = frozenset({"customers.parquet", "orders.parquet", "customers.csv"})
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
        if not isinstance(doc, dict) or set(doc) != TOP_FIELDS or doc["schema"] != 1:
            raise ManifestRefused("manifest_fields")
        candidate = cand.check_candidate(doc["candidate"])
        campaign = doc["campaign"]
        if not isinstance(campaign, str) or not _NAME.fullmatch(campaign):
            raise ManifestRefused("manifest_campaign")
        for name, value in frozen_values().items():
            if doc[name] != value or type(doc[name]) is not type(value):
                raise ManifestRefused(f"manifest_differs: {name}")
        if not isinstance(doc["cells"], list) or not doc["cells"]:
            raise ManifestRefused("manifest_cell")
        cells = frozenset(_cell(e) for e in doc["cells"])
        sha = doc["fixture_sha256"]
        if not isinstance(sha, dict) or not set(sha) <= set(scenarios.SIZES):
            raise ManifestRefused("manifest_digest")
        fixture_sha = {size: _digests(files) for size, files in sha.items()}
        if any(not set(files) <= FIXTURE_FILES for files in fixture_sha.values()):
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
    try:
        manifest = read_manifest(args.manifest)
    except ManifestRefused as refusal:
        return _refuse(str(refusal))
    if (scenario_id, size, args.cls, args.host) not in manifest.cells:
        return _refuse("cell is not in the manifest")
    try:
        record = cand.read_candidate(args.candidate)
    except (OSError, ValueError):
        return _refuse("candidate unreadable")
    if record != manifest.candidate:
        return _refuse("candidate differs from the manifest")
    scenario = scenarios.SCENARIOS[scenario_id]
    pinned = manifest.fixture_sha256.get(size, {})
    expected = {f"{t}.parquet": pinned.get(f"{t}.parquet") for t in scenario.tables}
    if any(digest is None for digest in expected.values()):
        return _refuse("manifest has no fixture digest for this cell")
    root = Path(tempfile.mkdtemp(prefix="decoy-bench-release-"))
    steps: dict[str, str] = {}
    install = vi.VerifiedInstall(
        dist=args.dist,
        candidate_path=args.candidate,
        pubkey_path=args.pubkey,
        target=args.target,
        root=root / "install",
    )
    install.root.mkdir()
    code = EXIT_REFUSED
    try:
        with vi.verified_install(install, steps) as ok:
            code = _attempt_in_install(args, manifest, install.root, ok, expected)
    finally:
        _remove_tree(root)
    if steps.get("cleanup") == "fail":
        print("cleanup failed: install root left", file=sys.stderr)
        return EXIT_CLEANUP
    return code


def _attempt_in_install(args, manifest: Manifest, root: Path, ok: bool, expected) -> int:
    if not ok:
        return _refuse("install failed")
    launcher = root / "bin" / "decoy"
    python = root / "home" / "current" / "python" / "bin" / "python3"
    if not (launcher.is_file() and python.is_file()):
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
        fixture = args.fixtures
        if scenarios.SCENARIOS[scenario_id].tables:
            try:
                fixture = fixtures.write_fixture(
                    args.fixtures,
                    scenarios.SCENARIOS[scenario_id].tables,
                    rows,
                    expected_sha256=expected,
                )
            except fixtures.DiskShort:
                return _refuse("disk short")
            except fixtures.FixtureError:
                return _refuse("fixture differs from its pins")
        key = {
            "campaign": manifest.campaign,
            "scenario": scenario_id,
            "size": size,
            "cls": args.cls,
            "host": args.host,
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
    import shutil

    shutil.rmtree(path, ignore_errors=True)
