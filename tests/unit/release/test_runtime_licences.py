"""The bundled CPython has one reviewed `[[runtime]]` record, and the stage drops what it does not use."""

from __future__ import annotations

import re
import tarfile
from pathlib import Path

import pytest
from packaging_tools import build_bundle
from packaging_tools import stage_licences as sl
from packaging_tools._verified_install import StepFailed
from tests.unit.release._stage_fixture import (
    MODEL_PIN,
    make_interpreter,
    pin_archive,
    write_installed,
)

TARGETS = ("linux-x86_64", "linux-aarch64", "macos-arm64")
VERSION = "1.2.3"
CODE = "bundle_legal_file_missing"


def _rows() -> list[dict]:
    return sl.tomllib.loads(sl.LICENCES_TOML.read_text(encoding="utf-8"))["runtime"]


@pytest.mark.parametrize("target", TARGETS)
def test_each_pinned_archive_has_a_reviewed_row_and_every_text_ships(target):
    digest = sl.pinned_runtime_sha256(target)
    (row,) = [r for r in _rows() if r["sha256"] == digest]
    assert row["target"] == target and sl._review_ok(row["review"], urls=False)
    texts = sl.check_runtime_record(target)
    assert len(texts) == len(row["components"]) > 0
    assert all(sl._has_text(t) for t in texts)


@pytest.mark.parametrize("target", TARGETS)
def test_no_runtime_row_carries_berkeley_db(target):
    (row,) = [r for r in _rows() if r["target"] == target]
    for c in row["components"]:
        assert "Sleepycat" not in c["spdx"] and "bdb" not in c["text"], c
        assert re.search(r"berkeley|bdb", c["name"], re.I) is None, c


def _policy(tmp_path: Path, digest: str) -> Path:
    path = tmp_path / "policy.toml"
    path.write_text(
        f'[[binary_tool]]\nname = "python-linux-x86_64"\nsha256 = "{digest}"\n', encoding="utf-8"
    )
    return path


def _allowlist(tmp_path: Path, body: str) -> Path:
    path = tmp_path / "licences.toml"
    path.write_text(body, encoding="utf-8")
    return path


def _row(digest: str, *, review: str | None = None, component: str | None = None) -> str:
    review = review or '{ by = "r", date = "2026-12-14", upstream = ["pbs LICENSE.* files"] }'
    component = component or (
        '{ name = "zlib", spdx = "Zlib", text = "staged:components/zlib/LICENSE", covers = [] }'
    )
    return (
        f'[[runtime]]\ntarget = "linux-x86_64"\nsha256 = "{digest}"\n'
        f"review = {review}\ncomponents = [{component}]\n"
    )


def _staged(tmp_path: Path, text: str = "Zlib text") -> Path:
    (tmp_path / "staged" / "components" / "zlib").mkdir(parents=True)
    (tmp_path / "staged" / "components" / "zlib" / "LICENSE").write_text(text, encoding="utf-8")
    return tmp_path / "staged"


def _check(tmp_path: Path, body: str, *, digest: str = "a" * 64, text: str = "Zlib text"):
    return sl.check_runtime_record(
        "linux-x86_64",
        allowlist=_allowlist(tmp_path, body),
        policy=_policy(tmp_path, digest),
        staged=_staged(tmp_path, text),
    )


def test_a_complete_runtime_row_passes_and_returns_its_texts(tmp_path):
    (text,) = _check(tmp_path, _row("a" * 64))
    assert text.name == "LICENSE" and text.parent.name == "zlib"


@pytest.mark.parametrize(
    "case",
    [
        "no_row",
        "other_sha",
        "no_review",
        "empty_upstream",
        "blank_by",
        "unapproved",
        "empty_text",
        "wrong_target",
    ],
)
def test_a_pinned_archive_without_a_complete_reviewed_row_is_refused(tmp_path, case):
    digest = "a" * 64
    body = _row(digest)
    text = "Zlib text"
    if case == "no_row":
        body = ""
    elif case == "other_sha":
        body = _row("b" * 64)
    elif case == "no_review":
        body = body.replace("review = ", "unreviewed = ")
    elif case == "empty_upstream":
        body = _row(digest, review='{ by = "r", date = "2026-12-14", upstream = [] }')
    elif case == "blank_by":
        body = _row(digest, review='{ by = " ", date = "2026-12-14", upstream = ["x"] }')
    elif case == "unapproved":
        body = body.replace('spdx = "Zlib"', 'spdx = "GPL-3.0-only"')
    elif case == "empty_text":
        text = ""
    elif case == "wrong_target":
        body = body.replace('target = "linux-x86_64"', 'target = "macos-arm64"')
    with pytest.raises(StepFailed) as raised:
        _check(tmp_path, body, digest=digest, text=text)
    assert raised.value.code == CODE


def test_a_target_with_no_pinned_archive_is_refused(tmp_path):
    with pytest.raises(StepFailed):
        sl.pinned_runtime_sha256("linux-riscv", policy=_policy(tmp_path, "a" * 64))


# --- the stage -----------------------------------------------------------------------------------

TREE = "lib/python3.12"


def _archive(tmp_path: Path) -> Path:
    """The fake interpreter plus the parts the stage must remove, as a pinned-shape archive."""
    root = make_interpreter(tmp_path / "src" / "python", tmp_path / "ctl")
    dynload = root / TREE / "lib-dynload"
    dynload.mkdir(parents=True)
    for name in (
        "_dbm.cpython-312-x86_64-linux-gnu.so",
        "_tkinter.cpython-312-x86_64-linux-gnu.so",
        "_ssl.cpython-312-x86_64-linux-gnu.so",
    ):
        (dynload / name).write_bytes(b"\0")
    for folder in (
        f"{TREE}/tkinter",
        f"{TREE}/idlelib",
        f"{TREE}/turtledemo",
        "lib/tcl9.0",
        "lib/tk9.0",
    ):
        (root / folder).mkdir(parents=True)
        (root / folder / "x.tcl").write_text("tcl", encoding="utf-8")
    (root / "lib" / "libtcl9.0.so").write_bytes(b"\0")
    site = root / TREE / "site-packages"
    (site / "pip").mkdir(parents=True)
    (site / "pip" / "__init__.py").write_text("", encoding="utf-8")
    archive = tmp_path / "cpython.tar.gz"
    with tarfile.open(archive, "w:gz") as tar:
        tar.add(root, arcname="python")
    return archive


def _stage(tmp_path: Path, monkeypatch) -> Path:
    monkeypatch.setattr(build_bundle, "_run", lambda cmd, env=None: write_installed(cmd[0]))
    pin_archive(monkeypatch, _archive(tmp_path))
    wheels = tmp_path / "wheels"
    wheels.mkdir()
    return build_bundle.assemble_stage(
        version=VERSION,
        target="linux-x86_64",
        python_archive=tmp_path / "cpython.tar.gz",
        wheels_dir=wheels,
        out_dir=tmp_path / "out",
        ner_model=MODEL_PIN,
    )


def test_the_stage_removes_dbm_tk_and_pip_and_ships_no_text_for_them(tmp_path, monkeypatch):
    stage = _stage(tmp_path, monkeypatch)
    python = stage / "python"
    dynload = python / TREE / "lib-dynload"
    assert not list(dynload.glob("_dbm*")), "Berkeley DB must not ship"
    assert not list(dynload.glob("_tkinter*"))
    assert (dynload / "_ssl.cpython-312-x86_64-linux-gnu.so").is_file()
    for gone in ("tkinter", "idlelib", "turtledemo"):
        assert not (python / TREE / gone).exists(), gone
    assert not list((python / "lib").glob("*tcl*")) and not list((python / "lib").glob("tk*"))
    assert not (python / TREE / "site-packages" / "pip").exists()
    shipped = stage / sl.STAGE_LICENCE_DIR / sl.COMPONENT_TEXTS
    names = {p.name for p in shipped.iterdir()}
    assert "cpython-standalone-cpython-3.12.16" in names
    assert not {n for n in names if re.search(r"bdb|berkeley|tcl|tix|libX|libxcb", n, re.I)}


def test_no_runtime_row_names_tcl_tk_or_x11_libraries():
    for row in _rows():
        for c in row["components"]:
            assert not re.search(r"^(tcl|tk|tix|libX\w*|libxcb)$", c["name"]), c
            assert "TCL" not in c["spdx"], c


@pytest.mark.parametrize("pattern", sl.UNUSED_RUNTIME_PATHS + sl.PIP_PATHS)
def test_a_path_that_cannot_be_removed_refuses_the_stage(tmp_path, monkeypatch, pattern):
    root = tmp_path / "python"
    target = root / pattern.replace("*", "x").replace("python3.x", "python3.12")
    target.parent.mkdir(parents=True)
    target.write_bytes(b"\0")
    monkeypatch.setattr(Path, "unlink", lambda self, missing_ok=False: None)
    with pytest.raises(StepFailed):
        sl.remove_runtime_paths(root, (pattern,))
