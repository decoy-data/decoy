"""The text of a usage error: fixed templates, slots filled only from declared objects.

Click puts the typed value into its own messages (`No such option: --tok`, `'ghp_x' is not one
of 'a', 'b'`). A user can type anything on a command line, so none of that text may reach a
sink. `usage_text` never reads `exc.message`, `format_message()`, `str(exc)` or `exc.option_name`.
The words it prints come from three places only: a fixed sentence, a name the command declared
(an option, an argument, a choice, a command), or text the CLI attached to the error itself
(`TypedBadParameter`, `ParameterRefusal`).

Rules consulted: dev-rules 00-universal, development-loop, cross-cutting-concerns, architecture,
testing (plan xa3-plan-v3 section 3).
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, cast

import typer

from decoy._safe_messages import joined, message_of, store_text, token_text

if TYPE_CHECKING:
    from decoy._safe_messages import SafeText

USAGE_CODE = "cli.usage"
# A list of declared words longer than this is left out: the line stays one line.
_MAX_WORDS = 40
_MAX_SUGGESTIONS = 3


class TypedBadParameter(typer.BadParameter):
    """A usage error raised by Decoy code with its own fixed, typed text.

    Click builds its text from the message string, which the guard never reads. The typed text
    is stored on the error and shown as it is. `str(exc)` keeps a fixed fallback.
    """

    def __init__(self, text: object, **kwargs: Any) -> None:
        store_text(self, text, site="ui.usage_text")
        kept = message_of(self)
        super().__init__("invalid value" if kept is None else str(kept), **kwargs)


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


def usage_text(exc: BaseException, command: object) -> "tuple[SafeText, SafeText | None]":
    """`(message, hint)` for a usage error. `command` is the Click command that failed.

    The exception's own context wins when it has one: a group that could not find a word
    reports that group, whatever command was being built. Classes are matched by name, as
    Typer does, so the bundled Click package is never imported.
    """
    from decoy_engine.safe_output import SafeText

    hint = cast("SafeText", SafeText.const("see --help for this command"))
    typed = message_of(exc)
    if typed is not None:
        return typed, hint
    classes = {c.__name__ for c in type(exc).__mro__}
    param = getattr(exc, "param", None)
    owner = getattr(getattr(exc, "ctx", None), "command", None) or command

    if "NoSuchCommand" in classes:
        names = _commands(owner)
        text = cast("SafeText", SafeText.const("No such command"))
        if names is None:
            return text, hint
        listed = SafeText.literal_template("commands: {names}", texts={"names": names})
        return text, cast("SafeText", listed)
    if "NoSuchOption" in classes:
        text = cast("SafeText", SafeText.const("No such option"))
        near = _words(getattr(exc, "possibilities", None))[:_MAX_SUGGESTIONS]
        if not near:
            return text, hint
        did_you_mean = SafeText.literal_template(
            "did you mean {names}? see --help for this command",
            texts={"names": joined([token_text(w) for w in near])},
        )
        return text, cast("SafeText", did_you_mean)
    if "MissingParameter" in classes or "BadParameter" in classes:
        missing = "MissingParameter" in classes
        named = _declared_name(param) if param is not None else None
        if named is None:
            fixed = (
                SafeText.const("Missing parameter") if missing else SafeText.const("Invalid value")
            )
            return cast("SafeText", fixed), hint
        if missing:
            body = SafeText.literal_template("Missing value for {name}", texts={"name": named})
            return cast("SafeText", body), hint
        listed_choices = _choices(param)
        if listed_choices is None:
            body = SafeText.literal_template("Invalid value for {name}", texts={"name": named})
        else:
            body = SafeText.literal_template(
                "Invalid value for {name}; choose from {choices}",
                texts={"name": named, "choices": listed_choices},
            )
        return cast("SafeText", body), hint
    if "BadOptionUsage" in classes:
        return cast("SafeText", SafeText.const("An option is used the wrong way")), hint
    if "BadArgumentUsage" in classes:
        return cast("SafeText", SafeText.const("An argument is used the wrong way")), hint
    if getattr(owner, "commands", None) is not None:
        return cast("SafeText", SafeText.const("Missing command")), hint
    return cast("SafeText", SafeText.const("Too many arguments for this command")), hint
