"""Public docs hygiene check: AI workflow paths, review history and owner text stay out of main.

The one rule file is `ci/hygiene.toml`; no caller keeps its own pattern list. `scan()` is the one
function that applies it. A finding holds a path, a class, a marker id and a line number, never
the line text, so CI logs carry no content. Standard library only, so the CI job needs no install.

Modes:
    tree       every file git reports, compared with the baseline
    gitignore  every `paths.deny` row must be in `.gitignore`, compared with the baseline
    init       write the baseline from the tree; refused when the baseline exists
    shrink     lower baseline counts to the current ones; refused when any count would rise
    archive    members of a wheel, sdist or bundle: the class A path check only
    file       named files, no baseline
    digest     sha256 of the rule file without `scan.exempt`
"""

from __future__ import annotations

import argparse
import fnmatch
import hashlib
import importlib.util
import json
import os
import re
import subprocess
import sys
import tarfile
import tomllib
import zipfile
from collections import defaultdict
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

ROOT = Path(__file__).resolve().parents[2]
RATCHET = "tests/sentry/_ratchet.py"
RULES = "ci/hygiene.toml"
BASELINE = "tests/sentry/baselines/hygiene.json"
GITIGNORE = ".gitignore"
DENY_PATH = "deny-path"
GITIGNORE_ROW = "gitignore-row"
SENTRY_ID = "hygiene"
CREATED_IN = "RELEASE-HYGIENE-S1"
OLD_FORM_HINT = (
    "A new `owner DATE` decision row counts here. Merge main, which accepts `decided DATE`, "
    "and write the row in that form."
)
# The reason text of a baseline entry, by class (or by marker id for the `.gitignore` rows).
REASONS = {
    "A": "class A path, removed whole by the path slice",
    GITIGNORE_ROW: "deny rows are added to .gitignore by the path slice",
    "B": "existing review history lines, swept by the content slices",
    "C": "existing owner text lines, swept by the content slices",
}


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

    @property
    def key(self) -> str:
        return f"{self.path}::{self.marker}"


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


def counts(findings: Iterable[Finding]) -> dict[str, int]:
    """Lines per `path::marker`: a line with two hits of one marker counts once."""
    lines: dict[str, set[int]] = defaultdict(set)
    for f in findings:
        lines[f.key].add(f.line)
    return {key: len(value) for key, value in lines.items()}


def entry_count(key: str, entry: dict) -> int:
    """The count of one baseline entry. Only a real integer is a count: no bool, string or float."""
    count = entry.get("count")
    if type(count) is not int or count < 0:
        raise InputError(f"{key.rpartition('::')[0]}: the baseline count is not a whole number")
    return count


@dataclass(frozen=True)
class Diff:
    """Per-key integer comparison with the baseline: `(have, allowed)` for each key that moved."""

    grown: dict[str, tuple[int, int]]
    fell: dict[str, tuple[int, int]]


def diff(now: dict[str, int], entries: dict[str, dict], selected: Callable[[str], bool]) -> Diff:
    """Growth and falls decided from the counts alone, before any message exists."""
    old = {key: entry_count(key, e) for key, e in entries.items()}
    grown: dict[str, tuple[int, int]] = {}
    fell: dict[str, tuple[int, int]] = {}
    for key in sorted({*now, *(k for k in old if selected(k))}):
        have, allowed = now.get(key, 0), old.get(key, 0)
        if have > allowed:
            grown[key] = (have, allowed)
        elif have < allowed:
            fell[key] = (have, allowed)
    return Diff(grown, fell)


def grown_problems(d: Diff, findings: Sequence[Finding]) -> list[str]:
    problems: list[str] = []
    for key, (have, allowed) in d.grown.items():
        path, _, marker = key.rpartition("::")
        problems.append(f"{path}: {marker} on {have} lines, the baseline allows {allowed}")
        problems += [f.render() for f in findings if f.key == key]
    if any(key.endswith("::owner-tag") for key in d.grown):
        problems.append(OLD_FORM_HINT)
    return problems


def compare(
    findings: Sequence[Finding], entries: dict[str, dict], selected: Callable[[str], bool]
) -> list[str]:
    """Problems for the baseline keys `selected` picks: a count may fall and may never rise."""
    d = diff(counts(findings), entries, selected)
    problems = grown_problems(d, findings)
    for key, (have, allowed) in d.fell.items():
        path, _, marker = key.rpartition("::")
        problems.append(
            f"{path}: {marker} fell from {allowed} to {have}; write the baseline back with "
            "`python scripts/release/hygiene_check.py shrink`"
        )
    return problems


def _is_gitignore_key(key: str) -> bool:
    return key.endswith(f"::{GITIGNORE_ROW}")


def baseline_doc(findings: Sequence[Finding], reasons: dict[str, str] | None = None) -> dict:
    """The baseline for `findings`. An existing key keeps its recorded reason."""
    kind = {f.key: (GITIGNORE_ROW if f.marker == GITIGNORE_ROW else f.cls) for f in findings}
    old = reasons or {}
    entries = {
        key: {"reason": old.get(key, REASONS[kind[key]]), "count": n}
        for key, n in sorted(counts(findings).items())
    }
    return {"sentry_id": SENTRY_ID, "created_in": CREATED_IN, "entries": entries}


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
        if b"\0" in data:
            return None
        try:
            return data.decode("utf-8")
        except UnicodeDecodeError:
            return None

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


def baseline_entries(root: Path) -> dict[str, dict]:
    """The baseline through the registered reader, the one that reads every other baseline."""
    path = root / RATCHET
    try:
        spec = importlib.util.spec_from_file_location("_ratchet_for_hygiene", path)
        if spec is None or spec.loader is None:
            raise ImportError(path.name)
        module = importlib.util.module_from_spec(spec)
        sys.modules[spec.name] = module
        spec.loader.exec_module(module)
        return module.load_allowlist(SENTRY_ID, root)
    except (OSError, ImportError, KeyError, ValueError) as err:
        raise InputError(f"{BASELINE}: cannot be read ({type(err).__name__})") from None


def archive_members(path: Path) -> list[tuple[str, bool]]:
    """Repo-relative `(name, is_dir)` of every member, whatever its type, never opened or followed.

    An sdist keeps its files under one root folder; a wheel does not.
    """
    if zipfile.is_zipfile(path):
        with zipfile.ZipFile(path) as z:
            return [(n.rstrip("/"), n.endswith("/")) for n in z.namelist()]
    with tarfile.open(path) as t:
        members = [(PurePosixPath(m.name).parts, m.isdir()) for m in t.getmembers()]
    return [("/".join(parts[1:]), is_dir) for parts, is_dir in members if len(parts) > 1]


def archive_findings(paths: Iterable[Path], rules: Rules) -> list[Finding]:
    return [
        Finding(name, "A", DENY_PATH, 0)
        for p in paths
        for name, is_dir in archive_members(p)
        if denied_by(name, rules.deny, is_dir)
    ]


def _report(problems: Sequence[str]) -> int:
    for line in problems:
        print(line, file=sys.stderr)
    return 1 if problems else 0


def _write_baseline(root: Path, findings: Sequence[Finding], reasons: dict[str, str]) -> int:
    doc = baseline_doc(findings, reasons)
    (root / BASELINE).write_text(json.dumps(doc, indent=1, sort_keys=True) + "\n", "utf-8")
    return len(doc["entries"])


def _update_baseline(root: Path, rules: Rules, shrink: bool) -> int:
    found = tree_findings(root, rules) + gitignore_state(root, rules)
    target = root / BASELINE
    if not shrink:
        if target.exists():
            print(f"{BASELINE}: exists; use `shrink` to lower it", file=sys.stderr)
            return 2
        print(f"wrote {_write_baseline(root, found, {})} baseline entries to {BASELINE}")
        return 0
    entries = baseline_entries(root)
    d = diff(counts(found), entries, lambda _k: True)
    if d.grown:
        problems = grown_problems(d, found)
        return _report([*problems, "the baseline never grows: fix the hit, then run `shrink`"])
    reasons = {k: str(e.get("reason", "")) for k, e in entries.items()}
    print(f"shrank to {_write_baseline(root, found, reasons)} baseline entries in {BASELINE}")
    return 0


def main(argv: list[str] | None = None) -> int:
    """Exit 0 clean, 1 on findings, 2 when a required input cannot be read."""
    try:
        return _run(argv)
    except InputError as err:
        print(f"hygiene_check: {err}", file=sys.stderr)
        return 2


def _run(argv: list[str] | None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument(
        "mode", choices=["tree", "gitignore", "init", "shrink", "archive", "file", "digest"]
    )
    parser.add_argument("targets", nargs="*")
    parser.add_argument("--root", type=Path, default=ROOT)
    args = parser.parse_args(argv)
    root: Path = args.root
    rules = load_rules(root / RULES)
    if args.mode == "digest":
        print(digest(root / RULES))
        return 0
    if args.mode == "archive":
        found = archive_findings([Path(t) for t in args.targets], rules)
        return _report([f.render() for f in found])
    if args.mode == "file":
        names = [repo_relative(root, t) for t in args.targets]
        for name in names:
            if not ((root / name).is_symlink() or (root / name).is_file()):
                raise InputError(f"{name}: is not a file")
        return _report([f.render() for f in scan(names, disk_reader(root), rules)])
    if args.mode == "gitignore":
        found = gitignore_state(root, rules)
        return _report(compare(found, baseline_entries(root), _is_gitignore_key))
    if args.mode in ("init", "shrink"):
        return _update_baseline(root, rules, args.mode == "shrink")
    found = tree_findings(root, rules)
    return _report(compare(found, baseline_entries(root), lambda k: not _is_gitignore_key(k)))


if __name__ == "__main__":
    raise SystemExit(main())
