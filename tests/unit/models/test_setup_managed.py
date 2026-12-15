"""The models step of `decoy setup` on a signed bundle: the model is included, no DP note, no prompt."""

from __future__ import annotations

from pathlib import Path

import pytest

from decoy.cli.models._errors import DP_NOTE
from decoy.cli.setup._models import ModelsSection
from decoy.cli.setup._step import SetupAnswers

NER_ROW = {"model_id": "en_core_web_sm", "version": "3.8.0", "available": True}


class Prompter:
    def __init__(self) -> None:
        self.said: list[str] = []
        self.asked: list[str] = []

    def say(self, text: str) -> None:
        self.said.append(text)

    def confirm(self, text: str) -> bool:
        self.asked.append(text)
        return False


@pytest.fixture
def section(monkeypatch: pytest.MonkeyPatch) -> ModelsSection:
    section = ModelsSection()
    monkeypatch.setattr(section, "status", lambda: [{}, dict(NER_ROW)])
    return section


def test_a_managed_runtime_says_the_model_is_included(
    section: ModelsSection, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setattr("decoy.cli.setup._models.managed_home", lambda: tmp_path)
    prompter = Prompter()
    result = section.run(prompter, SetupAnswers(yes=False))
    assert result["ner"] == "already_installed"
    assert prompter.said == ["NER: en_core_web_sm 3.8.0 is included in this install."]
    assert prompter.asked == []


def test_a_managed_runtime_without_the_model_prints_no_dp_note(
    section: ModelsSection, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setattr("decoy.cli.setup._models.managed_home", lambda: tmp_path)
    monkeypatch.setattr(section, "status", lambda: [{}, {**NER_ROW, "available": False}])
    prompter = Prompter()
    assert section.run(prompter, SetupAnswers(yes=False)) == {"ner": "skipped"}
    assert all(DP_NOTE not in line for line in prompter.said)
    assert prompter.asked == []


def test_a_pip_install_still_says_installed(
    section: ModelsSection, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("decoy.cli.setup._models.managed_home", lambda: None)
    prompter = Prompter()
    section.run(prompter, SetupAnswers(yes=False))
    assert prompter.said == ["NER: en_core_web_sm 3.8.0 is installed."]
