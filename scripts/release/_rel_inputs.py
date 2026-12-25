"""Fetch and stage the pinned release inputs for one target (build host only).

Every subprocess this module starts goes through `_run_tool`, which accepts a fixed list of argv
shapes and resolved executable identities, and builds the child environment itself. A refusal is one
`ReleaseCode` member raised as `StepFailed("<code>")`. The functions have no caller yet: the release
pipeline entry point calls them.
"""

from __future__ import annotations

import hashlib
import os
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import tomllib
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from subprocess import DEVNULL
from typing import Any, Protocol

ROOT = Path(__file__).resolve().parents[2]
# The repo root for `packaging_tools`, and this directory for the sibling `_rel_*` modules.
for _entry in (str(ROOT), str(Path(__file__).resolve().parent)):
    if _entry not in sys.path:
        sys.path.insert(0, _entry)

from packaging.requirements import Requirement  # noqa: E402
from packaging.utils import (  # noqa: E402
    InvalidWheelFilename,
    canonicalize_name,
    parse_wheel_filename,
)
from packaging.version import Version  # noqa: E402
from packaging_tools import build_bundle, candidate  # noqa: E402
from packaging_tools._verified_install import StepFailed  # noqa: E402

from decoy.distribution import release_identity, signing  # noqa: E402
from decoy.distribution.targets import SUPPORTED_TARGETS  # noqa: E402

RELEASE_INPUTS = ROOT / "packaging_tools" / "release_inputs.toml"
NATIVE_DIST = "decoy-engine-native"


@dataclass(frozen=True)
class NerModel:
    """The NER model wheel the bundle carries: a pinned release asset checked by hash."""

    name: str
    version: str
    tag: str
    asset: str
    sha256: str
    spacy_range: str

    @property
    def pin(self) -> str:
        return f"{self.name}=={self.version}"


@dataclass(frozen=True)
class ReleaseInputs:
    native_tag: str
    native_version: str
    python: str
    ner_model: NerModel


@dataclass(frozen=True)
class _Target:
    triple: str  # the uv platform triple in the target lock's header
    platforms: tuple[str, ...]  # pip `--platform` values and the accepted native wheel platforms
    interpreter: str  # fullmatch pattern for the bundled interpreter's sysconfig.get_platform()


def _manylinux(arch: str) -> tuple[str, ...]:
    return (*(f"manylinux_2_{n}_{arch}" for n in range(17, 29)), f"manylinux2014_{arch}")


# The one table of platform facts: the pip download, the lock header check and the native match read it.
TARGET_TAGS: dict[str, _Target] = {
    "linux-x86_64": _Target("x86_64-unknown-linux-gnu", _manylinux("x86_64"), "linux-x86_64"),
    "linux-aarch64": _Target("aarch64-unknown-linux-gnu", _manylinux("aarch64"), "linux-aarch64"),
    "macos-arm64": _Target(
        "aarch64-apple-darwin",
        tuple(f"macosx_{n}_0_arm64" for n in range(11, 15)),
        r"macosx-\d+\.\d+-arm64",
    ),
}
_ALL_TAGS = frozenset(tag for t in TARGET_TAGS.values() for tag in t.platforms)
_SHA40 = re.compile(r"[0-9a-f]{40}")
_PLATFORM_PROBE = "import sysconfig; print(sysconfig.get_platform())"
_ENGINE_DEP = re.compile(r"decoy-engine==([0-9]+\.[0-9]+\.[0-9]+)")
_ENGINE_LINE = re.compile(r"decoy-engine @ git\+https://github\.com/([^@\s]+)@(\S+)")
_LOCK_HEADER = re.compile(r"--python-platform (\S+) --python-version (\d+\.\d+)")
_PIP_HEAD = [
    "-I",
    "-m",
    "pip",
    "download",
    "--isolated",
    "--require-hashes",
    "--only-binary=:all:",
    "--no-deps",
    "-r",
]


class AssetSource(Protocol):
    def fetch(self, repo: str, tag: str, name: str, dest: Path) -> None:
        """Write one release asset to ``dest``. Raise FileNotFoundError when it does not exist."""


def read_inputs(path: Path = RELEASE_INPUTS) -> ReleaseInputs:
    data = tomllib.loads(path.read_text(encoding="utf-8"))
    model = data["ner_model"]
    return ReleaseInputs(
        data["native_tag"],
        data["native_version"],
        data["python"],
        NerModel(
            model["name"],
            model["version"],
            model["tag"],
            model["asset"],
            model["sha256"],
            model["spacy_range"],
        ),
    )


def _fresh_dir(dest: Path, *, private: bool = False) -> Path:
    """The one place a release output directory is made. A directory that already holds files
    could carry yesterday's wheels, launcher or checkout into the release, so it is refused.
    ``private`` makes the directory in one step with mode 0700 and refuses any that exists, so
    files extracted into it are never readable by others, not even briefly."""
    dest = dest.resolve()
    if dest.exists() and (private or not dest.is_dir() or any(dest.iterdir())):
        raise StepFailed("dest_not_fresh")
    if not private:
        dest.mkdir(parents=True, exist_ok=True)
        return dest
    dest.parent.mkdir(parents=True, exist_ok=True)
    try:
        os.mkdir(dest, 0o700)
    except FileExistsError:
        raise StepFailed("dest_not_fresh") from None
    return dest


def _minor(python: str) -> str:
    return ".".join(python.split(".")[:2])


# ---------------------------------------------------------------- the one subprocess boundary


def _same_file(a: str, b: str | Path | None) -> bool:
    if b is None:
        return False
    try:
        return Path(a).resolve(strict=True) == Path(b).resolve(strict=True)
    except OSError:
        return False


def _path(value: str) -> bool:
    return bool(value) and not value.startswith("-")


def _pip_download(a: Sequence[str]) -> bool:
    if list(a[: len(_PIP_HEAD)]) != _PIP_HEAD:
        return False
    rest = list(a[len(_PIP_HEAD) :])
    if len(rest) < 11 or not _path(rest[0]) or rest[-2] != "--dest" or not _path(rest[-1]):
        return False
    if not (re.fullmatch(r"\d+\.\d+", rest[2]) and re.fullmatch(r"cp\d+", rest[6])):
        return False
    if [rest[1], rest[3], rest[4], rest[5]] != [
        "--python-version",
        "--implementation",
        "cp",
        "--abi",
    ]:
        return False
    platforms = rest[7:-2]
    pairs = list(zip(platforms[::2], platforms[1::2]))
    return len(platforms) == 2 * len(pairs) > 0 and all(
        f == "--platform" and t in _ALL_TAGS for f, t in pairs
    )


# Read-only shapes of the checkout's own state. They run with the checkout as the working directory.
_GIT_READS = (["rev-parse", "--verify", "HEAD"], ["status", "--porcelain", "--untracked-files=no"])
_GIT_PATH_STATUS = ["status", "--porcelain", "--untracked-files=all", "--ignored", "--"]
_GIT_FIRST_PARENTS = ["rev-list", "--first-parent", "refs/remotes/origin/main"]
_PIN_AT = ":src/decoy/distribution/release_key.pub.pem"


def _release_tag(tag: str) -> bool:
    import _rel_chain  # it imports this module, so the import waits for the first call

    try:
        _rel_chain.version_from_tag(tag)
    except StepFailed:
        return False
    return True


def _tag_read(rest: list[str]) -> bool:
    """The peeled commit of a release tag, or the pinned key file as that tag holds it."""
    if len(rest) == 3 and rest[:2] == ["rev-parse", "--verify"]:
        ref, end = rest[2], "^{commit}"
    elif len(rest) == 2 and rest[0] == "show":
        ref, end = rest[1], _PIN_AT
    else:
        return False
    if not (ref.startswith("refs/tags/") and ref.endswith(end)):
        return False
    return _release_tag(ref[len("refs/tags/") : -len(end)])


def _git_read(tail: Sequence[str]) -> bool:
    """A read-only look at the checkout: its state, the status of one named path with untracked
    and ignored files included, the first-parent line of main, or a release tag."""
    rest = list(tail)
    if rest in _GIT_READS or rest == _GIT_FIRST_PARENTS or _tag_read(rest):
        return True
    return len(rest) == 6 and rest[:5] == _GIT_PATH_STATUS and _path(rest[5])


def sbom_script() -> Path:
    """The SBOM script of the checkout, computed at call time so one `ROOT` decides every input."""
    return ROOT / "scripts" / "release" / "sbom.sh"


def _sbom_shape(tail: Sequence[str]) -> bool:
    """`sbom.sh <pins> <out>` or `sbom.sh --validate <file>`, with this checkout's script."""
    script, rest = str(sbom_script()), list(tail)
    if len(rest) != 3 or rest[0] != script:
        return False
    return _path(rest[2]) and (rest[1] == "--validate" or _path(rest[1]))


def _bash_and_uv() -> str:
    bash = shutil.which("bash")
    if bash is None or shutil.which("uv") is None:
        raise StepFailed("release_tool_failed")
    return bash


def validate_sbom_file(path: Path) -> None:
    """The schema check of `sbom.sh --validate`: the pinned CycloneDX schema, in the hashed tool
    environment, run in a fresh working directory. The one place a release SBOM is schema-checked,
    for the generator's output. A fault is
    `candidate_sbom_invalid`."""
    bash = _bash_and_uv()
    with tempfile.TemporaryDirectory(prefix="decoy-sbom-") as cwd:
        checked = _run_tool([bash, str(sbom_script()), "--validate", str(path)], cwd=Path(cwd))
    if checked.returncode != 0:
        raise StepFailed("candidate_sbom_invalid")


def make_sbom(pins: Path, version: str, work: Path) -> bytes:
    """`sbom.sh` over ``pins``, then its own validation. One read of the bytes. The tool output goes
    to ``work``, which the caller owns; the tool runs in a fresh working directory of its own."""
    bash = _bash_and_uv()
    made = work / build_bundle.SBOM_NAME
    with tempfile.TemporaryDirectory(prefix="decoy-sbom-") as cwd:
        if (
            _run_tool([bash, str(sbom_script()), str(pins), str(made)], cwd=Path(cwd)).returncode
            != 0
        ):
            raise StepFailed("release_tool_failed")
    validate_sbom_file(made)
    try:
        data = made.read_bytes()
        candidate.check_sbom_bytes(data, version)
    except (OSError, ValueError):
        raise StepFailed("candidate_sbom_invalid") from None
    return data


def _git(a: Sequence[str], cwd: Path | None = None) -> bool:
    if _git_read(a):
        return cwd is not None and _same_file(str(cwd), ROOT)
    if len(a) < 3 or a[0] != "-C" or not _path(a[1]):
        return False
    url = f"https://github.com/{release_identity.ENGINE_REPO}"
    tail = list(a[2:])
    if tail == ["init", "-q"]:
        return True
    if len(tail) == 4 and tail[:3] == ["checkout", "-q", "--detach"]:
        return bool(_SHA40.fullmatch(tail[3]))
    fetch = ["fetch", "-q", "--depth", "1", url]
    return len(tail) == 6 and tail[:5] == fetch and bool(_SHA40.fullmatch(tail[5]))


def _env_for(
    argv: Sequence[str], bundled_python: str | Path | None, cwd: Path | None = None
) -> dict[str, str] | None:
    """The environment for an accepted argv, or None when no shape matches."""
    if not argv or not os.path.isabs(argv[0]):
        return None
    head, tail = argv[0], argv[1:]
    bin_dir = Path(head).parent
    if _same_file(head, bundled_python):
        if _pip_download(tail):
            return build_bundle.child_env(bin_dir) | build_bundle.PIP_ENV
        ok = list(tail) in (
            ["--version"],
            ["-I", "-B", "-m", "decoy.distribution.selfcheck", "--json"],
            ["-I", "-B", "-m", "decoy", "--version"],
            ["-I", "-B", "-c", _PLATFORM_PROBE],
        )
        return build_bundle.child_env(bin_dir) if ok else None
    if _same_file(head, sys.executable):
        ok = len(tail) == 7 and tail[:5] == ["-m", "build", "--wheel", "--no-isolation", "--outdir"]
        return build_bundle.child_env(bin_dir) if ok and _path(tail[5]) and _path(tail[6]) else None
    if _same_file(head, shutil.which("git")):
        if not _git(tail, cwd):
            return None
        # A read must not take the index lock: it could block a concurrent writer of the checkout.
        extra = {"GIT_OPTIONAL_LOCKS": "0"} if _git_read(tail) else {}
        return build_bundle.child_env(bin_dir) | extra
    if _same_file(head, shutil.which("bash")) and _sbom_shape(tail):
        uv = shutil.which("uv")
        # sbom.sh needs uv on PATH and a home for uv's cache, and nothing else of the caller's.
        if cwd is None or uv is None:
            return None
        return build_bundle.child_env(Path(uv).parent) | {"HOME": str(cwd)}
    return None


def _run_tool(
    argv: Sequence[str],
    *,
    bundled_python: str | Path | None = None,
    cwd: Path | None = None,
    text: bool = True,
) -> subprocess.CompletedProcess[Any]:
    """Run one release tool. The result is returned unchecked. ``text=False`` returns the raw
    stdout bytes, for a caller that compares them exactly. No child text is passed on: a tool can
    quote a path or a credential URL, so a failure prints its base name and exit code only."""
    env = _env_for(argv, bundled_python, cwd)
    if env is None:
        raise StepFailed("release_tool_refused")
    # stderr is dropped at the boundary: it is never decoded, so no byte in it can fail the step.
    done = subprocess.run(
        list(argv), env=env, cwd=cwd, stdout=subprocess.PIPE, stderr=DEVNULL, text=text
    )
    if done.returncode != 0:
        build_bundle.report_exit(argv[0], done.returncode)
    return done


def git_text(tail: Sequence[str]) -> str:
    """The output of one accepted read of the checkout, without its trailing newline."""
    return _git_bytes(tail).decode("utf-8").strip()


def tag_pin(version: str) -> str:
    """The release key file as the tag ``v<version>`` holds it, byte for byte as text. The prior
    rule compares those exact bytes, so nothing is stripped or translated."""
    try:
        return _git_bytes(["show", f"refs/tags/v{version}{_PIN_AT}"]).decode("ascii")
    except UnicodeDecodeError:
        pass  # refused below
    raise StepFailed("release_tool_failed")


def _git_bytes(tail: Sequence[str]) -> bytes:
    git = shutil.which("git")
    if git is None:
        raise StepFailed("release_tool_failed")
    # The checkout is the working directory: `_run_tool` accepts the read shapes only there.
    done = _run_tool([git, *tail], cwd=ROOT, text=False)
    if done.returncode != 0:
        raise StepFailed("release_tool_failed")
    return bytes(done.stdout)


# ---------------------------------------------------------------- native companion custody


def _native_match(name: str, target: str, inputs: ReleaseInputs) -> bool:
    try:
        dist, version, build, tags = parse_wheel_filename(name)
    except InvalidWheelFilename:
        return False
    if dist != NATIVE_DIST or version != Version(inputs.native_version) or build or len(tags) != 1:
        return False
    (tag,) = tags
    abi = "cp" + _minor(inputs.python).replace(".", "")
    return (
        tag.interpreter == abi and tag.abi == abi and tag.platform in TARGET_TAGS[target].platforms
    )


def fetch_native_wheel(
    source: AssetSource, *, target: str, inputs: ReleaseInputs, dest: Path, public_pem: str
) -> Path:
    """The one native wheel for ``target``, from the signed sums of the engine release."""
    dest = _fresh_dir(dest)
    repo, tag = release_identity.ENGINE_REPO, inputs.native_tag
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)
        try:
            source.fetch(repo, tag, "SHA256SUMS", work / "SHA256SUMS")
            source.fetch(repo, tag, "SHA256SUMS.sig", work / "SHA256SUMS.sig")
            sums = (work / "SHA256SUMS").read_bytes()
            sig = (work / "SHA256SUMS.sig").read_text(encoding="utf-8").strip()
        except (FileNotFoundError, UnicodeDecodeError):
            raise StepFailed("native_sums_mismatch") from None
        if not signing.verify_detached(sums, sig, expected_public_pem=public_pem):
            raise StepFailed("native_sums_mismatch")
        try:
            listing = candidate.parse_sums(sums.decode("utf-8"))
        except ValueError:
            raise StepFailed("sha256sums_malformed") from None
        names = [n for n in sorted(listing) if _native_match(n, target, inputs)]
        if len(names) != 1:
            raise StepFailed("native_wheel_unmatched")
        name = names[0]
        try:
            source.fetch(repo, tag, name, work / name)
        except FileNotFoundError:
            raise StepFailed("native_sums_mismatch") from None
        # Hash and write the same bytes, so the file cannot change between the check and the copy.
        data = (work / name).read_bytes()
        if hashlib.sha256(data).hexdigest() != listing[name]:
            raise StepFailed("native_sums_mismatch")
        out = dest / name
        out.write_bytes(data)
        return out


def _is_ner_model_wheel(path: Path, model: NerModel) -> bool:
    try:
        name, version, _, _ = parse_wheel_filename(path.name)
    except InvalidWheelFilename:
        return False
    return name == canonicalize_name(model.name) and version == Version(model.version)


def fetch_ner_model(source: AssetSource, *, inputs: ReleaseInputs, dest: Path) -> Path:
    """The NER model wheel from its pinned release asset, checked against the pinned hash."""
    model = inputs.ner_model
    if not _is_ner_model_wheel(Path(model.asset), model):
        raise StepFailed("ner_model_mismatch")
    dest = _fresh_dir(dest)
    with tempfile.TemporaryDirectory() as tmp:
        fetched = Path(tmp) / model.asset
        try:
            source.fetch(release_identity.NER_MODEL_REPO, model.tag, model.asset, fetched)
        except FileNotFoundError:
            raise StepFailed("ner_model_missing") from None
        # Hash and write the same bytes, so the file cannot change between the check and the copy.
        data = fetched.read_bytes()
        if hashlib.sha256(data).hexdigest() != model.sha256:
            raise StepFailed("ner_model_mismatch")
        out = dest / model.asset
        out.write_bytes(data)
        return out


# ---------------------------------------------------------------- third-party wheels


def _parse_lock(text: str) -> dict[str, tuple[Version, set[str]]]:
    """Canonical name to (version, sha256 values) for each pinned requirement of a lock."""
    wanted: dict[str, tuple[Version, set[str]]] = {}
    for raw in text.replace("\\\n", " ").splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        hashes = set(re.findall(r"--hash=sha256:([0-9a-f]{64})", line))
        req = Requirement(re.sub(r"--hash=\S+", "", line).strip())
        specs = list(req.specifier)
        if len(specs) != 1 or specs[0].operator != "==" or not hashes:
            raise StepFailed("wheel_closure_mismatch")
        wanted[canonicalize_name(req.name)] = (Version(specs[0].version), hashes)
    return wanted


def download_closure(
    *, target: str, lock: Path, dest: Path, inputs: ReleaseInputs, python_src: Path
) -> list[Path]:
    """Download the target lock's wheels with the pinned interpreter's pip, then check the set."""
    dest = _fresh_dir(dest)
    text = lock.read_text(encoding="utf-8")
    header = _LOCK_HEADER.search(text.splitlines()[1] if len(text.splitlines()) > 1 else "")
    minor = _minor(inputs.python)
    if header is None or header.groups() != (TARGET_TAGS[target].triple, minor):
        raise StepFailed("lock_platform_mismatch")
    lock, python_src = lock.resolve(), python_src.resolve()
    bundled = python_src / "bin" / "python3"
    argv = [
        str(bundled),
        *_PIP_HEAD,
        str(lock),
        "--python-version",
        minor,
        "--implementation",
        "cp",
    ]
    argv += ["--abi", "cp" + minor.replace(".", "")]
    for tag in TARGET_TAGS[target].platforms:
        argv += ["--platform", tag]
    if _run_tool([*argv, "--dest", str(dest)], bundled_python=bundled).returncode != 0:
        raise StepFailed("release_tool_failed")
    wanted, seen, got = _parse_lock(text), set(), sorted(dest.iterdir())
    for path in got:
        try:
            name, version, _, _ = parse_wheel_filename(path.name)
        except InvalidWheelFilename:
            raise StepFailed("wheel_closure_mismatch") from None
        digest = hashlib.sha256(path.read_bytes()).hexdigest() if path.is_file() else ""
        entry = wanted.get(name)
        if entry is None or name in seen or entry[0] != version or digest not in entry[1]:
            raise StepFailed("wheel_closure_mismatch")
        seen.add(name)
    if seen != set(wanted):
        raise StepFailed("wheel_closure_mismatch")
    return got


# ---------------------------------------------------------------- engine source and CLI/engine wheels


def engine_pin(dev_lock: Path) -> str:
    """The one engine commit ``requirements-dev.lock`` pins, from ``ENGINE_REPO`` only."""
    found = [
        m
        for m in map(_ENGINE_LINE.fullmatch, dev_lock.read_text(encoding="utf-8").splitlines())
        if m
    ]
    if len(found) != 1:
        raise StepFailed("release_identity_mismatch")
    repo, sha = found[0].groups()
    if repo != release_identity.ENGINE_REPO or not _SHA40.fullmatch(sha):
        raise StepFailed("release_identity_mismatch")
    return sha


def engine_tag(pyproject: Path) -> str:
    """`v<X.Y.Z>` of the one exact ``decoy-engine==X.Y.Z`` dependency of ``pyproject.toml``."""
    try:
        deps = tomllib.loads(pyproject.read_text(encoding="utf-8"))["project"]["dependencies"]
        engines = [d for d in deps if canonicalize_name(Requirement(d).name) == "decoy-engine"]
    except (OSError, ValueError, KeyError, TypeError):
        raise StepFailed("release_identity_mismatch") from None
    match = _ENGINE_DEP.fullmatch(engines[0]) if len(engines) == 1 else None
    if match is None:
        raise StepFailed("release_identity_mismatch")
    return f"v{match.group(1)}"


def fetch_engine_source(*, dev_lock: Path, dest: Path) -> Path:
    """Check out the engine commit that ``requirements-dev.lock`` pins, from ``ENGINE_REPO`` only."""
    dest = _fresh_dir(dest)
    sha = engine_pin(dev_lock)
    git = shutil.which("git")
    if git is None:
        raise StepFailed("release_tool_failed")
    url = f"https://github.com/{release_identity.ENGINE_REPO}"
    for tail in (
        ["init", "-q"],
        ["fetch", "-q", "--depth", "1", url, sha],
        ["checkout", "-q", "--detach", sha],
    ):
        if _run_tool([git, "-C", str(dest), *tail]).returncode != 0:
            raise StepFailed("release_tool_failed")
    return dest


def build_wheels(*, sources: Sequence[Path], dest: Path) -> list[Path]:
    dest = _fresh_dir(dest)
    for src in sources:
        argv = [
            sys.executable,
            "-m",
            "build",
            "--wheel",
            "--no-isolation",
            "--outdir",
            str(dest),
            str(src),
        ]
        if _run_tool(argv).returncode != 0:
            raise StepFailed("release_tool_failed")
    return sorted(dest.glob("*.whl"))


# ---------------------------------------------------------------- the stage


def _check_interpreter(python: Path, target: str, inputs: ReleaseInputs) -> None:
    """The interpreter extracted into the stage is the pinned version and belongs to ``target``: a
    wrong-platform stage would install and then fail. `assemble_stage` runs this before the install."""
    ran = _run_tool([str(python), "--version"], bundled_python=python)
    if ran.returncode != 0:
        raise StepFailed("release_tool_failed")
    if ran.stdout.strip() != f"Python {inputs.python}":
        raise StepFailed("interpreter_version_mismatch")
    # -B: the stage must not gain a bytecode cache.
    probe = _run_tool([str(python), "-I", "-B", "-c", _PLATFORM_PROBE], bundled_python=python)
    if probe.returncode != 0:
        raise StepFailed("release_tool_failed")
    expected = TARGET_TAGS[target].interpreter if target in SUPPORTED_TARGETS else None
    if expected is None or not re.fullmatch(expected, probe.stdout.strip()):
        raise StepFailed("interpreter_target_mismatch")


def stage(
    *,
    version: str,
    target: str,
    python_archive: Path,
    wheels: Sequence[Path],
    out_dir: Path,
    inputs: ReleaseInputs,
) -> Path:
    """Assemble the stage from the pinned interpreter archive (`assemble_stage` hashes it against
    the pin and extracts it itself), then prove the interpreter and the companion in the stage."""
    # _run_tool takes absolute executables only, so every path is made absolute once, here.
    python_archive, out_dir = python_archive.resolve(), out_dir.resolve()
    # The model is a required input: exactly one wheel of it, with the pinned bytes.
    model_wheels = [w for w in wheels if _is_ner_model_wheel(w, inputs.ner_model)]
    if not model_wheels:
        raise StepFailed("ner_model_missing")
    if len(model_wheels) != 1 or (
        hashlib.sha256(model_wheels[0].read_bytes()).hexdigest() != inputs.ner_model.sha256
    ):
        raise StepFailed("ner_model_mismatch")
    # Only the wheels a producer returned are installable: the install sees a copy of exactly these.
    with tempfile.TemporaryDirectory() as pool:
        for wheel in wheels:
            shutil.copyfile(wheel, Path(pool) / wheel.name)
        staged = build_bundle.assemble_stage(
            version=version,
            target=target,
            python_archive=python_archive,
            check_interpreter=lambda python: _check_interpreter(python, target, inputs),
            wheels_dir=Path(pool),
            out_dir=out_dir,
            native_version=inputs.native_version,
            ner_model=inputs.ner_model.pin,
        )
    inside = staged / "python" / "bin" / "python3"
    # -B: the manifest is already written, so the check must not add a __pycache__ to the stage.
    check = _run_tool(
        [str(inside), "-I", "-B", "-m", "decoy.distribution.selfcheck", "--json"],
        bundled_python=inside,
    )
    if check.returncode != 0:
        raise StepFailed("native_abi_mismatch")
    # The SBOM describes this stage: its pin list and the tool output live outside the stage.
    with tempfile.TemporaryDirectory(prefix="decoy-stage-sbom-") as tmp:
        work = Path(tmp)
        pins = work / "pins.txt"
        pins.write_text(build_bundle.stage_pins(staged, root=ROOT), encoding="utf-8")
        build_bundle.add_sbom(staged, make_sbom(pins, version, work))
    return staged


def pack_stage(stage: Path, tar_path: Path) -> Path:
    """A plain tar of the stage, symlinks kept, for the job that signs it."""
    with tarfile.open(tar_path, "w") as tar:
        for path in sorted(stage.rglob("*")):
            tar.add(path, arcname=path.relative_to(stage).as_posix(), recursive=False)
    return tar_path


def open_stage(tar_path: Path, dest: Path) -> Path:
    """Unpack a packed stage into ``dest`` and prove it is the stage that was manifested."""
    dest = _fresh_dir(dest)
    with tarfile.open(tar_path) as tar:
        members = tar.getmembers()
        # The "data" filter strips a leading "/", so an absolute name is refused here, before any write.
        for member in members:
            name = PurePosixPath(member.name)
            if name.is_absolute() or ".." in name.parts:
                raise StepFailed("stage_member_unsafe")
        try:
            tar.extractall(dest, members=members, filter="data")
        except tarfile.FilterError:
            raise StepFailed("stage_member_unsafe") from None
    if not build_bundle.stage_tree_clean(dest):
        raise StepFailed("stage_manifest_mismatch")
    # The recompute above trusts the manifest's own version and target, so compare them with the stage.
    build_bundle.check_stage_identity(dest)
    return dest
