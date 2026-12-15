"""Run the L4 matrix cells, file what they break and write the results sheet (plan 4.6).

    python -m scripts.qa.matrix.runner --run-list FILE --pass ID --run-root DIR --findings-root DIR \\
        --bundle DIR --corpus-root DIR [--tier T] [--cells N]
    python -m scripts.qa.matrix.runner --replay CASE_ID

The runner is the host's harness route: no sandbox, `findings.write` and `results.write` directly.
It pairs the findings store with the run pass folder before it writes anything, retains the exact
run list in the pass folder with its SHA-256 and refuses a different list for the same pass, so a
cell id (`<matrix>-<three digits>`) always means one cell. Inputs come only from the pass's saved
items, read from the verified snapshot in the pass folder. Each cell runs in a fresh `DECOY_HOME`
and output folder under `/usr/bin/time` with a timeout, through the bundle's own `decoy` binary.
Every execution of a cell (the cell and its ignored-flag pair) is judged on its own. A violation of
I1 to I7 becomes one `bug` finding per invariant; the repro script is the host's fixed template.
A timeout is a `stall` event and no finding. The checkers are `checks.judge`.

At the end the runner saves its session (`testers/l4/s<N>/session.toml`) so `findings check` and
`publish` can prove the sheet and the findings belong to this run.

`--corpus-root` is accepted for the documented command line; the cells read the pass snapshot.

`--replay` re-runs one case from the pinned case index (`DECOY_CASES`, a folder the launcher owns,
whose parent is the pass) with the bundle in `DECOY_BUNDLE`
and prints `recurred I<n>` for each invariant that fails again, or `not recurred`. It runs the
verified bundle binary by absolute path, or the witness shim named in `DECOY_SHIM` when `repro.run`
attests the run.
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
import types
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path

from scripts.qa import derived_ids, findings, passes, results, session_record, tokenfile
from scripts.qa.corpus.manifest import Item, load_manifest
from scripts.qa.io import (
    AlreadyPublished,
    private_scratch_dir,
    publish_or_same,
    publish_private_once,
)
from scripts.qa.matrix import cases, cells, checks, plan
from scripts.qa.matrix.checks import Execution
from scripts.qa.scan import ScanInputs
from scripts.qa.sweep import RefusalSet, read_needles
from scripts.qa.textio import Refused

from decoy.cli.io import LayoutError, is_run_id, layout_files, pipeline_identity

TESTER = "l4"
CHARTER = "matrix-runner"
CASES_DIR = "matrix-cases"
RUN_LIST = cases.RUN_LIST
CASES_ENV = "DECOY_CASES"
BUNDLE_ENV = "DECOY_BUNDLE"
DEFAULT_TIMEOUT = 3600.0
TIME_BIN = "/usr/bin/time"
# The kinds are read from the registry by what they need, so no kind name is copied here.
BUG = next(k for k in findings.KINDS.values() if k.repro == "required")
PERFORMANCE = next(k for k in findings.KINDS.values() if k.triage == "timing-table")
Execute = Callable[[cells.CellSpec], Execution]


def corpus_revision() -> str:
    return hashlib.sha256(Path(findings.MANIFEST).read_bytes()).hexdigest()


def _run_folder(work: Path, spec: cells.CellSpec) -> tuple[str, str]:
    """The cell's pipeline name and the one `out/<pipeline>/<run-id>` it created (`NO_RUN` when
    there is not exactly one). `<pipeline>` is the name the CLI's layout gives this cell's
    pipeline file, from the same function. An `--out-dir` cell has no run folder by design: its
    folder is named in its argv."""
    if "--out-dir" in spec.argv:
        return "", ""
    try:
        name = pipeline_identity(work / cells.PIPELINE, spec.config.get("name"))[1].name
    except LayoutError:
        return "", cells.NO_RUN
    runs = [p for p in work.glob(f"out/{name}/*") if p.is_dir() and is_run_id(p.name)]
    return name, runs[0].relative_to(work).as_posix() if len(runs) == 1 else cells.NO_RUN


def _stray(work: Path, name: str, run: str, delivered: set[str]) -> list[str]:
    """Every entry under `out/`, empty folders and links too, that the layout does not document:
    the allowed set is `out/`, `out/<pipeline>/`, the run folder and what is in it, the files the
    CLI's layout inventory names, and the delivered files. A default-placement cell only."""
    pipeline = f"out/{name}"
    in_out, in_pipeline = layout_files(run.rpartition("/")[2])  # the CLI's own inventory
    own = {pipeline, *delivered}
    own |= {f"out/{n}" for n in in_out} | {f"{pipeline}/{n}" for n in in_pipeline}
    entries = (e.relative_to(work).as_posix() for e in sorted((work / "out").rglob("*")))
    return [e for e in entries if e not in own and not e.startswith(f"{run}/") and e != run]


def _collect(
    work: Path, spec: cells.CellSpec
) -> tuple[dict[str, bytes], dict[str, tuple[str, bytes]], str, tuple[str, ...]]:
    """The expected tables and artifacts, and every other file the run left, each by its full path
    in the work folder (never a base name), with the surface an other file is swept as. Then the
    run folder the tables were looked for in, and the entries of `out/` that are not allowed."""
    name, run = _run_folder(work, spec)
    tables, artifacts = cells.expected(spec, run)
    delivered = {path for path, _ in tables.values()} | set(artifacts)
    stray = [] if "--out-dir" in spec.argv else _stray(work, name, run, delivered)
    files: dict[str, bytes] = {}
    extra: dict[str, tuple[str, bytes]] = {}
    stamp = work / "time.txt"  # the harness's own file; a `time.txt` anywhere else is output
    for path in sorted(p for p in work.rglob("*") if p.is_file() and p != stamp):
        name = path.relative_to(work).as_posix()
        if name == cells.PIPELINE:
            continue
        blob = path.read_bytes()
        if name in delivered:
            files[name] = blob
        elif path.name == "vault.bin":
            extra[name] = ("vault-files", blob)
        elif name.startswith("home/") or path.suffix == ".log":
            extra[name] = ("logs", blob)
        elif path.suffix == ".json":
            extra[name] = ("run-result-files", blob)
        else:  # a file nothing classified is still swept
            extra[name] = ("logs", blob)
    return files, extra, run, tuple(stray)


def subprocess_execute(spec: cells.CellSpec, *, timeout: float, decoy: str) -> Execution:
    """Run one cell in a fresh home and folder. `decoy` is an absolute path: the verified bundle
    binary, or the launcher's witness shim that forwards to it. There is no PATH lookup."""
    with private_scratch_dir() as work:
        publish_private_once(work / cells.PIPELINE, spec.config_text().encode("utf-8"))
        home = work / "home"
        home.mkdir()
        stamp = work / "time.txt"
        env = {
            "PATH": os.environ.get("PATH", ""),
            "HOME": str(home),
            "DECOY_HOME": str(home / "decoy"),
            **spec.env,
        }
        argv = [decoy, *spec.argv]
        if sys.platform == "linux" and os.access(TIME_BIN, os.X_OK):  # BSD time has no -f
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
        files, extra, run, stray = _collect(work, spec)
        return Execution(
            proc.returncode, out.decode("utf-8", "replace"), err.decode("utf-8", "replace"),
            files, wall, peak, timed_out, extra, run, stray,
        )  # fmt: skip


@dataclass(frozen=True)
class Pass:
    """What the runner needs about one pass: the saved spec, the scan inputs and the folders.
    `items` are the pass's saved items only, and `corpus` is the verified snapshot of them."""

    spec: passes.PassSpec
    folder: Path
    findings_root: Path
    needles: tuple[bytes, ...]
    secrets: tuple[bytes, ...]  # the needles that are not corpus markers
    refusal: RefusalSet
    corpus: Path
    items: tuple[Item, ...]

    def context(self, cell: cells.CellSpec, *, bug: bool) -> findings.HarnessContext:
        item = cell.item.id if cell.item else (cases.NO_INPUT if bug else "")
        return self.context_for(cell.group, item)

    def context_for(self, group: str, item: str = "") -> findings.HarnessContext:
        s = self.spec
        return findings.HarnessContext(
            tester=TESTER, layer="L4", persona="", group=group, platform=s.platform,
            cli_version=s.cli_version, engine_version=s.engine_version,
            bundle_digest=s.bundle_digest, corpus_item=item,
        )  # fmt: skip


def secrets_of(needles: Sequence[bytes]) -> tuple[bytes, ...]:
    """The pass secrets: every needle that is not a planted corpus marker. A marker may sit in a
    passthrough column by design; a secret may not appear in any output."""
    return tuple(n for n in needles if not passes.MARKER.fullmatch(n.decode("utf-8", "replace")))


def _version_of(argv: list[str], *, timeout: float) -> types.SimpleNamespace:
    """`argv` run with the bundle's `--version`, as the `code` and `out` that `check_bundle` reads."""
    done = subprocess.run(argv, capture_output=True, timeout=timeout, check=False)
    return types.SimpleNamespace(code=done.returncode, out=done.stdout)


def load_pass(
    pass_id: str, run_root: Path, findings_root: Path, token: str | bytes | None, binary: Path
) -> Pass:
    """The pass `pass_id` under `run_root`. The id must fit its grammar and the folder must sit
    directly under the root, so an absolute or climbing argument reads and writes nothing. The
    corpus copy and `binary` must be what the pass saved, the way preflight checks them."""
    if findings.PASS_ID.fullmatch(pass_id) is None:
        raise Refused("the pass id is not valid")
    root = Path(run_root).resolve()
    folder = (root / pass_id).resolve()
    if folder.parent != root:
        raise Refused("the pass folder is not under the run root")
    saved = passes.read_saved(folder)
    if saved.spec.pass_id != pass_id:
        raise Refused("the saved pass is not this pass")
    passes.check_corpus(saved, folder)
    passes.check_bundle(_version_of, binary, saved.spec.cli_version)
    scan = ScanInputs.load(folder, token)
    items = tuple(i for i in load_manifest(findings.MANIFEST) if i.id in saved.spec.corpus_items)
    return Pass(
        saved.spec, folder, Path(findings_root), scan.needles, secrets_of(scan.needles), scan.refusal,
        folder / findings.CORPUS_COPY, items,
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


def evaluate(
    run: Pass, cell: cells.CellSpec, execute: Execute
) -> tuple[Execution, list, int, bool]:
    """Run a cell and its pair (for I3) and judge each execution on its own.

    Returns the first execution, every violation, how many executions stalled, and whether a
    checker failed. A stalled run is not judged, but it never hides what the other execution
    showed, and a checker that raises leaves the cell blocked, never passed."""
    cell_keys = [
        k for c in (cell, cell.partner) if c for v in c.env.values() for k in read_needles(v)
    ]
    keys = (*run.secrets, *cell_keys)  # every secret the run holds, in each form it can take
    needles = (*run.needles, *cell_keys)
    runs = [(cell, execute(cell))]
    if cell.partner is not None:
        runs.append((cell.partner, execute(cell.partner)))
    stalls = sum(ex.timed_out for _, ex in runs)
    source = None
    if cell.item is not None and any(ex.code == 0 and not ex.timed_out for _, ex in runs):
        source = checks.read_source(cell, run.corpus)
    found: list = []
    broke = False
    other = runs[1][1] if len(runs) > 1 else None
    for i, (spec, ex) in enumerate(runs):
        try:
            found += checks.judge(
                spec, ex, needles, run.refusal, source=source, partner=other if i == 0 else None,
                keys=keys,
            )  # fmt: skip
        except Exception:  # a checker that cannot read the product output proves nothing
            broke = True
    return runs[0][1], found, stalls, broke


def _exit(code: int) -> int:
    return code if 0 <= code <= 255 else 255


def _ident() -> str:
    return derived_ids.issued_id(TESTER, secrets.token_hex(derived_ids.ISSUED_HEX_BYTES))


def file_bug(run: Pass, cell: cells.CellSpec, ex: Execution, v) -> str:
    """File one violation through the real writer. Every text field is fixed vocabulary."""
    ident = _ident()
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


def file_performance(run: Pass, cell: cells.CellSpec, ex: Execution) -> str:
    ident = _ident()
    candidate = {
        "id": ident, "kind": PERFORMANCE.name, "command": "decoy run", "config": cell.cell_id,
        "route": cell.route, "tier": cell.tier, "wall_seconds": max(ex.wall_seconds, 0.001),
        "peak_rss_mib": max(ex.peak_rss_mib, 1), "felt_slow": False,
    }  # fmt: skip
    findings.write(
        run.findings_root, run.spec.pass_id, candidate, run.needles, run.refusal,
        context=run.context(cell, bug=False),
    )  # fmt: skip
    return ident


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
        "seed": run.spec.corpus_seed, "bundle": run.spec.bundle_digest,
    }  # fmt: skip
    publish_or_same(
        run.folder / CASES_DIR / f"{cell.case}.json",
        json.dumps(doc, sort_keys=True).encode("utf-8"),
    )


def _save_session(run: Pass, group: str, ids: Sequence[str]) -> None:
    """Save the owner of this run's ids, so `findings check` and `publish` can prove them."""
    config = session_record.SessionConfig.for_launch(
        CHARTER, run.findings_root, tuple(ids), run.context_for(group)
    )
    folder = run.folder / "testers" / TESTER
    number = len(list(folder.glob("s*"))) + 1 if folder.is_dir() else 1
    publish_private_once(folder / f"s{number}" / session_record.SESSION_FILE, config.dumps())


def run_matrix(
    run: Pass, blob: bytes, execute: Execute, *, tier: str | None = None, limit: int | None = None
) -> dict[str, str]:
    """Run the selected cells; return each cell id with its sheet state."""
    doc = json.loads(blob)
    matrix = next(m for m in plan.load() if m.name == doc["matrix"])
    cells.check_run_list(matrix, doc["runs"])
    session_record.open_store(run.findings_root, run.folder, create=session_record.RUN)
    digest = pin_run_list(run.folder, blob)
    chosen = [r for r in doc["runs"] if tier is None or r["values"].get("size_tier", "S") == tier]
    chosen = chosen[:limit]
    entries: dict[str, tuple[str, str]] = {}
    ids: list[str] = []
    for entry in chosen:
        cell = make_cell(run, matrix.name, entry, digest)
        _write_case(run, cell, entry, digest)
        ex, found, stalled, broke = evaluate(run, cell, execute)
        for _ in range(stalled):
            findings.write_next_event(
                run.findings_root, run.spec.pass_id, TESTER, "stall", "matrix"
            )
        seen: dict[str, str] = {}
        for v in found:
            if v.invariant not in seen:
                seen[v.invariant] = file_bug(run, cell, ex, v)
        ids += seen.values()
        if seen:
            entries[cell.cell_id] = (results.FAIL, next(iter(seen.values())))
        elif stalled or broke or cell.subset:  # subset rows are matched in S5, so none passes yet
            entries[cell.cell_id] = (results.BLOCKED, "")
        else:
            entries[cell.cell_id] = (results.PASS, "")
        if not ex.timed_out:
            ids.append(file_performance(run, cell, ex))
    if entries:
        sheet = _ident()
        scope = results.Scope(
            sheet, TESTER, "L4", matrix.name, "", frozenset(entries), frozenset(ids)
        )  # fmt: skip
        results.write(
            run.findings_root, run.spec.pass_id, results.candidate(entries), scope, run.needles
        )
        _save_session(run, matrix.name, [*ids, sheet])
    return {k: v[0] for k, v in entries.items()}


def replay(case: str, index: Path, binary: Path, execute: Execute) -> list[str]:
    """Re-run one pinned case. Returns the invariants that fail again, in order.

    The pass is the folder that holds the index, wherever the index sits on this node. Everything
    else is read from the pass: its saved spec, its pinned run list and the current manifest, and
    each must still give this case id."""
    if cases.CASE_ID.fullmatch(case) is None:
        raise Refused("not a case id")
    doc = json.loads((Path(index) / f"{case}.json").read_text(encoding="utf-8"))
    pass_dir = Path(index).resolve().parent
    run = load_pass(pass_dir.name, pass_dir.parent, Path(index), None, binary)
    pinned = (run.folder / RUN_LIST).read_bytes()
    digest = hashlib.sha256(pinned).hexdigest()
    entry = next(
        (r for r in json.loads(pinned)["runs"] if r["index"] == doc["entry"]["index"]), None
    )
    same = (doc["run_list"], doc["bundle"], doc["seed"], doc["revision"]) == (
        digest, run.spec.bundle_digest, run.spec.corpus_seed, corpus_revision(),
    )  # fmt: skip
    matrix = json.loads(pinned)["matrix"]
    if entry is None or not same or doc["matrix"] != matrix:
        raise Refused("the case index does not match the pinned pass")
    cell = make_cell(run, matrix, entry, digest)
    if cell.case != case:
        raise Refused("the case index does not match the case id")
    _, found, _, _ = evaluate(run, cell, execute)
    return sorted({v.invariant for v in found})


def bundle_binary(bundle: Path) -> Path | None:
    """The bundle's own `decoy`: an absolute path to an existing executable, never a PATH lookup."""
    for candidate in (Path(bundle) / "bin" / "decoy", Path(bundle) / "decoy"):
        found = candidate.resolve()
        if found.is_file() and os.access(found, os.X_OK):
            return found
    return None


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
        index, bundle = os.environ.get(CASES_ENV), os.environ.get(BUNDLE_ENV)
        found_binary = bundle_binary(Path(bundle)) if bundle else None
        decoy = os.environ.get(cases.SHIM_ENV) or str(found_binary)
        if not index or found_binary is None:
            sys.stderr.write(f"not run: {CASES_ENV} and {BUNDLE_ENV} are needed\n")
            return 2

        def by_path(cell: cells.CellSpec) -> Execution:
            return subprocess_execute(cell, timeout=args.timeout, decoy=decoy)

        failed = replay(args.replay, Path(index), found_binary, by_path)
        sys.stdout.write("".join(f"recurred {i}\n" for i in failed) or "not recurred\n")
        return 0
    needed = (args.run_list, args.pass_id, args.run_root, args.findings_root, args.bundle)
    binary = bundle_binary(args.bundle) if args.bundle else None
    if not all(needed) or binary is None:
        sys.stderr.write(
            "not run: a run list, pass, run root, findings root and a bundle with its decoy are needed\n"
        )
        return 2
    run = load_pass(args.pass_id, args.run_root, args.findings_root, tokenfile.read_token(), binary)

    def execute(cell: cells.CellSpec) -> Execution:
        return subprocess_execute(cell, timeout=args.timeout, decoy=str(binary))

    states = run_matrix(run, args.run_list.read_bytes(), execute, tier=args.tier, limit=args.cells)
    for cell_id, state in sorted(states.items()):
        sys.stdout.write(f"{cell_id} {state}\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
