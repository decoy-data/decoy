"""AC4c: the other side of the V1 bar. A boundary that hides data must not make an error useless.

One bad input per command group, with no marker in it. Each output must carry the reason code or
message the row names, and must not be a bare class name or the fixed sink-miss text.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

import pytest
import yaml

from tests.e2e.f31_canary import _harness as h
from tests.e2e.f31_canary._cells import (
    _ID,
    Scenario,
    _bad_scan,
    _config,
    _subset_expr,
)
from tests.e2e.f31_canary._cells_other import _ci, _convert_yaml, _report_bad_hash
from tests.keyed_secret import secret_env

BARE_CLASS = re.compile(r"^\W*[A-Z][A-Za-z]*(Error|Exception)\W*$", re.M)
USELESS = "Operation failed."


@dataclass(frozen=True)
class Row:
    id: str
    build: Callable[[Path], Scenario]
    must_say: str  # a registry code or a phrase the message carries


def _missing_column(p: Path, verb: str, *flags: str) -> Scenario:
    cfg = _config(p, [_ID, {"name": "ghost", "strategy": "redact"}])
    return Scenario([verb, str(cfg), *flags], 1, env=secret_env())


def _subset_ghost(p: Path) -> Scenario:
    cfg = _subset_expr(p)
    doc = yaml.safe_load(cfg.read_text(encoding="utf-8"))
    doc["subset"]["seeds"] = [
        {"table": "t", "mode": "sample", "key_columns": ["ghost"], "fraction": 0.5}
    ]
    cfg.write_text(yaml.safe_dump(doc), encoding="utf-8")
    return Scenario(["subset", str(cfg), "--dry-run"], 3)


_TOKEN_COLUMN = {"name": "email", "strategy": "tokenize", "namespace": "people.email"}
_FPE_COLUMN = {"name": "email", "strategy": "fpe", "namespace": "n", "charset": "alnum"}


def _missing_key(p: Path, verb: str) -> Scenario:
    """A `--mask-secret` that names a file that does not exist."""
    (p / "masked.csv").write_text("id,email\n0,x\n", encoding="utf-8")
    flag = ["--mask-secret", f"file:{p / 'none.key'}"]
    if verb == "tokenize":
        cfg = _config(p, [_ID, _TOKEN_COLUMN], keyed=False)
        return Scenario(["tokenize", str(cfg), "--vault", "v.db", *flag], 1)
    cfg = _config(p, [_ID, _FPE_COLUMN], keyed=False)
    return Scenario(["unmask", str(cfg), "masked.csv", "-o", "out.csv", *flag], 1)


def _detokenize_missing_vault(p: Path) -> Scenario:
    """`detokenize` reads tokens back from the vault alone, so it has no key to get wrong."""
    cfg = _config(p, [_ID, _TOKEN_COLUMN])
    (p / "masked.csv").write_text("id,email\n0,x\n", encoding="utf-8")
    return Scenario(["detokenize", str(cfg), "masked.csv", "--vault", "none.db"], 1)


def _unknown_provider(p: Path) -> Scenario:
    cfg = _config(p, [_ID, {"name": "email", "strategy": "faker", "provider": "no_such_provider"}])
    return Scenario(["validate", str(cfg)], 1)


def _library_missing(p: Path) -> Scenario:
    return Scenario(["library", "show", "0" * 16], 1)


ROWS = [
    Row(
        "run-missing-column",
        lambda p: _missing_column(p, "run", "--no-native"),
        "has no rule, and the job names 'ghost', which the file does not have. Check the "
        "spelling of 'ghost'. [source_file.undeclared_column]",
    ),
    # Today's text is the code and the exception class only; the row pins the code.
    Row("subset-missing-column", _subset_ghost, "subset_unexpected_failure"),
    Row("tokenize-missing-key-file", lambda p: _missing_key(p, "tokenize"), "missing_mask_secret"),
    Row("detokenize-missing-vault", _detokenize_missing_vault, "vault_not_found"),
    Row("unmask-missing-key-file", lambda p: _missing_key(p, "unmask"), "missing_mask_secret"),
    Row(
        "scan-damaged-scan-file",
        lambda p: Scenario(["scan", "show", str(_bad_scan(p)), "email"], 1),
        "could not parse",
    ),
    Row("validate-unknown-provider", _unknown_provider, "Unknown provider"),
    Row("report-bad-hash", _report_bad_hash, "manifest_hash"),
    Row("ci-check-policy", lambda p: _ci(p, "json"), "ci.evidence_unreadable"),
    Row("convert-unknown-key", _convert_yaml, "lang.not_convertible"),
    Row("library-missing-record", _library_missing, "no record"),
]


@pytest.mark.parametrize("row", ROWS, ids=[r.id for r in ROWS])
def test_the_error_names_its_reason(row: Row, tmp_path: Path) -> None:
    root = h.make_root(tmp_path)
    scenario = row.build(root / "proj")
    run = h.run_command(scenario.argv, root, env=scenario.env)
    text = (run.stdout + run.stderr).decode("utf-8", "replace")
    # The bad-hash row is a warning on a run that succeeds; every other row refuses.
    assert run.returncode == scenario.exit, text[-400:]
    assert row.must_say in text, f"no reason in: {text[-400:]!r}"
    assert USELESS not in text
    assert not BARE_CLASS.search(text), f"a bare class name: {text[-400:]!r}"
