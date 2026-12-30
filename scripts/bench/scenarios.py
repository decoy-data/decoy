"""Frozen scenario definitions for the PERF-GUIDE benchmark (not shipped in the wheel).

Everything here is a constant, or a pure function of constants, so later benchmark numbers
compare like for like. `tests/unit/bench/test_scenarios.py` pins each value: the pipeline text
by sha256, the class table, the required checks, the expected delivered schema and the digest of
the 1k subset parent set. A change to any of them is a new benchmark, not an edit.

The fixture itself (tables, columns, markers, seed) comes from `fixtures.py`; nothing is copied
from it here. Standard library only, plus `fixtures` for the disk estimate.

One definition of "correct output" lives in this module for the guards (S3b, S3c) and the
publisher (S4): the column treatment table, the null rules, the bucket label rendering, the
`redact` replacement, the required checks per scenario and the subset parent-set digest.
"""

from __future__ import annotations

import hashlib
import math
import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from pathlib import Path

from scripts.bench import fixtures

SEED = fixtures.SEED  # the pipeline `seed` is the fixture seed
KEY_ENV = "DECOY_BENCH_MASK_KEY"  # the 64 hex character key, passed by this one variable
KEY_BYTES = 32

# --- sizes, classes, timing -----------------------------------------------------------------

SIZES: dict[str, int] = {"1k": 1_000, "1M": 1_000_000, "10M": 10_000_000, "100M": 100_000_000}
TIMED_RUNS = 5  # timed invocations per attempt, after one untimed warmup
TIMEOUT_SECONDS = 2 * 60 * 60  # question Q4, answered: recommended option A
HIGH_VARIANCE_RATIO = 1.5  # max over min wall time above this sets `high_variance`


@dataclass(frozen=True)
class MachineClass:
    """A box the page names. CPUs are logical CPUs; memory is the nominal byte count."""

    name: str
    cpus: int
    nominal_bytes: int | None  # None until a real run pins it (the Mac's `hw.memsize`, S2b)
    label: str
    host: str


CLASSES: dict[str, MachineClass] = {
    c.name: c
    for c in (
        MachineClass(
            "Small",
            4,
            16 * 2**30,
            "16 GiB",
            "Dell 5820 i9-10940X, WSL2, user scope 4 CPUs 16 GiB, swap 0",
        ),
        MachineClass(
            "Medium",
            8,
            32 * 2**30,
            "32 GiB",
            "Dell 5820 i9-10940X, WSL2, user scope 8 CPUs 32 GiB, swap 0",
        ),
        MachineClass("Laptop", 10, None, "16 GB", "Mac mini M4 (4P+6E)"),
    )
}

# --- column treatment -----------------------------------------------------------------------

# Strategy and parameters of every treated column. The pipelines below are written from the
# same facts; the test compares the two so they cannot drift apart.
FAKER_PROVIDERS: dict[str, str] = {
    "first_name": "person_first_name",
    "last_name": "person_last_name",
    "email": "person_email",
    "phone": "person_phone",
    "city": "address_city",
    "postcode": "address_zip",
}
REDACT_COLUMNS: dict[str, tuple[str, ...]] = {
    "customers": ("ssn", "street"),
    "orders": ("note",),
}
DATE_SHIFT_COLUMNS: dict[str, str] = {"birth_date": "customers", "order_date": "orders"}
DATE_SHIFT_MIN_DAYS = -30
DATE_SHIFT_MAX_DAYS = 30
BUCKET_COLUMNS: dict[str, str] = {"balance": "customers", "amount": "orders"}
BUCKET_WIDTH = 100
BUCKET_FORMAT = "lower"
PASSTHROUGH_COLUMNS: dict[str, tuple[str, ...]] = {
    "customers": ("customer_id", "status"),
    "orders": ("order_id", "customer_id", "channel"),
}
# Strategies the pipelines use, as `strategy_catalog()` names them.
STRATEGIES = ("faker", "redact", "date_shift", "bucketize")
# Generation methods the GENERATE pipeline uses, for the page's strategy list.
GENERATE_STRATEGIES = ("sequence", "faker", "categorical")

# The `redact` replacement is the engine default. A redacted column holds only this text (and
# null where the source was null).
REDACT_REPLACEMENT = "REDACTED"

# Delivered fields written non-nullable, as (table, column). The 1k run delivered every field of
# every scenario nullable, so the set is empty; the `schema` check compares nullability to it.
NOT_NULL_FIELDS: frozenset[tuple[str, str]] = frozenset()

# Source columns that carry distinct values per row. Their masked output must hold at least two
# distinct values on the joined sample, so a collapsed column (one marker-free string) fails.
VARIED_COLUMNS: tuple[str, ...] = ("email",)

# Share of non-null sampled `date_shift` rows that must differ from their source.
DATE_SHIFT_MIN_CHANGED = 0.9

# Null rule per strategy. "equal": output equals source, nulls included. "iff": the output is
# null exactly where the source is null, so an erased column fails.
NULL_RULE: dict[str, str] = {
    "passthrough": "equal",
    "faker": "iff",
    "redact": "iff",
    "date_shift": "iff",
    "bucketize": "iff",
}


def column_strategies(table: str) -> dict[str, str]:
    """Strategy of every delivered column of `table`, derived from the tables above."""
    strategies = dict.fromkeys(PASSTHROUGH_COLUMNS[table], "passthrough")
    strategies |= dict.fromkeys(REDACT_COLUMNS.get(table, ()), "redact")
    if table == "customers":  # the Faker columns exist only on `customers`
        strategies |= dict.fromkeys(FAKER_PROVIDERS, "faker")
    strategies |= {c: "date_shift" for c, owner in DATE_SHIFT_COLUMNS.items() if owner == table}
    strategies |= {c: "bucketize" for c, owner in BUCKET_COLUMNS.items() if owner == table}
    return strategies


def bucket_label(value: float) -> str:
    """The delivered label of a bucketized value: the integer lower bound as text."""
    return str(int(math.floor(value / BUCKET_WIDTH) * BUCKET_WIDTH))


# --- pipelines ------------------------------------------------------------------------------

_CUSTOMER_RULES = """\
    first_name : faker(person_first_name)
    last_name  : faker(person_last_name)
    email      : faker(person_email)
    phone      : faker(person_phone)
    city       : faker(address_city)
    postcode   : faker(address_zip)
    ssn        : redact
    street     : redact
    birth_date : date_shift(min_days: -30, max_days: 30, date_format: "%Y-%m-%d") in dates
    balance    : bucketize(width: 100, format: lower)
    keep customer_id, status
"""

_ORDER_RULES = """\
    note       : redact
    order_date : date_shift(min_days: -30, max_days: 30, date_format: "%Y-%m-%d") in dates
    amount     : bucketize(width: 100, format: lower)
    customer_id <- customers.customer_id in customer_ids orphans preserve
    keep order_id, channel
"""

_MASK_CUSTOMERS = (
    '  mask customers from parquet("@SRC@/customers.parquet") '
    'to parquet("@OUT@/customers.parquet") {\n' + _CUSTOMER_RULES + "  }\n"
)
_MASK_ORDERS = (
    '  mask orders from parquet("@SRC@/orders.parquet") '
    'to parquet("@OUT@/orders.parquet") {\n' + _ORDER_RULES + "  }\n"
)
# The ids of a large fixture run to six digits, which the scan before the run reads as medical
# record numbers. They are a key the run keeps, so the scenario confirms the column with the entry
# `decoy validate` prints, as a user would. With no detectors and no `integrity`, the statement adds
# no check after the run.
_SCAN_CONFIRMED = (
    "  scan before(regex)\n"
    "  scan after(dismissed: [{table: customers, column: customer_id, detector_id: mrn, "
    "source: regex, strategy: passthrough}])\n"
)
_SUBSET = """\
  subset {
    start customers sample 10% by customer_id
    follow customers.customer_id -> orders.customer_id downward
    allow dangling
  }
"""
_GENERATE = """\
  generate customers rows @ROWS@ to parquet("@OUT@/customers.parquet") {
    customer_id = sequence(0, step: 1, unique: true)
    first_name  = faker(first_name)
    last_name   = faker(last_name)
    email       = faker(email)
    phone       = faker(phone_number)
    ssn         = faker(ssn)
    street      = faker(street_address)
    city        = faker(city)
    postcode    = faker(postcode)
    birth_date  = faker(date_of_birth)
    balance     = faker(pyfloat, faker_kwargs: {min_value: 0, max_value: 10000, right_digits: 2})
    status      = categorical({active: 0.4, closed: 0.2, pending: 0.2, suspended: 0.1, trial: 0.1})
  }
"""


@dataclass(frozen=True)
class Scenario:
    """One benchmark flow. `body` is the `.decoy` text with `@SRC@`, `@OUT@` and `@ROWS@` slots."""

    id: str
    flow: str
    sizes: tuple[str, ...]
    tables: tuple[str, ...]  # fixture tables the run reads (none for GENERATE)
    delivered: tuple[str, ...]  # tables the run delivers
    body: str
    mode: str = "mask"  # the `decoy run --mode` value


def _pipeline(name: str, extra: str, blocks: str) -> str:
    return (
        f'decoy 1\n\npipeline {name} {{\n  seed {SEED}\n  secret ref("env:{KEY_ENV}")\n'
        f"{extra}\n{blocks}}}\n"
    )


SCENARIOS: dict[str, Scenario] = {
    s.id: s
    for s in (
        Scenario(
            "MASK",
            "customers Parquet in, Parquet out",
            ("1M", "10M", "100M"),
            ("customers",),
            ("customers",),
            _pipeline("perf_mask", "", _MASK_CUSTOMERS),
        ),
        Scenario(
            "MASK-SCAN",
            "MASK plus scan before(regex), default warn policy",
            ("1M", "10M", "100M"),
            ("customers",),
            ("customers",),
            _pipeline("perf_mask_scan", _SCAN_CONFIRMED, _MASK_CUSTOMERS),
        ),
        Scenario(
            "SUBSET-MASK",
            "sample 10% of customers, follow orders downward, mask both",
            ("1M", "10M", "100M"),
            ("customers", "orders"),
            ("customers", "orders"),
            _pipeline("perf_subset_mask", _SUBSET, _MASK_CUSTOMERS + _MASK_ORDERS),
        ),
        Scenario(
            "GENERATE",
            "N rows of the customers schema, Parquet out",
            ("1M", "10M", "100M"),
            (),
            ("customers",),
            _pipeline("perf_generate", "", _GENERATE),
            mode="generate",
        ),
        Scenario(
            "MASK-REPEAT",
            "the MASK pipeline at 1M, last on each host; repeatability only",
            ("1M",),
            ("customers",),
            ("customers",),
            _pipeline("perf_mask", "", _MASK_CUSTOMERS),
        ),
    )
}
# The jobs of the published performance table, as (scenario, size), each on every class of
# `SMALL_SET_CLASSES`. The 100M run is optional: `publish.py` marks a file published without it.
SMALL_SET: tuple[tuple[str, str], ...] = (
    ("MASK", "1M"),
    ("MASK", "10M"),
    ("MASK", "100M"),
    ("MASK-SCAN", "10M"),
    ("GENERATE", "10M"),
    ("SUBSET-MASK", "10M"),
)
SMALL_SET_CLASSES: tuple[str, ...] = ("Small", "Medium")
OPTIONAL_JOBS: frozenset[tuple[str, str]] = frozenset({("MASK", "100M")})
# The repeatability job: run last on each host and compared with the same job of `REPEAT_BASE`.
REPEAT_SCENARIO, REPEAT_BASE, REPEAT_SIZE = "MASK-REPEAT", "MASK", "1M"
# MASK-CSV (question Q5) is not defined here: it needs a CSV fixture writer and typed
# CSV guards, and the owner has not decided whether V1 keeps it.


def render_pipeline(scenario_id: str, *, src: Path, out: Path, rows: int) -> str:
    """The `.decoy` text for one run. Paths are quoted text, so they may not hold a quote."""
    for value in (str(src), str(out)):
        if '"' in value or "\\" in value or "\n" in value:
            raise ValueError("a benchmark path may not hold a quote, a backslash or a newline")
    text = SCENARIOS[scenario_id].body
    slots = {"@SRC@": str(src), "@OUT@": str(out), "@ROWS@": str(rows)}
    # One pass, so a token inside a substituted path is never rewritten again.
    return re.sub("@SRC@|@OUT@|@ROWS@", lambda m: slots[m.group(0)], text)


def pipeline_sha256(scenario_id: str) -> str:
    """Digest of the unrendered pipeline text, the one the tests pin."""
    return hashlib.sha256(SCENARIOS[scenario_id].body.encode()).hexdigest()


# --- expected output ------------------------------------------------------------------------

# Delivered Parquet schema as (name, pyarrow type string), frozen from the 1k run on the installed
# dev CLI (decoy-engine 0.28.5). `balance` and `amount` are the bucket label as text (binding B7).
_MASK_CUSTOMERS_SCHEMA = (
    ("customer_id", "int64"),
    ("first_name", "string"),
    ("last_name", "string"),
    ("email", "string"),
    ("phone", "string"),
    ("ssn", "string"),
    ("street", "string"),
    ("city", "string"),
    ("postcode", "string"),
    ("birth_date", "date32[day]"),
    ("balance", "string"),
    ("status", "string"),
)
_MASK_ORDERS_SCHEMA = (
    ("order_id", "int64"),
    ("customer_id", "int64"),
    ("order_date", "date32[day]"),
    ("amount", "string"),
    ("channel", "string"),
    ("note", "string"),
)
# GENERATE does not give the source types: `birth_date` is ISO text and `balance` stays double.
_GENERATED_CUSTOMERS_SCHEMA = (
    ("customer_id", "int64"),
    ("first_name", "string"),
    ("last_name", "string"),
    ("email", "string"),
    ("phone", "string"),
    ("ssn", "string"),
    ("street", "string"),
    ("city", "string"),
    ("postcode", "string"),
    ("birth_date", "string"),
    ("balance", "double"),
    ("status", "string"),
)
DELIVERED_SCHEMA: dict[str, dict[str, tuple[tuple[str, str], ...]]] = {
    "MASK": {"customers": _MASK_CUSTOMERS_SCHEMA},
    "MASK-REPEAT": {"customers": _MASK_CUSTOMERS_SCHEMA},
    "MASK-SCAN": {"customers": _MASK_CUSTOMERS_SCHEMA},
    "SUBSET-MASK": {"customers": _MASK_CUSTOMERS_SCHEMA, "orders": _MASK_ORDERS_SCHEMA},
    "GENERATE": {"customers": _GENERATED_CUSTOMERS_SCHEMA},
}

# GENERATE provider per generated column, from `list_generate_faker_providers()`.
GENERATE_PROVIDERS: dict[str, str] = {
    "first_name": "first_name",
    "last_name": "last_name",
    "email": "email",
    "phone": "phone_number",
    "ssn": "ssn",
    "street": "street_address",
    "city": "city",
    "postcode": "postcode",
    "birth_date": "date_of_birth",
    "balance": "pyfloat",
}

# GENERATE output domains the `generate_domains` check enforces (all frozen from the pipeline and
# the 1k run): no nulls, string length range, the birth date range as ISO text, balance range.
GENERATE_STATUSES = ("active", "closed", "pending", "suspended", "trial")
GENERATE_MAX_NULL_RATE = 0.0
GENERATE_STRING_LENGTH = (1, 64)
GENERATE_DATE_RANGE = ("1900-01-01", "2100-01-01")
GENERATE_BALANCE_RANGE = (0.0, 10000.0)

# --- required checks (the evidence-qualification contract) ----------------------------------

_MASK_CHECKS = (
    "result_doc",
    "rows",
    "schema",
    "marker_scan",
    "key_join",
    "column_predicates",
)
REQUIRED_CHECKS: dict[str, tuple[str, ...]] = {
    "MASK": _MASK_CHECKS,
    "MASK-REPEAT": _MASK_CHECKS,
    "MASK-SCAN": (*_MASK_CHECKS, "pre_scan"),
    "SUBSET-MASK": (
        "result_doc",
        "subset_rows",
        "schema",
        "marker_scan",
        "key_join",
        "column_predicates",
        "pair_set",
    ),
    "GENERATE": ("result_doc", "rows", "schema", "generate_domains"),
}

# `pre_scan` check: its id and the number of columns the regex pre-scan passes on the fixture.
# Frozen from the 1k run (PRE-SCAN-RUN C1).
PRE_SCAN_CHECK_ID = "pre_scan"
PRE_SCAN_PASSED_COUNT: int | None = 2


def pre_scan_passed_count(rows: int) -> int | None:
    """The pass count of MASK-SCAN at `rows`. The confirmed key counts as one more pass once its
    ids are long enough for the scan to flag it (four characters), so not on the 1k fixture."""
    if PRE_SCAN_PASSED_COUNT is None:
        return None
    return PRE_SCAN_PASSED_COUNT + (rows > SIZES["1k"])


# --- subset ---------------------------------------------------------------------------------

SUBSET_FRACTION = 0.1
SUBSET_P = 2305843009213693951  # 2**61 - 1, the modulus of the second power sum


def subset_parent_count(rows: int) -> int:
    """Delivered `customers` rows of SUBSET-MASK: `max(1, floor(0.1 * rows))`."""
    return max(1, math.floor(SUBSET_FRACTION * rows))


def subset_digest(customer_ids: Iterable[int]) -> str:
    """SHA-256 of the exact integers `count, min, max, sum, sum(id * id % p)`, ASCII, comma joined.

    The same definition the DuckDB check (S3c) computes on 100M rows: no spaces, no newline, and
    every figure exact. An empty set has no digest.
    """
    count = low = high = total = square = 0
    for value in customer_ids:
        value = int(value)
        if count == 0:
            low = high = value
        low, high = min(low, value), max(high, value)
        count += 1
        total += value
        square += (value * value) % SUBSET_P
    if count == 0:
        raise ValueError("an empty parent set has no digest")
    text = ",".join(str(n) for n in (count, low, high, total, square))
    return hashlib.sha256(text.encode("ascii")).hexdigest()


# Digest of the delivered `customers.customer_id` set of SUBSET-MASK on the 1k fixture
# (1,000 rows per table, both tables), frozen from the 1k run on the installed dev CLI.
SUBSET_1K_ROWS = 1_000
SUBSET_1K_DIGEST = "d6dcfb430d1150754153cb382b40c09981007331e134fc953635495a9e0cb27c"

# --- denominators and disk ------------------------------------------------------------------

_OUTPUT_BYTES_PER_ROW = {"customers": 200, "orders": 100}  # a safe over-estimate of the output
_OUTPUT_SLACK = 1.5


def denominator_rows(scenario_id: str, rows: int) -> int:
    """The row count rows/s divides by: input rows N, both tables 2N, or output rows N."""
    tables = SCENARIOS[scenario_id].tables
    return rows * len(tables) if tables else rows


def disk_budget(scenario_id: str, rows: int) -> Mapping[str, int]:
    """Bytes one attempt needs: the fixture, the output of one invocation (a fresh folder) and the
    spill space of the checks' DuckDB connection, which lives beside that output."""
    scenario = SCENARIOS[scenario_id]
    fixture = fixtures.estimate_fixture_bytes(scenario.tables, rows)
    output = sum(_OUTPUT_BYTES_PER_ROW[t] * rows for t in scenario.delivered)
    budget = int(output * _OUTPUT_SLACK)
    # Spill is bounded by what the checks scan, which is the delivered output; GENERATE has no
    # source, so it still gets the output figure.
    return {"fixture": fixture, "output": budget, "check_temp": budget}
