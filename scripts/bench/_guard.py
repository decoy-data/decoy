"""Result checks for one benchmark invocation (PERF-GUIDE S3b, S3c).

Not shipped in the wheel. `make_check(scenario_id)` returns the hook `run_invocation` calls once
per invocation, after the result is read and before `out/` is removed. It answers every id of
`REQUIRED_CHECKS[scenario_id]`. The two subset checks run in `_subset_sql`; this module only
wires them to the session. Every frozen value (schema, null rules, labels, domains) comes from `scenarios.py`.

Rules this module keeps:
- Delivered and source files are read through DuckDB with a memory limit and a spill folder under
  the invocation folder, so a 100M-row table never sits in memory. Only the key sample (at most
  10,000 rows) is pulled into Python.
- A check that raises is `False`. Nothing from the exception, a value or a path leaves this
  module, so no record or terminal line can carry a source value.
- Only this module produces `result_doc`; `_attempt` never rewrites a check result.
"""

from __future__ import annotations

import hashlib
import shutil
from collections.abc import Callable
from pathlib import Path

from scripts.bench import _attempt, _subset_sql, fixtures, scenarios
from scripts.qa.invariants import i4_rows, i5_schema

MEMORY_LIMIT = "2GB"  # DuckDB `memory_limit` for every guard query
THREADS = 2  # few threads keep the working set inside a small memory limit
SAMPLE_KEYS = 10_000
SAMPLE_SEED = scenarios.SEED
SPILL_DIR = "guard-tmp"  # under the invocation folder; removed with it
PRIMARY_KEY = {"customers": "customer_id", "orders": "order_id"}
SHA256_TAG = "sha256:"


def _q(name: str) -> str:
    return '"' + name.replace('"', '""') + '"'


def _scan(path: Path) -> str:
    return "read_parquet('" + str(path).replace("'", "''") + "')"


class _Session:
    """The files, the DuckDB connection and the facts of one invocation."""

    def __init__(
        self,
        folder: Path,
        context: _attempt.AttemptContext,
        *,
        subset_reference: str | None = None,
        calibration: bool = False,
    ) -> None:
        import duckdb

        self.folder, self.context = folder, context
        self.subset_reference, self.calibration = subset_reference, calibration
        self._subset: _subset_sql.SubsetResult | None = None
        self.scenario = scenarios.SCENARIOS[context.scenario]
        self.facts: dict[str, str] = {}
        self._spill = folder / SPILL_DIR
        self._spill.mkdir(parents=True, exist_ok=True)
        self.con = duckdb.connect(
            ":memory:",
            config={
                "memory_limit": MEMORY_LIMIT,
                "temp_directory": str(self._spill),
                "threads": THREADS,
                "preserve_insertion_order": False,
            },
        )
        self._doc: dict | None = None
        self._samples: dict[str, tuple[dict, dict]] = {}

    def close(self) -> None:
        self.con.close()
        shutil.rmtree(self._spill, ignore_errors=True)

    @property
    def doc(self) -> dict:
        if self._doc is None:
            self._doc = _attempt._read_document(self.folder / "result.json")
        return self._doc

    def delivered(self, table: str) -> Path:
        """The delivered file of `table`, resolved inside `out/` as `read_result` resolved it."""
        base = (self.folder / "out").resolve()
        by_name = {t.get("name"): t for t in self.doc.get("tables", ())}
        output = ((by_name.get(table) or {}).get("delivery") or {}).get("output")
        target = (base / str(output)).resolve()
        if not target.is_relative_to(base) or not target.is_file():
            raise FileNotFoundError(table)
        return target

    def source(self, table: str) -> Path:
        return self.context.fixture_dir / fixtures.table_file(table)

    def subset(self) -> _subset_sql.SubsetResult:
        """Both subset checks, run once. The digest goes to `facts` even when a check fails."""
        if self._subset is None:
            self._subset = _subset_sql.check_subset(
                self.con,
                rows=self.context.rows,
                source_customers=_scan(self.source("customers")),
                source_orders=_scan(self.source("orders")),
                delivered_customers=_scan(self.delivered("customers")),
                delivered_orders=_scan(self.delivered("orders")),
                reference=self.subset_reference,
                calibration=self.calibration,
            )
            if self._subset.digest is not None:
                self.facts["subset_digest"] = self._subset.digest
        return self._subset

    def one(self, sql: str) -> tuple:
        row = self.con.execute(sql).fetchone()
        assert row is not None
        return row

    def sample(self, table: str) -> tuple[dict, dict]:
        """(delivered rows, source rows) of the sampled keys, each keyed by primary key.

        Takes `min(10_000, delivered_rows)` distinct keys of the delivered table with a fixed
        seed. Raises when a delivered key repeats or a sampled key does not match exactly one
        source row.
        """
        if table in self._samples:
            return self._samples[table]
        key = _q(PRIMARY_KEY[table])
        delivered, source = _scan(self.delivered(table)), _scan(self.source(table))
        total, unique = self.one(f"SELECT count(*), count(DISTINCT {key}) FROM {delivered}")
        if total != unique or total == 0:
            raise ValueError("delivered keys")
        wanted = min(SAMPLE_KEYS, total)
        self.con.execute(
            f"CREATE TEMP TABLE keys_{table} AS SELECT {key} AS k FROM {delivered} "
            f"USING SAMPLE reservoir({wanted} ROWS) REPEATABLE ({SAMPLE_SEED})"
        )
        rows = []
        for side in (delivered, source):
            cursor = self.con.execute(
                f"SELECT t.* FROM {side} t JOIN keys_{table} q ON t.{key} = q.k LIMIT {wanted + 1}"
            )
            matches = cursor.fetchall()
            if len(matches) != wanted:
                raise ValueError("sampled key match")
            names = [column[0] for column in cursor.description]
            by_key = {
                row[names.index(PRIMARY_KEY[table])]: dict(zip(names, row)) for row in matches
            }
            if len(by_key) != wanted:
                raise ValueError("sampled key match")
            rows.append(by_key)
        self._samples[table] = (rows[0], rows[1])
        return self._samples[table]


Check = Callable[[_Session], bool]


# --- result and counts --------------------------------------------------------------------------


def _rendered_digest(pipeline: Path) -> str:
    return SHA256_TAG + hashlib.sha256(pipeline.read_bytes()).hexdigest()


def result_doc(s: _Session) -> bool:
    doc, context = s.doc, s.context
    invocation_id = doc.get("invocation_id")
    if not isinstance(invocation_id, str) or not invocation_id:
        return False
    if invocation_id in context.seen_ids:
        return False
    producer = doc.get("producer") or {}
    if context.identity and not context.identity(
        str(producer.get("cli_version")), str(producer.get("engine_version"))
    ):
        return False
    expected = _rendered_digest(context.pipeline)
    if (doc.get("config") or {}).get("file_sha256") != expected:
        return False
    s.facts["config_sha256"] = expected.removeprefix(SHA256_TAG)
    return True


def _rows_out(s: _Session, table: str) -> int:
    return s.one(f"SELECT count(*) FROM {_scan(s.delivered(table))}")[0]


def rows(s: _Session) -> bool:
    for table in s.scenario.delivered:
        found = _rows_out(s, table)
        if s.scenario.mode == "generate":
            problems = i4_rows.check_generate(table, found, s.context.rows)
        else:
            problems = i4_rows.check_mask(table, s.context.rows, found, 0, 0)
        if problems:
            return False
    return True


def schema(s: _Session) -> bool:
    import pyarrow.parquet as pq

    for table in s.scenario.delivered:
        actual = pq.read_schema(s.delivered(table))
        pairs = [(field.name, str(field.type)) for field in actual]
        expected = scenarios.DELIVERED_SCHEMA[s.context.scenario][table]
        if i5_schema.check_schema(table, expected, pairs):
            return False
        for field in actual:
            if field.nullable != ((table, field.name) not in scenarios.NOT_NULL_FIELDS):
                return False
    return True


# --- mask checks --------------------------------------------------------------------------------


def marker_scan(s: _Session) -> bool:
    import pyarrow as pa
    import pyarrow.parquet as pq

    for table in s.scenario.delivered:
        path = s.delivered(table)
        texts = [f.name for f in pq.read_schema(path) if pa.types.is_string(f.type)]
        if not texts:
            continue
        hit = " OR ".join(f"contains({_q(name)}, '{fixtures.MARKER}')" for name in texts)
        if s.con.execute(f"SELECT 1 FROM {_scan(path)} WHERE {hit} LIMIT 1").fetchone():
            return False
    return True


def key_join(s: _Session) -> bool:
    for table in s.scenario.delivered:
        s.sample(table)
    return True


def _null_ok(rule: str, out: object, src: object) -> bool:
    """`equal`: output equals source, nulls included. `iff`: null exactly where the source is."""
    if rule == "equal":
        return out == src
    return (out is None) == (src is None)


def _column_ok(strategy: str, column: str, got: dict, want: dict) -> bool:
    """One strategy predicate over the joined sample of one column."""
    rule = scenarios.NULL_RULE[strategy]
    changed = present = 0
    seen: set = set()
    for key, row in got.items():
        out, src = row[column], want[key][column]
        if not _null_ok(rule, out, src):
            return False
        if out is None:
            continue
        present += 1
        seen.add(out)
        if strategy == "redact" and out != scenarios.REDACT_REPLACEMENT:
            return False
        if strategy == "bucketize" and out != scenarios.bucket_label(src):
            return False
        if strategy == "date_shift":
            days = (out - src).days
            if not scenarios.DATE_SHIFT_MIN_DAYS <= days <= scenarios.DATE_SHIFT_MAX_DAYS:
                return False
            changed += days != 0
    if strategy == "date_shift" and changed < scenarios.DATE_SHIFT_MIN_CHANGED * present:
        return False
    return not (column in scenarios.VARIED_COLUMNS and present >= 2 and len(seen) < 2)


def column_predicates(s: _Session) -> bool:
    for table in s.scenario.delivered:
        got, want = s.sample(table)
        strategies = scenarios.column_strategies(table)
        if set(next(iter(got.values()))) != set(strategies):
            return False
        if not all(_column_ok(kind, name, got, want) for name, kind in strategies.items()):
            return False
    return True


def _scan_policy(program: str) -> object:
    from decoy.lang import lower_text

    return lower_text(program).config.get("pre_scan")


def pre_scan(s: _Session) -> bool:
    # Every mask run carries this check, so the result alone does not show that the program asked
    # for the scan. `result_doc` ties the result to the program file.
    asked = _scan_policy(s.context.pipeline.read_text(encoding="utf-8"))
    if asked is None or asked != _scan_policy(s.scenario.body):
        return False
    expected = scenarios.pre_scan_passed_count(s.context.rows)
    found = {c.get("id"): c for c in s.doc.get("checks", ())}.get(scenarios.PRE_SCAN_CHECK_ID)
    if expected is None or found is None:
        return False
    return found.get("status") == "passed" and (found.get("counts") or {}).get("pass") == expected


# --- subset -------------------------------------------------------------------------------------


def subset_rows(s: _Session) -> bool:
    # A missing reference is False here too: `_reference_ok` has nothing to equal.
    return s.subset().subset_rows


def pair_set(s: _Session) -> bool:
    return s.subset().pair_set


# --- generate -----------------------------------------------------------------------------------


def generate_domains(s: _Session) -> bool:
    import pyarrow as pa
    import pyarrow.parquet as pq

    path = s.delivered("customers")
    source = _scan(path)
    total = _rows_out(s, "customers")
    low, high = scenarios.GENERATE_STRING_LENGTH
    for field in pq.read_schema(path):
        name = _q(field.name)
        (nulls,) = s.one(f"SELECT count(*) - count({name}) FROM {source}")
        if total == 0 or nulls > scenarios.GENERATE_MAX_NULL_RATE * total:
            return False
        if pa.types.is_string(field.type):
            short, long_ = s.one(f"SELECT min(length({name})), max(length({name})) FROM {source}")
            if short < low or long_ > high:
                return False
    (unique,) = s.one(f"SELECT count(DISTINCT customer_id) FROM {source}")
    allowed = scenarios.GENERATE_STATUSES
    placeholders = ", ".join("?" for _ in allowed)
    invalid_status = s.con.execute(
        f"SELECT 1 FROM {source} WHERE status NOT IN ({placeholders}) LIMIT 1",
        allowed,
    ).fetchone()
    first, last = scenarios.GENERATE_DATE_RANGE
    (dates,) = s.one(
        f"SELECT count(*) FROM {source} WHERE try_cast(birth_date AS DATE) "
        f"BETWEEN DATE '{first}' AND DATE '{last}'"
    )
    floor, ceiling = scenarios.GENERATE_BALANCE_RANGE
    (balances,) = s.one(
        f"SELECT count(*) FROM {source} WHERE isfinite(balance) "
        f"AND balance BETWEEN {floor} AND {ceiling}"
    )
    return unique == total and invalid_status is None and dates == total and balances == total


CHECKS: dict[str, Check] = {
    "result_doc": result_doc,
    "rows": rows,
    "schema": schema,
    "marker_scan": marker_scan,
    "key_join": key_join,
    "column_predicates": column_predicates,
    "pre_scan": pre_scan,
    "generate_domains": generate_domains,
    "subset_rows": subset_rows,
    "pair_set": pair_set,
}


class ScenarioGuard:
    """The hook of one attempt. Calling it runs every owned check of the scenario once."""

    def __init__(
        self, scenario_id: str, *, subset_reference: str | None, calibration: bool
    ) -> None:
        self.scenario_id = scenario_id
        self.subset_reference = subset_reference
        self.calibration = calibration
        self.owned = tuple(c for c in scenarios.REQUIRED_CHECKS[scenario_id] if c in CHECKS)

    def __call__(self, folder: Path, context: _attempt.AttemptContext) -> _attempt.GuardOutcome:
        try:
            session = _Session(
                folder,
                context,
                subset_reference=self.subset_reference,
                calibration=self.calibration,
            )
        except Exception:
            return _attempt.GuardOutcome(dict.fromkeys(self.owned, False))
        try:
            results = {name: self._run(name, session) for name in self.owned}
            return _attempt.GuardOutcome(results, dict(session.facts))
        finally:
            session.close()

    @staticmethod
    def _run(name: str, session: _Session) -> bool:
        try:
            return CHECKS[name](session) is True
        except Exception:  # fixed text only: the message may hold a source value
            return False


def make_check(
    scenario_id: str, *, subset_reference: str | None = None, calibration: bool = False
) -> ScenarioGuard:
    """One checker per attempt.

    `subset_reference` is the frozen parent-set digest of SUBSET-MASK; without it (and without
    `calibration`) `subset_rows` is False. `calibration` is for `calibrate.py` only: it skips the
    reference equality and nothing else. Other scenarios ignore both.
    """
    return ScenarioGuard(scenario_id, subset_reference=subset_reference, calibration=calibration)
