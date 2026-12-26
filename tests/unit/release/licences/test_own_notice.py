"""The CLI wheel's own copy of `NOTICE` is not copyleft evidence. Any other text still is.

`NOTICE` names LGPL and MPL because it lists parts of the bundle. Each test runs on the real CLI
wheel, built with the project's build backend, and on a small wheel with the same licence files. The
second one needs no build backend, so the checks also run where hatchling is not installed.
"""

from __future__ import annotations

import shutil
import zipfile
from pathlib import Path

import pytest
from packaging_tools import stage_licences as sl
from packaging_tools.verified_install import StepFailed
from tests.unit.release._stage_fixture import ROOT, write_dist_info

NOTICE = (ROOT / "NOTICE").read_bytes()
SITE = "python/lib/python3.12/site-packages"
STDNUM_ID = 'id = "BUNDLE-LICENCES"\n'


@pytest.fixture(scope="module", params=["built", "by-hand"])
def cli_wheel(request, tmp_path_factory) -> Path:
    out = tmp_path_factory.mktemp("cli-wheel")
    if request.param == "built":
        backend = pytest.importorskip("hatchling.builders.wheel")
        (built,) = backend.WheelBuilder(str(ROOT)).build(directory=str(out), versions=["standard"])
        return Path(built)
    path = out / "decoy_cli-1.0.0-py3-none-any.whl"
    with zipfile.ZipFile(path, "w") as archive:
        for name in ("LICENSE.md", "NOTICE"):
            data = (ROOT / name).read_bytes()
            archive.writestr(f"decoy_cli-1.0.0.dist-info/licenses/{name}", data)
    return path


def _own_member(wheel: Path) -> str:
    with zipfile.ZipFile(wheel) as archive:
        (name,) = [n for n in archive.namelist() if n.endswith("/NOTICE")]
    return name


def _copy(
    wheel: Path,
    out: Path,
    *,
    name: str | None = None,
    change: dict[str, bytes] | None = None,
    add: dict[str, bytes] | None = None,
) -> Path:
    """``wheel`` in the folder ``out``, with the members of ``change`` replaced and ``add`` added."""
    out.mkdir()
    path = out / (name or wheel.name)
    with zipfile.ZipFile(wheel) as old, zipfile.ZipFile(path, "w") as new:
        for info in old.infolist():
            new.writestr(info, (change or {}).get(info.filename, old.read(info.filename)))
        for member, data in (add or {}).items():
            new.writestr(member, data)
    return path


def _check(wheels: Path) -> list[Path]:
    return sl.check_wheel_inventory(wheels, allowlist=sl.LICENCES_TOML)


def _refused(wheels: Path) -> None:
    with pytest.raises(StepFailed) as err:
        _check(wheels)
    assert err.value.code == "bundle_legal_file_missing"


def test_the_built_cli_wheel_needs_no_row(cli_wheel):
    with zipfile.ZipFile(cli_wheel) as archive:
        member = _own_member(cli_wheel)
        assert archive.read(member) == NOTICE
        # The file is evidence by itself, so the pass below comes from the comparison.
        assert sl.wheel_evidence(archive, pure=True) == {f"notice:{member}"}
    assert _check(cli_wheel.parent) == []
    assert sl.worksheet(cli_wheel.parent) == ""


@pytest.mark.parametrize("position", [0, len(NOTICE) - 1], ids=["first-byte", "last-byte"])
def test_one_changed_notice_byte_is_refused(cli_wheel, tmp_path, position):
    data = bytearray(NOTICE)
    data[position] ^= 1
    wheel = _copy(cli_wheel, tmp_path / "w", change={_own_member(cli_wheel): bytes(data)})
    _refused(wheel.parent)
    assert f"# evidence: notice:{_own_member(cli_wheel)}" in sl.worksheet(wheel.parent)


@pytest.mark.parametrize(
    "place",
    ["decoy/NOTICE", "decoy/vendor/COPYING", "{record}/NOTICE", "{record}/licenses/x/NOTICE"],
)
def test_a_second_copyleft_text_in_the_cli_wheel_is_refused(cli_wheel, tmp_path, place):
    """Even a byte-for-byte copy of `NOTICE` counts at any other path."""
    record = _own_member(cli_wheel).split("/", 1)[0]
    wheel = _copy(cli_wheel, tmp_path / "w", add={place.format(record=record): NOTICE})
    _refused(wheel.parent)


LGPL, PLAIN = b"GNU Lesser General Public License\n", b"plain text\n"


@pytest.mark.parametrize(
    ("first", "last"),
    [(LGPL, NOTICE), (NOTICE, LGPL), (LGPL, PLAIN), (PLAIN, LGPL), (NOTICE, NOTICE)],
    ids=["own-last", "own-first", "plain-last", "plain-first", "own-twice"],
)
def test_a_second_entry_at_the_exempt_path_is_refused(cli_wheel, tmp_path, first, last):
    """A read by name sees only the last entry, so each entry is read by itself and the exemption
    needs the path to be unique."""
    member = _own_member(cli_wheel)
    with pytest.warns(UserWarning, match="Duplicate name"):
        wheel = _copy(cli_wheel, tmp_path / "w", change={member: first}, add={member: last})
    _refused(wheel.parent)
    assert f"# evidence: notice:{member}" in sl.worksheet(wheel.parent)


@pytest.mark.parametrize("package", ["other_tool", "decoy_engine", "decoy_cli_extra"])
def test_another_package_with_an_identical_notice_is_refused(tmp_path, package):
    """Under its own dist-info, and under a dist-info folder that is named like the CLI's."""
    for number, record in enumerate((f"{package}-1.0.0", "decoy_cli-1.0.0")):
        wheels = tmp_path / str(number)
        wheels.mkdir()
        with zipfile.ZipFile(wheels / f"{package}-1.0.0-py3-none-any.whl", "w") as archive:
            archive.writestr(f"{record}.dist-info/licenses/NOTICE", NOTICE)
        _refused(wheels)


def _stage(cli_wheel: Path, tmp_path: Path) -> tuple[Path, list[dict]]:
    stage = tmp_path / "stage"
    site = stage / SITE
    site.mkdir(parents=True)
    with zipfile.ZipFile(cli_wheel) as archive:
        archive.extractall(site)
    sl.stage_component_texts(stage, sl.check_runtime_record("linux-x86_64"))
    return stage, [{"filename": cli_wheel.name, "sha256": "0" * 64}]


def test_the_signing_check_reads_the_installed_notice_the_same_way(cli_wheel, tmp_path):
    stage, wheels = _stage(cli_wheel, tmp_path)
    sl.verify_stage_licences(stage, target="linux-x86_64", wheels=wheels)
    installed = stage / SITE / _own_member(cli_wheel)
    installed.write_bytes(NOTICE + b"\n")
    with pytest.raises(StepFailed) as err:
        sl.verify_stage_licences(stage, target="linux-x86_64", wheels=wheels)
    assert err.value.code == "bundle_legal_file_missing"


def test_a_package_the_notice_names_still_needs_its_own_row(cli_wheel, tmp_path):
    """The CLI wheel passes, and python-stdnum in the same stage passes only with its decision."""
    assert _check(cli_wheel.parent) == []
    stage, _ = _stage(cli_wheel, tmp_path)
    write_dist_info(stage / SITE, "python-stdnum", "2.2")
    sl.check_package_rows(stage)
    text = sl.LICENCES_TOML.read_text(encoding="utf-8")
    assert text.count(STDNUM_ID) == 1
    undecided = tmp_path / "licences.toml"
    undecided.write_text(text.replace(STDNUM_ID, 'id = "OTHER"\n'), encoding="utf-8")
    with pytest.raises(StepFailed):
        sl.check_package_rows(stage, allowlist=undecided)
    shutil.rmtree(stage / SITE / "python_stdnum-2.2.dist-info")
    write_dist_info(stage / SITE, "python-stdnum", "2.3")
    with pytest.raises(StepFailed):
        sl.check_package_rows(stage)
