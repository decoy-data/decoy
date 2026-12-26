"""The library records of one run, as the prod-sim tests write them."""

from __future__ import annotations

from typing import Any


def record_pair(ident: str, linked: str | None = None) -> list[dict[str, Any]]:
    """The two records of one run; `linked` is the run whose evidence the result record names."""
    link = {"rel": "evidence", "id": f"evidence-{linked or ident}"}
    return [
        {"invocation_id": ident, "kind": "evidence", "id": f"evidence-{ident}", "links": []},
        {"invocation_id": ident, "kind": "run-result", "id": f"result-{ident}", "links": [link]},
    ]
