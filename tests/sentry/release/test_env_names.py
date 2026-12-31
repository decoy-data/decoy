"""ENV-FREEZE C1: every `DECOY_*` name the CLI reads has a tier span in `docs/release/frozen-surfaces.md`.

The map's one "Environment variables" row lists `` `DECOY_X: public` `` or `` `DECOY_X: internal` ``
spans. The sentry reads the code and fails on a name with no span, a span with no read, a name with two
tiers, a tier outside `public`/`internal`, and any code span that does not parse.

A name counts only at a read site, never because a string spells it. Python (AST over `src/decoy`):
`os.environ.get/pop/setdefault`, `os.getenv`, `os.environ[...]`, `X in os.environ`, the first argument of
each public reader in `decoy._env_flags` (found from that module, not listed here), and an `envvar=`
keyword. A key may be a literal, a module-level string constant, a loop variable bound to a literal tuple
or list, or a field of a record class that a call fills (`env_str(pin.env_name, "")`, with the field read
from the `_Pin(...)` call by position or keyword). The receiver of `.get` may be `os.environ`, a
conditional with `os.environ` as a branch, or a name assigned from either in the same scope. Installers:
`$DECOY_X` / `${DECOY_X...}` in `.sh` and `$env:DECOY_X` in `.ps1`, outside comments and not as an
assignment target.

Named limits: a name built at run time (an f-string) is not seen; a quote or heredoc that spans lines
can confuse the installer comment scan. The census found neither.

Seeded mutations (each turns the named tests red): drop the loop-variable resolution
(`test_the_scan_finds_the_known_names`, `test_the_real_map_is_clean`); drop the record-field resolution
(same two); delete a span (`test_the_real_map_is_clean`); skip the stale check
(`test_a_stale_span_is_found`); drop the tier-set check (`test_a_bad_tier_is_found`); parse only
`(public|internal)` (`test_an_unparsed_span_is_found`); remove the shell scan or the ps1 scan
(`test_installer_reads_are_found`); count every module-level list string as a read
(`test_python_names_in_all_are_not_env_names`); count every full-match literal as a read
(`test_a_diagnostic_constant_is_not_a_read`).
"""

from __future__ import annotations

import ast
import re
from collections.abc import Iterable, Iterator, Mapping
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
MAP = ROOT / "docs" / "release" / "frozen-surfaces.md"
ROW_SURFACE = "Environment variables"
TIERS = ("public", "internal")
NAME = re.compile(r"DECOY_[A-Z0-9_]+")
SPAN = re.compile(rf"({NAME.pattern}): ([A-Za-z0-9_-]+)")
# Names that prove each read shape is live. The scan is the source of truth; this only checks it sees them.
KNOWN = {
    "DECOY_HOME",  # os.environ.get
    "DECOY_PROJECT",  # os.environ.get
    "DECOY_MASTER_KEY",  # envvar= keyword
    "DECOY_LOCAL_BUNDLE",  # install.sh only
    "DECOY_MAX_MEMORY",  # 6-field loop tuple, 4th field a constant
    "DECOY_THREADS",
    "DECOY_RELEASE_PUBKEY_FILE",  # _Pin(...) 3rd positional argument
    "DECOY_RELEASE_BACKUP_PUBKEY_FILE",
    "DECOY_LIBRARY",  # .get on a conditional with os.environ
    "DECOY_NOTIFY_SMTP_PORT",  # a decoy._env_flags reader
}
EXPECTED_COUNT = 26


def _union(sets: Iterable[set[str]]) -> set[str]:
    out: set[str] = set()
    for s in sets:
        out |= s
    return out


def _readers(flags_text: str) -> frozenset[str]:
    """Public functions of `decoy._env_flags` whose first parameter is `name`."""
    return frozenset(
        n.name
        for n in ast.parse(flags_text).body
        if isinstance(n, ast.FunctionDef)
        and not n.name.startswith("_")
        and n.args.args
        and n.args.args[0].arg == "name"
    )


def _call_name(call: ast.Call) -> str | None:
    f = call.func
    return f.id if isinstance(f, ast.Name) else f.attr if isinstance(f, ast.Attribute) else None


class _Index:
    """Module constants, record classes and their constructor calls, across every module."""

    def __init__(self, trees: list[ast.Module]) -> None:
        self.parent: dict[int, ast.AST] = {}
        self.consts: dict[str, str] = {}
        self.fields: dict[str, list[str]] = {}
        self.calls: dict[str, list[ast.Call]] = {}
        for tree in trees:
            for node in ast.walk(tree):
                for child in ast.iter_child_nodes(node):
                    self.parent[id(child)] = node
                if isinstance(node, ast.Call) and (name := _call_name(node)):
                    self.calls.setdefault(name, []).append(node)
                if isinstance(node, ast.ClassDef):
                    self.fields[node.name] = [
                        s.target.id
                        for s in node.body
                        if isinstance(s, ast.AnnAssign) and isinstance(s.target, ast.Name)
                    ]
            for stmt in tree.body:
                self._constant(stmt)

    def _constant(self, stmt: ast.stmt) -> None:
        if isinstance(stmt, ast.Assign) and len(stmt.targets) == 1:
            target, value = stmt.targets[0], stmt.value
        elif isinstance(stmt, ast.AnnAssign) and stmt.value is not None:
            target, value = stmt.target, stmt.value
        else:
            return
        if (
            isinstance(target, ast.Name)
            and isinstance(value, ast.Constant)
            and isinstance(value.value, str)
            and NAME.fullmatch(value.value)
        ):
            old = self.consts.setdefault(target.id, value.value)
            assert old == value.value, f"two modules bind {target.id} to different names"

    def ancestors(self, node: ast.AST) -> Iterator[ast.AST]:
        while id(node) in self.parent:
            node = self.parent[id(node)]
            yield node

    def resolve(self, node: ast.AST) -> set[str]:
        """The `DECOY_*` names a key expression can hold."""
        if isinstance(node, ast.Constant):
            ok = isinstance(node.value, str) and NAME.fullmatch(node.value)
            return {node.value} if ok else set()
        if isinstance(node, ast.Name):
            loop = self._loop_values(node)
            if loop is not None:
                return loop
            return {self.consts[node.id]} if node.id in self.consts else set()
        if isinstance(node, ast.Attribute):
            const = {self.consts[node.attr]} if node.attr in self.consts else set()
            return self._field_values(node.attr) | const
        return set()

    def _loop_values(self, name: ast.Name) -> set[str] | None:
        """The names a loop variable takes over a literal tuple or list; None when not loop-bound."""
        for anc in self.ancestors(name):
            binders: list[tuple[ast.expr, ast.expr]] = []
            if isinstance(anc, ast.For):
                binders.append((anc.target, anc.iter))
            elif isinstance(anc, (ast.ListComp, ast.SetComp, ast.GeneratorExp, ast.DictComp)):
                binders += [(g.target, g.iter) for g in anc.generators]
            for target, iterable in binders:
                values = self._bound(name.id, target, iterable)
                if values is not None:
                    return values
        return None

    def _bound(self, ident: str, target: ast.expr, iterable: ast.expr) -> set[str] | None:
        if not isinstance(iterable, (ast.Tuple, ast.List)):
            return None
        if isinstance(target, ast.Name) and target.id == ident:
            return _union(self.resolve(e) for e in iterable.elts)
        if isinstance(target, (ast.Tuple, ast.List)):
            for i, t in enumerate(target.elts):
                if isinstance(t, ast.Name) and t.id == ident:
                    rows = [
                        e.elts[i]
                        for e in iterable.elts
                        if isinstance(e, (ast.Tuple, ast.List)) and len(e.elts) > i
                    ]
                    return _union(self.resolve(r) for r in rows)
        return None

    def _field_values(self, attr: str) -> set[str]:
        """What `attr` holds in every call of a record class that declares it (position or keyword)."""
        found: set[str] = set()
        for cls, fields in self.fields.items():
            if attr not in fields:
                continue
            index = fields.index(attr)
            for call in self.calls.get(cls, []):
                head = call.args[: index + 1]
                if index < len(call.args) and not any(isinstance(a, ast.Starred) for a in head):
                    found |= self.resolve(call.args[index])
                found |= _union(self.resolve(k.value) for k in call.keywords if k.arg == attr)
        return found

    def env_like(self, node: ast.AST) -> bool:
        """True for `os.environ`, a conditional with it as a branch, or a name assigned from either."""
        if isinstance(node, ast.Attribute):
            return node.attr == "environ"
        if isinstance(node, ast.IfExp):
            return self.env_like(node.body) or self.env_like(node.orelse)
        if isinstance(node, ast.Name):
            if node.id == "environ":
                return True
            scope = next(
                (a for a in self.ancestors(node) if isinstance(a, (ast.FunctionDef, ast.Module))),
                None,
            )
            return scope is not None and any(
                isinstance(s, ast.Assign)
                and any(isinstance(t, ast.Name) and t.id == node.id for t in s.targets)
                and self.env_like(s.value)
                for s in ast.walk(scope)
            )
        return False


def python_names(sources: Mapping[str, str], readers: frozenset[str]) -> set[str]:
    """The `DECOY_*` names read at a Python read site in `sources` (path to text)."""
    trees = [ast.parse(t) for t in sources.values()]
    index = _Index(trees)
    found: set[str] = set()
    for tree in trees:
        for node in ast.walk(tree):
            if isinstance(node, ast.Call):
                name, f = _call_name(node), node.func
                on_env = (
                    isinstance(f, ast.Attribute)
                    and name in ("get", "pop", "setdefault")
                    and index.env_like(f.value)
                )
                if node.args and (on_env or name == "getenv" or name in readers):
                    found |= index.resolve(node.args[0])
                for kw in node.keywords:
                    if kw.arg == "envvar":
                        many = isinstance(kw.value, (ast.List, ast.Tuple))
                        values = kw.value.elts if many else [kw.value]  # type: ignore[union-attr]
                        found |= _union(index.resolve(v) for v in values)
            elif (
                isinstance(node, ast.Subscript)
                and isinstance(node.ctx, ast.Load)
                and index.env_like(node.value)
            ):
                found |= index.resolve(node.slice)
            elif (
                isinstance(node, ast.Compare)
                and isinstance(node.ops[0], (ast.In, ast.NotIn))
                and index.env_like(node.comparators[0])
            ):
                found |= index.resolve(node.left)
    return found


def _code_part(line: str, escape: str) -> str:
    """The line up to an unquoted `#` that starts a word (a comment in both shells)."""
    quote = ""
    i = 0
    while i < len(line):
        ch = line[i]
        if quote:
            if ch == escape and quote == '"':
                i += 1
            elif ch == quote:
                quote = ""
        elif ch == escape:
            i += 1
        elif ch in "'\"":
            quote = ch
        elif ch == "#" and (i == 0 or line[i - 1] in " \t;"):
            return line[:i]
        i += 1
    return line


SH_READ = re.compile(rf"\$\{{?({NAME.pattern})(?![A-Z0-9_])")
PS_READ = re.compile(rf"(?i:\$env:)({NAME.pattern})(?![A-Z0-9_])(?!\s*=)")


def installer_names(sources: Mapping[str, str]) -> set[str]:
    """Names an installer reads: `$DECOY_X` in `.sh`, `$env:DECOY_X` in `.ps1`; comments and writes dropped."""
    found: set[str] = set()
    for path, text in sources.items():
        ps = path.endswith(".ps1")
        for line in text.splitlines():
            code = _code_part(line, "`" if ps else "\\")
            found |= set((PS_READ if ps else SH_READ).findall(code))
    return found


def source_names(root: Path = ROOT) -> set[str]:
    flags = (root / "src" / "decoy" / "_env_flags.py").read_text(encoding="utf-8")
    src = sorted((root / "src" / "decoy").rglob("*.py"))
    py = {p.as_posix(): p.read_text(encoding="utf-8") for p in src}
    install = root / "packaging_tools" / "install"
    shells = sorted([*install.glob("*.sh"), *install.glob("*.ps1")])
    return python_names(py, _readers(flags)) | installer_names(
        {p.as_posix(): p.read_text(encoding="utf-8") for p in shells}
    )


def mapped_spans(text: str) -> list[str]:
    """Every code span in the second cell of the one 'Environment variables' row."""
    rows = [ln for ln in text.splitlines() if ln.startswith(f"| {ROW_SURFACE} |")]
    assert len(rows) == 1, f"the map needs exactly one '{ROW_SURFACE}' row, found {len(rows)}"
    cell = rows[0].strip().strip("|").split("|")[1]
    assert cell.count("`") % 2 == 0, "odd number of backticks in the row"
    return re.findall(r"`([^`]*)`", cell)


def findings(text: str, live: set[str] | None = None) -> list[str]:
    """Why the map's env row is not true for the code; empty when it is."""
    live = source_names() if live is None else live
    found: list[str] = []
    tiers: dict[str, set[str]] = {}
    for span in mapped_spans(text):
        m = SPAN.fullmatch(span)
        if not m:
            found.append(f"unparsed span: {span}")
            continue
        tiers.setdefault(m[1], set()).add(m[2])
    found += [
        f"unknown tier for {n}: {t}"
        for n, ts in sorted(tiers.items())
        for t in sorted(ts)
        if t not in TIERS
    ]
    found += [
        f"contradictory tiers for {n}: {', '.join(sorted(t))}"
        for n, t in sorted(tiers.items())
        if len(t) > 1
    ]
    found += [f"env name with no tier span: {n}" for n in sorted(live - tiers.keys())]
    found += [f"tier span for a name no code reads: {n}" for n in sorted(tiers.keys() - live)]
    return found


def row(*spans: str) -> str:
    cells = "; ".join(f"`{s}`" for s in spans)
    return f"| {ROW_SURFACE} | versioning.md item 6; {cells} | `src/decoy/_env_flags.py` | `t.py` |"


def names_in(source: str) -> set[str]:
    flags = (ROOT / "src" / "decoy" / "_env_flags.py").read_text(encoding="utf-8")
    return python_names({"m.py": source}, _readers(flags))


# The real tree.
@pytest.fixture(scope="module")
def live_names() -> set[str]:
    """What the real tree reads. Scanned once: it parses all of `src/decoy`."""
    return source_names()


def test_the_scan_finds_the_known_names(live_names: set[str]) -> None:
    assert KNOWN <= live_names


def test_the_scan_finds_every_name(live_names: set[str]) -> None:
    assert len(live_names) == EXPECTED_COUNT


def test_the_real_map_is_clean(live_names: set[str]) -> None:
    assert findings(MAP.read_text(encoding="utf-8"), live_names) == []


def test_the_row_cites_versioning_item_six() -> None:
    text = MAP.read_text(encoding="utf-8")
    env_row = next(ln for ln in text.splitlines() if ln.startswith(f"| {ROW_SURFACE} |"))
    assert "versioning.md item 6" in env_row


def test_a_dropped_span_is_found(live_names: set[str]) -> None:
    text = MAP.read_text(encoding="utf-8")
    for name in live_names:
        seeded = re.sub(rf"`{name}: [a-z]+`;? ?", "", text, count=1)
        assert f"env name with no tier span: {name}" in findings(seeded, live_names), name


# Seeded findings.
def test_a_stale_span_is_found() -> None:
    got = findings(row("DECOY_GONE: public"), set())
    assert got == ["tier span for a name no code reads: DECOY_GONE"]


def test_a_missing_span_is_found() -> None:
    got = findings(row("DECOY_A: public"), {"DECOY_A", "DECOY_B"})
    assert got == ["env name with no tier span: DECOY_B"]


def test_contradictory_tiers_are_found() -> None:
    got = findings(row("DECOY_HOME: public", "DECOY_HOME: internal"), {"DECOY_HOME"})
    assert got == ["contradictory tiers for DECOY_HOME: internal, public"]


def test_a_bad_tier_is_found() -> None:
    live = {"DECOY_HOME"}
    assert findings(row("DECOY_HOME: frozen"), live) == ["unknown tier for DECOY_HOME: frozen"]
    assert findings(row("DECOY_HOME: V2"), live) == ["unknown tier for DECOY_HOME: V2"]


def test_an_unparsed_span_is_found() -> None:
    got = findings(row("DECOY_HOME public", "DECOY_BIN_DIR: public"), {"DECOY_BIN_DIR"})
    assert got == ["unparsed span: DECOY_HOME public"]


# Read forms, each written as production writes it.
def test_a_constant_read_through_environ_get_is_found() -> None:
    src = 'import os\nENV_VAR = "DECOY_C1"\nx = os.environ.get(ENV_VAR, "")\n'
    assert names_in(src) == {"DECOY_C1"}


def test_the_other_environ_forms_are_found() -> None:
    src = (
        "import os\n"
        'a = os.getenv("DECOY_A")\n'
        'b = os.environ["DECOY_B"]\n'
        'c = "DECOY_C" in os.environ\n'
        'd = os.environ.pop("DECOY_D", None)\n'
        'e = os.environ.setdefault("DECOY_E", "x")\n'
    )
    assert names_in(src) == {"DECOY_A", "DECOY_B", "DECOY_C", "DECOY_D", "DECOY_E"}


def test_writes_are_not_reads() -> None:
    src = 'import os\nos.environ["DECOY_W"] = "1"\nchild = {"DECOY_MASTER_KEY": "k"}\n'
    assert names_in(src) == set()


def test_the_envvar_keyword_is_found() -> None:
    src = (
        "import typer\n"
        'a = typer.Option(None, envvar="DECOY_K1")\n'
        'b = typer.Option(None, envvar=["DECOY_K2", "DECOY_K3"])\n'
    )
    assert names_in(src) == {"DECOY_K1", "DECOY_K2", "DECOY_K3"}


def test_an_env_flags_reader_is_found() -> None:
    src = (
        "from decoy._env_flags import env_int, safe_env_flag\n"
        'a = safe_env_flag("DECOY_F", default=False, unknown=True)\n'
        'b = env_int("DECOY_G", 1)\n'
    )
    assert names_in(src) == {"DECOY_F", "DECOY_G"}


def test_the_conditional_receiver_is_found() -> None:
    # cli/library/_paths.py: `(os.environ if environ is None else environ).get(ENV_VAR, "")`
    src = (
        "import os\n"
        'ENV_VAR = "DECOY_L"\n'
        "def f(environ=None):\n"
        '    return (os.environ if environ is None else environ).get(ENV_VAR, "")\n'
    )
    assert names_in(src) == {"DECOY_L"}


def test_the_resource_loop_shape_is_found() -> None:
    # _resources.py: a 6-field tuple per row; the env name is the 4th field, a module constant,
    # and the read is `env.get(var)` inside a nested loop.
    src = (
        "import os\n"
        'ENV_MEMORY = "DECOY_MAX_MEMORY"\n'
        'ENV_THREADS = "DECOY_THREADS"\n'
        "def resolve(*, max_memory=None, threads=None, env=None):\n"
        "    env = os.environ if env is None else env\n"
        "    for key, flag, flag_name, var, parse, code in (\n"
        '        ("max_memory", max_memory, "--max-memory", ENV_MEMORY, parse_memory, "size"),\n'
        '        ("threads", threads, "--threads", ENV_THREADS, parse_threads, "count"),\n'
        "    ):\n"
        "        for source, where, text in (\n"
        '            ("flag", flag_name, flag),\n'
        '            ("env", var, env.get(var) or None),\n'
        "        ):\n"
        "            pass\n"
    )
    assert names_in(src) == {"DECOY_MAX_MEMORY", "DECOY_THREADS"}


def test_a_single_variable_loop_over_a_literal_is_found() -> None:
    src = 'import os\nfor var in ("DECOY_V1", "DECOY_V2"):\n    os.environ.get(var)\n'
    assert names_in(src) == {"DECOY_V1", "DECOY_V2"}


def test_the_pin_record_shape_is_found() -> None:
    # release_key.py: `env_name` is the 3rd POSITIONAL argument of `_Pin(...)`, read through
    # `env_str(pin.env_name, "")`. One call passes it by keyword.
    src = (
        "from dataclasses import dataclass\n"
        "from decoy._env_flags import env_str\n"
        "@dataclass(frozen=True)\n"
        "class _Pin:\n"
        "    key_file: Path\n"
        "    marker: str\n"
        "    env_name: str\n"
        "    label: str\n"
        "def _load_pin(pin):\n"
        '    return env_str(pin.env_name, "")\n'
        "def main():\n"
        '    return _load_pin(_Pin(_KEY_FILE, MARKER, "DECOY_PIN_MAIN", "release"))\n'
        "def backup():\n"
        "    return _load_pin(\n"
        "        _Pin(\n"
        "            _BACKUP_FILE,\n"
        "            BACKUP_MARKER,\n"
        '            "DECOY_PIN_BACKUP",\n'
        '            "backup",\n'
        "        )\n"
        "    )\n"
        "def keyword():\n"
        '    return _load_pin(_Pin(_F, M, label="x", env_name="DECOY_PIN_KW"))\n'
    )
    assert names_in(src) == {"DECOY_PIN_MAIN", "DECOY_PIN_BACKUP", "DECOY_PIN_KW"}


def test_python_names_in_all_are_not_env_names() -> None:
    assert names_in('__all__ = ["DECOY_DIR", "DECOY_DIR_GITIGNORE"]\n') == set()


def test_a_diagnostic_constant_is_not_a_read() -> None:
    src = (
        'HEADERS_SETTING = "DECOY_SEEDED"\n'
        "def f():\n"
        '    raise ValueError(f"{HEADERS_SETTING} is bad")\n'
    )
    assert names_in(src) == set()
    got = findings(row("DECOY_SEEDED: public"), names_in(src))
    assert got == ["tier span for a name no code reads: DECOY_SEEDED"]


def test_a_name_inside_a_longer_string_is_not_a_name() -> None:
    src = 'import os\nos.environ.get("set DECOY_LONG to 1")\nmsg = "DECOY_LONG is unset"\n'
    assert names_in(src) == set()


# Installers.
def test_installer_reads_are_found() -> None:
    sh = {"i.sh": 'X="${DECOY_Z:-a}"\ncp "$DECOY_SEEDED_SH" /tmp\n'}
    ps = {"i.ps1": "$x = if ($env:DECOY_SEEDED_PS) { 1 }\n"}
    assert installer_names(sh) == {"DECOY_Z", "DECOY_SEEDED_SH"}
    assert installer_names(ps) == {"DECOY_SEEDED_PS"}


def test_installer_comments_and_writes_are_not_reads() -> None:
    sh = {"i.sh": "# $DECOY_C and ${DECOY_D}\nDECOY_E=1\nexport DECOY_F=2\nfoo # uses $DECOY_G\n"}
    ps = {"i.ps1": "# $env:DECOY_C\n$env:DECOY_Y = 'a'\nWrite-Host 1 # $env:DECOY_G\n"}
    assert installer_names(sh) == set()
    assert installer_names(ps) == set()


def test_a_hash_inside_a_quote_is_not_a_comment() -> None:
    assert installer_names({"i.sh": 'echo "# $DECOY_Q"\n'}) == {"DECOY_Q"}
