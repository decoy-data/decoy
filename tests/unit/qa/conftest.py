"""Make the repository root importable so tests can `import scripts.qa...`.

`scripts/` is not a package the wheel ships and `pythonpath` only lists `src`, so the QA tooling is
imported by its path from the repository root, the same way `python -m scripts.qa.matrix.plan` runs it.
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


import pytest  # noqa: E402


@pytest.fixture(autouse=True)
def _private_node_lock(tmp_path_factory, monkeypatch):
    """Keep the per-user node lock out of the real home folder."""
    from scripts.qa.sandbox import capacity

    monkeypatch.setattr(capacity, "NODE_LOCK_DIR", tmp_path_factory.mktemp("node-lock"))


@pytest.fixture(autouse=True)
def _agent_token(monkeypatch):
    """The findings command line reads the checked token file; tests give it a fixed value."""
    from scripts.qa import findings_cli

    monkeypatch.setattr(findings_cli, "_agent_token", lambda: "tok-cli-test")
