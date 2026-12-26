"""The Synthea subset builder on tiny hand-made bundles: no real data and no network.

The closure properties are asserted here from the written files, apart from the builder's own
check, over any small linked bundle.
"""

from __future__ import annotations

import csv
import hashlib
import io
import os
import subprocess
import sys
import tempfile
import tomllib
import zipfile
from pathlib import Path

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from scripts.qa.corpus import synthea
from scripts.qa.io import AlreadyPublished, publish_private_dir

ROOT = Path(__file__).resolve().parents[3]
HEADERS = {
    "organizations": ["Id", "NAME"],
    "providers": ["Id", "ORGANIZATION"],
    "payers": ["Id"],
    "patients": ["Id", "DEATHDATE"],
    "encounters": ["Id", "START", "PATIENT", "ORGANIZATION", "PROVIDER", "PAYER"],
    "conditions": ["PATIENT", "ENCOUNTER", "CODE"],
    "medications": ["PATIENT", "ENCOUNTER", "PAYER"],
    "observations": ["PATIENT", "ENCOUNTER", "VALUE"],
    "procedures": ["PATIENT", "ENCOUNTER"],
    "immunizations": ["PATIENT", "ENCOUNTER"],
    "allergies": ["PATIENT", "ENCOUNTER"],
}
Rows = dict[str, list[list[str]]]
TIERS_AS_SHIPPED = dict(synthea.TIERS)
# The fixture's own joins, written out apart from the builder's registry, so a key dropped there
# still gets checked here: table, column, parent, may be empty.
CLINICAL = (
    "conditions",
    "medications",
    "observations",
    "procedures",
    "immunizations",
    "allergies",
)
PARENTS = ("organizations", "providers", "payers")
EDGES = [
    ("providers", "ORGANIZATION", "organizations", False),
    ("encounters", "PATIENT", "patients", False),
    ("encounters", "ORGANIZATION", "organizations", False),
    ("encounters", "PROVIDER", "providers", False),
    ("encounters", "PAYER", "payers", False),
    ("medications", "PAYER", "payers", False),
    *[(name, "PATIENT", "patients", False) for name in CLINICAL],
    *[(name, "ENCOUNTER", "encounters", name == "observations") for name in CLINICAL],
]


def small_rows() -> Rows:
    """Two patients. o3 and r3 are named by nothing; o2 is named only through provider r2."""
    rows: Rows = {name: [] for name in HEADERS}
    rows["organizations"] = [["o1", 'Clinic, "North"'], ["o2", "South"], ["o3", "Unused"]]
    rows["providers"] = [["r1", "o1"], ["r2", "o2"], ["r3", "o3"]]
    rows["payers"] = [["y1"], ["y2"]]
    rows["patients"] = [["p1", ""], ["p2", "2001-01-01"]]
    rows["encounters"] = [
        ["e1", "2001-01-01", "p1", "o1", "r2", "y1"],
        ["e2", "2002-01-01", "p1", "o1", "r1", "y1"],
        ["e3", "2003-01-01", "p2", "o1", "r1", "y1"],
    ]
    rows["conditions"] = [["p1", "e1", "c1"], ["p2", "e3", "c2"]]
    rows["medications"] = [["p1", "e2", "y2"]]
    rows["observations"] = [["p1", "", "a\nb"], ["p1", "e2", "7"], ["p2", "", "x"]]
    return rows


def bundle_bytes(rows: Rows, headers: dict[str, list[str]] | None = None) -> bytes:
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as archive:
        for name, header in (headers or HEADERS).items():
            text = io.StringIO()
            writer = csv.writer(text, lineterminator="\n")
            writer.writerow(header)
            writer.writerows(rows[name])
            # A fixed date, so one set of rows is always the same bytes.
            archive.writestr(zipfile.ZipInfo(f"csv/{name}.csv"), text.getvalue())
    return out.getvalue()


def use_tier(monkeypatch: pytest.MonkeyPatch, tier: synthea.Tier) -> None:
    monkeypatch.setitem(synthea.TIERS, "t", tier)


def build(folder: Path, data: bytes, out: str = "out", sha256: str | None = None) -> Path:
    bundle = folder / "bundle.zip"
    bundle.write_bytes(data)
    target = folder / out
    synthea.build_subset(bundle, sha256 or hashlib.sha256(data).hexdigest(), "t", target)
    return target


def read(out: Path, name: str) -> list[dict[str, str]]:
    with (out / f"{name}.csv").open(newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


# -- the four properties, over any small linked bundle --------------------------------------


@st.composite
def bundles(draw: st.DrawFn) -> tuple[Rows, synthea.Tier]:
    orgs = [f"o{i}" for i in range(draw(st.integers(1, 3)))]
    rows: Rows = {name: [] for name in HEADERS}
    rows["organizations"] = [[o, "n"] for o in orgs]
    providers = [f"r{i}" for i in range(draw(st.integers(1, 4)))]
    rows["providers"] = [[r, draw(st.sampled_from(orgs))] for r in providers]
    payers = [f"y{i}" for i in range(draw(st.integers(1, 3)))]
    rows["payers"] = [[y] for y in payers]
    patients = [f"p{i}" for i in range(draw(st.integers(1, 5)))]
    rows["patients"] = [[p, ""] for p in patients]
    for i in range(draw(st.integers(0, 10))):
        rows["encounters"].append(
            [
                f"e{i}",
                str(draw(st.integers(2000, 2003))),
                draw(st.sampled_from(patients)),
                draw(st.sampled_from(orgs)),
                draw(st.sampled_from(providers)),
                draw(st.sampled_from(payers)),
            ]
        )
    for name in CLINICAL:
        for _ in range(draw(st.integers(0, 5))):
            visit = draw(st.sampled_from([None, *rows["encounters"]]))
            if visit is None and name != "observations":
                continue
            row = [visit[2], visit[0]] if visit else [draw(st.sampled_from(patients)), ""]
            if name == "medications":
                row.append(draw(st.sampled_from(payers)))
            elif name in ("conditions", "observations"):
                row.append("v")
            rows[name].append(row)
    tier = synthea.Tier(
        draw(st.integers(1, len(patients))), draw(st.one_of(st.none(), st.integers(1, 3)))
    )
    return rows, tier


@settings(max_examples=60, deadline=None)
@given(bundles())
def test_any_bundle_gives_a_closed_subset_and_the_same_bytes(
    drawn: tuple[Rows, synthea.Tier],
) -> None:
    rows, tier = drawn
    data = bundle_bytes(rows)
    with tempfile.TemporaryDirectory() as name, pytest.MonkeyPatch.context() as patch:
        use_tier(patch, tier)
        out = build(Path(name), data)
        again = build(Path(name), data, "again")
        kept = {table: read(out, table) for table in HEADERS}
        assert {p.name: p.read_bytes() for p in out.iterdir()} == {
            p.name: p.read_bytes() for p in again.iterdir()
        }

    # every root is kept
    ranked = sorted(
        (row[0] for row in rows["patients"]),
        key=lambda i: hashlib.sha256((synthea.ROOT_SALT + i).encode()).digest(),
    )
    roots = set(ranked[: tier.patients])
    assert {row["Id"] for row in kept["patients"]} == roots

    # every capped child of a kept root is kept
    capped: set[str] = set()
    for patient in roots:
        mine = sorted(((e[1], e[0]) for e in rows["encounters"] if e[2] == patient), reverse=True)
        capped |= {ident for _, ident in mine[: tier.encounter_cap]}
    assert {row["Id"] for row in kept["encounters"]} == capped
    for table in CLINICAL:
        due = [r for r in rows[table] if r[0] in roots and (not r[1] or r[1] in capped)]
        assert [(r["PATIENT"], r["ENCOUNTER"]) for r in kept[table]] == [(r[0], r[1]) for r in due]

    for table, column, parent, optional in EDGES:
        present = {row["Id"] for row in kept[parent]}
        for row in kept[table]:
            # every non-null FK of every kept row points to a kept row
            assert row[column] in present or (optional and not row[column])

    for parent in PARENTS:
        named = {row[col] for table, col, to, _ in EDGES if to == parent for row in kept[table]}
        # every kept parent is referenced by a kept row
        assert {row["Id"] for row in kept[parent]} <= named


# -- the builder's own check catches each broken subset --------------------------------------


def checked(tier: synthea.Tier, table: str, *, drop: int | None = None, add: int | None = None):
    tables = synthea.load_tables(bundle_bytes(small_rows()))
    kept = synthea.select(tables, tier)
    assert synthea.check_closure(tables, kept, tier) == []
    if drop is not None:
        kept[table].remove(drop)
    if add is not None:
        kept[table].add(add)
    return synthea.check_closure(tables, kept, tier)


ALL = synthea.Tier(2, None)


@pytest.mark.parametrize(
    ("change", "says"),
    [
        ({"table": "patients", "drop": 0}, "a root patient is not kept"),
        ({"table": "encounters", "drop": 0}, "a capped encounter of a root is not kept"),
        ({"table": "conditions", "drop": 0}, "conditions: a row of a kept patient"),
        ({"table": "organizations", "add": 2}, "organizations: a kept row is named by no"),
        ({"table": "providers", "add": 2}, "providers: a kept row is named by no"),
        ({"table": "organizations", "drop": 1}, "providers.ORGANIZATION: a key points to no"),
        ({"table": "payers", "drop": 1}, "medications.PAYER: a key points to no"),
    ],
)
def test_each_broken_property_is_named(change: dict, says: str) -> None:
    assert any(says in problem for problem in checked(ALL, **change))


def test_a_broken_subset_is_not_written(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(synthea, "_add_parents", lambda tables, kept: None)
    use_tier(monkeypatch, ALL)
    with pytest.raises(synthea.SubsetRefused, match="points to no kept row"):
        build(tmp_path, bundle_bytes(small_rows()))
    assert [p.name for p in tmp_path.iterdir()] == ["bundle.zip"]


# -- cases -----------------------------------------------------------------------------------


def test_a_null_key_keeps_its_row_and_values_stay_as_they_were(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    use_tier(monkeypatch, ALL)
    out = build(tmp_path, bundle_bytes(small_rows()))
    assert [r["VALUE"] for r in read(out, "observations")] == ["a\nb", "7", "x"]
    assert [r["ENCOUNTER"] for r in read(out, "observations")] == ["", "e2", ""]
    assert [r["NAME"] for r in read(out, "organizations")] == ['Clinic, "North"', "South"]
    assert [r["DEATHDATE"] for r in read(out, "patients")] == ["", "2001-01-01"]


def test_the_cap_keeps_the_latest_encounters(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    use_tier(monkeypatch, synthea.Tier(2, 1))
    out = build(tmp_path, bundle_bytes(small_rows()))
    assert [r["Id"] for r in read(out, "encounters")] == ["e2", "e3"]
    assert [r["CODE"] for r in read(out, "conditions")] == ["c2"]
    # o2 and r2 were named only by the older encounter
    assert [r["Id"] for r in read(out, "providers")] == ["r1"]
    assert [r["Id"] for r in read(out, "organizations")] == ["o1"]


def test_the_spec_records_the_source_and_each_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    use_tier(monkeypatch, ALL)
    data = bundle_bytes(small_rows())
    out = build(tmp_path, data)
    spec = tomllib.loads((out / "subset.toml").read_text(encoding="utf-8"))
    assert (spec["tier"], spec["source"]) == ("t", synthea.SOURCE_ITEM)
    assert spec["source_sha256"] == hashlib.sha256(data).hexdigest()
    assert {f["name"] for f in spec["files"]} == {p.name for p in out.glob("*.csv")}
    assert len(spec["files"]) == len(HEADERS)
    for entry in spec["files"]:
        body = (out / entry["name"]).read_bytes()
        assert entry["sha256"] == hashlib.sha256(body).hexdigest()
        assert entry["rows"] == len(read(out, entry["name"].removesuffix(".csv")))


@pytest.mark.parametrize(
    ("data", "tier", "says"),
    [
        (
            bundle_bytes(small_rows(), HEADERS | {"payers": ["NAME"]}),
            ALL,
            "payers: column Id is missing",
        ),
        (
            bundle_bytes(small_rows(), {k: v for k, v in HEADERS.items() if k != "allergies"}),
            ALL,
            "allergies: the bundle has no such table",
        ),
        (bundle_bytes(small_rows() | {"payers": [["y1", "z"]]}), ALL, "does not match the header"),
        (bundle_bytes(small_rows()), synthea.Tier(3, None), "fewer rows than the tier takes"),
        (bundle_bytes(small_rows()), synthea.Tier(2, None, 1000), "cannot reach 1000 rows"),
    ],
    ids=["column", "table", "ragged", "roots", "target"],
)
def test_a_bundle_that_cannot_give_the_tier_is_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, data: bytes, tier: synthea.Tier, says: str
) -> None:
    use_tier(monkeypatch, tier)
    with pytest.raises(synthea.SubsetRefused, match=says):
        build(tmp_path, data)
    assert [p.name for p in tmp_path.iterdir()] == ["bundle.zip"]


def test_a_wrong_source_hash_is_refused(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    use_tier(monkeypatch, ALL)
    with pytest.raises(synthea.SubsetRefused, match="manifest hash"):
        build(tmp_path, bundle_bytes(small_rows()), sha256="0" * 64)
    assert [p.name for p in tmp_path.iterdir()] == ["bundle.zip"]


# -- the command line and the launcher -------------------------------------------------------


def command(tmp_path: Path, data: bytes, *, stored: bool = True) -> list[str]:
    manifest = tmp_path / "manifest.toml"
    manifest.write_text(
        "schema_version = 1\n[[items]]\n"
        f'id = "{synthea.SOURCE_ITEM}"\norigin = "https://example.invalid/b.zip"\n'
        f'license = "Apache-2.0"\nsha256 = "{hashlib.sha256(data).hexdigest()}"\n'
        'tier = "M"\nformat = "csv-zip"\nshapes = ["multi-table"]\nmarker_columns = []\n'
        "max_bytes = 100000\n",
        encoding="utf-8",
    )
    if stored:
        (tmp_path / "corpus" / synthea.SOURCE_ITEM).mkdir(parents=True)
        (tmp_path / "corpus" / synthea.SOURCE_ITEM / "b.zip").write_bytes(data)
    where = ["--manifest", str(manifest), "--corpus", str(tmp_path / "corpus")]
    return ["subset", "--tier", "t", "--out", str(tmp_path / "out"), *where]


def test_the_command_writes_once_and_reports_rows(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    use_tier(monkeypatch, ALL)
    argv = command(tmp_path, bundle_bytes(small_rows()))
    assert synthea.main(argv) == 0
    assert "patients 2\n" in capsys.readouterr().out
    before = {p.name: p.read_bytes() for p in (tmp_path / "out").iterdir()}
    assert synthea.main(argv) == 1
    assert "already exists" in capsys.readouterr().err
    assert {p.name: p.read_bytes() for p in (tmp_path / "out").iterdir()} == before


@pytest.mark.parametrize(
    ("headers", "stored", "says"),
    [
        (HEADERS | {"encounters": ["Id", "PATIENT"]}, True, "column ORGANIZATION is missing"),
        (HEADERS, False, "not downloaded"),
    ],
)
def test_the_command_exits_non_zero_and_writes_nothing(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    headers: dict[str, list[str]],
    stored: bool,
    says: str,
) -> None:
    use_tier(monkeypatch, ALL)
    data = bundle_bytes(small_rows(), headers)
    assert synthea.main(command(tmp_path, data, stored=stored)) == 1
    assert says in capsys.readouterr().err
    assert not (tmp_path / "out").exists()


def test_the_launcher_gives_the_same_bytes_in_two_processes(tmp_path: Path) -> None:
    rows = small_rows()
    rows["patients"] += [[f"p{i}", ""] for i in range(3, 13)]  # as many as tier t takes
    argv = command(tmp_path, bundle_bytes(rows))
    built = []
    # Two hash seeds, so an order taken from a set cannot agree by luck.
    for seed in ("1", "2"):
        argv[argv.index("--out") + 1] = str(tmp_path / seed)
        done = subprocess.run(
            [str(ROOT / "scripts/dev/qa-module.sh"), "scripts.qa.corpus.synthea", *argv],
            cwd=tmp_path,
            env=os.environ | {"PY": sys.executable, "PYTHONHASHSEED": seed},
            capture_output=True,
            text=True,
            check=False,
        )
        assert done.returncode == 0, done.stderr
        built.append({p.name: p.read_bytes() for p in (tmp_path / seed).iterdir()})
    assert built[0] == built[1]


# -- neutral codes and terms in the committed tier -------------------------------------------

CODED = {
    "encounters": synthea.Frame(
        ["Id", "CODE", "DESCRIPTION", "REASONCODE", "REASONDESCRIPTION"],
        [
            ["e1", "777", "visit", "", ""],
            ["e2", "888", "checkup", "555", "cough"],
            ["e3", "777", "visit again", "555", "cough"],
        ],
    ),
    "conditions": synthea.Frame(["CODE", "DESCRIPTION"], [["555", "cough"], ["666", "cold"]]),
    "observations": synthea.Frame(
        ["CODE", "DESCRIPTION", "VALUE", "UNITS"],
        [["12-3", "height", "17.5", "cm"], ["45-6", "smoker", "never", ""], ["12-3", "height", "", "cm"]],
    ),
}  # fmt: skip


def test_the_neutral_mapping_is_numbered_by_first_use() -> None:
    found = {name: frame.rows for name, frame in synthea.neutralise(CODED).items()}
    assert found == {
        "encounters": [
            ["e1", "90001999", "term 0001", "", ""],
            ["e2", "90002999", "term 0002", "90003999", "term 0003"],
            ["e3", "90001999", "term 0004", "90003999", "term 0003"],
        ],
        # a reason keeps its link to the condition with the same code
        "conditions": [["90003999", "term 0003"], ["90004999", "term 0005"]],
        "observations": [
            ["C0005", "term 0006", "17.5", "unit 0001"],
            ["C0006", "term 0007", "answer 0001", ""],
            ["C0005", "term 0006", "", "unit 0001"],
        ],
    }


@given(
    st.lists(
        st.tuples(st.sampled_from(["", "1", "2", "3-4"]), st.sampled_from(["", "a", "b", "c"])),
        max_size=12,
    )
)
def test_the_neutral_mapping_keeps_pairs_apart_and_nulls_null(pairs: list[tuple[str, str]]) -> None:
    source = {"conditions": synthea.Frame(["CODE", "DESCRIPTION"], [list(p) for p in pairs])}
    neutral = [tuple(row) for row in synthea.neutralise(source)["conditions"].rows]
    # one new pair for each old pair, and the other way round
    assert len(set(zip(pairs, neutral, strict=True))) == len(set(pairs)) == len(set(neutral))
    for before, after in zip(pairs, neutral, strict=True):
        assert [bool(v) for v in before] == [bool(v) for v in after]
        assert before[0].isdigit() == after[0].isdigit()


def test_only_a_neutral_tier_is_rewritten(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    data = bundle_bytes(small_rows())
    use_tier(monkeypatch, synthea.Tier(2, None, neutral=True))
    out = build(tmp_path, data)
    assert [r["CODE"] for r in read(out, "conditions")] == ["C0001", "C0002"]
    assert [r["VALUE"] for r in read(out, "observations")] == ["answer 0001", "7", "answer 0002"]
    assert {name for name, tier in TIERS_AS_SHIPPED.items() if tier.neutral} == {"t"}


def test_the_fixed_tiers() -> None:
    assert (synthea.TIERS["t"].patients, synthea.TIERS["t"].encounter_cap) == (12, 8)
    assert (synthea.TIERS["s"].patients, synthea.TIERS["s"].encounter_cap) == (8, 10)
    assert [synthea.TIERS[n].min_rows for n in ("m", "l")] == [10_000, 100_000]


# -- the folder writer the builder uses ------------------------------------------------------


def test_a_folder_is_published_private_and_never_over_an_old_one(tmp_path: Path) -> None:
    target = tmp_path / "new" / "set"
    publish_private_dir(target, {"a.csv": b"1", "b.csv": b"2"})
    assert sorted(p.name for p in target.iterdir()) == ["a.csv", "b.csv"]
    assert target.stat().st_mode & 0o077 == 0
    assert (target / "a.csv").stat().st_mode & 0o077 == 0
    empty = tmp_path / "new" / "empty"
    empty.mkdir()
    for taken in (target, empty):
        with pytest.raises(AlreadyPublished):
            publish_private_dir(taken, {"c.csv": b"3"})
    assert list(empty.iterdir()) == []
    assert sorted(p.name for p in (tmp_path / "new").iterdir()) == ["empty", "set"]


def test_a_failed_folder_leaves_nothing(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    def full(*args: object) -> None:
        raise OSError("disk full")

    monkeypatch.setattr(os, "rename", full)
    with pytest.raises(OSError, match="disk full"):
        publish_private_dir(tmp_path / "set", {"a.csv": b"1"})
    assert list(tmp_path.iterdir()) == []
    with pytest.raises(ValueError, match="must not hold a folder"):
        publish_private_dir(tmp_path / "set", {"a/b": b"1"})


def test_a_stored_subset_is_checked_against_its_source_tier_and_digests(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    use_tier(monkeypatch, synthea.Tier(2, None))
    data = bundle_bytes(small_rows())
    sha256 = hashlib.sha256(data).hexdigest()
    out = build(tmp_path, data)
    synthea.check_subset(out, sha256, "t")
    for wrong in (("0" * 64, "t"), (sha256, "s")):
        with pytest.raises(synthea.SubsetRefused, match="another source"):
            synthea.check_subset(out, *wrong)
    (out / "extra.csv").write_text("x")
    with pytest.raises(synthea.SubsetRefused, match="one file per table"):
        synthea.check_subset(out, sha256, "t")
    (out / "extra.csv").unlink()
    (out / "patients.csv").write_text("x")
    with pytest.raises(synthea.SubsetRefused, match="digests"):
        synthea.check_subset(out, sha256, "t")
    (out / synthea.SPEC_NAME).unlink()
    with pytest.raises(synthea.SubsetRefused, match="cannot be read") as caught:
        synthea.check_subset(out, sha256, "t")
    assert caught.value.__context__ is None
