"""The fixed text of every `decoy models` refusal, as typed text.

Each sentence is written once here, from a literal. A model name, a version or a package name
reaches the text only through a checked slot. Nothing an installer printed, no index URL and no
user path goes in one.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import TYPE_CHECKING, cast

from decoy._safe_messages import joined
from decoy._safe_slots import name_slot, token_slot

if TYPE_CHECKING:
    from decoy._safe_messages import SafeText


def _typed(text: object) -> SafeText:
    return cast("SafeText", text)


def pip_missing() -> SafeText:
    from decoy_engine.safe_output import SafeText

    return _typed(SafeText.const("this interpreter has no pip, and uv is not on PATH."))


def uv_route() -> SafeText:
    """The pinned default model wheel, written out as a literal. `tests/unit/models` checks it
    against the engine's pin, so a repin that moves the URL fails there."""
    from decoy_engine.safe_output import SafeText

    return _typed(
        SafeText.const(
            "install Decoy with: uv tool install 'decoy-cli[ner]' --with "
            "https://github.com/explosion/spacy-models/releases/download/"
            "en_core_web_sm-3.8.0/en_core_web_sm-3.8.0-py3-none-any.whl"
        )
    )


def managed_runtime() -> SafeText:
    from decoy_engine.safe_output import SafeText

    return _typed(
        SafeText.const(
            "the signed bundle includes en_core_web_sm; other models need a source install."
        )
    )


def installer_failed(code: int) -> SafeText:
    from decoy_engine.safe_output import SafeText

    return _typed(
        SafeText.literal_template(
            "the installer exited with code {code}; nothing was rolled back.",
            names={"code": token_slot(str(code))},
        )
    )


def check_network() -> SafeText:
    from decoy_engine.safe_output import SafeText

    return _typed(
        SafeText.const(
            "check the network or pass --from with a wheel directory; reinstall Decoy to "
            "restore the environment."
        )
    )


def model_does_not_load(model: str, reason: object) -> SafeText:
    from decoy_engine.safe_output import SafeText

    return _typed(
        SafeText.literal_template(
            "the packages installed but {model} does not load here ({reason}).",
            names={"model": name_slot(model), "reason": token_slot(str(reason))},
        )
    )


def pinned_model_hint() -> SafeText:
    from decoy_engine.safe_output import SafeText

    return _typed(
        SafeText.const(
            "install the model wheel pinned for this spaCy; reinstall Decoy to restore the "
            "environment."
        )
    )


def env_changed(moved: Sequence[tuple[str, str, str]]) -> SafeText:
    """`moved` rows are (package, version before, version after or `removed`)."""
    from decoy_engine.safe_output import SafeText

    rows = [
        _typed(
            SafeText.literal_template(
                "{name} {before} -> {after}",
                names={
                    "name": token_slot(name),
                    "before": token_slot(before),
                    "after": token_slot(after),
                },
            )
        )
        for name, before, after in moved
    ]
    return _typed(
        SafeText.literal_template(
            "the install changed installed packages: {rows}.", texts={"rows": joined(rows)}
        )
    )


def reinstall_hint() -> SafeText:
    from decoy_engine.safe_output import SafeText

    return _typed(SafeText.const("reinstall Decoy to restore the environment."))


def model_unpinned(model: str) -> SafeText:
    from decoy_engine.safe_output import SafeText

    return _typed(
        SafeText.literal_template(
            "{model} has no pinned wheel, so it cannot install from the network.",
            names={"model": name_slot(model)},
        )
    )


def download_wheel_hint() -> SafeText:
    from decoy_engine.safe_output import SafeText

    return _typed(SafeText.const("download its wheel and pass it with --from."))


def single_wheel_needs_env() -> SafeText:
    from decoy_engine.safe_output import SafeText

    return _typed(
        SafeText.const(
            "a single model wheel installs only where spaCy and the ner packages are already "
            "installed."
        )
    )


def closure_hint() -> SafeText:
    from decoy_engine.safe_output import SafeText

    return _typed(
        SafeText.const("pass a directory holding the ner closure wheels and the model wheel.")
    )


def nothing_installed() -> SafeText:
    from decoy_engine.safe_output import SafeText

    return _typed(SafeText.const("nothing was installed."))


def model_name_invalid() -> SafeText:
    from decoy_engine.safe_output import SafeText

    return _typed(
        SafeText.const("--model must be a plain package name (lowercase letters, digits, _).")
    )


def needs_terminal() -> SafeText:
    from decoy_engine.safe_output import SafeText

    return _typed(SafeText.const("models install needs a terminal to ask; pass --yes."))


# --- `--from` refusals: the reason is one of a closed set ----------------------------------------


def source_invalid(why: SafeText) -> SafeText:
    from decoy_engine.safe_output import SafeText

    return _typed(
        SafeText.literal_template(
            "--from must be a .whl file or a directory of regular .whl files: {why}.",
            texts={"why": why},
        )
    )


def source_hint() -> SafeText:
    from decoy_engine.safe_output import SafeText

    return _typed(
        SafeText.const(
            "pass the model wheel, or a directory holding the ner closure wheels and the "
            "model wheel."
        )
    )


def why_missing() -> SafeText:
    from decoy_engine.safe_output import SafeText

    return _typed(SafeText.const("it does not exist or cannot be read"))


def why_symlink() -> SafeText:
    from decoy_engine.safe_output import SafeText

    return _typed(SafeText.const("symlinks are not followed"))


def why_not_whl() -> SafeText:
    from decoy_engine.safe_output import SafeText

    return _typed(SafeText.const("it is not a .whl file"))


def why_not_regular() -> SafeText:
    from decoy_engine.safe_output import SafeText

    return _typed(SafeText.const("it is not a regular file or directory"))


def why_unlistable() -> SafeText:
    from decoy_engine.safe_output import SafeText

    return _typed(SafeText.const("the directory cannot be listed"))


def why_mixed_directory() -> SafeText:
    from decoy_engine.safe_output import SafeText

    return _typed(SafeText.const("the directory holds something other than regular .whl files"))


def why_empty() -> SafeText:
    from decoy_engine.safe_output import SafeText

    return _typed(SafeText.const("the directory is empty"))


def why_changed() -> SafeText:
    from decoy_engine.safe_output import SafeText

    return _typed(SafeText.const("a file changed or is not a regular file"))


def why_model_wheel_count(model: str) -> SafeText:
    from decoy_engine.safe_output import SafeText

    return _typed(
        SafeText.literal_template(
            "it must hold exactly one {model} wheel", names={"model": name_slot(model)}
        )
    )
