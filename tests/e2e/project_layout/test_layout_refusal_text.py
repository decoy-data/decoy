"""Layout refusals carry fixed prose in the literal and mint only the variable part.

Each case drives the real placement caller under the engine's strict switch, so a sentence passed
into a path slot (the mint refuses it) raises here instead of printing `<withheld>` in production.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from decoy_engine.safe_output import strict_checks

from decoy.cli.io import OutputPlacement, layout_issues

CANARY = "DECOY_CANARY_F31_5R8T"


def _project(tmp_path: Path) -> tuple[Path, Path]:
    root = tmp_path / "proj"
    (root / "pipelines" / "orders").mkdir(parents=True)
    (root / "decoy.yaml").write_text("kind: decoy-project/v1\n", encoding="utf-8")
    config = root / "pipelines" / "orders" / "pipeline.yaml"
    config.write_text("version: 2\n", encoding="utf-8")
    return root, config


def _cfg(path: str) -> dict:
    return {"name": "orders", "targets": {"t": {"type": "file", "format": "csv", "path": path}}}


def _messages(config: Path, raw: dict, placement: OutputPlacement | None = None) -> list[str]:
    with strict_checks():
        issues = layout_issues(config, raw, placement or OutputPlacement())
    return [str(error.message) for _loc, error in issues]


def test_an_escaping_project_target_names_the_run_folder_in_fixed_prose(tmp_path: Path) -> None:
    _root, config = _project(tmp_path)
    (message,) = _messages(config, _cfg("../escape.csv"))
    assert message.startswith("The output location ")
    assert " is not inside out/orders/<run-id>. " in message
    assert "<withheld>" not in message.split(" is not inside")[1]


@pytest.mark.parametrize(
    ("raw", "phrase"),
    [
        (f"https://user:{CANARY}@host.example/x.csv", "a URL"),
        ("/tmp/a\x00b.csv", "a path with a NUL byte"),
    ],
)
def test_a_url_or_nul_target_names_its_kind_in_fixed_prose(
    tmp_path: Path, raw: str, phrase: str
) -> None:
    _root, config = _project(tmp_path)
    (message,) = _messages(config, _cfg(raw))
    assert message.startswith(f"The output location {phrase} is not inside ")
    assert CANARY not in message


def test_an_empty_target_path_is_named_in_fixed_prose(tmp_path: Path) -> None:
    _root, config = _project(tmp_path)
    (message,) = _messages(config, _cfg(""))
    assert message.startswith("The output location an empty path is not inside ")


def test_a_side_file_in_out_names_the_project_out_folder_in_fixed_prose(tmp_path: Path) -> None:
    root, config = _project(tmp_path)
    inside = root / "out" / "orders" / "result.json"
    placement = OutputPlacement("project", typed=(("--result", inside),))
    (message,) = _messages(config, {"name": "orders", "targets": {}}, placement)
    assert message == (
        "--result is inside the project's out/ folder, where Decoy keeps run outputs. "
        "Write it outside out/."
    )


def test_a_fixed_out_dir_names_the_flag(tmp_path: Path) -> None:
    root, config = _project(tmp_path)
    placement = OutputPlacement.fixed(root / "fixed")
    (root / "fixed").mkdir()
    (message,) = _messages(config, _cfg("../escape.csv"), placement)
    assert " is not inside " in message
    assert "<withheld>" not in message


def test_a_nul_flag_path_names_the_flag_in_fixed_prose(tmp_path: Path) -> None:
    root, config = _project(tmp_path)
    placement = OutputPlacement("project", typed=(("--result", Path(root / "a\x00b.json")),))
    messages = _messages(config, {"name": "orders", "targets": {}}, placement)
    assert any("the --result path (it has a NUL byte)" in m for m in messages)
