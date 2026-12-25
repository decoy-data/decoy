"""AT-HO1: the three jobs of the tag run, end to end.

The real outputs of `fetch-inputs` go to `build-stage`, and those of all three targets go to
`sign-set`. The network, `pip`, the wheel build and the interpreter are fakes: the interpreter is
a shell script inside a fake archive. Nothing here opens a connection.
"""

from __future__ import annotations

import base64
import datetime as dt
import hashlib
import shutil
import tarfile
from pathlib import Path

import pytest
from packaging_tools import build_bundle, release_evidence, release_net
from scripts.dev import fetch_ci_binary
from tests.unit.release._rel_loader import load_rel
from tests.unit.release._set_fixture import PIN_DIR, TARGETS, target_dependency
from tests.unit.release._sign_fixture import _wheel, build_run, git
from tests.unit.release._stage_fixture import (
    ROOT,
    fake_install,
    model_wheel,
    ner_model,
    wheel_bytes,
)

from decoy.distribution import release_identity

VERSION = "1.0.0"
TAG = f"v{VERSION}"
NATIVE_PLATFORM = {
    "linux-x86_64": "manylinux_2_28_x86_64",
    "linux-aarch64": "manylinux_2_28_aarch64",
    "macos-arm64": "macosx_11_0_arm64",
}
PROBED = {
    "linux-x86_64": "linux-x86_64",
    "linux-aarch64": "linux-aarch64",
    "macos-arm64": "macosx-11.0-arm64",
}


def _interpreter(root: Path, ctl: Path, pool: Path, target: str) -> bytes:
    """The archive of a fake interpreter: a script that answers the version and platform probes,
    "downloads" the lock's wheels from ``pool`` and prints the installed CLI version."""
    tree = root / target / "python"
    (tree / "bin").mkdir(parents=True)
    stub = tree / "bin" / "python3"
    stub.write_text(
        "#!/bin/sh\n"
        'if [ "$1" = "--version" ]; then echo "Python 3.12.16"; exit 0; fi\n'
        f'if [ "$3" = "-c" ]; then cat "{ctl}/platform-{target}"; exit 0; fi\n'
        'if [ "$3" = "pip" ]; then\n'
        '  for last in "$@"; do :; done\n'
        f'  cp "{pool}"/*.whl "$last"; exit 0\n'
        "fi\n"
        f'if [ "$5" = "--version" ]; then echo "decoy $(cat "{ctl}/installed")"; exit 0; fi\n'
        "exit 0\n",
        encoding="utf-8",
    )
    stub.chmod(0o755)
    archive = root / f"{target}.tar.gz"
    with tarfile.open(archive, "w:gz") as tar:
        tar.add(tree, arcname="python")
    return archive.read_bytes()


class Assets:
    """The engine and model releases: signed native sums, the native wheels and the model."""

    def __init__(self, pins, inputs) -> None:
        self.files: dict[str, bytes] = {}
        sums = ""
        for platform in NATIVE_PLATFORM.values():
            name = f"decoy_engine_native-0.1.0-cp312-cp312-{platform}.whl"
            self.files[name] = wheel_bytes("decoy-engine-native", "0.1.0")
            sums += f"{hashlib.sha256(self.files[name]).hexdigest()}  {name}\n"
        self.files["SHA256SUMS"] = sums.encode()
        signature = pins.k1.sign(self.files["SHA256SUMS"])
        self.files["SHA256SUMS.sig"] = base64.b64encode(signature) + b"\n"
        self.model = inputs.ner_model

    def fetch(self, repo: str, tag: str, name: str, dest: Path) -> None:
        if repo == release_identity.NER_MODEL_REPO:
            shutil.copy(model_wheel(dest.parent / "made"), dest)
        elif name in self.files:
            dest.write_bytes(self.files[name])
        else:
            raise FileNotFoundError


class TagRun:
    def __init__(self, tmp_path: Path, pins, monkeypatch) -> None:
        run = build_run(tmp_path, pins, monkeypatch)
        self.run, self.root, self.tmp = run, run.root, tmp_path
        rel = load_rel("_rel_inputs")
        inputs = rel.ReleaseInputs("native-v0.1.0", "0.1.0", "3.12.16", ner_model(rel))
        monkeypatch.setattr(rel, "read_inputs", lambda *a, **k: inputs)
        self.inputs = inputs
        self.ctl = tmp_path / "tag-ctl"
        self.ctl.mkdir()
        (self.ctl / "installed").write_text(VERSION + "\n", encoding="utf-8")
        for name in ("LICENSE.md", "NOTICE"):
            shutil.copy(ROOT / name, self.root / name)
        self.archives: dict[str, bytes] = {}
        self.policy_urls: dict[str, str] = {}
        self._write_inputs(rel)
        self._fake_tools(rel, pins, monkeypatch)
        self.pipeline = load_rel("release_pipeline")

    def _write_inputs(self, rel) -> None:
        """The locks, the interpreter archives and the install policy of the checkout."""
        tmp_path = self.tmp
        locks = self.root / "packaging_tools" / "locks"
        locks.mkdir(parents=True)
        policy = ["[locks]"]
        tools = []
        for target in TARGETS:
            (self.ctl / f"platform-{target}").write_text(PROBED[target] + "\n", encoding="utf-8")
            pool = tmp_path / "pool" / target
            pool.mkdir(parents=True)
            name, version = target_dependency(target)
            wheel = wheel_bytes(name, version)
            (pool / f"{name.replace('-', '_')}-{version}-py3-none-any.whl").write_bytes(wheel)
            lock = locks / f"runtime-{target}.lock"
            lock.write_text(
                "# generated\n"
                f"# --python-platform {rel.TARGET_TAGS[target].triple} --python-version 3.12\n"
                f"{name}=={version} --hash=sha256:{hashlib.sha256(wheel).hexdigest()}\n",
                encoding="utf-8",
            )
            self.archives[target] = _interpreter(tmp_path / "archives", self.ctl, pool, target)
            url = f"https://example.invalid/cpython-{rel.TARGET_TAGS[target].triple}.tar.gz"
            self.policy_urls[target] = url
            key = "release_" + target.replace("-", "_")
            policy.append(f'{key} = "packaging_tools/locks/runtime-{target}.lock"')
            tools.append(
                f'[[binary_tool]]\nname = "python-{target}"\nurl = "{url}"\n'
                f'sha256 = "{hashlib.sha256(self.archives[target]).hexdigest()}"\n'
                'member = "python/"\n'
            )
        (self.root / "ci").mkdir()
        self.policy = self.root / "ci" / "install-policy.toml"
        self.policy.write_text("\n".join(policy) + "\n" + "".join(tools), encoding="utf-8")
        git(self.root, "add", "-A")
        git(self.root, "commit", "-q", "-m", "tag run inputs")

    def _fake_tools(self, rel, pins, monkeypatch) -> None:
        """The network, the wheel build and `pip`."""
        by_url = {url: self.archives[t] for t, url in self.policy_urls.items()}
        monkeypatch.setattr(fetch_ci_binary, "download", lambda url, **_: by_url[url])
        monkeypatch.setattr(
            build_bundle,
            "pinned_runtime_sha256",
            lambda target, **_: hashlib.sha256(self.archives[target]).hexdigest(),
        )
        assets = Assets(pins, self.inputs)
        monkeypatch.setattr(release_net, "ReleaseAssets", lambda: assets)

        def engine_source(*, dev_lock: Path, dest: Path) -> Path:
            assert dev_lock == self.root / "requirements-dev.lock"
            dest.mkdir(parents=True)
            (dest / "pyproject.toml").write_text("engine\n", encoding="utf-8")
            return dest

        def build_wheels(*, sources, dest: Path) -> list[Path]:
            assert [Path(s).name for s in sources] == [self.root.name, "engine"]
            dest.mkdir(parents=True)
            _wheel(dest / f"decoy_cli-{VERSION}-py3-none-any.whl", VERSION)
            (dest / "decoy_engine-0.28.14-py3-none-any.whl").write_bytes(
                wheel_bytes("decoy-engine", "0.28.14")
            )
            return sorted(dest.glob("*.whl"))

        def install(cmd: list[str], env=None) -> None:
            pool = Path(cmd[cmd.index("--find-links") + 1])
            assert list(pool.glob("decoy_engine_native-*.whl")), "no companion in the pool"
            fake_install(cmd, env)
            pin_dir = Path(cmd[0]).parent.parent.parent / PIN_DIR
            pin_dir.mkdir(parents=True, exist_ok=True)
            shutil.copy(pins.main_file, pin_dir / "release_key.pub.pem")
            shutil.copy(pins.backup_file, pin_dir / "release_backup_key.pub.pem")

        monkeypatch.setattr(rel, "fetch_engine_source", engine_source)
        monkeypatch.setattr(rel, "build_wheels", build_wheels)
        monkeypatch.setattr(build_bundle, "_run", install)
        monkeypatch.setenv("GITHUB_REF_NAME", TAG)
        monkeypatch.setenv("GITHUB_RUN_ID", "4242")

    def fetched(self, target: str) -> Path:
        return self.tmp / "jobs" / target / "inputs"

    def built(self, target: str) -> Path:
        return self.tmp / "jobs" / target / "built"

    def fetch(self, target: str) -> int:
        return self.pipeline.main(
            ["fetch-inputs", "--target", target, "--out", str(self.fetched(target))]
        )

    def build(self, target: str) -> int:
        return self.pipeline.main(
            [
                "build-stage",
                "--target",
                target,
                "--inputs",
                str(self.fetched(target)),
                "--out",
                str(self.built(target)),
            ]
        )

    def sign(self, targets=TARGETS) -> int:
        """The sign job: each download lands in its own folder, as `download-artifact` puts it."""
        stages, wheels = self.tmp / "stages", self.tmp / "wheels"
        for target in targets:
            (stages / f"stage-{target}").mkdir(parents=True)
            shutil.copy(self.built(target) / f"stage-{target}.tar", stages / f"stage-{target}")
            (wheels / f"wheel-{target}").mkdir(parents=True)
            for wheel in self.built(target).glob("*.whl"):
                shutil.copy(wheel, wheels / f"wheel-{target}")
        inputs = self.tmp / "sign-inputs"
        release_evidence.write_sign_inputs(
            inputs,
            run_id=4242,
            version=VERSION,
            created_at=dt.datetime.now(dt.timezone.utc).replace(microsecond=0),
            live=None,
        )
        return self.pipeline.main(
            [
                "sign-set",
                "--stages",
                str(stages),
                "--wheels",
                str(wheels),
                "--inputs",
                str(inputs),
                "--out",
                str(self.tmp / "release-set"),
            ]
        )


@pytest.fixture
def tag_run(tmp_path, release_pins, monkeypatch) -> TagRun:
    return TagRun(tmp_path, release_pins, monkeypatch)


def _last(capfd) -> str:
    return capfd.readouterr().err.splitlines()[-1]


def test_three_targets_fetch_build_and_sign_one_set(tag_run: TagRun, capfd) -> None:
    for target in TARGETS:
        assert tag_run.fetch(target) == 0, capfd.readouterr().err
        fetched = tag_run.fetched(target)
        assert {p.name for p in fetched.iterdir()} == {
            "archive",
            "python",
            "closure",
            "native",
            "model",
            "engine",
        }
        (archive,) = (fetched / "archive").iterdir()
        assert archive.read_bytes() == tag_run.archives[target]
        assert tag_run.build(target) == 0, capfd.readouterr().err
        assert {p.name for p in tag_run.built(target).iterdir()} == {
            f"stage-{target}.tar",
            f"decoy_cli-{VERSION}-py3-none-any.whl",
            "manifest.json",
            "sbom.cdx.json",
        }
    assert tag_run.run.key_calls == []
    assert tag_run.sign() == 0, capfd.readouterr().err
    assert len(list((tag_run.tmp / "release-set").iterdir())) == 36
    assert tag_run.run.key_calls == [1]


@pytest.mark.parametrize(
    ("removed", "code"),
    [
        ("archive", "candidate_set_incomplete"),
        ("native", "candidate_set_incomplete"),
        ("closure", "candidate_set_incomplete"),
        ("model", "ner_model_missing"),
        ("engine", "candidate_set_incomplete"),
    ],
)
def test_a_build_with_a_missing_input_is_refused(
    tag_run: TagRun, capfd, removed: str, code: str
) -> None:
    assert tag_run.fetch("linux-x86_64") == 0, capfd.readouterr().err
    shutil.rmtree(tag_run.fetched("linux-x86_64") / removed)
    assert tag_run.build("linux-x86_64") == 1
    assert _last(capfd) == f"release_pipeline: {code}"
    assert tag_run.run.key_calls == []


def test_a_missing_target_is_refused_before_the_key(tag_run: TagRun, capfd) -> None:
    for target in TARGETS[:2]:
        assert tag_run.fetch(target) == 0 and tag_run.build(target) == 0
    assert tag_run.sign(TARGETS[:2]) == 1
    assert _last(capfd) == "release_pipeline: candidate_set_incomplete"
    assert tag_run.run.key_calls == []


def test_an_installed_cli_of_another_version_is_refused(tag_run: TagRun, capfd) -> None:
    assert tag_run.fetch("linux-x86_64") == 0, capfd.readouterr().err
    (tag_run.ctl / "installed").write_text("0.9.0\n", encoding="utf-8")
    assert tag_run.build("linux-x86_64") == 1
    assert _last(capfd) == "release_pipeline: version_chain_mismatch"
    assert not (tag_run.built("linux-x86_64") / "stage-linux-x86_64.tar").exists()


def test_another_targets_archive_is_refused(tag_run: TagRun, capfd) -> None:
    assert tag_run.fetch("linux-x86_64") == 0, capfd.readouterr().err
    (archive,) = (tag_run.fetched("linux-x86_64") / "archive").iterdir()
    archive.write_bytes(tag_run.archives["linux-aarch64"])
    assert tag_run.build("linux-x86_64") == 1
    assert _last(capfd) == "release_pipeline: interpreter_target_mismatch"
    assert tag_run.run.key_calls == []


@pytest.mark.parametrize(
    "cell", ["url of another target", "platform of another target", "no entry for the target"]
)
def test_a_wrong_interpreter_is_refused_before_anything_uses_it(
    tag_run: TagRun, capfd, cell: str
) -> None:
    if cell == "url of another target":
        text = tag_run.policy.read_text(encoding="utf-8")
        tag_run.policy.write_text(
            text.replace(tag_run.policy_urls["linux-x86_64"], tag_run.policy_urls["linux-aarch64"]),
            encoding="utf-8",
        )
    elif cell == "platform of another target":
        (tag_run.ctl / "platform-linux-x86_64").write_text("linux-aarch64\n", encoding="utf-8")
    else:
        text = tag_run.policy.read_text(encoding="utf-8")
        tag_run.policy.write_text(
            text.replace('name = "python-linux-x86_64"', 'name = "other"'), encoding="utf-8"
        )
    assert tag_run.fetch("linux-x86_64") == 1
    assert _last(capfd) == "release_pipeline: interpreter_target_mismatch"
    assert not (tag_run.fetched("linux-x86_64") / "closure").exists()


def test_the_interpreter_reader_keeps_the_archive_it_verified(tmp_path, monkeypatch) -> None:
    ctl, pool = tmp_path / "ctl", tmp_path / "pool"
    blob = _interpreter(tmp_path / "archives", ctl, pool, "linux-x86_64")
    monkeypatch.setattr(fetch_ci_binary, "download", lambda url, **_: blob)
    entry = {"name": "p", "url": "u", "member": "python/", "sha256": "0" * 64}
    keep = tmp_path / "out" / "archive" / "a.tar.gz"
    with pytest.raises(ValueError):
        fetch_ci_binary.fetch_tree(entry, tmp_path / "out", keep=keep)
    assert not keep.exists()
    entry["sha256"] = hashlib.sha256(blob).hexdigest()
    tree = fetch_ci_binary.fetch_tree(entry, tmp_path / "out", keep=keep)
    assert tree == tmp_path / "out" / "python" and keep.read_bytes() == blob
