"""The one version chain of a release (build host only).

Seven places carry the version of one release: the tag (link 1), `pyproject.toml` (2),
`src/decoy/_version.py` (3), the `decoy-cli` wheels (4), the staged bundles (5), the installed
CLI of each bundle (6) and the candidate record (7). `bad_link` compares each link given to the
tag's version by exact string equality; `check_version` adds the tag check and the refusal. A
link that is not given is skipped. A link that is given and empty fails, so a caller that was
handed zero wheels, stages or installed versions cannot pass by accident.

A refusal is `StepFailed("version_chain_mismatch")` and one stderr line that names the link
number and nothing else: no path, version text or file content.
"""

from __future__ import annotations

import ast
import email.parser
import re
import sys
import tomllib
import zipfile
import zlib
from collections.abc import Sequence
from pathlib import Path

import _rel_inputs
from packaging.utils import InvalidWheelFilename, canonicalize_name, parse_wheel_filename
from packaging_tools import candidate as candidate_mod
from packaging_tools.verified_install import StepFailed

_CLI_DIST = candidate_mod.CLI_ROOT
_INSTALLED = re.compile(rb"decoy ([0-9][0-9A-Za-z.]*)\n")
_STAGE_FILES = ("BUNDLE_INFO.json", "manifest.json")


def version_from_tag(tag: str) -> str:
    """Link 1. `v` and then a release version (`candidate.is_release_version`)."""
    if not (tag.startswith("v") and candidate_mod.is_release_version(tag[1:])):
        raise StepFailed("version_chain_mismatch")
    return tag[1:]


def tagged_commit(tag: str) -> str:
    """The commit the local tag ``tag`` names."""
    version_from_tag(tag)  # the grammar, before the name reaches git
    return _rel_inputs.git_text(["rev-parse", "--verify", f"refs/tags/{tag}^{{commit}}"])


def require_on_main(commit: str) -> None:
    """``commit`` was once the head of main. First parents only: a commit that came in through a
    merge never was."""
    main = ["rev-list", "--first-parent", "refs/remotes/origin/main"]
    if commit not in _rel_inputs.git_text(main).splitlines():
        raise StepFailed("release_off_main")


def _tree_pyproject(tree: Path, expected: str) -> bool:
    try:
        with (tree / "pyproject.toml").open("rb") as fh:
            data = tomllib.load(fh)
        return data["project"]["version"] == expected
    except (OSError, ValueError, KeyError, TypeError):
        return False


def _tree_version_file(tree: Path, expected: str) -> bool:
    """`_version.py` passes only in one form: an optional docstring, then the one plain
    assignment `__version__ = "<expected>"`. Any other statement fails. Never imported."""
    try:
        source = (tree / "src" / "decoy" / "_version.py").read_bytes()
        body = ast.parse(source).body  # bytes: Python's own source decoding, BOM and coding line
    except (OSError, SyntaxError, ValueError):
        return False
    if (
        body
        and isinstance(body[0], ast.Expr)
        and isinstance(body[0].value, ast.Constant)
        and isinstance(body[0].value.value, str)
    ):
        body = body[1:]
    if len(body) != 1 or not isinstance(body[0], ast.Assign):
        return False
    node = body[0]
    return (
        len(node.targets) == 1
        and isinstance(node.targets[0], ast.Name)
        and node.targets[0].id == "__version__"
        and isinstance(node.value, ast.Constant)
        and type(node.value.value) is str
        and node.value.value == expected
    )


def _wheel_version(wheel: Path) -> str | None:
    """`Version:` of the wheel's one `*.dist-info/METADATA`, or None. The one dist-info
    directory and the METADATA `Name:` must both be `decoy-cli`, so a wheel of another
    distribution in a CLI filename is not counted."""
    try:
        with zipfile.ZipFile(wheel) as archive:
            names = archive.namelist()
            dirs = {n.split("/")[0] for n in names if ".dist-info/" in n}
            meta = [n for n in names if n.endswith(".dist-info/METADATA") and n.count("/") == 1]
            if len(dirs) != 1 or len(meta) != 1:
                return None
            stem = next(iter(dirs)).removesuffix(".dist-info")
            if canonicalize_name(stem.rsplit("-", 1)[0]) != _CLI_DIST:
                return None
            head = email.parser.BytesParser().parsebytes(archive.read(meta[0]), headersonly=True)
    except (OSError, zipfile.BadZipFile, zlib.error, KeyError, NotImplementedError):
        return None
    names_in = head.get_all("Name") or []
    if len(names_in) != 1 or canonicalize_name(str(names_in[0])) != _CLI_DIST:
        return None
    values = head.get_all("Version") or []
    return values[0] if len(values) == 1 and isinstance(values[0], str) else None


def _wheels_match(wheels: Sequence[Path], expected: str) -> bool:
    """Every `decoy-cli` wheel is named for `expected` and its METADATA says the same, and there
    is at least one. The installer asks pip for `decoy-cli==<version>`, so the name counts."""
    seen = 0
    for wheel in wheels:
        try:
            dist, named, _build, _tags = parse_wheel_filename(Path(wheel).name)
        except InvalidWheelFilename:
            return False
        if dist != _CLI_DIST:
            continue
        seen += 1
        raw = Path(wheel).name.split("-")[1]  # the filename's own spelling, not the parsed one
        if raw != expected or str(named) != expected or _wheel_version(Path(wheel)) != expected:
            return False
    return seen > 0


def _stages_match(stages: Sequence[Path], expected: str) -> bool:
    if not stages:
        return False
    for stage in stages:
        for name in _STAGE_FILES:
            try:
                doc = candidate_mod.strict_json((Path(stage) / name).read_bytes())
                if doc["version"] != expected:
                    return False
            except (OSError, ValueError, KeyError, TypeError):
                return False
    return True


def _candidate_matches(path: Path, expected: str) -> bool:
    try:
        return candidate_mod.read_candidate(Path(path))["cli_version"] == expected
    except (OSError, ValueError, KeyError):
        return False


def bad_link(
    expected: str,
    *,
    tree: Path | None = None,
    wheels: Sequence[Path] | None = None,
    stages: Sequence[Path] | None = None,
    installed: Sequence[str] | None = None,
    candidate: Path | None = None,
) -> int | None:
    """The lowest failing link among the inputs given, or None. Pure: no output."""
    if tree is not None and not _tree_pyproject(tree, expected):
        return 2
    if tree is not None and not _tree_version_file(tree, expected):
        return 3
    if wheels is not None and not _wheels_match(wheels, expected):
        return 4
    if stages is not None and not _stages_match(stages, expected):
        return 5
    if installed is not None and (not installed or any(v != expected for v in installed)):
        return 6
    if candidate is not None and not _candidate_matches(candidate, expected):
        return 7
    return None


def _refuse(link: int) -> StepFailed:
    sys.stderr.write(f"version chain: link {link}\n")
    return StepFailed("version_chain_mismatch")


def check_version(
    tag: str,
    *,
    tree: Path | None = None,
    wheels: Sequence[Path] | None = None,
    stages: Sequence[Path] | None = None,
    installed: Sequence[str] | None = None,
    candidate: Path | None = None,
) -> str:
    """The version `V` of the tag, after every link given equals it."""
    try:
        version = version_from_tag(tag)
    except StepFailed:
        raise _refuse(1) from None
    link = bad_link(
        version,
        tree=tree,
        wheels=wheels,
        stages=stages,
        installed=installed,
        candidate=candidate,
    )
    if link is not None:
        raise _refuse(link)
    return version


def installed_version(stage_python: Path | str) -> str:
    """Link 6: the version the bundled interpreter's `decoy` prints. The output must be exactly
    `decoy <version>` and one line feed, as bytes, so the version is read from the line and compared as is."""
    argv = [str(stage_python), "-I", "-B", "-m", "decoy", "--version"]
    try:
        done = _rel_inputs._run_tool(argv, bundled_python=stage_python, text=False)
    except OSError:
        raise StepFailed("release_tool_failed") from None
    if done.returncode != 0:
        raise StepFailed("release_tool_failed")
    match = _INSTALLED.fullmatch(done.stdout)
    if match is None:
        raise _refuse(6)
    return match.group(1).decode("ascii")
