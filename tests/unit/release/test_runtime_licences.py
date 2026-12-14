"""The bundled CPython has one reviewed `[[runtime]]` record, and the stage drops its Berkeley DB module."""

from __future__ import annotations

import re
from pathlib import Path

import pytest
from packaging_tools import build_bundle
from packaging_tools import stage_licences as sl
from packaging_tools._verified_install import StepFailed
from tests.unit.release._stage_fixture import MODEL_PIN, make_interpreter, write_installed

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
        '{ name = "zlib", spdx = "Zlib", disposition = "approved", approval = "not_required", '
        'text = "staged:components/zlib/LICENSE", covers = [] }'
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
        body = body.replace('"not_required"', '"pending_owner_approval"')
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


def _interpreter(tmp_path: Path) -> Path:
    root = make_interpreter(tmp_path / "py", tmp_path / "ctl")
    dynload = root / "lib" / "python3.12" / "lib-dynload"
    dynload.mkdir(parents=True)
    for name in ("_dbm.cpython-312-x86_64-linux-gnu.so", "_ssl.cpython-312-x86_64-linux-gnu.so"):
        (dynload / name).write_bytes(b"\0")
    return root


def test_the_stage_removes_the_dbm_module_and_ships_no_berkeley_db_text(tmp_path, monkeypatch):
    monkeypatch.setattr(build_bundle, "_run", lambda cmd, env=None: write_installed(cmd[0]))
    wheels = tmp_path / "wheels"
    wheels.mkdir()
    stage = build_bundle.assemble_stage(
        version=VERSION,
        target="linux-x86_64",
        python_src=_interpreter(tmp_path),
        wheels_dir=wheels,
        out_dir=tmp_path / "out",
        ner_model=MODEL_PIN,
    )
    dynload = stage / "python" / "lib" / "python3.12" / "lib-dynload"
    assert not list(dynload.glob("_dbm*")), "Berkeley DB must not ship"
    assert (dynload / "_ssl.cpython-312-x86_64-linux-gnu.so").is_file()
    shipped = stage / sl.STAGE_LICENCE_DIR / sl.COMPONENT_TEXTS
    names = {p.name for p in shipped.iterdir()}
    assert "cpython-standalone-cpython-3.12.16" in names
    assert not {n for n in names if "bdb" in n or "berkeley" in n.lower()}


def test_a_dbm_module_that_cannot_be_removed_refuses_the_stage(tmp_path, monkeypatch):
    root = _interpreter(tmp_path)
    monkeypatch.setattr(Path, "unlink", lambda self, missing_ok=False: None)
    with pytest.raises(StepFailed):
        sl.remove_unused_runtime_modules(root)
