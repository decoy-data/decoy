"""AC3b-1: pipeline resolution, `project new`, `project show` and exact `fit` print typed text.

Each case injects a bare `LayoutError` (a registry code, the canary as its text) where the code
used to read `exc.message`, in both output modes, and pairs it with a real descriptor refusal that
must keep its authored sentence, code and exit. Fit raises a real `FitSourceError` whose legacy
`message` accessor is patched to return the canary, so only a read of the stored typed text passes.
"""

from __future__ import annotations

import json
from pathlib import Path
from unittest import mock

import pytest
from typer.testing import CliRunner

from decoy.__main__ import app
from decoy.cli.exit_codes import EXIT_INPUT

CANARY = "DECOY_CANARY_F31_AC3B1"
CODE = "layout.project_not_found"
runner = CliRunner()


@pytest.fixture
def work(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("USERPROFILE", str(home))
    monkeypatch.delenv("DECOY_PROJECT", raising=False)
    bare = tmp_path / "bare"
    bare.mkdir()
    monkeypatch.chdir(bare)
    return bare


def _bare_error():
    from decoy.cli.io import LayoutError

    return LayoutError(CODE, CANARY)


def _both(argv: list[str]):
    return runner.invoke(app, [*argv, "--json"]), runner.invoke(app, argv)


def _clean(*results) -> None:
    for r in results:
        assert CANARY not in r.stdout + r.stderr, r.stderr


# --- resolve_pipeline: the JSON sink and the human sink are separate reads ---------------------


def test_pipeline_json_refusal_keeps_the_code_not_the_bare_text(work: Path) -> None:
    """Mutation: put `failure.message` back in the JSON `error` member."""
    with mock.patch("decoy.cli.io._pipelines.resolve_token", side_effect=_bare_error()):
        result = runner.invoke(app, ["validate", "orders", "--json"])
    assert result.exit_code == EXIT_INPUT
    _clean(result)
    body = json.loads(result.stdout)
    assert body["code"] == CODE
    assert body["error"] == "LayoutError"


def test_pipeline_human_refusal_keeps_the_code_not_the_bare_text(work: Path) -> None:
    """Mutation: print `failure.message` on the human line."""
    with mock.patch("decoy.cli.io._pipelines.resolve_token", side_effect=_bare_error()):
        result = runner.invoke(app, ["validate", "orders"])
    assert result.exit_code == EXIT_INPUT
    _clean(result)
    assert result.stderr.split() == ["error:", "[layout.project_not_found]", "LayoutError"]


def test_pipeline_quiet_refusal_prints_one_clean_line(work: Path) -> None:
    with mock.patch("decoy.cli.io._pipelines.resolve_token", side_effect=_bare_error()):
        result = runner.invoke(app, ["validate", "orders", "--quiet"])
    assert result.exit_code == EXIT_INPUT
    _clean(result)
    assert result.stdout == ""
    assert result.stderr.split() == ["error:", "[layout.project_not_found]", "LayoutError"]


def test_pipeline_descriptor_refusal_keeps_its_authored_sentence(work: Path) -> None:
    """Mutation: replace the descriptor body with the class label."""
    as_json, human = _both(["validate", "orders"])
    assert as_json.exit_code == human.exit_code == EXIT_INPUT
    body = json.loads(as_json.stdout)
    assert body["code"] == CODE
    assert body["error"] != "LayoutError" and len(body["error"].split()) > 3
    assert " ".join(human.stderr.split()) == (
        f"error: [{body['code']}] " + " ".join(body["error"].split())
    )


# --- project new -------------------------------------------------------------------------------


def test_project_new_bare_layout_error_shows_the_label(work: Path) -> None:
    """Mutation: pass `failure.message` to `refuse` in `new_command`."""
    with mock.patch("decoy.cli.project._new.create_project", side_effect=_bare_error()):
        as_json, human = _both(["project", "new", "acme"])
    assert as_json.exit_code == human.exit_code == EXIT_INPUT
    _clean(as_json, human)
    body = json.loads(as_json.stdout)
    assert (body["code"], body["error"]) == (CODE, "LayoutError")
    assert human.stderr.split() == ["error:", f"[{CODE}]", "LayoutError"]


def test_project_new_descriptor_refusal_keeps_its_sentence(work: Path, tmp_path: Path) -> None:
    """Mutation: replace the descriptor body with the class label."""
    target = work / "acme"
    target.mkdir()
    (target / "decoy.yaml").write_text("name: members\n", encoding="utf-8")
    as_json, human = _both(["project", "new", str(target)])
    assert as_json.exit_code == human.exit_code == EXIT_INPUT
    body = json.loads(as_json.stdout)
    assert body["code"] == "layout.project_marker_invalid"
    assert body["error"] != "LayoutError" and len(body["error"].split()) > 3
    assert " ".join(human.stderr.split()) == (
        f"error: [{body['code']}] " + " ".join(body["error"].split())
    )


# --- project show ------------------------------------------------------------------------------


def test_project_show_bare_layout_error_shows_the_label(work: Path) -> None:
    """Mutation: pass `failure.message` to `refuse` in `show_command`."""
    with mock.patch("decoy.cli.project._show.find_project", side_effect=_bare_error()):
        as_json, human = _both(["project", "show"])
    assert as_json.exit_code == human.exit_code == EXIT_INPUT
    _clean(as_json, human)
    body = json.loads(as_json.stdout)
    assert (body["code"], body["error"]) == (CODE, "LayoutError")
    assert human.stderr.split() == ["error:", f"[{CODE}]", "LayoutError"]


def test_project_show_descriptor_refusal_keeps_its_sentence(work: Path) -> None:
    """Mutation: replace the descriptor body with the class label."""
    as_json, human = _both(["project", "show"])
    assert as_json.exit_code == human.exit_code == EXIT_INPUT
    body = json.loads(as_json.stdout)
    assert body["code"] == CODE
    assert body["error"] != "LayoutError" and len(body["error"].split()) > 3
    assert " ".join(human.stderr.split()) == (
        f"error: [{body['code']}] " + " ".join(body["error"].split())
    )


# --- fit ---------------------------------------------------------------------------------------


def _csv(folder: Path) -> Path:
    src = folder / "people.csv"
    src.write_text("id,v\n" + "".join(f"{i},{i * 2}\n" for i in range(40)), encoding="utf-8")
    return src


def test_fit_prints_the_stored_typed_text_not_the_legacy_accessor(
    work: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Mutation: pass `source_error.message` to `_emit_error` in `fit`."""
    from decoy.cli.gen import FitSourceError, csv_changed_text

    monkeypatch.setattr(FitSourceError, "message", property(lambda self: CANARY))
    boom = FitSourceError(csv_changed_text(), code="fit_source_changed")
    src = _csv(work)
    with mock.patch("decoy.cli.fit._command.fit_exact_snapshot", side_effect=boom):
        as_json, human = _both(["fit", "--has-header", str(src)])
    assert as_json.exit_code == human.exit_code == EXIT_INPUT
    _clean(as_json, human)
    body = json.loads(as_json.stdout)
    assert body["code"] == "fit_source_changed"
    assert "the CSV changed while it was being read" in body["error"]
    assert "the CSV changed while it was being read" in " ".join(human.stderr.split())


def test_fit_with_a_real_refused_source_keeps_its_typed_sentence(work: Path) -> None:
    """Control: an ordinary exact fit over a source it cannot read."""
    bad = work / "empty.csv"
    bad.write_text("", encoding="utf-8")
    as_json, human = _both(["fit", "--has-header", str(bad)])
    assert as_json.exit_code == human.exit_code
    assert as_json.exit_code != 0
    body = json.loads(as_json.stdout)
    assert body["status"] == "error"
    assert body["error"] not in ("FitSourceError", "")
    assert " ".join(body["error"].split()) in " ".join(human.stderr.split())
