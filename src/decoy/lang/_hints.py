"""Typed text for the hints a diagnostic carries.

Every hint is built here from literals: a fixed sentence, a word of the language, a grammar
terminal's display name or a strategy name from the registry. A hint never holds text the program
wrote. `tests/unit/lang/test_hints.py` pins each table to the grammar it mirrors.
"""

from __future__ import annotations

from collections.abc import Sequence
from functools import lru_cache
from typing import TYPE_CHECKING, cast

from decoy._safe_messages import joined, name_text

if TYPE_CHECKING:
    from decoy_engine.safe_output import SafeText


def _text(value: object) -> SafeText:
    return cast("SafeText", value)


def when_hint() -> SafeText:
    from decoy_engine.safe_output import SafeText

    return _text(
        SafeText.const(
            "a condition compares one column with a value (`country == 'US'`) or tests a list "
            "(`state in ['CA', 'NY']`), joined with `and`, `or`, `not`; inside a condition, true "
            "and false are written `True` and `False`"
        )
    )


def check_table_hint() -> SafeText:
    from decoy_engine.safe_output import SafeText

    return _text(SafeText.const("check the table name against the tables this pipeline declares"))


def let_options_hint() -> SafeText:
    from decoy_engine.safe_output import SafeText

    return _text(
        SafeText.const("put options and settings on the `let` line, or write the strategy in full")
    )


def remove_as_hint() -> SafeText:
    from decoy_engine.safe_output import SafeText

    return _text(SafeText.const("remove `as`"))


def did_you_mean(strategy: str) -> SafeText:
    """The suggestion is a registry strategy name, never a word the program wrote."""
    from decoy_engine.safe_output import SafeText

    return _text(
        SafeText.literal_template("did you mean `{name}`?", texts={"name": name_text(strategy)})
    )


def write_shapes_hint(shapes: Sequence[str]) -> SafeText:
    """`write <spelling> or <spelling>` for the shapes that fit, by shape name."""
    from decoy_engine.safe_output import SafeText

    spelled = [_shape_spelling(name) for name in shapes]
    if not spelled:
        return remove_as_hint()
    body = spelled[0]
    for tail in spelled[1:]:
        body = _text(
            SafeText.literal_template("{head} or {tail}", texts={"head": body, "tail": tail})
        )
    return _text(SafeText.literal_template("write {body}", texts={"body": body}))


def _shape_spelling(name: str) -> SafeText:
    from decoy_engine.safe_output import SafeText

    if name == "date":
        return _text(SafeText.const('`as date("...")`'))
    if name == "integer":
        return _text(SafeText.const("`as integer`"))
    if name == "decimal":
        return _text(SafeText.const("`as decimal(precision: p, scale: s)`"))
    if name == "text":
        return _text(SafeText.const("`as text`"))
    raise KeyError(name)


def expected_hint(terminals: Sequence[str], keyword: str | None) -> SafeText | None:
    """`expected <one>` or `expected one of: <a>, <b>`, then the note on a language word used as
    a column name. `keyword` is the lower-case word; any other value is refused."""
    from decoy_engine.safe_output import SafeText

    shown = sorted(
        {str(text): text for text in map(_display, terminals) if text is not None}.items()
    )
    lead: SafeText | None = None
    if shown:
        items = [text for _, text in shown]
        lead = (
            items[0]
            if len(items) == 1
            else _text(SafeText.literal_template("one of: {items}", texts={"items": joined(items)}))
        )
        lead = _text(SafeText.literal_template("expected {what}", texts={"what": lead}))
    if keyword is None:
        return lead
    word = _word(keyword)
    note = _text(
        SafeText.literal_template(
            "`{word}` is a word of the language; for a column of that name write '{again}'",
            texts={"word": word, "again": word},
        )
    )
    if lead is None:
        return note
    return _text(SafeText.literal_template("{lead}. {note}", texts={"lead": lead, "note": note}))


def _display(terminal: str) -> SafeText | None:
    """How the grammar terminal `terminal` reads in a hint, or None for a terminal not listed."""
    from decoy_engine.safe_output import SafeText

    word = terminal.lower() if terminal.upper() == terminal else ""
    if word in _words():
        return _text(SafeText.literal_template("`{word}`", texts={"word": _words()[word]}))
    return _punctuation().get(terminal)


def _word(word: str) -> SafeText:
    return _words()[word]


@lru_cache(maxsize=1)
def _words() -> dict[str, SafeText]:
    """The words of the language, each as its own constant."""
    from decoy_engine.safe_output import SafeText

    # Pairs, not a dict display: the word `subset` is also a config key a scan bans there.
    return dict(
        (
            ("decoy", _text(SafeText.const("decoy"))),
            ("pipeline", _text(SafeText.const("pipeline"))),
            ("seed", _text(SafeText.const("seed"))),
            ("secret", _text(SafeText.const("secret"))),
            ("ref", _text(SafeText.const("ref"))),
            ("unconfigured", _text(SafeText.const("unconfigured"))),
            ("columns", _text(SafeText.const("columns"))),
            ("let", _text(SafeText.const("let"))),
            ("mask", _text(SafeText.const("mask"))),
            ("from", _text(SafeText.const("from"))),
            ("to", _text(SafeText.const("to"))),
            ("keep", _text(SafeText.const("keep"))),
            ("in", _text(SafeText.const("in"))),
            ("deterministic", _text(SafeText.const("deterministic"))),
            ("vaulted", _text(SafeText.const("vaulted"))),
            ("when", _text(SafeText.const("when"))),
            ("and", _text(SafeText.const("and"))),
            ("or", _text(SafeText.const("or"))),
            ("not", _text(SafeText.const("not"))),
            ("if", _text(SafeText.const("if"))),
            ("else", _text(SafeText.const("else"))),
            ("true", _text(SafeText.const("true"))),
            ("false", _text(SafeText.const("false"))),
            ("where", _text(SafeText.const("where"))),
            ("sort", _text(SafeText.const("sort"))),
            ("by", _text(SafeText.const("by"))),
            ("asc", _text(SafeText.const("asc"))),
            ("desc", _text(SafeText.const("desc"))),
            ("limit", _text(SafeText.const("limit"))),
            ("dedupe", _text(SafeText.const("dedupe"))),
            ("on", _text(SafeText.const("on"))),
            ("drop", _text(SafeText.const("drop"))),
            ("orphans", _text(SafeText.const("orphans"))),
            ("generate", _text(SafeText.const("generate"))),
            ("rows", _text(SafeText.const("rows"))),
            ("unique", _text(SafeText.const("unique"))),
            ("settings", _text(SafeText.const("settings"))),
            ("options", _text(SafeText.const("options"))),
            ("scan", _text(SafeText.const("scan"))),
            ("before", _text(SafeText.const("before"))),
            ("after", _text(SafeText.const("after"))),
            ("expect", _text(SafeText.const("expect"))),
            ("quarantine", _text(SafeText.const("quarantine"))),
            ("baseline", _text(SafeText.const("baseline"))),
            ("delivery", _text(SafeText.const("delivery"))),
            ("namespace", _text(SafeText.const("namespace"))),
            ("for", _text(SafeText.const("for"))),
            ("subset", _text(SafeText.const("subset"))),
            ("start", _text(SafeText.const("start"))),
            ("sample", _text(SafeText.const("sample"))),
            ("keys", _text(SafeText.const("keys"))),
            ("follow", _text(SafeText.const("follow"))),
            ("budget", _text(SafeText.const("budget"))),
            ("allow", _text(SafeText.const("allow"))),
            ("dangling", _text(SafeText.const("dangling"))),
            ("is", _text(SafeText.const("is"))),
            ("null", _text(SafeText.const("null"))),
        )
    )


@lru_cache(maxsize=1)
def _punctuation() -> dict[str, SafeText]:
    """The other grammar terminals, by terminal name."""
    from decoy_engine.safe_output import SafeText

    return {
        "NAME": _text(SafeText.const("a name")),
        "DQ_STRING": _text(SafeText.const("a quoted string")),
        "SQ_STRING": _text(SafeText.const("a 'quoted' name or string")),
        "NUMBER": _text(SafeText.const("a number")),
        "LBRACE": _text(SafeText.const("`{`")),
        "RBRACE": _text(SafeText.const("`}`")),
        "LPAR": _text(SafeText.const("`(`")),
        "RPAR": _text(SafeText.const("`)`")),
        "LSQB": _text(SafeText.const("`[`")),
        "RSQB": _text(SafeText.const("`]`")),
        "COMMA": _text(SafeText.const("`,`")),
        "COLON": _text(SafeText.const("`:`")),
        "EQUAL": _text(SafeText.const("`=`")),
        "OPERATOR": _text(SafeText.const("an operator")),
        "MINUS": _text(SafeText.const("`-`")),
        "ARROW": _text(SafeText.const("`<-`")),
        "ARROW_RIGHT": _text(SafeText.const("`->`")),
        "AS": _text(SafeText.const("`as`")),
        "POSITIONAL": _text(SafeText.const("`positional`")),
        "REVIEW_MARK": _text(SafeText.const("`?`")),
        "PERCENT_SIGN": _text(SafeText.const("`%`")),
        "DOT": _text(SafeText.const("`.`")),
        "$END": _text(SafeText.const("the end of the file")),
    }


def fixed_hint(name: str) -> SafeText:
    """A fixed sentence of advice, by its name in the table below."""
    return _fixed()[name]


def syntax_hint(kind: str, key: str) -> SafeText:
    """`use <how the language writes it>` for a `column`, `block` or `setting` key."""
    return _syntax()[f"{kind}:{key}"]


def generators_hint(generator: str) -> SafeText:
    """`write <name>(...)`; the name is a registered generator."""
    from decoy_engine.safe_output import SafeText

    return _text(
        SafeText.literal_template("write `{name}(...)`", texts={"name": name_text(generator)})
    )


def connectors_hint(names: Sequence[str]) -> SafeText:
    """`use one of: <a>, <b>` over the registered connector names."""
    from decoy_engine.safe_output import SafeText

    return _text(
        SafeText.literal_template(
            "use one of: {names}", texts={"names": joined([name_text(n) for n in names])}
        )
    )


@lru_cache(maxsize=1)
def _fixed() -> dict[str, SafeText]:
    from decoy_engine.safe_output import SafeText

    return {
        "gen_expression": _text(
            SafeText.const("generators such as `sequence(start: 1)` belong in a `generate` table")
        ),
        "positional_first": _text(SafeText.const("put plain values first")),
        "one_call": _text(SafeText.const("write one call: `id = sequence(start: 1)`")),
        "version": _text(SafeText.const("this compiler reads `decoy 1`")),
        "backslash": _text(
            SafeText.const(
                "write a backslash as two, or use single quotes, where a backslash is just a backslash"
            )
        ),
        "unreviewed": _text(SafeText.const("check the rule, then remove the `?`")),
        "orphans": _text(
            SafeText.const(
                "add `orphans preserve` (keep the unmatched key), `orphans remap` (mask it anyway), `orphans warn` (keep it and report the count) or `orphans fail` (stop the run)"
            )
        ),
        "link_namespace": _text(
            SafeText.const("add `in <namespace>` to that column's rule, or to this link")
        ),
        "budget": _text(SafeText.const("write `budget(max_total_rows: 1_000_000)`")),
        "gen_computed": _text(
            SafeText.const("for a computed column do not start with a generator")
        ),
        "gen_options": _text(SafeText.const("write the other values as `key: value` options")),
        "gen_table": _text(SafeText.const("generators belong in a `generate` table")),
        "sample": _text(
            SafeText.const("write `sample 500 rows`, or `sample 2.5%` for a share of the table")
        ),
        "condition": _text(
            SafeText.const("use ==, !=, <, <=, >, >=, `in [...]`, `is null` or `is not null`")
        ),
        "expect": _text(
            SafeText.const("write a column as `table.column` and a setting as `key: value`")
        ),
        "computed": _text(
            SafeText.const(
                "for a computed column write the expression on its own: `total = price * quantity`"
            )
        ),
        "header": _text(
            SafeText.const("the file either starts with a row of column names or it does not")
        ),
        "format": _text(SafeText.const("add `format: csv` or `format: parquet`")),
    }


@lru_cache(maxsize=1)
def _syntax() -> dict[str, SafeText]:
    """How the language writes each key it keeps out of the generic options."""
    from decoy_engine.safe_output import SafeText

    return {
        "column:name": _text(SafeText.const("use the column name before `:`")),
        "column:strategy": _text(SafeText.const("use the name of the call")),
        "column:namespace": _text(SafeText.const("use `in <namespace>` after the call")),
        "column:deterministic": _text(
            SafeText.const("use the word `deterministic` or `positional` after the call")
        ),
        "column:vault": _text(SafeText.const("use the word `vaulted` after the call")),
        "column:when": _text(SafeText.const("use `when <condition>` after the call")),
        "column:provider_config": _text(SafeText.const("use plain `key: value` options")),
        "column:coherent_with": _text(SafeText.const("use a `{a, b} : rule` group")),
        "block:version": _text(
            SafeText.const("use the `decoy 1` line; the config version is set by the compiler")
        ),
        "block:name": _text(SafeText.const("use `pipeline <name> { ... }`")),
        "block:global_settings": _text(
            SafeText.const("use `seed`, `secret ref` and the `settings { }` block")
        ),
        "block:sources": _text(SafeText.const("use `mask <table> from ...`")),
        "block:targets": _text(
            SafeText.const("use `mask <table> from ... to ...` or `generate <table> ... to ...`")
        ),
        "block:tables": _text(SafeText.const("use `mask` and `generate` blocks")),
        "block:relationships": _text(SafeText.const("use `child <- table.key orphans <policy>`")),
        "block:pre_scan": _text(SafeText.const("use `scan before(...)`")),
        "block:post_scan": _text(SafeText.const("use `scan after(...)`")),
        "block:quarantine": _text(SafeText.const('use `quarantine("path", ...)`')),
        "block:scan_baseline": _text(SafeText.const('use `baseline("path", ...)`')),
        "block:delivery": _text(SafeText.const("use `delivery(strict)`")),
        "block:validators": _text(SafeText.const("use `expect <check>(...)`")),
        "block:namespaces": _text(SafeText.const("use `namespace <name> for table.column, ...`")),
        "block:subset": _text(SafeText.const("use `subset { ... }`")),
        "setting:seed": _text(SafeText.const("use `seed <number>`")),
        "setting:mask_secret_ref": _text(SafeText.const('use `secret ref("...")`')),
        "setting:unconfigured_column_policy": _text(
            SafeText.const("use `unconfigured columns warn` or `error`")
        ),
    }
