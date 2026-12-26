"""AT-S2b: every hidden command and option has a tier row in `docs/release/frozen-surfaces.md`.

The sentry walks the real Click tree with `tests.command_tree.walk()` and reads the one map row whose
surface is "Hidden and internal commands and options". Its "Completeness source" cell lists `name: tier` spans.
A command's name is its space-joined path (`scan _scan`); an option's name is the command path then
the flag (`ci check --unsafe-debug-log`). A hidden name with no span fails, a span naming something that
no longer exists fails, and the tier must match the rule: a hidden command whose last segment starts
with `_` is `internal`, except the two public default commands in
`tests.command_tree.PUBLIC_DEFAULT_COMMANDS` (`scan _scan`, `validate _gate`), which are
`frozen-hidden`; every other hidden command or option is `frozen-hidden`.

Seeded mutations (each makes the named test red): add `hidden=True` to any option of `run`
(`test_the_real_map_is_clean`); delete a span from the row (`test_a_dropped_span_is_found`);
rename `_gate` in the map (`test_a_stale_span_is_found`); change a tier (`test_a_wrong_tier_is_found`);
mark every command visible (`test_the_walk_finds_the_known_names`).
"""

from __future__ import annotations

import re
from pathlib import Path

from tests.command_tree import PUBLIC_DEFAULT_COMMANDS, Cmd, Opt, commands, options

ROOT = Path(__file__).resolve().parents[3]
MAP = ROOT / "docs" / "release" / "frozen-surfaces.md"
ROW_SURFACE = "Hidden and internal commands and options"
TIERS = ("internal", "frozen-hidden")
SPAN = re.compile(r"`([^`]+): (internal|frozen-hidden)`")
# The names the plan lists. The walk is the source of truth; this only proves the walk sees them.
KNOWN = {"scan _scan", "validate _gate", "upgrade --url", "ci check --unsafe-debug-log"}
# A visible option the row may tier `internal`: it works and shows in help, but the stability promise
# does not cover it (PRE-FREEZE F2, `run --no-native`). Any other visible option in the row fails.
INTERNAL_VISIBLE = {"run --no-native"}


def visible_option_names(opts: list[Opt] | None = None) -> set[str]:
    """Every spelling of every visible option, as `command path + flag`."""
    return {
        " ".join((*o.cmd.path, flag))
        for o in (options() if opts is None else opts)
        if not o.hidden and not o.cmd.hidden
        for flag in o.spellings
        if flag.startswith("-")
    }


def tier_of(name: str, is_option: bool) -> str:
    last = name.split()[-1]
    if tuple(name.split()) in PUBLIC_DEFAULT_COMMANDS:
        return "frozen-hidden"
    return "internal" if not is_option and last.startswith("_") else "frozen-hidden"


def hidden_pairs(
    cmds: list[Cmd] | None = None, opts: list[Opt] | None = None
) -> list[tuple[str, str]]:
    """Every hidden command path and every spelling of every hidden option, with its rule tier.

    A hidden name can appear twice (a command registered under two names is two paths; a
    spelling shared by two options is a clash), so this stays a list for the caller to judge.
    """
    pairs: list[tuple[str, str]] = []
    for c in commands() if cmds is None else cmds:
        if c.path and c.hidden:
            name = " ".join(c.path)
            pairs.append((name, tier_of(name, False)))
    for o in options() if opts is None else opts:
        if o.hidden and o.spellings:
            for flag in o.spellings:
                key = " ".join((*o.cmd.path, flag))
                pairs.append((key, tier_of(key, True)))
    return pairs


def hidden_names() -> dict[str, str]:
    """The live hidden names with their rule tier; a name that gets two tiers fails here."""
    found: dict[str, str] = {}
    for name, tier in hidden_pairs():
        assert found.setdefault(name, tier) == tier, f"{name} gets two live tiers"
    return found


def map_row(text: str) -> str:
    rows = [ln for ln in text.splitlines() if ln.startswith(f"| {ROW_SURFACE} |")]
    assert len(rows) == 1, f"the map needs exactly one '{ROW_SURFACE}' row, found {len(rows)}"
    return rows[0]


def mapped_pairs(text: str) -> list[tuple[str, str]]:
    cell = map_row(text).strip().strip("|").split("|")[1]
    return SPAN.findall(cell)


def mapped(text: str) -> dict[str, str]:
    return dict(mapped_pairs(text))


def visible_findings(
    pairs: list[tuple[str, str]], visible: set[str], allowed: set[str] = INTERNAL_VISIBLE
) -> list[str]:
    """The visible options in the row must be exactly `INTERNAL_VISIBLE`, each live, each `internal`."""
    spans = {n: t for n, t in pairs if n in visible}
    found = [f"visible option not allowed in the row: {n}" for n in sorted(spans.keys() - allowed)]
    for n in sorted(allowed):
        if n not in visible:
            found.append(f"internal option is not a live visible option: {n}")
        elif n not in spans:
            found.append(f"internal option with no tier row: {n}")
        elif spans[n] != "internal":
            found.append(f"visible option with a tier other than internal: {n}")
    return found


def findings(text: str, live: dict[str, str] | None = None) -> list[str]:
    """Why the map's hidden-names row is not true for the live tree; empty when it is."""
    live = hidden_names() if live is None else live
    listed = mapped(text)
    visible = visible_option_names()
    found_visible = visible_findings(mapped_pairs(text), visible)
    listed = {n: t for n, t in listed.items() if n not in visible}
    tiers: dict[str, set[str]] = {}
    for name, tier in mapped_pairs(text):
        tiers.setdefault(name, set()).add(tier)
    found = found_visible + [
        f"contradictory tiers for {n}: {', '.join(sorted(t))}"
        for n, t in sorted(tiers.items())
        if len(t) > 1
    ]
    found += [f"hidden name with no tier row: {n}" for n in sorted(live.keys() - listed.keys())]
    found += [f"tier row for a name that is gone: {n}" for n in sorted(listed.keys() - live.keys())]
    found += [
        f"wrong tier for {n}: map says {listed[n]}, rule says {live[n]}"
        for n in sorted(live.keys() & listed.keys())
        if len(tiers[n]) == 1 and listed[n] != live[n]
    ]
    return found


def test_the_walk_finds_the_known_names() -> None:
    assert KNOWN <= hidden_names().keys()


def test_internal_names_start_with_an_underscore() -> None:
    public = {" ".join(p) for p in PUBLIC_DEFAULT_COMMANDS}
    for name, tier in hidden_names().items():
        if name in public:
            assert tier == "frozen-hidden", name
            continue
        assert (tier == "internal") == (name.split()[-1].startswith("_")), name


def test_the_real_map_is_clean() -> None:
    assert findings(MAP.read_text(encoding="utf-8")) == []


def test_the_row_uses_only_known_tiers() -> None:
    cell = map_row(MAP.read_text(encoding="utf-8")).strip().strip("|").split("|")[1]
    assert len(SPAN.findall(cell)) == cell.count("`") // 2


def test_at_f2c_no_native_keeps_its_internal_row() -> None:
    text = MAP.read_text(encoding="utf-8")
    assert mapped(text)["run --no-native"] == "internal"
    seeded = re.sub(r"`run --no-native: internal`;? ?", "", text, count=1)
    assert "internal option with no tier row: run --no-native" in findings(seeded)


def test_a_visible_option_cannot_take_a_frozen_tier() -> None:
    text = MAP.read_text(encoding="utf-8").replace(
        "`run --no-native: internal`", "`run --no-native: frozen-hidden`", 1
    )
    assert "visible option with a tier other than internal: run --no-native" in findings(text)


def test_an_extra_visible_internal_option_is_rejected() -> None:
    text = MAP.read_text(encoding="utf-8").replace(
        "`run --no-native: internal`", "`run --no-native: internal`; `run --native: internal`", 1
    )
    assert "visible option not allowed in the row: run --native" in findings(text)


def test_an_internal_option_that_is_not_live_is_rejected() -> None:
    got = visible_findings(
        [("run --gone", "internal")], visible_option_names(), {"run --no-native", "run --gone"}
    )
    assert "internal option is not a live visible option: run --gone" in got


def test_a_dropped_span_is_found() -> None:
    text = MAP.read_text(encoding="utf-8")
    for name in hidden_names():
        seeded = re.sub(rf"`{re.escape(name)}: [a-z-]+`;? ?", "", text, count=1)
        assert any(f.endswith(name) for f in findings(seeded)), name


def test_a_stale_span_is_found() -> None:
    text = MAP.read_text(encoding="utf-8").replace("`validate _gate:", "`validate _gone:", 1)
    got = findings(text)
    assert "tier row for a name that is gone: validate _gone" in got
    assert "hidden name with no tier row: validate _gate" in got


def test_a_wrong_tier_is_found() -> None:
    text = MAP.read_text(encoding="utf-8").replace(
        "`upgrade --url: frozen-hidden`", "`upgrade --url: internal`", 1
    )
    assert any(f.startswith("wrong tier for upgrade --url") for f in findings(text))


def test_a_new_hidden_name_is_found() -> None:
    live = {**hidden_names(), "run --new-secret": "frozen-hidden"}
    assert "hidden name with no tier row: run --new-secret" in findings(
        MAP.read_text(encoding="utf-8"), live
    )


def test_duplicate_spans_with_contradictory_tiers_fail() -> None:
    text = MAP.read_text(encoding="utf-8")
    seeded = text.replace(
        "`upgrade --url: frozen-hidden`",
        "`upgrade --url: frozen-hidden`; `upgrade --url: internal`",
        1,
    )
    assert "contradictory tiers for upgrade --url: frozen-hidden, internal" in findings(seeded)


# Synthetic trees: the walker must see what the real tree may not have yet.
def _synthetic() -> tuple[list[Cmd], list[Opt]]:
    import click

    def cmd(name: str, *, hidden: bool = False, params: tuple = (), subs: dict | None = None):
        if subs is None:
            c: click.Command = click.Command(name, params=list(params), hidden=hidden)
        else:
            c = click.Group(name, params=list(params), hidden=hidden, commands=subs)
        return c

    leaf = cmd("leaf", params=(click.Option(["--deep", "-d"], hidden=True),))
    inner = cmd("inner", subs={"leaf": leaf, "again": leaf})
    root = cmd(
        "root",
        params=(click.Option(["--root-secret", "-r"], hidden=True), click.Option(["--shown"])),
        subs={
            "grp": cmd(
                "grp", params=(click.Option(["--grp-secret"], hidden=True),), subs={"x": cmd("x")}
            ),
            "_sub": cmd("_sub", hidden=True, subs={"nested": inner}),
        },
    )
    return commands(root), options(root)


def test_synthetic_tree_root_group_nested_and_inherited_and_aliases() -> None:
    cmds, opts = _synthetic()
    got = dict(hidden_pairs(cmds, opts))
    assert got["--root-secret"] == "frozen-hidden" and got["-r"] == "frozen-hidden"
    assert got["grp --grp-secret"] == "frozen-hidden"
    assert got["_sub"] == "internal"
    assert got["_sub nested"] == "frozen-hidden"  # hidden by inheritance, no underscore
    assert got["_sub nested leaf"] == "frozen-hidden"
    assert got["_sub nested again"] == "frozen-hidden"  # one command, two paths
    assert got["_sub nested leaf --deep"] == got["_sub nested leaf -d"]
    assert "--shown" not in got and "grp x" not in got and "grp" not in got
