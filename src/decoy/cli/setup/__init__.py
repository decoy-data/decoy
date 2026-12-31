"""`decoy setup`: write this box's settings (`$DECOY_HOME/settings.json`)."""

from __future__ import annotations

import json
import sys
from collections.abc import Callable
from enum import Enum
from pathlib import Path
from typing import Any

import typer

from decoy import _resources as host
from decoy._atomic import AtomicWriteError
from decoy._safe_messages import built_or_none
from decoy.cli.exit_codes import EXIT_INPUT, EXIT_RUNTIME
from decoy.cli.setup import _text
from decoy.cli.setup._sections import SECTIONS, STEPS
from decoy.cli.setup._step import SetupAnswers
from decoy.distribution import lock
from decoy.ui import prompt
from decoy.ui.output import OutputMode, emit_error, emit_json, setup_output
from decoy.ui.theme import accent, hint, success

SETTINGS_LOCK = ".settings.lock"
# Only an unreadable or non-JSON/non-object file is replaced; anything else is the user's data.
_UNUSABLE = frozenset({"unreadable", "invalid"})


def _busy() -> Exception:
    return host.ResourceError("settings.json", "busy")


SETUP_EPILOG = """\
Examples:

  decoy setup                 Confirm each value, then write the settings file.

  decoy setup --yes           Write this host's detected values without asking.

  decoy setup --yes --json    Same, with a machine-readable result.

  decoy setup --ner install --yes   Also install spaCy and the NER model.

  decoy setup --ner install --ner-from wheels/ --yes   The same, offline from copied wheels.
"""


class NerAnswer(str, Enum):
    install = "install"
    skip = "skip"


class _Prompter:
    """The two-method prompt shim the steps use (`typer.confirm` behind it)."""

    def __init__(self, state: Any) -> None:
        self._state = state

    def confirm(self, text: str) -> bool:
        return typer.confirm(text, default=False)

    def say(self, text: str) -> None:
        if self._state.mode is OutputMode.default:
            self._state.console.print(text, markup=False)


def _run_steps(state: Any, answers: SetupAnswers) -> dict[str, Any]:
    """Run each step in order; the first failure ends setup with that step's code."""
    from decoy.cli.models import ModelsError, fail

    done: dict[str, Any] = {}
    prompter = _Prompter(state)
    for step in STEPS:
        if state.mode is OutputMode.default and not answers.yes:
            state.console.print(accent(step.title))
        failure: ModelsError | None = None
        try:
            done[step.name] = step.run(prompter, answers)
        except ModelsError as exc:
            failure = exc
        if failure is not None:
            fail(state, "setup", failure)
    return done


def _prompt(label: str, default: str, check: Callable[[str], Any]) -> Any:
    return prompt.ask(label, default=default, check=check)


def _version(existing: dict[str, Any] | None) -> str:
    """Our schema version, unless the file already holds a higher minor of major 1."""
    stored = (existing or {}).get("schema_version", "")
    if stored and int(stored.split(".")[1]) > int(host.SCHEMA_VERSION.split(".")[1]):
        return stored
    return host.SCHEMA_VERSION


def _read_document() -> tuple[dict[str, Any] | None, bool]:
    """The settings document, and whether an unusable one is to be replaced. A link is refused:
    the writer would put a plain file in its place."""
    if host.settings_path().is_symlink():
        raise host.ResourceError(host.SETTINGS_NAME, "linked")
    try:
        return host.load_document(), False
    except host.ResourceError as exc:
        if exc.code not in _UNUSABLE:
            raise  # a readable document we do not understand is refused, never replaced
        return None, True


def _merged(
    owned: object,
    proposed: dict[str, Any],
    values: dict[str, Any],
    usable: dict[str, int | str],
) -> dict[str, Any]:
    """The section to write. A key of the file that can be used stays as it is written there,
    unless the user typed another value. Keys that the section does not own stay too."""
    out = dict(owned) if isinstance(owned, dict) else {}
    for key, value in values.items():
        if key not in usable or value != proposed[key]:
            out[key] = value
    return out


def setup_command(
    yes: bool = typer.Option(
        False, "--yes", "-y", help="Accept the detected or stored values; do not prompt."
    ),
    json_: bool = typer.Option(False, "--json", help="Emit a JSON result instead of text."),
    quiet: bool = typer.Option(
        False, "--quiet", "-q", help="Suppress stdout. Errors still go to stderr."
    ),
    verbose: bool = typer.Option(False, "--verbose", "-v", help="Enable debug logs on stderr."),
    ner: NerAnswer | None = typer.Option(
        None, "--ner", help="Install spaCy and the NER model, or skip it, without asking."
    ),
    ner_from: Path | None = typer.Option(
        None,
        "--ner-from",
        help="Install NER from this model .whl or directory of .whl files (offline; trusted).",
    ),
) -> None:
    """Set this box's max memory and threads for `decoy run`, and offer the NER model.

    Shows what this host reports, asks you to confirm or change it, and writes
    $DECOY_HOME/settings.json (default ~/.decoy/settings.json). Other sections and keys
    already in the file are kept. A flag or environment variable on a single run still
    wins over the file. The models step then offers `decoy models install ner`; it stores
    nothing, and --yes alone never installs it.
    """
    state = setup_output(json_, quiet, verbose)
    if not yes and not sys.stdin.isatty():
        emit_error(state, "setup", _text.needs_terminal())
        raise typer.Exit(code=EXIT_INPUT)
    answers = SetupAnswers(yes, None if ner is None else ner.value, ner_from)
    written: dict[str, Any] = {}
    try:
        stored = host.usable_values(_read_document()[0])
        proposals = []
        for section in SECTIONS:
            proposed = section.propose(stored)
            if not yes:
                state.console.print(accent(section.title))
            values = proposed if yes else section.ask(proposed, _prompt)
            proposals.append((section, section.render(proposed), section.render(values)))
        # The file is read again under the lock, so a change made while the user answered
        # the prompts is merged, not lost. The lock serializes decoy processes only; an
        # editor or another tool writing the file is outside its reach.
        with lock.exclusive(host.decoy_home(), SETTINGS_LOCK, _busy):
            existing, replaced = _read_document()
            doc: dict[str, Any] = dict(existing or {})
            doc["schema_version"] = _version(existing)
            usable = host.usable_values(existing)
            for section, proposed, values in proposals:
                doc[section.name] = _merged(doc.get(section.name), proposed, values, usable)
                written[section.name] = {key: doc[section.name][key] for key in values}
            path = host.write_settings(json.dumps(doc, indent=2) + "\n")
    except host.ResourceError as exc:
        # The reason code picks the text; when the engine cannot load, `built_or_none` gives None
        # for the same failures the lazy SafeMessageError falls back on, and its fixed line shows.
        refusal = built_or_none(lambda code=exc.code: _text.settings_refused(code)) or exc.shown
        emit_error(state, "setup", refusal, code=f"setup_{exc.code}")
        raise typer.Exit(code=EXIT_INPUT) from None
    except AtomicWriteError as exc:
        emit_error(
            state,
            "setup",
            _text.not_written(exc),
            hint=_text.writable_hint(),
        )
        raise typer.Exit(code=EXIT_RUNTIME) from None
    except OSError:
        # Creating the settings lock (or its folder) failed; nothing was written.
        emit_error(
            state,
            "setup",
            _text.lock_not_created(),
            hint=_text.writable_hint(),
        )
        raise typer.Exit(code=EXIT_RUNTIME) from None
    if state.mode is OutputMode.default:
        if replaced:
            state.console.print(hint("note:"), "the existing settings file was unusable; replaced.")
        state.console.print(success("Wrote"), str(path))
    steps = _run_steps(state, answers)
    if state.mode is OutputMode.json:
        emit_json(
            state,
            {
                "command": "setup",
                "status": "ok",
                "settings_path": str(path),
                "schema_version": doc["schema_version"],
                "sections": written,
                "replaced_unusable_file": replaced,
                **steps,
            },
        )
