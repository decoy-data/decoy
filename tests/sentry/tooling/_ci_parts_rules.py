"""The CI rules for a suite split into parts (`--part K/N`, tests/ci_parts.py).

A merge job that runs the parts is a matrix of `python` and `part`; one job with the required
check name always runs and fails unless every job it needs succeeded.
"""

from __future__ import annotations

from typing import Any

from tests.sentry.ci_scan._shell_tokens import base, commands

MATRIX_NAME = "{key} (py${{{{ matrix.python }}}})"
PART_NAME = "pytest part ${{ matrix.part }} (py${{ matrix.python }})"
# The one `if` a merge job may carry, and only with the step below for every job it needs.
ALWAYS_IF = "${{ always() }}"
NEED_PASSED = 'test "${{{{ needs.{need}.result }}}}" = success'


def part_count(job: dict[str, Any]) -> int:
    """N when the job's matrix runs every part 1..N, else 0."""
    matrix = (job.get("strategy") or {}).get("matrix") or {}
    parts = matrix.get("part")
    if not isinstance(parts, list) or parts != list(range(1, len(parts) + 1)):
        return 0
    return 0 if {"include", "exclude"} & set(matrix) else len(parts)


def supported_matrix(key: str, job: dict[str, Any], minors: list[str]) -> bool:
    """The supported Pythons, alone or crossed with every part, under the matching job name."""
    matrix = (job.get("strategy") or {}).get("matrix")
    name = str(job.get("name", ""))
    if matrix == {"python": minors}:
        return name == MATRIX_NAME.format(key=key)
    return (
        part_count(job) > 1
        and set(matrix) == {"python", "part"}
        and matrix["python"] == minors
        and name == PART_NAME
    )


def reports_every_need(job: dict[str, Any], needs: list[str]) -> bool:
    """`if: always()` with, for each needed job, a step that fails unless it succeeded. A job that
    is skipped would count as a passed check, so anything less is a finding."""
    if str(job.get("if", "")).strip() != ALWAYS_IF or "continue-on-error" in job:
        return False
    runs = {
        str(step.get("run", "")).strip()
        for step in job.get("steps", [])
        if not {"if", "continue-on-error"} & set(step)
    }
    return bool(needs) and all(NEED_PASSED.format(need=n) in runs for n in needs)


def part_findings(workflows: dict[str, dict[Any, Any]]) -> list[str]:
    """P2: a pytest command that runs a part sits in a job that runs every part, and the serial
    pass is never split."""
    out = []
    for name, doc in workflows.items():
        for key, job in doc.get("jobs", {}).items():
            count = part_count(job)
            want = f"${{{{ matrix.part }}}}/{count}"
            for step in job.get("steps", []):
                for cmd in commands(step.get("run", "")):
                    given = _part_values(cmd)
                    if not given or not any(base(token) == "pytest" for token in cmd):
                        continue
                    if given != [want] or not count:
                        out.append(f"P2 {name}:{key}: --part does not cover every part")
                    if "serial" in cmd:
                        out.append(f"P2 {name}:{key}: the serial pass is split into parts")
    return out


def _part_values(cmd: list[str]) -> list[str]:
    spaced = [cmd[i + 1] for i, token in enumerate(cmd[:-1]) if token == "--part"]
    return spaced + [t.removeprefix("--part=") for t in cmd if t.startswith("--part=")]
