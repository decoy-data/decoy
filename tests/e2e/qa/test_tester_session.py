"""AT-10 (end to end): the real tester image, one stub agent, two sessions for one tester.

This runs on a node with rootless Podman (the Dell) and skips elsewhere. It builds the real
`scripts/qa/image/Containerfile`, adds only a stub `claude` on top, and starts the tester through
`launch.launch` with the real `podman` runner. The stub calls `decoy --version` (from a bundle in
the shipped layout: the launcher at the bundle root beside `python/`) and `qa-submit`. Nothing here
is a fake runner. A stand-in `qa-proxy` container gives the launcher the proxy address it reads;
the stub never uses the network.
"""

from __future__ import annotations

import argparse
import datetime
import json
import os
import shutil
import subprocess
from collections.abc import Iterator
from pathlib import Path

import pytest
from scripts.qa import findings, sweep
from scripts.qa.sandbox import argv, capacity, token

from tests.unit.qa._paths import BRIEFS, REPO
from tests.unit.qa.test_candidates import candidate_text

pytestmark = pytest.mark.skipif(shutil.which("podman") is None, reason="needs rootless Podman")

TOPO = argv.load_topology()
STUB_AGENT = """#!/bin/sh
set -eu
decoy --version > /dev/null
id=${QA_FINDING_IDS%%,*}
mkdir -p /work/out
sed "s/PLACEHOLDER_ID/$id/" /opt/stub/finding.toml > "/work/out/$id.toml"
qa-submit "$id" "/work/out/$id.toml"
"""
STUB_CONTAINERFILE = """FROM {base}
COPY claude /usr/local/bin/claude
COPY finding.toml /opt/stub/finding.toml
"""


def podman(
    *args: str, check: bool = True, cwd: Path | None = None
) -> subprocess.CompletedProcess[str]:
    done = subprocess.run(
        ["podman", *args], check=False, capture_output=True, text=True, cwd=cwd, timeout=1500
    )
    if check and done.returncode != 0:
        raise RuntimeError(f"podman {args[0]} failed ({done.returncode}): {done.stderr[-800:]}")
    return done


def use_cni_0_4(conflist: Path) -> None:
    """Rootless Podman 3.4 writes CNI config version 1.0.0, which the node's `firewall` plugin
    rejects, so no container can join a created network. The default network uses 0.4.0, so the
    test sets the same version on the config of its own network."""
    doc = json.loads(conflist.read_text())
    doc["cniVersion"] = "0.4.0"
    conflist.write_text(json.dumps(doc, indent=2))


@pytest.fixture(scope="module")
def node(tmp_path_factory: pytest.TempPathFactory) -> Iterator[dict[str, str]]:
    """Image, networks and a stand-in proxy. Everything the test made is removed at the end."""
    work = tmp_path_factory.mktemp("qa-e2e")
    conf = work / "containers.conf"  # the build needs cgroupfs where no systemd user session exists
    conf.write_text('[engine]\ncgroup_manager = "cgroupfs"\n')
    os.environ["CONTAINERS_CONF"] = str(conf)
    if podman("ps", "-a", "-q", "--filter", "label=qa.tester", check=False).stdout.strip():
        pytest.skip("a QA session is running on this node; the sweep would remove it")
    made: list[list[str]] = []
    try:
        podman(
            "build",
            "-f",
            "scripts/qa/image/Containerfile",
            "-t",
            "localhost/qa-e2e-base",
            ".",
            cwd=REPO,
        )
        stub = work / "stub"
        stub.mkdir()
        (stub / "claude").write_text(STUB_AGENT)
        (stub / "claude").chmod(0o755)
        text = candidate_text(id="PLACEHOLDER_ID", command="decoy run shop")
        (stub / "finding.toml").write_text(text)
        (stub / "Containerfile").write_text(STUB_CONTAINERFILE.format(base="localhost/qa-e2e-base"))
        podman("build", "-f", "Containerfile", "-t", "localhost/qa-e2e-stub", ".", cwd=stub)
        digest = podman(
            "image", "inspect", "--format", "{{.Digest}}", "localhost/qa-e2e-stub"
        ).stdout.strip()
        if podman("network", "exists", argv.NET_INTERNAL, check=False).returncode != 0:
            created = podman(*argv.network_internal(TOPO)[1:])
            use_cni_0_4(Path(created.stdout.strip().splitlines()[-1]))
            made.append(["network", "rm", argv.NET_INTERNAL])
        podman("run", "-d", "--name", argv.PROXY_NAME, "--network", argv.NET_INTERNAL,
               "docker.io/library/alpine:3.20", "sleep", "3600")  # fmt: skip
        yield {"image": f"localhost/qa-e2e-stub@{digest}"}
    finally:
        podman("rm", "-f", argv.PROXY_NAME, check=False)
        for cmd in made:
            podman(*cmd, check=False)
        podman("rmi", "-f", "localhost/qa-e2e-stub", "localhost/qa-e2e-base", check=False)
        os.environ.pop("CONTAINERS_CONF", None)


@pytest.fixture()
def args(
    node: dict[str, str], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> argparse.Namespace:
    from scripts.qa import io

    monkeypatch.setattr(capacity, "NODE_LOCK_DIR", tmp_path / "state")
    folder = tmp_path / "token"
    folder.mkdir(mode=0o700)
    folder.chmod(0o700)
    file = folder / "agent-token"
    io.publish_private_once(file, b"tok-e2e-0123456789\n")
    real = token.read_token
    monkeypatch.setattr(token, "TOKEN_PATH", file)
    monkeypatch.setattr(token, "read_token", lambda: real(file))
    run = tmp_path / "run"
    run.mkdir(mode=0o700)
    run.chmod(0o700)
    (run / "pass-1").mkdir(mode=0o700)
    (run / "pass-1" / "needles.txt").write_text("qamark0042\n")
    refusal = sweep.RefusalSet.build(["Zelda Quinn", datetime.date(2020, 1, 2)])
    (run / "pass-1" / "refusal.json").write_text(refusal.dumps())
    ctx = findings.HarnessContext(
        tester="p2", layer="L1", persona="P2", group="run", platform="linux-x86_64",
        cli_version="1.0.0", engine_version="1.0.0", bundle_digest="sha256:ab",
    )  # fmt: skip
    (tmp_path / "ctx.toml").write_bytes(ctx.dumps())
    bundle = tmp_path / "bundle"  # the shipped layout: `decoy` at the root, `python/` beside it
    (bundle / "python").mkdir(parents=True)
    (bundle / "decoy").write_text('#!/bin/sh\necho "decoy 1.0.0"\n')
    (bundle / "decoy").chmod(0o755)
    docs = tmp_path / "docs"
    docs.mkdir()
    return argparse.Namespace(
        tester="p2", brief="p2-data-engineer", pass_id="pass-1", run_root=run,
        findings_root=tmp_path / "findings", context=tmp_path / "ctx.toml",
        image=node["image"], bundle=bundle, docs=docs, corpus=[], evidence=None, dist=None,
        briefs=BRIEFS, ids=2, time_box=1,
    )  # fmt: skip


def test_a_stub_agent_publishes_one_finding_and_a_second_session_gets_its_own_ids(args) -> None:
    from scripts.qa import launch

    line, first = launch.launch(args)
    assert first.exit_code() == 0, line
    assert (first.published, first.refused) == (1, 0) and "session=s1" in line
    stored = sorted((args.findings_root / "pass-1").glob("*.toml"))
    assert [p.stem for p in stored] == list(first.ids)

    first_result = (args.run_root / "pass-1" / "p2" / "s1" / "result.toml").read_bytes()
    line, second = launch.launch(args)
    assert second.exit_code() == 0, line
    assert "session=s2" in line and not set(first.ids) & set(second.ids)
    assert (args.run_root / "pass-1" / "p2" / "s1" / "result.toml").read_bytes() == first_result
    assert len(list((args.findings_root / "pass-1").glob("*.toml"))) == 2
    left = podman("ps", "-a", "-q", "--filter", "label=qa.tester").stdout.strip()
    assert left == "", "no tester container is left behind"
