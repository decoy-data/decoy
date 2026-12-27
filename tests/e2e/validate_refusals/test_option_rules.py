"""The engine's option and key rules, as `decoy validate` and `decoy run` show them.

Each refusal exits 1, names the place, says what to do, and repeats nothing the config wrote.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from tests.csv_sources import csv_source
from tests.e2e.validate_refusals._project import decoy, write
from tests.keyed_secret import TEST_MASK_SECRET_REF, mask_secret  # noqa: F401  (fixture)

pytestmark = pytest.mark.usefixtures("mask_secret")

CANARY = "canary7f31"
_WINDOW = {"min_days": -3, "max_days": 3, "date_format": "%Y-%m-%d"}


def _note(strategy: str, options: dict[str, Any]) -> dict[str, Any]:
    return {
        "name": "note",
        "strategy": strategy,
        "namespace": "notes",
        "provider_config": options,
    }


# case: (the rule of column `note`, the code, the option that is named, words of the next step)
CASES: dict[str, tuple[dict[str, Any], str, str, str]] = {
    "unknown-option": (
        _note("truncate", {"length": 3, CANARY: CANARY}),
        "strategy_option_unknown",
        "provider_config",
        "Correct the spelling",
    ),
    "partial-date": (
        _note("date_shift", {**_WINDOW, "date_format": f"%Y-%m {CANARY}"}),
        "date_shift_date_format_unsupported",
        "provider_config.date_format",
        "full date",
    ),
    "coarse-bucket-date": (
        _note("bucket_perturb", {"bucket": "month", "date_format": f"%Y-%m {CANARY}"}),
        "bucket_perturb_date_format_unsupported",
        "provider_config.date_format",
        "writes a day",
    ),
    "coarse-quarter-date": (
        _note("bucket_perturb", {"bucket": "quarter", "date_format": f"%Y {CANARY}"}),
        "bucket_perturb_date_format_unsupported",
        "provider_config.date_format",
        "a month or a day",
    ),
    "text-bound": (
        _note("date_shift", {**_WINDOW, "min_days": CANARY}),
        "date_shift_window_invalid",
        "provider_config.min_days",
        "whole days",
    ),
    "text-redact-option": (
        _note("text_redact", {"label_token": CANARY}),
        "mask.text_redact_option_invalid",
        "provider_config.label_token",
        "label_token (true or false)",
    ),
}


def _with_note(rule: dict[str, Any]):
    def edit(cfg: dict[str, Any]) -> None:
        cfg["global_settings"]["mask_secret_ref"] = TEST_MASK_SECRET_REF
        cfg["tables"][0]["columns"][1] = rule

    return edit


def _refusal(cfg: Path) -> dict[str, Any]:
    result = decoy("validate", cfg, "--json")
    assert result.exit_code == 1, result.output
    assert CANARY not in result.output
    (message,) = [m for m in json.loads(result.stdout)["messages"] if m["severity"] == "error"]
    return message


@pytest.mark.parametrize("case", CASES)
def test_validate_names_the_option_and_the_next_step(tmp_path: Path, case: str) -> None:
    rule, code, option, step = CASES[case]

    message = _refusal(write(tmp_path, _with_note(rule)))

    assert message["code"] == code
    assert f"At table 't1', column 'note', option '{option}'." in message["message"]
    assert step in message["message"]


@pytest.mark.parametrize("case", CASES)
def test_run_refuses_the_same_config_and_writes_nothing(tmp_path: Path, case: str) -> None:
    rule, code, option, _ = CASES[case]
    cfg = write(tmp_path, _with_note(rule))

    result = decoy("run", cfg, "--no-native")

    assert result.exit_code == 1, result.output
    assert code in result.output and f"option '{option}'" in " ".join(result.output.split())
    assert CANARY not in result.output
    assert not (tmp_path / "out.csv").exists()


def _linked(parent: dict[str, Any], child: dict[str, Any], policy: str, root: Path):
    (root / "child.csv").write_text("ref\n1\n2\n", encoding="utf-8")

    def edit(cfg: dict[str, Any]) -> None:
        cfg["global_settings"]["mask_secret_ref"] = TEST_MASK_SECRET_REF
        cfg["tables"][0]["columns"][0] = {"name": "id", **parent}
        cfg["sources"]["child"] = csv_source(root / "child.csv")
        cfg["tables"].append({"name": "child", "columns": [{"name": "ref", **child}]})
        cfg["targets"]["child"] = {
            "type": "file",
            "format": "csv",
            "path": str(root / "child.out.csv"),
        }
        cfg["relationships"] = [
            {
                "parent": {"table": "t1", "columns": ["id"]},
                "children": [{"table": "child", "columns": ["ref"]}],
                "orphan_policy": policy,
                "namespace": CANARY,
            }
        ]

    return edit


def test_a_child_rule_below_an_unmasked_parent_key_names_the_child(tmp_path: Path) -> None:
    child = {"strategy": "hash", "namespace": CANARY}
    edit = _linked({"strategy": "passthrough"}, child, "fail", tmp_path)

    message = _refusal(write(tmp_path, edit))

    assert message["code"] == "relationship_child_rule_mismatch"
    assert "At table 'child', column 'ref'" in message["message"]


def test_a_policy_that_leaves_an_orphan_unmasked_names_the_relationship(tmp_path: Path) -> None:
    rule = {"strategy": "shuffle", "namespace": CANARY}
    edit = _linked(rule, rule, "remap", tmp_path)

    message = _refusal(write(tmp_path, edit))

    assert message["code"] == "relationship_orphan_policy_unmasked"
    assert message["message"].endswith(" At relationships[0].")
