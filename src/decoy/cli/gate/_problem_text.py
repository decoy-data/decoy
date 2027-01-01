"""The fixed text of a config problem and of a compile warning, never the engine's prose."""

from __future__ import annotations

from typing import TYPE_CHECKING, Protocol, cast

from decoy._config_file import ConfigProblem, place_text

if TYPE_CHECKING:
    from decoy_engine.config import PipelineConfigError
    from decoy_engine.safe_output import SafeText


class _CodedProblem(Protocol):
    """What `problem_text` reads: the code. A loader problem also carries its typed text builder."""

    @property
    def code(self) -> str: ...


def problem_text(problem: _CodedProblem, config: object = None) -> SafeText:
    """The text of one config problem: its code's fixed catalog summary, never the engine's prose.

    The engine writes a table, column or source name into the prose of some refusals, so only
    the catalog entry for the code shows; the place is the finding's `Loc`. A code the catalog
    does not know gets one fixed line. Only the loader codes `is_checked_text_code` names show their
    own text, and only as the typed text the producer built (`ConfigProblem.safe`), led by the line
    and column. A problem with no typed text, and `lang.config`, get the catalog summary. This is
    the only reader of a config problem's text.
    """
    from decoy_engine.safe_output import SafeText, safe_reason_summary

    from decoy._text_codes import is_checked_text_code

    code = str(problem.code)
    location = getattr(problem, "location", None)
    if config is not None and isinstance(location, str):
        from decoy.cli.gate._loader_text import loader_text

        named = loader_text(code, location, config)
        if named is not None:
            return named
    if is_checked_text_code(code) and isinstance(problem, ConfigProblem) and problem.safe:
        return place_text(problem.safe(), problem.position)
    namespace, _, rest = code.partition(".")
    summary = safe_reason_summary("config", code) or (
        safe_reason_summary(namespace, rest) if rest else None
    )
    if summary is not None:
        return cast("SafeText", summary)
    return cast("SafeText", SafeText.const("The config has an error at this place."))


def schema_refusal_text(refusal: PipelineConfigError, config: object) -> SafeText:
    """The schema refusal as one typed line: `<place>: <summary> [<code>]` for each problem, `, ` apart.

    The summary is `problem_text`, so a command that shows the refusal never reads the engine's
    own text. A summary that is not typed text is a sink miss and shows its label.
    """
    from decoy_engine.safe_output import SafeText

    from decoy._display import Loc
    from decoy._safe_messages import checked, joined, loc_text, token_text

    parts: list[SafeText] = []
    for problem in refusal.problems:
        text = checked(problem_text(problem, config), site="cli.schema_refusal", exc=refusal)
        place = Loc.parse(problem.location, config)
        if place is not None:
            text = cast(
                "SafeText",
                SafeText.literal_template(
                    "{place}: {text}", texts={"place": loc_text(place), "text": text}
                ),
            )
        parts.append(
            cast(
                "SafeText",
                SafeText.literal_template(
                    "{text} [{code}]", texts={"text": text, "code": token_text(str(problem.code))}
                ),
            )
        )
    if not parts:
        return cast(
            "SafeText",
            SafeText.const("The pipeline was refused. Run `decoy validate` on it to see why."),
        )
    return joined(parts)


def config_failure_text(exc: Exception, config: object) -> SafeText:
    """The text for any failure of `parse_pipeline_config`: a schema refusal shows each problem
    as `<place>: <summary> [<code>]`, anything else its typed text or closed label."""
    from decoy_engine.config import PipelineConfigError

    from decoy._safe_messages import failure_text

    if isinstance(exc, PipelineConfigError):
        return schema_refusal_text(exc, config)
    return failure_text(exc)


def compile_warning_text() -> SafeText:
    """The one fixed line for a compile warning; the engine's own text can name a value."""
    from decoy_engine.safe_output import SafeText

    return cast("SafeText", SafeText.const("The plan compiled with a warning."))
