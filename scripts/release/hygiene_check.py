"""Public docs hygiene check: AI workflow paths, review history and owner text stay out of main.

The one rule file is `ci/hygiene.toml`; no caller keeps its own pattern list. `scan()` is the one
function that applies it. A finding holds a path, a class, a marker id and a line number, never
the line text, so CI logs carry no content. Standard library only, so the CI job needs no install.

Modes:
    tree       every file git reports; any hit fails
    gitignore  every `paths.deny` row must be in `.gitignore`
    archive    members of a wheel, sdist or bundle: the class A path check on every member, and the
               markers on the text of the files this repo ships
    file       named files
    digest     sha256 of the rule file without `scan.exempt`
"""

from __future__ import annotations

import argparse
import fnmatch
import hashlib
import json
import os
import re
import subprocess
import sys
import tarfile
import tomllib
import zipfile
from collections.abc import Callable, Iterable, Iterator, Sequence
from dataclasses import dataclass
from functools import partial
from pathlib import Path, PurePosixPath

ROOT = Path(__file__).resolve().parents[2]
RULES = "ci/hygiene.toml"
GITIGNORE = ".gitignore"
DENY_PATH = "deny-path"
GITIGNORE_ROW = "gitignore-row"
OLD_FORM_HINT = (
    "Write a dated decision as `(decided DATE)` in text and as `decided DATE <text>` "
    "in a registry row."
)
BUNDLE_MARK = "BUNDLE_INFO.json"
# A bundle also holds an interpreter and third-party packages. Markers are read only from the parts
# this repo writes: the root files, its console script and its own packages in site-packages.
_OWN_SCRIPT = "python/bin/decoy"
_THIRD_PARTY_ROOTS = ("python/", "THIRD_PARTY_LICENSES/")
_OWN_PACKAGE = re.compile(
    r"python/lib/python3\.\d+/site-packages/"
    r"(decoy(_engine|_engine_native)?|decoy_(cli|engine|engine_native)-[^/]+\.dist-info)/"
)
# The crate list a native wheel carries in its dist-info: third-party names and authors.
_OWN_WHEEL_SBOMS = re.compile(r".*\.dist-info/sboms/")
# Generated from the whole stage, so they repeat third-party file and package names.
_INVENTORIES = frozenset(
    {"manifest.json", "manifest.json.sig", "sbom.cdx.json", "LICENCE_REVIEW.json"}
)


class InputError(Exception):
    """A required input is missing, unreadable or outside the repository. The text names a path only."""


@dataclass(frozen=True)
class Marker:
    id: str
    cls: str
    pattern: re.Pattern[str]


@dataclass(frozen=True)
class Rules:
    deny: tuple[str, ...]
    markers: tuple[Marker, ...]
    data: tuple[str, ...]
    exempt: frozenset[str]


@dataclass(frozen=True)
class Finding:
    path: str
    cls: str
    marker: str
    line: int

    def render(self) -> str:
        return f"{self.path}:{self.line}: class {self.cls} {self.marker}"


def parse_rules(doc: dict) -> Rules:
    scan_table = doc["scan"]
    return Rules(
        tuple(doc["paths"]["deny"]),
        tuple(Marker(m["id"], m["class"], re.compile(m["pattern"])) for m in doc["marker"]),
        tuple(scan_table["data"]),
        frozenset(scan_table["exempt"]),
    )


def load_rules(path: Path) -> Rules:
    return parse_rules(tomllib.loads(path.read_text(encoding="utf-8")))


def digest(path: Path) -> str:
    """sha256 of the rule file without `scan.exempt`, the one row set that may differ per repo.

    The encoding is canonical JSON (sorted keys, fixed separators). Both repos use this exact
    function, so equal rule files give equal digests.
    """
    doc = tomllib.loads(path.read_text(encoding="utf-8"))
    doc["scan"].pop("exempt", None)
    canonical = json.dumps(doc, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _glob_hits(parts: Sequence[str], pattern: str) -> bool:
    """One gitignore-style row against the components of a repo-relative path."""
    only_dirs = pattern.endswith("/")
    pattern = pattern.rstrip("/")
    if pattern.startswith("**/"):
        pattern = pattern[3:]
    elif "/" in pattern:  # anchored at the root: match a leading run of components
        limit = len(parts) - 1 if only_dirs else len(parts)
        return any(
            fnmatch.fnmatchcase("/".join(parts[:k]), pattern)
            for k in range(len(pattern.split("/")), limit + 1)
        )
    names = parts[:-1] if only_dirs else parts
    return any(fnmatch.fnmatchcase(name, pattern) for name in names)


def denied_by(path: str, deny: Iterable[str], is_dir: bool = False) -> bool:
    """True when a deny row matches the path. A directory member also matches its own `dir/` row."""
    parts = (*PurePosixPath(path).parts, "") if is_dir else PurePosixPath(path).parts
    return any(_glob_hits(parts, row) for row in deny)


def _is_data(path: str, rules: Rules) -> bool:
    """`scan.data` matches the file name only, and never under docs/."""
    if path.startswith("docs/"):
        return False
    name = PurePosixPath(path).name
    return any(fnmatch.fnmatchcase(name, glob) for glob in rules.data)


def scan(
    names: Iterable[str], read_text: Callable[[str], str | None], rules: Rules
) -> list[Finding]:
    """Apply the rules. `read_text` returns None for a file that is binary or not UTF-8."""
    out: list[Finding] = []
    for name in names:
        if name in rules.exempt:
            continue
        if denied_by(name, rules.deny):
            out.append(Finding(name, "A", DENY_PATH, 0))
        if _is_data(name, rules):
            continue
        text = read_text(name)
        if text is None:
            continue
        # `.gitignore` must name the denied paths, so a line equal to a deny row is not a marker.
        skip = set(rules.deny) if name == GITIGNORE else set()
        for number, line in enumerate(text_lines(text), 1):
            if _row(line) in skip:
                continue
            out += [
                Finding(name, m.cls, m.id, number) for m in rules.markers if m.pattern.search(line)
            ]
    return out


def text_lines(text: str) -> list[str]:
    """The one line reader: a line ends at LF or CRLF, as in git. A lone CR is part of its line."""
    return text.replace("\r\n", "\n").split("\n")


def _row(line: str) -> str:
    """A `.gitignore` line as git reads it: trailing spaces go, leading spaces are part of the pattern."""
    return line.rstrip(" ")


def gitignore_findings(text: str, rules: Rules) -> list[Finding]:
    """One finding per deny row that `.gitignore` lacks; the line is the row's number."""
    have = {_row(line) for line in text_lines(text)}
    return [
        Finding(GITIGNORE, "A", GITIGNORE_ROW, number)
        for number, row in enumerate(rules.deny, 1)
        if row not in have
    ]


def listed_files(root: Path) -> list[str]:
    """Tracked files plus untracked files git does not ignore, so uncommitted work is seen.

    A symlink is listed by name, dangling or not: the path check needs the name and never the
    target. A tracked file deleted in the working tree, and a submodule folder, are left out.
    """
    done = subprocess.run(
        ["git", "ls-files", "-z", "--cached", "--others", "--exclude-standard"],
        cwd=root,
        check=True,
        capture_output=True,
    )
    names = {n for n in done.stdout.decode("utf-8").split("\0") if n}
    return sorted(n for n in names if (root / n).is_symlink() or (root / n).is_file())


def decode(data: bytes | None) -> str | None:
    """The text of `data`, or None for no data, a binary file or a file that is not UTF-8."""
    if data is None or b"\0" in data:
        return None
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError:
        return None


def disk_reader(root: Path) -> Callable[[str], str | None]:
    """Text of a file, or None for a symlink, a binary file or a file that is not UTF-8.

    A file that cannot be read at all is an input error, never an empty result.
    """

    def read(name: str) -> str | None:
        path = root / name
        if path.is_symlink():
            return None
        try:
            data = path.read_bytes()
        except OSError:
            raise InputError(f"{name}: cannot be read") from None
        return decode(data)

    return read


def repo_relative(root: Path, target: str) -> str:
    """A named input as a repo-relative posix path. A relative name is taken from the root, not the cwd."""
    path = Path(target)
    path = path if path.is_absolute() else root.absolute() / path
    try:
        rel = Path(os.path.normpath(path)).relative_to(os.path.normpath(root.absolute()))
    except ValueError:
        raise InputError(f"{target}: is outside the repository") from None
    return rel.as_posix()


def tree_findings(root: Path, rules: Rules) -> list[Finding]:
    return scan(listed_files(root), disk_reader(root), rules)


def gitignore_state(root: Path, rules: Rules) -> list[Finding]:
    """The deny rows `.gitignore` lacks. A missing `.gitignore` is an input error."""
    path = root / GITIGNORE
    if not path.is_file():
        raise InputError(f"{GITIGNORE}: is missing")
    text = disk_reader(root)(GITIGNORE)
    if text is None:
        raise InputError(f"{GITIGNORE}: is not UTF-8 text")
    return gitignore_findings(text, rules)


def _tar_bytes(tar: tarfile.TarFile, member: tarfile.TarInfo) -> bytes | None:
    """The bytes of a regular file or a hard link; None for any other member."""
    if not (member.isreg() or member.islnk()):
        return None
    try:
        handle = tar.extractfile(member)
    except KeyError:  # a hard link to a member the archive does not hold
        return None
    return None if handle is None else handle.read()


def walk_archive(path: Path) -> Iterator[tuple[str, bool, Callable[[], bytes | None]]]:
    """Repo-relative `(name, is_dir, read)` of every member, whatever its type.

    `read` gives the bytes of a file and works only while the walk is on that member. An sdist and
    a bundle keep their files under one root folder; a wheel does not.
    """
    if zipfile.is_zipfile(path):
        with zipfile.ZipFile(path) as z:
            for info in z.infolist():
                yield info.filename.rstrip("/"), info.is_dir(), partial(z.read, info)
        return
    with tarfile.open(path) as t:
        for member in t.getmembers():
            parts = PurePosixPath(member.name).parts
            if len(parts) > 1:
                yield "/".join(parts[1:]), member.isdir(), partial(_tar_bytes, t, member)


def archive_members(path: Path) -> list[tuple[str, bool]]:
    """Repo-relative `(name, is_dir)` of every member of an archive."""
    return [(name, is_dir) for name, is_dir, _ in walk_archive(path)]


def ships_ours(name: str, bundle: bool) -> bool:
    """True when this repo wrote the member: every one in a wheel or sdist, only some in a bundle."""
    if not bundle or name == _OWN_SCRIPT:
        return True
    if _OWN_PACKAGE.match(name):
        return not _OWN_WHEEL_SBOMS.match(name)
    return name not in _INVENTORIES and not name.startswith(_THIRD_PARTY_ROOTS)


def is_bundle(path: Path) -> bool:
    """A tar with a bundle's identity file at its root. A wheel is a zip and an sdist has PKG-INFO."""
    if zipfile.is_zipfile(path):
        return False
    names = {name for name, _ in archive_members(path)}
    return BUNDLE_MARK in names and "PKG-INFO" not in names


def _member_text(read: Callable[[], bytes | None], _name: str) -> str | None:
    return decode(read())


def archive_findings(paths: Iterable[Path], rules: Rules) -> list[Finding]:
    """The path check on every member, and the markers on the text of each file this repo ships."""
    out: list[Finding] = []
    for path in paths:
        bundle = is_bundle(path)
        for name, is_dir, read in walk_archive(path):
            if denied_by(name, rules.deny, is_dir):
                out.append(Finding(name, "A", DENY_PATH, 0))
            if not is_dir and ships_ours(name, bundle):
                found = scan([name], partial(_member_text, read), rules)
                out += [f for f in found if f.marker != DENY_PATH]
    return out


def _report(findings: Sequence[Finding]) -> int:
    for finding in findings:
        print(finding.render(), file=sys.stderr)
    if any(f.marker == "owner-tag" for f in findings):
        print(OLD_FORM_HINT, file=sys.stderr)
    return 1 if findings else 0


def main(argv: list[str] | None = None) -> int:
    """Exit 0 clean, 1 on findings, 2 when a required input cannot be read."""
    try:
        return _run(argv)
    except InputError as err:
        print(f"hygiene_check: {err}", file=sys.stderr)
    except (OSError, tarfile.TarError, zipfile.BadZipFile) as err:
        print(f"hygiene_check: {type(err).__name__}: input unreadable", file=sys.stderr)
    return 2


def _run(argv: list[str] | None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("mode", choices=["tree", "gitignore", "archive", "file", "digest"])
    parser.add_argument("targets", nargs="*")
    parser.add_argument("--root", type=Path, default=ROOT)
    args = parser.parse_args(argv)
    root: Path = args.root
    rules = load_rules(root / RULES)
    if args.mode == "digest":
        print(digest(root / RULES))
        return 0
    if args.mode == "archive":
        return _report(archive_findings([Path(t) for t in args.targets], rules))
    if args.mode == "file":
        names = [repo_relative(root, t) for t in args.targets]
        for name in names:
            if not ((root / name).is_symlink() or (root / name).is_file()):
                raise InputError(f"{name}: is not a file")
        return _report(scan(names, disk_reader(root), rules))
    if args.mode == "gitignore":
        return _report(gitignore_state(root, rules))
    return _report(tree_findings(root, rules))


if __name__ == "__main__":
    raise SystemExit(main())
