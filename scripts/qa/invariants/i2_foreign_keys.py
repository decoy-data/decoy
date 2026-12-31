"""I2: each output foreign key obeys its configured orphan policy.

Keys are compared as whole tuples. A composite key can pass a per-column check and still be an
orphan: parents (A,1) and (B,2) do not contain the child (A,2), though A and 2 each exist.

Policies (`docs/cli-reference.md:897`):
- `fail`: a source orphan must be refused; a clean source must give joining children.
- `remap`: every non-null output child tuple joins an output parent tuple.
- `preserve`: a child that was an orphan stays one, a child that joined still joins.
A child tuple with any null part is not checked, as SQL treats it.
"""

from __future__ import annotations

from collections.abc import Sequence

from scripts.qa.invariants import Rows, Violation

POLICIES = ("fail", "remap", "preserve")
_NO_PARENT = object()


def _key(row: dict[str, object], columns: Sequence[str]) -> tuple[object, ...] | None:
    key = tuple(row.get(c) for c in columns)
    return None if any(v is None or v == "" for v in key) else key


def blank(value: object) -> bool:
    """A key that names nothing: no value, or text of spaces only."""
    return value is None or not str(value).strip()


def orphans(parents: Rows, children: Rows, parent_cols: Sequence[str], child_cols: Sequence[str]):
    """Row indexes of children whose complete key matches no parent."""
    have = {k for p in parents if (k := _key(p, parent_cols)) is not None}
    return [
        i
        for i, c in enumerate(children)
        if (k := _key(c, child_cols)) is not None and k not in have
    ]


def check_fk(
    policy: str,
    table: str,
    source_parents: Rows,
    source_children: Rows,
    out_parents: Rows,
    out_children: Rows,
    parent_cols: Sequence[str],
    child_cols: Sequence[str],
    *,
    refused: bool = False,
) -> list[Violation]:
    if policy not in POLICIES:
        raise ValueError(f"unknown orphan policy {policy!r}")
    src = set(orphans(source_parents, source_children, parent_cols, child_cols))
    if policy == "fail":
        if src and not refused:
            return [Violation("I2", "output-data-files", f"{table}/-/-", "not-refused")]
        if refused:
            return [] if src else [Violation("I2", "output-data-files", f"{table}/-/-", "refused")]
    elif refused:
        return [Violation("I2", "output-data-files", f"{table}/-/-", "refused")]
    out = set(orphans(out_parents, out_children, parent_cols, child_cols))
    if policy == "preserve":
        if len(source_children) != len(out_children):
            return [Violation("I2", "output-data-files", f"{table}/-/-", "row-count")]
        bad = sorted(src ^ out)
    else:  # fail with a clean source, and remap
        bad = sorted(out)
    return [
        Violation("I2", "output-data-files", f"{table}/{'+'.join(child_cols)}/{i}", "orphan")
        for i in bad
    ]


def wrong_parents(
    source_parents: Rows,
    out_parents: Rows,
    source_children: Rows,
    out_children: Rows,
    parent_cols: Sequence[str],
    child_cols: Sequence[str],
) -> list[int]:
    """Children whose key is not the masked key of their own parent, or not null when the source is.
    A key that names another real parent still joins, so `check_fk` cannot see it. Rows are matched
    by position. A child whose source key names no parent has none of its own, which is a finding
    and never the same as a child with no key."""
    masked = {
        _key(before, parent_cols): _key(after, parent_cols)
        for before, after in zip(source_parents, out_parents, strict=True)
    }
    masked[None] = None
    children = zip(source_children, out_children, strict=True)
    return [
        i
        for i, (before, after) in enumerate(children)
        if _key(after, child_cols) != masked.get(_key(before, child_cols), _NO_PARENT)
    ]


def merged_parents(source: Rows, output: Rows, columns: Sequence[str]) -> list[int]:
    """Parent rows whose masked key is null or belongs to another parent. Every child of such a row
    still has the key that its parent has, so the other two checks cannot see it."""
    owners: dict[object, object] = {}
    found = []
    for i, (before, after) in enumerate(zip(source, output, strict=True)):
        masked, own = _key(after, columns), _key(before, columns)
        if masked is None or owners.setdefault(masked, own) != own:
            found.append(i)
    return found


def unkeyed(rows: Rows, columns: Sequence[str]) -> list[int]:
    """Rows of a parent whose declared unique key is empty or held by an earlier row. Children
    that name such a key still join, so `check_fk` cannot see it."""
    seen: set[object] = set()
    found = []
    for i, row in enumerate(rows):
        key = _key(row, columns)
        if key is None or any(map(blank, key)) or key in seen:
            found.append(i)
        seen.add(key)
    return found
