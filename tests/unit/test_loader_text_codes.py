"""`problem_text` lets a loader problem keep its own text only for a named set of codes.

The set is `checked_text_codes()`. Each member has one case below. A code the language adds, or a
code someone adds to the set, fails here until a decision and a case exist. `lang.config` is the
code that once embedded the engine's prose; it gets the catalog summary and keeps the engine's code
in `engine_code`.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest
from decoy_engine.safe_output import SafeText

from decoy._config_file import ConfigProblem
from decoy._text_codes import checked_text_codes, is_checked_text_code
from decoy.cli.gate import problem_text
from decoy.lang._codes import CODES

LOADER_LITERALS = {
    "yaml.not_utf8",
    "yaml.parse_error",
    "yaml.empty",
    "yaml.not_mapping",
    "config.variable_token",
    "config.table_name_refused",
}
# One case per allowed code: the code and the message its producer builds from checked slots.
CASES: dict[str, str] = {code: f"fixed text of {code}" for code in sorted(checked_text_codes())}
CANARY = "DECOY_CANARY_F31_2L8P"


def test_the_set_is_the_language_codes_but_lang_config_plus_the_loader_literals() -> None:
    assert checked_text_codes() == (set(CODES) - {"lang.config"}) | LOADER_LITERALS


def test_every_allowed_code_has_a_case() -> None:
    assert set(CASES) == set(checked_text_codes())
    assert all(is_checked_text_code(c) for c in CASES)
    assert not is_checked_text_code("lang.config")


@pytest.mark.parametrize("code", sorted(CASES))
def test_an_allowed_code_keeps_its_own_typed_text(code: str) -> None:
    problem = ConfigProblem(code, CASES[code], safe=lambda: SafeText.const(CASES[code]))
    assert str(problem_text(problem)) == problem.text


@pytest.mark.parametrize("code", sorted(CASES))
def test_an_allowed_code_with_no_typed_text_gets_the_catalog_line(code: str) -> None:
    problem = ConfigProblem(code, f"plain text naming {CANARY}")
    assert CANARY not in str(problem_text(problem))


@pytest.mark.parametrize("code", ["lang.config", "target_table_unknown", "no_such_code"])
def test_any_other_code_gets_a_fixed_line_never_its_text(code: str) -> None:
    problem = ConfigProblem(code, f"engine prose naming https://u:{CANARY}@example.org/x")
    assert CANARY not in str(problem_text(problem))


def test_a_lang_config_diagnostic_carries_the_engine_code_not_the_prose(tmp_path: Path) -> None:
    from decoy.lang._errors import LangError
    from decoy.lang._validate import validate

    config = {
        "version": 2,
        "global_settings": {"seed": 1},
        "tables": [
            {
                "name": f"https://u:{CANARY}@example.org/x",
                "columns": [{"name": "a", "strategy": "redact"}],
            }
        ],
        "targets": {},
    }
    with pytest.raises(LangError) as caught:
        validate(config, {})
    diag = caught.value.diagnostics[0]
    assert diag.code == "lang.config" and diag.engine_code
    assert CANARY not in diag.message and CANARY not in str(caught.value)
    assert re.fullmatch(r"[a-z0-9_.]+", diag.engine_code)
