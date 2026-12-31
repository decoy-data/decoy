"""I1: no original value survives where the column's strategy replaces it (plan 5.5, rev 3.3).

Cell rules run per column by the config's strategy. Text surfaces get the needles sweep
(`scripts/qa/sweep.py`), not this module. The documented exceptions come from
`docs/qa/surfaces.toml`, and `EXCEPTION_RULES` must name every one of them (a consistency test
fails otherwise), so a new exception cannot be added without a rule and a pass case.

An exact-cell check is used only where the output domain cannot overlap the input by
construction. Anywhere else a correct run can land on another row's input value, so the check
would cry wolf:
- `hash`, `tokenize`, `redact`: same-row plus exact-cell (the output equals no input cell of the
  column). an unpooled `faker` gets the same pair over marker inputs only; marker cells are ours, so a faker
  value can never equal one by chance. `Rule.marked` says that every input of the column is such a
  cell although it does not hold our marker (a Synthea name ends in a number).
- `date_shift`: same-row, plus `0 < |out - in| <= Rule.range` days, and `out - in >= Rule.least`
  when the window is not symmetric.
- `fpe` and `faker` with `Rule.pool`: same-row, plus a swap check. A correct permutation of a
  domain lands in the input domain, so single hits prove nothing. On `SWAP_ROWS` or more non-null
  rows the column fails when 90 percent or more of it is made of its own input values (the
  multiset overlap, a null output counting as no match), so shifting a column by one row and
  changing one cell still fails.
- `categorical`, `bucketize`: no same-row or exact-cell check, because a legitimate mapping can
  return the input value. Each output must be in `Rule.allowed`, and equal canonical inputs must
  give equal outputs.
- `passthrough`: exempt.
- Null rows: `NULL_ROW` is the one contract. A null source stays null; `categorical` and `bucketize`
  may also land in their allowed set. Any other output in a null row is invented data.
- `truncate`: keeps exactly `Rule.prefix` characters, and the prefix must be set.
- `text_redact`: surrounding text may stay, a detected entity may not (matched without case).
"""

from __future__ import annotations

import datetime
from collections import Counter
from collections.abc import Mapping
from dataclasses import dataclass, field, replace
from typing import Any

from scripts.qa.invariants import Rows, Violation
from scripts.qa.sweep import canonical, has_fragment

EXACT = frozenset({"hash", "tokenize", "redact"})
MARKER_ONLY = frozenset({"faker"})
CLOSED = frozenset({"categorical", "bucketize"})
KNOWN = EXACT | MARKER_ONLY | CLOSED | {"fpe", "date_shift", "truncate", "text_redact"}
# The null-row contract of every strategy, in one place. A null stays null unless the strategy's
# docs say it maps to something: `categorical` and `bucketize` have a closed output set, so a
# null may land in it. Nothing in the docs gives another strategy a value for null, so it stays
# null. To relax one, give it an explicit checked domain here.
NULL_ROW = {
    **dict.fromkeys(KNOWN | {"passthrough"}, "null"),
    **dict.fromkeys(CLOSED, "domain"),
}
SWAP_ROWS = 20
SWAP_OVERLAP = 0.9  # a column this much made of its own input values has been shuffled
MARKER = "qamark"
# A Synthea name ends in a number, so no faker value can equal one by chance (`Rule.marked`).
NAME_PROVIDERS = frozenset({"person_first_name", "person_last_name"})
# What each column of the Synthea tables holds. A column that is not listed holds nothing that
# identifies anyone, and no listed value may stand in it.
DOMAINS = {
    **dict.fromkeys(("Id", "PATIENT", "ENCOUNTER", "ORGANIZATION", "PROVIDER", "PAYER"), "id"),
    **dict.fromkeys(("FIRST", "LAST", "MAIDEN"), "name"),
    **dict.fromkeys(("BIRTHDATE", "DEATHDATE", "START", "STOP", "DATE"), "date"),
    "CITY": "town",  # one town name
    **dict.fromkeys(("COUNTY", "BIRTHPLACE"), "place"),  # a compound: town, state and country
    "SSN": "ssn",
    "DRIVERS": "license",
    "PASSPORT": "passport",
    "ADDRESS": "street",
    "ZIP": "zip",
}
# Who may appear where: the domains whose source values a replaced column of a domain can hold by
# right. A shifted date and a permuted number can be another row's, a drawn town or ZIP can be a
# real one, and many names are also towns. No column may hold a compound place.
MAY_HOLD = {
    "date": frozenset({"date"}),
    "ssn": frozenset({"ssn"}),
    "license": frozenset({"license"}),
    "zip": frozenset({"zip"}),
    "town": frozenset({"town", "name"}),
    "name": frozenset({"town"}),
}
# Registry exception id -> the strategy it exempts (or limits). Keep equal to surfaces.toml.
EXCEPTION_RULES = {
    "passthrough": "passthrough",
    "truncate-prefix": "truncate",
    "text-redact-context": "text_redact",
    "unmask-output": "unmask",
}


class UnknownStrategy(ValueError):
    """A column names a strategy the checker has no rule for, or leaves a needed setting out.

    It must not pass silently.
    """


@dataclass(frozen=True)
class Rule:
    strategy: str
    prefix: int | None = None  # truncate: the documented prefix length (required)
    entities: tuple[tuple[str, ...], ...] = field(default=())  # text_redact: entities per row
    allowed: tuple[object, ...] = field(default=())  # categorical, bucketize: the legal outputs
    range: int | None = None  # date_shift: the configured maximum shift, in days
    least: int | None = None  # date_shift: the configured minimum shift, signed, when it matters
    pool: bool = False  # faker: the values come from a pool, so the swap check applies
    marked: bool = False  # faker: no input of the column can be a faker value by chance
    typed: bool = False  # the column declares a type, so no word of it reads as an empty cell


def rule_of(column: Mapping[str, Any]) -> Rule:
    """The rule of one column of a mask pipeline over Synthea data."""
    rule = Rule(
        column["strategy"],
        marked=column.get("provider") in NAME_PROVIDERS,
        typed=column.get("logical_type") is not None,
    )
    if rule.strategy == "date_shift":
        options = column["provider_config"]
        return replace(rule, least=options["min_days"], range=options["max_days"])
    return rule


def erased_cells(table: str, rules: Mapping[str, Rule], source: Rows, output: Rows) -> list[str]:
    """Replaced cells that had a value and came out null, as `table/column/row`. `check_cells` lets
    them pass: they leak nothing."""
    return [
        f"{table}/{column}/{i}"
        for column, rule in rules.items()
        if rule.strategy != "passthrough"
        for i, (before, after) in enumerate(zip(source, output, strict=True))
        if before[column] is not None and not str(after.get(column) or "").strip()
    ]


def _as_read(rule: Rule, cell: object, words: frozenset[str]) -> object:
    """What a kept cell is after the run reads it: in a column with no type, a word that the reader
    takes for no value is an empty cell (`words`, none for a source with its own null)."""
    return None if not rule.typed and cell in words else cell


def changed_cells(
    table: str,
    rules: Mapping[str, Rule],
    source: Rows,
    output: Rows,
    words: frozenset[str] = frozenset(),
) -> list[str]:
    """Kept cells that are not what the source holds as it is read, as `table/column/row`. The type
    of a column stays the same when one of its values is changed, so only the cells can show it."""
    return [
        f"{table}/{column}/{i}"
        for column, rule in rules.items()
        if rule.strategy == "passthrough"
        for i, (before, after) in enumerate(zip(source, output, strict=True))
        if column not in after or after[column] != _as_read(rule, before[column], words)
    ]


def emptied_words(
    table: str, rules: Mapping[str, Rule], source: Rows, output: Rows, words: frozenset[str]
) -> list[str]:
    """Kept cells that held a word for no value and came out empty, as `table/column/row`. The
    documented reading does that, and the loss is counted."""
    return [
        f"{table}/{column}/{i}"
        for column, rule in rules.items()
        if rule.strategy == "passthrough" and not rule.typed
        for i, (before, after) in enumerate(zip(source, output, strict=True))
        if before[column] in words and column in after and after[column] is None
    ]


def originals(source: Mapping[str, Rows]) -> dict[str, frozenset[str]]:
    """The source values of each domain over the tables of a run, without case."""
    found: dict[str, set[str]] = {}
    for rows in source.values():
        for row in rows:
            for column, value in row.items():
                if column in DOMAINS and value is not None and str(value).strip():
                    found.setdefault(DOMAINS[column], set()).add(_folded(value))
    return {domain: frozenset(values) for domain, values in found.items()}


def _banned(column: str, forbidden: Mapping[str, frozenset[str]]) -> frozenset[str]:
    """The source values that may not stand in the replaced column `column`."""
    allowed = MAY_HOLD.get(DOMAINS.get(column, ""), frozenset())
    return frozenset().union(*(v for domain, v in forbidden.items() if domain not in allowed))


def _folded(value: object) -> str:
    return canonical(value).casefold()


def _needs(table: str, column: str, rule: Rule, source: Rows) -> None:
    where = f"{table}/{column}"
    if rule.strategy not in KNOWN | {"passthrough"}:
        raise UnknownStrategy(f"{where}: no I1 rule for this strategy")
    needed = [
        (rule.strategy in CLOSED and not rule.allowed, "its allowed values"),
        (rule.strategy == "date_shift" and rule.range is None, "its range"),
        (rule.strategy == "truncate" and rule.prefix is None, "its prefix length"),
        # No entity list means nothing is checked, and a pass would be a lie.
        (
            rule.strategy == "text_redact" and len(rule.entities) != len(source),
            "every row's entities",
        ),
    ]
    for missing, what in needed:
        if missing:
            raise UnknownStrategy(f"{where}: {rule.strategy} needs {what}")


def check_cells(
    table: str,
    rules: Mapping[str, Rule],
    source: Rows,
    output: Rows,
    *,
    unmask_run: bool = False,
    surface: str = "output-data-files",
    forbidden: Mapping[str, frozenset[str]] | None = None,
) -> list[Violation]:
    """Check each ruled column of an output table against the same-position source rows.

    `unmask_run` is the documented case of `unmask` or `detokenize` output when the run holds the
    vault file and the mask secret: originals are expected there. `forbidden` holds the source
    values of each domain (`originals`), to find one that was written to the wrong column.
    """
    if unmask_run:
        return []
    if len(source) != len(output):
        return [Violation("I1", surface, f"{table}/-/-", "row-count")]  # I4 owns the detail
    found: list[Violation] = []
    for column, rule in rules.items():
        if rule.strategy == "passthrough":
            continue
        _needs(table, column, rule, source)
        before = [r.get(column) for r in source]
        after = [r.get(column) for r in output]
        folds = rule.strategy in EXACT | MARKER_ONLY  # letter case hides no original there
        domain = {_folded(v) if folds else canonical(v) for v in before if v is not None}
        if rule.strategy in MARKER_ONLY and not (rule.pool or rule.marked):
            domain = {c for c in domain if has_fragment(c, MARKER)}
        allowed = {canonical(a) for a in rule.allowed}
        mapping: dict[str, str] = {}
        banned: frozenset[str] = frozenset() if rule.pool else _banned(column, forbidden or {})
        for i, (src, out) in enumerate(zip(before, after)):
            kind = _violation(rule, src, out, domain, allowed, mapping, i)
            if not kind and out is not None:
                kind = "original" if _folded(out) in banned else ""
            if kind:
                found.append(Violation("I1", surface, f"{table}/{column}/{i}", kind))
        if _swap_checked(rule) and _is_shuffle(before, after):
            found.append(Violation("I1", surface, f"{table}/{column}/-", "permutation"))
    return found


def _swap_checked(rule: Rule) -> bool:
    return rule.strategy == "fpe" or (rule.strategy in MARKER_ONLY and rule.pool)


def _is_shuffle(before: list[object], after: list[object]) -> bool:
    """True when the output column is made of the input column's own values, on enough rows."""
    pairs = [(b, a) for b, a in zip(before, after) if b is not None]
    if len(pairs) < SWAP_ROWS:
        return False
    originals = Counter(canonical(b) for b, _ in pairs)
    produced = Counter(canonical(a) for _, a in pairs if a is not None)  # a null matches nothing
    overlap = sum((originals & produced).values())
    return overlap >= SWAP_OVERLAP * len(pairs)


def _day(value: object) -> datetime.date | None:
    if isinstance(value, datetime.datetime):
        return value.date()
    if isinstance(value, datetime.date):
        return value
    try:
        return datetime.date.fromisoformat(str(value)[:10])
    except ValueError:
        return None


def _null_source(rule: Rule, after: object, allowed: set[str]) -> str:
    """The null-row contract (`NULL_ROW`): a null source has no original to keep.

    Under `null` the output must be null. Under `domain` it may be null or one of the rule's
    allowed values. Anything else, such as a date, `1234` or a pooled name, is invented data.
    """
    if after is None:
        return ""
    if NULL_ROW[rule.strategy] == "domain":
        return "" if canonical(after) in allowed else "not-allowed"
    return "null-row"


def _violation(
    rule: Rule,
    before: object,
    after: object,
    domain: set[str],
    allowed: set[str],
    mapping: dict[str, str],
    row: int,
) -> str:
    if before is None:
        return _null_source(rule, after, allowed)
    if rule.strategy == "truncate":
        keep = str(before)[: rule.prefix]
        return "" if after is not None and str(after) == keep else "truncate-extra"
    if rule.strategy == "text_redact":
        found = any(has_fragment(str(after), e) for e in rule.entities[row])
        return "entity" if found else ""
    if rule.strategy in CLOSED:
        out = canonical(after) if after is not None else None
        if out is None or out not in allowed:
            return "not-allowed"
        return "" if mapping.setdefault(canonical(before), out) == out else "nondeterministic"
    form = _folded if rule.strategy in EXACT | MARKER_ONLY else canonical
    if after is not None and form(after) == form(before):
        return "same-row"
    if rule.strategy == "date_shift":
        was, now = _day(before), _day(after)
        if was is None or now is None:
            return "shift-range"
        shift, most = (now - was).days, rule.range or 0
        least = -most if rule.least is None else rule.least
        return "" if shift and least <= shift <= most else "shift-range"
    if (
        rule.strategy in EXACT | MARKER_ONLY
        and not rule.pool
        and after is not None
        and _folded(after) in domain
    ):
        return "exact-cell"
    return ""
