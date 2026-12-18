"""Sentry: CLI code copies exception text into other values; the count only goes down (F31 AC3a).

A copy is exception text moved into a raise message, return value, log call or other sink (rules
in ``_exc_copies.py``). The pin is the registered baseline ``cli-exception-text-copies``: one
entry per site key (``file::function::form::sink``) with its multiplicity as ``max``. The registry
check in ``tests/sentry/test_baseline_registry.py`` compares key sets only, so this file compares
the count of every key as well. The merge-base ratchet (``scripts/dev/ratchet_check.py``) refuses
a new key and a raised ``max``, so a swap of one site for another fails even when the total holds.

A removed copy needs its entry lowered or deleted in the same change. Never raise an entry to
pass: render the cause by type or label instead.

Failure text names the file, the function and the rule. It never prints source text.
"""

from __future__ import annotations

import json
import re
import subprocess
import sys
from pathlib import Path

import pytest
from tests.sentry import _ratchet
from tests.sentry.cli_text import _exc_copies as scanner
from tests.sentry.cli_text._exc_copies import scan_source, scan_tree

ROOT = scanner.ROOT
SENTRY_ID = "cli-exception-text-copies"
BASELINE_REL = f"tests/sentry/baselines/{SENTRY_ID}.json"
REGISTRY_REL = "scripts/dev/sentry_registry.toml"
SCRIPT = ROOT / "scripts" / "dev" / "ratchet_check.py"
# The first inventory: 90 plain copies plus 19 through an alias (R2). It may only fall from here.
FIRST_INVENTORY = 109
CANARY = "DECOY_CANARY_F31_7Q4Z"


def recorded() -> dict[str, int]:
    return {k: int(e["max"]) for k, e in _ratchet.load_allowlist(SENTRY_ID).items()}


def differences(live: dict[str, int], pinned: dict[str, int]) -> list[str]:
    """One line per key whose live count is not its recorded ``max``. Keys only, no source."""
    out = []
    for key in sorted(live.keys() | pinned.keys()):
        got, want = live.get(key, 0), pinned.get(key, 0)
        if got > want:
            out.append(f"{key}: {got} live, {want} recorded; new copy of exception text")
        elif got < want:
            out.append(f"{key}: {got} live, {want} recorded; lower or delete the entry")
    return out


def audit_live(root: Path = scanner.SRC) -> dict[str, int]:
    return scanner.audit_census(scan_tree(root))


# ---- X2: the live census equals the baseline, key by key and count by count ---------------------


def test_live_counts_equal_the_recorded_max_of_every_key() -> None:
    assert differences(audit_live(), recorded()) == []


def test_every_entry_carries_an_integer_max_of_at_least_one() -> None:
    for key, entry in _ratchet.load_allowlist(SENTRY_ID).items():
        assert type(entry.get("max")) is int and entry["max"] >= 1, key


# ---- X7: the first inventory, and no extra bucket ------------------------------------------------


def test_the_baseline_holds_at_most_the_first_inventory() -> None:
    assert sum(recorded().values()) <= FIRST_INVENTORY


def test_the_extra_bucket_is_empty_and_never_baselined() -> None:
    extra = [c for c in scan_tree(scanner.SRC) if c.bucket == "extra"]
    assert [(c.file, c.func, c.form) for c in extra] == []
    assert all(not k.startswith("extra::") for k in recorded())
    assert {c.bucket for c in scan_tree(scanner.SRC) if c.key in recorded()} <= {"audit"}


# ---- X8: every kept copy names a K reason and no copy reaches a terminal --------------------------

# AC3b: the 18 copies that stay are each a K1 to K4 case. The pin only falls from here.
KEPT_KEYS, KEPT_COPIES = 17, 18
K_REASON = re.compile(r"K[1-4]: \S.{14,}")


def entry_problems(entries: dict[str, dict]) -> list[str]:
    """One line per entry without an exact K1 to K4 token and an explanation, or on a terminal sink."""
    out = []
    for key in sorted(entries):
        if not K_REASON.fullmatch(entries[key].get("reason", "")):
            out.append(f"{key}: reason must start with K1, K2, K3 or K4 and explain the case")
        if key.endswith("::terminal"):
            out.append(f"{key}: a copy that reaches a terminal sink may not be baselined")
    return out


def test_every_live_entry_names_a_k_reason_and_none_reaches_a_terminal() -> None:
    assert entry_problems(_ratchet.load_allowlist(SENTRY_ID)) == []


def test_the_final_census_is_at_most_17_keys_and_18_copies() -> None:
    live = audit_live()
    assert len(live) <= KEPT_KEYS and sum(live.values()) <= KEPT_COPIES


@pytest.mark.parametrize(
    "reason",
    [
        "legacy copy of exception text recorded when the F31 copy ratchet landed",
        "K10: the producer takes no dataset or pipeline config value at all",
        "K5: the producer takes no dataset or pipeline config value at all",
        "K3:",
        "K3: short",
        "the producer takes no dataset value. K3",
    ],
)
def test_a_legacy_or_unknown_reason_is_refused(reason: str) -> None:
    problems = entry_problems({"cli/a.py::f::str(exc)::raise": {"reason": reason, "max": 1}})
    assert len(problems) == 1 and "reason must start with" in problems[0]


def test_a_terminal_sink_is_refused_even_with_a_k_reason() -> None:
    good = "K3: the producer takes no dataset or pipeline config value at all"
    problems = entry_problems({"cli/a.py::f::str(exc)::terminal": {"reason": good, "max": 1}})
    assert problems == [
        "cli/a.py::f::str(exc)::terminal: a copy that reaches a terminal sink may not be baselined"
    ]


def test_an_exact_k_reason_off_a_terminal_passes() -> None:
    for token in ("K1", "K2", "K3", "K4"):
        reason = f"{token}: the producer takes no dataset or pipeline config value at all"
        assert entry_problems({"cli/a.py::f::str(exc)::raise": {"reason": reason}}) == []


# ---- X6: seeds inside an existing key, on a scratch source tree ---------------------------------

ONE = "def f(x):\n    try:\n        return x()\n    except ValueError as exc:\n        raise RuntimeError(str(exc))\n"


def _scratch(tmp_path: Path, body: str) -> Path:
    root = tmp_path / "src"
    root.mkdir(exist_ok=True)
    (root / "m.py").write_text(body, encoding="utf-8")
    return root


def test_a_second_copy_under_the_same_key_fails(tmp_path: Path) -> None:
    pinned = audit_live(_scratch(tmp_path, ONE))
    assert pinned == {"m.py::f::str(exc)::raise": 1}
    twice = ONE.replace(
        "        raise RuntimeError(str(exc))\n",
        "        if x:\n            raise RuntimeError(str(exc))\n        raise RuntimeError(str(exc))\n",
    )
    problems = differences(audit_live(_scratch(tmp_path, twice)), pinned)
    assert problems and "m.py::f::str(exc)::raise" in problems[0]
    assert "2 live, 1 recorded" in problems[0]


def test_one_of_two_copies_removed_fails_until_max_is_lowered(tmp_path: Path) -> None:
    twice = ONE.replace(
        "        raise RuntimeError(str(exc))\n",
        "        if x:\n            raise RuntimeError(str(exc))\n        raise RuntimeError(str(exc))\n",
    )
    pinned = audit_live(_scratch(tmp_path, twice))
    assert pinned == {"m.py::f::str(exc)::raise": 2}
    problems = differences(audit_live(_scratch(tmp_path, ONE)), pinned)
    assert len(problems) == 1 and "lower or delete the entry" in problems[0]
    lowered = {"m.py::f::str(exc)::raise": 1}
    assert differences(audit_live(_scratch(tmp_path, ONE)), lowered) == []


def test_a_copy_moved_to_another_function_is_a_new_key(tmp_path: Path) -> None:
    pinned = audit_live(_scratch(tmp_path, ONE))
    moved = ONE.replace("def f(", "def g(")
    problems = differences(audit_live(_scratch(tmp_path, moved)), pinned)
    assert len(problems) == 2  # the old key is stale and the new key has no entry


def test_a_moved_line_changes_nothing(tmp_path: Path) -> None:
    pinned = audit_live(_scratch(tmp_path, ONE))
    padded = "\n\n# padding\n" + ONE
    assert differences(audit_live(_scratch(tmp_path, padded)), pinned) == []


# ---- X5: the failure text holds keys, never the copied expression --------------------------------


def test_failure_text_never_holds_the_copied_expression(tmp_path: Path) -> None:
    seeded = ONE.replace("str(exc)", f'f"{CANARY} {{exc}}"')
    assert CANARY in seeded
    problems = differences(audit_live(_scratch(tmp_path, seeded)), {})
    assert problems, "the seed must be found"
    text = "\n".join(problems)
    assert "m.py::f::f{exc}::raise" in text
    assert CANARY not in text
    assert all(CANARY not in c.key for c in scan_source(seeded, "m.py"))


# ---- X3: every copy shape is found once, every non-copy shape is not ----------------------------

_EXC = "try:\n    pass\nexcept ValueError as exc:\n    {body}\n"
_LOG = "import logging\nlog = logging.getLogger('x')\n"
AUDIT_SEEDS = {
    "str(exc)": _EXC.format(body="x = str(exc)"),
    "repr(exc)": _EXC.format(body="x = repr(exc)"),
    "format(exc)": _EXC.format(body="x = format(exc)"),
    "f{exc}": _EXC.format(body='x = f"a {exc}"'),
    "f{exc}!r": _EXC.format(body='x = f"a {exc!r}"'),
    "%exc": _EXC.format(body='x = "a %s" % exc'),
    "exc.args": _EXC.format(body="x = exc.args"),
    "exc.message": _EXC.format(body="x = exc.message"),
    "traceback": "import traceback\ntry:\n    pass\nexcept ValueError:\n    x = traceback.format_exc()\n",
}
SPELLING_SEEDS = {
    "quoted annotation": ('def render(failure: "LangError"):\n    return f"{failure}"\n', "audit"),
    "fatal with exc_info": (
        _LOG + "log.fatal('failed', exc_info=True)\n",
        "extra",
    ),
    "receiver not spelled log": (
        "import logging\naudit = logging.getLogger('x')\naudit.warning('x', exc_info=True)\n",
        "extra",
    ),
    "bare imported exception": (
        "from logging import exception\n" + _EXC.format(body="exception('failed')"),
        "extra",
    ),
    "aliased traceback import": (
        "from traceback import format_exc as format_failure\n"
        "try:\n    pass\nexcept ValueError:\n    x = format_failure()\n",
        "audit",
    ),
    "alias used after the handler": (
        "def f(cmd):\n    failure = None\n    try:\n        pass\n"
        "    except LayoutError as exc:\n        failure = exc\n"
        "    cmd.fail(str(failure), code=2)\n",
        "audit",
    ),
    "alias chain": (
        "def f(cmd):\n    try:\n        pass\n    except LayoutError as exc:\n"
        "        a = exc\n    b = a\n    cmd.fail(f'{b}')\n",
        "audit",
    ),
    "annotated alias": (
        "def f():\n    try:\n        pass\n    except ValueError as exc:\n"
        "        saved: Exception = exc\n    return str(saved)\n",
        "audit",
    ),
    "tuple alias": (
        "def f():\n    try:\n        pass\n    except ValueError as exc:\n"
        "        code, saved = 1, exc\n    return str(saved)\n",
        "audit",
    ),
    "walrus alias": (
        "def f():\n    try:\n        pass\n    except ValueError as exc:\n"
        "        if (saved := exc):\n            pass\n    return str(saved)\n",
        "audit",
    ),
    "nonlocal alias": (
        "def f():\n    saved = None\n    def inner():\n        nonlocal saved\n"
        "        try:\n            pass\n        except ValueError as exc:\n            saved = exc\n"
        "    return str(saved)\n",
        "audit",
    ),
    "parameter reassigned from an exception": (
        "def f(cmd, failure=None):\n    try:\n        pass\n    except ValueError as exc:\n"
        "        failure = exc\n    cmd.fail(str(failure))\n",
        "audit",
    ),
    "tuple alias pairs by position": (
        "def f():\n    try:\n        pass\n    except ValueError as exc:\n"
        "        saved, code = exc, 2\n    return str(saved)\n",
        "audit",
    ),
    "module alias traceback": (
        "import traceback as tb\ntry:\n    pass\nexcept ValueError:\n    x = tb.format_exc()\n",
        "audit",
    ),
}
EXTRA_SEEDS = {
    "logger.exception": _LOG + _EXC.format(body="log.exception('failed')"),
    "exc_info": _LOG + _EXC.format(body="log.warning('failed', exc_info=True)"),
    "stack_info": _LOG + _EXC.format(body="log.warning('failed', stack_info=True)"),
}
NOT_COPIES = {
    "type name": _EXC.format(body="x = type(exc).__name__"),
    "code": _EXC.format(body="x = exc.code"),
    "isinstance": _EXC.format(body="x = isinstance(exc, KeyError)"),
    "raise from": _EXC.format(body="raise RuntimeError('x') from exc"),
    "label_of": _EXC.format(body="x = label_of(exc)"),
    "message_of": _EXC.format(body="x = message_of(exc)"),
    "render_failure": _EXC.format(body="x = render_failure(exc)"),
    "safe_error_label": _EXC.format(body="x = safe_error_label(exc)"),
    "class_label": _EXC.format(body="x = class_label(exc)"),
    "exc_info false": _LOG + _EXC.format(body="log.warning('failed', exc_info=False)"),
    "stack_info false": _LOG + _EXC.format(body="log.warning('failed', stack_info=False)"),
    "exception outside a handler": _LOG + "log.exception('failed')\n",
    "other name": "def g(value):\n    return str(value)\n",
}


@pytest.mark.parametrize("name", sorted(AUDIT_SEEDS))
def test_each_audit_shape_is_found_once(name: str) -> None:
    (copy,) = scan_source(AUDIT_SEEDS[name])
    assert copy.bucket == "audit"
    assert copy.form.startswith(name.split("!")[0])


@pytest.mark.parametrize("name", sorted(SPELLING_SEEDS))
def test_a_copy_is_found_whatever_its_spelling(name: str) -> None:
    source, bucket = SPELLING_SEEDS[name]
    (copy,) = scan_source(source)
    assert copy.bucket == bucket


def test_a_name_assigned_from_a_plain_value_is_not_an_exception_alias() -> None:
    assert scan_source("def f(items):\n    last = items\n    return str(last)\n") == []


def test_tuple_alias_marks_only_the_paired_target() -> None:
    src = (
        "def f():\n    try:\n        pass\n    except ValueError as exc:\n"
        "        saved, code = exc, 2\n        return str(code)\n"
    )
    assert scan_source(src) == []


@pytest.mark.parametrize("assign", ["a, b = exc", "*a, b = exc, 2", "a, *b = exc, 2"])
def test_an_unpaired_tuple_target_marks_every_name(assign: str) -> None:
    src = (
        "def f():\n    try:\n        pass\n    except ValueError as exc:\n"
        f"        {assign}\n    return str(b)\n"
    )
    assert len(scan_source(src)) == 1


def test_a_string_annotation_that_is_not_python_is_not_an_exception_name() -> None:
    assert scan_source('def f(x: "not valid ("):\n    return str(x)\n') == []


@pytest.mark.parametrize("name", sorted(EXTRA_SEEDS))
def test_each_log_form_is_found_once_in_the_extra_bucket(name: str) -> None:
    (copy,) = scan_source(EXTRA_SEEDS[name])
    assert (copy.bucket, copy.form, copy.sink) == ("extra", name, "log")


@pytest.mark.parametrize("name", sorted(NOT_COPIES))
def test_each_non_copy_shape_is_not_found(name: str) -> None:
    assert scan_source(NOT_COPIES[name]) == []


@pytest.mark.parametrize("pname", ["exc", "err", "e", "error", "ex", "exception", "cause", "inner"])
def test_parameter_name_entry(pname: str) -> None:
    (copy,) = scan_source(f"def f({pname}):\n    return str({pname})\n")
    assert (copy.binding, copy.bucket, copy.func) == ("param", "audit", "f")


def test_annotated_parameter_is_an_exception_name() -> None:
    (copy,) = scan_source("def f(boom: ValueError):\n    return f'{boom}'\n")
    assert copy.binding == "param"


def test_seed_sinks() -> None:
    src = (
        _LOG
        + "def f(exc):\n    log.error('%s', str(exc))\n    print(str(exc))\n"
        + "    d = {'k': str(exc)}\n    raise ValueError(str(exc))\n"
    )
    assert [c.sink for c in scan_source(src)] == ["log", "terminal", "dict", "raise"]


def test_key_has_no_line_number_and_names_the_function() -> None:
    (copy,) = scan_source("class A:\n    def m(self, exc):\n        return str(exc)\n", "a.py")
    assert copy.key == "a.py::A.m::str(exc)::return"


def test_typed_lists_match_the_rule_sets() -> None:
    assert {"exc", "err", "e", "error", "ex", "exception", "cause", "inner"} == scanner.PARAM_NAMES
    assert {"args", "message", "msg", "detail"} <= scanner.TEXT_ATTRS
    assert {"format_exc", "format_exception", "print_exc"} <= scanner.TRACEBACK


# ---- the registry row and the merge-base ratchet (X4) -------------------------------------------


def test_the_pin_is_registered_with_the_merge_base_ratchet() -> None:
    reg = (ROOT / REGISTRY_REL).read_text(encoding="utf-8")
    rows, findings = _ratchet.parse_registry(reg)
    assert findings == []
    assert rows[SENTRY_ID] == BASELINE_REL


REGISTRY_ROW = f'[[sentry]]\nid = "{SENTRY_ID}"\nbaseline = "{BASELINE_REL}"\nkind = "from_scan"\n'


def _git(repo: Path, *args: str) -> None:
    subprocess.run(
        ["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@t", *args],
        check=True,
        capture_output=True,
    )


# X4 uses its own fixed entries (counts 1 and 2), so it still works when the live baseline is
# down to counts of 1 or is empty.
SCRATCH_REASON = "legacy copy of exception text recorded for the scratch ratchet"
SCRATCH_ENTRIES = {
    "cli/a.py::f::str(exc)::raise": {"reason": SCRATCH_REASON, "max": 1},
    "cli/b.py::g::str(exc)::return": {"reason": SCRATCH_REASON, "max": 2},
}
TWO_KEY = "cli/b.py::g::str(exc)::return"
ONE_KEY = "cli/a.py::f::str(exc)::raise"


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    _git(tmp_path, "init", "-q", "-b", "main")
    (tmp_path / "tests/sentry/baselines").mkdir(parents=True)
    (tmp_path / "scripts/dev").mkdir(parents=True)
    (tmp_path / REGISTRY_REL).write_text(REGISTRY_ROW, encoding="utf-8")
    doc = {"sentry_id": SENTRY_ID, "created_in": "F31-AC3a", "entries": SCRATCH_ENTRIES}
    (tmp_path / BASELINE_REL).write_text(json.dumps(doc), encoding="utf-8")
    _git(tmp_path, "add", "-A")
    _git(tmp_path, "commit", "-q", "-m", "base")
    return tmp_path


def _check(repo: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(SCRIPT), "--root", str(repo), "--base", "HEAD"],
        capture_output=True,
        text=True,
    )


def _head(repo: Path) -> dict:
    return json.loads((repo / BASELINE_REL).read_text(encoding="utf-8"))


def _write(repo: Path, doc: dict) -> None:
    (repo / BASELINE_REL).write_text(json.dumps(doc), encoding="utf-8")


def test_the_unchanged_baseline_passes(repo: Path) -> None:
    res = _check(repo)
    assert res.returncode == 0, res.stdout + res.stderr


def test_a_new_key_is_rejected(repo: Path) -> None:
    doc = _head(repo)
    key = "cli/new.py::g::str(exc)::raise"
    doc["entries"][key] = {"reason": SCRATCH_REASON, "max": 1}
    _write(repo, doc)
    res = _check(repo)
    assert res.returncode == 1
    assert key in res.stdout + res.stderr


def test_a_raised_max_is_rejected(repo: Path) -> None:
    doc = _head(repo)
    key = ONE_KEY
    doc["entries"][key]["max"] += 1
    _write(repo, doc)
    res = _check(repo)
    assert res.returncode == 1
    assert key in res.stdout + res.stderr


def test_one_key_swapped_for_another_is_rejected_though_the_total_holds(repo: Path) -> None:
    doc = _head(repo)
    old = ONE_KEY
    entry = doc["entries"].pop(old)
    new = "cli/swapped.py::g::str(exc)::raise"
    doc["entries"][new] = entry
    _write(repo, doc)
    res = _check(repo)
    assert res.returncode == 1
    assert new in res.stdout + res.stderr


def test_a_lowered_max_passes(repo: Path) -> None:
    doc = _head(repo)
    doc["entries"][TWO_KEY]["max"] -= 1
    _write(repo, doc)
    res = _check(repo)
    assert res.returncode == 0, res.stdout + res.stderr


def test_a_deleted_key_passes(repo: Path) -> None:
    doc = _head(repo)
    doc["entries"].pop(ONE_KEY)
    _write(repo, doc)
    res = _check(repo)
    assert res.returncode == 0, res.stdout + res.stderr
