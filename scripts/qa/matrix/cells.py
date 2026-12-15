"""Turn one run-list entry into a pipeline config, a `decoy run` argv and the rules to check it.

`cells.py` is a table from each matrix value to a flag, an environment variable or a tag that the
builder reads (plan 4.6). The table is checked against `docs/qa/matrix.toml`, not copied from it:
`unmapped` lists every matrix value, and every `ignored` constraint, that has no entry, and
`check_run_list` refuses a run list that holds one. A matrix edit therefore cannot run half mapped.

A mask cell reads one corpus item. `pick_item` takes the first manifest item, in manifest order,
whose format and tier equal the cell's and whose shape holds what the cell needs (free text for
`text_redact`, a foreign key chain for a subset). A cell with no such item refuses the run list.
A generate cell takes no input. The argv of a cell never holds a secret: a key reaches the run
through an environment variable and the argv holds only a reference to it.
"""

from __future__ import annotations

import hashlib
import json
import posixpath
import sys
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field, replace
from pathlib import Path

if sys.version_info >= (3, 11):
    import tomllib
else:
    import tomli as tomllib

from scripts.qa.corpus import formats, shapes
from scripts.qa.corpus.manifest import Item
from scripts.qa.invariants.i1_leaks import Rule
from scripts.qa.matrix import plan
from scripts.qa.matrix.cases import cell_id

SECRET_ENV = "DECOY_QA_MASK_SECRET"
MASTER_ENV = "DECOY_MASTER_KEY"
KEY_LABEL = "qa-matrix"
CATEGORIES = ("A", "B", "C")
PIPELINE = "pipeline.yaml"
MIB = 1024 * 1024
GENERATE_ROWS = 200
# The engine's id for plain decimals written as text (`src/decoy/lang/_shapes.py`, DECIMAL_FORMAT).
DECIMAL_FORMAT = "decimal/plain/v1"
TEXT_SOURCES = frozenset({"csv", "tsv", "fixed-width"})  # numbers arrive as text
# A fixed-width target column must hold the longest corpus cell (free text runs past 100 characters).
FIXED_WIDTH = 256
# Corpus shapes that satisfy a need. A combined shape serves both, so a cell that needs both has
# a fixture in every format and tier.
FREE_TEXT = frozenset({"free_text", "parent_child_text"})
FK_CHAIN = frozenset({"parent_child", "fk_chain3", "parent_child_text"})
SUBSET_ON, SUBSET_SKIP = "config subset on", "--no-subset"
LayoutOf = Callable[[str], dict[str, object]]


class CellError(ValueError):
    """A run list is refused. The message names a parameter, a value or a cell, never data."""


@dataclass(frozen=True)
class Piece:
    """What one matrix value means: argv words, environment variables that carry the cell secret,
    and a tag the builder reads for the values that depend on the corpus item."""

    flags: tuple[str, ...] = ()
    env: tuple[str, ...] = ()
    tag: str = ""


def _p(*flags: str, env: tuple[str, ...] = (), tag: str = "") -> Piece:
    return Piece(flags, env, tag)


MASK: dict[str, dict[str, Piece]] = {
    "strategy_mix": {
        "hash only": _p(tag="hash"),
        "fpe and date_shift": _p(tag="fpe_date"),
        "faker and categorical": _p(tag="faker_cat"),
        "bucketize and truncate": _p(tag="bucket_trunc"),
        "text_redact on free text": _p(tag="text_redact"),
        "redact with vault column": _p(tag="vault_redact"),
        "passthrough mixed in": _p(tag="mixed"),
    },
    "source": {v: _p(tag=v) for v in ("csv", "tsv", "parquet", "fixed-width", "duckdb")},
    "size_tier": {v: _p(tag=v) for v in ("S", "M", "L")},
    "mask_secret": {
        "absent": _p(),
        "env: ref": _p("--mask-secret", f"env:{SECRET_ENV}", env=(SECRET_ENV,)),
    },
    "chunked": {"off": _p(), "--chunked": _p("--chunked")},
    "native": {"default": _p(), "--native": _p("--native"), "--no-native": _p("--no-native")},
    "threads": {
        "default": _p(),
        "--threads 1": _p("--threads", "1"),
        "--threads 4": _p("--threads", "4"),
    },
    "memory_budget": {"default": _p(), "--max-memory quarter of item": _p(tag="quarter")},
    "subset": {
        SUBSET_ON: _p(tag="on"),
        SUBSET_SKIP: _p("--no-subset", tag="skip"),
        "no subset block": _p(),
    },
    "post_scan": {
        "off": _p(),
        "--check-output": _p("--check-output"),
        "--check-output-enforce": _p("--check-output-enforce"),
    },
    "evidence": {"off": _p(), "--evidence-out": _p("--evidence-out", "evidence.json")},
    "vault": {"off": _p(), "--vault": _p("--vault", "vault.bin")},
    "output": {"default run folder": _p(), "--out-dir": _p("--out-dir", "out")},
    "target_format": {
        "fixed-width": _p(tag="fixed_width"),
        "csv": _p(tag="csv"),
        "parquet": _p(tag="parquet"),
    },
    "json": {"off": _p(), "--json": _p("--json")},
}
GENERATE: dict[str, dict[str, Piece]] = {
    "key": {
        "none (seeded)": _p(),
        "--master-key with --key-label": _p("--key-label", KEY_LABEL, env=(MASTER_ENV,)),
    },
    "rows": {"config size": _p(), "--rows 100": _p("--rows", "100")},
    "tables": {v: _p(tag=v) for v in ("single", "parent and child", "three-level chain")},
    "output_format": {"csv": _p(tag="csv"), "parquet": _p(tag="parquet")},
    "native": {"default": _p(), "--no-native": _p("--no-native")},
    "evidence": {"off": _p(), "--evidence-out": _p("--evidence-out", "evidence.json")},
    "json": {"off": _p(), "--json": _p("--json")},
}
PIECES = {"mask": MASK, "generate": GENERATE}
# The parameter an `ignored` constraint says the run must not depend on; the paired run resets it
# to its first value. Every `ignored` constraint of the matrix file needs an entry here.
IGNORED_PARAM = {
    "mask-chunked-ignores-max-memory": "memory_budget",
    "mask-chunked-threads-output-equal": "threads",
}


def unmapped(matrix: plan.Matrix) -> list[str]:
    """Matrix values and `ignored` constraints that have no entry in the tables above."""
    table = PIECES.get(matrix.name, {})
    gaps = [
        f"{param}={value}"
        for param, values in matrix.parameters.items()
        for value in values
        if value not in table.get(param, {})
    ]
    gaps += [c.id for c in matrix.constraints if c.kind == "ignored" and c.id not in IGNORED_PARAM]
    return gaps


def check_run_list(matrix: plan.Matrix, runs: list[Mapping[str, object]]) -> None:
    """Refuse a run list that holds a value the table does not map, or a matrix with a gap."""
    if unmapped(matrix):
        raise CellError(f"the {matrix.name} matrix has values with no mapping")
    for run in runs:
        values = run.get("values")
        if not isinstance(values, dict) or set(values) != set(matrix.parameters):
            raise CellError("a run does not name every parameter of its matrix")
        for param, value in values.items():
            if value not in PIECES[matrix.name][param]:
                raise CellError(f"{param} has a value the table does not map")


def cell_secret(case: str) -> str:
    """A throwaway 64-hex secret for one case. It protects no real data, and the same case always
    gets the same one, so a replay masks as the first run did."""
    return hashlib.sha256(b"decoy-qa-matrix-secret:" + case.encode()).hexdigest()


def needs(values: Mapping[str, str]) -> list[frozenset[str]]:
    """The shape sets a mask cell needs; the item must hold a member of each."""
    found = []
    if values["strategy_mix"] == "text_redact on free text":
        found.append(FREE_TEXT)
    if values["subset"] in (SUBSET_ON, SUBSET_SKIP):
        found.append(FK_CHAIN)
    return found


def pick_item(values: Mapping[str, str], items: list[Item]) -> Item:
    """The first generated manifest item that fits the cell, or a refusal."""
    want = needs(values)
    for item in items:
        shape, *mods = item.shapes
        if (
            item.generated
            and not mods
            and item.format == values["source"]
            and item.tier == values["size_tier"]
            and all(shape in group for group in want)
        ):
            return item
    raise CellError(f"no corpus item fits source {values['source']} and tier {values['size_tier']}")


@dataclass(frozen=True)
class CellSpec:
    """One cell, ready to run: what to write, what to run and what to check afterwards."""

    cell_id: str
    case: str
    matrix: str
    position: int
    values: Mapping[str, str]
    expect: str  # pass, refused or usage
    reason_code: str | None
    config: Mapping[str, object]
    argv: tuple[str, ...]
    env: Mapping[str, str]
    item: Item | None
    tier: str
    route: str
    group: str
    rules: Mapping[str, Mapping[str, Rule]] = field(default_factory=dict)
    foreign_keys: tuple[shapes.ForeignKey, ...] = ()
    subset: bool = False
    configured_rows: Mapping[str, int] = field(default_factory=dict)
    partner: CellSpec | None = None  # the same cell without its ignored flag, for I3

    def config_text(self) -> str:
        """JSON is YAML 1.2, so the pipeline file is written as JSON."""
        return json.dumps(self.config, indent=1, sort_keys=True)


def route_of(values: Mapping[str, str]) -> str:
    """The route label (plan 15.2.2) a cell is meant to exercise."""
    if values.get("chunked") == "--chunked":
        return "chunked"
    if values.get("native") == "--native":
        return "native"
    if values.get("memory_budget") == "--max-memory quarter of item":
        return "out-of-core"
    return {SUBSET_ON: "subset-on", SUBSET_SKIP: "subset-off"}.get(
        values.get("subset", ""), "pandas"
    )


def _key_columns(built: shapes.Built) -> dict[str, set[str]]:
    """Per table, the columns that carry a key: they pass through, so a relationship holds."""
    keys: dict[str, set[str]] = {t.name: {"id"} for t in built.tables}
    for fk in built.fks:
        keys[fk.child] |= set(fk.child_cols)
        keys[fk.parent] |= set(fk.parent_cols)
    return keys


def _column_plan(mix: str, table: str, col: shapes.Column, first_text: bool, text: bool):
    """`(strategy, extra config, I1 rule or None)` for one non-key column under one mix."""
    ns = {"namespace": f"{table}_{col.name}"}
    if mix == "hash" and col.kind == "text":
        return "hash", ns, Rule("hash")
    if mix == "fpe_date" and col.kind == "int":
        return "fpe", {**ns, "provider_config": {"charset": "digits"}}, Rule("fpe")
    if mix == "fpe_date" and col.kind == "date":
        cfg = {"min_days": -30, "max_days": 30, "date_format": "%Y-%m-%d"}
        return "date_shift", {**ns, "provider_config": cfg}, Rule("date_shift", range=30)
    if mix == "faker_cat" and col.kind == "text" and first_text:
        return "faker", {"provider": "person_first_name"}, Rule("faker")
    if mix == "faker_cat" and col.kind == "int":
        cfg = {"categories": list(CATEGORIES)}
        rule = Rule("categorical", allowed=CATEGORIES)
        return "categorical", {**ns, "provider_config": cfg}, rule
    if mix == "bucket_trunc" and col.kind == "float":
        # outputs are not enumerable; a text source needs the number's declared shape
        shape = {
            "logical_type": "decimal",
            "parse_format": {"id": DECIMAL_FORMAT, "precision": 12, "scale": 2},
        }
        return "bucketize", {"provider_config": {"width": 50}, **(shape if text else {})}, None
    if mix == "bucket_trunc" and col.kind == "text":
        return "truncate", {"provider_config": {"length": 3}}, Rule("truncate", prefix=3)
    if mix == "text_redact" and col.name == "body":
        return "text_redact", {}, Rule("text_redact")
    if mix == "vault_redact" and col.kind == "text" and first_text:
        return "redact", {**ns, "vault": True}, Rule("redact")
    if mix == "mixed" and col.kind == "text" and first_text:
        return "hash", ns, Rule("hash")
    return None


ARTIFACT_FLAGS = {"--evidence-out": "evidence", "--vault": "vault"}


# Stands for the default run folder when the cell did not create exactly one; no run can match it.
NO_RUN = "out/<pipeline>/<run-id>"


def expected(
    spec: CellSpec, run: str = ""
) -> tuple[dict[str, tuple[str, frozenset[str]]], dict[str, str]]:
    """What a successful run must leave, by full path in the work folder: each table with its
    exact column set, and each file its flags ask for with its kind. `run` is the one run folder
    the cell created (`out/<pipeline>/<run-id>`, see `decoy.cli.io._pipelines`); `--out-dir` names
    its own folder. The one allowlist the collector, the output gate and I3 all read."""
    key = "generate_columns" if spec.matrix == "generate" else "columns"
    flags = list(zip(spec.argv, spec.argv[1:]))
    folder = next((v for f, v in flags if f == "--out-dir"), run)
    tables = {
        t["name"]: (
            posixpath.join(folder, Path(spec.config["targets"][t["name"]]["path"]).name),  # type: ignore[index]
            frozenset(c["name"] for c in t[key]),
        )
        for t in spec.config["tables"]  # type: ignore[attr-defined]
    }
    return tables, {v: ARTIFACT_FLAGS[f] for f, v in flags if f in ARTIFACT_FLAGS}


def _mask_tables(mix: str, built: shapes.Built, text: bool):
    keys = _key_columns(built)
    tables, rules = [], {}
    for table in built.tables:
        first_text, columns, ruled = True, [], {}
        for col in table.columns:
            chosen = (
                None
                if col.name in keys[table.name]
                else _column_plan(mix, table.name, col, first_text, text)
            )
            if chosen is None:
                columns.append({"name": col.name, "strategy": "passthrough"})
                continue
            first_text = first_text and col.kind != "text"
            strategy, extra, rule = chosen
            columns.append({"name": col.name, "strategy": strategy, **extra})
            if rule is not None:
                ruled[col.name] = rule
        tables.append({"name": table.name, "columns": columns})
        rules[table.name] = ruled
    return tables, rules


def _layout(table: shapes.Table) -> dict[str, object]:
    cols = [
        {"name": c.name, "start": FIXED_WIDTH * i, "width": FIXED_WIDTH}
        for i, c in enumerate(table.columns)
    ]
    return {"columns": cols}


def corpus_layout(corpus: Path, item: Item) -> LayoutOf:
    """The source layout of a fixed-width table, read from the file the corpus wrote beside it."""

    def read(table: str) -> dict[str, object]:
        text = (corpus / item.id / f"{table}.layout.toml").read_text(encoding="utf-8")
        return {"columns": tomllib.loads(text)["column"]}

    return read


def _source(item: Item, table: str, corpus: Path, layout_of: LayoutOf) -> dict[str, object]:
    folder = corpus / item.id
    if item.format == "duckdb":  # the table is read through --duckdb-source; the entry names a type
        return {"type": "file", "format": "parquet", "path": str(folder / f"{table}.parquet")}
    kind = {"fixed-width": "fixed_width", "parquet": "parquet"}.get(item.format, "csv")
    entry: dict[str, object] = {
        "type": "file",
        "format": kind,
        "path": str(folder / f"{table}.{formats.EXT.get(item.format, 'csv')}"),
    }
    if kind == "csv":
        entry["has_header"] = True
    if item.format == "tsv":
        entry["delimiter"] = "\t"
    if kind == "fixed_width":
        entry["layout"] = layout_of(table)
    return entry


def _target(kind: str, table: shapes.Table) -> dict[str, object]:
    if kind == "fixed_width":
        path, extra = f"{table.name}.fwf", {"layout": _layout(table)}
    else:
        path, extra = f"{table.name}.{kind}", {}
    return {"type": "file", "format": kind, "path": path, **extra}


def _relationships(built: shapes.Built) -> list[dict[str, object]]:
    return [
        {
            "parent": {"table": fk.parent, "columns": list(fk.parent_cols)},
            "children": [{"table": fk.child, "columns": list(fk.child_cols)}],
            "orphan_policy": "remap",
            "namespace": f"fk_{fk.child}",
        }
        for fk in built.fks
    ]


def _mask_config(values: Mapping[str, str], item: Item, corpus: Path, layout_of: LayoutOf):
    built = shapes.build(item.shapes[0], 5, 0)
    tables, rules = _mask_tables(
        MASK["strategy_mix"][values["strategy_mix"]].tag, built, item.format in TEXT_SOURCES
    )
    kind = MASK["target_format"][values["target_format"]].tag
    config: dict[str, object] = {
        "version": 2,
        "global_settings": {"seed": 42},
        "sources": {t.name: _source(item, t.name, corpus, layout_of) for t in built.tables},
        "tables": tables,
        "targets": {t.name: _target(kind, t) for t in built.tables},
    }
    if built.fks:
        config["relationships"] = _relationships(built)
        if values["subset"] in (SUBSET_ON, SUBSET_SKIP):
            seed = {"table": built.fks[0].parent, "mode": "sample", "fraction": 0.25}
            seed["key_columns"] = [built.fks[0].parent_cols[0]]  # type: ignore[assignment]
            config["subset"] = {"seeds": [seed]}
    return config, rules, built


def _generate_config(values: Mapping[str, str]) -> dict[str, object]:
    depth = {"single": 1, "parent and child": 2, "three-level chain": 3}[values["tables"]]
    fmt = GENERATE["output_format"][values["output_format"]].tag
    names = ("customers", "orders", "items")[:depth]
    tables: list[dict[str, object]] = []
    for level, name in enumerate(names):
        columns: list[dict[str, object]] = [
            {"name": f"{name}_id", "type": "sequence", "start": 1, "step": 1},
            {"name": "label", "type": "categorical", "categories": list(CATEGORIES)},
        ]
        if level:
            parent = names[level - 1]
            ref = {"reference_table": parent, "reference_column": f"{parent}_id"}
            columns.append({"name": f"{parent}_id", "type": "reference", **ref})
        tables.append({"name": name, "row_count": GENERATE_ROWS, "generate_columns": columns})
    return {
        "version": 2,
        "global_settings": {"seed": 42},
        "sources": {},
        "tables": tables,
        "targets": {n: {"type": "file", "format": fmt, "path": f"{n}.{fmt}"} for n in names},
    }


def _argv_and_env(matrix: str, values: Mapping[str, str], case: str, item_bytes: int):
    argv = ["run", PIPELINE, "--mode", matrix]
    env: dict[str, str] = {}
    for param, value in values.items():
        piece = PIECES[matrix][param][value]
        argv += piece.flags
        env.update({name: cell_secret(case) for name in piece.env})
        if piece.tag == "quarter":
            argv += ["--max-memory", f"{max(1, item_bytes // 4 // MIB)}MiB"]
    return argv, env


def build_cell(
    matrix: str,
    entry: Mapping[str, object],
    case: str,
    *,
    items: list[Item] | None = None,
    corpus: Path | None = None,
    item_bytes: int = 0,
    layout_of: LayoutOf | None = None,
) -> CellSpec:
    """Build one cell from a run-list entry. A mask cell needs `items` and `corpus`."""
    values: dict[str, str] = dict(entry["values"])  # type: ignore[call-overload]
    argv, env = _argv_and_env(matrix, values, case, item_bytes)
    item, rules, fks, rows, tier = None, {}, (), {}, "S"
    if matrix == "generate":
        config = _generate_config(values)
        rows = {t["name"]: GENERATE_ROWS for t in config["tables"]}  # type: ignore[attr-defined]
    else:
        if corpus is None:
            raise CellError("a mask cell needs the corpus folder")
        item = pick_item(values, items or [])
        tier = item.tier
        config, rules, built = _mask_config(
            values, item, corpus, layout_of or corpus_layout(corpus, item)
        )
        fks = tuple(built.fks)
        if item.format == "duckdb":
            db = corpus / item.id / f"{item.id}.duckdb"
            argv += [w for t in built.tables for w in ("--duckdb-source", f"{t.name}={db}")]
    spec = CellSpec(
        cell_id=cell_id(matrix, int(entry["index"])),  # type: ignore[call-overload]
        case=case,
        matrix=matrix,
        position=int(entry["index"]),  # type: ignore[call-overload]
        values=values,
        expect=str(entry.get("expect", "pass")),
        reason_code=str(entry["reason_code"]) if "reason_code" in entry else None,
        config=config,
        argv=tuple(argv),
        env=env,
        item=item,
        tier=tier,
        route=route_of(values),
        group=matrix,
        rules=rules,
        foreign_keys=fks,
        subset=values.get("subset") == SUBSET_ON,
        configured_rows=rows,
    )
    ignored = [i for i in entry.get("ignored_flag_checks", []) if i in IGNORED_PARAM]  # type: ignore[attr-defined]
    if not ignored:
        return spec
    reset = {IGNORED_PARAM[i]: next(iter(PIECES[matrix][IGNORED_PARAM[i]])) for i in ignored}
    paired = {**entry, "values": {**values, **reset}, "ignored_flag_checks": []}
    return replace(
        spec,
        partner=build_cell(
            matrix,
            paired,
            case,
            items=items,
            corpus=corpus,
            item_bytes=item_bytes,
            layout_of=layout_of,
        ),
    )
