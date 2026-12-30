"""X-A3 S1a: every usage refusal is written without the engine, whatever runs before it.

`USAGE_PROBES` has one row per usage raise site and per parse path. Each row runs twice: in a
subprocess with `decoy_engine` shadowed by a module that raises on import (exit 2, one `cli.usage`
document under `--json`, no typed value), and in process with the real engine (the row reaches the
site it names). A new usage refusal fails `test_every_usage_raise_site_has_a_probe` until it has a row.
"""

from __future__ import annotations

import ast
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from decoy import _resources
from decoy.cli.setup import _resources as setup_resources
from decoy.ui.usage_text import TypedBadParameter
from tests.e2e.operand_echo.conftest import MARK, assert_no_echo, invoke
from tests.sentry.cli_text.test_safe_message_error_shape import ROOT, SRC, usage_raises

_VAULT = "src/decoy/cli/run/_vault.py::_build_resolver"
_FMT = "src/decoy/cli/lang/_fmt.py::fmt_command"
_CONVERT = "src/decoy/cli/lang/_convert.py::_check_usage"
_HEX32 = "ab" * 32
# A row whose refusal carries its own reason code lists it here; every other row is `cli.usage`.
CODES = {
    "init-names": "usage.init_name_or_files",
    "init-one-file": "usage.init_generate_one_file",
    "fmt-flags": "usage.fmt_write_check",
    "convert-json": "usage.convert_json_needs_output",
    "convert-json-import": "usage.convert_json_needs_output",
}
# (id, site, argv, text the healthy engine prints, also run under OSError). A `parse:` site is a
# Click parse path, not a raise site. Files named in argv are made by `_work` in the empty folder.
USAGE_PROBES = [
    ("key-hex", _VAULT, ["run", "--all", "--json", "--master-key", MARK], "valid hex", True),
    ("key-len", _VAULT, ["run", "--all", "--json", "--master-key", "ab" * 31], "32 bytes", False),
    ("key-label", _VAULT, ["run", "--all", "--json", "--master-key", _HEX32], "--key-label", False),
    (
        "init-names",
        "src/decoy/cli/project/_scan_scaffold.py::check_token_count",
        ["init", "--json", "first", "second", "-o", f"{MARK}.txt"],
        "Give one NAME",
        True,
    ),
    (
        "init-one-file",
        "src/decoy/cli/project/_scan_scaffold.py::check_token_count",
        ["init", f"{MARK}.txt", "x.decoy", "--preset", "generate", "--json"],
        "fits one CSV file",
        True,
    ),
    ("run-extra", "parse:run", ["run", "--json", "missing.yaml", MARK], "Too many arguments", True),
    ("fmt-suffix", _FMT, ["fmt", f"{MARK}.txt", "--json"], "fmt takes a .decoy", False),
    (
        "fmt-flags",
        "parse:fmt",  # a flag rule (`decoy.cli.usage`), refused in the context hook
        ["fmt", "x.decoy", "--write", "--check", "--json"],
        "mutually exclusive",
        False,
    ),
    ("convert-json", "parse:convert", ["convert", "x.decoy", "--json"], "--json needs", False),
    ("convert-same", _CONVERT, ["convert", "x.decoy", "-o", "x.decoy"], "names the input", False),
    ("convert-kind", _CONVERT, ["convert", "x.decoy", "-o", "y.decoy"], "must name a YAML", False),
    (
        "run-bare",
        "src/decoy/cli/project/_run_all.py::only_pipeline",
        ["run", "--json"],
        "Missing argument 'CONFIG'",
        False,
    ),
    ("root-option", "parse:root", [f"--{MARK}"], "No such option", False),
    ("show-option", "parse:show", ["show", "--json", f"--{MARK}"], "No such option", False),
]
# A setup prompt check is a raise site that only a prompt reaches; `test_setup_prompt_*` covers it.
EXEMPT = {"src/decoy/cli/setup/_resources.py::_refusal": "interactive prompt only"}
BREAKS = {
    "import": "raise ImportError('simulated unavailable engine')",
    "oserror": "raise OSError('native lib')",
}


def _work(root: Path) -> None:
    root.mkdir(exist_ok=True)
    for name in (f"{MARK}.txt", "x.decoy", "y.decoy"):
        (root / name).write_text("x", encoding="utf-8")


def _cases() -> list[pytest.param]:
    return [
        pytest.param(row, kind, id=f"{row[0]}-{kind}")
        for row in USAGE_PROBES
        for kind in BREAKS
        if kind == "import" or row[4]
    ]


@pytest.mark.parametrize(("row", "kind"), _cases())
def test_usage_probe_exits_2_without_the_engine(row: tuple, kind: str, tmp_path: Path) -> None:
    name, site, argv, healthy, _ = row
    work = tmp_path / "work"
    _work(work)
    probe = tmp_path / "probe"
    probe.mkdir()
    (probe / "decoy_engine.py").write_text(BREAKS[kind] + "\n", encoding="utf-8")
    env = {
        **os.environ,
        "PYTHONPATH": os.pathsep.join(filter(None, [str(probe), os.environ.get("PYTHONPATH")])),
        "HOME": str(tmp_path / "home"),
        "DECOY_HOME": str(tmp_path / "home"),
        "DECOY_DEBUG": "0",
    }
    env.pop("DECOY_MASTER_KEY", None)
    result = subprocess.run(
        [sys.executable, "-m", "decoy", "--no-update-check", *argv],
        capture_output=True, text=True, env=env, check=False, cwd=work,
    )  # fmt: skip
    seen = result.stdout + result.stderr
    assert result.returncode == 2, seen
    if "--json" in argv:
        document = json.loads(result.stdout)
        assert (document["status"], document["code"]) == ("error", CODES.get(name, "cli.usage")), (
            document
        )
        assert result.stderr == ""
    else:
        assert result.stdout == "" and "[cli.usage]" in result.stderr, seen
    for banned in (MARK, "Traceback", "internal error"):
        assert banned not in seen
    if not site.startswith("parse:"):
        assert healthy not in seen  # the engine really was absent: only the fixed text shows


@pytest.mark.parametrize("row", USAGE_PROBES, ids=[r[0] for r in USAGE_PROBES])
def test_usage_probe_reaches_its_site(row: tuple, clean_room: Path) -> None:
    _, _, argv, healthy, _ = row
    _work(clean_room)
    result = invoke(["--no-update-check", *argv])
    assert result.exit_code == 2, result.output
    assert healthy in result.stdout + result.stderr
    assert_no_echo(result)  # the healthy run must not echo what was typed, option tokens included


def test_every_usage_raise_site_has_a_probe() -> None:
    sources = {
        p.relative_to(ROOT).as_posix(): p.read_text(encoding="utf-8") for p in SRC.rglob("*.py")
    }
    found, plain = usage_raises(sources)
    assert plain == []
    rows: dict[str, int] = {}
    for _, site, *_ in USAGE_PROBES:
        rows[site] = rows.get(site, 0) + 1
    for site in (s for s in rows if not s.startswith("parse:")):
        assert site in found, f"a probe names a site that no longer raises: {site}"
    for site in EXEMPT:
        assert site in found, f"an EXEMPT entry matches no usage site: {site}"
    for site, count in found.items():
        if site not in EXEMPT:
            assert rows.get(site, 0) >= count, f"{site} raises {count} usage errors, has probes"


def test_parameter_callbacks_are_the_reviewed_two() -> None:
    names: set[str] = set()
    for path in SRC.rglob("*.py"):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.Call):
                names |= {
                    k.value.id
                    for k in node.keywords
                    if k.arg == "callback" and isinstance(k.value, ast.Name)
                }
    assert names == {"parse_pipeline_token", "_version_callback"}


def test_setup_prompt_refusal_carries_the_real_range() -> None:
    for check, words in (
        (setup_resources._check_memory, "must be a size such as"),
        (setup_resources._check_threads, "whole number from 1 to 65535"),
    ):
        with pytest.raises(TypedBadParameter) as caught:
            check(MARK)
        assert words in caught.value.message
        assert caught.value.message != _resources.ResourceError("max_memory", "size").shown
        assert "engine could not load" not in caught.value.message
        assert MARK not in caught.value.message
