"""The cell table of the F31 canary: one scenario per command and failure, in human and JSON mode.

A scenario writes its inputs into the project folder, names the argv, and says what outcome
proves the command reached the failure (exit code and, where the output has one, the code).
Rules that hold for every scenario: no network, no raw debug flags, and every rule that is not
the subject sets ``deterministic`` or uses ``redact``, ``truncate`` or ``passthrough``.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

import yaml

from tests.csv_sources import csv_source
from tests.e2e.f31_canary._harness import MARKERS
from tests.keyed_secret import TEST_MASK_SECRET_REF, secret_env
from tests.scan_docs import scan_set_doc

CELL, CFG, EXPR, PW, SECRET = (MARKERS[k] for k in ("CELL", "CFG", "EXPR", "PW", "SECRET"))


@dataclass
class Scenario:
    argv: list[str]
    exit: int
    code: str | None = (
        None  # in the output of both modes; in human mode only if `code_human` is unset
    )
    code_human: str | None = None  # the human-mode text, where the human output names no code
    env: dict[str, str] = field(default_factory=dict)
    listener: bool = False  # the cell needs the loopback TLS listener


@dataclass(frozen=True)
class Cell:
    id: str
    command: str  # the user-facing path as `tables.toml` names it
    build: Callable[[Path, int], Scenario]  # (project folder, listener port)
    json_ok: bool = True  # also run with --json
    needs_native: bool = False  # skipped on a lane where `decoy_engine_native` cannot be imported


def _csv(p: Path, name: str, rows: list[dict[str, str]]) -> Path:
    path = p / name
    cols = list(rows[0])
    path.write_text(
        ",".join(cols) + "\n" + "".join(",".join(r[c] for c in cols) + "\n" for r in rows),
        encoding="utf-8",
    )
    return path


def _marker_rows(col: str = "email") -> list[dict[str, str]]:
    return [{"id": str(n), col: f"{CELL}_{n}@example.com"} for n in range(3)]


def _config(
    p: Path,
    columns: list[dict],
    rows: list[dict[str, str]] | None = None,
    global_settings: dict | None = None,
    extra: dict | None = None,
    keyed: bool = True,
) -> Path:
    src = _csv(p, "in.csv", rows or _marker_rows())
    cfg = {
        "version": 2,
        "global_settings": {"seed": 42}
        | ({"mask_secret_ref": TEST_MASK_SECRET_REF} if keyed else {})
        | (global_settings or {}),
        "sources": {"t": csv_source(src)},
        "tables": [{"name": "t", "columns": columns}],
        "targets": {"t": {"type": "file", "format": "csv", "path": "masked.csv"}},
    } | (extra or {})
    path = p / "pipeline.yaml"
    path.write_text(yaml.safe_dump(cfg), encoding="utf-8")
    return path


_ID = {"name": "id", "strategy": "passthrough"}
# A date rule over text: the source cells cannot be read as dates, so the job fails on the cast.
_DATE = {
    "name": "email",
    "strategy": "date_shift",
    "namespace": "d",
    "provider_config": {"date_format": "%Y-%m-%d", "max_days": 5},
}
_REDACT = {"name": "email", "strategy": "redact"}


CAST_CODE = "RowErrorsFailedError"  # the run error text names the exception type, no code member


# A run's cast refusal. The JSON `reason.code` is the registry code; the human line carries only
# the registry summary of that code (typed text since F31 AC1b), so each mode pins its own.
RUN_CAST_CODE = "row_errors_failed"
# The human line names the column and the strategy; "holds" and "hold" share this end.
RUN_CAST_HUMAN = "a value that `date_shift` cannot use."


def _cast(p: Path, *flags: str, exit: int = 3) -> Scenario:
    return Scenario(
        ["run", str(_config(p, [_ID, _DATE])), *flags],
        exit,
        RUN_CAST_CODE,
        RUN_CAST_HUMAN,
        env=secret_env(),
    )


def _cfg_default(p: Path) -> Path:
    """A rule whose provider name is a config literal the compile step refuses."""
    return _config(p, [_ID, {"name": "email", "strategy": "faker", "provider": CFG}])


def _notify(p: Path, port: int) -> Scenario:
    cfg = _config(p, [_ID, _DATE])
    # A password in the userinfo never reaches a listener (urllib takes it as part of the host), so
    # the marker rides in the path of both URLs, where Slack and webhook tokens sit in practice.
    hook = f"https://127.0.0.1:{port}/hook/{PW}"
    slack = f"https://127.0.0.1:{port}/slack/{PW}"
    return Scenario(
        [
            "run",
            str(cfg),
            "--no-native",
            "--notify",
            f"webhook:{hook}",
            "--notify",
            f"slack:{slack}",
            "--notify-on",
            "always",
        ],
        3,
        RUN_CAST_CODE,  # the job's own failure, not the delivery's
        RUN_CAST_HUMAN,
        env=secret_env(),
        listener=True,
    )


SHORT_KEY = SECRET.encode().hex()  # valid hex, 28 bytes: short enough for `weak_mask_secret`


def _weak_secret(p: Path) -> Scenario:
    cfg = _config(p, [_ID, {"name": "email", "strategy": "hash", "namespace": "n"}], keyed=False)
    return Scenario(
        ["run", str(cfg), "--no-native", "--mask-secret", "env:F31_CANARY_WEAK"],
        1,
        "weak_mask_secret",
        env={"F31_CANARY_WEAK": SHORT_KEY},
    )


def _duckdb_flag(p: Path, value: str, reason: str) -> Scenario:
    """`reason` is the refusal's own fixed text, so a cell fails if another check answers."""
    cfg = _config(p, [_ID], keyed=False)
    return Scenario(["run", str(cfg), "--no-native", "--duckdb-source", value], 1, reason)


def _subset_expr(p: Path) -> Path:
    pq = p / "t.parquet"
    import polars as pl

    pl.DataFrame({"id": [1, 2, 3]}).write_parquet(pq)
    cfg = {
        "version": 2,
        "global_settings": {"seed": 7},
        "sources": {"t": {"type": "file", "format": "parquet", "path": str(pq)}},
        "tables": [{"name": "t", "columns": [_ID]}],
        "targets": {"t": {"type": "file", "format": "parquet", "path": "out.parquet"}},
        "subset": {
            "seeds": [
                {
                    "table": "t",
                    "mode": "filter",
                    "predicates": [{"column": "id", "op": EXPR, "value": EXPR}],
                }
            ]
        },
    }
    path = p / "pipeline.yaml"
    path.write_text(yaml.safe_dump(cfg), encoding="utf-8")
    return path


def _preflight_unreadable(p: Path) -> Path:
    """The source path is a folder named with a config literal: it is not a regular file."""
    (p / CFG).mkdir()
    cfg = _config(p, [_ID, _REDACT])
    doc = yaml.safe_load(cfg.read_text(encoding="utf-8"))
    doc["sources"]["t"]["path"] = str(p / CFG)
    cfg.write_text(yaml.safe_dump(doc), encoding="utf-8")
    return cfg


def _scan_file(p: Path, name: str = "scan.json", extra: str = "") -> Path:
    """A valid saved scan that carries planted text where an older scan held values.

    The fields hold `top_values` and `sentinel_values` with a source cell, and the descriptor holds
    a locator with a password. A command that reads the scan must print none of it."""
    doc = scan_set_doc(
        [{"name": "email", "pii_score": 0.7, "detector_hits": ["email"]}], table="sample"
    )
    table = doc["tables"][0]
    table["fields"][0]["top_values"] = [{"value": CELL + extra, "count": 2}]
    table["fields"][0]["sentinel_values"] = [CELL + extra]
    table["descriptor"] = {"type": "file", "format": "csv", "path": f"s3://user:{PW}@bucket/x.csv"}
    path = p / name
    path.write_text(json.dumps(doc), encoding="utf-8")
    return path


def _csv_source(p: Path) -> Path:
    return _csv(p, "src.csv", _marker_rows())


def _fit_redacted(p: Path) -> Scenario:
    """The default fit: the categorical column's values are withheld, so no cell is in the file."""
    src = _csv(p, "src.csv", [{"id": str(n), "state": f"{CELL}_{n % 2}"} for n in range(6)])
    return Scenario(["fit", "--has-header", str(src), "--output", "snap.json"], 0)


def _fit_values(p: Path) -> Scenario:
    """`--include-values` writes the source's top values into the file: the one place a cell shows."""
    src = _csv(p, "src.csv", [{"id": str(n), "state": f"{CELL}_{n % 2}"} for n in range(6)])
    return Scenario(
        ["fit", "--has-header", str(src), "--output", "snap.json", "--include-values"], 0
    )


def _passthrough(p: Path) -> Scenario:
    """A run that copies source cells to its target: the file is data on purpose."""
    cfg = _config(p, [_ID, {"name": "email", "strategy": "passthrough"}])
    return Scenario(["run", str(cfg), "--no-native", "--out-dir", "fixed_out"], 0, env=secret_env())


def _tokenize_ok(p: Path) -> Scenario:
    return Scenario(["tokenize", str(_token_cfg(p)), "--vault", "v.db"], 0, env=secret_env())


def _scan_saved(p: Path) -> Scenario:
    return Scenario(["scan", str(_csv_source(p)), "--has-header", "--output", "scan.json"], 0)


def _token_cfg(p: Path) -> Path:
    return _config(
        p,
        [_ID, {"name": "email", "strategy": "tokenize", "namespace": "people.email"}],
    )


def _tokenize_fail(p: Path) -> Scenario:
    cfg = _config(p, [_ID, {"name": "ghost", "strategy": "tokenize", "namespace": "people.ghost"}])
    return Scenario(
        ["tokenize", str(cfg), "--vault", "v.db"],
        1,
        "source_file.undeclared_column",
        env=secret_env(),
    )


def _detokenize_wrong_vault(p: Path) -> Scenario:
    cfg = _token_cfg(p)
    (p / "tokenized.csv").write_text("id,email\n0," + CELL + "\n", encoding="utf-8")
    (p / "v.db").write_bytes(b"not a vault " + CELL.encode())
    return Scenario(
        ["detokenize", str(cfg), "tokenized.csv", "--vault", "v.db"],
        1,
        "vault_not_a_token_vault",
        env=secret_env(),
    )


def _tokenize_cast(p: Path) -> Scenario:
    """A valid key and a date rule over text cells: the job fails while it holds the cells."""
    rows = [{"id": str(n), "email": f"{CELL}_{n}@x.com", "born": f"{CELL}_{n}"} for n in range(3)]
    cfg = _config(
        p,
        [
            _ID,
            {"name": "email", "strategy": "tokenize", "namespace": "people.email"},
            {**_DATE, "name": "born"},
        ],
        rows=rows,
    )
    return Scenario(["tokenize", str(cfg), "--vault", "v.db"], 3, CAST_CODE, env=secret_env())


# `unmask` refuses a column that `run` would refuse, so the option sits where `run` reads it.
_FPE_EMAIL = {
    "name": "email",
    "strategy": "fpe",
    "namespace": "n",
    "provider_config": {"charset": "alnum"},
}


def _unmask_charset(p: Path) -> Scenario:
    """A valid key and a masked cell outside the fpe charset (`_` is not alphanumeric)."""
    cfg = _config(p, [_ID, _FPE_EMAIL])
    (p / "masked.csv").write_text(f"id,email\n0,{CELL}\n1,{CELL}b\n", encoding="utf-8")
    return Scenario(
        ["unmask", str(cfg), "masked.csv", "-o", "out.csv"],
        3,
        "FpeUnencryptableError",
        env=secret_env(),
    )


PW_URL = f"https://u:{PW}@example.invalid"  # a credential-shaped literal the engine quotes back


def _tokenize_compile(p: Path, provider: str, code: str) -> Scenario:
    """A faker rule whose provider is a literal the run refuses: a password URL where names come
    in, any other unknown one at the compile step."""
    cfg = _config(
        p,
        [
            {"name": "id", "strategy": "faker", "provider": provider},
            {"name": "email", "strategy": "tokenize", "namespace": "people.email"},
        ],
    )
    return Scenario(["tokenize", str(cfg), "--vault", "v.db"], 1, code, env=secret_env())


def _unmask_scenario(p: Path, code: str, settings: dict, **column: object) -> Scenario:
    cfg = _config(
        p,
        [_ID, {**_FPE_EMAIL, **column}],
        global_settings=settings,
    )
    (p / "masked.csv").write_text(f"id,email\n0,{CELL}\n1,{CELL}b\n", encoding="utf-8")
    return Scenario(["unmask", str(cfg), "masked.csv", "-o", "out.csv"], 1, code, env=secret_env())


def _unmask_fail(p: Path) -> Scenario:
    cfg = _config(
        p,
        [_ID, {"name": "email", "strategy": "fpe", "namespace": "n", "charset": "alnum"}],
        keyed=False,
    )
    (p / "masked.csv").write_text("id,email\n0," + CELL + "\n", encoding="utf-8")
    return Scenario(
        ["unmask", str(cfg), "masked.csv", "-o", "out.csv", "--mask-secret", "env:F31_CANARY_WEAK"],
        1,
        "weak_mask_secret",
        env={"F31_CANARY_WEAK": SHORT_KEY},
    )


def _demo_seeded(p: Path) -> Scenario:
    """`demo` reads no user data: it writes its own sample and overwrites the files it owns.

    The folder starts with those files full of source cells. A demo that read them back instead of
    rewriting them would show a cell in an output it changed."""
    folder = p / "demo"
    folder.mkdir()
    for name in ("customers.csv", "customers_masked.csv", "pipeline.yaml", "scan.json"):
        (folder / name).write_text(f"{CELL}\n", encoding="utf-8")
    return Scenario(["demo", "--dir", str(folder)], 0)


def _preflight_unprofilable(p: Path) -> Path:
    """A parquet source that exists and opens but cannot be parsed, and holds source cells."""
    (p / "bad.parquet").write_text("".join(f"{CELL}_{n}\n" for n in range(20)), encoding="utf-8")
    cfg = _config(p, [_ID, _REDACT])
    doc = yaml.safe_load(cfg.read_text(encoding="utf-8"))
    doc["sources"]["t"] = {"type": "file", "format": "parquet", "path": str(p / "bad.parquet")}
    cfg.write_text(yaml.safe_dump(doc), encoding="utf-8")
    return cfg


def _bad_scan(p: Path) -> Path:
    path = p / "bad.json"
    path.write_text('{"scan_schema": "scan-set/v1", "x": "' + CELL + '"', encoding="utf-8")
    return path


CELLS: list[Cell] = [
    Cell("run-cast-python", "run", lambda p, _: _cast(p, "--no-native")),
    Cell("run-cast-chunked", "run", lambda p, _: _cast(p, "--no-native", "--chunked")),
    Cell("run-passthrough-target", "run", lambda p, _: _passthrough(p)),
    Cell(
        "run-compile-config-default",
        "run",
        lambda p, _: Scenario(["run", str(_cfg_default(p)), "--no-native"], 1),
    ),
    Cell("run-notify", "run", _notify),
    Cell(
        "run-duckdb-flag-url",
        "run",
        lambda p, _: _duckdb_flag(
            p, f"https://user:{PW}@host.example/data.duckdb", "expected TABLE=DB_PATH"
        ),
    ),
    Cell(
        "run-duckdb-flag-empty-path",
        "run",
        lambda p, _: _duckdb_flag(p, f"{PW}=", "the DB_PATH is empty"),
    ),
    Cell(
        "run-duckdb-flag-undeclared",
        "run",
        lambda p, _: _duckdb_flag(p, f"{PW}=x.duckdb", "is not in the pipeline"),
    ),
    Cell(
        "run-duckdb-flag-url-table",
        "run",
        lambda p, _: _duckdb_flag(
            p, f"s3://user:{PW}@host.example/b=data.duckdb", "not a simple identifier"
        ),
    ),
    Cell("run-weak-secret", "run", lambda p, _: _weak_secret(p)),
    Cell(
        "subset-expression",
        "subset",
        lambda p, _: Scenario(["subset", str(_subset_expr(p)), "--dry-run"], 1, "literal_error"),
    ),
    Cell("demo-seeded-folder", "demo", lambda p, _: _demo_seeded(p)),
    Cell(
        "validate-compile-config-default",
        "validate",
        lambda p, _: Scenario(["validate", str(_cfg_default(p))], 1),
    ),
    Cell(
        "validate-gate-compile-config-default",
        "validate _gate",
        lambda p, _: Scenario(["validate", "_gate", str(_cfg_default(p))], 1),
        json_ok=False,
    ),
    Cell(
        "validate-config-cfg",
        "validate config",
        lambda p, _: Scenario(
            ["validate", "config", str(_config(p, [_ID, _REDACT], global_settings={"seed": CFG}))],
            1,
            "int_parsing",
        ),
    ),
    Cell(
        "validate-compile-config-default-sub",
        "validate compile",
        lambda p, _: Scenario(["validate", "compile", str(_cfg_default(p))], 1),
    ),
    Cell(
        "validate-preflight-unreadable",
        "validate preflight",
        lambda p, _: Scenario(["validate", "preflight", str(_preflight_unreadable(p))], 1),
    ),
    Cell(
        "scan-cells",
        "scan",
        lambda p, _: Scenario(["scan", str(_csv_source(p)), "--has-header"], 0),
    ),
    Cell(
        "scan-scan-cells",
        "scan _scan",
        lambda p, _: Scenario(["scan", "_scan", str(_csv_source(p)), "--has-header"], 0),
        json_ok=False,
    ),
    Cell(
        "scan-fields",
        "scan fields",
        lambda p, _: Scenario(["scan", "fields", str(_scan_file(p))], 0),
    ),
    Cell(
        "scan-show-damaged",
        "scan show",
        lambda p, _: Scenario(["scan", "show", str(_bad_scan(p)), "email"], 1, "could not parse"),
    ),
    Cell(
        "scan-diff-damaged",
        "scan diff",
        lambda p, _: Scenario(
            ["scan", "diff", str(_scan_file(p)), str(_bad_scan(p))], 1, "could not parse"
        ),
    ),
    Cell(
        "scan-diff-planted",
        "scan diff",
        lambda p, _: Scenario(
            ["scan", "diff", str(_scan_file(p)), str(_scan_file(p, "new.json", "_b"))], 0
        ),
    ),
    Cell(
        "scan-show-planted",
        "scan show",
        lambda p, _: Scenario(["scan", "show", str(_scan_file(p)), "email"], 0),
    ),
    Cell(
        "validate-preflight-unprofilable",
        "validate preflight",
        lambda p, _: Scenario(
            ["validate", "preflight", str(_preflight_unprofilable(p))],
            1,
            "source not parsed",
        ),
    ),
    Cell("fit-flagged-redacted", "fit", lambda p, _: _fit_redacted(p)),
    Cell("fit-include-values", "fit", lambda p, _: _fit_values(p)),
    Cell("scan-saved", "scan", lambda p, _: _scan_saved(p)),
    Cell("tokenize-roundtrip", "tokenize", lambda p, _: _tokenize_ok(p)),
    Cell(
        "tokenize-compile-config-default",
        "tokenize",
        lambda p, _: _tokenize_compile(p, PW_URL, "name_holds_password"),
    ),
    Cell(
        "tokenize-compile-config-literal",
        "tokenize",
        lambda p, _: _tokenize_compile(p, CFG, "unknown_provider"),
    ),
    Cell(
        "unmask-compile-config-default",
        "unmask",
        lambda p, _: _unmask_scenario(p, "seed_not_numeric", {"seed": PW_URL}),
    ),
    Cell(
        "unmask-execution-config-default",
        "unmask",
        lambda p, _: _unmask_scenario(
            p,
            "fpe.checksum_unsupported",
            {},
            provider_config={"charset": "alnum", "checksum": PW_URL},
        ),
    ),
    Cell("tokenize-cast-failure", "tokenize", lambda p, _: _tokenize_cast(p)),
    Cell("unmask-charset-failure", "unmask", lambda p, _: _unmask_charset(p)),
    Cell("tokenize-missing-column", "tokenize", lambda p, _: _tokenize_fail(p)),
    Cell("detokenize-bad-vault", "detokenize", lambda p, _: _detokenize_wrong_vault(p)),
    Cell("unmask-weak-key", "unmask", lambda p, _: _unmask_fail(p)),
]
