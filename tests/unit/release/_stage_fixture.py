"""Shared fixtures for the release input tests: a fake interpreter tree, a fake pip install and the
loader for `scripts/release/_rel_inputs.py` (a script directory, so it has no package name)."""

from __future__ import annotations

import hashlib
import importlib.util
import io
import shutil
import subprocess
import sys
import tarfile
import tempfile
import types
import zipfile
from pathlib import Path
from typing import Any

import pytest
from packaging.requirements import Requirement

ROOT = Path(__file__).resolve().parents[3]
INSTALLED = Path("lib/python3.12/site-packages/decoy/__init__.py")
MODEL_NAME, MODEL_VERSION = "en_core_web_sm", "3.8.0"
MODEL_ASSET = f"{MODEL_NAME}-{MODEL_VERSION}-py3-none-any.whl"
MODEL_PIN = f"{MODEL_NAME}=={MODEL_VERSION}"


def wheel_bytes(name: str, version: str) -> bytes:
    """A minimal real wheel (a zip with one METADATA file), so the licence scan can open it.
    The entry date is fixed: `writestr` with a plain name stamps the wall clock (2 s steps), and the
    licence receipt hashes each wheel, so two builds across a tick would hash differently."""
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        entry = zipfile.ZipInfo(
            f"{name.replace('-', '_')}-{version}.dist-info/METADATA",
            date_time=(1980, 1, 1, 0, 0, 0),
        )
        archive.writestr(entry, f"Metadata-Version: 2.1\nName: {name}\nVersion: {version}\n")
    return buffer.getvalue()


def write_wheel(directory: Path, name: str, version: str) -> Path:
    """``wheel_bytes`` as ``<name>-<version>-py3-none-any.whl`` in ``directory``, unless it exists."""
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / f"{name.replace('-', '_')}-{version}-py3-none-any.whl"
    if not path.exists():
        path.write_bytes(wheel_bytes(name, version))
    return path


MODEL_BYTES = wheel_bytes(MODEL_NAME, MODEL_VERSION)


def ner_model(rel: types.ModuleType) -> object:
    """A `NerModel` whose hash is the one of ``MODEL_BYTES``, for stages built on fake wheels."""
    return rel.NerModel(
        MODEL_NAME,
        MODEL_VERSION,
        f"{MODEL_NAME}-{MODEL_VERSION}",
        MODEL_ASSET,
        hashlib.sha256(MODEL_BYTES).hexdigest(),
        ">=3.8.0,<3.9.0",
    )


def model_wheel(directory: Path) -> Path:
    """The fake model wheel the stage requires among its inputs."""
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / MODEL_ASSET
    path.write_bytes(MODEL_BYTES)
    return path


def load_rel_inputs() -> types.ModuleType:
    """Import `_rel_inputs` by path, the way `test_record_smoke.py` imports its script."""
    if "_rel_inputs" in sys.modules:
        return sys.modules["_rel_inputs"]
    spec = importlib.util.spec_from_file_location(
        "_rel_inputs", ROOT / "scripts" / "release" / "_rel_inputs.py"
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules["_rel_inputs"] = module
    spec.loader.exec_module(module)
    return module


def make_interpreter(
    root: Path, ctl: Path, version: str = "Python 3.12.16", platform: str = "linux-x86_64"
) -> Path:
    """A fake standalone interpreter: a shell stub for `bin/python3`, one data file and one
    internal symlink. The stub answers `--version` from `ctl/version`. For any other call it
    writes its arguments and `DECOY_SEED_SECRET` to `ctl` and exits with the code in `ctl/exit`."""
    ctl.mkdir(parents=True, exist_ok=True)
    (ctl / "version").write_text(version + "\n", encoding="utf-8")
    (ctl / "exit").write_text("0\n", encoding="utf-8")
    (ctl / "platform").write_text(platform + "\n", encoding="utf-8")
    (root / "bin").mkdir(parents=True)
    (root / "lib").mkdir()
    stub = root / "bin" / "python3"
    stub.write_text(
        "#!/bin/sh\n"
        f'CTL="{ctl}"\n'
        'if [ "$1" = "--version" ]; then cat "$CTL/version"; exit 0; fi\n'
        'if [ "$1" = "-I" ] && [ "$2" = "-B" ] && [ "$3" = "-c" ]; then cat "$CTL/platform"; exit 0; fi\n'
        'printf \'%s\\n\' "$@" > "$CTL/argv"\n'
        'printenv DECOY_SEED_SECRET > "$CTL/secret"\n'
        'exit "$(cat "$CTL/exit")"\n',
        encoding="utf-8",
    )
    stub.chmod(0o755)
    (root / "bin" / "python").symlink_to("python3")
    (root / "lib" / "data.txt").write_text("interpreter data\n", encoding="utf-8")
    return root


def make_interpreter_archive(
    tmp_path: Path, ctl: Path, version: str = "Python 3.12.16", platform: str = "linux-x86_64"
) -> Path:
    """The fake interpreter of `make_interpreter` as a `.tar.gz` with a `python/` tree, the shape of
    the pinned python-build-standalone archive. Its digest is not the pin: use `pin_archive`."""
    tree = make_interpreter(tmp_path / "archive-src" / "python", ctl, version, platform)
    archive = tmp_path / "cpython.tar.gz"
    with tarfile.open(archive, "w:gz") as tar:
        tar.add(tree, arcname="python")
    return archive


def pin_archive(monkeypatch: pytest.MonkeyPatch, archive: Path) -> str:
    """Make ``archive`` the one `assemble_stage` accepts as the pin. Only the archive check sees the
    patched pin; the licence gate still reads the real pin and the real reviewed rows."""
    from packaging_tools import build_bundle

    digest = hashlib.sha256(archive.read_bytes()).hexdigest()
    monkeypatch.setattr(build_bundle, "pinned_runtime_sha256", lambda target, **_: digest)
    return digest


def write_installed(python_bin: str | Path) -> None:
    """What a real `pip install` leaves in the interpreter tree, reduced to one file."""
    target = Path(python_bin).parent.parent / INSTALLED
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text("installed\n", encoding="utf-8")


def fake_install(cmd: list[str], env: dict[str, str] | None = None) -> None:
    """What `pip install` leaves after `build_bundle._run`: the fake installed file, the `dist-info`
    of the root and a wheel of it in the find-links pool, as the real install reads the pool."""
    write_installed(cmd[0])
    links = Path(cmd[cmd.index("--find-links") + 1])
    root = next(
        r
        for r in (Requirement(a) for a in cmd[cmd.index("--find-links") + 2 :])
        if r.name == "decoy-cli"
    )
    (spec,) = root.specifier
    write_dist_info(
        Path(cmd[0]).parent.parent / "lib/python3.12/site-packages", "decoy-cli", spec.version
    )
    write_wheel(links, "decoy-cli", spec.version)


def write_dist_info(site: Path, name: str, version: str) -> None:
    """The `dist-info` record `pip install` leaves in ``site`` for one distribution (METADATA and a licence file)."""
    record = site / f"{name.replace('-', '_')}-{version}.dist-info"
    record.mkdir(parents=True, exist_ok=True)
    (record / "METADATA").write_text(
        f"Metadata-Version: 2.1\nName: {name}\nVersion: {version}\n", encoding="utf-8"
    )
    (record / "LICENSE").write_text("licence text\n", encoding="utf-8")


def install_spy(
    calls: list[dict[str, Any]], extra_dists: tuple[tuple[str, str], ...] = ()
) -> types.SimpleNamespace:
    """A stand-in for the `subprocess` module of `build_bundle`: records each call and writes
    the fake installed file, the `dist-info` of the root (the version of its `decoy-cli[...]==` pin)
    and of each name and version in ``extra_dists``."""

    def run(cmd: list[str], **kwargs: object) -> subprocess.CompletedProcess[str]:
        links = Path(cmd[cmd.index("--find-links") + 1])
        calls.append(
            {"argv": list(cmd), "links": sorted(p.name for p in links.iterdir()), **kwargs}
        )
        write_installed(cmd[0])
        root = next(
            req
            for req in (Requirement(arg) for arg in cmd[cmd.index("--find-links") + 2 :])
            if req.name == "decoy-cli"
        )
        (spec,) = root.specifier
        site = Path(cmd[0]).parent.parent / "lib/python3.12/site-packages"
        write_dist_info(site, "decoy-cli", spec.version)
        write_wheel(links, "decoy-cli", spec.version)
        for name, version in extra_dists:
            write_dist_info(site, name, version)
            write_wheel(links, name, version)
        return subprocess.CompletedProcess(cmd, 0, "", "")

    return types.SimpleNamespace(run=run, PIPE=subprocess.PIPE)


WIDGET_WHEEL = "widget-1.0-cp312-cp312-manylinux_2_28_x86_64.whl"
FIXTURE_DECISION = (
    '[[decision]]\nid = "FX"\nby = "owner"\ndate = "2026-12-14"\napproves = [\n'
    '  { package = "widget", version = "1.0", component = "libwidget", spdx = "MPL-2.0" },\n]\n'
)
_NOTICE = 'text = "wheel:widget-1.0.dist-info/NOTICE", decision = "FX", covers = [] }'
LIBWIDGET = '{ name = "libwidget", spdx = "MPL-2.0", ' + _NOTICE
LIBOTHER = '{ name = "libother", spdx = "MPL-2.0", ' + _NOTICE


def widget_wheel(pool: Path) -> str:
    """The platform wheel ``widget`` in ``pool``. Returns its sha256."""
    path = pool / WIDGET_WHEEL
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr("widget-1.0.dist-info/METADATA", "Name: widget\nVersion: 1.0\n")
        archive.writestr("widget-1.0.dist-info/NOTICE", "widget notice\n")
        archive.writestr("widget-1.0.dist-info/RECORD", "widget-1.0.dist-info/METADATA,,\n")
    return hashlib.sha256(path.read_bytes()).hexdigest()


def widget_licences(
    directory: Path, sha: str, components: list[str] | None, decisions: str = FIXTURE_DECISION
) -> Path:
    """A fixture copy of the (patched) `licences.toml` with a package row for ``widget``, the given
    decision rows and, when ``components`` is given, a reviewed wheel row for `WIDGET_WHEEL`."""
    from packaging_tools import stage_licences

    extra = decisions + '\n[[package]]\nname = "widget"\nversion = "1.0"\nspdx = "MIT"\n'
    if components is not None:
        review = (
            'review = { by = "fixture", date = "2026-12-14", upstream = ["https://example.org/w"] }'
        )
        extra += (
            f'\n[[wheel]]\nfilename = "{WIDGET_WHEEL}"\nsha256 = "{sha}"\n{review}\n'
            "components = [\n" + ",\n".join(f"  {c}" for c in components) + ",\n]\n"
        )
    path = directory / "licences-widget.toml"
    path.write_bytes(stage_licences.LICENCES_TOML.read_bytes() + b"\n" + extra.encode())
    return path


def write_receipt(stage: Path, target: str, extra_wheels: tuple[Path, ...] = ()) -> None:
    """The licence receipt a stage carries, for a stage built by hand instead of by `assemble_stage`.
    A stage with no installed distribution gets one `decoy-cli` record, and the pool holds a wheel
    for each distribution the stage installs."""
    from packaging_tools import licence_receipt, stage_licences

    site = stage / "python/lib/python3.12/site-packages"
    if not list(site.glob("*.dist-info")):
        write_dist_info(site, "decoy-cli", "1.0.0")
    with tempfile.TemporaryDirectory() as pool:
        for wheel in extra_wheels:
            shutil.copyfile(wheel, Path(pool) / wheel.name)
        for record in sorted(site.glob("*.dist-info")):
            name, _, version = record.name.removesuffix(".dist-info").rpartition("-")
            if not any(w.name.startswith(f"{name}-") for w in extra_wheels):
                write_wheel(Path(pool), name, version)
        # A target outside the matrix has no pin; the stage is refused before its receipt is read.
        known = (
            target if target in ("linux-x86_64", "linux-aarch64", "macos-arm64") else "linux-x86_64"
        )
        # What `licence_gate` copies into a built stage, so the stage passes the read-only check.
        stage_licences.stage_missing_licences(stage)
        stage_licences.stage_component_texts(stage, stage_licences.check_runtime_record(known))
        licence_receipt.write_review_receipt(stage, target=known, wheels_dir=Path(pool))


def licences_with_fixture_dependencies(directory: Path) -> Path:
    """A copy of `licences.toml` that also lists the made-up dependency of each target (`dep-k-<target>`,
    plain and with an epoch) as a permissive package. The signing check reads the reviewed
    `[[package]]` rows of the checkout, and the stages the release tests build by hand hold these
    dependencies. The committed file is not touched."""
    from packaging_tools import stage_licences

    from decoy.distribution import targets as targets_mod

    rows = "".join(
        f'\n[[package]]\nname = "dep-k-{t}"\nversion = "{v}"\nspdx = "MIT"\n'
        for t in sorted(
            {"linux-x86_64", "linux-aarch64", "macos-arm64", *targets_mod.SUPPORTED_TARGETS}
        )
        for v in ("1.0", "1!2.0")
    )
    path = directory / "licences.toml"
    path.write_bytes(stage_licences.LICENCES_TOML.read_bytes() + rows.encode())
    return path
