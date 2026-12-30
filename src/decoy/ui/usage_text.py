"""The text of a usage error: fixed templates, slots filled only from declared objects.

Click puts the typed value into its own messages (`No such option: --tok`, `'ghp_x' is not one
of 'a', 'b'`). A user can type anything on a command line, so none of that text may reach a
sink. `usage_text` never reads `exc.message`, `format_message()`, `str(exc)` or `exc.option_name`.
The words it prints come from three places only: a fixed sentence, a name the command declared
(an option, an argument, a choice, a command), or text the CLI attached to the error itself
(`TypedBadParameter`, `ParameterRefusal`).

The usage boundary must work when the engine cannot load, so `usage_text` falls back to one
fixed sentence and one fixed hint, both plain strings built without the engine.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import TYPE_CHECKING, cast

import typer

from decoy._safe_messages import (
    FallbackText,
    checked_fallback,
    engine_text_or,
    fallback_of,
    fallback_text,
    joined,
    message_of,
    store_builder,
    token_text,
)

if TYPE_CHECKING:
    from decoy_engine.safe_output import SafeText

USAGE_CODE = "cli.usage"
# A list of declared words longer than this is left out: the line stays one line.
_MAX_WORDS = 40
_MAX_SUGGESTIONS = 3
# Shown when the engine cannot build typed text. Plain strings: no engine is needed to write them.
_FIXED_MESSAGE = fallback_text("Invalid command line.")
_FIXED_HINT = fallback_text("see --help for this command")


def safe_text_class() -> "type[SafeText]":
    """The engine's `SafeText`, loaded on first use. A raise site builds its text lazily with
    `lambda: safe_text_class().const("...")`, so the error can be raised without the engine."""
    from decoy_engine.safe_output import SafeText

    return SafeText


class TypedBadParameter(typer.BadParameter):
    """A usage error raised by Decoy code with its own fixed, typed text.

    Click builds its text from the message string, which the guard never reads. `text` is an exact
    zero-argument builder of one `SafeText`. The builder runs in the constructor, behind
    `message_of`, so the error can be raised where the engine cannot load. `.message` is the typed
    text, or `fallback` when it cannot be built. Text that is not a builder is never used.
    """

    def __init__(
        self,
        text: object,
        *,
        fallback: FallbackText = _FIXED_MESSAGE,
        ctx: typer.Context | None = None,
        param_hint: str | None = None,
    ) -> None:
        fallback = checked_fallback(fallback, site="TypedBadParameter.fallback")
        # Only a builder is text. It runs here, behind `message_of`, so `.message` (which Click's
        # prompt retry prints) is the real text with the engine and `fallback` without it.
        kept = None
        if callable(text):
            store_builder(self, text, fallback)
            kept = message_of(self)
        super().__init__(fallback if kept is None else str(kept), ctx=ctx, param_hint=param_hint)


class NoSuchCommand(typer.BadParameter.__base__):  # type: ignore[misc, name-defined]
    """A word the group has no command for. It replaces Click's plain `UsageError`, whose text
    holds the typed word, so the one place that knows the cause says it by class."""

    def __init__(self, ctx: object) -> None:
        super().__init__("no such command", ctx)


def as_unknown_command(exc: BaseException) -> BaseException:
    """`NoSuchCommand` for a plain usage error raised while a group looked a command up.

    Call it only where a group resolved a word, so a plain `UsageError` there means that word
    is not a command. Any other class (a bad option, say) keeps its own.
    """
    if type(exc).__name__ != "UsageError":
        return exc
    return NoSuchCommand(getattr(exc, "ctx", None))


def _words(value: object) -> list[str]:
    return [w for w in value if isinstance(w, str)] if isinstance(value, (list, tuple)) else []


def _declared_name(param: object) -> "SafeText | None":
    """The longest option spelling the parameter declared, or its argument name. Else None."""
    opts = _words(getattr(param, "opts", None))
    if opts:
        return token_text(max(opts, key=len))
    argument = getattr(param, "human_readable_name", None)
    return token_text(argument) if isinstance(argument, str) and argument else None


def _choices(param: object) -> "SafeText | None":
    words = _words(getattr(getattr(param, "type", None), "choices", None))
    if not words or len(words) > _MAX_WORDS:
        return None
    return joined([token_text(w) for w in words])


def _commands(command: object) -> "SafeText | None":
    registered = getattr(command, "commands", None)
    if not isinstance(registered, dict):
        return None
    words = [
        name
        for name, sub in registered.items()
        if isinstance(name, str) and not name.startswith("_") and not getattr(sub, "hidden", False)
    ]
    return joined([token_text(w) for w in words[:_MAX_WORDS]]) if words else None


_Builder = Callable[[BaseException, object], "tuple[SafeText, SafeText]"]


def _hint() -> "SafeText":
    return cast("SafeText", safe_text_class().const("see --help for this command"))


def _no_such_command(exc: BaseException, owner: object) -> "tuple[SafeText, SafeText]":
    text = safe_text_class()
    message = cast("SafeText", text.const("No such command"))
    names = _commands(owner)
    if names is None:
        return message, _hint()
    listed = text.literal_template("commands: {names}", texts={"names": names})
    return message, cast("SafeText", listed)


def _no_such_option(exc: BaseException, owner: object) -> "tuple[SafeText, SafeText]":
    text = safe_text_class()
    message = cast("SafeText", text.const("No such option"))
    near = _words(getattr(exc, "possibilities", None))[:_MAX_SUGGESTIONS]
    if not near:
        return message, _hint()
    did_you_mean = text.literal_template(
        "did you mean {names}? see --help for this command",
        texts={"names": joined([token_text(w) for w in near])},
    )
    return message, cast("SafeText", did_you_mean)


def _missing_parameter(exc: BaseException, owner: object) -> "tuple[SafeText, SafeText]":
    text = safe_text_class()
    named = _declared_name(getattr(exc, "param", None))
    if named is None:
        return cast("SafeText", text.const("Missing parameter")), _hint()
    body = text.literal_template("Missing value for {name}", texts={"name": named})
    return cast("SafeText", body), _hint()


def _bad_parameter(exc: BaseException, owner: object) -> "tuple[SafeText, SafeText]":
    text = safe_text_class()
    param = getattr(exc, "param", None)
    named = _declared_name(param)
    if named is None:
        return cast("SafeText", text.const("Invalid value")), _hint()
    listed = _choices(param)
    if listed is None:
        body = text.literal_template("Invalid value for {name}", texts={"name": named})
    else:
        body = text.literal_template(
            "Invalid value for {name}; choose from {choices}",
            texts={"name": named, "choices": listed},
        )
    return cast("SafeText", body), _hint()


def _bad_option_usage(exc: BaseException, owner: object) -> "tuple[SafeText, SafeText]":
    return cast("SafeText", safe_text_class().const("An option is used the wrong way")), _hint()


def _bad_argument_usage(exc: BaseException, owner: object) -> "tuple[SafeText, SafeText]":
    return cast("SafeText", safe_text_class().const("An argument is used the wrong way")), _hint()


# Click classes matched by name, as Typer does, so the bundled Click package is never imported.
# Order matters: `MissingParameter` is a `BadParameter`, so it comes first.
_BUILDERS: tuple[tuple[str, _Builder], ...] = (
    ("NoSuchCommand", _no_such_command),
    ("NoSuchOption", _no_such_option),
    ("MissingParameter", _missing_parameter),
    ("BadParameter", _bad_parameter),
    ("BadOptionUsage", _bad_option_usage),
    ("BadArgumentUsage", _bad_argument_usage),
)


def _typed_usage_text(exc: BaseException, command: object) -> "tuple[SafeText, SafeText]":
    typed = message_of(exc)
    if typed is not None:
        return typed, _hint()
    classes = {c.__name__ for c in type(exc).__mro__}
    # The exception's own context wins when it has one: a group that could not find a word
    # reports that group, whatever command was being built.
    owner = getattr(getattr(exc, "ctx", None), "command", None) or command
    for name, build in _BUILDERS:
        if name in classes:
            return build(exc, owner)
    text = safe_text_class()
    if getattr(owner, "commands", None) is not None:
        return cast("SafeText", text.const("Missing command")), _hint()
    return cast("SafeText", text.const("Too many arguments for this command")), _hint()


def usage_text(
    exc: BaseException, command: object
) -> "tuple[SafeText | FallbackText, SafeText | FallbackText]":
    """`(message, hint)` for a usage error. `command` is the Click command that failed.

    Without the engine the pair is one fixed sentence and one fixed hint (the error's own fixed
    fallback when it carries one), so a usage error is still written, with exit 2.
    """
    fixed = (fallback_of(exc) or _FIXED_MESSAGE, _FIXED_HINT)
    return engine_text_or(lambda: _typed_usage_text(exc, command), fixed)


def _takes(command: object, word: str) -> int:
    """How many following words the option `word` of `command` consumes. An unknown one takes none."""
    for param in getattr(command, "params", ()):
        if word in (*getattr(param, "opts", ()), *getattr(param, "secondary_opts", ())):
            flag = getattr(param, "is_flag", False) or getattr(param, "count", False)
            return 0 if flag else getattr(param, "nargs", 1)
    return 0


def json_requested(command: object, args: list[str]) -> bool:
    """Whether the typed tokens hold the `--json` switch, so a refusal is one document wherever it
    stands, also after a word that broke parsing. An option's value is not the switch, and `--`
    ends the options. A hidden default command lends its options to its group."""
    words = iter(args)
    skip = 0
    for word in words:
        if skip:
            skip -= 1
            continue
        if word == "--":
            break
        if word == "--json":
            return True
        commands = getattr(command, "commands", {})
        if word.startswith("-"):
            owners = [command, *(c for n, c in commands.items() if n.startswith("_"))]
            skip = next((n for n in (_takes(o, word) for o in owners) if n), 0)
        elif word in commands:
            command = commands[word]
    return False
