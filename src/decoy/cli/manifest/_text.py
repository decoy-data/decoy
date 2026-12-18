"""Typed refusal text for a `ManifestError` (F31 AC3b-2).

`cli.evidence.ManifestError` keeps its plain `message` for library callers and string-view tests.
What a command prints is the typed text built here and stored on the error, so a producer's
words are checked literals with name, path and count slots, never an assembled string. A table
key shows by the one name rule (`<withheld>` unless it is a bare word). A file shows only when
its whole spelling is a local path; a URL-shaped one shows no location at all.

Each builder takes plain strings and is run lazily by `store_builder`, so an error can be raised
on an install where the engine cannot load; the fixed fallback then shows instead. The set of
rule sentences is closed: a rule not in `_rules` shows the generic one.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, cast

from decoy._safe_messages import coded, file_name_text, name_text, path_text, token_text

if TYPE_CHECKING:
    from decoy_engine.safe_output import SafeText


def _rules() -> dict[str, SafeText]:
    from decoy_engine.safe_output import SafeText

    return {
        "is required": cast("SafeText", SafeText.const("is required")),
        "must be a non-empty string": cast(
            "SafeText", SafeText.const("must be a non-empty string")
        ),
        "must be a string": cast("SafeText", SafeText.const("must be a string")),
        "must be a string or null": cast("SafeText", SafeText.const("must be a string or null")),
        "must be an object": cast("SafeText", SafeText.const("must be an object")),
        "must be a list": cast("SafeText", SafeText.const("must be a list")),
        "must be an integer": cast("SafeText", SafeText.const("must be an integer")),
        "must be an integer or null": cast(
            "SafeText", SafeText.const("must be an integer or null")
        ),
        "must be a non-empty string or null": cast(
            "SafeText", SafeText.const("must be a non-empty string or null")
        ),
        "must be any value": cast("SafeText", SafeText.const("must be any value")),
        "is required with path_base": cast(
            "SafeText", SafeText.const("is required with path_base")
        ),
        "must be absent or project": cast("SafeText", SafeText.const("must be absent or project")),
        "must be a supported schema version": cast(
            "SafeText", SafeText.const("must be a supported schema version")
        ),
    }


def known_rules() -> frozenset[str]:
    """The rule sentences `malformed` can name (a guard test reads this)."""
    return frozenset(_rules())


def _field_text(parts: tuple[str, ...]) -> SafeText:
    """The field as dotted typed text. Every segment, the table key included, goes through the
    bare-name rule on its own, so a key such as `*` or `[0]` shows `<withheld>`, never as syntax."""
    from decoy_engine.safe_output import SafeText

    out = name_text(parts[0])
    for part in parts[1:]:
        out = cast(
            "SafeText",
            SafeText.literal_template(
                "{head}.{tail}", texts={"head": out, "tail": name_text(part)}
            ),
        )
    return out


def malformed(parts: tuple[str, ...], rule: str) -> SafeText:
    """`evidence manifest is malformed: `<field>` <rule>.`; `rule` is one of `known_rules`."""
    from decoy_engine.safe_output import SafeText

    sentence = _rules().get(rule)
    if sentence is None:
        sentence = cast("SafeText", SafeText.const("is not valid"))
    return cast(
        "SafeText",
        SafeText.literal_template(
            "evidence manifest is malformed: `{field}` {rule}.",
            texts={"field": _field_text(parts), "rule": sentence},
        ),
    )


def top_level_object() -> SafeText:
    from decoy_engine.safe_output import SafeText

    return cast(
        "SafeText",
        SafeText.const("evidence manifest is malformed: the top level must be a JSON object."),
    )


def outside_project(parts: tuple[str, ...]) -> SafeText:
    from decoy_engine.safe_output import SafeText

    return cast(
        "SafeText",
        SafeText.literal_template(
            "evidence manifest is malformed: `{field}` must name a file inside the project, "
            'written with "/".',
            texts={"field": _field_text(parts)},
        ),
    )


def _head(manifest: str | None) -> SafeText:
    """The manifest as the subject of a sentence: its file name, else `the manifest`."""
    from decoy_engine.safe_output import SafeText

    where = None if manifest is None else file_name_text(manifest)
    if where is None:
        return cast("SafeText", SafeText.const("the manifest"))
    return cast("SafeText", SafeText.literal_template("{where}", texts={"where": where}))


def file_not_found(path: str) -> SafeText:
    from decoy_engine.safe_output import SafeText

    where = path_text(path)
    if where is None:
        return cast("SafeText", SafeText.const("evidence file not found."))
    return cast(
        "SafeText",
        SafeText.literal_template("evidence file not found: {where}", texts={"where": where}),
    )


def unreadable(path: str, kind: str) -> SafeText:
    """`could not read <path>: <class name>`; `kind` is the exception class name."""
    from decoy_engine.safe_output import SafeText

    where = path_text(path)
    if where is None:
        return cast(
            "SafeText",
            SafeText.literal_template(
                "could not read the manifest: {kind}", texts={"kind": token_text(kind)}
            ),
        )
    return cast(
        "SafeText",
        SafeText.literal_template(
            "could not read {where}: {kind}", texts={"where": where, "kind": token_text(kind)}
        ),
    )


def unparsable(path: str) -> SafeText:
    """`could not parse <file> as JSON: <fixed reason>`; no file shown for a URL-shaped path."""
    from decoy_engine.safe_output import SafeText

    where = file_name_text(path)
    if where is None:
        return cast("SafeText", SafeText.const("could not parse the manifest as JSON"))
    return cast(
        "SafeText",
        SafeText.literal_template(
            "could not parse {where} as JSON: not valid JSON", texts={"where": where}
        ),
    )


def project_flag(code: str, project: str) -> SafeText:
    """`<code>: cannot use --project <path>`."""
    from decoy_engine.safe_output import SafeText

    where = path_text(project)
    if where is None:
        body = cast("SafeText", SafeText.const("cannot use --project"))
    else:
        body = cast(
            "SafeText",
            SafeText.literal_template("cannot use --project {where}", texts={"where": where}),
        )
    return coded(code, body)


def project_not_found(manifest: str | None, outside: bool) -> SafeText:
    """The manifest was written outside a project, or no marker sits above it."""
    from decoy_engine.safe_output import SafeText

    if outside:
        return cast(
            "SafeText",
            SafeText.literal_template(
                "{head} was written outside its Decoy project; pass --project with the project "
                "folder.",
                texts={"head": _head(manifest)},
            ),
        )
    return cast(
        "SafeText",
        SafeText.literal_template(
            "{head} records paths relative to a Decoy project, and no project marker was found "
            "above it; pass --project with the project folder.",
            texts={"head": _head(manifest)},
        ),
    )


def project_mismatch(manifest: str | None) -> SafeText:
    from decoy_engine.safe_output import SafeText

    return cast(
        "SafeText",
        SafeText.literal_template(
            "{head} is not where its run wrote it in this Decoy project (another project or "
            "another place); verify it where the run wrote it.",
            texts={"head": _head(manifest)},
        ),
    )
