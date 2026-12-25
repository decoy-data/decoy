"""Shared shrink-only ratchet logic for sentry baselines (stdlib plus tomllib).

A baseline is a JSON file ``{"sentry_id", "created_in", "entries": {key: {"reason"}}}``
under ``tests/sentry/baselines/``. ``scripts/dev/sentry_registry.toml`` binds each sentry id to
exactly one baseline path. ``check`` compares the working tree with a base commit and returns
findings; an empty list means the ratchet holds. An entry that carries a numeric ceiling
(``max``, ``count`` or ``sites``, each on its own) may keep or lower it, never raise or drop it (see
``max_raised``); one that carries a ``min`` may keep or raise it, never lower or drop it (see
``min_lowered``). An approved raise or lowering names the key in an ``approved_growth`` row
that is new in the diff. The keys of a ``GUARD_KEYS`` baseline are guards: dropping one needs the
same approval (see ``ratchet/_bounds.py``). Messages carry ids, paths and keys only. ``load_allowlist`` is the one reader a
sentry uses for its allowlist: the registered baseline JSON, which is the only copy.

Growth has one recorded path: a registry row may list ``approved_growth`` entries, each an exact
key and a dated decision ``decided YYYY-MM-DD <text>``. Ported from decoy-engine
``tests/sentry/_ratchet.py`` (``DECISION``, ``parse_approvals`` and the stale-row check) and its
``scripts/dev/sentry_registry.toml`` rows. A listed key may be added; a pattern, a bad decision, or
a key the baseline does not hold is a finding.

Ported from decoy-engine ``tests/sentry/_ratchet.py`` (X0a), plus the platform's
``created_in`` rules: every baseline names a non-empty ``created_in``, and a first inventory
must name the slice passed as ``slice_name`` when one is given.

A key that only moved is not growth. A baseline may declare a move in a top-level ``moved_from``
map or a split in ``split_from``, and a lost and a grown key of one sentry may pair by inference
when their defs and entries match and the old site is gone. The rules are in
``ratchet/_move_check.py`` (declared maps, inference wiring), ``layout/_moves.py`` (the shared
move rules) and ``ratchet/_identity.py`` (which sentry keys can move). Each admission prints a
``<id>: moved <old> -> <new> (declared or inferred; proof)`` line.

A JSON object that repeats a key anywhere in a baseline is a finding: ``json`` would keep only the
last copy and hide the other.
"""

from __future__ import annotations

import importlib.util
import json
import subprocess
import sys
import tomllib
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from types import ModuleType
from typing import Any

REGISTRY = "scripts/dev/sentry_registry.toml"
BASELINE_DIR = "tests/sentry/baselines"
# Numeric fields a baseline entry may carry as a floor the ratchet lets only rise.
FLOOR_FIELDS = ("min",)
# Baselines whose keys are guards (scalar caps and floors), not debts: a lost key loosens the
# check, a new key tightens it. They flip the growth rule (``ratchet/_bounds.py``).
GUARD_KEYS = frozenset({"sentry-limits"})


_HELPERS: dict[Path, ModuleType] = {}


def _helper(name: str, folder: str = "ratchet") -> ModuleType:
    """``<folder>/<name>.py``, loaded by path so an extracted checker uses its own copy."""
    path = Path(__file__).resolve().parent / folder / f"{name}.py"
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


def _moves_check() -> ModuleType:
    return _helper("_move_check")


# Numeric fields a baseline entry may carry as a count the ratchet lets only fall, each checked.
CEILING_FIELDS = _moves_check().CEILING_FIELDS
_int_field = _moves_check().int_field


def _decision_ok(text: object) -> bool:
    return bool(_integrity().is_dated_owner_decision(text))


def _recorded(_decision: object) -> bool:
    return True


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
    sid: str,
    items: object,
    label: str,
    out: dict[str, dict[str, str]],
    accepts: Callable[[object], bool] = _decision_ok,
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
        elif not accepts(decision):
            findings.append(
                f"{sid}: {label} for {key} needs a decision 'decided YYYY-MM-DD <text of 10+ chars>'"
            )
        elif key in out.get(sid, {}):
            findings.append(f"{sid}: {label} key {key} appears twice")
        else:
            out.setdefault(sid, {})[key] = str(decision)
    return findings


def parse_approvals(
    text: str, accepts: Callable[[object], bool] = _decision_ok
) -> tuple[dict[str, dict[str, str]], list[str]]:
    """``{sentry id: {key: decision}}`` from ``approved_growth`` rows, and findings for bad rows.

    A row is ``{ key, decision }``; the key compares exactly (no glob or prefix) and the decision
    must name a dated decision. Growth of a baseline passes only through a row here.
    """
    out: dict[str, dict[str, str]] = {}
    findings: list[str] = []
    for row in tomllib.loads(text).get("sentry", []):
        findings += _approval_rows(
            row.get("id", ""), row.get("approved_growth", []), "approved_growth", out, accepts
        )
    return out, findings


def parse_retired_growth(
    text: str, accepts: Callable[[object], bool] = _decision_ok
) -> tuple[dict[str, dict[str, str]], list[str]]:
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
            findings += _approval_rows(sid, items, "retired_growth", out, accepts)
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
        base_tree = helper.BaseTree(root, sha)
        base_text = helper.open_input(helper.Side("base", root, base_tree), REGISTRY)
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
    bounds, mc = _bounds(), _moves_check()
    approvals, approval_findings = parse_approvals(reg_text)
    retired_growth, growth_findings = parse_retired_growth(reg_text)
    split_ids = parse_split_ids(reg_text)
    findings += approval_findings + growth_findings
    base_reg = parse_registry(base_text or "")[0]
    base_names = helper.table_names(base_doc)
    dec = helper.decisions(doc)
    retired = helper.fresh(dec["retired"], base_names["retired"], helper.decision_problem)
    # A base row counts as already recorded whatever its wording: a grammar change must not turn
    # an old approval into a fresh one that could excuse new growth.
    base_all = bounds.merged(
        parse_approvals(base_text or "", _recorded)[0],
        parse_retired_growth(base_text or "", _recorded)[0],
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
            moved_f, admitted = mc.move_findings(path, head_doc, old_doc, grown)
            findings += moved_f
            report += [
                f"{sid}: moved {o} -> {n} (declared; old key gone)"
                for n, o in sorted(admitted.items())
            ]
            grown -= frozenset(admitted)
            split_f, split_admitted = mc.split_findings(
                path, head_doc, old_doc, grown, sid in split_ids
            )
            findings += split_f + mc.double_spend_findings(path, head_doc)
            grown -= split_admitted
            if grown and old_doc is not None and sid not in GUARD_KEYS:
                reserved_old, reserved_new = mc.claimed(head_doc)
                lost = {
                    k: e
                    for k, e in old_doc.reasons.items()
                    if k not in head_doc.keys and k not in reserved_old
                }
                pool = {k: head_doc.reasons[k] for k in sorted(grown - reserved_new)}
                inferred, inf_report, inf_findings = mc.infer(
                    sid, root, sha, helper, base_tree, _helper("_moves", "layout"),
                    _helper("_identity"), lost, pool,
                )  # fmt: skip
                grown -= inferred
                report += inf_report
                findings += inf_findings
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
