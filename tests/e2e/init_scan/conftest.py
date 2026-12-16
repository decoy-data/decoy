"""Fixtures and column readers shared by the shared-key scaffold tests (INIT-FK-KEYS C1a)."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import pytest
import yaml

_STATEMENT = re.compile(r"^\s+(?P<name>'[^']*'|\S+)(?: as \S+)? : (?P<body>.*)$")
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


def _comment_block(lines: list[str], index: int) -> str:
    """The comment lines directly above `lines[index]` as one text, markers removed.

    A YAML note wraps over several lines (`_columns.wrap_review_comment`), so a check reads the
    whole block, which starts with `REVIEW: `.
    """
    block: list[str] = []
    i = index - 1
    while i >= 0 and lines[i].lstrip().startswith("#"):
        block.append(re.sub(r"^\s*#\s*", "", lines[i]).strip())
        i -= 1
    return " ".join(reversed(block))


def decoy_columns(text: str) -> dict[tuple[str, str], tuple[str, str]]:
    """(table, column) -> (statement line, whole comment block above it) for `.decoy` text."""
    out: dict[tuple[str, str], tuple[str, str]] = {}
    lines = text.splitlines()
    table = ""
    for i, line in enumerate(lines):
        head = _TABLE.match(line)
        if head:
            table = head["table"]
            continue
        found = _STATEMENT.match(line)
        if table and found and not line.lstrip().startswith("#"):
            out[(table, found["name"].strip("'"))] = (line.strip(), _comment_block(lines, i))
    return out


def yaml_columns(text: str) -> dict[tuple[str, str], tuple[dict[str, Any], str]]:
    """(table, column) -> (whole column mapping, whole comment block above it) for YAML text."""
    out: dict[tuple[str, str], tuple[dict[str, Any], str]] = {}
    doc = yaml.safe_load(text)
    lines = text.splitlines()
    for table in doc["tables"]:
        start = next(i for i, ln in enumerate(lines) if ln == f"  - name: {table['name']}")
        for column in table["columns"]:
            at = next(
                i
                for i in range(start, len(lines))
                if lines[i].strip() == f"- name: {column['name']}"
            )
            out[(table["name"], column["name"])] = (column, _comment_block(lines, at))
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
    """Remove the `?` that ends a `.decoy` statement line, as a reviewer does. Text of any other
    kind has no such marks and comes back unchanged."""
    return (
        "\n".join(
            line if line.lstrip().startswith("#") else re.sub(r" \?$", "", line)
            for line in text.splitlines()
        )
        + "\n"
    )


def columns_of(kind: str, text: str) -> dict[tuple[str, str], tuple[Any, str]]:
    """The columns of a scaffold of `kind` (`decoy` or `yaml`)."""
    return decoy_columns(text) if kind == "decoy" else yaml_columns(text)
