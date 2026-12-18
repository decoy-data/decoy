"""A file that builds a keyed template and runs it must also pass `--mask-secret`.

A keyed template (hipaa, pci, gdpr) refuses a bare `decoy run`, so a smoke step, runbook or help
text that copies one and runs it would fail on a clean machine. The keyed set comes from the
engine's own classifier, so a template that becomes keyed is covered with no edit here.
"""

from __future__ import annotations

import re
from pathlib import Path

import yaml

from decoy import _mask_secret_guidance
from decoy.templates import get_template, list_templates

ROOT = Path(__file__).resolve().parents[3]
SCANNED = (
    ".github/workflows",
    "docs/release",
    "packaging_tools",
    "scripts",
    "README.md",
    "src/decoy/cli/explain.py",
    "src/decoy/cli/topics",
)
_SUFFIXES = {".md", ".yml", ".yaml", ".py", ".sh", ".ps1"}


def keyed_templates() -> set[str]:
    return {
        t.name
        for t in list_templates()
        if _mask_secret_guidance.config_is_keyed(yaml.safe_load(get_template(t.name).body))
    }


def problem(text: str, keyed: set[str]) -> list[str]:
    """The keyed templates `text` builds while it runs a pipeline that names no secret: neither
    `--mask-secret` nor the `DECOY_MASK_SECRET` variable the scaffold declares."""
    names = {m.group(2) for m in re.finditer(r"(show template|--preset)[ =]+([\w-]+)", text)}
    runs = re.search(r"\bdecoy(?:\.exe)?\s+run\b|\"run\"", text) is not None
    named = "--mask-secret" in text or "DECOY_MASK_SECRET" in text
    return sorted(names & keyed) if runs and not named else []


def _files() -> list[Path]:
    paths: list[Path] = []
    for rel in SCANNED:
        base = ROOT / rel
        paths += sorted(base.rglob("*")) if base.is_dir() else [base]
    return [p for p in paths if p.is_file() and p.suffix in _SUFFIXES]


def test_no_file_runs_a_keyed_template_without_a_mask_secret() -> None:
    keyed = keyed_templates()
    assert keyed >= {"hipaa", "pci", "gdpr"}
    bad = {p.relative_to(ROOT).as_posix(): problem(p.read_text("utf-8"), keyed) for p in _files()}
    assert {k: v for k, v in bad.items() if v} == {}


def test_the_sentry_flags_a_planted_keyed_run() -> None:
    keyed = keyed_templates()
    planted = "decoy show template hipaa --yaml > p.yaml\ndecoy run p.yaml\n"
    assert problem(planted, keyed) == ["hipaa"]
    assert problem(planted + "--mask-secret env:X\n", keyed) == []
    assert problem("export DECOY_MASK_SECRET=x\n" + planted, keyed) == []
    assert problem("decoy show template minimal --yaml\ndecoy run p.yaml\n", keyed) == []
