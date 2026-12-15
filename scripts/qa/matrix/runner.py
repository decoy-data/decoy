"""Run the L4 matrix cells, file what they break and write the results sheet (plan 4.6).

    python -m scripts.qa.matrix.runner --run-list FILE --pass ID --run-root DIR --findings-root DIR \\
        --bundle DIR --corpus-root DIR [--tier T] [--cells N]
    python -m scripts.qa.matrix.runner --replay CASE_ID

The runner is the host's harness route: no sandbox, `findings.write` and `results.write` directly.
It retains the exact run list in the pass folder with its SHA-256 and refuses a different list for
the same pass, so a cell id (`<matrix>-<three digits>`) always means one cell. Each cell runs in a
fresh `DECOY_HOME` and output folder under `/usr/bin/time` with a timeout. A violation of I1 to I7
becomes one `bug` finding per invariant, with the repro script the host renders from the case id.
A timeout is a `stall` event and no finding. The checkers are `checks.judge`; this module adds none.

`--replay` re-runs one case from the pinned case index (`DECOY_CASES`, a folder the launcher owns)
and prints `recurred I<n>` for each invariant that fails again, or `not recurred`. It starts decoy
by name so the shim of `repro.run` can attest the run.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import secrets
import signal
import subprocess
import sys
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path

from scripts.qa import derived_ids, findings, passes, results, tokenfile
from scripts.qa.corpus.manifest import Item, load_manifest
from scripts.qa.io import (
    AlreadyPublished,
    private_scratch_dir,
    publish_or_same,
    publish_private_once,
)
from scripts.qa.matrix import cases, cells, checks, plan
from scripts.qa.matrix.checks import Execution
from scripts.qa.sweep import RefusalSet, read_needles
from scripts.qa.textio import Refused

TESTER = "l4"
CASES_DIR = "matrix-cases"
RUN_LIST = "matrix-runlist.json"
CASES_ENV = "DECOY_CASES"
DEFAULT_TIMEOUT = 3600.0
TIME_BIN = "/usr/bin/time"
# The kinds are read from the registry by what they need, so no kind name is copied here.
BUG = next(k for k in findings.KINDS.values() if k.repro == "required")
PERFORMANCE = next(k for k in findings.KINDS.values() if k.triage == "timing-table")
Execute = Callable[[cells.CellSpec], Execution]


def corpus_revision() -> str:
    return hashlib.sha256(Path(findings.MANIFEST).read_bytes()).hexdigest()


def _tree(root: Path) -> dict[str, bytes]:
    """Every regular file under `root`, by base name (a run id in a path must not matter)."""
    return {p.name: p.read_bytes() for p in sorted(root.rglob("*")) if p.is_file()}


def subprocess_execute(
    spec: cells.CellSpec, *, timeout: float, path_prefix: Sequence[str] = ()
) -> Execution:
    """Run one cell with `decoy` found by name, in a fresh home and folder."""
    with private_scratch_dir() as work:
        publish_private_once(work / cells.PIPELINE, spec.config_text().encode("utf-8"))
        home = work / "home"
        home.mkdir()
        stamp = work / "time.txt"
        env = {
            "PATH": os.pathsep.join([*path_prefix, os.environ.get("PATH", "")]),
            "HOME": str(home),
            "DECOY_HOME": str(home / "decoy"),
            **spec.env,
        }
        argv = ["decoy", *spec.argv]
        if os.access(TIME_BIN, os.X_OK):
            argv = [TIME_BIN, "-f", "%M", "-o", str(stamp), *argv]
        started = time.monotonic()
        # A new session lets the timeout kill the whole group.
        proc = subprocess.Popen(
            argv, env=env, cwd=work, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            start_new_session=True,
        )  # fmt: skip
        timed_out = False
        try:
            out, err = proc.communicate(timeout=timeout)
        except subprocess.TimeoutExpired:
            os.killpg(proc.pid, signal.SIGKILL)
            out, err = proc.communicate()
            timed_out = True
        wall = time.monotonic() - started
        try:
            peak = max(1, int(stamp.read_text().split()[-1]) // 1024)
        except (OSError, ValueError, IndexError):
            peak = 1
        files = _tree(work / "out") if (work / "out").is_dir() else {}
        if (work / "evidence.json").is_file():
            files["evidence.json"] = (work / "evidence.json").read_bytes()
        return Execution(
            proc.returncode, out.decode("utf-8", "replace"), err.decode("utf-8", "replace"),
            files, wall, peak, timed_out,
        )  # fmt: skip


@dataclass(frozen=True)
class Pass:
    """What the runner needs about one pass: the saved spec, the scan inputs and the folders."""

    spec: passes.PassSpec
    folder: Path
    findings_root: Path
    needles: tuple[bytes, ...]  # the pass needles and the subscription token
    refusal: RefusalSet
    corpus: Path
    items: tuple[Item, ...]
    bundle: Path | None = None

    def context(self, cell: cells.CellSpec, *, bug: bool) -> findings.HarnessContext:
        item = cell.item.id if cell.item else (cases.NO_INPUT if bug else "")
        s = self.spec
        return findings.HarnessContext(
            tester=TESTER, layer="L4", persona="", group=cell.group, platform=s.platform,
            cli_version=s.cli_version, engine_version=s.engine_version,
            bundle_digest=s.bundle_digest, corpus_item=item,
        )  # fmt: skip


def _item_bytes(folder: Path) -> int:
    return sum(p.stat().st_size for p in folder.rglob("*") if p.is_file()) if folder.is_dir() else 0


def make_cell(
    run: Pass, matrix: str, entry: Mapping[str, object], digest: str, layout_of=None
) -> cells.CellSpec:
    case = cases.case_id(
        matrix, digest, run.spec.bundle_digest, corpus_revision(), run.spec.corpus_seed,
        int(entry["index"]),  # type: ignore[call-overload]
    )  # fmt: skip
    size = 0
    if matrix == "mask":
        item = cells.pick_item(entry["values"], list(run.items))  # type: ignore[arg-type]
        size = _item_bytes(run.corpus / item.id)
    return cells.build_cell(
        matrix, entry, case, items=list(run.items), corpus=run.corpus, item_bytes=size,
        layout_of=layout_of,
    )  # fmt: skip


def evaluate(run: Pass, cell: cells.CellSpec, execute: Execute) -> tuple[Execution, list]:
    """Run a cell (and its pair, for I3) and judge it."""
    ex = execute(cell)
    if ex.timed_out:
        return ex, []
    partner = execute(cell.partner) if cell.partner is not None else None
    if partner is not None and partner.timed_out:
        return ex, []
    source = (
        checks.read_source(cell, run.corpus) if cell.item is not None and ex.code == 0 else None
    )
    return ex, checks.judge(cell, ex, run.needles, run.refusal, source=source, partner=partner)


def _exit(code: int) -> int:
    return code if 0 <= code <= 255 else 255


def file_bug(run: Pass, cell: cells.CellSpec, ex: Execution, v) -> str:
    """File one violation through the real writer. Every text field is fixed vocabulary."""
    ident = derived_ids.issued_id(TESTER, secrets.token_hex(derived_ids.ISSUED_HEX_BYTES))
    candidate = {
        "id": ident, "kind": BUG.name, "command": "decoy run", "config": cell.cell_id,
        "expected": f"{v.invariant} holds", "actual": f"{v.invariant} {v.kind}",
        "exit": _exit(ex.code), "signature": f"recurred {v.invariant}",
        "coordinate": cell.case, "route": cell.route, "tier": cell.tier,
    }  # fmt: skip
    findings.write(
        run.findings_root, run.spec.pass_id, candidate, run.needles, run.refusal,
        context=run.context(cell, bug=True), replay_case=cell.case,
    )  # fmt: skip
    return ident


def file_performance(run: Pass, cell: cells.CellSpec, ex: Execution) -> None:
    ident = derived_ids.issued_id(TESTER, secrets.token_hex(derived_ids.ISSUED_HEX_BYTES))
    candidate = {
        "id": ident, "kind": PERFORMANCE.name, "command": "decoy run", "config": cell.cell_id,
        "route": cell.route, "tier": cell.tier, "wall_seconds": max(ex.wall_seconds, 0.001),
        "peak_rss_mib": max(ex.peak_rss_mib, 1), "felt_slow": False,
    }  # fmt: skip
    findings.write(
        run.findings_root, run.spec.pass_id, candidate, run.needles, run.refusal,
        context=run.context(cell, bug=False),
    )  # fmt: skip


def _sheet(
    entries: Mapping[str, tuple[str, str]],
    keys: set[str],
    linkable: set[str],
    run: Pass,
    group: str,
) -> None:
    lines = ["schema_version = 1", "[results]"]
    for key, (state, link) in sorted(entries.items()):
        body = f'state = "{state}"' + (f", finding_id = {json.dumps(link)}" if link else "")
        lines.append(f"{json.dumps(key)} = {{ {body} }}")
    ident = derived_ids.issued_id(TESTER, secrets.token_hex(derived_ids.ISSUED_HEX_BYTES))
    scope = results.Scope(
        ident, TESTER, "L4", group, "", frozenset(keys), frozenset(linkable)
    )  # fmt: skip
    blob = ("\n".join(lines) + "\n").encode("utf-8")
    results.write(run.findings_root, run.spec.pass_id, blob, scope, run.needles)


def pin_run_list(folder: Path, blob: bytes) -> str:
    """Retain the exact run list; a second, different list for the pass is refused."""
    clash = False
    try:
        publish_or_same(folder / RUN_LIST, blob)
    except AlreadyPublished:
        clash = True
    if clash:
        raise Refused("this pass already has a different run list")
    return hashlib.sha256(blob).hexdigest()


def _write_case(run: Pass, cell: cells.CellSpec, entry: Mapping[str, object], digest: str) -> None:
    doc = {
        "matrix": cell.matrix, "entry": entry, "run_list": digest, "revision": corpus_revision(),
        "seed": run.spec.corpus_seed, "bundle": run.spec.bundle_digest, "pass_dir": str(run.folder),
        "corpus": str(run.corpus),
    }  # fmt: skip
    publish_or_same(
        run.folder / CASES_DIR / f"{cell.case}.json",
        json.dumps(doc, sort_keys=True).encode("utf-8"),
    )


def run_matrix(
    run: Pass, blob: bytes, execute: Execute, *, tier: str | None = None, limit: int | None = None
) -> dict[str, str]:
    """Run the selected cells; return each cell id with its sheet state."""
    doc = json.loads(blob)
    matrix = next(m for m in plan.load() if m.name == doc["matrix"])
    cells.check_run_list(matrix, doc["runs"])
    digest = pin_run_list(run.folder, blob)
    chosen = [r for r in doc["runs"] if tier is None or r["values"].get("size_tier", "S") == tier]
    chosen = chosen[:limit]
    entries: dict[str, tuple[str, str]] = {}
    linkable: set[str] = set()
    stalls = 0
    for entry in chosen:
        cell = make_cell(run, matrix.name, entry, digest)
        _write_case(run, cell, entry, digest)
        ex, found = evaluate(run, cell, execute)
        if ex.timed_out:
            stalls += 1
            ev = derived_ids.event_id(TESTER, "stall", stalls)
            findings.write_event(
                run.findings_root, run.spec.pass_id, ev, "stall", TESTER, "matrix", 1
            )
            entries[cell.cell_id] = (results.BLOCKED, "")
            continue
        seen: dict[str, str] = {}
        for v in found:
            if v.invariant not in seen:
                seen[v.invariant] = file_bug(run, cell, ex, v)
        linkable |= set(seen.values())
        entries[cell.cell_id] = (
            (results.FAIL, next(iter(seen.values()))) if seen else (results.PASS, "")
        )
        file_performance(run, cell, ex)
    if entries:
        _sheet(entries, set(entries), linkable, run, matrix.name)
    return {k: v[0] for k, v in entries.items()}


def load_pass(
    pass_id: str, run_root: Path, findings_root: Path, corpus: Path, token: str | None
) -> Pass:
    folder = Path(run_root) / pass_id
    saved = passes.read_saved(folder)
    needles = read_needles((folder / "needles.txt").read_text(encoding="utf-8"))
    refusal = RefusalSet.loads((folder / "refusal.json").read_text(encoding="utf-8"))
    if token is not None:
        needles = (*needles, token.strip().encode("utf-8"))
    items = tuple(load_manifest(findings.MANIFEST))
    return Pass(saved.spec, folder, Path(findings_root), needles, refusal, Path(corpus), items)


def replay(case: str, index: Path, execute: Execute) -> list[str]:
    """Re-run one pinned case. Returns the invariants that fail again, in order."""
    if cases.CASE_ID.fullmatch(case) is None:
        raise Refused("not a case id")
    doc = json.loads((Path(index) / f"{case}.json").read_text(encoding="utf-8"))
    run = load_pass(
        Path(doc["pass_dir"]).name,
        Path(doc["pass_dir"]).parent,
        Path(index),
        Path(doc["corpus"]),
        None,
    )
    entry, matrix = doc["entry"], doc["matrix"]
    want = cases.case_id(
        matrix, doc["run_list"], doc["bundle"], doc["revision"], doc["seed"], int(entry["index"])
    )
    if want != case:
        raise Refused("the case index does not match the case id")
    cell = make_cell(run, matrix, entry, doc["run_list"])
    _, found = evaluate(run, cell, execute)
    return sorted({v.invariant for v in found})


def main(argv: Sequence[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--replay")
    ap.add_argument("--run-list", type=Path)
    ap.add_argument("--pass", dest="pass_id")
    ap.add_argument("--run-root", type=Path)
    ap.add_argument("--findings-root", type=Path)
    ap.add_argument("--bundle", type=Path)
    ap.add_argument("--corpus-root", type=Path)
    ap.add_argument("--tier", choices=("S", "M", "L"))
    ap.add_argument("--cells", type=int)
    ap.add_argument("--timeout", type=float, default=DEFAULT_TIMEOUT)
    args = ap.parse_args(argv)
    if args.replay:
        index = os.environ.get(CASES_ENV)
        if not index:
            sys.stderr.write(f"not run: {CASES_ENV} is not set\n")
            return 2
        execute = lambda c: subprocess_execute(c, timeout=args.timeout)  # noqa: E731
        failed = replay(args.replay, Path(index), execute)
        sys.stdout.write("".join(f"recurred {i}\n" for i in failed) or "not recurred\n")
        return 0
    needed = (args.run_list, args.pass_id, args.run_root, args.findings_root, args.corpus_root)
    if not all(needed) or args.bundle is None:
        sys.stderr.write(
            "not run: a run list, pass, run root, findings root, bundle and corpus root are needed\n"
        )
        return 2
    run = load_pass(
        args.pass_id, args.run_root, args.findings_root, args.corpus_root, tokenfile.read_token()
    )
    prefix = [str(p) for p in (args.bundle / "bin", args.bundle) if p.is_dir()]
    execute = lambda c: subprocess_execute(c, timeout=args.timeout, path_prefix=prefix)  # noqa: E731
    states = run_matrix(run, args.run_list.read_bytes(), execute, tier=args.tier, limit=args.cells)
    for cell_id, state in sorted(states.items()):
        sys.stdout.write(f"{cell_id} {state}\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
