"""M5: the two pytest passes in ci.yml are the ones scripts/dev/gates.sh builds.

The parallel pass is split over the jobs of `PART_JOBS`, one part each; the first of them also
runs the whole serial pass. The pytest commands are read by the reader in _ci_lanes.
"""

from __future__ import annotations

import json
import re
from typing import Any, NamedTuple

from tests.sentry.ci_scan._shell_tokens import commands
from tests.sentry.tooling import gate_args
from tests.sentry.tooling._ci_lanes import (
    PART_JOBS,
    REPORT_JOB,
    Tree,
    _pytest_args,
    _read_args,
    reports_the_parts,
)

PART_TEXT = re.compile(r"--part(?![\w-])")
SERIAL_JOB = "pytest-part-1"
SERIAL_STEP_IF = "${{ !cancelled() }}"
_REPORT_PREFIXES = ("--tb=", "--durations=")


class Pass(NamedTuple):
    """One pytest pass reduced to what selects tests and how they are scheduled."""

    expr: str | None
    paths: tuple[str, ...]
    ignores: frozenset[tuple[str, str]]  # without `--part`
    part: tuple[str, ...]  # every `--part` value given
    workers: str | None  # the worker count, however it was spelled
    dist: str | None
    rest: tuple[str, ...]  # everything else, minus the route-specific reporting and temp options


def _scheduling(args: list[str]) -> tuple[str | None, str | None, list[str]]:
    """(workers, dist, other args): `-n 4`, `-n4`, `-n=4`, `--numprocesses 4` and `--numprocesses=4`
    are one fact, as are `--dist loadfile` and `--dist=loadfile`."""
    found: dict[str, str] = {}
    rest: list[str] = []
    i = 0
    while i < len(args):
        key, value, used = _scheduling_option(args, i)
        if key:
            found[key] = value
        else:
            rest.append(args[i])
        i += used
    workers = found.get("workers")
    # `-n 0` runs in-process, the same as no -n at all (gates.sh's serial pass says it so that an
    # inherited PYTEST_ADDOPTS cannot put the serial tests on workers).
    return (None if workers == "0" else workers), found.get("dist"), rest


def _scheduling_option(args: list[str], i: int) -> tuple[str, str, int]:
    """(`workers` or `dist` or "", its value, args used) for the option at `args[i]`."""
    a = args[i]
    if a in ("-n", "--numprocesses", "--dist") and i + 1 < len(args):
        return ("dist" if a == "--dist" else "workers"), args[i + 1], 2
    for prefix, key in (("--numprocesses=", "workers"), ("--dist=", "dist")):
        if a.startswith(prefix):
            return key, a[len(prefix) :], 1
    if a.startswith("-n") and not a.startswith("--") and len(a) > 2:
        return "workers", a[2:].lstrip("="), 1
    return "", "", 1


def _rest(args: list[str]) -> tuple[str, ...]:
    """The args without -m, the scheduling options and the options that only name where reports
    and temp files go (`--junitxml`, `--basetemp`); `--opt value` is joined as `--opt=value`."""
    out: list[str] = []
    i = 0
    while i < len(args):
        a = args[i]
        if a in ("--ignore", "--tb", "--durations") and i + 1 < len(args):
            out.append(f"{a}={args[i + 1]}")
            i += 2
        elif a in ("-m", "--junitxml", "--basetemp", "--part") and i + 1 < len(args):
            i += 2
        elif a.startswith(("--junitxml=", "--basetemp=", "--part=")) or (
            a.startswith("-m") and not a.startswith("--")
        ):
            i += 1
        else:
            out.append(a)
            i += 1
    return tuple(out)


def _pass(args: list[str]) -> Pass:
    expr, _whole, _bad, paths, ignores = _read_args(args, None)
    workers, dist, others = _scheduling(args)
    part = tuple(value for opt, value in ignores if opt == "--part")
    left_out = frozenset(i for i in ignores if i[0] != "--part")
    return Pass(expr, paths, left_out, part, workers, dist, _rest(others))


def _norm(expr: str | None) -> str:
    return " ".join((expr or "").split())


def _suite_passes(job: dict[str, Any]) -> list[tuple[dict[str, Any], Pass]]:
    """(step, pass) of each pytest command in a job."""
    out = []
    for step in job.get("steps", []):
        for cmd in commands(step.get("run", "")):
            args = _pytest_args(cmd)
            if args is not None:
                out.append((step, _pass(args)))
    return out


def _whole_suite(one: Pass) -> bool:
    """`tests`, the ignore list and reporting options: nothing that selects more or less."""
    shown = {f"{opt}={value}" for opt, value in one.ignores}
    return one.paths == ("tests",) and all(
        a in ("tests", *shown) or a.startswith(_REPORT_PREFIXES) for a in one.rest
    )


def _job_findings(
    key: str, passes: dict[str, tuple[dict[str, Any], Pass]], want: tuple[str, str]
) -> list[str]:
    """The step conditions, parts and scheduling of one part job."""
    out = []
    step, par = passes[want[0]]
    if "if" in step:
        out.append(f"M5 {key}: the parallel pass carries no `if`")
    if par.part != (PART_JOBS[key],):
        out.append(f"M5 {key}: the parallel pass runs exactly part {PART_JOBS[key]}")
    if (par.workers, par.dist) != ("4", "loadfile"):
        out.append(f"M5 {key}: the parallel pass needs four workers and `--dist loadfile`")
    if not _whole_suite(par):
        out.append(f"M5 {key}: the parallel pass changes paths or options, or selects more")
    if want[1] not in passes:
        return out
    step, ser = passes[want[1]]
    if str(step.get("if", "")).strip() != SERIAL_STEP_IF:
        out.append(f"M5 {key}: the serial pass needs `if: {SERIAL_STEP_IF}`")
    if (ser.workers, ser.dist) != (None, None):
        out.append(f"M5 {key}: the serial pass runs without workers")
    if not _whole_suite(ser) or (ser.ignores, ser.rest) != (par.ignores, par.rest):
        out.append(f"M5 {key}: the two CI passes differ in paths, ignores or other options")
    return out


def _gates_findings(
    tree: Tree, key: str, passes: dict[str, tuple[dict[str, Any], Pass]]
) -> list[str]:
    """Each CI pass against the argv gates.sh builds for the same expression."""
    gate = {_norm(p.expr): p for p in map(_pass, map(list, tree.gates_argvs))}
    out = []
    for expr, (_step, mine) in passes.items():
        theirs = gate[expr]
        if (mine.paths, mine.ignores, mine.workers, mine.dist) != (
            theirs.paths,
            theirs.ignores,
            theirs.workers,
            theirs.dist,
        ):
            out.append(f"M5 {key}: the `{expr}` pass differs from gates.sh")
    return out


def _part_texts(node: dict[str, Any]) -> int:
    return len(PART_TEXT.findall(json.dumps(node, default=str)))


def _part_text_findings(tree: Tree) -> list[str]:
    """P2: the text `--part` stands once in each part job of ci.yml, and nowhere else in any
    workflow, in gates.sh or in a script these call. A search of the text, so that no spelling of
    a command, env block or manual job gets past it."""
    out = []
    for name, doc in tree.workflows.items():
        jobs = doc.get("jobs", {})
        own = {k: _part_texts(jobs[k]) for k in PART_JOBS if name == "ci.yml" and k in jobs}
        out += [f"P2 {name}:{k}: `--part` stands there {n} times" for k, n in own.items() if n != 1]
        if _part_texts(doc) != sum(own.values()):
            out.append(f"P2 {name}: `--part` outside the two part jobs")
    scripts = {**tree.scripts, "scripts/dev/gates.sh": tree.gates}
    out += [f"P2 {path}: `--part`" for path, text in scripts.items() if PART_TEXT.search(text)]
    return out


def findings(tree: Tree) -> list[str]:
    return _part_text_findings(tree) + _split_findings(tree)


def _split_findings(tree: Tree) -> list[str]:
    """Each part job runs its part of the parallel pass (`not serial`, four workers, `--dist
    loadfile`); `SERIAL_JOB` then runs the whole serial pass (no xdist, `if: !cancelled()`), and
    the report job reports for both. gates.sh is read two ways: its marker expressions from the
    text (`gate_args`) and the real argv of both passes (`Tree.gates_argvs`). A tree without
    gates.sh or without a suite job has nothing to compare."""
    jobs = tree.workflows.get(REPORT_JOB[0], {}).get("jobs", {})
    if not tree.gates or not {REPORT_JOB[1], *PART_JOBS} & set(jobs):
        return []
    try:
        want = gate_args.pass_expressions(tree.gates)
    except ValueError as e:
        return [f"M5 {e}"]
    if sorted(_norm(p.expr) for p in map(_pass, map(list, tree.gates_argvs))) != sorted(want):
        return ["M5 gates.sh did not build the two passes for a four-worker whole-suite run"]
    out = []
    if not reports_the_parts(*REPORT_JOB, jobs.get(REPORT_JOB[1], {})):
        out.append(f"M5 {':'.join(REPORT_JOB)} does not report for both parts")
    for key in PART_JOBS:
        expected = want if key == SERIAL_JOB else want[:1]
        found = _suite_passes(jobs.get(key, {}))
        passes = {_norm(p.expr): (step, p) for step, p in found}
        if len(found) != len(expected) or set(passes) != set(expected):
            out.append(f"M5 {key}: it must run exactly the passes {list(expected)}")
            continue
        out += _job_findings(key, passes, want) + _gates_findings(tree, key, passes)
    return out
