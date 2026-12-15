"""Subset checks of one SUBSET-MASK invocation, as DuckDB queries (PERF-GUIDE S3c).

Not shipped in the wheel. The caller owns the connection, so its `memory_limit` and
`temp_directory` (under the attempt scratch) cover every query here and a 100M-row source spills
to disk instead of sitting in memory. Arguments are SQL relations such as `read_parquet('...')`.

Two results come out:

- `subset_rows`: the delivered `customers` count is `subset_parent_count(rows)`, `customer_id` is
  never null and unique, every parent is in the source, and the parent-set digest equals the
  frozen reference. `pair_set` starts from the delivered parents, so only the digest can see a
  swapped parent set.
- `pair_set`: the delivered `(order_id, customer_id)` pairs are exactly the source pairs whose
  customer was delivered (two `EXCEPT ALL` queries, both empty), and no `order_id` repeats.

The digest is the definition of `scenarios.subset_digest`, computed with HUGEINT sums so the
square sum of ids above 2^61 does not overflow. Only the hex digest leaves this module.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from typing import Any

from scripts.bench import scenarios


@dataclass(frozen=True)
class SubsetResult:
    subset_rows: bool
    pair_set: bool
    digest: str | None  # None when the delivered parent set is empty or has no usable keys


def parent_digest(con: Any, delivered_customers: str) -> str | None:
    """SHA-256 of `count,min,max,sum,sum(id*id mod p)` over `customer_id`, as in `scenarios`."""
    modulus = scenarios.SUBSET_P
    row = con.execute(
        "SELECT count(*), min(customer_id)::VARCHAR, max(customer_id)::VARCHAR, "
        "sum(customer_id::HUGEINT)::VARCHAR, "
        f"sum((customer_id::HUGEINT * customer_id::HUGEINT) % {modulus})::VARCHAR "
        f"FROM {delivered_customers}"
    ).fetchone()
    if row is None or row[0] == 0 or None in row:
        return None
    return hashlib.sha256(",".join(str(part) for part in row).encode("ascii")).hexdigest()


def _reference_ok(digest: str | None, reference: str | None, calibration: bool) -> bool:
    """Reference equality. Calibration creates the reference, so only it skips this."""
    if calibration:
        return True
    return digest is not None and reference is not None and digest == reference


def _parents_ok(con: Any, rows: int, delivered: str, source: str) -> bool:
    total, keyed, unique = con.execute(
        f"SELECT count(*), count(customer_id), count(DISTINCT customer_id) FROM {delivered}"
    ).fetchone()
    if total != scenarios.subset_parent_count(rows) or keyed != total or unique != total:
        return False
    (stranger,) = con.execute(
        f"SELECT count(*) FROM {delivered} d WHERE NOT EXISTS "
        f"(SELECT 1 FROM {source} s WHERE s.customer_id = d.customer_id)"
    ).fetchone()
    return stranger == 0


def _pair_queries(source_orders: str, delivered_orders: str, delivered_customers: str) -> list[str]:
    """Both differences must be empty, so a missing child and an extra child each show."""
    expected = (
        f"SELECT order_id, customer_id FROM {source_orders} "
        f"WHERE customer_id IN (SELECT customer_id FROM {delivered_customers})"
    )
    delivered = f"SELECT order_id, customer_id FROM {delivered_orders}"
    return [
        f"SELECT count(*) FROM ({expected} EXCEPT ALL {delivered})",
        f"SELECT count(*) FROM ({delivered} EXCEPT ALL {expected})",
    ]


def _pairs_ok(
    con: Any, source_orders: str, delivered_orders: str, delivered_customers: str
) -> bool:
    queries = _pair_queries(source_orders, delivered_orders, delivered_customers)
    if any(con.execute(query).fetchone()[0] != 0 for query in queries):
        return False
    (repeated,) = con.execute(
        f"SELECT count(*) FROM (SELECT order_id FROM {delivered_orders} "
        "GROUP BY order_id HAVING count(*) > 1)"
    ).fetchone()
    return repeated == 0


def check_subset(
    con: Any,
    *,
    rows: int,
    source_customers: str,
    source_orders: str,
    delivered_customers: str,
    delivered_orders: str,
    reference: str | None,
    calibration: bool,
) -> SubsetResult:
    """Run both checks. `reference` is the frozen digest; `calibration` skips only its equality."""
    digest = parent_digest(con, delivered_customers)
    parents = _parents_ok(con, rows, delivered_customers, source_customers)
    return SubsetResult(
        subset_rows=parents and _reference_ok(digest, reference, calibration),
        pair_set=_pairs_ok(con, source_orders, delivered_orders, delivered_customers),
        digest=digest,
    )
