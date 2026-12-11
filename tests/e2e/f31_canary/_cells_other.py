"""The AC4c cells: the commands that read no source data directly, and the native `run` cell.

Same rules as `_cells.py`: a scenario writes its inputs into the project folder, names the argv and
says what proves the command reached its outcome. Setup that needs a real run (a report, a
library, a vault) runs `python -m decoy` first through the harness. The observed run starts after
setup, so files setup wrote are not counted as output of the command under test.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path

from tests.ci_support import (
    MANIFEST_NAME,
    ci_manifest,
    commit_all,
    make_repo,
    write,
    write_clean_pipeline,
)
from tests.e2e.f31_canary import _harness as h
from tests.e2e.f31_canary._cells import (
    _DATE,
    _ID,
    RUN_CAST_CODE,
    RUN_CAST_HUMAN,
    Cell,
    Scenario,
    _config,
    _csv,
    _csv_source,
    _marker_rows,
)
from tests.keyed_secret import secret_env
from tests.run_outputs import latest_output

CELL, CFG, EXPR, PW, SECRET = (h.MARKERS[k] for k in ("CELL", "CFG", "EXPR", "PW", "SECRET"))

_HASH = {"name": "email", "strategy": "hash", "namespace": "n", "vault": True}


def _setup_run(p: Path, *flags: str, cfg: Path | None = None) -> Path:
    """A real run in the project folder; the setup must succeed or the cell has no path."""
    config = cfg or _config(p, [_ID, _HASH])
    run = h.run_command(["run", str(config), "--no-native", *flags], p.parent, env=secret_env())
    assert run.returncode == 0, run.stderr[-600:]
    return config


def _evidence(p: Path, name: str = "ev.json") -> Path:
    """A real evidence manifest and vault of a run over source cells."""
    _setup_run(p, "--evidence-out", name, "--vault", "vault.bin")
    return p / name


def _masked(p: Path) -> Path:
    return latest_output(p, "masked.csv")


# -- reports -------------------------------------------------------------------------------------


def _report_ok(p: Path, *argv: str) -> Scenario:
    _evidence(p)
    return Scenario(["report", *argv], 0)


def _report_bad_hash(p: Path) -> Scenario:
    """A manifest whose hash no longer matches its members: the card says so and exits 0."""
    ev = _evidence(p)
    doc = json.loads(ev.read_text(encoding="utf-8"))
    doc["manifest_hash"] = "0" * 64
    ev.write_text(json.dumps(doc), encoding="utf-8")
    return Scenario(["report", "show", str(ev)], 0)


def _report_corrupt(p: Path, verb: str, *rest: str) -> Scenario:
    """A report file that is cut off inside a string that holds a source cell."""
    bad = p / "bad.json"
    bad.write_text('{"manifest": "' + CELL, encoding="utf-8")
    return Scenario(["report", verb, str(bad), *rest], 1)


def _report_drift(p: Path) -> Scenario:
    """An output file changed after the run: `verify` finds the drift and exits 4."""
    ev = _evidence(p)
    _masked(p).write_text(f"id,email\n0,{CELL}\n", encoding="utf-8")
    return Scenario(["report", "verify", str(ev)], 4)


def _report_diff(p: Path) -> Scenario:
    _evidence(p, "a.json")
    _setup_run(p, "--evidence-out", "b.json")
    return Scenario(["report", "diff", "a.json", "b.json"], 0)


def _report_fidelity(p: Path) -> Scenario:
    _evidence(p)
    return Scenario(["report", "fidelity", "in.csv", str(_masked(p))], 0)


def _report_integrity(p: Path) -> Scenario:
    _evidence(p)
    return Scenario(["report", "integrity", str(_masked(p)), "--source", "in.csv"], 0)


def _report_integrity_unreadable(p: Path) -> Scenario:
    """A masked file the reader cannot parse, with source cells in it."""
    _evidence(p)
    bad = p / "masked_bad.csv"
    bad.write_bytes(b'id,email\n0,"' + CELL.encode() + b"\n" + b"\x00" * 8)
    return Scenario(["report", "integrity", str(bad), "--source", "in.csv"], 3)


def _report_vault(p: Path) -> Scenario:
    _evidence(p)
    return Scenario(
        ["report", "vault", "vault.bin", "--config", "pipeline.yaml"], 0, env=secret_env()
    )


def _report_vault_damaged(p: Path) -> Scenario:
    _evidence(p)
    (p / "vault.bin").write_bytes(b"not a vault " + CELL.encode())
    return Scenario(
        ["report", "vault", "vault.bin", "--config", "pipeline.yaml"], 1, env=secret_env()
    )


# -- ci check ------------------------------------------------------------------------------------

_EVIDENCE_CHECK = "  evidence:\n    - id: protected-output\n      manifest: build/evidence.json\n"


def _ci(p: Path, fmt: str) -> Scenario:
    """A git project whose evidence manifest cannot be read: the refusal carries its public code."""
    make_repo(p)
    write_clean_pipeline(p)
    write(p, "data/in.csv", "email\n" + CELL + "@example.invalid\n")
    write(p, "pipeline.yaml", (p / "pipeline.yaml").read_text(encoding="utf-8") + f"# {CFG}\n")
    write(p, "build/evidence.json", "{not json " + CELL)
    write(p, MANIFEST_NAME, ci_manifest(validation=False, extra_checks=_EVIDENCE_CHECK))
    commit_all(p)
    return Scenario(["ci", "check", "--format", fmt], 1, "ci.evidence_unreadable")


# -- init, explain, fmt, convert -----------------------------------------------------------------

_PROGRAM = """decoy 1
pipeline p {
  seed 7
  mask t from csv("%s", header: true) to csv("out.csv") {
    id : passthrough
  }
}
"""


def _program(p: Path, name: str, tail: str) -> Path:
    path = p / name
    path.write_text(_PROGRAM % CFG + tail, encoding="utf-8")
    return path


def _init(p: Path) -> Scenario:
    return Scenario(["init", str(_csv_source(p)), "--has-header", "-o", "scaffold.decoy"], 0)


def _explain(p: Path) -> Scenario:
    _config(p, [_ID, _HASH])
    return Scenario(["explain", "keys"], 0)


# The bad token is the quoted marker itself, so a diagnostic that prints the token or the line shows it.
_BAD_TOKEN = f'"{CFG}"\n'


def _fmt(p: Path) -> Scenario:
    return Scenario(["fmt", str(_program(p, "p.decoy", _BAD_TOKEN)), "--check"], 1, "lang.syntax")


def _convert_decoy(p: Path) -> Scenario:
    src = _program(p, "p.decoy", _BAD_TOKEN)
    return Scenario(["convert", str(src), "-o", "p.yaml"], 1, "lang.syntax")


def _convert_yaml(p: Path) -> Scenario:
    """A pipeline file with an unknown top-level key whose value is a config literal."""
    cfg = _config(p, [_ID, {"name": "email", "strategy": "redact"}], extra={"unknown_key": CFG})
    return Scenario(["convert", str(cfg), "-o", "p.decoy"], 1)


# -- doctor, setup, models install ---------------------------------------------------------------


def _settings(p: Path, doc: dict) -> None:
    home = p.parent / "decoy_home"
    home.mkdir(exist_ok=True)
    path = home / "settings.json"
    path.write_text(json.dumps(doc), encoding="utf-8")
    path.chmod(0o600)


def _doctor(p: Path) -> Scenario:
    """A stored `max_memory` that cannot be read as a size: the resources diagnostic is emitted."""
    _settings(p, {"schema_version": "1.0", "resources": {"max_memory": CFG}})
    return Scenario(["doctor"], 0, "resources")


def _setup(p: Path) -> Scenario:
    """A stored document with a bad schema version and a secret-shaped member beside it."""
    _settings(p, {"schema_version": CFG, "resources": {"max_memory": SECRET}})
    return Scenario(["setup", "--yes"], 1, "setup_version")


def _models_install(p: Path) -> Scenario:
    """A wheel URL with a password in it, given to the local-only `--from`: refused before any
    install step with no network, and the refusal must not quote the argument."""
    url = f"https://user:{PW}@example.invalid/model.whl"
    return Scenario(
        ["models", "install", "ner", "--yes", "--from", url],
        1,
        "models.source_invalid",
    )


# -- library -------------------------------------------------------------------------------------


def _library_project(p: Path, runs: int = 2) -> None:
    """A project folder (so a run stores its records) and `runs` real runs over source cells."""
    (p / ".git").mkdir()
    (p / "decoy.yaml").write_text("kind: decoy-project/v1\n", encoding="utf-8")
    cfg = _config(p, [_ID, {"name": "email", "strategy": "hash", "namespace": "n"}])
    for _ in range(runs):
        _setup_run(p, cfg=cfg)


def _library(p: Path, *argv: str, exit: int = 0) -> Scenario:
    _library_project(p)
    return Scenario(["library", *argv], exit)


def _library_damaged(p: Path, *argv: str, exit: int) -> Scenario:
    """Every stored record overwritten with source-cell text."""
    _library_project(p)
    for obj in (p / ".decoy" / "library" / "objects").rglob("*.json"):
        obj.write_text(CELL, encoding="utf-8")
    return Scenario(["library", *argv], exit)


# -- the native `run` route ----------------------------------------------------------------------


def _dates(bad: bool) -> list[dict[str, str]]:
    """Valid dates, so the compiled kernel has rows to shift; one source cell when `bad`."""
    rows = [{"id": str(n), "email": f"2024-01-{n + 1:02d}"} for n in range(5)]
    return [*rows, {"id": "9", "email": f"{CELL}_9"}] if bad else rows


def _cast_native(p: Path) -> Scenario:
    """The AC4b cast refusal on the default (native) route, over a batch that mixes valid dates
    with one source cell, so the kernel shifts the valid rows before the bad one fails the cast.
    It needs the native companion; a lane without it skips the cell (see test_other_commands)."""
    lane = p / "lane"
    lane.mkdir()
    ok = _config(lane, [_ID, _DATE], rows=_dates(bad=False))
    probe = h.run_command(["run", str(ok), "--json"], p.parent, env=secret_env())
    # A failed run reports no route, so dispatch is proved on the same job with only valid dates.
    route = (h.parse_json(probe.stdout) or {}).get("native_route", {})  # type: ignore[union-attr]
    assert probe.returncode == 0 and route.get("state") == "native", (probe.returncode, route)
    cfg = _config(p, [_ID, _DATE], rows=_dates(bad=True))
    return Scenario(["run", str(cfg)], 3, RUN_CAST_CODE, RUN_CAST_HUMAN, env=secret_env())


def _row(
    id_: str,
    command: str,
    build: Callable[[Path], Scenario],
    json_ok: bool = True,
    needs_native: bool = False,
) -> Cell:
    return Cell(id_, command, lambda p, _: build(p), json_ok, needs_native)


OTHER_CELLS: list[Cell] = [
    _row("report-show", "report show", lambda p: _report_ok(p, "show", "ev.json")),
    _row("report-show-bad-hash", "report show", _report_bad_hash),
    _row("report-show-corrupt", "report show", lambda p: _report_corrupt(p, "show")),
    _row(
        "report-render",
        "report render",
        lambda p: _report_ok(p, "render", "ev.json", "--output", "r.html"),
    ),
    _row(
        "report-render-corrupt",
        "report render",
        lambda p: _report_corrupt(p, "render", "--output", "r.html"),
    ),
    _row("report-verify", "report verify", lambda p: _report_ok(p, "verify", "ev.json")),
    _row("report-verify-drift", "report verify", _report_drift),
    _row("report-verify-corrupt", "report verify", lambda p: _report_corrupt(p, "verify")),
    _row("report-fidelity", "report fidelity", _report_fidelity),
    _row("report-integrity", "report integrity", _report_integrity),
    _row("report-integrity-unreadable", "report integrity", _report_integrity_unreadable),
    _row("report-diff", "report diff", _report_diff),
    _row("report-vault", "report vault", _report_vault),
    _row("report-vault-damaged", "report vault", _report_vault_damaged),
    _row("ci-check-json", "ci check", lambda p: _ci(p, "json"), False),
    _row("ci-check-markdown", "ci check", lambda p: _ci(p, "markdown"), False),
    _row("init-scaffold", "init", _init),
    _row("explain-keys", "explain", _explain),
    _row("fmt-syntax-error", "fmt", _fmt),
    _row("convert-decoy-syntax-error", "convert", _convert_decoy),
    _row("convert-yaml-unknown-key", "convert", _convert_yaml),
    _row("doctor-bad-resources", "doctor", _doctor),
    _row("setup-bad-settings", "setup", _setup),
    _row("models-install-missing-wheel", "models install", _models_install),
    _row("library-path", "library path", lambda p: _library(p, "path")),
    _row("library-fsck", "library fsck", lambda p: _library(p, "fsck")),
    _row("library-fsck-damaged", "library fsck", lambda p: _library_damaged(p, "fsck", exit=4)),
    _row("library-list", "library list", lambda p: _library(p, "list")),
    _row("library-show", "library show", lambda p: _library(p, "show", "evidence/latest")),
    _row(
        "library-show-damaged",
        "library show",
        lambda p: _library_damaged(p, "show", "evidence/latest", exit=3),
    ),
    _row(
        "library-diff",
        "library diff",
        lambda p: _library(p, "diff", "evidence/latest~1", "evidence/latest"),
    ),
    _row(
        "library-ref",
        "library ref",
        lambda p: _library(p, "ref", "evidence/prod", "evidence/latest"),
    ),
    _row("library-prune", "library prune", lambda p: _library(p, "prune", "--keep-last", "1")),
    _row("library-clean", "library clean", lambda p: _library(p, "clean")),
    _row(
        "library-export",
        "library export",
        lambda p: _library(p, "export", "--output", "exported.jsonl"),
    ),
    _row("run-cast-native", "run", _cast_native, needs_native=True),
]

# The `no_data` commands: a smoke run in a project that holds source cells and config literals.
# They sit in the `no_data` table of `tables.toml`, not in OTHER_CELLS, so the two are disjoint.
UPGRADE_URL = "https://127.0.0.1:9/version.json"  # a closed loopback port; never reached


def smoke_project(p: Path) -> None:
    """The working folder of every smoke run: a project with markers in its files."""
    (p / ".git").mkdir()
    (p / "decoy.yaml").write_text("kind: decoy-project/v1\n", encoding="utf-8")
    cfg = _config(p, [_ID, {"name": "email", "strategy": "redact"}])
    cfg.write_text(
        cfg.read_text(encoding="utf-8") + f"# {CFG} {EXPR} {PW} {SECRET}\n", encoding="utf-8"
    )
    _csv(p, "notes.csv", _marker_rows())


# command -> (argv, exit code, text that proves the command ran)
SMOKE: dict[str, tuple[list[str], int, str | None]] = {
    "project new": (["project", "new", "fresh"], 0, None),
    "project show": (["project", "show"], 0, None),
    "project list": (["project", "list"], 0, None),
    "models list": (["models", "list"], 0, None),
    "upgrade": (["upgrade", "--url", UPGRADE_URL], 1, "pip/dev install"),
    "info": (["info"], 0, None),
    "list": (["list", "strategies"], 0, None),
    "show": (["show", "strategy", "hash"], 0, None),
    "schema": (["schema"], 0, None),
}
