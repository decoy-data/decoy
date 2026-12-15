"""INIT-FK-KEYS part P: `decoy init --json` counts shared and unique key columns.

AT-C9 reads only what the CLI writes from the engine's starter config: the `suggestion_counts`
keys and their order, the key column counts and `link_candidate_count`. Mutation: a CLI tuple
that lacks `shared_key` raises `KeyError` on the first shared key column, and a
`link_candidate_count` fixed at 0 fails the last assertion.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from decoy_engine.profiling import DECIDED_BY
from typer.testing import CliRunner

from decoy.__main__ import app

runner = CliRunner()


@pytest.fixture
def keyed(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("USERPROFILE", str(home))
    monkeypatch.delenv("DECOY_PROJECT", raising=False)
    work = tmp_path / "work"
    work.mkdir()
    monkeypatch.chdir(work)
    (work / "customers.csv").write_text(
        "customer_id,name\n" + "".join(f"C{i:03d},name {i}\n" for i in range(1, 31)),
        encoding="utf-8",
    )
    (work / "orders.csv").write_text(
        "order_id,customer_id,paid\n"
        + "".join(f"O{i:04d},C{i % 30 + 1:03d},{i}.5\n" for i in range(1, 61)),
        encoding="utf-8",
    )
    return work


def test_json_counts_the_shared_keys(keyed: Path) -> None:
    result = runner.invoke(
        app, ["init", "customers.csv", "orders.csv", "--has-header", "-o", "p.decoy", "--json"]
    )

    assert result.exit_code == 0, result.output + result.stderr
    doc = json.loads(result.stdout)
    counts = doc["suggestion_counts"]
    assert tuple(counts) == DECIDED_BY
    assert counts["shared_key"] == 2  # customers.customer_id and orders.customer_id
    # Engine 0.28.15 never sets `inferred_key="unique"`, so `unique_key` is 0 until the engine
    # builds that rule. The key must exist and count, which is what the CLI owns.
    assert isinstance(counts["unique_key"], int)
    assert doc["link_candidate_count"] == 1  # one group
