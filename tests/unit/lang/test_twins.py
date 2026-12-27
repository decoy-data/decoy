"""Each bundled template has a `.decoy` twin in `src/decoy/templates/` that must compile to the
same config. A keyed template's twin carries the same mask-secret guidance as its YAML file."""

from __future__ import annotations

from importlib import resources

import pytest
import yaml
from tests.unit.lang._twins import TWINS, split_header

from decoy import _mask_secret_guidance
from decoy.lang import compile_text, emit_yaml
from decoy.templates import get_template, template_names

_NAMES = sorted(path.stem for path in TWINS.glob("*.decoy"))


def _typed(value: object) -> object:
    """The value with each scalar paired with its type, so equal-but-different types differ."""
    if isinstance(value, dict):
        return {key: _typed(item) for key, item in value.items()}
    if isinstance(value, list):
        return [_typed(item) for item in value]
    return (type(value).__name__, value)


def _twin(name: str) -> str:
    return (TWINS / f"{name}.decoy").read_text(encoding="utf-8")


def _keyed(name: str) -> bool:
    return _mask_secret_guidance.config_is_keyed(yaml.safe_load(get_template(name).body))


def test_every_bundled_template_has_a_twin() -> None:
    assert _NAMES == sorted(template_names())


@pytest.mark.parametrize("name", _NAMES)
def test_twin_compiles_to_the_template_config(name: str) -> None:
    compiled, template = compile_text(_twin(name)).config, yaml.safe_load(get_template(name).body)
    assert compiled == template
    # `==` alone would let 1, 1.0 and True stand in for each other.
    assert _typed(compiled) == _typed(template)


@pytest.mark.parametrize("name", _NAMES)
def test_emitted_yaml_loads_back_to_the_same_config(name: str) -> None:
    config = compile_text(_twin(name)).config
    assert yaml.safe_load(emit_yaml(config)) == config


@pytest.mark.parametrize("name", _NAMES)
def test_compiling_twice_gives_identical_yaml(name: str) -> None:
    assert emit_yaml(compile_text(_twin(name)).config) == emit_yaml(
        compile_text(_twin(name)).config
    )


@pytest.mark.parametrize("name", _NAMES)
def test_twin_is_shorter_than_the_template(name: str) -> None:
    def lines(text: str) -> int:
        return sum(
            1 for line in text.splitlines() if line.strip() and not line.lstrip().startswith("#")
        )

    assert lines(_twin(name)) < lines(get_template(name).body) / 2


@pytest.mark.parametrize("name", _NAMES)
def test_decoy_body_is_the_twin_file_read_through_the_package(name: str) -> None:
    """`Template.decoy_body` is what `show template` and `init --preset` print."""
    template = get_template(name)
    assert template is not None
    assert template.decoy_body == _twin(name)
    shipped = resources.files("decoy.templates").joinpath(f"{name}.decoy")
    assert template.decoy_body == shipped.read_text(encoding="utf-8")


@pytest.mark.parametrize("name", _NAMES)
def test_a_keyed_twin_carries_the_secret_guidance_in_its_header(name: str) -> None:
    """The header starts with what the YAML twin says, in the `.decoy` spelling, and only when keyed.

    Template-specific notes precede the program so its body stays byte-identical to converted YAML.
    """
    header, program = split_header(_twin(name))
    if _keyed(name):
        assert header.startswith(_mask_secret_guidance.DECOY_COMMENT)
        note = header.removeprefix(_mask_secret_guidance.DECOY_COMMENT)
        assert bool(note) == (name == "hipaa")
    else:
        assert header == ""
    assert program.startswith("decoy 1\n")


def test_the_keyed_templates_are_the_ones_the_plan_names() -> None:
    assert {name for name in _NAMES if _keyed(name)} == {"gdpr", "hipaa", "pci"}


@pytest.mark.parametrize("name", _NAMES)
def test_a_twin_and_its_yaml_agree_on_whether_the_guidance_is_there(name: str) -> None:
    yaml_has = "Keyed: a mask secret is REQUIRED" in get_template(name).body
    assert yaml_has == ("Keyed: a mask secret is REQUIRED" in _twin(name))
