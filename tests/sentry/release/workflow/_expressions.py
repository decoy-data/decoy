"""A reader of the GitHub Actions expressions and job rules `release.yml` uses.

It covers literals in single quotes, dotted names, `!`, `==`, `!=`, `&&`, `||`, parentheses and
calls, with the GitHub rules that matter here: strings compare without case, an absent value is an
empty string, and a job condition that calls no status function also needs every job above it, at
any depth, to have succeeded. Any other text is an error, so a new form cannot pass unread.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Mapping
from typing import Any

_TOKEN = re.compile(
    r"\s*(?:(?P<text>'(?:[^']|'')*')|(?P<op>==|!=|&&|\|\||[!(),])|(?P<name>[A-Za-z_][\w.-]*))"
)
_STATUS = re.compile(r"\b(?:success|failure|cancelled|always)\(\)")
_SPAN = re.compile(r"\$\{\{(.*?)\}\}", re.S)
Functions = Mapping[str, Callable[..., Any]]


def _tokens(text: str) -> list[tuple[str, str]]:
    found, at = [], 0
    text = text.strip()
    while at < len(text):
        match = _TOKEN.match(text, at)
        if match is None:
            raise ValueError(f"not an expression this reader knows: {text[at:]}")
        found.append((str(match.lastgroup), match.group(str(match.lastgroup))))
        at = match.end()
    return found


def _equal(left: object, right: object) -> bool:
    if isinstance(left, str) and isinstance(right, str):
        return left.lower() == right.lower()
    return bool(left == right)


class _Reader:
    def __init__(self, text: str, context: Mapping[str, Any], functions: Functions) -> None:
        self.tokens = _tokens(text)
        self.context, self.functions = context, functions

    def _take(self, *wanted: str) -> str | None:
        if self.tokens and self.tokens[0][0] == "op" and self.tokens[0][1] in wanted:
            return self.tokens.pop(0)[1]
        return None

    def _need(self, wanted: str) -> None:
        if self._take(wanted) is None:
            raise ValueError(f"expected {wanted}")

    def any_of(self) -> object:
        value = self.all_of()
        while self._take("||"):
            right = self.all_of()
            value = value or right
        return value

    def all_of(self) -> object:
        value = self.compared()
        while self._take("&&"):
            right = self.compared()
            value = value and right
        return value

    def compared(self) -> object:
        value = self.single()
        while found := self._take("==", "!="):
            value = _equal(value, self.single()) is (found == "==")
        return value

    def single(self) -> object:
        if self._take("!"):
            return not self.single()
        if self._take("("):
            value = self.any_of()
            self._need(")")
            return value
        kind, text = self.tokens.pop(0)
        if kind == "text":
            return text[1:-1].replace("''", "'")
        if kind != "name":
            raise ValueError(f"unexpected {text}")
        return self._call(text) if self._take("(") else self._lookup(text)

    def _call(self, name: str) -> object:
        given = []
        while not self._take(")"):
            given.append(self.any_of())
            self._take(",")
        return self.functions[name](*given)

    def _lookup(self, name: str) -> object:
        root, *rest = name.split(".")
        value: Any = self.context[root]
        for part in rest:
            value = value.get(part, "") if isinstance(value, Mapping) else ""
        return value


def evaluate(text: str, context: Mapping[str, Any], functions: Functions | None = None) -> object:
    known = {"startsWith": lambda a, b: str(a).lower().startswith(str(b).lower())}
    reader = _Reader(text, context, {**known, **(functions or {})})
    value = reader.any_of()
    if reader.tokens:
        raise ValueError("text after the expression")
    return value


def fill(text: str, context: Mapping[str, Any]) -> str:
    """``text`` with every `${{ }}` replaced by its value."""
    return _SPAN.sub(lambda m: str(evaluate(m.group(1), context)), text)


def needed(job: Mapping[str, Any]) -> list[str]:
    needs = job.get("needs", [])
    return [needs] if isinstance(needs, str) else list(needs)


def _above(jobs: Mapping[str, Any], job: str) -> set[str]:
    direct = set(needed(jobs[job]))
    return direct.union(*(_above(jobs, name) for name in direct)) if direct else set()


def job_runs(
    jobs: Mapping[str, Any],
    job: str,
    context: Mapping[str, Any],
    results: Mapping[str, str],
    outputs: Mapping[str, Mapping[str, str]],
    *,
    cancelled: bool = False,
) -> bool:
    """Whether GitHub starts ``job``. ``results`` and ``outputs`` are those of the jobs before it;
    only the jobs in its own `needs` are visible to its condition."""
    states = [results[name] for name in _above(jobs, job)]
    good = not cancelled and all(state == "success" for state in states)
    condition = jobs[job].get("if")
    if condition is None:
        return good
    seen = {n: {"result": results[n], "outputs": outputs.get(n, {})} for n in needed(jobs[job])}
    functions = {
        "success": lambda: good,
        "failure": lambda: "failure" in states,
        "cancelled": lambda: cancelled,
        "always": lambda: True,
    }
    value = bool(evaluate(str(condition), {**context, "needs": seen}, functions))
    return value if _STATUS.search(str(condition)) else good and value


def simulate(
    doc: Mapping[str, Any],
    context: Mapping[str, Any],
    *,
    outcomes: Mapping[str, str] | None = None,
    outputs: Mapping[str, Mapping[str, str]] | None = None,
    cancelled: bool = False,
) -> dict[str, str]:
    """The result of every job of one run. A job that starts ends as ``outcomes`` says, else in
    success."""
    jobs, results = doc["jobs"], {}
    for job in jobs:
        runs = job_runs(jobs, job, context, results, outputs or {}, cancelled=cancelled)
        results[job] = (outcomes or {}).get(job, "success") if runs else "skipped"
    return results
