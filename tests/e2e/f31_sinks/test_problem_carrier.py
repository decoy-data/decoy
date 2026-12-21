"""F31 AC1h S2: `Problem` carries checked text and `refuse` renders it only at the sink."""

from __future__ import annotations

import json
from pathlib import Path
from unittest import mock

import pytest
import typer
from decoy_engine.safe_output import SafeText, strict_checks
from typer.testing import CliRunner

from decoy.__main__ import app
from decoy._safe_messages import SinkMissError
from decoy.cli.lang import _shared
from decoy.cli.lang._shared import Problem, refuse
from decoy.ui.output import OutputState, setup_output

CANARY = "DECOY_CANARY_F31_9K2M"
runner = CliRunner()


def _state(*, json_: bool) -> OutputState:
    return setup_output(json_, False, False)


def _typed(text: str) -> SafeText:
    return SafeText.const(text)


def test_p2_a_refused_construct_prints_its_typed_text_and_no_canary(tmp_path: Path) -> None:
    """Mutation: `_to_decoy` builds its problem from an unminted `diagnostic.message`."""
    from tests.e2e.cli_fmt.test_refusal_goldens import _unconvertible_yaml

    path = _unconvertible_yaml(tmp_path, extra_path=f"{CANARY}.parquet")
    result = runner.invoke(app, ["convert", str(path), "-o", str(tmp_path / "o.decoy"), "--json"])
    assert result.exit_code == 1
    doc = json.loads(result.stdout)
    assert (
        doc["problems"][0]["message"]
        == "sources.extra: this entry is for a table that is not declared"
    )
    assert doc["error"] == doc["problems"][0]["message"]
    assert CANARY not in result.stdout + result.stderr


def test_p3_a_plain_problem_is_a_sink_miss_when_it_is_built() -> None:
    """Mutation: `Problem` accepts a `str` (the check in `__post_init__` is removed)."""
    with strict_checks(), pytest.raises(SinkMissError):
        Problem("code.y", "plain second")  # type: ignore[arg-type]
    with strict_checks(), pytest.raises(SinkMissError):
        Problem("code.y", _typed("typed"), "plain hint")  # type: ignore[arg-type]


def test_p3_a_fallback_sentence_is_a_problem_text(capsys: pytest.CaptureFixture[str]) -> None:
    from decoy._safe_messages import fallback_text

    with pytest.raises(typer.Exit):
        refuse(_state(json_=False), "fmt", [Problem("code.x", fallback_text("fixed sentence."))])
    assert capsys.readouterr().err.splitlines()[0] == "error: [code.x] fixed sentence."


@pytest.mark.parametrize("json_", [False, True])
def test_p3_typed_problems_render_in_both_modes(
    json_: bool, capsys: pytest.CaptureFixture[str]
) -> None:
    with pytest.raises(typer.Exit):
        refuse(_state(json_=json_), "fmt", [Problem("code.x", _typed("typed"), _typed("fix"))])
    captured = capsys.readouterr()
    if json_:
        assert json.loads(captured.out)["problems"] == [
            {"code": "code.x", "message": "typed", "hint": "fix"}
        ]
    else:
        assert captured.err.splitlines()[:2] == ["error: [code.x] typed", "  hint: fix"]


def test_p5_the_json_context_holds_typed_text() -> None:
    """Mutation: the JSON context reads a plain string for a problem field. Each entry holds typed
    text, so the one sink check renders it; an empty hint adds no member."""
    from decoy_engine.safe_output import SafeText

    problems = [
        Problem("code.x", _typed("first"), _typed("fix one")),
        Problem("code.y", _typed("second"), _typed("")),
        Problem("code.z", _typed("third")),
    ]
    with (
        mock.patch.object(_shared, "emit_error") as emit,
        pytest.raises(typer.Exit),
    ):
        refuse(_state(json_=True), "fmt", problems)
    nested = emit.call_args.kwargs["context"]["problems"]
    assert [{k: str(v) for k, v in entry.items()} for entry in nested] == [
        {"code": "code.x", "message": "first", "hint": "fix one"},
        {"code": "code.y", "message": "second"},
        {"code": "code.z", "message": "third"},
    ]
    for entry in nested:
        for value in entry.values():
            assert type(value) is SafeText
