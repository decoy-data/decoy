"""The one config loader: every read, decode, parse and shape failure maps to one code.

AT-CL3-3 (no exception context, no file bytes) and AT-CL3-5 (one open of the path) live here;
the per-command behaviour is in `tests/e2e/test_config_loader_commands.py`.
"""

from __future__ import annotations

import builtins
import pathlib
from pathlib import Path

import pytest

from decoy._config_file import (
    ConfigFileError,
    load_config_mapping,
    load_pipeline,
    read_config_text,
)

SECRET = "SECRET-LINE-VALUE-9f3a"


def _write(tmp_path: Path, data: bytes) -> Path:
    path = tmp_path / "pipeline.yaml"
    path.write_bytes(data)
    return path


def _refusal(tmp_path: Path, data: bytes) -> ConfigFileError:
    path = _write(tmp_path, data)
    with pytest.raises(ConfigFileError) as info:
        load_config_mapping(path)
    return info.value


@pytest.mark.parametrize(
    ("data", "code", "message"),
    [
        (b"a: \xff\n", "yaml.not_utf8", "Pipeline YAML is not UTF-8 text."),
        (b"", "yaml.empty", "Pipeline YAML is empty."),
        (b"# only a comment\n", "yaml.empty", "Pipeline YAML is empty."),
        (
            b"- a\n- b\n",
            "yaml.not_mapping",
            "Pipeline YAML must be a YAML mapping (object), not list.",
        ),
        (
            b"just text\n",
            "yaml.not_mapping",
            "Pipeline YAML must be a YAML mapping (object), not str.",
        ),
    ],
)
def test_each_failure_has_one_code_and_text(
    tmp_path: Path, data: bytes, code: str, message: str
) -> None:
    exc = _refusal(tmp_path, data)

    assert (exc.code, exc.message) == (code, message)
    assert str(exc) == message


def test_a_parse_failure_names_a_coordinate_never_the_line(tmp_path: Path) -> None:
    exc = _refusal(tmp_path, f"version: 2\nkey: [{SECRET}\n".encode())

    assert exc.code == "yaml.parse_error"
    assert SECRET not in exc.message


# A tag constructor fails with ValueError, KeyError or, for a `!!timestamp` that does not
# match its pattern, AttributeError. Each is malformed input and must not reach the crash guard.
@pytest.mark.parametrize("tag", ["!!int", "!!bool", "!!timestamp", "!!float"])
def test_a_bad_tagged_scalar_is_a_parse_error_without_the_scalar(tmp_path: Path, tag: str) -> None:
    exc = _refusal(tmp_path, f"value: {tag} x{SECRET}\n".encode())

    assert exc.code == "yaml.parse_error"
    assert SECRET not in str(exc) + repr(exc) + exc.message


def test_a_mapping_loads_and_a_bom_is_stripped(tmp_path: Path) -> None:
    path = _write(tmp_path, b"\xef\xbb\xbfversion: 2\n")

    assert read_config_text(path) == "version: 2\n"
    assert load_config_mapping(path) == {"version": 2}


def test_a_read_failure_is_the_os_error_unchanged(tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError):
        load_config_mapping(tmp_path / "missing.yaml")


def test_load_pipeline_takes_text_without_reading_the_path(tmp_path: Path) -> None:
    path = tmp_path / "absent.yaml"
    assert load_pipeline(path, text="a: 1\n").config == {"a": 1}
    assert load_pipeline(path, text=b"\xef\xbb\xbfa: 1\n").config == {"a": 1}
    with pytest.raises(ConfigFileError) as info:
        load_pipeline(path, text="")
    assert info.value.code == "yaml.empty"


# AT-CL3-3
@pytest.mark.parametrize(
    "data",
    [
        b"a: \xff" + SECRET.encode() + b"\n",
        f"key: [{SECRET}\n".encode(),
        b"",
        b"- a\n",
    ],
)
def test_a_loader_error_has_no_context_and_no_file_bytes(tmp_path: Path, data: bytes) -> None:
    exc = _refusal(tmp_path, data)

    assert exc.__cause__ is None
    assert exc.__context__ is None
    assert SECRET not in str(exc) + repr(exc) + exc.message
    assert "0xff" not in str(exc) + repr(exc)
    assert "codec" not in str(exc) + repr(exc)


# AT-CL3-5
def test_the_loader_opens_the_path_once(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    path = _write(tmp_path, b"version: 2\n")
    opened: list[str] = []
    real_builtin, real_path_open = builtins.open, pathlib.Path.open

    def counting_open(file, *args, **kwargs):
        opened.append(str(file))
        return real_builtin(file, *args, **kwargs)

    def counting_path_open(self, *args, **kwargs):
        opened.append(str(self))
        return real_path_open(self, *args, **kwargs)

    monkeypatch.setattr(builtins, "open", counting_open)
    monkeypatch.setattr(pathlib.Path, "open", counting_path_open)

    assert load_config_mapping(path) == {"version": 2}
    assert [p for p in opened if p == str(path)] == [str(path)]


def test_a_parser_memory_error_is_not_reported_as_malformed_yaml(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = _write(tmp_path, b"version: 2\n")
    # The sanitizer imports the engine on first use, and that import may call yaml.safe_load
    # itself. Load it first so the injected failure hits only the config parse.
    import decoy_engine.safe_output  # noqa: F401

    def exhausted(_text: str) -> object:
        raise MemoryError

    monkeypatch.setattr("decoy._config_file.yaml.safe_load", exhausted)

    with pytest.raises(MemoryError):
        load_config_mapping(path)


# -- VAR-TOKEN-REFUSE: a `${...}` token is refused with a coded reason ---------------------------

_TOKEN_YAML = """version: 2
tables:
  - name: t
    columns:
      - name: c
        provider_config:
          path: "out/${env.RUN}.csv"
"""


def _token_refusal(tmp_path: Path, text: str, name: str = "pipeline.yaml") -> ConfigFileError:
    path = tmp_path / name
    path.write_text(text, encoding="utf-8")
    with pytest.raises(ConfigFileError) as info:
        load_pipeline(path)
    return info.value


def test_a_token_in_a_value_is_refused_at_its_line_without_its_text(tmp_path: Path) -> None:
    """AT-1. Mutation: delete the scan call in `load_pipeline`."""
    exc = _token_refusal(tmp_path, _TOKEN_YAML)
    line = _TOKEN_YAML.splitlines().index('          path: "out/${env.RUN}.csv"') + 1
    assert exc.code == "config.variable_token"
    assert exc.problems[0].position is not None
    assert exc.problems[0].position.line == line
    assert exc.problems[0].text.startswith(f"line {line}")
    for text in (exc.problems[0].message, str(exc)):
        assert "env.RUN" not in text and "${env" not in text


def test_a_token_in_a_key_is_refused_at_the_parent_or_the_file(tmp_path: Path) -> None:
    """AT-2. Mutations: scan values only; treat an empty hit path as no hit."""
    nested = _token_refusal(tmp_path, 'version: 2\nprovider_config:\n  "${x}": 1\n')
    assert nested.code == "config.variable_token"
    assert nested.problems[0].position is not None
    assert nested.problems[0].position.line == 2
    root = _token_refusal(tmp_path, '"${x}": 1\n')
    assert root.code == "config.variable_token"
    assert root.problems[0].position is None or root.problems[0].position.line is None
    for exc in (nested, root):
        assert "${x}" not in str(exc) and "${x}" not in exc.problems[0].text


def test_a_token_in_a_decoy_string_is_refused(tmp_path: Path) -> None:
    """AT-3. Mutation: call the scan from `_load_yaml` only."""
    program = (
        "decoy 1\n"
        "pipeline p {\n"
        "  seed 42\n"
        '  mask customers from csv("in.csv", header: true) to csv("out/${env.RUN}.csv") {\n'
        "    keep id\n"
        "  }\n"
        "}\n"
    )
    exc = _token_refusal(tmp_path, program, "p.decoy")
    assert exc.code == "config.variable_token"
    assert exc.problems[0].position is not None
    assert "env.RUN" not in str(exc)


@pytest.mark.parametrize(
    "value",
    ["$x", "{x}", "$ {x}", "${x", "\\$\\{x\\}", 5, 1.5, True],
)
def test_text_that_is_not_a_token_loads(tmp_path: Path, value: object) -> None:
    """AT-4. Mutation: regex `\\$\\{` with no closing brace."""
    import yaml as _yaml

    path = tmp_path / "pipeline.yaml"
    path.write_text(_yaml.safe_dump({"version": 2, "note": value}), encoding="utf-8")
    assert load_pipeline(path).config["note"] == value


def test_a_data_key_is_never_printed(tmp_path: Path) -> None:
    """AT-5. Mutation: print the dotted path in the message."""
    text = (
        "version: 2\nprovider_config:\n  mapping:\n"
        '    kowalski: "${t}"\n    john@example.com: "${t}"\n'
    )
    exc = _token_refusal(tmp_path, text)
    shown = str(exc) + exc.problems[0].text
    for word in ("kowalski", "john@example.com", "provider_config", "mapping"):
        assert word not in shown


@pytest.mark.timeout(5)
def test_a_self_referential_alias_without_a_token_loads(tmp_path: Path) -> None:
    """AT-6. Mutation: remove the visited set (never ends)."""
    path = tmp_path / "pipeline.yaml"
    path.write_text("version: 2\nx: &a [*a]\n", encoding="utf-8")
    assert "x" in load_pipeline(path).config


@pytest.mark.timeout(5)
def test_a_self_referential_alias_with_a_token_is_refused(tmp_path: Path) -> None:
    """AT-6."""
    exc = _token_refusal(tmp_path, 'version: 2\nx: &a [*a, "${t}"]\n')
    assert exc.code == "config.variable_token"


def test_the_library_path_form_refuses_a_token(tmp_path: Path) -> None:
    """AT-9. Mutation: move the scan out of `load_pipeline` into the gate only."""
    import decoy
    from decoy.api import ConfigValidationError

    path = tmp_path / "pipeline.yaml"
    path.write_text(_TOKEN_YAML, encoding="utf-8")
    with pytest.raises(ConfigValidationError) as info:
        decoy.mask(config=str(path))
    assert "variable token" in str(info.value)
    assert "env.RUN" not in str(info.value)
