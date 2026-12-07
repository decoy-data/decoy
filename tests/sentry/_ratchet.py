"""Shared shrink-only ratchet logic for sentry baselines (stdlib plus tomllib).

A baseline is a JSON file ``{"sentry_id", "created_in", "entries": {key: {"reason"}}}``
under ``tests/sentry/baselines/``. ``scripts/dev/sentry_registry.toml`` binds each sentry id to
exactly one baseline path. ``check`` compares the working tree with a base commit and returns
findings; an empty list means the ratchet holds. An entry that carries a numeric ceiling
(``max``, ``count`` or ``sites``, each on its own) may keep or lower it, never raise or drop it (see
``max_raised``); one that carries a ``min`` may keep or raise it, never lower or drop it (see
``min_lowered``). An owner-approved raise or lowering names the key in an ``approved_growth`` row
that is new in the diff. The keys of a ``GUARD_KEYS`` baseline are guards: dropping one needs the
same approval (see ``ratchet/_bounds.py``). Messages carry ids, paths and keys only. ``load_allowlist`` is the one reader a
sentry uses for its allowlist: the registered baseline JSON, which is the only copy.

Growth has one recorded path: a registry row may list ``approved_growth`` entries, each an exact
key and a dated owner decision ``owner YYYY-MM-DD <text>``. Ported from decoy-engine
``tests/sentry/_ratchet.py`` (``DECISION``, ``parse_approvals`` and the stale-row check) and its
``scripts/dev/sentry_registry.toml`` rows. A listed key may be added; a pattern, a bad decision, or
a key the baseline does not hold is a finding.

Ported from decoy-engine ``tests/sentry/_ratchet.py`` (X0a), plus the platform's
``created_in`` rules: every baseline names a non-empty ``created_in``, and a first inventory
must name the slice passed as ``slice_name`` when one is given.

A code move renames baseline keys without adding anything. A baseline may carry a top-level
``"moved_from": {new_key: old_key}`` map. A gained key is admitted only when the map names an
old key that was in the merge base, is gone from the head, is named once, and whose base entry
equals the new head entry exactly. An entry whose new key is already in the base is a leftover
of a merged move and is ignored. The map is top-level, not inside an entry, because other
sentries compare entries exactly.

A code split moves one counted key's hits into several files. A baseline may carry a top-level
``"split_from": {old_key: [new_key, ...]}`` map (CLI-SPLIT). The new keys are admitted only when
the old key was in the merge base and is gone from the head, every listed new key is a head entry,
each new entry equals the old one apart from its ceilings, and each ceiling the old entry held
sums across the new entries to exactly the old value, with each part in ``0..old``. A new key
named by both maps is a finding, and so is an old key consumed by both a move and a split. A
move or split must keep the part of the key after the last ``::`` (the lint rule), so one rule
cannot pay for another, and a moved entry keeps its JSON types (``1`` is not ``true``). A split whose new keys are all already in the
base is a leftover of a merged split and is ignored. Only a registry row marked ``split = true``
may carry ``split_from``: the parts of an additive count (lint-debt hits) sum across files, but
a module size does not, so one oversize ``max`` could otherwise become several.

A JSON object that repeats a key anywhere in a baseline is a finding: ``json`` would keep only the
last copy and hide the other.
"""

from __future__ import annotations

import importlib.util
import json
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from types import ModuleType
from typing import Any

if sys.version_info >= (3, 11):
    import tomllib
else:
    import tomli as tomllib

REGISTRY = "scripts/dev/sentry_registry.toml"
BASELINE_DIR = "tests/sentry/baselines"
# Numeric fields a baseline entry may carry as a count the ratchet lets only fall, each checked.
CEILING_FIELDS = ("max", "count", "sites")
# Numeric fields a baseline entry may carry as a floor the ratchet lets only rise.
FLOOR_FIELDS = ("min",)
# Baselines whose keys are guards (scalar caps and floors), not debts: a lost key loosens the
# check, a new key tightens it. They flip the growth rule (``ratchet/_bounds.py``).
GUARD_KEYS = frozenset({"sentry-limits"})


_HELPERS: dict[Path, ModuleType] = {}


def _helper(name: str) -> ModuleType:
    """``ratchet/<name>.py``, loaded by path so an extracted checker uses its own copy."""
    path = Path(__file__).resolve().parent / "ratchet" / f"{name}.py"
    if path not in _HELPERS:
        spec = importlib.util.spec_from_file_location(f"_ratchet{name}_{len(_HELPERS)}", path)
        if spec is None or spec.loader is None:
            raise ImportError(path.name)
        mod = importlib.util.module_from_spec(spec)
        sys.modules[spec.name] = mod
        spec.loader.exec_module(mod)
        _HELPERS[path] = mod
    return _HELPERS[path]


def _integrity() -> ModuleType:
    return _helper("_integrity")


def _bounds() -> ModuleType:
    return _helper("_bounds")


def _decision_ok(text: object) -> bool:
    return bool(_integrity().is_dated_owner_decision(text))


_GLOB_CHARS = frozenset("*?[]")


@dataclass(frozen=True)
class Baseline:
    sentry_id: str
    created_in: str  # as written; "" when missing or not a string
    keys: frozenset[str]
    reasons: dict[str, object]
    moved_from: object = None  # raw top-level map; validated in ``move_findings``
    split_from: object = None  # raw top-level map; validated in ``split_findings``
    duplicate_keys: tuple[str, ...] = ()  # keys repeated inside any object of the document


def parse_registry(text: str) -> tuple[dict[str, str], list[str]]:
    """Return ``{id: path}`` and findings for duplicate ids or shared paths."""
    rows = tomllib.loads(text).get("sentry", [])
    out: dict[str, str] = {}
    findings: list[str] = []
    for row in rows:
        sid, path = row.get("id", ""), row.get("baseline", "")
        if sid in out:
            findings.append(f"registry: sentry id {sid} appears twice")
        out[sid] = path
    for path in sorted(set(out.values())):
        ids = sorted(i for i, p in out.items() if p == path)
        if len(ids) > 1:
            findings.append(f"registry: two sentries ({', '.join(ids)}) share baseline {path}")
        if not _integrity().safe_path(path, BASELINE_DIR):
            findings.append(
                f"registry: baseline {path} is outside {BASELINE_DIR}/ or not a plain relative path"
            )
    return out, findings


def load_allowlist(sentry_id: str, root: Path | None = None) -> dict[str, dict[str, Any]]:
    """The entries of the baseline the registry names for ``sentry_id``: ``{key: entry}``."""
    base = root if root is not None else Path(__file__).resolve().parents[2]
    registered, _ = parse_registry((base / REGISTRY).read_text(encoding="utf-8"))
    path = registered[sentry_id]
    loaded = load_baseline(path, (base / path).read_bytes())
    if isinstance(loaded, str):
        raise ValueError(loaded)
    return {key: dict(entry) for key, entry in loaded.reasons.items()}


def parse_split_ids(text: str) -> frozenset[str]:
    """Ids of the registry rows marked ``split = true``: the rows whose ceilings add across files."""
    return frozenset(
        str(row.get("id", ""))
        for row in tomllib.loads(text).get("sentry", [])
        if row.get("split") is True
    )


def _approval_rows(
    sid: str, items: object, label: str, out: dict[str, dict[str, str]]
) -> list[str]:
    """Parse one id's ``{ key, decision }`` rows into ``out``: the one parser for both locations
    (``approved_growth`` and ``[retired_growth]``). Returns findings for bad rows."""
    findings: list[str] = []
    for item in items if isinstance(items, list) else []:
        key = item.get("key") if isinstance(item, dict) else None
        decision = item.get("decision") if isinstance(item, dict) else None
        if not isinstance(key, str) or not key:
            findings.append(f"{sid}: {label} row has no key")
        elif _GLOB_CHARS & set(key):
            findings.append(f"{sid}: {label} key {key} is a pattern; list exact keys")
        elif not _decision_ok(decision):
            findings.append(
                f"{sid}: {label} for {key} needs a decision 'owner YYYY-MM-DD <text of 10+ chars>'"
            )
        elif key in out.get(sid, {}):
            findings.append(f"{sid}: {label} key {key} appears twice")
        else:
            out.setdefault(sid, {})[key] = str(decision)
    return findings


def parse_approvals(text: str) -> tuple[dict[str, dict[str, str]], list[str]]:
    """``{sentry id: {key: decision}}`` from ``approved_growth`` rows, and findings for bad rows.

    A row is ``{ key, decision }``; the key compares exactly (no glob or prefix) and the decision
    must name a dated owner decision. Growth of a baseline passes only through a row here.
    """
    out: dict[str, dict[str, str]] = {}
    findings: list[str] = []
    for row in tomllib.loads(text).get("sentry", []):
        findings += _approval_rows(
            row.get("id", ""), row.get("approved_growth", []), "approved_growth", out
        )
    return out, findings


def parse_retired_growth(text: str) -> tuple[dict[str, dict[str, str]], list[str]]:
    """``{old id: {key: decision}}`` from the ``[retired_growth]`` table, rows as in ``approved_growth``."""
    table = tomllib.loads(text).get("retired_growth", {})
    if not isinstance(table, dict):
        return {}, ["registry: [retired_growth] must be a table of arrays of { key, decision }"]
    out: dict[str, dict[str, str]] = {}
    findings: list[str] = []
    for sid, items in sorted(table.items()):
        if not isinstance(items, list):
            findings.append(f"{sid}: retired_growth must be an array of {{ key, decision }}")
        else:
            findings += _approval_rows(sid, items, "retired_growth", out)
    return out, findings


class _Pairs(dict):  # type: ignore[type-arg]
    """A JSON object that remembers the keys the text repeated (``json`` keeps only the last)."""

    dupes: tuple[str, ...] = ()


def _pairs(items: list[tuple[str, object]]) -> _Pairs:
    out = _Pairs(items)
    names = [k for k, _ in items]
    out.dupes = tuple(sorted({k for k in names if names.count(k) > 1}))
    return out


def _repeated_keys(node: object) -> set[str]:
    """Every key that some object in the parsed document repeats."""
    found: set[str] = set()
    if isinstance(node, _Pairs):
        found.update(node.dupes)
    if isinstance(node, dict):
        for child in node.values():
            found |= _repeated_keys(child)
    elif isinstance(node, list):
        for child in node:
            found |= _repeated_keys(child)
    return found


def _entry_ok(entry: object) -> bool:
    """One baseline entry: an object whose ceiling fields are integers and whose reason is text."""
    if not isinstance(entry, dict):
        return False
    for field in (*CEILING_FIELDS, *FLOOR_FIELDS):
        value = entry.get(field)
        # Only ``count`` may be a ``bool``: a ``true`` count is a type change ``move_findings``
        # reports. A ``bool`` max, min or sites would slip past the bound comparison.
        if field in entry and (
            not isinstance(value, int) or (isinstance(value, bool) and field != "count")
        ):
            return False
    return isinstance(entry.get("reason"), str)


def load_baseline(path: str, data: bytes | str) -> Baseline | str:
    """The one reader of a baseline, for head, base and donor files alike.

    Accepts only UTF-8 JSON that is an object with a non-empty string ``created_in`` and an explicit
    ``entries`` object of entry objects. Anything else returns one fixed finding that names the
    path and carries no file content.
    """
    bad = f"{path}: baseline is not UTF-8 JSON with a created_in string and an entries object"
    try:
        text = data if isinstance(data, str) else data.decode("utf-8")
        doc = json.loads(text, object_pairs_hook=_pairs)
    except (ValueError, RecursionError):  # UnicodeDecodeError is a ValueError
        return bad
    if not isinstance(doc, dict):
        return bad
    entries, created_in = doc.get("entries"), doc.get("created_in")
    if not isinstance(entries, dict) or not all(_entry_ok(e) for e in entries.values()):
        return bad
    if not isinstance(created_in, str) or not created_in.strip():
        return bad
    return Baseline(
        str(doc.get("sentry_id", "")),
        created_in,
        frozenset(entries),
        entries,
        doc.get("moved_from"),
        doc.get("split_from"),
        tuple(sorted(_repeated_keys(doc))),
    )


def reason_findings(path: str, base: Baseline) -> list[str]:
    helper, out = _integrity(), []
    for key in sorted(base.keys):
        reason = base.reasons[key].get("reason", "")  # type: ignore[attr-defined]
        if helper.weak_reason(reason):
            out.append(
                f"{path}: reason for {key} is empty, a placeholder or under"
                f" {helper.MIN_REASON} chars"
            )
    return out


def _git_show(root: Path, ref: str, rel: str) -> bytes | None:
    res = subprocess.run(["git", "-C", str(root), "show", f"{ref}:{rel}"], capture_output=True)
    return res.stdout if res.returncode == 0 else None


def _donor_entries(
    root: Path, ref: str, paths: dict[str, str], ids: list[str]
) -> tuple[dict[str, dict[str, object]], list[str]]:
    """``{id: {key: entry}}`` of the base baselines of removed ids, and a finding per bad file.

    A baseline that is absent or outside the baseline folder gives an empty inventory, so that
    donor supplies no key and the transfer rule reports it. A file the loader rejects is a finding.
    """
    helper, out, findings = _integrity(), {}, []
    for sid in ids:
        out[sid] = {}
        if not helper.safe_path(paths[sid], BASELINE_DIR):
            continue
        data = _git_show(root, ref, paths[sid])
        if data is None:
            continue
        loaded = load_baseline(paths[sid], data)
        if isinstance(loaded, str):
            findings.append(loaded)
        else:
            out[sid] = dict(loaded.reasons)
    return out, findings


def _int_field(entry: dict[str, object], field: str) -> int | None:
    value = entry.get(field)
    return value if isinstance(value, int) and not isinstance(value, bool) else None


def max_raised(head: object, base: object) -> bool:
    """True when the ceiling of an entry rose, was dropped, or moved to another field.

    Each ceiling field (``max``, ``count``, ``sites``) the base entry holds as an integer is
    checked on its own. An entry that had a ceiling may not gain a ceiling field it did not have:
    lowering ``count`` while adding ``max`` would move the cap to the new field.
    """
    if not isinstance(base, dict):
        return False
    held = [f for f in CEILING_FIELDS if _int_field(base, f) is not None]
    if not held:
        return False
    head_entry = head if isinstance(head, dict) else {}
    if any(_int_field(head_entry, f) is not None for f in CEILING_FIELDS if f not in held):
        return True
    for field in held:
        old, new = _int_field(base, field), _int_field(head_entry, field)
        if old is not None and (new is None or new > old):
            return True
    return False


def min_lowered(head: object, base: object) -> bool:
    """True when a ``min`` the base entry holds as an integer fell or was dropped at head."""
    old = _int_field(base, "min") if isinstance(base, dict) else None
    if old is None:
        return False
    new = _int_field(head, "min") if isinstance(head, dict) else None
    return new is None or new < old


def bound_loosened(head: object, base: object) -> bool:
    """True when ``head`` loosens a ceiling or a floor its base entry carries."""
    return max_raised(head, base) or min_lowered(head, base)


def _same_json(a: object, b: object) -> bool:
    """JSON equality that keeps types apart: ``1`` is not ``true`` and ``1`` is not ``1.0``."""
    if type(a) is not type(b):
        return False
    if isinstance(a, dict) and isinstance(b, dict):
        return a.keys() == b.keys() and all(_same_json(a[k], b[k]) for k in a)
    if isinstance(a, list) and isinstance(b, list):
        return len(a) == len(b) and all(_same_json(x, y) for x, y in zip(a, b))
    return a == b


def _rule_of(key: str) -> str | None:
    """The part after the last ``::`` (a lint rule or a symbol), or None for a key without one."""
    return key.rpartition("::")[2] if "::" in key else None


def move_findings(
    path: str, head: Baseline, base: Baseline | None, gained: frozenset[str]
) -> tuple[list[str], frozenset[str]]:
    """Validate ``moved_from`` against the base; return findings and the admitted new keys."""
    raw = head.moved_from
    if raw is None:
        return [], frozenset()
    if not isinstance(raw, dict):
        return [f"{path}: moved_from is not an object"], frozenset()
    findings: list[str] = []
    admitted: set[str] = set()
    base_keys = base.keys if base is not None else frozenset()
    base_entries = base.reasons if base is not None else {}
    named_olds: dict[str, str] = {}
    for new, old in sorted(raw.items(), key=lambda kv: str(kv[0])):
        if (
            not isinstance(new, str)
            or not isinstance(old, str)
            or not new.strip()
            or not old.strip()
        ):
            findings.append(f"{path}: moved_from needs non-empty string keys and values")
            continue
        if old in named_olds:
            findings.append(f"{path}: moved_from names {old} for both {named_olds[old]} and {new}")
            continue
        named_olds[old] = new
        if new not in head.keys:
            findings.append(f"{path}: moved_from key {new} is not an entry in the head")
        elif new not in gained:
            continue  # the move already merged: the key is in the base, so it admits nothing
        elif old not in base_keys:
            findings.append(f"{path}: moved_from old key {old} was not in the merge base")
        elif old in head.keys:
            findings.append(f"{path}: moved_from old key {old} is still in the head")
        elif _rule_of(old) != _rule_of(new):
            findings.append(f"{path}: moved entry {new} changes the rule after :: of {old}")
        elif not _same_json(base_entries[old], head.reasons[new]):
            findings.append(f"{path}: moved entry {new} differs from {old} in the merge base")
        else:
            admitted.add(new)
    return findings, frozenset(admitted)


def _split_entry_finding(
    path: str, old: str, old_entry: object, news: list[str], head: Baseline
) -> str | None:
    """Why the split of ``old`` into ``news`` is refused, or None when it keeps the total."""
    held = (
        [f for f in CEILING_FIELDS if _int_field(old_entry, f) is not None]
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
            not _same_json({k: v for k, v in entry.items() if k not in CEILING_FIELDS}, rest)
            or {f for f in CEILING_FIELDS if f in entry} != set(held)
            or any(_int_field(entry, f) is None for f in held)
        ):
            return f"{path}: split entry {new} differs from {old} in the merge base"
    for new in news:
        if _rule_of(new) != _rule_of(old):
            return f"{path}: split entry {new} changes the rule after :: of {old}"
    for field in held:
        why = _split_field_finding(path, old, _int_field(old_entry, field) or 0, field, news, head)
        if why is not None:
            return why
    return None


def _split_field_finding(
    path: str, old: str, cap: int, field: str, news: list[str], head: Baseline
) -> str | None:
    """Each part of ``field`` must lie in ``0..cap`` and the parts must sum to ``cap``."""
    parts: list[int] = []
    for new in news:
        entry = head.reasons[new]
        part = _int_field(entry, field) if isinstance(entry, dict) else None
        if part is None or not 0 <= part <= cap:
            return f"{path}: split entry {new}: {field} {part} is outside 0..{cap}"
        parts.append(part)
    if sum(parts) != cap:
        return f"{path}: split of {old}: {field} sums to {sum(parts)}, the merge base holds {cap}"
    return None


def double_spend_findings(path: str, head: Baseline) -> list[str]:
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
    path: str, old: object, news: object, seen: set[str], moved: dict[str, str], head: Baseline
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
    head: Baseline,
    base: Baseline | None,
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


def _fmt(keys: frozenset[str]) -> str:
    return ", ".join(sorted(keys))


def _head_registry(root: Path, helper: ModuleType) -> tuple[str | None, list[str]]:
    """The head registry text, or ``None`` and the finding when it is unusable."""
    try:
        text = helper.open_input(helper.Side("head", root), REGISTRY)
    except helper.InputReadError:
        return None, [f"registry: {REGISTRY} cannot be read as UTF-8 text (a regular file)"]
    if text is None:
        return None, [f"registry: {REGISTRY} is missing"]
    if not text.strip():
        return None, [f"registry: {REGISTRY} is empty"]
    return text, []


def check(root: Path, base_ref: str, slice_name: str | None = None) -> tuple[list[str], list[str]]:
    """Return ``(findings, report_lines)`` for the tree at ``root`` against ``base_ref``."""
    helper = _integrity()
    sha = helper.resolve_commit(root, base_ref)
    if sha is None:
        return [f"base commit not found: {base_ref}"], []
    try:
        base_text = helper.open_input(
            helper.Side("base", root, helper.BaseTree(root, sha)), REGISTRY
        )
    except helper.BaseReadError as exc:
        return [f"cannot read {exc.what} from the {exc.side} commit"], []
    except helper.InputReadError as exc:
        return [f"cannot read {REGISTRY} from the {exc.side} commit"], []
    base_doc, base_problems = helper.validate_registry(base_text or "")
    if base_problems:
        return [f"cannot read {REGISTRY} from the base commit"], []
    reg_text, findings = _head_registry(root, helper)
    if reg_text is None:
        return findings, []
    doc, problems = helper.validate_registry(reg_text)
    if problems:
        return [f"registry: {REGISTRY} {p}" for p in problems], []
    schema, _ = helper.closed_keys(doc, helper.ROW_KEYS, helper.decision_problem)
    head, parse_findings = parse_registry(reg_text)
    findings += schema + parse_findings
    findings += helper.registry_present(len(base_doc.get("sentry", [])), len(doc.get("sentry", [])))
    bounds = _bounds()
    approvals, approval_findings = parse_approvals(reg_text)
    retired_growth, growth_findings = parse_retired_growth(reg_text)
    split_ids = parse_split_ids(reg_text)
    findings += approval_findings + growth_findings
    base_reg = parse_registry(base_text or "")[0]
    base_names = helper.table_names(base_doc)
    dec = helper.decisions(doc)
    retired = helper.fresh(dec["retired"], base_names["retired"], helper.decision_problem)
    base_all = bounds.merged(
        parse_approvals(base_text or "")[0], parse_retired_growth(base_text or "")[0]
    )
    report: list[str] = helper.new_decisions(dec, base_names, approvals, base_all)
    report += [
        f"decision retired_growth {sid} {key}: {text}"
        for sid, rows in sorted(retired_growth.items())
        for key, text in sorted(bounds.fresh(rows, base_all.get(sid, {})).items())
    ]

    on_disk = {p.relative_to(root).as_posix() for p in (root / BASELINE_DIR).glob("*.json")}
    for path in sorted(on_disk - set(head.values())):
        findings.append(f"{path}: baseline file is not registered in {REGISTRY}")

    loaded: dict[str, Baseline] = {}
    for sid, path in sorted(head.items()):
        file = root / path
        if not helper.safe_path(path, BASELINE_DIR):
            continue  # parse_registry already reported it; never open an unsafe path
        if not file.is_file():
            findings.append(f"{sid}: registry points at {path} but there is no baseline file")
            continue
        parsed = load_baseline(path, file.read_bytes())
        if isinstance(parsed, str):
            findings.append(parsed)
            continue
        loaded[sid] = head_doc = parsed
        if head_doc.sentry_id != sid:
            findings.append(
                f"{path}: sentry_id {head_doc.sentry_id!r} does not match registry id {sid}"
            )
        findings += reason_findings(path, head_doc)
        findings += [
            f"{path}: JSON key {key} is repeated inside one object"
            for key in head_doc.duplicate_keys
        ]
        if sid not in GUARD_KEYS:  # a guard's lost keys are judged by ``_bounds``
            findings += [
                f"{sid}: stale approved_growth, {key} is not in {path}"
                for key in sorted(set(approvals.get(sid, {})) - head_doc.keys)
            ]

    removed = set(base_reg) - set(head)
    # A guard id is judged only by ``bounds.retired_guards_findings``; two transfer rules would
    # disagree.
    donors, donor_findings = _donor_entries(
        root, base_ref, base_reg, sorted(removed - retired - GUARD_KEYS)
    )
    guard_olds, guard_old_findings = _donor_entries(
        root, base_ref, base_reg, sorted(removed & GUARD_KEYS)
    )
    findings += donor_findings + guard_old_findings
    successors: dict[str, dict[str, object]] = {}
    for sid, head_doc in sorted(loaded.items()):
        path = head[sid]
        report.append(f"{sid}: {len(head_doc.keys)} key(s) in {path}")
        if sid in GUARD_KEYS and sid not in base_reg:  # a fresh approval needs a key to guard
            findings += bounds.guard_findings(
                sid, path, (), head_doc.keys, approvals.get(sid, {}), {}
            )[0]
        if sid in base_reg:
            if base_reg[sid] != path:
                findings.append(f"{sid}: baseline moved from {base_reg[sid]} to {path}")
                continue
            base_data = _git_show(root, base_ref, path)
            old_doc = load_baseline(path, base_data) if base_data is not None else None
            if isinstance(old_doc, str):
                findings.append(old_doc)
                continue
            grown = head_doc.keys - (old_doc.keys if old_doc is not None else frozenset())
            if sid in GUARD_KEYS:  # a new guard key tightens the check; it is not growth
                grown = frozenset()
                lost, lost_report = bounds.guard_findings(
                    sid,
                    path,
                    old_doc.keys if old_doc is not None else (),
                    head_doc.keys,
                    approvals.get(sid, {}),
                    base_all.get(sid, {}),
                )
                findings += lost
                report += lost_report
            moved_f, admitted = move_findings(path, head_doc, old_doc, grown)
            findings += moved_f
            grown -= admitted
            split_f, split_admitted = split_findings(
                path, head_doc, old_doc, grown, sid in split_ids
            )
            findings += split_f + double_spend_findings(path, head_doc)
            grown -= split_admitted
            approved = grown & frozenset(approvals.get(sid, {}))
            report += [
                f"{sid}: approved growth {k} ({approvals[sid][k]})" for k in sorted(approved)
            ]
            grown -= approved
            if grown:
                findings.append(
                    f"{sid}: baseline gained key(s) not in the merge base: {_fmt(grown)}"
                )
            old = old_doc.reasons if old_doc is not None else {}
            loose, approved_raises = bounds.loosened_findings(
                sid,
                head_doc.reasons,
                old,
                approvals.get(sid, {}),
                base_all.get(sid, {}),
                (max_raised, min_lowered),
            )
            findings += loose
            report += approved_raises
        elif removed:
            if sid not in GUARD_KEYS:
                successors[sid] = head_doc.reasons
        else:
            # Newly registered in this diff: the one way a first inventory is admitted.
            report.append(f"{sid}: first inventory, {len(head_doc.keys)} key(s), review required")
    # Every new baseline names this slice, except one that inherited keys from a removed donor
    # (a replacement or split keeps the donor's ``created_in``), whatever else the diff retires.
    inherited = set(helper.pair_keys(donors, successors).spent.values())
    findings += [
        f"{sid}: created_in {doc_.created_in!r} is not slice {slice_name!r}"
        for sid, doc_ in sorted(loaded.items())
        if slice_name is not None
        and sid not in base_reg
        and sid not in inherited
        and doc_.created_in != slice_name
    ]
    retired_guards = removed & GUARD_KEYS
    guard_f, guard_report = bounds.retired_guards_findings(
        helper.pair_keys,
        retired_guards,
        guard_olds,
        [b.reasons for sid, b in loaded.items() if sid in GUARD_KEYS and sid not in base_reg],
        (retired_growth, base_all),
        retired,
        bound_loosened,
    )
    findings += guard_f
    report += guard_report
    findings += helper.transfer_findings(donors, successors, bound_loosened, removed)
    return findings, report
