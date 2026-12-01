"""G-ONE-DELIVERY-SINK: a pipeline output reaches its destination through the delivery sink only.

Walks every module under `src/decoy/` and fails on a call to a pipeline-output writer
(`write_targets`, `write_chunked_output`) outside `cli/io/_delivery.py`, and on a call to the
batch entry `publish_staged` outside `cli/io/_batch.py`, the stage the sink owns. The writers'
own module (`cli/io/_targets.py`) is skipped. Shapes caught: a direct call, a `from` import, an
`import ... as` alias and a module attribute (`_targets.write_targets`).

Outside its scope by name: the generate scaffold (G-ONE-SCAFFOLD-PUBLISH) and the two private
single-file writers (`write_private_table`), listed by exact (path, function) so a third one is
a visible edit here. A method call on a local (`obj.write_targets()`) resolves to no import and
is not seen; that is a named limit of a syntax walk.
"""

from __future__ import annotations

import ast
from pathlib import Path

import pytest
from tests.sentry.io_policy._calls import call_sites, sites

SRC = Path(__file__).resolve().parents[3] / "src" / "decoy"
WRITERS = frozenset({"write_targets", "write_chunked_output"})
BATCH_ENTRY = "publish_staged"
OWNERS = {name: "cli/io/_delivery.py" for name in WRITERS} | {BATCH_ENTRY: "cli/io/_batch.py"}
PRIVATE_WRITERS = {("cli/tokenize.py", "detokenize"), ("cli/unmask.py", "unmask")}
CHOKE_POINT = "cli/io/_targets.py"


def stray_writes(source: str, path: str) -> list[int]:
    """Lines of `source`, living at `path`, that name a writer it does not own."""
    found = []
    for site in sites(ast.parse(source)):
        if not isinstance(site.node, (ast.Name, ast.Attribute)):
            continue
        name = site.name
        module, _dot, member = (name or "").rpartition(".")
        if member in OWNERS and module.startswith("decoy") and OWNERS[member] != path:
            if not site.chain_part:
                found.append(site.lineno)
    return found


def test_no_module_writes_outputs_around_the_sink() -> None:
    stray: dict[str, list[int]] = {}
    for file in sorted(SRC.rglob("*.py")):
        rel = file.relative_to(SRC).as_posix()
        if rel == CHOKE_POINT:
            continue
        lines = stray_writes(file.read_text(encoding="utf-8"), rel)
        if lines:
            stray[rel] = lines
    assert not stray, f"output written outside the delivery sink: {stray}"


def test_the_sink_still_calls_its_writers() -> None:
    for name, owner in OWNERS.items():
        text = (SRC / owner).read_text(encoding="utf-8")
        assert name in text, f"{owner} no longer references {name}; the sentry watches nothing"


@pytest.mark.parametrize(
    "source",
    [
        "from decoy.cli.io import write_targets\ndef f(c, o, l):\n    write_targets(c, o, l)\n",
        "from decoy.cli.io._targets import write_targets as w\ndef f(c, o, l):\n    w(c, o, l)\n",
        "from decoy.cli.io import _targets\ndef f(c, o, l):\n    _targets.write_targets(c, o, l)\n",
        "import decoy.cli.io._targets as t\ndef f(c, o, l):\n    t.write_chunked_output(c)\n",
        "from decoy._atomic_batch import publish_staged\ndef f(b):\n    publish_staged(b)\n",
    ],
    ids=["direct", "aliased", "module-attribute", "import-as", "batch-entry"],
)
def test_each_call_shape_is_red_in_a_demo_module(source: str) -> None:
    assert stray_writes(source, "cli/demo.py"), source


def test_the_owner_itself_is_not_flagged() -> None:
    src = "from decoy.cli.io._targets import write_targets\ndef f(c, o, l):\n    write_targets(c, o, l)\n"
    assert stray_writes(src, "cli/io/_delivery.py") == []


def test_the_private_writers_are_exactly_two() -> None:
    def private(module: str, name: str) -> bool:
        return name == "write_private_table" and module.startswith("decoy")

    found = {
        (file.relative_to(SRC).as_posix(), scope)
        for file in SRC.rglob("*.py")
        for _line, scope in call_sites(file.read_text(encoding="utf-8"), qualified_match=private)
    }
    assert found == PRIVATE_WRITERS
