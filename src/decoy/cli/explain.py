"""`decoy explain <topic>` -- on-demand explanations for core concepts.

The CLI ships every topic the user might Google before reaching for
`--help`: modes, transforms, disguises, output flags, pipeline schema,
YAML authoring, scanning, master-key flow, and safety boundaries.
Each topic renders as a styled Panel with a one-line summary, a body,
and a `See also:` line. Tab completion suggests topic names; unknown
topics produce a `did you mean?` hint.
"""

from __future__ import annotations

from difflib import get_close_matches
from typing import TYPE_CHECKING, cast

import typer
from rich.console import Group
from rich.panel import Panel
from rich.text import Text

from decoy import operands
from decoy._safe_messages import name_text, render
from decoy.cli.exit_codes import EXIT_INPUT
from decoy.cli.topics import Topic as _Topic
from decoy.cli.topics import build_topics
from decoy.ui.output import OutputMode, emit_error, emit_json, error_context, setup_output
from decoy.ui.table import make_table
from decoy.ui.theme import accent, code, hint, info

if TYPE_CHECKING:
    from decoy._safe_messages import SafeText


def _unknown_topic() -> "SafeText":
    from decoy_engine.safe_output import SafeText

    return cast("SafeText", SafeText.const("unknown topic."))


def _did_you_mean(topic: str) -> "SafeText":
    """`topic` is one of the topics this module registers."""
    from decoy_engine.safe_output import SafeText

    return cast(
        "SafeText",
        SafeText.literal_template("did you mean {topic}?", texts={"topic": name_text(topic)}),
    )


def _list_topics_hint() -> "SafeText":
    from decoy_engine.safe_output import SafeText

    return cast("SafeText", SafeText.const("list every topic with `decoy explain`."))


_TOPICS: dict[str, _Topic] = build_topics(lambda: _transforms_body())


# What the common strategies do. A name the engine no longer registers is never printed, and a
# registered name with no entry here is still listed, so the list itself is the engine's.
_STRATEGY_NOTES = {
    "faker": (
        "A realistic fake value of a chosen `provider` (person_email, ...). The most common pick; "
        "equal source values get equal fakes under the mask key."
    ),
    "hash": "A deterministic hash: the same input gives the same output. Joins survive.",
    "redact": "Literal text in place of the value, e.g. 'XXX-XX-XXXX'.",
    "categorical": "A pick from an explicit category list, optionally weighted.",
    "shuffle": "Reorder the column across rows. Keeps the distribution, breaks the row link.",
    "passthrough": "Leave the column unchanged. Documents intent.",
    "date_shift": "Move dates by a random number of days. Keeps proximity, hides the exact date.",
    "formula": "Compute the value from an expression over other columns.",
}


def _transforms_body() -> str:
    from decoy.cli.cockpit import registered_strategies

    rows = [
        f"  {e['name']:<14}{_STRATEGY_NOTES.get(e['name'], '')}".rstrip()
        for e in registered_strategies()
    ]
    return (
        "Each masked column in a mask table names a `strategy:` from this set:\n\n"
        "  - name: email\n"
        "    strategy: faker\n"
        "    provider: person_email\n\n"
        "Mask strategies in this engine:\n" + "\n".join(rows) + "\n\n"
        "Inspect one with `decoy show strategy <name>`.\n"
        "Generate columns use `type:` instead, not `strategy:`. Their types are listed by\n"
        "`decoy explain generation`."
    )


def _find_topic(topic: str) -> _Topic | None:
    """The topic of this name, or the one that explains this reason code."""
    if topic in _TOPICS:
        return _TOPICS[topic]
    # Imported here: the engine stays unloaded until a command needs it.
    from decoy_engine.reasons.decoy import DELIVERY_POINTER_MOVED
    from decoy_engine.reasons.route import PROTECTED_QUARANTINE_UNAVAILABLE

    if topic == DELIVERY_POINTER_MOVED:
        return _TOPICS["overlapping-runs"]
    if topic == PROTECTED_QUARANTINE_UNAVAILABLE:
        return _no_row_store_topic(topic)
    return _code_topic(topic)


def _no_row_store_topic(code: str) -> _Topic:
    return _Topic(
        name=code,
        summary="Rows whose value does not fit a declared type cannot be set aside yet.",
        body=(
            "A column with a `logical_type` says what to do with a value that does not fit it:\n\n"
            "  error_policy: fail     stops the run and writes nothing (the default)\n"
            '  error_policy: "null"   writes an empty cell in its place, and the run says how many\n\n'
            "`error_policy: quarantine`, which would set the row aside, is not available yet.\n\n"
            "The `quarantine:` block of a pipeline is something else, and it works: it sets aside\n"
            "rows that fail a check or a masking rule."
        ),
    )


def _code_topic(code: str) -> _Topic | None:
    """The engine's one-line summary of a registered code, as a topic. One line for each namespace
    that registers the code. The name and the text come from the registry, never from the input."""
    from decoy_engine import reasons
    from decoy_engine.safe_output import safe_reason_summary

    from decoy.cli.run._next_steps import step_for

    specs = reasons.lookup(code)
    lines = [
        render(summary)
        for spec in specs
        if (summary := safe_reason_summary(spec.namespace, spec.code)) is not None
    ]
    if not lines:
        return None
    name = str(specs[0].code)
    step = step_for(name)
    body = "\n".join(lines) if step is None else "\n".join([*lines, "", render(step)])
    return _Topic(name=name, summary=lines[0], body=body)


def topic_names() -> list[str]:
    """Returned to Typer's `autocompletion=` for the topic argument."""
    return list(_TOPICS.keys())


_EXPLAIN_EPILOG = """\
Examples:

  decoy explain modes
    Plain-English description of mask vs generate.

  decoy explain transforms
    The built-in masking transforms with one-line descriptions.

  decoy explain
    No topic -- list every topic with its summary.

See also: decoy --help, decoy list templates.
"""


def _render_topic(state, topic: _Topic) -> None:
    """Print one topic as a Rich Panel."""
    body_text = Text(topic.text(), style="info")
    children = [body_text]
    if topic.see_also:
        children.append(Text(""))
        children.append(
            Text.assemble(
                ("See also:", "hint"),
                " ",
                (", ".join(topic.see_also), "code"),
            )
        )
    title = Text.assemble(("explain: ", "hint"), (topic.name, "accent"))
    state.console.print(
        Panel(
            Group(*children),
            title=title,
            title_align="left",
            border_style="accent",
            subtitle=Text(topic.summary, style="info"),
            subtitle_align="left",
        )
    )


def _render_index(state) -> None:
    """No topic given -- print the index table."""
    state.console.print(accent("Topics:"))
    table = make_table("Topic", "Summary", title=None)
    for topic in _TOPICS.values():
        table.add_row(topic.name, topic.summary)
    state.console.print(table)
    state.console.print()
    state.console.print(
        hint("Tip:"),
        "run",
        code("decoy explain <topic>"),
        info("for the full text."),
    )


def explain(
    topic: str = typer.Argument(
        None,
        help="Which topic to explain. Omit to list every topic.",
        autocompletion=topic_names,
    ),
    json_: bool = typer.Option(
        False,
        "--json",
        help="Emit a structured JSON object instead of a rendered Panel.",
    ),
    quiet: bool = typer.Option(
        False, "--quiet", "-q", help="Suppress stdout. Errors still go to stderr."
    ),
    verbose: bool = typer.Option(
        False, "--verbose", "-v", help="Enable debug-level CLI logs on stderr."
    ),
) -> None:
    """Explain a Decoy concept in plain English.

    Built-in topics: modes, transforms, generation, disguises, output, pipeline,
    yaml, scan, keys, vault, chunked, substrate, differential-privacy, security,
    completion. Run with no topic to see the full list.
    """
    state = setup_output(json_, quiet, verbose)

    if topic is None:
        if state.mode is OutputMode.json:
            emit_json(
                state,
                {
                    "command": "explain",
                    "status": "ok",
                    "topics": [{"name": t.name, "summary": t.summary} for t in _TOPICS.values()],
                },
            )
            return
        if state.mode is OutputMode.quiet:
            return
        _render_index(state)
        return

    found = _find_topic(topic)
    if found is None:
        # The rejected word is never shown; a suggestion is a registry topic.
        guess = get_close_matches(topic, _TOPICS.keys(), n=1, cutoff=0.5)
        advice = _did_you_mean(guess[0]) if guess else _list_topics_hint()
        emit_error(
            state,
            "explain",
            _unknown_topic(),
            hint=None if state.mode is OutputMode.quiet else advice,
            context=error_context(did_you_mean=operands.owned(guess[0]) if guess else None),
        )
        raise typer.Exit(code=EXIT_INPUT)

    if state.mode is OutputMode.json:
        emit_json(
            state,
            {
                "command": "explain",
                "status": "ok",
                "topic": found.name,
                "summary": found.summary,
                "body": found.text(),
                "see_also": list(found.see_also),
            },
        )
        return

    if state.mode is OutputMode.quiet:
        return

    _render_topic(state, found)


EXPLAIN_EPILOG = _EXPLAIN_EPILOG
