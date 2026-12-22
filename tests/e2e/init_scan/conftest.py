"""Fixtures and column readers shared by the shared-key scaffold tests (INIT-FK-KEYS C1a)."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import pytest
import yaml

# A column statement; `body` stops before the beside note, which is `note`.
_STATEMENT = re.compile(
    r"^\s+(?P<name>'[^']*'|\S+)(?: as \S+)?\s+: (?P<body>.*?)(?:  # (?P<note>.*))?$"
)
_YAML_ENTRY = re.compile(r"^\s+- name: (?P<name>.*?)(?:  # (?P<note>.*))?$")
_TABLE = re.compile(r"^\s*mask (?P<table>\S+) from ")


@pytest.fixture
def key_work(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """An empty working directory with a throwaway HOME, no project and no input files."""
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("USERPROFILE", str(home))
    monkeypatch.delenv("DECOY_PROJECT", raising=False)
    work = tmp_path / "work"
    work.mkdir()
    monkeypatch.chdir(work)
    return work


@pytest.fixture
def keyed(key_work: Path) -> Path:
    """customers.csv and orders.csv that share `customer_id`, and a non-key `status` column."""
    (key_work / "customers.csv").write_text(
        "customer_id,name,status\n"
        + "".join(f"C{i:03d},name {i},{'active' if i % 2 else 'closed'}\n" for i in range(1, 31)),
        encoding="utf-8",
    )
    (key_work / "orders.csv").write_text(
        "order_id,customer_id,paid,status\n"
        + "".join(
            f"O{i:04d},C{i % 30 + 1:03d},{i}.5,{'shipped' if i % 2 else 'open'}\n"
            for i in range(1, 61)
        ),
        encoding="utf-8",
    )
    return key_work


def decoy_columns(text: str) -> dict[tuple[str, str], tuple[str, str]]:
    """(table, column) -> (statement, beside note) for `.decoy` text. The statement keeps its
    ` ?` mark and drops the note; the note drops its `# `."""
    out: dict[tuple[str, str], tuple[str, str]] = {}
    table = ""
    for line in text.splitlines():
        head = _TABLE.match(line)
        if head:
            table = head["table"]
            continue
        found = _STATEMENT.match(line)
        if table and found and not line.lstrip().startswith("#"):
            note = found["note"] or ""
            statement = line.strip().removesuffix(f"  # {note}" if note else "")
            statement = re.sub(r"\s+: ", " : ", statement, count=1)  # undo the column alignment
            out[(table, found["name"].strip("'"))] = (statement, note)
    return out


def yaml_columns(text: str) -> dict[tuple[str, str], tuple[dict[str, Any], str]]:
    """(table, column) -> (whole column mapping, note on its `- name:` line) for YAML text."""
    out: dict[tuple[str, str], tuple[dict[str, Any], str]] = {}
    doc = yaml.safe_load(text)
    lines = text.splitlines()
    for table in doc["tables"]:
        start = next(i for i, ln in enumerate(lines) if ln == f"  - name: {table['name']}")
        for column in table["columns"]:
            entry = next(
                m
                for ln in lines[start:]
                if (m := _YAML_ENTRY.match(ln)) and m["name"] == column["name"]
            )
            out[(table["name"], column["name"])] = (column, entry["note"] or "")
    return out


def hashed_namespace(kind: str, entry: dict[str, Any] | str) -> str | None:
    """The `hash` namespace of one column entry from `decoy_columns` or `yaml_columns`."""
    if isinstance(entry, dict):
        assert kind == "yaml"
        return entry["namespace"] if entry["strategy"] == "hash" else None
    assert kind == "decoy"
    found = re.match(r"hash in (?:'([^']*)'|(\S+))", entry.partition(" : ")[2])
    return (found[1] or found[2]) if found else None


def clear_marks(text: str) -> str:
    """Remove the `?` that marks a `.decoy` statement line, as a reviewer does; its beside note
    stays. Text of any other kind has no such marks and comes back unchanged."""
    return (
        "\n".join(
            line if line.lstrip().startswith("#") else re.sub(r" \?(?=  # |$)", "", line)
            for line in text.splitlines()
        )
        + "\n"
    )


def columns_of(kind: str, text: str) -> dict[tuple[str, str], tuple[Any, str]]:
    """The columns of a scaffold of `kind` (`decoy` or `yaml`)."""
    return decoy_columns(text) if kind == "decoy" else yaml_columns(text)
