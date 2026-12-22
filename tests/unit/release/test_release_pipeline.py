"""AT-P3, AT-P6, AT-P7, AT-P8: the release inputs of `scripts/release/_rel_inputs.py`.

No test uses the network. The asset source and every subprocess are fakes, except AT-P7, which
runs a real stub interpreter through the one `_run_tool` boundary.
"""

from __future__ import annotations

import hashlib
import os
import re
import shutil
import subprocess
import sys
import types
from pathlib import Path
from typing import Any

import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from packaging_tools import build_bundle
from packaging_tools import stage_licences as sl
from packaging_tools._verified_install import StepFailed
from packaging_tools.sign_release import sign_bytes
from tests.unit.release._stage_fixture import (
    MODEL_ASSET,
    MODEL_BYTES,
    MODEL_PIN,
    ROOT,
    install_spy,
    load_rel_inputs,
    make_interpreter,
    make_interpreter_archive,
    model_wheel,
    ner_model,
    pin_archive,
    wheel_bytes,
)

from decoy.distribution import release_identity
from decoy.distribution.targets import SUPPORTED_TARGETS


@pytest.fixture(autouse=True)
def _no_wheel_notice_check(monkeypatch):
    """These tests fake the wheels (not real zips) and the install, so there is nothing to compare.
    `test_stage_licences.py` covers the check itself."""
    monkeypatch.setattr(sl, "check_stage_carries_wheel_notices", lambda stage, wheels: None)


REAL_RUN = subprocess.run
TAG = "native-v0.1.0"
INPUTS_ARGS = (TAG, "0.1.0", "3.12.16")
X86 = "decoy_engine_native-0.1.0-cp312-cp312-manylinux_2_28_x86_64.whl"
ARM = "decoy_engine_native-0.1.0-cp312-cp312-manylinux_2_28_aarch64.whl"
MAC = "decoy_engine_native-0.1.0-cp312-cp312-macosx_11_0_arm64.whl"
# The platform tags each target downloads and matches, written out here and not read from the module.
PLATFORMS = {
    "linux-x86_64": [f"manylinux_2_{n}_x86_64" for n in range(17, 29)] + ["manylinux2014_x86_64"],
    "linux-aarch64": [f"manylinux_2_{n}_aarch64" for n in range(17, 29)]
    + ["manylinux2014_aarch64"],
    "macos-arm64": [f"macosx_{n}_0_arm64" for n in range(11, 15)],
}


@pytest.fixture
def rel():
    return load_rel_inputs()


@pytest.fixture
def inputs(rel):
    return rel.ReleaseInputs(*INPUTS_ARGS, ner_model(rel))


def _pem(key: Ed25519PrivateKey) -> str:
    return (
        key.public_key()
        .public_bytes(serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo)
        .decode()
    )


def _sums(wheels: dict[str, bytes]) -> bytes:
    return "".join(
        f"{hashlib.sha256(b).hexdigest()}  {n}\n" for n, b in sorted(wheels.items())
    ).encode()


def _release(
    root: Path, wheels: dict[str, bytes], key: Ed25519PrivateKey, sums: bytes | None = None
) -> Path:
    root.mkdir(parents=True)
    for name, data in wheels.items():
        (root / name).write_bytes(data)
    body = _sums(wheels) if sums is None else sums
    (root / "SHA256SUMS").write_bytes(body)
    (root / "SHA256SUMS.sig").write_text(sign_bytes(body, key) + "\n", encoding="utf-8")
    return root


class FakeSource:
    """An `AssetSource` over a directory. It records every fetch it is asked for."""

    def __init__(self, root: Path) -> None:
        self.root = root
        self.calls: list[tuple[str, str, str]] = []

    def fetch(self, repo: str, tag: str, name: str, dest: Path) -> None:
        self.calls.append((repo, tag, name))
        src = self.root / name
        if not src.is_file():
            raise FileNotFoundError(name)
        shutil.copyfile(src, dest)


def _fetch(rel, inputs, root: Path, dest: Path, key: Ed25519PrivateKey, target="linux-x86_64"):
    dest.mkdir(parents=True, exist_ok=True)
    return rel.fetch_native_wheel(
        FakeSource(root), target=target, inputs=inputs, dest=dest, public_pem=_pem(key)
    )


def _refused(code: str, fn, *args, **kwargs) -> None:
    with pytest.raises(StepFailed) as err:
        fn(*args, **kwargs)
    assert err.value.code == code


# ---------------------------------------------------------------- AT-P3


def test_native_wheel_custody(rel, inputs, tmp_path, monkeypatch):
    key_a, key_b = Ed25519PrivateKey.generate(), Ed25519PrivateKey.generate()
    wheels = {X86: b"x86 wheel bytes", ARM: b"arm wheel bytes", MAC: b"mac wheel bytes"}

    # (a) valid, for each target
    root = _release(tmp_path / "ok", wheels, key_a)
    for target, name in (("linux-x86_64", X86), ("linux-aarch64", ARM), ("macos-arm64", MAC)):
        got = _fetch(rel, inputs, root, tmp_path / f"dest-{target}", key_a, target)
        assert got == tmp_path / f"dest-{target}" / name
        assert got.read_bytes() == wheels[name]

    # (b) one byte of the selected wheel changed after signing
    root = _release(tmp_path / "b", wheels, key_a)
    (root / X86).write_bytes(b"x86 wheel bytez")
    _refused("native_sums_mismatch", _fetch, rel, inputs, root, tmp_path / "db", key_a)
    assert list((tmp_path / "db").iterdir()) == []

    # (c) wheel and sums replaced together, signed by another key
    forged = {**wheels, X86: b"forged"}
    root = _release(tmp_path / "c", forged, key_b)
    _refused("native_sums_mismatch", _fetch, rel, inputs, root, tmp_path / "dc", key_a)
    assert list((tmp_path / "dc").iterdir()) == []

    # (d) signature missing
    root = _release(tmp_path / "d", wheels, key_a)
    (root / "SHA256SUMS.sig").unlink()
    _refused("native_sums_mismatch", _fetch, rel, inputs, root, tmp_path / "dd", key_a)
    assert list((tmp_path / "dd").iterdir()) == []

    # (e) a malformed line, validly signed
    root = _release(tmp_path / "e", wheels, key_a, sums=_sums(wheels) + b"not a sums line\n")
    _refused("sha256sums_malformed", _fetch, rel, inputs, root, tmp_path / "de", key_a)
    assert list((tmp_path / "de").iterdir()) == []

    # (f) identity: the repo is ENGINE_REPO at call time, and only three assets are fetched
    monkeypatch.setattr(release_identity, "ENGINE_REPO", "fixture-org/fixture-engine")
    root = _release(tmp_path / "f", wheels, key_a)
    source = FakeSource(root)
    (tmp_path / "df").mkdir()
    rel.fetch_native_wheel(
        source, target="linux-x86_64", inputs=inputs, dest=tmp_path / "df", public_pem=_pem(key_a)
    )
    repo = "fixture-org/fixture-engine"
    assert source.calls == [
        (repo, TAG, "SHA256SUMS"),
        (repo, TAG, "SHA256SUMS.sig"),
        (repo, TAG, X86),
    ]


# ---------------------------------------------------------------- AT-P6


def _pip_argv(py_src: Path, target: str, lock: Path, dest: Path) -> list[str]:
    argv = [
        str(py_src / "bin" / "python3"), "-I", "-m", "pip", "download", "--isolated",
        "--require-hashes", "--only-binary=:all:", "--no-deps", "-r", str(lock),
        "--python-version", "3.12", "--implementation", "cp", "--abi", "cp312",
    ]  # fmt: skip
    for tag in PLATFORMS[target]:
        argv += ["--platform", tag]
    return [*argv, "--dest", str(dest)]


class ToolSpy:
    """A stand-in for the `subprocess` module of `_rel_inputs`. It starts nothing: it records the
    call and, for a pip download, writes the wheels the test chose into `--dest`."""

    def __init__(self, downloads: dict[str, bytes] | None = None, rc: int = 0) -> None:
        self.calls: list[dict[str, Any]] = []
        self.downloads = downloads or {}
        self.rc = rc
        self.run = self._run
        self.PIPE = subprocess.PIPE

    def _run(self, argv: list[str], **kwargs: object) -> subprocess.CompletedProcess[str]:
        self.calls.append({"argv": list(argv), **kwargs})
        if "download" in argv:
            dest = Path(argv[argv.index("--dest") + 1])
            dest.mkdir(parents=True, exist_ok=True)
            for name, data in self.downloads.items():
                (dest / name).write_bytes(data)
        return subprocess.CompletedProcess(argv, self.rc, "", "")


ALPHA = ("alpha-1.0-py3-none-any.whl", b"alpha bytes")
BETA = ("beta-2.0-py3-none-any.whl", b"beta bytes")


def _fixture_lock(path: Path, triple="x86_64-unknown-linux-gnu") -> Path:
    h = lambda data: hashlib.sha256(data).hexdigest()  # noqa: E731
    path.write_text(
        "# This file was autogenerated by uv via the following command:\n"
        f"#    scripts/dev/lock.sh (--python-platform {triple} --python-version 3.12)\n"
        f"alpha==1.0 \\\n    --hash=sha256:{'0' * 64} \\\n    --hash=sha256:{h(ALPHA[1])}\n"
        "    # via beta\n"
        f"beta==2.0 \\\n    --hash=sha256:{h(BETA[1])}\n",
        encoding="utf-8",
    )
    return path


def _closure(rel, inputs, spy, tmp_path: Path, lock: Path, target="linux-x86_64"):
    rel.subprocess = spy
    if not (tmp_path / "py").exists():
        make_interpreter(tmp_path / "py", tmp_path / "ctl")
    return rel.download_closure(
        target=target, lock=lock, dest=tmp_path / "dl", inputs=inputs, python_src=tmp_path / "py"
    )


def test_wheel_closure_custody(rel, inputs, tmp_path, monkeypatch):
    monkeypatch.setattr(rel, "subprocess", rel.subprocess)  # restored after the test
    py = tmp_path / "py"

    # (a) the argv, in full, for every target's own lock
    for target in PLATFORMS:
        lock = ROOT / "packaging_tools" / "locks" / f"runtime-{target}.lock"
        spy = ToolSpy()
        _refused("wheel_closure_mismatch", _closure, rel, inputs, spy, tmp_path, lock, target)
        assert [c["argv"] for c in spy.calls] == [_pip_argv(py, target, lock, tmp_path / "dl")]

    # (b) the aarch64 leg given the x86_64 lock: refused before any pip call
    spy = ToolSpy()
    x86_lock = ROOT / "packaging_tools" / "locks" / "runtime-linux-x86_64.lock"
    _refused(
        "lock_platform_mismatch", _closure, rel, inputs, spy, tmp_path, x86_lock, "linux-aarch64"
    )
    assert spy.calls == []

    # (c) the downloaded set must equal the lock
    lock = _fixture_lock(tmp_path / "fixture.lock")
    both = dict([ALPHA, BETA])
    assert [p.name for p in _closure(rel, inputs, ToolSpy(both), tmp_path / "c1", lock)] == sorted(
        both
    )
    changed = {**both, ALPHA[0]: b"other bytes"}
    _refused(
        "wheel_closure_mismatch", _closure, rel, inputs, ToolSpy(changed), tmp_path / "c2", lock
    )
    extra = {**both, "gamma-1.0-py3-none-any.whl": b"extra"}
    _refused("wheel_closure_mismatch", _closure, rel, inputs, ToolSpy(extra), tmp_path / "c3", lock)
    _refused(
        "wheel_closure_mismatch",
        _closure,
        rel,
        inputs,
        ToolSpy(dict([ALPHA])),
        tmp_path / "c4",
        lock,
    )

    # (d) pip exits non-zero
    _refused(
        "release_tool_failed", _closure, rel, inputs, ToolSpy(both, rc=1), tmp_path / "c5", lock
    )


@pytest.mark.parametrize(
    "unmatched",
    [
        ["decoy_engine_other-0.1.0-cp312-cp312-manylinux_2_28_x86_64.whl"],
        [ARM],
        ["decoy_engine_native-0.1.0-cp311-cp311-manylinux_2_28_x86_64.whl"],
        ["decoy_engine_native-0.1.1-cp312-cp312-manylinux_2_28_x86_64.whl"],
        ["decoy_engine_native-0.1.0-cp312-cp312-manylinux_2_28_x86_64.manylinux2014_x86_64.whl"],
        [X86, "decoy_engine_native-0.1.0-cp312-cp312-manylinux_2_17_x86_64.whl"],
    ],
)
def test_native_match_refuses(rel, inputs, tmp_path, unmatched):
    key = Ed25519PrivateKey.generate()
    root = _release(tmp_path / "rel", {n: n.encode() for n in unmatched}, key)
    _refused("native_wheel_unmatched", _fetch, rel, inputs, root, tmp_path / "dest", key)
    assert list((tmp_path / "dest").iterdir()) == []


def test_build_wheels_argv(rel, tmp_path, monkeypatch):
    spy = ToolSpy()
    monkeypatch.setattr(rel, "subprocess", spy)
    out, srcs = tmp_path / "out", [tmp_path / "cli", tmp_path / "engine"]
    rel.build_wheels(sources=srcs, dest=out)
    exe_dir = str(Path(sys.executable).parent)
    assert [c["argv"] for c in spy.calls] == [
        [sys.executable, "-m", "build", "--wheel", "--no-isolation", "--outdir", str(out), str(s)]
        for s in srcs
    ]
    assert all(
        c["env"] == {"LC_ALL": "C.UTF-8", "LANG": "C.UTF-8", "PATH": f"{exe_dir}:/usr/bin:/bin"}
        for c in spy.calls
    )


def _git_argvs(dest: Path, repo: str, sha: str) -> list[list[str]]:
    git = shutil.which("git")
    return [
        [git, "-C", str(dest), "init", "-q"],
        [git, "-C", str(dest), "fetch", "-q", "--depth", "1", f"https://github.com/{repo}", sha],
        [git, "-C", str(dest), "checkout", "-q", "--detach", sha],
    ]


def test_engine_source_identity(rel, tmp_path, monkeypatch):
    spy = ToolSpy()
    monkeypatch.setattr(rel, "subprocess", spy)
    real = ROOT / "requirements-dev.lock"
    sha = re.search(
        r"^decoy-engine @ git\+https://github\.com/\S+@([0-9a-f]{40})$", real.read_text(), re.M
    )[1]
    got = rel.fetch_engine_source(dev_lock=real, dest=tmp_path / "src")
    assert got == tmp_path / "src"
    assert [c["argv"] for c in spy.calls] == _git_argvs(
        tmp_path / "src", "decoy-data/decoy-engine", sha
    )

    # A destination that already holds files could carry local edits into the wheel.
    used = tmp_path / "used"
    used.mkdir()
    (used / "stray.py").write_text("x = 1\n", encoding="utf-8")
    before = len(spy.calls)
    _refused("dest_not_fresh", rel.fetch_engine_source, dev_lock=real, dest=used)
    assert len(spy.calls) == before

    bad = [
        f"forked-org/decoy-engine@{sha}",
        f"someone/decoy-engine@{sha}",
        f"decoy-data/decoy-platform@{sha}",
        f"Decoy-Data/decoy-engine@{sha}",
        "decoy-data/decoy-engine@a178271",
    ]
    for i, spec in enumerate(bad):
        lock = tmp_path / f"dev{i}.lock"
        lock.write_text(f"decoy-engine @ git+https://github.com/{spec}\n", encoding="utf-8")
        before = len(spy.calls)
        _refused(
            "release_identity_mismatch",
            rel.fetch_engine_source,
            dev_lock=lock,
            dest=tmp_path / f"s{i}",
        )
        assert len(spy.calls) == before


def test_engine_pin_returns_the_sha_only(rel, tmp_path):
    sha = "a" * 40
    repo = release_identity.ENGINE_REPO
    line = f"decoy-engine @ git+https://github.com/{repo}@{sha}\n"
    lock = tmp_path / "ok.lock"
    lock.write_text(line, encoding="utf-8")
    got = rel.engine_pin(lock)
    assert isinstance(got, str) and got == sha
    bad = {
        "none": "alpha==1.0\n",
        "two": line + line,
        "repo": f"decoy-engine @ git+https://github.com/decoy-data/decoy-platform@{sha}\n",
        "short": f"decoy-engine @ git+https://github.com/{repo}@a178271\n",
    }
    for name, text in bad.items():
        (tmp_path / f"{name}.lock").write_text(text, encoding="utf-8")
        _refused("release_identity_mismatch", rel.engine_pin, tmp_path / f"{name}.lock")


def test_engine_tag_reads_the_one_exact_pin(rel, tmp_path):
    def project(*deps: str) -> Path:
        path = tmp_path / f"p{len(list(tmp_path.glob('p*.toml')))}.toml"
        listed = ", ".join(f'"{d}"' for d in deps)
        path.write_text(f"[project]\nname = 'x'\ndependencies = [{listed}]\n", encoding="utf-8")
        return path

    assert rel.engine_tag(project("rich", "decoy-engine==0.28.14")) == "v0.28.14"
    assert rel.engine_tag(ROOT / "pyproject.toml").startswith("v")
    for deps in (
        ("rich",),
        ("decoy-engine==0.28.14", "decoy-engine==0.28.15"),
        ("decoy-engine>=0.28",),
        ("decoy-engine==0.29.0rc1",),
    ):
        _refused("release_identity_mismatch", rel.engine_tag, project(*deps))


def _stage(
    rel, inputs, tmp_path, monkeypatch, *, version="Python 3.12.16", exit_code=0,
    target="linux-x86_64", platform="linux-x86_64", wheels=(),
):  # fmt: skip
    """Run `stage` on the stub interpreter. `_rel_inputs` processes are real, recorded on the way
    through; the pip install inside `build_bundle` is the fake that writes one file."""
    seen: list[dict[str, Any]] = []
    installs: list[dict[str, Any]] = []

    def through(argv, **kwargs):
        seen.append({"argv": list(argv), **kwargs})
        return REAL_RUN(argv, **kwargs)

    monkeypatch.setattr(rel, "subprocess", types.SimpleNamespace(run=through, PIPE=subprocess.PIPE))
    monkeypatch.setattr(build_bundle, "subprocess", install_spy(installs))
    # The SBOM tool needs uv and the network; `test_stage_sbom.py` runs the real call path.
    monkeypatch.setattr(rel, "make_sbom", lambda pins, version, work: b"{}")
    ctl = tmp_path / "ctl"
    py = make_interpreter_archive(tmp_path, ctl, version, platform)
    pin_archive(monkeypatch, py)
    (ctl / "exit").write_text(f"{exit_code}\n", encoding="utf-8")

    def run() -> Path:
        return rel.stage(
            version="1.0.0", target=target, python_archive=py,
            wheels=[model_wheel(tmp_path / "models"), *wheels],
            out_dir=tmp_path / "out", inputs=inputs,
        )  # fmt: skip

    return run, seen, installs, ctl


def test_stage_install_is_offline_and_pinned(rel, inputs, tmp_path, monkeypatch):
    run, _, installs, _ = _stage(rel, inputs, tmp_path, monkeypatch)
    stage = run()
    (call,) = installs
    py = str(stage / "python" / "bin" / "python3")
    assert call["argv"][:7] == [py, "-I", "-m", "pip", "install", "--isolated", "--no-index"]
    assert "decoy-engine-native==0.1.0" in call["argv"]
    assert "decoy-cli[all,otel]==1.0.0" in call["argv"]
    assert MODEL_PIN in call["argv"]
    assert call["env"]["PIP_CONFIG_FILE"] == os.devnull


def test_child_environments_ignore_the_caller(rel, inputs, tmp_path, monkeypatch):
    seeded = {
        "PIP_PYTHON": "/elsewhere/python", "PIP_FIND_LINKS": "/elsewhere/wheels",
        "PIP_INDEX_URL": "https://index.invalid/simple", "DECOY_SEED_SECRET": "seeded-secret",
    }  # fmt: skip
    cfg = tmp_path / "pip.conf"
    cfg.write_text(f"[global]\nfind-links = {tmp_path}\n", encoding="utf-8")
    for name, value in {**seeded, "PIP_CONFIG_FILE": str(cfg)}.items():
        monkeypatch.setenv(name, value)

    # the pip download
    spy = ToolSpy()
    monkeypatch.setattr(rel, "subprocess", spy)
    make_interpreter(tmp_path / "py", tmp_path / "ctl0")
    lock = _fixture_lock(tmp_path / "fixture.lock")
    _refused("wheel_closure_mismatch", rel.download_closure, target="linux-x86_64", lock=lock,
             dest=tmp_path / "dl", inputs=inputs, python_src=tmp_path / "py")  # fmt: skip
    (call,) = spy.calls
    assert call["argv"] == _pip_argv(tmp_path / "py", "linux-x86_64", lock, tmp_path / "dl")
    assert call["env"] == {
        "LC_ALL": "C.UTF-8", "LANG": "C.UTF-8", "PATH": f"{tmp_path / 'py' / 'bin'}:/usr/bin:/bin",
        "PIP_CONFIG_FILE": os.devnull,
    }  # fmt: skip

    # the stage install
    run, _, installs, _ = _stage(rel, inputs, tmp_path / "s", monkeypatch)
    stage = run()
    (call,) = installs
    assert "--isolated" in call["argv"]
    assert call["env"] == {
        "LC_ALL": "C.UTF-8", "LANG": "C.UTF-8", "PATH": f"{stage / 'python' / 'bin'}:/usr/bin:/bin",
        "PIP_CONFIG_FILE": os.devnull,
    }  # fmt: skip


# ---------------------------------------------------------------- AT-P7


def test_companion_abi_check(rel, inputs, tmp_path, monkeypatch):
    monkeypatch.setenv("DECOY_SEED_SECRET", "seeded-secret")

    # (a) exit 0
    run, seen, _, ctl = _stage(rel, inputs, tmp_path / "a", monkeypatch)
    stage = run()
    py = str(stage / "python" / "bin" / "python3")
    selfcheck = [c for c in seen if "decoy.distribution.selfcheck" in c["argv"]]
    assert [c["argv"] for c in selfcheck] == [
        [py, "-I", "-B", "-m", "decoy.distribution.selfcheck", "--json"]
    ]
    assert selfcheck[0]["env"] == {
        "LC_ALL": "C.UTF-8", "LANG": "C.UTF-8", "PATH": f"{stage / 'python' / 'bin'}:/usr/bin:/bin",
    }  # fmt: skip
    assert (ctl / "argv").read_text().split() == [
        "-I",
        "-B",
        "-m",
        "decoy.distribution.selfcheck",
        "--json",
    ]
    assert (ctl / "secret").read_text() == ""

    # (b) exit 1
    run, *_ = _stage(rel, inputs, tmp_path / "b", monkeypatch, exit_code=1)
    _refused("native_abi_mismatch", run)

    # (c) another patch version: refused before any install
    run, _, installs, _ = _stage(rel, inputs, tmp_path / "c", monkeypatch, version="Python 3.12.15")
    _refused("interpreter_version_mismatch", run)
    assert installs == []


# ---------------------------------------------------------------- AT-P8


def test_run_tool_policy(rel, inputs, tmp_path, monkeypatch):
    spy = ToolSpy()
    monkeypatch.setattr(rel, "subprocess", spy)
    py = make_interpreter(tmp_path / "py", tmp_path / "ctl")
    bundled = py / "bin" / "python3"
    git = shutil.which("git")
    url = f"https://github.com/{release_identity.ENGINE_REPO}"
    sha = "a" * 40
    lock, dest = tmp_path / "x.lock", tmp_path / "dest"
    pip = _pip_argv(py, "linux-x86_64", lock, dest)
    selfcheck = [str(bundled), "-I", "-B", "-m", "decoy.distribution.selfcheck", "--json"]

    accepted = [
        pip,
        [
            sys.executable,
            "-m",
            "build",
            "--wheel",
            "--no-isolation",
            "--outdir",
            str(dest),
            str(tmp_path),
        ],
        [str(bundled), "--version"],
        [str(bundled), "-I", "-B", "-c", "import sysconfig; print(sysconfig.get_platform())"],
        selfcheck,
        [git, "-C", str(dest), "init", "-q"],
        [git, "-C", str(dest), "fetch", "-q", "--depth", "1", url, sha],
        [git, "-C", str(dest), "checkout", "-q", "--detach", sha],
    ]
    for argv in accepted:
        rel._run_tool(argv, bundled_python=bundled)
    assert [c["argv"] for c in spy.calls] == accepted
    spy.calls.clear()

    spoof = tmp_path / "spoof" / "python3"
    spoof.parent.mkdir()
    shutil.copy(bundled, spoof)
    no_isolated = [a for a in pip if a != "--isolated"]
    refused = [
        ([sys.executable, *pip[1:]], bundled),
        (no_isolated, bundled),
        ([str(bundled), "-I", "-m", "pip", "install", "--no-index", "x"], bundled),
        ([sys.executable, "-c", "pass"], bundled),
        ([sys.executable, "-m", "http.server"], bundled),
        ([git, "-C", str(dest), "push"], bundled),
        ([git, "-C", str(dest), "config", "user.name", "x"], bundled),
        (
            [
                git,
                "-C",
                str(dest),
                "fetch",
                "-q",
                "--depth",
                "1",
                "https://github.com/someone/else",
                sha,
            ],
            bundled,
        ),
        (["python3", "--version"], bundled),
        ([str(spoof), "--version"], bundled),
        ([str(bundled), "-I", "-B", "-m", "decoy.cli"], bundled),
        ([str(bundled), "-I", "-m", "decoy.distribution.selfcheck", "--json"], bundled),
        ([str(bundled), "--version"], None),
        ([str(bundled), "-I", "-c", "import os; print(os.environ)"], bundled),
    ]
    for argv, interpreter in refused:
        _refused("release_tool_refused", rel._run_tool, argv, bundled_python=interpreter)
    assert spy.calls == []


def test_read_inputs_reads_the_committed_pins(rel):
    pins = rel.read_inputs()
    assert (pins.native_tag, pins.native_version) == ("native-v0.1.0", "0.1.0")
    assert pins.python == "3.12.16"


def test_relative_paths_are_made_absolute(rel, inputs, tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    make_interpreter(tmp_path / "py", tmp_path / "ctl")
    spy = ToolSpy()
    monkeypatch.setattr(rel, "subprocess", spy)
    lock = _fixture_lock(tmp_path / "fixture.lock")
    _refused("wheel_closure_mismatch", rel.download_closure, target="linux-x86_64", lock=lock,
             dest=Path("dl"), inputs=inputs, python_src=Path("py"))  # fmt: skip
    assert spy.calls[0]["argv"][0] == str(tmp_path / "py" / "bin" / "python3")

    _stage(rel, inputs, tmp_path / "s", monkeypatch)
    monkeypatch.chdir(tmp_path / "s")
    staged = rel.stage(
        version="1.0.0", target="linux-x86_64", python_archive=Path("cpython.tar.gz"),
        wheels=[model_wheel(tmp_path / "s" / "models")],
        out_dir=Path("rel-out"), inputs=inputs,
    )  # fmt: skip
    assert staged == tmp_path / "s" / "rel-out" / "decoy-1.0.0-linux-x86_64"


@pytest.mark.parametrize("which", ["build_wheels", "download_closure", "fetch_native_wheel"])
def test_used_destination_is_refused(rel, inputs, tmp_path, monkeypatch, which):
    dest = tmp_path / "dest"
    dest.mkdir()
    (dest / "old.whl").write_bytes(b"yesterday")
    spy = ToolSpy()
    monkeypatch.setattr(rel, "subprocess", spy)
    source = FakeSource(tmp_path / "release")
    key = Ed25519PrivateKey.generate()
    calls = {
        "build_wheels": lambda: rel.build_wheels(sources=[tmp_path / "src"], dest=dest),
        "download_closure": lambda: rel.download_closure(
            target="linux-x86_64", lock=_fixture_lock(tmp_path / "f.lock"), dest=dest,
            inputs=inputs, python_src=tmp_path / "py",
        ),
        "fetch_native_wheel": lambda: rel.fetch_native_wheel(
            source, target="linux-x86_64", inputs=inputs, dest=dest, public_pem=_pem(key)
        ),
    }  # fmt: skip
    _refused("dest_not_fresh", calls[which])
    assert spy.calls == [] and source.calls == []
    assert [p.name for p in dest.iterdir()] == ["old.whl"]


def test_stage_installs_only_the_listed_wheels(rel, inputs, tmp_path, monkeypatch):
    listed = [
        tmp_path / "pool" / "a-1-py3-none-any.whl",
        tmp_path / "pool" / "b-1-py3-none-any.whl",
    ]
    listed[0].parent.mkdir()
    for path in [*listed, tmp_path / "pool" / "c-1-py3-none-any.whl"]:
        path.write_bytes(wheel_bytes(path.name.split("-")[0], "1"))
    run, _, installs, _ = _stage(rel, inputs, tmp_path / "s", monkeypatch, wheels=listed)
    run()
    assert [c["links"] for c in installs] == [
        ["a-1-py3-none-any.whl", "b-1-py3-none-any.whl", MODEL_ASSET]
    ]


def test_interpreter_for_another_target_is_refused(rel, inputs, tmp_path, monkeypatch):
    run, _, installs, _ = _stage(rel, inputs, tmp_path, monkeypatch, target="linux-aarch64")
    _refused("interpreter_target_mismatch", run)
    assert installs == [] and not list((tmp_path / "out").glob("decoy-*"))


# What `sysconfig.get_platform()` prints for an interpreter of each supported target.
INTERPRETER_PLATFORM = {
    "linux-x86_64": "linux-x86_64",
    "linux-aarch64": "linux-aarch64",
    "macos-arm64": "macosx-11.0-arm64",
}


def test_target_tables_cover_exactly_the_supported_targets(rel):
    assert set(rel.TARGET_TAGS) == set(SUPPORTED_TARGETS) == set(INTERPRETER_PLATFORM)


@pytest.mark.parametrize("target", list(SUPPORTED_TARGETS))
def test_interpreter_for_its_own_target_is_accepted(rel, inputs, tmp_path, monkeypatch, target):
    platform = INTERPRETER_PLATFORM[target]
    run, _, installs, _ = _stage(
        rel, inputs, tmp_path, monkeypatch, target=target, platform=platform
    )
    run()
    assert len(installs) == 1


@pytest.mark.parametrize("target", list(SUPPORTED_TARGETS))
def test_interpreter_for_another_target_is_refused_for_every_target(
    rel, inputs, tmp_path, monkeypatch, target
):
    other = next(t for t in SUPPORTED_TARGETS if t != target)
    run, _, installs, _ = _stage(
        rel, inputs, tmp_path, monkeypatch, target=target, platform=INTERPRETER_PLATFORM[other]
    )
    _refused("interpreter_target_mismatch", run)
    assert installs == []


def test_unknown_target_is_refused(rel, inputs, tmp_path, monkeypatch):
    run, _, installs, _ = _stage(rel, inputs, tmp_path, monkeypatch, target="windows-x86_64")
    _refused("interpreter_target_mismatch", run)
    assert installs == []


# ---------------------------------------------------------------- the NER model input


def _model_source(tmp_path: Path, data: bytes = MODEL_BYTES, name: str = MODEL_ASSET) -> FakeSource:
    root = tmp_path / "models-release"
    root.mkdir(exist_ok=True)
    (root / name).write_bytes(data)
    return FakeSource(root)


def test_fetch_ner_model_writes_the_checked_bytes(rel, inputs, tmp_path):
    source = _model_source(tmp_path)
    got = rel.fetch_ner_model(source, inputs=inputs, dest=tmp_path / "dest")
    assert got == tmp_path / "dest" / MODEL_ASSET
    assert got.read_bytes() == MODEL_BYTES
    # One fixed repo and the pinned tag: nothing else is asked for.
    assert source.calls == [(release_identity.NER_MODEL_REPO, inputs.ner_model.tag, MODEL_ASSET)]


def test_fetch_ner_model_refuses_a_wrong_hash(rel, inputs, tmp_path):
    source = _model_source(tmp_path, data=MODEL_BYTES + b"x")
    _refused("ner_model_mismatch", rel.fetch_ner_model, source, inputs=inputs, dest=tmp_path / "d")
    assert list((tmp_path / "d").iterdir()) == []


def test_fetch_ner_model_refuses_a_missing_asset(rel, inputs, tmp_path):
    source = FakeSource(tmp_path / "empty")
    _refused("ner_model_missing", rel.fetch_ner_model, source, inputs=inputs, dest=tmp_path / "d")
    assert list((tmp_path / "d").iterdir()) == []


def test_fetch_ner_model_refuses_a_wrong_name(rel, inputs, tmp_path):
    other = rel.NerModel(
        "en_core_web_md", "3.8.0", "t", "en_core_web_md-3.8.0.tar.gz",
        inputs.ner_model.sha256, inputs.ner_model.spacy_range,
    )  # fmt: skip
    wrong = rel.ReleaseInputs(inputs.native_tag, inputs.native_version, inputs.python, other)
    source = _model_source(tmp_path)
    _refused("ner_model_mismatch", rel.fetch_ner_model, source, inputs=wrong, dest=tmp_path / "d")
    assert source.calls == []


def test_stage_refuses_a_missing_model_wheel(rel, inputs, tmp_path, monkeypatch):
    _, _, installs, _ = _stage(rel, inputs, tmp_path, monkeypatch)
    with pytest.raises(StepFailed) as err:
        rel.stage(
            version="1.0.0", target="linux-x86_64", python_archive=tmp_path / "cpython.tar.gz", wheels=[],
            out_dir=tmp_path / "out2", inputs=inputs,
        )  # fmt: skip
    assert err.value.code == "ner_model_missing"
    assert installs == []


def test_stage_refuses_a_model_wheel_with_other_bytes(rel, inputs, tmp_path, monkeypatch):
    _stage(rel, inputs, tmp_path, monkeypatch)
    forged = tmp_path / "forged" / MODEL_ASSET
    forged.parent.mkdir()
    forged.write_bytes(b"not the pinned bytes")
    with pytest.raises(StepFailed) as err:
        rel.stage(
            version="1.0.0", target="linux-x86_64", python_archive=tmp_path / "cpython.tar.gz", wheels=[forged],
            out_dir=tmp_path / "out2", inputs=inputs,
        )  # fmt: skip
    assert err.value.code == "ner_model_mismatch"


def test_the_committed_model_pin_is_read(rel):
    model = rel.read_inputs().ner_model
    assert model.pin == "en_core_web_sm==3.8.0"
    assert model.asset == "en_core_web_sm-3.8.0-py3-none-any.whl"
    assert model.sha256 == "1932429db727d4bff3deed6b34cfc05df17794f4a52eeb26cf8928f7c1a0fb85"
