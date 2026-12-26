"""Build a small, linked subset of the pinned Synthea CSV sample.

    scripts/dev/qa-module.sh scripts.qa.corpus.synthea subset --tier t --out DIR

The subset is a dependency-closed prefix, the usual way to cut a relational database down without
breaking its joins (compare Jailer, PostgreSQL's `pg_sample` and `decoy subset`): take a fixed
number of patients, walk down to their encounters and clinical rows, then walk up to every parent
those rows name. Kept rows keep their source order and values; nothing is cleaned.

Tier `t` is the one tier that is committed, so its clinical codes and terms are replaced
(`neutralise`): the sample takes them from licensed catalogues. Every other tier stays on the node
that built it and keeps the source values.

The source is the corpus item `synthea-csv-apr2020` (Apache-2.0). Fetch it first with
`scripts.qa.corpus.fetch`; this module downloads nothing. The zip is checked against the manifest
hash and read as data only, one member per registry table, never unpacked to disk.

Messages name tables and columns, never a value from the data.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import io
import re
import sys
import tomllib
import zipfile
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

from scripts.qa.corpus import fetch
from scripts.qa.corpus.manifest import Item, load_manifest
from scripts.qa.io import AlreadyPublished, publish_private_dir

SOURCE_ITEM = "synthea-csv-apr2020"
# Fixes which patients a tier takes. Changing it changes every tier's bytes.
ROOT_SALT = "decoy-synthea-roots-v1"
ROOTS = "patients"
ENCOUNTERS = "encounters"
SPEC_NAME = "subset.toml"


class SubsetRefused(RuntimeError):
    """The subset cannot be built. Nothing has been written."""


@dataclass(frozen=True)
class ForeignKey:
    """`column` names the `Id` of a row in `parent`. A nullable one may be empty."""

    column: str
    parent: str
    nullable: bool = False


@dataclass(frozen=True)
class Table:
    name: str
    primary_key: str = ""  # empty for the event tables, which have no id column
    foreign_keys: tuple[ForeignKey, ...] = ()


def _event(name: str, *extra: ForeignKey, encounter_optional: bool = False) -> Table:
    keys = (
        ForeignKey("PATIENT", ROOTS),
        ForeignKey("ENCOUNTER", ENCOUNTERS, nullable=encounter_optional),
    )
    return Table(name, foreign_keys=keys + extra)


# Nullability is what the apr2020 files hold: only observations may lack an encounter.
REGISTRY: tuple[Table, ...] = (
    Table("organizations", "Id"),
    Table("providers", "Id", (ForeignKey("ORGANIZATION", "organizations"),)),
    Table("payers", "Id"),
    Table(ROOTS, "Id"),
    Table(
        ENCOUNTERS,
        "Id",
        (
            ForeignKey("PATIENT", ROOTS),
            ForeignKey("ORGANIZATION", "organizations"),
            ForeignKey("PROVIDER", "providers"),
            ForeignKey("PAYER", "payers"),
        ),
    ),
    _event("conditions"),
    _event("medications", ForeignKey("PAYER", "payers")),
    _event("observations", encounter_optional=True),
    _event("procedures"),
    _event("immunizations"),
    _event("allergies"),
)
# Tables that hang from an encounter, and tables kept only because a kept row names them.
CLINICAL = tuple(t.name for t in REGISTRY if any(k.parent == ENCOUNTERS for k in t.foreign_keys))
PARENTS = tuple(t.name for t in REGISTRY if t.name not in (ROOTS, ENCOUNTERS, *CLINICAL))


@dataclass(frozen=True)
class Tier:
    patients: int
    encounter_cap: int | None  # the newest encounters kept per patient; None keeps all
    min_rows: int = 0  # refuse a subset with fewer rows in all
    neutral: bool = False  # replace the catalogue codes and terms; a must for a committed tier


# m and l: `patients` is the smallest count whose closure reaches `min_rows`.
TIERS = {
    "t": Tier(12, 8, neutral=True),
    "s": Tier(8, 10),
    "m": Tier(19, None, 10_000),
    "l": Tier(236, None, 100_000),
}


@dataclass(frozen=True)
class Frame:
    header: list[str]
    rows: list[list[str]]

    def column(self, name: str) -> list[str]:
        at = self.header.index(name)
        return [row[at] for row in self.rows]


Tables = dict[str, Frame]
Kept = dict[str, set[int]]  # table name to the positions of its kept rows


def _required(table: Table) -> list[str]:
    columns = [table.primary_key] if table.primary_key else []
    columns += [key.column for key in table.foreign_keys]
    return columns + (["START"] if table.name == ENCOUNTERS else [])


def _read_frame(archive: zipfile.ZipFile, table: Table) -> Frame:
    member = f"csv/{table.name}.csv"
    if member not in archive.namelist():
        raise SubsetRefused(f"{table.name}: the bundle has no such table")
    text = archive.read(member).decode("utf-8")
    lines = csv.reader(io.StringIO(text, newline=""), strict=True)
    header = next(lines, [])
    for column in _required(table):
        if column not in header:
            raise SubsetRefused(f"{table.name}: column {column} is missing")
    rows = list(lines)
    if any(len(row) != len(header) for row in rows):
        raise SubsetRefused(f"{table.name}: a row does not match the header")
    return Frame(header, rows)


def load_tables(bundle: bytes) -> Tables:
    with zipfile.ZipFile(io.BytesIO(bundle)) as archive:
        return {table.name: _read_frame(archive, table) for table in REGISTRY}


def _root_rank(patient: str) -> bytes:
    return hashlib.sha256((ROOT_SALT + patient).encode("utf-8")).digest()


def _newest_encounters(tables: Tables, patients: set[str], cap: int | None) -> set[str]:
    """The ids of each patient's `cap` latest encounters, by start time then id."""
    frame = tables[ENCOUNTERS]
    mine: dict[str, list[tuple[str, str]]] = {}
    for patient, start, ident in zip(
        frame.column("PATIENT"), frame.column("START"), frame.column("Id"), strict=True
    ):
        if patient in patients:
            mine.setdefault(patient, []).append((start, ident))
    return {ident for found in mine.values() for _, ident in sorted(found, reverse=True)[:cap]}


def _clinical_rows(frame: Frame, patients: set[str], encounters: set[str]) -> set[int]:
    pairs = zip(frame.column("PATIENT"), frame.column("ENCOUNTER"), strict=True)
    return {
        at
        for at, (patient, encounter) in enumerate(pairs)
        if patient in patients and (not encounter or encounter in encounters)
    }


def select(tables: Tables, tier: Tier) -> Kept:
    """The closure: down from the chosen patients, then up to every parent a kept row names."""
    ids = tables[ROOTS].column("Id")
    if len(ids) < tier.patients:
        raise SubsetRefused(f"{ROOTS}: the bundle has fewer rows than the tier takes")
    patients = set(sorted(ids, key=_root_rank)[: tier.patients])
    encounters = _newest_encounters(tables, patients, tier.encounter_cap)
    kept: Kept = {table.name: set() for table in REGISTRY}
    kept[ROOTS] = {at for at, ident in enumerate(ids) if ident in patients}
    kept[ENCOUNTERS] = {
        at for at, ident in enumerate(tables[ENCOUNTERS].column("Id")) if ident in encounters
    }
    for name in CLINICAL:
        kept[name] = _clinical_rows(tables[name], patients, encounters)
    _add_parents(tables, kept)
    return kept


def _named(tables: Tables, kept: Kept, parent: str) -> set[str]:
    """Every non-empty id of `parent` that a kept row names."""
    found: set[str] = set()
    for table in REGISTRY:
        for key in table.foreign_keys:
            if key.parent == parent:
                values = tables[table.name].column(key.column)
                found.update(values[at] for at in kept[table.name])
    found.discard("")
    return found


def _add_parents(tables: Tables, kept: Kept) -> None:
    """Add named parents until a pass adds nothing: a new provider names an organization."""
    grew = True
    while grew:
        grew = False
        for name in PARENTS:
            wanted = _named(tables, kept, name)
            ids = tables[name].column("Id")
            add = {at for at, ident in enumerate(ids) if ident in wanted} - kept[name]
            if add:
                kept[name] |= add
                grew = True


def check_closure(tables: Tables, kept: Kept, tier: Tier) -> list[str]:
    """The four properties of a subset, worked out again from the source. Empty means all hold."""
    problems: list[str] = []
    ids = tables[ROOTS].column("Id")
    roots = set(sorted(ids, key=_root_rank)[: tier.patients])
    if not roots <= {ids[at] for at in kept[ROOTS]}:
        problems.append("a root patient is not kept")

    capped = _newest_encounters(tables, roots, tier.encounter_cap)
    encounter_ids = tables[ENCOUNTERS].column("Id")
    if not capped <= {encounter_ids[at] for at in kept[ENCOUNTERS]}:
        problems.append("a capped encounter of a root is not kept")
    for name in CLINICAL:
        if not _clinical_rows(tables[name], roots, capped) <= kept[name]:
            problems.append(f"{name}: a row of a kept patient and encounter is not kept")

    for name in PARENTS:
        values = tables[name].column("Id")
        if not {values[at] for at in kept[name]} <= _named(tables, kept, name):
            problems.append(f"{name}: a kept row is named by no kept row")

    for table in REGISTRY:
        for key in table.foreign_keys:
            parent_ids = tables[key.parent].column("Id")
            present = {parent_ids[at] for at in kept[key.parent]}
            if key.nullable:
                present.add("")
            values = tables[table.name].column(key.column)
            if any(values[at] not in present for at in kept[table.name]):
                problems.append(f"{table.name}.{key.column}: a key points to no kept row")
    return problems


# Every column that holds text of a clinical catalogue, by name, and the prefix of its neutral form.
# The other text columns hold names, places, dates and plain words such as `wellness`.
CATALOGUE = {
    "CODE": "C",
    "REASONCODE": "C",
    "DESCRIPTION": "term ",
    "REASONDESCRIPTION": "term ",
    "UNITS": "unit ",
    "VALUE": "answer ",  # only a coded answer; a measured number is data and stays
}
_NUMBER = re.compile(r"-?\d+(\.\d+)?")


def _neutral(column: str, value: str, seen: dict[str, dict[str, int]]) -> str:
    prefix = CATALOGUE[column]
    if not value or (column == "VALUE" and _NUMBER.fullmatch(value)):
        return value
    numbers = seen.setdefault(prefix, {})
    number = numbers.setdefault(value, len(numbers) + 1)
    if prefix == "C" and value.isdigit():
        # Eight digits, so a numeric column stays numeric. No catalogue in the sample has a code of
        # this form: most are shorter, and none of the long ones can end in `999`.
        return f"9{number:04d}999"
    return f"{prefix}{number:04d}"


def neutralise(tables: Tables) -> Tables:
    """Replace each catalogue code, term, unit and coded answer by a numbered neutral one.

    The number is the place of the value in the order of first use, over the tables in registry
    order, then rows, then columns. So equal values stay equal in every table, different ones stay
    different, a code keeps its description, and a null stays null. Codes, terms, units and answers
    are numbered apart.
    """
    seen: dict[str, dict[str, int]] = {}
    return {
        name: Frame(
            frame.header,
            [
                [
                    _neutral(column, value, seen) if column in CATALOGUE else value
                    for column, value in zip(frame.header, row, strict=True)
                ]
                for row in frame.rows
            ],
        )
        for name, frame in tables.items()
    }


def _csv_bytes(frame: Frame) -> bytes:
    out = io.StringIO()
    writer = csv.writer(out, lineterminator="\n")
    writer.writerow(frame.header)
    writer.writerows(frame.rows)
    return out.getvalue().encode("utf-8")


def _spec_text(tier: str, sha256: str, files: Sequence[tuple[str, int, bytes]]) -> str:
    lines = [f'tier = "{tier}"', f'source = "{SOURCE_ITEM}"', f'source_sha256 = "{sha256}"']
    for name, rows, data in files:
        digest = hashlib.sha256(data).hexdigest()
        lines += ["", "[[files]]", f'name = "{name}"', f"rows = {rows}", f'sha256 = "{digest}"']
    return "\n".join(lines) + "\n"


def build_subset(bundle: Path, sha256: str, tier: str, out: Path) -> dict[str, int]:
    """Write tier `tier` of `bundle` to the new folder `out`; return the rows per table."""
    data = bundle.read_bytes()
    if hashlib.sha256(data).hexdigest() != sha256:
        raise SubsetRefused(f"{SOURCE_ITEM}: the bundle does not match the manifest hash")
    rules = TIERS[tier]
    tables = load_tables(data)
    kept = select(tables, rules)
    if problems := check_closure(tables, kept, rules):
        raise SubsetRefused("; ".join(problems))
    counts = {name: len(rows) for name, rows in kept.items()}
    if sum(counts.values()) < rules.min_rows:
        raise SubsetRefused(f"tier {tier}: the bundle cannot reach {rules.min_rows} rows")
    subset = {
        name: Frame(tables[name].header, [tables[name].rows[at] for at in sorted(rows)])
        for name, rows in kept.items()
    }
    if rules.neutral:
        subset = neutralise(subset)
    files = [(f"{name}.csv", counts[name], _csv_bytes(frame)) for name, frame in subset.items()]
    content = {name: body for name, _, body in files}
    content[SPEC_NAME] = _spec_text(tier, sha256, files).encode("utf-8")
    publish_private_dir(out, content)
    return counts


def check_subset(folder: Path, sha256: str, tier: str) -> None:
    """Refuse a stored subset that is not tier `tier` of the bundle `sha256`, byte for byte."""
    problem = ""
    try:
        spec = tomllib.loads((folder / SPEC_NAME).read_text(encoding="utf-8"))
        stated = {entry["name"]: entry["sha256"] for entry in spec["files"]}
        expected = {f"{table.name}.csv" for table in REGISTRY}
        if (spec["tier"], spec["source_sha256"]) != (tier, sha256):
            problem = "it was cut from another source"
        elif {path.name for path in folder.iterdir()} != expected | {SPEC_NAME}:
            problem = "it does not hold one file per table"
        elif stated != {name: fetch.sha256_file(folder / name) for name in expected}:
            problem = "its files do not match its digests"
    except (OSError, ValueError, KeyError, TypeError):
        problem = "it cannot be read"
    if problem:  # raised outside the handler so the error carries no __context__
        raise SubsetRefused(f"tier {tier}: the stored subset is refused: {problem}")


def source_item(manifest: Path) -> Item:
    """The manifest entry of the bundle every tier is cut from."""
    items = [item for item in load_manifest(manifest) if item.id == SOURCE_ITEM]
    if not items:
        raise SubsetRefused(f"{SOURCE_ITEM}: not in the manifest")
    return items[0]


def main(argv: Sequence[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=(__doc__ or "").split("\n")[0])
    commands = ap.add_subparsers(dest="command", required=True)
    sub = commands.add_parser("subset", help="write one tier to a new folder")
    sub.add_argument("--tier", choices=sorted(TIERS), required=True)
    sub.add_argument("--out", type=Path, required=True, help="must not exist yet")
    sub.add_argument("--manifest", type=Path, default=fetch.DEFAULT_MANIFEST)
    sub.add_argument("--corpus", type=Path, default=fetch.DEFAULT_OUT, help="where fetch wrote")
    args = ap.parse_args(argv)
    try:
        item = source_item(args.manifest)
        bundle = args.corpus / SOURCE_ITEM / fetch.check_item(item, fetch.SCHEMES)
        if not bundle.is_file():
            raise SubsetRefused(f"{SOURCE_ITEM}: not downloaded; run scripts.qa.corpus.fetch")
        counts = build_subset(bundle, item.sha256, args.tier, args.out)
    except (SubsetRefused, fetch.FetchRefused, AlreadyPublished) as refused:
        print(f"refused: {refused}", file=sys.stderr)
        return 1
    for name, rows in counts.items():
        print(f"{name} {rows}")
    print(f"total {sum(counts.values())}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
