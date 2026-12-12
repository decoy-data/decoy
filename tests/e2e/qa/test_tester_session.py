"""AT-10 (end to end): the real tester image, one stub agent, two sessions for one tester.

This runs only with `DECOY_QA_NODE_E2E=1`, on a node with rootless Podman (the Dell). It builds the real
`scripts/qa/image/Containerfile`, adds only a stub `claude` on top, and starts the tester through
`launch.launch` with the real `podman` runner. The stub calls `decoy --version` (from a bundle in
the shipped layout: the launcher at the bundle root beside `python/`) and `qa-submit`. Nothing here
is a fake runner. A stand-in `qa-proxy` container gives the launcher the proxy address it reads;
the stub never uses the network.
"""

from __future__ import annotations

import argparse
from collections.abc import Iterator
from pathlib import Path

import pytest

from tests.e2e.qa import _node
from tests.e2e.qa._node import Node, podman
from tests.unit.qa.test_candidates import candidate_text

pytestmark = _node.DELL_ONLY

STUB_AGENT = """#!/bin/sh
set -eu
decoy --version > /dev/null
id=${QA_FINDING_IDS%%,*}
mkdir -p /work/out
sed "s/PLACEHOLDER_ID/$id/" /opt/stub/finding.toml > "/work/out/$id.toml"
qa-submit "$id" "/work/out/$id.toml"
"""


@pytest.fixture(scope="module")
def node(tmp_path_factory: pytest.TempPathFactory) -> Iterator[Node]:
    stub = {
        "claude": STUB_AGENT,
        "finding.toml": candidate_text(id="PLACEHOLDER_ID", command="decoy run shop"),
    }
    with _node.qa_node(tmp_path_factory.mktemp("qa-e2e"), stub, real_proxy=False) as made:
        yield made


@pytest.fixture()
def args(node: Node, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> argparse.Namespace:
    return _node.launch_args(node, tmp_path, monkeypatch)


def test_a_stub_agent_publishes_one_finding_and_a_second_session_gets_its_own_ids(args) -> None:
    from scripts.qa import launch

    line, first = launch.launch(args)
    assert first.exit_code() == 0, line
    assert (first.published, first.refused) == (1, 0) and "session=s1" in line
    stored = sorted((args.findings_root / "pass-1").glob("*.toml"))
    assert [p.stem for p in stored] == list(first.ids)

    first_result = (args.run_root / "pass-1" / "testers" / "p2" / "s1" / "result.toml").read_bytes()
    line, second = launch.launch(args)
    assert second.exit_code() == 0, line
    assert "session=s2" in line and not set(first.ids) & set(second.ids)
    assert (
        args.run_root / "pass-1" / "testers" / "p2" / "s1" / "result.toml"
    ).read_bytes() == first_result
    assert len(list((args.findings_root / "pass-1").glob("*.toml"))) == 2
    left = podman("ps", "-a", "-q", "--filter", "label=qa.tester").stdout.strip()
    assert left == "", "no tester container is left behind"
