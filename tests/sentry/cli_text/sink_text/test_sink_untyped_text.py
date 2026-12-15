"""Sentry: plain text that reaches a CLI error sink; the count only goes down (F31 AC1h S0).

The rules are in ``_sink_text.py``. The pin is the registered baseline ``sink-untyped-text``: one
entry per site key with its multiplicity as ``max``. The baseline was created at the S0 count with
the owner's approval of 2026-12-15 (F31-AC1H-BASELINE). The merge-base ratchet
(``scripts/dev/ratchet_check.py``) refuses a new key and a raised ``max``, including in a PR that
edits its own baseline. This file compares the live count of every key with the recorded one in
both directions.

Failure text names the file, the function and the form. It never prints source text.
"""

from __future__ import annotations

from pathlib import Path

from tests.sentry import _ratchet
from tests.sentry.cli_text.sink_text import _sink_text as scanner

SENTRY_ID = "sink-untyped-text"
CANARY = "DECOY_CANARY_F31_AC1H_S0"

EMIT = (
    "from decoy._safe_messages import SafeText\n"
    "def emit_error(state, command, message: str | SafeText, *, code=None,"
    " hint: str | SafeText | None = None, context=None):\n"
    "    pass\n"
)
HEAD = "from decoy.ui.output import emit_error\nimport functools\n"


def recorded() -> dict[str, int]:
    return {k: int(e["max"]) for k, e in _ratchet.load_allowlist(SENTRY_ID).items()}


def differences(live: dict[str, int], pinned: dict[str, int]) -> list[str]:
    """One line per key whose live count is not its recorded ``max``. Keys only, no source."""
    out = []
    for key in sorted(live.keys() | pinned.keys()):
        got, want = live.get(key, 0), pinned.get(key, 0)
        if got > want:
            out.append(f"{key}: {got} live, {want} recorded; new plain text at a sink")
        elif got < want:
            out.append(f"{key}: {got} live, {want} recorded; lower or delete the entry")
    return out


def live(root: Path = scanner.SRC, **kw) -> dict[str, int]:
    return scanner.census(scanner.scan_trees(scanner.load(root), **kw))


def tree(tmp_path: Path, files: dict[str, str]) -> Path:
    """A scratch package: the real sink module path plus the given modules."""
    root = tmp_path / "src"
    for rel, body in {"ui/output.py": EMIT, **files}.items():
        path = root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(body, encoding="utf-8")
    return root


def keys(tmp_path: Path, body: str, **kw) -> dict[str, int]:
    return live(tree(tmp_path, {"m.py": HEAD + body}), **kw)


def mine(found: dict[str, int], family: str | None = None) -> list[str]:
    out = [k for k in found if k.startswith("m.py::")]
    return [k for k in out if family is None or _family(k) == family]


def _family(key: str) -> str:
    if key.endswith("::bridge"):
        return "bridge"
    if "::escape::" in key:
        return "escape"
    return "call" if key.count("::") >= 4 else "decl"


# ---- R9: the baseline loads and equals the live tree, key by key and count by count ------------


def test_live_counts_equal_the_recorded_max_of_every_key() -> None:
    assert differences(live(), recorded()) == []


def test_every_entry_carries_an_integer_max_of_at_least_one() -> None:
    for key, entry in _ratchet.load_allowlist(SENTRY_ID).items():
        assert type(entry.get("max")) is int and entry["max"] >= 1, key


def test_every_reason_records_the_owner_approval() -> None:
    for key, entry in _ratchet.load_allowlist(SENTRY_ID).items():
        assert "approved by the owner on 2026-12-15" in entry["reason"], key


# ---- R1 to R5: a new site fails ----------------------------------------------------------------


def test_r1_a_literal_at_emit_error_is_a_call_key(tmp_path: Path) -> None:
    found = keys(tmp_path, 'def f(state):\n    emit_error(state, "x", "bad input")\n')
    assert [k.split("::")[2:4] for k in mine(found, "call")] == [["message", "literal"]]


def test_r2_a_helper_with_str_none_or_object_param_is_a_decl_key(tmp_path: Path) -> None:
    body = (
        "def a(state, message: str):\n    emit_error(state, 'x', message)\n"
        "def b(state, message):\n    emit_error(state, 'x', message)\n"
        "def c(state, message: object):\n    emit_error(state, 'x', message)\n"
        "def d(state, message: 'SafeText'):\n    emit_error(state, 'x', message)\n"
    )
    assert sorted(mine(keys(tmp_path, body), "decl")) == [
        "m.py::a::message",
        "m.py::b::message",
        "m.py::c::message",
    ]


def test_r2_a_renamed_forwarded_param_is_followed(tmp_path: Path) -> None:
    body = (
        "def a(state, why: str):\n    emit_error(state, 'x', why)\n"
        "def b(state):\n    a(state, 'oops')\n"
    )
    found = keys(tmp_path, body)
    assert "m.py::a::why" in found
    assert [k.split("::")[1:4] for k in mine(found, "call")] == [["b", "why", "literal"]]


def test_r3_a_literal_at_a_safetext_only_helper_counts(tmp_path: Path) -> None:
    body = "def h(state, message: 'SafeText'):\n    emit_error(state, 'x', message)\n"
    body += "def g(state):\n    h(state, 'plain')\n"
    assert len(mine(keys(tmp_path, body), "call")) == 1


def test_r4_an_fstring_through_a_local_name_counts(tmp_path: Path) -> None:
    body = "def f(state, n):\n    text = f'bad {n}'\n    emit_error(state, 'x', text)\n"
    found = mine(keys(tmp_path, body), "call")
    assert [k.split("::")[3] for k in found] == ["fstring"]


def test_r5_join_and_ifexp_and_the_other_forms_count(tmp_path: Path) -> None:
    body = (
        "def f(state, n, ok):\n"
        "    emit_error(state, 'x', ', '.join(n))\n"
        "    emit_error(state, 'x', 'a' if ok else n)\n"
        "    emit_error(state, 'x', 'a %s' % n)\n"
        "    emit_error(state, 'x', 'a' + n)\n"
        "    emit_error(state, 'x', 'a {}'.format(n))\n"
        "    emit_error(state, 'x', str(n))\n"
    )
    forms = sorted(k.split("::")[3] for k in mine(keys(tmp_path, body), "call"))
    assert forms == ["concat", "format", "ifexp", "join", "percent", "str"]


def test_a_module_constant_and_a_default_count(tmp_path: Path) -> None:
    body = (
        "NOTE = 'fixed'\n"
        "def f(state):\n    emit_error(state, 'x', NOTE)\n"
        "def g(state, message='fallback'):\n    emit_error(state, 'x', message)\n"
    )
    forms = sorted(k.split("::")[3] for k in mine(keys(tmp_path, body), "call"))
    assert forms == ["default", "literal"]


def test_an_expansion_that_may_carry_the_param_is_unresolved(tmp_path: Path) -> None:
    body = "def f(state, **kw):\n    emit_error(state, 'x', **kw)\n"
    forms = [k.split("::")[3] for k in mine(keys(tmp_path, body), "call")]
    assert forms == ["unresolved", "unresolved"]  # message and hint


def test_an_unproved_origin_is_an_unresolved_call_key(tmp_path: Path) -> None:
    body = (
        "def f(state, safe):\n    emit_error(state, 'x', safe.text)\n    emit_error(state, 'x', render(1))\n"
        "def g(state, exc):\n    message, why = split(exc)\n    emit_error(state, 'x', message)\n"
        "def h(state, exc):\n    for m in exc:\n        emit_error(state, 'x', m)\n"
    )
    forms = [k.split("::")[3] for k in mine(keys(tmp_path, body), "call")]
    assert forms == ["unresolved"] * 4


TYPED = "from decoy_engine.safe_output import SafeText\n"


def test_a_proven_typed_origin_is_not_a_call_key(tmp_path: Path) -> None:
    body = (
        TYPED + "def own(exc):\n    return SafeText.const('fixed')\n"
        "def f(state, exc):\n"
        "    emit_error(state, 'x', SafeText.const('a'))\n"
        "    emit_error(state, 'x', own(exc))\n"
        "    text = own(exc)\n    emit_error(state, 'x', text)\n"
    )
    assert mine(keys(tmp_path, body), "call") == []


def test_a_plain_reassignment_of_a_forwarded_param_counts(tmp_path: Path) -> None:
    body = "def f(state, message):\n    message = 'plain'\n    emit_error(state, 'x', message)\n"
    assert [k.split("::")[3] for k in mine(keys(tmp_path, body), "call")] == ["literal"]


def producer(ret: str) -> str:
    return (
        "def refusal(exc):\n    "
        + ret
        + "\ndef f(state, exc):\n    emit_error(state, 'x', refusal(exc))\n"
    )


def test_a_call_of_a_str_producer_is_a_key_and_the_producer_body_is_in_it(tmp_path: Path) -> None:
    a = keys(tmp_path, producer("return str(exc)"))
    assert [k.split("::")[3] for k in mine(a, "call")] == ["unresolved"]
    assert differences(keys(tmp_path, producer("return str(exc) + 'x'")), a) != []
    typed = keys(tmp_path, TYPED + producer("return SafeText.const('ok')"))
    assert mine(typed, "call") == []


def expansion(operand: str) -> str:
    return (
        TYPED
        + "def cfg(exc):\n    return {'message': SafeText.const('a'), 'code': 'c'}\n"
        + f"def f(state, exc):\n    emit_error(state, 'x', **{operand})\n"
    )


def test_keyword_expansions_key_on_what_they_supply(tmp_path: Path) -> None:
    typed = keys(tmp_path, expansion("cfg(exc)"))
    assert mine(typed, "call") == []
    literal = keys(tmp_path, expansion("{'message': 'S0 mutation'}"))
    assert [k.split("::")[2:4] for k in mine(literal, "call")] == [["message", "literal"]]
    assert differences(literal, typed) != []
    other = keys(tmp_path, expansion("{'message': 'other'}"))
    assert differences(other, literal) != []
    unknown = keys(tmp_path, expansion("opts(exc)"))
    assert sorted(k.split("::")[2] for k in mine(unknown, "call")) == ["hint", "message"]
    assert differences(keys(tmp_path, expansion("opts2(exc)")), unknown) != []


def test_a_star_args_expansion_supplies_its_own_positions(tmp_path: Path) -> None:
    body = "def f(state):\n    emit_error(state, 'x', *('plain',))\n"
    assert [k.split("::")[3] for k in mine(keys(tmp_path, body), "call")] == ["literal"]


def test_a_dotted_module_import_resolves_the_sink(tmp_path: Path) -> None:
    body = "import decoy.ui.output\ndef f(state):\n    decoy.ui.output.emit_error(state, 'x', 'plain')\n"
    assert [k.split("::")[3] for k in mine(keys(tmp_path, body), "call")] == ["literal"]


def test_a_module_alias_import_resolves_the_sink(tmp_path: Path) -> None:
    body = (
        "from decoy.ui import output\ndef f(state):\n    output.emit_error(state, 'x', 'plain')\n"
    )
    assert len(mine(keys(tmp_path, body), "call")) == 1


# ---- R6: an escape the resolver cannot follow --------------------------------------------------


def test_r6_partial_and_a_dict_of_helpers_are_escape_keys(tmp_path: Path) -> None:
    body = (
        "def f(state):\n    return functools.partial(emit_error, state)\n"
        "def g():\n    return {'e': emit_error}\n"
        "def h():\n    return getattr(object(), 'emit_error')\n"
        "def i():\n    sink = emit_error\n    return sink\n"
    )
    found = mine(keys(tmp_path, body), "escape")
    assert sorted(k.split("::")[1] for k in found) == ["f", "g", "h", "i"]


def test_an_annotation_or_import_is_not_an_escape(tmp_path: Path) -> None:
    body = "def f(fn: 'emit_error', other: emit_error = None) -> emit_error:\n    return 1\n"
    assert mine(keys(tmp_path, body), "escape") == []


# ---- R7: constructors and accumulator methods --------------------------------------------------

GATE = (
    "from dataclasses import dataclass\n"
    "@dataclass\nclass GateFinding:\n    layer: str\n    severity: str\n    code: str\n"
    "    message: 'SafeText | str'\n    hint: 'str | None' = None\n"
)
ACC = (
    "class _PreflightAccumulator:\n"
    "    def add_fail(self, name, message, location=None):\n        pass\n"
)


def test_r7_a_literal_gate_finding_message_and_add_fail_message(tmp_path: Path) -> None:
    root = tree(
        tmp_path,
        {
            "cli/gate/_layers.py": GATE,
            "cli/preflight/_result.py": ACC,
            "cli/preflight/_use.py": (
                "from decoy.cli.gate._layers import GateFinding\n"
                "def f(acc):\n"
                "    GateFinding('config', 'error', 'c', 'literal message', hint='h')\n"
                "    acc.add_fail('n', 'literal fail')\n"
            ),
        },
    )
    found = live(root)
    used = sorted(k.split("::")[2:4] for k in found if k.startswith("cli/preflight/_use.py"))
    assert used == [["hint", "literal"], ["message", "literal"], ["message", "literal"]]


# ---- R8 and the same-total rules ---------------------------------------------------------------

ONE = "def f(state):\n    emit_error(state, 'x', 'bad')\n"


def test_r8_a_moved_site_with_the_same_total_fails_both_ways(tmp_path: Path) -> None:
    pinned = keys(tmp_path, ONE)
    moved = keys(tmp_path, ONE.replace("def f(", "def g("))
    assert sum(pinned.values()) == sum(moved.values())
    assert len(differences(moved, pinned)) == 2


def test_replacing_one_call_with_another_in_the_same_function_changes_the_key(
    tmp_path: Path,
) -> None:
    pinned = keys(tmp_path, ONE)
    swapped = keys(tmp_path, ONE.replace("'bad'", "'worse'"))
    assert len(differences(swapped, pinned)) == 2


def test_a_moved_line_and_formatting_change_nothing(tmp_path: Path) -> None:
    pinned = keys(tmp_path, ONE)
    padded = keys(
        tmp_path,
        "\n\n# pad\n"
        + ONE.replace(
            "emit_error(state, 'x', 'bad')", 'emit_error(\n  state,\n  "x",\n  "bad",\n)'
        ),
    )
    assert differences(padded, pinned) == []


def test_a_second_identical_site_raises_the_count(tmp_path: Path) -> None:
    twice = ONE + "    emit_error(state, 'x', 'bad')\n"
    found = keys(tmp_path, twice)
    assert sorted(found.values()) == [2] or max(found[k] for k in mine(found, "call")) == 2


def test_aliasing_a_sink_and_a_keyword_literal_still_count(tmp_path: Path) -> None:
    body = (
        "from decoy.ui.output import emit_error as boom\n"
        "def f(state):\n    boom(state, 'x', message='bad')\n"
    )
    assert len(mine(keys(tmp_path, body), "call")) == 1


def test_a_cast_or_helper_return_hides_nothing_that_was_literal(tmp_path: Path) -> None:
    body = "def f(state):\n    text = str('bad')\n    emit_error(state, 'x', text)\n"
    assert [k.split("::")[3] for k in mine(keys(tmp_path, body), "call")] == ["str"]


# ---- the legacy string bridge ------------------------------------------------------------------


def test_a_new_helper_around_the_bridge_is_a_new_key(tmp_path: Path) -> None:
    body = (
        "def checked_or_legacy_str(v, *, site):\n    return v\n"
        "def wrap(v):\n    return checked_or_legacy_str(v, site='x')\n"
    )
    assert mine(keys(tmp_path, body), "bridge") == ["m.py::wrap::checked_or_legacy_str::bridge"]


def test_an_aliased_or_dotted_bridge_import_is_a_bridge_key(tmp_path: Path) -> None:
    body = (
        "from decoy._safe_messages import checked_or_legacy_str as legacy\n"
        "import decoy._safe_messages\n"
        "def wrap(v):\n    return legacy(v, site='x')\n"
        "def other(v):\n    return decoy._safe_messages.checked_or_legacy_str(v, site='x')\n"
    )
    assert sorted(mine(keys(tmp_path, body), "bridge")) == [
        "m.py::other::checked_or_legacy_str::bridge",
        "m.py::wrap::checked_or_legacy_str::bridge",
    ]


# ---- R10: failure text holds keys, never source text -------------------------------------------


def test_r10_failure_text_never_holds_the_expression(tmp_path: Path) -> None:
    body = f"def f(state):\n    emit_error(state, 'x', '{CANARY}')\n"
    text = "\n".join(differences(keys(tmp_path, body), {}))
    assert "m.py::f::message::literal" in text
    assert CANARY not in text


def test_the_baseline_and_keys_hold_no_source_text() -> None:
    assert all(CANARY not in k for k in live())
