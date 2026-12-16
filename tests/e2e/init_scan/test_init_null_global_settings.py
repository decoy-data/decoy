"""`decoy init` must not crash on a preset whose `global_settings` is null."""

from __future__ import annotations

import copy

import pytest
import yaml

from decoy import _mask_secret_guidance
from decoy.cli import init as init_cmd
from decoy.templates import get_template
from decoy.ui.output import OutputMode, OutputState, _make_console


def _state() -> OutputState:
    return OutputState(
        mode=OutputMode.default,
        verbose=False,
        console=_make_console(stderr=False),
        err_console=_make_console(stderr=True),
    )


def _minimal_config() -> dict:
    template = get_template("minimal")
    assert template is not None
    return yaml.safe_load(template.body)


def test_config_declares_secret_is_null_safe() -> None:
    config = _minimal_config()
    assert _mask_secret_guidance.config_declares_secret(config) is True
    for empty in (None, {}):
        config["global_settings"] = empty
        assert _mask_secret_guidance.config_declares_secret(config) is False
    del config["global_settings"]
    assert _mask_secret_guidance.config_declares_secret(config) is False


def test_init_scaffold_survives_null_global_settings(monkeypatch: pytest.MonkeyPatch) -> None:
    """Red before the fix: the inline check raised AttributeError on `None.get`.

    The scaffold writer is stubbed: a config with null settings is not convertible, and
    the test is about the header the guidance check picks.
    """
    seen: dict[str, list[str]] = {}

    def fake_scaffold(config: dict, sources: dict, *, header: list[str]) -> str:
        seen["header"] = header
        return "ok"

    monkeypatch.setattr(init_cmd, "decoy_scaffold", fake_scaffold)
    config = copy.deepcopy(_minimal_config())
    config["global_settings"] = None
    assert init_cmd._decoy_from_mapping(_state(), "minimal", config, True, "p.decoy") == "ok"
    first = _mask_secret_guidance.decoy_comment("p.decoy").splitlines()[0]
    assert first in seen["header"]
