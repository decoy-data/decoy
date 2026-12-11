"""AT-VC1 and AT-VC2: the seven links of the release version chain."""

from __future__ import annotations

import ast
import json
import zipfile
from pathlib import Path

import pytest
from packaging_tools import candidate
from packaging_tools._verified_install import StepFailed
from tests.unit.release._rel_loader import load_rel

chain = load_rel("_rel_chain")
rel_inputs = load_rel("_rel_inputs")

V = "1.0.0"
BAD = "0.1.0"


def _tree(root: Path, *, pyproject: str = V, module: str = V) -> Path:
    (root / "src" / "decoy").mkdir(parents=True)
    (root / "pyproject.toml").write_text(
        f'[project]\nname = "decoy-cli"\nversion = "{pyproject}"\n'
    )
    (root / "src" / "decoy" / "_version.py").write_text(f'__version__ = "{module}"\n')
    return root


def _wheel(
    root: Path,
    version: str = V,
    *,
    dist: str = "decoy_cli",
    meta: str | None = None,
    named: str = V,
    filename_dist: str | None = None,
) -> Path:
    root.mkdir(parents=True, exist_ok=True)
    path = root / f"{filename_dist or dist}-{named}-py3-none-any.whl"
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr(
            f"{dist}-{named}.dist-info/METADATA",
            meta
            if meta is not None
            else f"Metadata-Version: 2.1\nName: {dist}\nVersion: {version}\n",
        )
    return path


def _stage(root: Path, name: str, *, info: str = V, manifest: str = V) -> Path:
    stage = root / name
    stage.mkdir(parents=True)
    (stage / "BUNDLE_INFO.json").write_text(json.dumps({"version": info}))
    (stage / "manifest.json").write_text(json.dumps({"version": manifest}))
    return stage


def _record(root: Path, version: str = V) -> Path:
    path = root / "candidate.json"
    record = {
        "schema": candidate.SCHEMA,
        "cli_version": version,
        "cli_sha": "a" * 40,
        "engine_tag": "v0.28.14",
        "engine_commit": "b" * 40,
        "sha256sums_sha256": "c" * 64,
    }
    path.write_text(json.dumps(record))
    return path


class Good:
    """Every link right. A cell changes one."""

    def __init__(self, root: Path) -> None:
        self.tree = _tree(root / "tree")
        self.wheels = [_wheel(root / "wheels")]
        self.stages = [_stage(root / "stages", "a"), _stage(root / "stages", "b")]
        self.installed = [V, V]
        self.candidate = _record(root)

    def kw(self) -> dict[str, object]:
        return {
            "tree": self.tree,
            "wheels": self.wheels,
            "stages": self.stages,
            "installed": self.installed,
            "candidate": self.candidate,
        }


@pytest.fixture
def good(tmp_path: Path) -> Good:
    return Good(tmp_path)


def test_every_link_right_passes(good: Good, capsys: pytest.CaptureFixture[str]) -> None:
    assert chain.check_version(f"v{V}", **good.kw()) == V
    assert chain.bad_link(V, **good.kw()) is None
    assert capsys.readouterr().err == ""


def _break(good: Good, tmp_path: Path, link: int, how: str = "") -> None:
    if link == 2:
        _tree(good.tree.parent / "t2", pyproject=BAD)
        good.tree = good.tree.parent / "t2"
    elif link == 3:
        good.tree = _tree(tmp_path / "t3", module=BAD)
    elif link == 4 and how == "none":
        good.wheels = [_wheel(tmp_path / "w2", dist="other_dist")]
    elif link == 4:
        good.wheels = [_wheel(tmp_path / "w3", BAD)]
    elif link == 5:
        which = {"info": {"info": BAD}, "manifest": {"manifest": BAD}}[how]
        good.stages = [_stage(tmp_path / "s2", "a", **which)]
    elif link == 6:
        good.installed = [BAD]
    elif link == 7:
        (tmp_path / "c2").mkdir()
        good.candidate = _record(tmp_path / "c2", BAD)


CELLS = [
    (2, ""),
    (3, ""),
    (4, ""),
    (4, "none"),
    (5, "info"),
    (5, "manifest"),
    (6, ""),
    (7, ""),
]


@pytest.mark.parametrize(("link", "how"), CELLS, ids=[f"link{n}-{h or 'x'}" for n, h in CELLS])
def test_one_wrong_link_is_named(
    good: Good,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    link: int,
    how: str,
) -> None:
    _break(good, tmp_path, link, how)
    assert chain.bad_link(V, **good.kw()) == link
    with pytest.raises(StepFailed) as raised:
        chain.check_version(f"v{V}", **good.kw())
    assert raised.value.code == "version_chain_mismatch"
    assert capsys.readouterr().err == f"version chain: link {link}\n"


def test_the_lower_link_is_reported(good: Good, tmp_path: Path) -> None:
    _break(good, tmp_path, 7)
    _break(good, tmp_path, 4)
    assert chain.bad_link(V, **good.kw()) == 4


def test_a_tag_that_differs_from_the_tree_is_link_two(
    good: Good, capsys: pytest.CaptureFixture[str]
) -> None:
    with pytest.raises(StepFailed):
        chain.check_version("v1.0.1", **good.kw())
    assert capsys.readouterr().err == "version chain: link 2\n"


def test_given_and_empty_fails_its_link(good: Good) -> None:
    assert chain.check_version(f"v{V}") == V
    others = good.kw()
    for name, link in (("wheels", 4), ("stages", 5), ("installed", 6)):
        kw = dict(others) | {name: []}
        assert chain.bad_link(V, **kw) == link  # type: ignore[arg-type]
        with pytest.raises(StepFailed):
            chain.check_version(f"v{V}", **kw)  # type: ignore[arg-type]
    assert chain.bad_link(V, **(dict(others) | {"wheels": None})) is None  # type: ignore[arg-type]


def test_unreadable_inputs_fail_closed(good: Good, tmp_path: Path) -> None:
    (good.stages[0] / "manifest.json").write_text("not json")
    assert chain.bad_link(V, stages=good.stages) == 5
    assert chain.bad_link(V, candidate=tmp_path / "absent.json") == 7
    assert chain.bad_link(V, tree=tmp_path / "absent") == 2
    bare = tmp_path / "bare"
    bare.mkdir()
    (bare / "x-1.0.0.whl").write_bytes(b"")
    assert chain.bad_link(V, wheels=[bare / "x-1.0.0.whl"]) == 4
    twice = _tree(tmp_path / "twice")
    (twice / "src" / "decoy" / "_version.py").write_text(
        f'__version__ = "{V}"\n__version__ = "{V}"\n'
    )
    assert chain.bad_link(V, tree=twice) == 3


def test_the_version_file_is_never_imported(tmp_path: Path) -> None:
    tree = _tree(tmp_path)
    (tree / "src" / "decoy" / "_version.py").write_text(
        f'raise RuntimeError("imported")\n__version__ = "{V}"\n'
    )
    assert chain.bad_link(V, tree=tree) == 3  # refused by its form, and nothing ran


# ---- link 6: the stub interpreter


def _stub(root: Path, out: str, code: int = 0) -> Path:
    ctl = root / "ctl"
    ctl.mkdir(parents=True)
    (ctl / "out").write_text(out, encoding="utf-8")
    (ctl / "exit").write_text(f"{code}\n", encoding="utf-8")
    stub = root / "python3"
    stub.write_text(
        "#!/bin/sh\n"
        f'CTL="{ctl}"\n'
        'printf \'%s\\n\' "$@" > "$CTL/argv"\n'
        'cat "$CTL/out"\n'
        'exit "$(cat "$CTL/exit")"\n',
        encoding="utf-8",
    )
    stub.chmod(0o755)
    return stub


def test_installed_version_argv_and_output(tmp_path: Path) -> None:
    stub = _stub(tmp_path / "ok", f"decoy {V}\n")
    assert chain.installed_version(stub) == V
    argv = (tmp_path / "ok" / "ctl" / "argv").read_text().split("\n")[:-1]
    assert argv == ["-I", "-B", "-m", "decoy", "--version"]


@pytest.mark.parametrize(
    "out", [f"Decoy {V}\n", f"decoy {V} extra\n", f"decoy {V}\ndecoy {V}\n", f"decoy {V}", ""]
)
def test_installed_version_output_is_exact(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], out: str
) -> None:
    stub = _stub(tmp_path / "x", out)
    with pytest.raises(StepFailed) as raised:
        chain.installed_version(stub)
    assert raised.value.code == "version_chain_mismatch"
    assert capsys.readouterr().err == "version chain: link 6\n"


def test_installed_version_exit_one_is_a_tool_failure(tmp_path: Path) -> None:
    stub = _stub(tmp_path / "x", f"decoy {V}\n", code=1)
    with pytest.raises(StepFailed) as raised:
        chain.installed_version(stub)
    assert raised.value.code == "release_tool_failed"


def test_the_tail_without_dash_b_is_refused(tmp_path: Path) -> None:
    stub = _stub(tmp_path / "x", f"decoy {V}\n")
    with pytest.raises(StepFailed) as raised:
        rel_inputs._run_tool([str(stub), "-I", "-m", "decoy", "--version"], bundled_python=stub)
    assert raised.value.code == "release_tool_refused"


def test_a_missing_interpreter_is_a_refusal(tmp_path: Path) -> None:
    with pytest.raises(StepFailed) as raised:
        chain.installed_version(tmp_path / "absent")
    assert raised.value.code in {"release_tool_refused", "release_tool_failed"}


# ---- AT-VC2: the tag grammar


def test_a_release_candidate_tag_passes_every_link(tmp_path: Path) -> None:
    rc = "1.0.0rc1"
    tree = _tree(tmp_path / "t", pyproject=rc, module=rc)
    wheel = _wheel(tmp_path / "w", rc, named=rc)
    stage = _stage(tmp_path / "s", "a", info=rc, manifest=rc)
    assert chain.check_version(f"v{rc}", tree=tree, wheels=[wheel], stages=[stage]) == rc


@pytest.mark.parametrize(
    "tag",
    [
        "v1.0.0-rc.1",
        "v1.0.0.rc1",
        "v1.0.0rc1\n",
        "v1.0.0rc",
        "v1.0",
        "1.0.0",
        "v01.0.0",
        "v1.0.0\n",
        "v" + chr(0x661) + ".0.0",
        "",
    ],
    ids=lambda t: repr(t),
)
def test_a_bad_tag_is_a_link_one_refusal(tag: str, capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(StepFailed) as raised:
        chain.version_from_tag(tag)
    assert raised.value.code == "version_chain_mismatch"
    with pytest.raises(StepFailed):
        chain.check_version(tag)
    assert capsys.readouterr().err == "version chain: link 1\n"


def test_a_wheel_named_for_another_version_is_link_four(tmp_path: Path) -> None:
    rc = "1.0.0rc1"
    mismatched = _wheel(tmp_path / "w", rc, named=V)  # METADATA rc, filename 1.0.0
    assert chain.bad_link(rc, wheels=[mismatched]) == 4
    assert chain.bad_link(V, wheels=[mismatched]) == 4
    renamed = _wheel(tmp_path / "w2", V, named=rc)  # METADATA 1.0.0, filename rc
    assert chain.bad_link(V, wheels=[renamed]) == 4


def test_link_five_reads_strict_utf8_json(good: Good) -> None:
    stage = good.stages[0]
    (stage / "manifest.json").write_bytes(json.dumps({"version": V}).encode("utf-16"))
    assert chain.bad_link(V, stages=good.stages) == 5
    (stage / "manifest.json").write_text(json.dumps({"version": V}))
    (stage / "BUNDLE_INFO.json").write_text(f'{{"version": "{BAD}", "version": "{V}"}}')
    assert chain.bad_link(V, stages=good.stages) == 5


@pytest.mark.parametrize(
    "text",
    [
        f'__version__ = "{V}"\n__version__: str = "1.0.1"\n',
        f'__version__ = "{V}"\n__version__ += "rc1"\n',
        f'__version__: str = "{V}"\n',
        "__version__: str\n",
        f'import os\n__version__ = "{V}"\n',
        f'__version__ = "{V}"\nprint("x")\n',
        f'__version__ = "{V}"\n__version__ = "{V}"\n',
        f'__version__ = __v = "{V}"\n',
        f'__version__, other = "{V}", 1\n',
        f'"""doc"""\n"""second"""\n__version__ = "{V}"\n',
        "",
    ],
    ids=lambda t: repr(t)[:40],
)
def test_version_file_outside_the_one_form_fails_link_three(tmp_path: Path, text: str) -> None:
    tree = _tree(tmp_path)
    (tree / "src" / "decoy" / "_version.py").write_text(text)
    assert chain.bad_link(V, tree=tree) == 3


def test_version_file_in_the_main_shape_passes(tmp_path: Path) -> None:
    tree = _tree(tmp_path)
    (tree / "src" / "decoy" / "_version.py").write_text(
        f'"""The version."""\n\n__version__ = "{V}"\n'
    )
    assert chain.bad_link(V, tree=tree) is None
    real = Path(__file__).resolve().parents[3] / "src" / "decoy" / "_version.py"
    real_text = real.read_text(encoding="utf-8")
    version = ast.literal_eval(
        next(n for n in ast.parse(real_text).body if isinstance(n, ast.Assign)).value
    )
    tree = _tree(tmp_path / "real", pyproject=version, module=version)
    (tree / "src" / "decoy" / "_version.py").write_text(real_text)
    assert chain.bad_link(version, tree=tree) is None


def test_a_zero_padded_wheel_name_is_link_four(tmp_path: Path) -> None:
    path = _wheel(tmp_path / "w", V, named="01.0.0")
    assert path.name == "decoy_cli-01.0.0-py3-none-any.whl"
    assert chain.bad_link(V, wheels=[path]) == 4


@pytest.mark.parametrize(
    "out",
    [
        b"decoy 1.0.0\r",
        b"decoy 1.0.0\r\n",
        b"decoy 1.0.0\n\n",
        b"decoy \xff\xfe\n",
        b" decoy 1.0.0\n",
    ],
)
def test_child_output_must_be_the_exact_bytes(tmp_path: Path, out: bytes) -> None:
    stub = _stub(tmp_path / "x", "")
    (tmp_path / "x" / "ctl" / "out").write_bytes(out)
    with pytest.raises(StepFailed) as raised:
        chain.installed_version(stub)
    assert raised.value.code == "version_chain_mismatch"


def test_exact_child_bytes_pass(tmp_path: Path) -> None:
    stub = _stub(tmp_path / "x", "")
    (tmp_path / "x" / "ctl" / "out").write_bytes(b"decoy 1.0.0\n")
    assert chain.installed_version(stub) == V


def test_crlf_pyproject_passes_and_cr_only_fails_link_two(tmp_path: Path) -> None:
    tree = _tree(tmp_path / "a")
    body = f'[project]\nname = "decoy-cli"\nversion = "{V}"\n'
    (tree / "pyproject.toml").write_bytes(body.replace("\n", "\r\n").encode())
    assert chain.bad_link(V, tree=tree) is None
    (tree / "pyproject.toml").write_bytes(body.replace("\n", "\r").encode())
    assert chain.bad_link(V, tree=tree) == 2


def test_version_file_decodes_like_python(tmp_path: Path) -> None:
    tree = _tree(tmp_path)
    target = tree / "src" / "decoy" / "_version.py"
    target.write_bytes(b"\xef\xbb\xbf" + f'"""The version."""\n__version__ = "{V}"\n'.encode())
    assert chain.bad_link(V, tree=tree) is None
    target.write_bytes(f'# coding: nosuchcodec\n__version__ = "{V}"\n'.encode())
    assert chain.bad_link(V, tree=tree) == 3


def test_a_wheel_of_another_distribution_is_not_counted(tmp_path: Path) -> None:
    other = _wheel(tmp_path / "w", V, dist="other_dist", filename_dist="decoy_cli")
    assert chain.bad_link(V, wheels=[other]) == 4
    wrong_name = _wheel(
        tmp_path / "w2", V, meta=f"Metadata-Version: 2.1\nName: other\nVersion: {V}\n"
    )
    assert chain.bad_link(V, wheels=[wrong_name]) == 4


def test_damaged_compressed_metadata_is_link_four(tmp_path: Path) -> None:
    path = tmp_path / f"decoy_cli-{V}-py3-none-any.whl"
    text = f"Metadata-Version: 2.1\nName: decoy_cli\nVersion: {V}\n" + "Summary: x\n" * 40
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr(f"decoy_cli-{V}.dist-info/METADATA", text)
    assert chain.bad_link(V, wheels=[path]) is None
    raw = bytearray(path.read_bytes())
    start = 30 + len(f"decoy_cli-{V}.dist-info/METADATA")
    for i in range(start + 2, start + 12):
        raw[i] ^= 0xFF
    path.write_bytes(bytes(raw))
    assert chain.bad_link(V, wheels=[path]) == 4
