"""A stop while a linked job writes its child table leaves the earlier output as it was."""

from __future__ import annotations

import signal

import pytest

# The second table to reach the target sink is the child.
BEFORE_CHILD = {
    "target": "decoy.cli.io.delivery._engine_sink:TargetSink.write_batches",
    "when": "before",
    "skip": 1,
    "label": "child",
}
# Each table of this job is one CSV chunk; the second one written is the child's, now staged.
CHILD_STAGED = {"target": "decoy.cli.io._targets:_write_csv", "skip": 1, "label": "child"}

PIPELINE = """version: 2
global_settings: {mask_secret_ref: 'env:QA_SECRET'}
sources:
  a: {type: file, format: csv, has_header: true, path: ../../data.csv}
  b: {type: file, format: csv, has_header: true, path: ../../data.csv}
tables:
  - {name: a, columns: [{name: a, strategy: hash, namespace: k}]}
  - {name: b, columns: [{name: a, strategy: hash, namespace: k}]}
relationships:
  - parent: {table: a, columns: [a]}
    children: [{table: b, columns: [a]}]
    orphan_policy: fail
    namespace: k
targets:
  a: {type: file, format: csv, path: a.csv}
  b: {type: file, format: csv, path: b.csv}
"""


def _contents(project) -> dict[str, bytes]:
    return {name: (project.root / name).read_bytes() for name in project.files()}


@pytest.mark.parametrize(
    "point", [BEFORE_CHILD, CHILD_STAGED], ids=["before-child", "child-staged"]
)
@pytest.mark.parametrize(("signum", "code"), [(signal.SIGINT, 130), (signal.SIGTERM, 143)])
@pytest.mark.parametrize("flags", [(), ("--out-dir", "od")], ids=["project", "out-dir"])
def test_a_stop_at_the_child_write_leaves_the_earlier_output(
    project, cli, flags, signum, code, point
) -> None:
    folder = project.root / "pipelines" / "linked"
    folder.mkdir(parents=True)
    (folder / "pipeline.yaml").write_text(PIPELINE, encoding="utf-8")
    args = ["run", "linked", *flags]
    first = cli(args)
    assert first.wait() == 0, first.err
    before = _contents(project)
    (project.root / "data.csv").write_text("a\nchanged-one\n", encoding="utf-8")
    running = cli(args, [point])
    running.held("child")

    running.signal(signum)

    assert running.wait() == code, running.err
    assert _contents(project) == before
    assert not list(project.root.rglob("._decoy*"))
