"""Date_shift format handling in the shipped templates.

Every date_shift in a shipped template carries `provider_config.date_format`. The init scaffold's
own date rule is the engine's and is tested there and in the init golden.
"""

from __future__ import annotations

import pytest
import yaml

from decoy.templates import get_template, template_names


def _walk(node):
    if isinstance(node, dict):
        yield node
        for v in node.values():
            yield from _walk(v)
    elif isinstance(node, list):
        for v in node:
            yield from _walk(v)


def _date_shift_columns(name: str) -> list[dict]:
    tpl = get_template(name)
    assert tpl is not None
    return [d for d in _walk(yaml.safe_load(tpl.body)) if d.get("strategy") == "date_shift"]


@pytest.mark.parametrize("name", template_names())
def test_every_shipped_template_date_shift_has_date_format(name: str):
    for col in _date_shift_columns(name):
        fmt = (col.get("provider_config") or {}).get("date_format")
        assert isinstance(fmt, str) and fmt.strip(), f"{name}.{col['name']} lacks date_format"


def test_compliance_templates_do_carry_date_shift():
    assert len(_date_shift_columns("hipaa")) == 3
    assert len(_date_shift_columns("pci")) == 1
