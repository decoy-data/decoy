"""`decoy list KIND` and `decoy show KIND [NAME]` -- one reference vocabulary.

S3b of the CLI redesign folds the former `strategies`/`providers`/`checksums`/
`validators` sub-apps, the `templates list`/`show` pair, and `schema` into two
verbs over the engine registries:

  decoy list KIND         KIND in {strategies, providers, checksums,
                          validators, templates, disguises,
                          generate-types, faker-types, codesets}
  decoy show KIND [NAME]  KIND in {strategy, provider, template} (NAME required)
                          plus `show schema` (no NAME, `--output` accepted)

Both verbs are thin dispatch tables onto the existing per-registry readers
(cockpit's `_strategies_list`/`_providers_list`/`_checksums_list`/
`_validators_list`/`_generate_types_list`/`_faker_types_list`/`_codesets_list`/
`_strategies_inspect`/`_providers_inspect`, templates' `_list`/`_show`, and the
`schema` body). `list disguises` is defined here: it enumerates the engine's
regulatory Disguise bundles via the public `decoy_engine.disguises.load_disguises`
export.

The dispatched readers' option defaults are `typer.OptionInfo`, not bools, so
the dispatcher always calls them with CONCRETE `json_`/`quiet`/`verbose` values.
"""

from __future__ import annotations

from difflib import get_close_matches
from pathlib import Path
from typing import TYPE_CHECKING, Callable, Optional, cast

import typer

from decoy import operands
from decoy._safe_messages import fallback_text, token_text
from decoy._safe_slots import token_slot
from decoy.cli.cockpit import (
    _checksums_list,
    _codesets_list,
    _faker_types_list,
    _generate_types_list,
    _providers_inspect,
    _providers_list,
    _strategies_inspect,
    _strategies_list,
    _validators_list,
)
from decoy.cli.exit_codes import EXIT_INPUT
from decoy.cli.schema import schema as _schema
from decoy.cli.templates import _list as _templates_list
from decoy.cli.templates import _show as _templates_show
from decoy.ui.output import OutputMode, emit_error, emit_json, error_context, setup_output
from decoy.ui.table import make_table
from decoy.ui.theme import accent, code, hint

if TYPE_CHECKING:
    from decoy._safe_messages import SafeText

# ---------------------------------------------------------------------------
# list disguises -- new reader over the engine's Disguise bundles (H8)
# ---------------------------------------------------------------------------


def _disguises_list(json_: bool, quiet: bool, verbose: bool) -> None:
    """List every regulatory Disguise bundle shipped by the engine.

    Reads the LIVE bundle catalogue via the public
    `decoy_engine.disguises.load_disguises` export -- the bundle ids
    (`hipaa`, `gdpr`, ...) and field-rule counts are whatever the engine
    ships, never hardcoded here.
    """
    state = setup_output(json_, quiet, verbose)

    # Read the REAL engine bundle catalogue at runtime.
    from decoy_engine.disguises import load_disguises

    bundles = sorted(load_disguises(), key=lambda d: d.id)
    entries = [{"id": d.id, "name": d.name, "rules": len(d.field_rules)} for d in bundles]

    if state.mode is OutputMode.json:
        emit_json(
            state,
            {
                "command": "list disguises",
                "status": "ok",
                "count": len(entries),
                "disguises": entries,
            },
        )
        return

    if state.mode is OutputMode.quiet:
        return

    state.console.print(accent(f"Registered disguise bundles ({len(entries)}):"))
    table = make_table("Id", "Name", "Rules")
    for e in entries:
        table.add_row(e["id"], e["name"], str(e["rules"]))
    state.console.print(table)
    state.console.print()
    # `init --preset` takes template names, not disguise ids; the two sets differ.
    state.console.print(
        hint("Tip:"),
        code("decoy init --preset"),
        "takes a name from",
        code("decoy list templates") + ";",
        code("decoy explain disguises"),
        "shows how a disguise id is used.",
    )


# ---------------------------------------------------------------------------
# list KIND
# ---------------------------------------------------------------------------

# KIND -> reader. Every reader takes concrete (json_, quiet, verbose) bools.
_LIST_READERS: dict[str, Callable[[bool, bool, bool], None]] = {
    "strategies": _strategies_list,
    "providers": _providers_list,
    "checksums": _checksums_list,
    "validators": _validators_list,
    "templates": _templates_list,
    "disguises": _disguises_list,
    "generate-types": _generate_types_list,
    "faker-types": _faker_types_list,
    "codesets": _codesets_list,
}

_LIST_KINDS = tuple(_LIST_READERS)

_LIST_EPILOG = f"""\
Examples:

  decoy list strategies
    Every registered mask strategy with its class.

  decoy list providers --json
    Every registered provider (mask `provider:` and generate `type: provider` columns), as JSON.

  decoy list disguises
    The regulatory Disguise bundles (hipaa, gdpr, ...) with rule counts.

  decoy list generate-types
    Every generate column type with its required and optional options.

  decoy list faker-types
    Every value a generate column's `faker_type` accepts.

  decoy list codesets
    Every shipped code set a `lookup` column or the `code_set` strategy accepts.

Kinds: {", ".join(_LIST_KINDS)}.

See also: decoy show, decoy explain.
"""


def list_(
    kind: str = typer.Argument(
        ...,
        metavar="KIND",
        help=f"What to list: {'|'.join(_LIST_KINDS)}.",
    ),
    json_: bool = typer.Option(
        False, "--json", help="Emit the listing as a JSON envelope instead of a table."
    ),
    quiet: bool = typer.Option(
        False, "--quiet", "-q", help="Suppress stdout. Errors still go to stderr."
    ),
    verbose: bool = typer.Option(
        False, "--verbose", "-v", help="Enable debug-level CLI logs on stderr."
    ),
) -> None:
    """List the contents of one engine registry (full text set below from the kinds table)."""
    reader = _LIST_READERS.get(kind)
    if reader is None:
        _reject_kind(
            kind,
            verb="list",
            valid=_LIST_KINDS,
            json_=json_,
            quiet=quiet,
            verbose=verbose,
        )
    # Concrete bools: the readers' own defaults are typer.OptionInfo.
    reader(json_, quiet, verbose)


# The kinds in the command help come from the reader table, not a second literal list.
list_.__doc__ = (
    "List the contents of one engine registry.\n\n"
    f"    One verb over the live registries. Kinds: {', '.join(_LIST_KINDS)}.\n    "
)


# ---------------------------------------------------------------------------
# show KIND [NAME]
# ---------------------------------------------------------------------------

# KIND -> inspector for kinds that HAVE a per-item detail view. Each takes
# (name, json_, quiet, verbose).
_SHOW_DETAIL: dict[str, Callable[[str, bool, bool, bool], None]] = {
    "strategy": _strategies_inspect,
    "provider": _providers_inspect,
    "template": _templates_show,  # called with its own `--yaml` choice in `show`
}

# List-only kinds: they appear in `list` but have no detail object (L3).
_SHOW_NO_DETAIL = ("checksum", "validator")

# All KINDs `show` recognises (for the unknown-kind error + cross-suggest).
_SHOW_KINDS = (*_SHOW_DETAIL, *_SHOW_NO_DETAIL, "schema")

# English is irregular (`strategy` -> `strategies`), so map the singular/plural
# pairing explicitly rather than appending/stripping an `s`.
_SINGULAR_TO_PLURAL = {
    "strategy": "strategies",
    "provider": "providers",
    "template": "templates",
    "checksum": "checksums",
    "validator": "validators",
    "generate-type": "generate-types",
    "faker-type": "faker-types",
    "codeset": "codesets",
}
_PLURAL_TO_SINGULAR = {v: k for k, v in _SINGULAR_TO_PLURAL.items()}

_SHOW_EPILOG = """\
Examples:

  decoy show strategy fpe
    Details for one mask strategy.

  decoy show provider person_name --json
    One provider's capability matrix as JSON.

  decoy show template hipaa > pipeline.decoy
    Dump one bundled template to stdout as .decoy text.

  decoy show template hipaa --yaml > pipeline.yaml
    The same template as YAML.

  decoy show schema -o decoy.schema.json
    Write the PipelineConfig JSON Schema to a file.

Kinds: strategy, provider, template (NAME required); schema (no NAME).

See also: decoy list, decoy validate.
"""


# Typed refusal text of `show`. A kind reaching these is one of the closed `_SHOW_KINDS`; the NAME
# is typed by the user, so it goes through the display rule.


def _typed(text: object) -> SafeText:
    return cast("SafeText", text)


def _no_detail_view(kind: str) -> SafeText:
    from decoy_engine.safe_output import SafeText

    return _typed(
        SafeText.literal_template(
            "no detail view for {kind}; detail exists for strategy/provider/template/schema.",
            names={"kind": token_slot(kind)},
        )
    )


def _list_them(plural: str) -> SafeText:
    from decoy_engine.safe_output import SafeText

    return _typed(
        SafeText.literal_template(
            "list them with decoy list {plural}.", names={"plural": token_slot(plural)}
        )
    )


def _needs_a_name(kind: str) -> SafeText:
    from decoy_engine.safe_output import SafeText

    return _typed(
        SafeText.literal_template("show {kind} requires a NAME.", names={"kind": token_slot(kind)})
    )


def _list_available(plural: str) -> SafeText:
    from decoy_engine.safe_output import SafeText

    return _typed(
        SafeText.literal_template(
            "list the available ones with decoy list {plural}.",
            names={"plural": token_slot(plural)},
        )
    )


def show(
    kind: str = typer.Argument(
        ...,
        metavar="KIND",
        help="What to show: strategy|provider|template (needs NAME), or schema.",
    ),
    name: Optional[str] = typer.Argument(
        None,
        metavar="[NAME]",
        help="Which item to show. Required for strategy/provider/template; omit for schema.",
    ),
    output: Optional[Path] = typer.Option(
        None,
        "--output",
        "-o",
        help="(schema only) Write the schema to this file instead of stdout.",
        show_default=False,
    ),
    json_: bool = typer.Option(False, "--json", help="Emit a JSON record instead of human output."),
    yaml_: bool = typer.Option(
        False,
        "--yaml",
        help="(template only) Print the YAML body instead of the .decoy body. Any other kind: exit 2.",
    ),
    quiet: bool = typer.Option(
        False, "--quiet", "-q", help="Suppress stdout. Errors still go to stderr."
    ),
    verbose: bool = typer.Option(
        False, "--verbose", "-v", help="Enable debug-level CLI logs on stderr."
    ),
) -> None:
    """Show detail for one reference item.

    `show strategy|provider|template NAME` gives per-item detail; `show schema`
    prints the PipelineConfig JSON Schema (`--output` writes it to a file).
    Note: `decoy scan show SCAN FIELD` is a different `show` -- it reports a
    field from a saved scan, not a reference item.
    """
    if kind == "schema":
        # schema takes no NAME and uniquely accepts --output. Concrete bools.
        if name is not None:
            state = setup_output(json_, quiet, verbose)
            # The NAME is the user's own argv and can be a secret or a credential URL, so the
            # refusal is fixed usage text that never echoes it.
            msg = fallback_text("`show schema` takes no NAME; use `show schema [--output FILE]`.")
            emit_error(state, "show schema", msg)
            raise typer.Exit(code=EXIT_INPUT)
        _schema(output=output, json_=json_, quiet=quiet, verbose=verbose)
        return

    if kind in _SHOW_NO_DETAIL:
        state = setup_output(json_, quiet, verbose)
        plural = _SINGULAR_TO_PLURAL[kind]
        emit_error(
            state,
            "show",
            _no_detail_view(kind),
            hint=_list_them(plural),
            context=error_context(kind=operands.owned(_entry(kind, _SHOW_NO_DETAIL))),
        )
        raise typer.Exit(code=EXIT_INPUT)

    inspector = _SHOW_DETAIL.get(kind)
    if inspector is None:
        _reject_kind(
            kind,
            verb="show",
            valid=_SHOW_KINDS,
            json_=json_,
            quiet=quiet,
            verbose=verbose,
        )

    if name is None:
        state = setup_output(json_, quiet, verbose)
        plural = _SINGULAR_TO_PLURAL[kind]
        emit_error(
            state,
            "show",
            _needs_a_name(kind),
            hint=_list_available(plural),
            context=error_context(kind=operands.owned(_entry(kind, _SHOW_DETAIL))),
        )
        raise typer.Exit(code=EXIT_INPUT)

    # Concrete bools: the inspectors' own defaults are typer.OptionInfo.
    if kind == "template":
        _templates_show(name, json_, yaml_, quiet, verbose)
        return
    inspector(name, json_, quiet, verbose)


# ---------------------------------------------------------------------------
# shared unknown-kind error (with singular/plural cross-suggest)
# ---------------------------------------------------------------------------


def _entry(kind: str, registry: object) -> str:
    """The registry's own key equal to `kind`: the word comes from the registry, not the command line."""
    return next(key for key in registry if key == kind)  # type: ignore[attr-defined]


def _pick_command(pick: tuple[str, str, bool]) -> SafeText:
    """`decoy <verb> <kind>` (and ` NAME` for a detail kind), every word from the registries."""
    from decoy_engine.safe_output import SafeText

    base = SafeText.literal_template(
        "decoy {verb} {kind}", names={"verb": token_slot(pick[0]), "kind": token_slot(pick[1])}
    )
    return _typed(
        SafeText.literal_template("{base} NAME", texts={"base": base}) if pick[2] else base
    )


def _kinds_hint(
    verb: str, valid: tuple[str, ...], pick: Optional[tuple[str, str, bool]]
) -> SafeText:
    """`did you mean decoy <verb> <kind>? valid kinds for <verb>: a, b.` from registry names."""
    from decoy_engine.safe_output import SafeText

    from decoy._safe_messages import joined, token_text

    kinds = joined([token_text(k) for k in valid])
    if pick is None:
        return _typed(
            SafeText.literal_template(
                "valid kinds for {verb}: {kinds}.",
                names={"verb": token_slot(verb)},
                texts={"kinds": kinds},
            )
        )
    cmd = _pick_command(pick)
    return _typed(
        SafeText.literal_template(
            "did you mean {cmd}? valid kinds for {verb}: {kinds}.",
            names={"verb": token_slot(verb)},
            texts={"cmd": cmd, "kinds": kinds},
        )
    )


def _reject_kind(
    kind: str,
    *,
    verb: str,
    valid: tuple[str, ...],
    json_: bool,
    quiet: bool,
    verbose: bool,
) -> None:
    """Emit a clean EXIT_INPUT naming the valid kinds and raise. Never returns.

    Cross-suggests the right verb for a singular/plural slip: `list strategy`
    hints `list strategies`; `show strategies` hints `show strategy NAME`.
    """
    from decoy_engine.safe_output import SafeText

    state = setup_output(json_, quiet, verbose)

    # Singular/plural cross-suggest: `list KIND` wants plurals, `show KIND`
    # wants the singular (and shows a NAME placeholder for detail kinds).
    # (verb, kind, needs_name): every part comes from the registries or the closed verbs.
    pick: Optional[tuple[str, str, bool]] = None
    if verb == "list" and _SINGULAR_TO_PLURAL.get(kind) in valid:
        # A singular typed at `list`, e.g. `list strategy` -> `list strategies`.
        pick = ("list", _SINGULAR_TO_PLURAL[kind], False)
    elif verb == "show" and _PLURAL_TO_SINGULAR.get(kind) in valid:
        # A plural typed at `show`, e.g. `show strategies` -> `show strategy NAME`.
        singular = _PLURAL_TO_SINGULAR[kind]
        pick = ("show", singular, singular in _SHOW_DETAIL)
    else:
        close = get_close_matches(kind, valid, n=1, cutoff=0.6)
        if close:
            pick = (verb, close[0], verb == "show" and close[0] in _SHOW_DETAIL)

    emit_error(
        state,
        verb,
        _typed(SafeText.const("unknown kind")),
        hint=_kinds_hint(verb, valid, pick),
        context=error_context(
            valid_kinds=[token_text(k) for k in valid],
            did_you_mean=None if pick is None else _pick_command(pick),
        ),
    )
    raise typer.Exit(code=EXIT_INPUT)


LIST_EPILOG = _LIST_EPILOG
SHOW_EPILOG = _SHOW_EPILOG

__all__ = ["LIST_EPILOG", "SHOW_EPILOG", "list_", "show"]
