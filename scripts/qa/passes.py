"""Pass setup for a QA pass (QA-BETA S3 plan 4.1): make the pass folder once.

    python -m scripts.qa.passes init --spec FILE --run-root DIR --corpus-root DIR --docs DIR \
        [--secrets FILE]

The pass spec is one TOML file the coordinator writes. It holds no secret and no data: the pass id,
the bundle digest, the versions, the corpus seed and item ids, and one entry per tester.

`init` makes `<run-root>/<pass>/`. It takes a private snapshot of each corpus item (the folder
`<pass>/corpus/<item>/`) and checks the snapshot against the item's source of truth (a generated
item is rendered again from the seed, a public item is hashed). A tester mounts that snapshot and
nothing else, so the source folder can change or hold other files without reaching a tester. It then writes `needles.txt`, `refusal.json`, a
private snapshot of the docs, one context file and one brief per tester, and the saved
assignments. A refusal removes the folder it made. The node check (`preflight`) is in
`scripts/qa/sandbox/preflight.py`, because it builds container commands.

Known limit: the refusal set covers the pass inputs. A tester's outputs stay on the sandbox tmpfs,
so the host cannot index them (the matrix runner adds its own outputs to its own set).
"""

from __future__ import annotations

import argparse
import csv
import itertools
import json
import os
import re
import stat
import sys
import zipfile
from collections.abc import Callable, Iterator, Mapping, Sequence
from dataclasses import asdict, dataclass, field, replace
from io import StringIO
from pathlib import Path
from typing import Any

if sys.version_info >= (3, 11):
    import tomllib
else:
    import tomli as tomllib

from scripts.qa import checklist, findings, io
from scripts.qa.corpus import fetch, formats, generate, shapes
from scripts.qa.corpus.manifest import Item, load_manifest
from scripts.qa.scan import require_scannable
from scripts.qa.sweep import NothingRead, RefusalSet, RefusalSetError
from scripts.qa.textio import Refused

BRIEF_DIR = Path(__file__).resolve().parents[2] / "docs" / "qa" / "briefs"
LAYER_BRIEFS = {"L1": "checklist-pass", "L2": "doc-walk"}  # L3 names a persona brief
MARKER = re.compile(rf"{shapes.MARKER}[0-9]+")
SAVED = "pass.json"  # the spec, the corpus files and the assignments, as `init` verified them
CONTEXTS = "contexts"
BRIEFS_DIR = "briefs"
_SPEC_KEYS = {
    "pass_id": str, "platform": str, "bundle_digest": str, "cli_version": str,
    "engine_version": str, "corpus_seed": int, "corpus_items": list, "testers": list,
}  # fmt: skip
_TESTER_REQUIRED = {"id": str, "layer": str, "persona": str, "group": str, "brief": str}
_TESTER_OPTIONAL = {"checklist_group": str, "pages": list, "corpus_item": str}


@dataclass(frozen=True)
class Tester:
    id: str
    layer: str
    persona: str
    group: str
    brief: str
    checklist_group: str = ""
    pages: tuple[str, ...] = ()
    corpus_item: str = ""  # the one manifest id this tester works on; a bug record names it

    def context(self, spec: PassSpec) -> findings.HarnessContext:
        return findings.HarnessContext(
            tester=self.id, layer=self.layer, persona=self.persona, group=self.group,
            platform=spec.platform, cli_version=spec.cli_version,
            engine_version=spec.engine_version, bundle_digest=spec.bundle_digest,
            checklist_group=self.checklist_group, corpus_item=self.corpus_item,
        )  # fmt: skip

    @property
    def checks(self) -> tuple[str, ...]:
        """The checklist ids an L1 tester runs; nothing for any other layer."""
        return checklist.checks_of(self.checklist_group) if self.layer == "L1" else ()

    def assignment_line(self) -> str:
        """The fixed lines added to the brief. They name only members of closed sets: the corpus
        item this tester may read, and the checks or pages of its layer."""
        lines = [f"Corpus item: {self.corpus_item}. It is the only item mounted for you."]
        if self.layer == "L1":
            ids = self.checks
            lines.append(
                f"Assignment: checklist group {self.checklist_group}, {ids[0]} to {ids[-1]}."
            )
        if self.layer == "L2":
            lines.append(
                "Assignment: walk these pages in this order: " + ", ".join(self.pages) + "."
            )
        return "\n".join(lines)


@dataclass(frozen=True)
class PassSpec:
    pass_id: str
    platform: str
    bundle_digest: str
    cli_version: str
    engine_version: str
    corpus_seed: int
    corpus_items: tuple[str, ...]
    testers: tuple[Tester, ...] = field(default=())


def _typed(raw: object, fields: Mapping[str, type], optional: Mapping[str, type] = {}) -> dict:
    """A table with exactly these members and exact types (a bool is not an int)."""
    allowed = {**fields, **optional}
    ok = (
        isinstance(raw, dict)
        and set(fields) <= set(raw) <= set(allowed)
        and all(type(v) is allowed[k] for k, v in raw.items())
    )
    if not ok:
        raise Refused("the pass spec has a missing, unknown or mistyped member")
    return raw  # type: ignore[return-value]


def _strings(values: list) -> tuple[str, ...]:
    if not all(type(v) is str for v in values):
        raise Refused("the pass spec has a list that is not a list of strings")
    return tuple(values)


def spec_from_doc(doc: object) -> PassSpec:
    """The spec from a parsed document (the TOML file, or the copy `init` saved), checked for
    members and types. A tester with no `corpus_item` takes the pass's only item."""
    top = _typed(doc, _SPEC_KEYS)
    items = _strings(top["corpus_items"])
    testers = tuple(
        Tester(
            **{
                k: _strings(v) if k == "pages" else v
                for k, v in _typed(t, _TESTER_REQUIRED, _TESTER_OPTIONAL).items()
            }
        )
        for t in top["testers"]
    )
    testers = tuple(
        replace(t, corpus_item=t.corpus_item or (items[0] if len(items) == 1 else ""))
        for t in testers
    )
    return PassSpec(**{**top, "corpus_items": items, "testers": testers})


def spec_to_doc(spec: PassSpec) -> dict[str, object]:
    return {
        **asdict(spec),
        "corpus_items": list(spec.corpus_items),
        "testers": [{**asdict(t), "pages": list(t.pages)} for t in spec.testers],
    }


def load_spec(text: str) -> PassSpec:
    """Strict reader of the pass spec. Registry checks are in `check_spec`."""
    bad = None
    try:
        doc = tomllib.loads(text)
    except tomllib.TOMLDecodeError:
        doc, bad = {}, "the pass spec is not valid TOML"
    if bad is not None:
        raise Refused(bad)
    return spec_from_doc(doc)


def check_spec(spec: PassSpec, manifest: Sequence[Item]) -> None:
    """Every value of the spec through the registries `findings.py` and the launcher use."""
    if findings.PASS_ID.fullmatch(spec.pass_id) is None or not spec.testers:
        raise Refused("the pass id is not valid, or the pass has no tester")
    if spec.corpus_seed < 0:
        raise Refused("the corpus seed is not valid")
    known = {item.id for item in manifest}
    if not set(spec.corpus_items) <= known or len(set(spec.corpus_items)) != len(spec.corpus_items):
        raise Refused("a corpus item is unknown or listed twice")
    ids = [t.id for t in spec.testers]
    if len(set(ids)) != len(ids) or any(findings.TESTER_ID.fullmatch(i) is None for i in ids):
        raise Refused("a tester id is not valid or is used twice")
    for tester in spec.testers:
        _check_tester(spec, tester)


def persona_briefs() -> set[str]:
    """The checked-in persona briefs: every brief that is not a layer brief or the triager's."""
    stems = {p.stem for p in BRIEF_DIR.glob("*.md")}
    return stems - set(LAYER_BRIEFS.values()) - {"triager"}


def _check_tester(spec: PassSpec, tester: Tester) -> None:
    layer = tester.layer
    wants = LAYER_BRIEFS.get(layer)
    persona_brief = layer == "L3" and tester.brief in persona_briefs()
    if (wants is None and not persona_brief) or (wants is not None and tester.brief != wants):
        raise Refused("a tester has a layer or a brief that a pass cannot start")
    # Whether the persona is the brief's own is checked at preflight, by the launcher's rule.
    if (layer == "L3") != bool(tester.persona) or (layer == "L1") != bool(tester.checklist_group):
        raise Refused("a tester has a persona or a checklist group that does not fit its layer")
    if (layer == "L2") != bool(tester.pages) or (layer != "L2" and tester.pages):
        raise Refused("only a doc-walk tester names pages, and it must name at least one")
    if tester.corpus_item not in spec.corpus_items:
        raise Refused("a tester has no corpus item, or one that the pass does not list")
    problem = findings.context_problem(tester.context(spec))  # every structural value, the mapping
    if problem is not None:
        raise Refused(problem)


# Corpus items ---------------------------------------------------------------------------------


def _zip_csv_scalars(path: Path) -> Iterator[object]:
    with zipfile.ZipFile(path) as archive:
        for info in archive.infolist():
            if info.filename.lower().endswith(".csv"):
                text = archive.read(info).decode("utf-8", "replace")
                rows = csv.reader(StringIO(text))
                next(rows, None)  # the header row names columns, it is not data
                for row in rows:
                    yield from row


_PUBLIC_READERS: dict[str, Callable[[Path], Iterator[object]]] = {
    "csv-zip": _zip_csv_scalars,
}


def _generated_scalars(item: Item, seed: int) -> Iterator[object]:
    """Every cell, and the text the file holds for it: a float is written with two decimals, and
    a tester can copy `123.40` from the file where the cell value is `123.4`."""
    for table in generate.build_item(item, seed).tables:
        for column in table.columns:
            for value in column.values:
                yield value
                if value is not None:
                    yield formats.cell_text(value, column.kind)


def check_item(item: Item, corpus_root: Path, seed: int) -> tuple[list[str], Iterator[object]]:
    """Check one item on disk. Returns the file names it must hold and its scalars; raises when the
    item cannot be proved.

    A generated item has no hash: it is rendered again from the seed and compared (the rule
    `generate.py` uses for an existing file). A public item must match its manifest SHA-256.
    """
    if item.generated:
        return generate.verify_item(item, corpus_root, seed), _generated_scalars(item, seed)
    reader = _PUBLIC_READERS.get(item.format)
    name = fetch.check_item(item, fetch.SCHEMES)
    path = corpus_root / item.id / name
    if reader is None or path.is_symlink() or fetch.sha256_file(path) != item.sha256:
        raise ValueError
    return [name], reader(path)


def corpus_hashes(item: Item, corpus_root: Path, names: Sequence[str]) -> dict[str, str]:
    """File name to SHA-256 for an item's folder, which must hold exactly `names` and nothing else.

    A file beside the verified ones would reach the tester through the folder mount with none of
    its values in the refusal set. `init` saves these hashes and preflight checks them again.
    """
    folder = corpus_root / item.id
    held = sorted(p.name for p in folder.iterdir())
    if held != sorted(names) or any((folder / n).is_symlink() for n in held):
        raise ValueError
    return {n: fetch.sha256_file(folder / n) for n in held}


def _markers(item: Item, seed: int) -> list[str]:
    return sorted(
        {m for s in _generated_scalars(item, seed) if isinstance(s, str) for m in MARKER.findall(s)}
    )


def _secrets(path: Path | None) -> list[str]:
    """The lines of a node-local pass secrets file (mode 0600, ours): more needles."""
    if path is None:
        return []
    info = os.lstat(path)
    if (
        not stat.S_ISREG(info.st_mode)
        or info.st_uid != os.getuid()
        or stat.S_IMODE(info.st_mode) & 0o077
    ):
        raise Refused("the secrets file is not a private regular file of this user")
    return [ln.strip() for ln in path.read_text(encoding="utf-8").splitlines() if ln.strip()]


# init -----------------------------------------------------------------------------------------


def expected_files(item: Item, seed: int) -> dict[str, tuple[int, bool]]:
    """File name to (size, exact) for what the registry says an item's folder holds.

    A generated item is rendered, so each size is known exactly, except a DuckDB database, whose
    bytes are not stable: it gets twice its rendered size (at least 1 MiB) as a bound. A public item
    has one file, bounded by the size the manifest records for it.
    """
    if not item.generated:
        return {fetch.check_item(item, fetch.SCHEMES): (item.max_bytes, False)}
    stable = not (item.format == "duckdb" and not {"empty_file", "malformed"} & set(item.shapes))
    return {
        name: (len(data), True) if stable else (max(2 * len(data), 1 << 20), False)
        for name, data in generate.render_item(item, seed).items()
    }


def check_source(item: Item, folder: Path, seed: int) -> None:
    """Refuse a source folder before any byte of it is copied: exactly the registered file names,
    each a regular file (no link, folder or special file) within its registered size. A stray,
    sparse or oversized file is seen here by its name or its length alone."""
    expected = expected_files(item, seed)
    if folder.is_symlink() or not folder.is_dir():
        raise ValueError
    held = {e.name: e.stat(follow_symlinks=False) for e in os.scandir(folder)}
    if set(held) != set(expected):
        raise ValueError
    for name, info in held.items():
        size, exact = expected[name]
        if not stat.S_ISREG(info.st_mode) or (
            info.st_size != size if exact else info.st_size > size
        ):
            raise ValueError


def _copy_and_check(
    item: Item, source: Path, copies: Path, seed: int
) -> tuple[Iterator[object], dict[str, str]]:
    """Check the source against the registry, snapshot one item in the pass folder, then check the
    snapshot, not the source: what is checked is what a tester mounts, and a later change to the
    source cannot reach it. The snapshot refuses a symlink or special file."""
    folder = source / item.id
    check_source(item, folder, seed)  # before a byte is copied
    io.copy_private_tree(folder, copies / item.id, unbounded=True)  # the check bounds it
    names, scalars = check_item(item, copies, seed)
    return scalars, corpus_hashes(item, copies, names)


def _write_inputs(
    spec: PassSpec, folder: Path, corpus_root: Path, secrets: Path | None
) -> dict[str, dict[str, str]]:
    """Snapshot and check the corpus, write the needles and the refusal set. Returns the verified files
    of each item with their hashes, for the saved pass."""
    items = [i for i in load_manifest(findings.MANIFEST) if i.id in spec.corpus_items]
    checked, files = [], {}
    for item in items:
        bad = False
        try:
            scalars, files[item.id] = _copy_and_check(
                item, corpus_root, folder / findings.CORPUS_COPY, spec.corpus_seed
            )
            checked.append(scalars)
        except (ValueError, OSError, RuntimeError, zipfile.BadZipFile, fetch.FetchRefused):
            bad = True
        if bad:
            raise Refused(f"corpus item {item.id} failed its check")
    needles = [m for i in items if i.generated for m in _markers(i, spec.corpus_seed)]
    needles += _secrets(secrets)
    needles = tuple(n.encode("utf-8") for n in needles)
    refusal = RefusalSet.build(itertools.chain.from_iterable(checked))
    require_scannable(needles, refusal)  # the invariant preflight will hold the pass to
    io.publish_private_once(folder / "needles.txt", b"".join(n + b"\n" for n in needles))
    io.publish_private_once(folder / "refusal.json", refusal.dumps().encode("utf-8"))
    return files


def _write_testers(spec: PassSpec, folder: Path) -> dict[str, dict[str, object]]:
    snapshot = folder / findings.DOCS_SNAPSHOT
    for tester in spec.testers:  # pages are checked against the saved copy, not the source folder
        if any(findings.docs_page(snapshot, page) is None for page in tester.pages):
            raise Refused("a doc-walk page is not in the docs copy")
    io.make_private_dir(folder / CONTEXTS)
    saved: dict[str, dict[str, object]] = {}
    for tester in spec.testers:
        io.publish_private_once(
            folder / CONTEXTS / f"{tester.id}.toml", tester.context(spec).dumps()
        )
        brief = (BRIEF_DIR / f"{tester.brief}.md").read_text(encoding="utf-8").rstrip("\n")
        line = tester.assignment_line()  # never empty: it names the tester's corpus item
        text = f"{brief}\n\n{line}\n"
        io.publish_private_once(
            folder / BRIEFS_DIR / tester.id / f"{tester.brief}.md", text.encode()
        )
        saved[tester.id] = {
            "layer": tester.layer, "group": tester.group, "persona": tester.persona,
            "brief": tester.brief, "checklist_group": tester.checklist_group,
            "corpus_item": tester.corpus_item,
            "checks": list(tester.checks), "pages": list(tester.pages),
        }  # fmt: skip
    return saved


def _check_trees(run_root: Path, docs: Path, secrets: Path | None) -> Path:
    """The docs source must be a real folder that shares nothing with the run tree, and the secrets
    file may not sit inside it: the snapshot is mounted into a tester's container."""
    docs = docs.resolve()
    root = run_root.resolve()
    if not docs.is_dir() or docs == root or root in docs.parents or docs in root.parents:
        raise Refused("the docs source is not a folder apart from the run folder")
    if secrets is not None and docs in secrets.resolve().parents:
        raise Refused("the secrets file sits inside the docs source")
    return docs


@dataclass(frozen=True)
class SavedPass:
    """What `init` verified and saved: preflight and the launch lines use this and nothing newer.
    The corpus hashes are those of the copies in the pass folder."""

    spec: PassSpec
    corpus: dict[str, dict[str, str]]  # item id -> file name -> SHA-256
    testers: dict[str, dict[str, object]]


def init(
    spec: PassSpec, run_root: Path, corpus_root: Path, docs: Path, secrets: Path | None = None
) -> Path:
    """Make the pass folder. The pass is made once: an existing folder is a refusal."""
    check_spec(spec, load_manifest(findings.MANIFEST))
    docs = _check_trees(Path(run_root), Path(docs), secrets)
    corpus_root = Path(corpus_root).resolve()
    folder = Path(run_root) / spec.pass_id
    taken = False
    try:
        io.new_private_dir(folder)
    except FileExistsError:
        taken = True
    if taken:
        raise Refused("the pass folder already exists: a pass is made once")
    done = False
    try:
        files = _write_inputs(spec, folder, corpus_root, secrets)
        io.copy_private_tree(docs, folder / findings.DOCS_SNAPSHOT)
        testers = _write_testers(spec, folder)
        doc = {
            "spec": spec_to_doc(spec), "corpus": files, "testers": testers,
        }  # fmt: skip
        io.publish_private_once(folder / SAVED, json.dumps(doc, indent=1).encode("utf-8"))
        done = True
    finally:
        if not done:
            io.discard_tree(folder)  # no partial pass is left behind
    return folder


def check_corpus(saved: SavedPass, folder: Path) -> None:
    """The pass's corpus copies hold exactly the files `init` verified, byte for byte."""
    manifest = {i.id: i for i in load_manifest(findings.MANIFEST)}
    for item_id in saved.spec.corpus_items:
        bad = False
        try:
            names = list(saved.corpus[item_id])
            bad = (
                corpus_hashes(manifest[item_id], folder / findings.CORPUS_COPY, names)
                != saved.corpus[item_id]
            )
        except (KeyError, ValueError, OSError):
            bad = True
        if bad:
            raise Refused(f"corpus item {item_id} is not what init verified")


def check_bundle(run: Callable[..., Any], binary: Path, cli_version: str) -> None:
    shown = run([str(binary), "--version"], timeout=30)
    if shown.code != 0 or shown.out.decode("utf-8", "replace").strip() != f"decoy {cli_version}":
        raise Refused("the bundle is not the CLI version of the pass spec")


def read_saved(pass_dir: Path) -> SavedPass:
    """The saved pass, strictly read: the spec goes through the same reader as the spec file."""
    bad = None
    try:
        doc = json.loads((Path(pass_dir) / SAVED).read_text(encoding="utf-8"))
        spec = spec_from_doc(doc["spec"])
        saved = SavedPass(spec, dict(doc["corpus"]), dict(doc["testers"]))
    except (ValueError, KeyError, TypeError):
        bad = "the saved pass is not valid"
    if bad is not None:
        raise Refused(bad)
    return saved


def read_assignments(pass_dir: Path) -> dict[str, dict[str, object]]:
    """The saved assignments by tester id, as `init` wrote them."""
    return read_saved(pass_dir).testers


def main(argv_: Sequence[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("action", choices=("init",))
    ap.add_argument("--spec", type=Path, required=True)
    ap.add_argument("--run-root", type=Path, required=True)
    ap.add_argument("--corpus-root", type=Path, required=True)
    ap.add_argument("--docs", type=Path, required=True)
    ap.add_argument("--secrets", type=Path)
    args = ap.parse_args(argv_)
    try:
        spec = load_spec(args.spec.read_text(encoding="utf-8"))
        init(spec, args.run_root, args.corpus_root, args.docs, args.secrets)
        print(f"pass {spec.pass_id}: made, {len(spec.testers)} testers")
    except (Refused, NothingRead, RefusalSetError) as exc:
        print(f"refused: {exc}", file=sys.stderr)
        return 1
    except OSError:
        print("not run: a file could not be read or written", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
