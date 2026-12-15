"""AT-27: every matrix value maps to a flag or a config fragment, derived from the matrix file; a
planted unmapped value refuses the run list; every mask cell of the full run list selects a fixture
with the exact format, tier and shapes it needs; cell ids and argv are as the plan says."""

from __future__ import annotations

import json
from dataclasses import replace
from pathlib import Path

import pytest
from scripts.qa import findings
from scripts.qa.corpus import shapes
from scripts.qa.corpus.manifest import load_manifest
from scripts.qa.matrix import cells, plan

ROOT = Path(__file__).resolve().parents[3]
MATRICES = {m.name: m for m in plan.load(ROOT / "docs/qa/matrix.toml")}
ITEMS = load_manifest(findings.MANIFEST)


def entries(name: str) -> list[dict]:
    doc = json.loads(plan.to_json(MATRICES[name], plan.plan(MATRICES[name])))
    return doc["runs"]


def build(name: str, entry: dict, items=ITEMS):
    return cells.build_cell(
        name, entry, f"{name[0]}{entry['index']:016x}", items=items, corpus=Path("/corpus"),
        item_bytes=4 * cells.MIB, layout_of=lambda table: {"columns": []},
    )  # fmt: skip


@pytest.mark.parametrize("name", ["mask", "generate"])
def test_every_matrix_value_and_ignored_constraint_is_mapped(name: str) -> None:
    assert cells.unmapped(MATRICES[name]) == []
    cells.check_run_list(MATRICES[name], entries(name))


def test_a_planted_unmapped_value_refuses_the_run_list() -> None:
    mask = MATRICES["mask"]
    planted = replace(
        mask,
        parameters={**mask.parameters, "threads": (*mask.parameters["threads"], "--threads 9")},
    )
    assert cells.unmapped(planted) == ["threads=--threads 9"]
    with pytest.raises(cells.CellError):
        cells.check_run_list(planted, entries("mask"))
    bad = entries("mask")
    bad[0]["values"]["threads"] = "--threads 9"
    with pytest.raises(cells.CellError):
        cells.check_run_list(mask, bad)


def test_a_planted_unmapped_ignored_constraint_refuses() -> None:
    mask = MATRICES["mask"]
    extra = replace(mask.constraints[0], id="mask-new-ignored", kind="ignored")
    assert cells.unmapped(replace(mask, constraints=(*mask.constraints, extra))) == [
        "mask-new-ignored"
    ]


def test_every_mask_cell_selects_a_fixture_that_fits() -> None:
    runs = entries("mask")
    assert len(runs) > 20
    for entry in runs:
        values = entry["values"]
        item = cells.pick_item(values, ITEMS)
        assert (item.format, item.tier) == (values["source"], values["size_tier"])
        built = shapes.build(item.shapes[0], 30, 0)
        columns = {c.name for t in built.tables for c in t.columns}
        if values["strategy_mix"] == "text_redact on free text":
            assert "body" in columns, entry["index"]
        if values["subset"] in (cells.SUBSET_ON, cells.SUBSET_SKIP):
            assert built.fks, entry["index"]
        build("mask", entry)


def test_a_cell_with_no_fitting_item_refuses_the_run_list() -> None:
    entry = next(e for e in entries("mask") if e["values"]["subset"] == cells.SUBSET_ON)
    single_only = [i for i in ITEMS if i.shapes == ["single"] or tuple(i.shapes) == ("single",)]
    with pytest.raises(cells.CellError):
        cells.pick_item(entry["values"], single_only)


def test_tsv_has_a_fixture_at_tier_l_for_every_need() -> None:
    for subset in (cells.SUBSET_ON, "no subset block"):
        for mix in ("hash only", "text_redact on free text"):
            values = {"strategy_mix": mix, "subset": subset, "source": "tsv", "size_tier": "L"}
            assert cells.pick_item(values, ITEMS).tier == "L"


@pytest.mark.parametrize("name", ["mask", "generate"])
def test_cell_ids_are_the_matrix_name_and_three_digits(name: str) -> None:
    for entry in entries(name):
        assert build(name, entry).cell_id == f"{name}-{entry['index']:03d}"
    assert cells.cell_id("mask", 7) == "mask-007"


@pytest.mark.parametrize("name", ["mask", "generate"])
def test_no_argv_holds_a_secret_and_the_key_goes_by_environment(name: str) -> None:
    keyed = 0
    for entry in entries(name):
        spec = build(name, entry)
        secret = cells.cell_secret(spec.case)
        assert not any(secret in word for word in spec.argv)
        assert secret not in spec.config_text()
        keyed += bool(spec.env)
        assert all(v == secret for v in spec.env.values())
    assert keyed


def test_an_ignored_flag_pair_differs_only_in_the_ignored_parameter() -> None:
    entry = next(e for e in entries("mask") if e["ignored_flag_checks"])
    spec = build("mask", entry)
    assert spec.partner is not None and spec.partner.argv != spec.argv
    assert spec.partner.config == spec.config
    gone = set(spec.argv) - set(spec.partner.argv)
    assert gone and gone <= {"--threads", "1", "4", "--max-memory", "1MiB"}


def test_a_fixed_width_target_is_wide_enough_for_free_text() -> None:
    entry = next(e for e in entries("mask") if e["values"]["target_format"] == "fixed-width")
    spec = build("mask", entry)
    target = next(iter(spec.config["targets"].values()))
    longest = max(
        len(c)
        for t in shapes.build("free_text", 30, 0).tables
        for col in t.columns
        for c in map(str, col.values)
    )
    assert target["format"] == "fixed_width"
    assert all(c["width"] >= longest for c in target["layout"]["columns"])


def test_bucketize_on_a_text_source_declares_the_number_shape_the_cli_asks_for() -> None:
    """Pinned from the S4 smoke: `decoy validate config` refused a bucketize column read from
    text with `column_shape_required`, then refused a `parse_format` that lacked an `id`."""
    for source, declared in (
        ("csv", True),
        ("tsv", True),
        ("fixed-width", True),
        ("parquet", False),
    ):
        entry = next(
            e
            for e in entries("mask")
            if e["values"]["strategy_mix"] == "bucketize and truncate"
            and e["values"]["source"] == source
        )
        spec = build("mask", entry)
        column = next(
            c for t in spec.config["tables"] for c in t["columns"] if c["strategy"] == "bucketize"
        )
        assert ("logical_type" in column) is declared
        if declared:
            assert column["logical_type"] == "decimal"
            assert column["parse_format"] == {"id": "decimal/plain/v1", "precision": 12, "scale": 2}
