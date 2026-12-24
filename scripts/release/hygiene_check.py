"""Public docs hygiene check: AI workflow paths, review history and owner text stay out of main.

The one rule file is `ci/hygiene.toml`; no caller keeps its own pattern list. `scan()` is the one
function that applies it. A finding holds a path, a class, a marker id and a line number, never
the line text, so CI logs carry no content. Standard library only, so the CI job needs no install.

Modes:
    tree       every file git reports, compared with the baseline
    gitignore  every `paths.deny` row must be in `.gitignore`, compared with the baseline
    baseline   write the baseline from the tree (the only way the baseline is made)
    archive    members of a wheel, sdist or bundle: the class A path check only
    file       named files, no baseline
    digest     sha256 of the rule file without `scan.exempt`
"""

from __future__ import annotations

import argparse
import fnmatch
import hashlib
import json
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
    """sha256 of the rule file without `scan.exempt`, the one row set that may differ per repo."""
    doc = tomllib.loads(path.read_text(encoding="utf-8"))
    doc["scan"].pop("exempt", None)
    return hashlib.sha256(json.dumps(doc, sort_keys=True).encode("utf-8")).hexdigest()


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


def denied_by(path: str, deny: Iterable[str]) -> bool:
    parts = PurePosixPath(path).parts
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
        for number, line in enumerate(text.splitlines(), 1):
            if line.strip() in skip:
                continue
            out += [
                Finding(name, m.cls, m.id, number) for m in rules.markers if m.pattern.search(line)
            ]
    return out


def gitignore_findings(text: str, rules: Rules) -> list[Finding]:
    """One finding per deny row that `.gitignore` lacks; the line is the row's number."""
    have = {line.strip() for line in text.splitlines()}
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


def compare(
    findings: Sequence[Finding], entries: dict[str, dict], selected: Callable[[str], bool]
) -> list[str]:
    """Problems for the baseline keys `selected` picks: a count may fall and may never rise."""
    now = counts(findings)
    problems: list[str] = []
    old_form = False
    for key in sorted({*now, *(k for k in entries if selected(k))}):
        have, allowed = now.get(key, 0), int(entries.get(key, {}).get("count", 0))
        path, marker = key.split("::")
        if have > allowed:
            problems.append(f"{path}: {marker} on {have} lines, the baseline allows {allowed}")
            problems += [f.render() for f in findings if f.key == key]
            old_form = old_form or marker == "owner-tag"
        elif have < allowed:
            problems.append(
                f"{path}: {marker} fell from {allowed} to {have}; write the baseline back with "
                "`python scripts/release/hygiene_check.py baseline`"
            )
    if old_form:
        problems.append(OLD_FORM_HINT)
    return problems


def _is_gitignore_key(key: str) -> bool:
    return key.endswith(f"::{GITIGNORE_ROW}")


def baseline_doc(findings: Sequence[Finding]) -> dict:
    kind = {f.key: (GITIGNORE_ROW if f.marker == GITIGNORE_ROW else f.cls) for f in findings}
    entries = {
        key: {"reason": REASONS[kind[key]], "count": n}
        for key, n in sorted(counts(findings).items())
    }
    return {"sentry_id": SENTRY_ID, "created_in": CREATED_IN, "entries": entries}


def listed_files(root: Path) -> list[str]:
    """Tracked files plus untracked files git does not ignore, so uncommitted work is seen."""
    done = subprocess.run(
        ["git", "ls-files", "-z", "--cached", "--others", "--exclude-standard"],
        cwd=root,
        check=True,
        capture_output=True,
    )
    names = {n for n in done.stdout.decode("utf-8").split("\0") if n}
    return sorted(n for n in names if (root / n).is_file())


def disk_reader(root: Path) -> Callable[[str], str | None]:
    def read(name: str) -> str | None:
        try:
            data = (root / name).read_bytes()
            return None if b"\0" in data else data.decode("utf-8")
        except (OSError, UnicodeDecodeError):
            return None

    return read


def tree_findings(root: Path, rules: Rules) -> list[Finding]:
    return scan(listed_files(root), disk_reader(root), rules)


def gitignore_state(root: Path, rules: Rules) -> list[Finding]:
    return gitignore_findings(disk_reader(root)(GITIGNORE) or "", rules)


def baseline_entries(root: Path) -> dict[str, dict]:
    return json.loads((root / BASELINE).read_text(encoding="utf-8"))["entries"]


def archive_members(path: Path) -> list[str]:
    """Repo-relative member names. An sdist keeps its files under one root folder; a wheel does not."""
    if zipfile.is_zipfile(path):
        with zipfile.ZipFile(path) as z:
            return [n for n in z.namelist() if not n.endswith("/")]
    with tarfile.open(path) as t:
        names = [m.name for m in t.getmembers() if m.isfile()]
    return ["/".join(PurePosixPath(n).parts[1:]) for n in names]


def archive_findings(paths: Iterable[Path], rules: Rules) -> list[Finding]:
    return [
        Finding(name, "A", DENY_PATH, 0)
        for p in paths
        for name in archive_members(p)
        if denied_by(name, rules.deny)
    ]


def _report(problems: Sequence[str]) -> int:
    for line in problems:
        print(line, file=sys.stderr)
    return 1 if problems else 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument(
        "mode", choices=["tree", "gitignore", "baseline", "archive", "file", "digest"]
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
        return _report([f.render() for f in scan(args.targets, disk_reader(root), rules)])
    if args.mode == "gitignore":
        found = gitignore_state(root, rules)
        return _report(compare(found, baseline_entries(root), _is_gitignore_key))
    found = tree_findings(root, rules)
    if args.mode == "baseline":
        doc = baseline_doc(found + gitignore_state(root, rules))
        (root / BASELINE).write_text(json.dumps(doc, indent=1, sort_keys=True) + "\n", "utf-8")
        print(f"wrote {len(doc['entries'])} baseline entries to {BASELINE}")
        return 0
    return _report(compare(found, baseline_entries(root), lambda k: not _is_gitignore_key(k)))


if __name__ == "__main__":
    raise SystemExit(main())
