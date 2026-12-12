"""Moved and split baseline keys: the declared maps and the inferred moves.

A code move renames baseline keys without adding a site. A baseline may carry a top-level
``"moved_from": {new_key: old_key}`` map. A gained key is admitted only when the map names an
old key that was in the merge base, is gone from the head, is named once, and whose base entry
equals the new head entry (a ``max`` may fall). An entry whose new key is already in the base
is a leftover of a merged move and is ignored. The map is top-level, not inside an entry,
because other sentries compare entries exactly.

A code split moves one counted key's hits into several files. A baseline may carry a top-level
``"split_from": {old_key: [new_key, ...]}`` map (CLI-SPLIT). The new keys are admitted only when
the old key was in the merge base and is gone from the head, every listed new key is a head entry,
each new entry equals the old one apart from its ceilings, and each ceiling the old entry held
sums across the new entries to exactly the old value, with each part in ``0..old``. A new key
named by both maps is a finding, and so is an old key consumed by both a move and a split. A
move or split must keep the part of the key after the last ``::`` (the lint rule), so one rule
cannot pay for another, and a moved entry keeps its JSON types (``1`` is not ``true``). A split
whose new keys are all already in the base is a leftover of a merged split and is ignored. Only
a registry row marked ``split = true`` may carry ``split_from``: the parts of an additive count
(lint-debt hits) sum across files, but a module size does not, so one oversize ``max`` could
otherwise become several.

After the declarations, the keys no map claims may pair by inference (``infer``): one lost and
one grown key of the same sentry that keep their bound and one of file or qualname, with matching
entries, equal defs and the old site gone. The rules are the vendored ``layout/_moves.py``; the
key shapes are ``ratchet/_identity.py``. This file wires them to the base tree, the checkout and
git's rename list. ``tests/sentry/_ratchet.py`` loads it by path, so an extracted base checker
uses its own copy.
"""

from __future__ import annotations

import subprocess
from collections.abc import Callable, Mapping
from pathlib import Path
from types import ModuleType
from typing import Any, Protocol


class Doc(Protocol):
    """The parts of a loaded baseline this file reads (``_ratchet.Baseline`` has them)."""

    @property
    def keys(self) -> frozenset[str]: ...
    @property
    def reasons(self) -> dict[str, Any]: ...
    @property
    def moved_from(self) -> object: ...
    @property
    def split_from(self) -> object: ...


# Numeric fields a baseline entry may carry as a count the ratchet lets only fall, each checked.
CEILING_FIELDS = ("max", "count", "sites")


def int_field(entry: dict[str, object], field: str) -> int | None:
    value = entry.get(field)
    return value if isinstance(value, int) and not isinstance(value, bool) else None


def same_json(a: object, b: object) -> bool:
    """JSON equality that keeps types apart: ``1`` is not ``true`` and ``1`` is not ``1.0``."""
    if type(a) is not type(b):
        return False
    if isinstance(a, dict) and isinstance(b, dict):
        return a.keys() == b.keys() and all(same_json(a[k], b[k]) for k in a)
    if isinstance(a, list) and isinstance(b, list):
        return len(a) == len(b) and all(same_json(x, y) for x, y in zip(a, b))
    return a == b


def rule_of(key: str) -> str | None:
    """The part after the last ``::`` (a lint rule or a symbol), or None for a key without one."""
    return key.rpartition("::")[2] if "::" in key else None


def entry_kept(old: object, new: object) -> bool:
    """The moved entry equals the lost one with its JSON types; only a ``max`` may fall."""
    if not isinstance(old, dict) or not isinstance(new, dict) or old.keys() != new.keys():
        return same_json(old, new)
    for field, was in old.items():
        now = new[field]
        if (
            field == "max"
            and int_field(old, field) is not None
            and int_field(new, field) is not None
        ):
            if now > was:
                return False
        elif not same_json(was, now):
            return False
    return True


def _claim_problem(
    path: str, new: str, old: str, head: Doc, base: Doc | None, gained: frozenset[str]
) -> str | None:
    """Why the claim ``new`` from ``old`` is refused; ``""`` when the move already merged, ``None``
    when it is sound."""
    base_keys = base.keys if base is not None else frozenset()
    if new not in head.keys:
        return f"{path}: moved_from key {new} is not an entry in the head"
    if new not in gained:
        return ""  # the key is in the base, so the claim admits nothing
    if old not in base_keys:
        return f"{path}: moved_from old key {old} was not in the merge base"
    if old in head.keys:
        return f"{path}: moved_from old key {old} is still in the head"
    if rule_of(old) != rule_of(new):
        return f"{path}: moved entry {new} changes the rule after :: of {old}"
    assert base is not None
    if not entry_kept(base.reasons[old], head.reasons[new]):
        return f"{path}: moved entry {new} differs from {old} in the merge base"
    return None


def move_findings(
    path: str, head: Doc, base: Doc | None, gained: frozenset[str]
) -> tuple[list[str], dict[str, str]]:
    """Validate ``moved_from`` against the base; return findings and the admitted ``{new: old}``."""
    raw = head.moved_from
    if raw is None:
        return [], {}
    if not isinstance(raw, dict):
        return [f"{path}: moved_from is not an object"], {}
    findings: list[str] = []
    admitted: dict[str, str] = {}
    named_olds: dict[str, str] = {}
    for new, old in sorted(raw.items(), key=lambda kv: str(kv[0])):
        if (
            not isinstance(new, str)
            or not isinstance(old, str)
            or not new.strip()
            or not old.strip()
        ):
            findings.append(f"{path}: moved_from needs non-empty string keys and values")
        elif old in named_olds:
            findings.append(f"{path}: moved_from names {old} for both {named_olds[old]} and {new}")
        else:
            named_olds[old] = new
            why = _claim_problem(path, new, old, head, base, gained)
            if why is None:
                admitted[new] = old
            elif why:
                findings.append(why)
    return findings, admitted


def _split_entry_finding(
    path: str, old: str, old_entry: object, news: list[str], head: Doc
) -> str | None:
    """Why the split of ``old`` into ``news`` is refused, or None when it keeps the total."""
    held = (
        [f for f in CEILING_FIELDS if int_field(old_entry, f) is not None]
        if isinstance(old_entry, dict)
        else []
    )
    if not held:
        return f"{path}: split of {old} needs a counted entry (max, count or sites)"
    assert isinstance(old_entry, dict)
    rest = {k: v for k, v in old_entry.items() if k not in CEILING_FIELDS}
    for new in news:
        entry = head.reasons[new]
        if not isinstance(entry, dict) or (
            not same_json({k: v for k, v in entry.items() if k not in CEILING_FIELDS}, rest)
            or {f for f in CEILING_FIELDS if f in entry} != set(held)
            or any(int_field(entry, f) is None for f in held)
        ):
            return f"{path}: split entry {new} differs from {old} in the merge base"
    for new in news:
        if rule_of(new) != rule_of(old):
            return f"{path}: split entry {new} changes the rule after :: of {old}"
    for field in held:
        why = _split_field_finding(path, old, int_field(old_entry, field) or 0, field, news, head)
        if why is not None:
            return why
    return None


def _split_field_finding(
    path: str, old: str, cap: int, field: str, news: list[str], head: Doc
) -> str | None:
    """Each part of ``field`` must lie in ``0..cap`` and the parts must sum to ``cap``."""
    parts: list[int] = []
    for new in news:
        entry = head.reasons[new]
        part = int_field(entry, field) if isinstance(entry, dict) else None
        if part is None or not 0 <= part <= cap:
            return f"{path}: split entry {new}: {field} {part} is outside 0..{cap}"
        parts.append(part)
    if sum(parts) != cap:
        return f"{path}: split of {old}: {field} sums to {sum(parts)}, the merge base holds {cap}"
    return None


def double_spend_findings(path: str, head: Doc) -> list[str]:
    """An old key named by both ``moved_from`` and ``split_from``. A key named twice inside one
    map is the move check's finding (or the repeated-key finding), so it is not repeated here."""
    moved, split = head.moved_from, head.split_from
    if not isinstance(moved, dict) or not isinstance(split, dict):
        return []
    split_olds = {k for k in [*split, *getattr(split, "dupes", ())] if isinstance(k, str)}
    shared = {v for v in moved.values() if isinstance(v, str)} & split_olds
    return [
        f"{path}: old key {old} is consumed by both moved_from and split_from"
        for old in sorted(shared)
    ]


def _split_shape_finding(
    path: str, old: object, news: object, seen: set[str], moved: dict[str, str], head: Doc
) -> str | None:
    """Why one ``split_from`` group is malformed, or None; records its new keys in ``seen``."""
    if (
        not isinstance(old, str)
        or not old.strip()
        or not isinstance(news, list)
        or not news
        or not all(isinstance(n, str) and n.strip() for n in news)
    ):
        return f"{path}: split_from needs non-empty string keys and lists of keys"
    twice = sorted({n for n in news if n in seen or news.count(n) > 1})
    if twice:
        return f"{path}: split_from names {', '.join(twice)} twice"
    seen.update(news)
    both = sorted(n for n in news if n in moved)
    if both:
        return f"{path}: {', '.join(both)} is named by both moved_from and split_from"
    missing = sorted(n for n in news if n not in head.keys)
    if missing:
        return f"{path}: split_from key {', '.join(missing)} is not an entry in the head"
    return None


def split_findings(
    path: str,
    head: Doc,
    base: Doc | None,
    gained: frozenset[str],
    additive: bool = False,
) -> tuple[list[str], frozenset[str]]:
    """Validate ``split_from`` against the base; return findings and the admitted new keys.

    ``additive`` is the registry row's ``split = true``: without it no split is admitted.
    """
    raw = head.split_from
    if raw is None:
        return [], frozenset()
    if not additive:
        return [f"{path}: split_from is not allowed here, the registry row has no split = true"], (
            frozenset()
        )
    if not isinstance(raw, dict):
        return [f"{path}: split_from is not an object"], frozenset()
    findings: list[str] = []
    admitted: set[str] = set()
    base_keys = base.keys if base is not None else frozenset()
    moved = head.moved_from if isinstance(head.moved_from, dict) else {}
    seen: set[str] = set()
    for old, news in sorted(raw.items(), key=lambda kv: str(kv[0])):
        why = _split_shape_finding(path, old, news, seen, moved, head)
        if why is not None:
            findings.append(why)
            continue
        if not any(n in gained for n in news):
            continue  # the split already merged: its keys are in the base, so it admits nothing
        if old not in base_keys:
            findings.append(f"{path}: split_from old key {old} was not in the merge base")
            continue
        if old in head.keys:
            findings.append(f"{path}: split_from old key {old} is still in the head")
            continue
        assert base is not None
        why = _split_entry_finding(path, old, base.reasons[old], news, head)
        if why is not None:
            findings.append(why)
            continue
        admitted.update(news)
    return findings, frozenset(admitted)


def claimed(head: Doc) -> tuple[frozenset[str], frozenset[str]]:
    """Old and new keys the two maps name, valid or not: inference leaves them alone."""
    moved = head.moved_from if isinstance(head.moved_from, dict) else {}
    split = head.split_from if isinstance(head.split_from, dict) else {}
    olds = {v for v in moved.values() if isinstance(v, str)} | {
        k for k in split if isinstance(k, str)
    }
    news = {k for k in moved if isinstance(k, str)}
    for parts in split.values():
        news |= {n for n in parts if isinstance(n, str)} if isinstance(parts, list) else set()
    return frozenset(olds), frozenset(news)


class _Renames:
    """``{old: new}`` of the rename records of ``git diff -M`` from the base commit to the checkout.

    One diff per check, staged or not. A failed diff gives no record (so no rename proof) and
    ``failed`` is set for the caller's finding.
    """

    def __init__(self, root: Path, sha: str) -> None:
        self.root, self.sha, self.failed = root, sha, False
        self._seen: dict[str, str] | None = None

    def __call__(self) -> dict[str, str]:
        if self._seen is None:
            res = subprocess.run(
                ["git", "-C", str(self.root), "diff", "-M", "--name-status", "-z", self.sha],
                capture_output=True,
            )
            self.failed = res.returncode != 0
            self._seen = {} if self.failed else _rename_records(res.stdout.split(b"\0"))
        return self._seen


def _rename_records(raw: list[bytes]) -> dict[str, str]:
    out: dict[str, str] = {}
    i = 0
    while i < len(raw) and raw[i]:
        if raw[i].startswith(b"R") and i + 2 < len(raw):
            old, new = (raw[i + 1].decode("utf-8", "surrogateescape"),
                        raw[i + 2].decode("utf-8", "surrogateescape"))  # fmt: skip
            out[old] = new
            i += 3
        else:
            i += 2
    return out


def _path_ok(key: str) -> bool:
    parts = key.split("/")
    ok = key.endswith(".md") and "\\" not in key and "::" not in key
    return ok and all(p not in {"", ".", ".."} for p in parts)


def _file_moves(
    root: str,
    lost: dict[str, object],
    grown: dict[str, object],
    mv: ModuleType,
    renames: Callable[[], Mapping[str, str]],
    read_base: Callable[[str], str | None],
    read_head: Callable[[str], str | None],
) -> list[tuple[str, str]]:
    """A path key moved by a git rename: old path gone, same bytes at the new path, same entry."""
    found = []
    for old in sorted(lost):
        new = renames().get(root + old)
        if new is None or not new.startswith(root) or not _path_ok(old):
            continue
        key = new[len(root) :]
        if key not in grown or key == old or not _path_ok(key):
            continue
        try:
            same = (
                read_head(root + old) is None
                and (text := read_base(root + old)) is not None
                and text == read_head(new)
            )
        except mv.ReadError:
            same = False
        if same and mv.entry_match(lost[old], grown[key]):
            found.append((old, key))
    return found


def infer(
    sid: str,
    root: Path,
    sha: str,
    helper: ModuleType,
    tree: object,
    mv: ModuleType,
    ident: ModuleType,
    lost: dict[str, object],
    grown: dict[str, object],
) -> tuple[frozenset[str], list[str], list[str]]:
    """Pair ``lost`` base entries with ``grown`` head entries: ``(admitted new keys, report, findings)``.

    Source is read through ``helper.open_input``: the base from its commit tree, the head from the
    checkout, so a link or a special file is never followed. A read failure proves nothing.
    """
    shape = ident.IDENTITY.get(sid)
    file_root = ident.FILE_PATHS.get(sid)
    if (shape is None and file_root is None) or not grown:
        return frozenset(), [], []
    base_side, head_side = helper.Side("base", root, tree), helper.Side("head", root)

    def _read(side: object, path: str) -> str | None:
        try:
            return helper.open_input(side, path)
        except (helper.InputReadError, helper.BaseReadError):
            raise mv.ReadError(path) from None

    def read_base(path: str) -> str | None:
        return _read(base_side, path)

    def read_head(path: str) -> str | None:
        return _read(head_side, path)

    renames = _Renames(root, sha)
    if file_root is not None:
        pairs = _file_moves(file_root, lost, grown, mv, renames, read_base, read_head)
        findings = [f"{sid}: the rename list cannot be read from the checkout"] * renames.failed
        report = [f"{sid}: moved {o} -> {n} (inferred; git rename, same content)" for o, n in pairs]
        return frozenset(n for _, n in pairs), report, findings

    def proves(old: object, new: object) -> str | None:
        return mv.prove(old, new, shape, read_base, read_head, renames)

    moves, ties = mv.infer_moves(lost, grown, shape, renames, proves)
    findings = [f"{sid}: {t}" for t in ties]
    if renames.failed:
        findings.append(f"{sid}: the rename list cannot be read from the checkout")
    report = [f"{sid}: moved {m.old} -> {m.new} (inferred; {m.proof})" for m in moves]
    return frozenset(m.new for m in moves), report, findings
