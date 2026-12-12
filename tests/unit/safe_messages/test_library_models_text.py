"""F31 AC1g3 and AC1g7: typed text for `library`, `models`, `show`, `demo` and the report target.

Each case plants a value-shaped word where the old text carried raw text and checks the exact
text and the missing canary. Names are `pw CANARY ...`: not a bare word, so the display rule
withholds them, and a space makes the mark visible if a slot lets it through.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path

import pytest
from decoy_engine.safe_output import strict_checks
from tests.unit.library._helpers import envelope
from typer.testing import CliRunner

from decoy.__main__ import app
from decoy._safe_messages import SinkMissError, message_of
from decoy.cli.exit_codes import EXIT_USAGE
from decoy.cli.library import (
    LibraryError,
    TargetError,
    open_library,
    refusal_text,
    resolve_target,
)
from decoy.cli.library._cli import LibraryCommand
from decoy.cli.models import ModelsError
from decoy.cli.models import _text as models_text
from decoy.ui.output import setup_output

CANARY = "pw CANARY-F31-G3"
runner = CliRunner()


# --- K1: a typed class keeps its text and refuses a plain str -------------------------------


def _target(text: str) -> TargetError:
    return TargetError(text)  # type: ignore[arg-type]  # a plain str is the case under test


@pytest.mark.parametrize(
    "build", [_target, lambda text: ModelsError("models.install_failed", text)]
)
def test_a_plain_str_under_strict_raises_and_in_production_stores_nothing(
    build: Callable[[str], Exception],
) -> None:
    with strict_checks(), pytest.raises(SinkMissError):
        build(CANARY)
    exc = build(CANARY)
    assert message_of(exc) is None
    assert CANARY not in str(exc) + repr(exc)


def test_a_library_error_and_a_target_error_keep_the_text_they_read_as_before() -> None:
    plain = LibraryError("library_busy", "OSError")
    assert str(plain) == "library_busy (OSError)"
    assert str(message_of(plain)) == "library_busy (OSError)"
    assert str(LibraryError("library_busy")) == "library_busy"
    with strict_checks():
        err = TargetError(refusal_text.no_record_with_id())
    assert str(err) == "no record has that id" and str(message_of(err)) == str(err)


def test_policy_fields_go_through_the_display_rule_one_segment_at_a_time() -> None:
    fields = ("retention.logs.max_age_days", f"retention.logs.{CANARY}")
    err = LibraryError("library_policy_invalid", "", fields)
    assert str(err) == (
        "library_policy_invalid fields=retention.logs.max_age_days,retention.logs.<withheld>"
    )
    assert CANARY not in str(err) + repr(err)
    assert err.fields == fields  # the raw locations stay on the object for callers


# --- the command boundary --------------------------------------------------------------------


def test_fail_library_prints_the_label_of_an_error_that_carries_no_typed_text(
    capsys: pytest.CaptureFixture[str],
) -> None:
    cmd = LibraryCommand(setup_output(False, False, False), "library list")
    with pytest.raises(Exception) as caught:  # typer.Exit
        cmd.fail_library(RuntimeError(f"cannot open {CANARY}"))
    assert caught.value.exit_code == 3  # type: ignore[attr-defined]
    err = capsys.readouterr().err
    assert CANARY not in err
    assert err.startswith("error: RuntimeError")


def test_prune_reports_a_bad_policy_by_field_and_withholds_the_planted_key(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (tmp_path / ".git").mkdir()
    monkeypatch.chdir(tmp_path)
    root = tmp_path / ".decoy"
    root.mkdir()
    open_library(root).put(envelope(0))
    (root / "library.yaml").write_text(f'retention:\n  logs: {{"{CANARY}": 1}}\n', encoding="utf-8")
    result = runner.invoke(app, ["library", "prune", "--library", str(root)])
    assert result.exit_code == EXIT_USAGE
    assert CANARY not in result.output
    assert "[library_policy_invalid] library_policy_invalid fields=retention.logs" in result.output


def test_a_missing_latest_ref_names_the_count_and_the_step(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (tmp_path / ".git").mkdir()
    monkeypatch.chdir(tmp_path)

    class Empty:
        def rows(self, **_: object) -> list[object]:
            return []

    with pytest.raises(TargetError) as caught:
        resolve_target(Empty(), "scan-set/latest~5")  # type: ignore[arg-type]
    assert str(caught.value) == "0 record(s) of that kind; latest~5 does not exist"
    assert caught.value.__cause__ is None


# --- models ---------------------------------------------------------------------------------


def test_the_models_texts_put_a_model_name_through_the_display_rule() -> None:
    assert str(models_text.model_does_not_load("en_core_web_sm", "ner_missing")) == (
        "the packages installed but en_core_web_sm does not load here (ner_missing)."
    )
    withheld = models_text.model_does_not_load(CANARY, "ner_missing")
    assert (
        str(withheld) == "the packages installed but <withheld> does not load here (ner_missing)."
    )
    assert CANARY not in str(models_text.model_unpinned(CANARY))
    assert CANARY not in str(models_text.why_model_wheel_count(CANARY))


def test_a_changed_environment_lists_each_moved_package() -> None:
    text = models_text.env_changed([("numpy", "2.2.6", "2.3.0"), ("six", "1.16.0", "removed")])
    assert str(text) == (
        "the install changed installed packages: numpy 2.2.6 -> 2.3.0, six 1.16.0 -> removed."
    )


def test_models_install_refuses_a_bad_model_name_without_echoing_it() -> None:
    result = runner.invoke(
        app, ["models", "install", "ner", "--model", f"{CANARY};x", "--yes", "--json"]
    )
    assert result.exit_code == EXIT_USAGE
    assert CANARY not in result.output
    doc = json.loads(result.stdout)
    assert doc["error"] == "--model must be a plain package name (lowercase letters, digits, _)."
