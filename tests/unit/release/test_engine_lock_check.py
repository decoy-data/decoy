"""The check that the engine is tested with the library versions the command line ships."""

from __future__ import annotations

import tomllib
from pathlib import Path

import pytest
from scripts.release import engine_lock_check as check

_HASH = "--hash=sha256:" + "a" * 64
PINS = "".join(
    f"{pin} \\\n    {_HASH}\n"
    for pin in ("pyarrow==26.0.1", "markdown_it_py==4.3.0", "cli-only==1.0")
)
_TARGETS = ("linux-x86_64", "linux-aarch64", "macos-arm64")
EXCEPTION = (
    '[[exception]]\nname = "markdown-it-py"\nengine = "3.0.0"\ncli = "4.3.0"\nreason = "x"\n'
)


def _engine(**versions: str) -> str:
    entries = {"engine-only": "9", **{n.replace("_", "-"): v for n, v in versions.items()}}
    return "".join(f'[[package]]\nname = "{n}"\nversion = "{v}"\n' for n, v in entries.items())


def _run(
    tmp_path: Path, engine: str, capsys: pytest.CaptureFixture[str], exceptions: str = EXCEPTION
) -> tuple[int, str]:
    locks = tmp_path / "locks"
    locks.mkdir(exist_ok=True)
    for target in _TARGETS:
        (locks / f"runtime-{target}.lock").write_text(PINS, encoding="utf-8")
    (tmp_path / "uv.lock").write_text(engine, encoding="utf-8")
    (tmp_path / "exceptions.toml").write_text(exceptions, encoding="utf-8")
    code = check.main(
        [
            "--engine-lock", str(tmp_path / "uv.lock"),
            "--locks", str(locks),
            "--exceptions", str(tmp_path / "exceptions.toml"),
        ]
    )  # fmt: skip
    return code, capsys.readouterr().out


def test_equal_versions_and_a_listed_difference_pass(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    engine = _engine(pyarrow="26.0.1", markdown_it_py="3.0.0")
    assert _run(tmp_path, engine, capsys) == (0, "engine lock check: ok\n")


def test_a_difference_fails_and_says_how_to_fix_it(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    code, out = _run(tmp_path, _engine(pyarrow="24.0.0", markdown_it_py="3.0.0"), capsys)
    assert code == 1
    assert "pyarrow: engine 24.0.0, command line 26.0.1" in out
    assert "uv lock --upgrade-package pyarrow==26.0.1" in out
    assert "markdown-it-py" not in out


def test_a_second_version_on_the_engine_side_is_a_difference(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    engine = _engine(pyarrow="26.0.1", markdown_it_py="3.0.0")
    engine += '[[package]]\nname = "pyarrow"\nversion = "24.0.0"\n'
    code, out = _run(tmp_path, engine, capsys)
    assert code == 1
    assert "pyarrow: engine 24.0.0/26.0.1" in out


@pytest.mark.parametrize("markdown", ["3.0.1", "4.3.0"], ids=["moved", "now-equal"])
def test_an_exception_counts_for_its_two_versions_only(
    markdown: str, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    code, out = _run(tmp_path, _engine(pyarrow="26.0.1", markdown_it_py=markdown), capsys)
    assert code == 1
    assert "markdown-it-py: its exception no longer matches" in out


def test_an_unreadable_input_is_not_a_pass(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert _run(tmp_path, "", capsys)[0] == 2
    assert check.main(["--engine-repo", str(tmp_path), "--ref", "v0"]) == 2


@pytest.mark.parametrize("target", _TARGETS)
def test_a_missing_target_lock_is_not_a_pass(
    target: str, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    engine = _engine(pyarrow="26.0.1", markdown_it_py="3.0.0")
    assert _run(tmp_path, engine, capsys)[0] == 0
    (tmp_path / "locks" / f"runtime-{target}.lock").unlink()
    args = ["--engine-lock", str(tmp_path / "uv.lock"), "--locks", str(tmp_path / "locks")]
    assert check.main([*args, "--exceptions", str(tmp_path / "exceptions.toml")]) == 2
    assert f"runtime-{target}.lock" in capsys.readouterr().err


def test_the_shipped_exceptions_name_both_versions_and_a_reason() -> None:
    listed = tomllib.loads(check.EXCEPTIONS.read_text(encoding="utf-8"))["exception"]
    for entry in listed:
        assert set(entry) == {"name", "engine", "cli", "reason"}
        assert all(entry.values())
