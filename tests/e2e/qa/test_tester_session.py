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
STUB_TAG = "localhost/qa-e2e-stub"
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


def not_the_qa_node() -> str:
    """Why this is not the QA node, or an empty string. The test patches a CNI network config, so
    it needs rootless Podman on the CNI backend (the Dell). A host without Podman, or with the
    netavark backend, skips before any container or network command runs."""
    try:
        done = subprocess.run(
            ["podman", "info", "--format", "json"], check=False, capture_output=True, text=True,
            timeout=120,
        )  # fmt: skip
        host = json.loads(done.stdout).get("host", {}) if done.returncode == 0 else {}
    except (OSError, ValueError, subprocess.TimeoutExpired):
        return "podman is not usable on this host"
    if not host:
        return "podman is not usable on this host"
    if host.get("networkBackend", "cni") != "cni":
        return "this host does not use the CNI network backend the test patches"
    return ""


def busy_reason() -> str:
    """Why this node is not ours to use, or an empty string. The test makes a proxy stand-in and a
    network under the names the launcher reads, so it never starts where a real one exists."""
    if podman("ps", "-a", "-q", "--filter", "label=qa.tester", check=False).stdout.strip():
        return "a QA session is running on this node; the sweep would remove it"
    if podman("container", "exists", argv.PROXY_NAME, check=False).returncode == 0:
        return "this node has its own qa-proxy; the test would collide with it"
    if podman("network", "exists", argv.NET_INTERNAL, check=False).returncode == 0:
        return "this node has its own internal network; the test would collide with it"
    if podman("image", "exists", STUB_TAG, check=False).returncode == 0:
        return "an image named like the test's stub already exists on this node"
    return ""


@pytest.fixture(scope="module")
def node(tmp_path_factory: pytest.TempPathFactory) -> Iterator[dict[str, str]]:
    """Image, network and a stand-in proxy. Only what the test created is removed, by its id."""
    work = tmp_path_factory.mktemp("qa-e2e")
    conf = work / "containers.conf"  # the build needs cgroupfs where no systemd user session exists
    conf.write_text('[engine]\ncgroup_manager = "cgroupfs"\n')
    os.environ["CONTAINERS_CONF"] = str(conf)
    reason = not_the_qa_node() or busy_reason()
    if reason:
        os.environ.pop("CONTAINERS_CONF", None)
        pytest.skip(reason)
    containers: list[str] = []
    networks: list[str] = []
    images: list[str] = []
    try:
        base = podman("build", "-q", "-f", "scripts/qa/image/Containerfile", ".", cwd=REPO)
        images.append(base.stdout.strip().splitlines()[-1])
        stub = work / "stub"
        stub.mkdir()
        (stub / "claude").write_text(STUB_AGENT)
        (stub / "claude").chmod(0o755)
        text = candidate_text(id="PLACEHOLDER_ID", command="decoy run shop")
        (stub / "finding.toml").write_text(text)
        (stub / "Containerfile").write_text(STUB_CONTAINERFILE.format(base=images[0]))
        built = podman("build", "-q", "-f", "Containerfile", "-t", STUB_TAG, ".", cwd=stub)
        images.append(built.stdout.strip().splitlines()[-1])
        digest = podman("image", "inspect", "--format", "{{.Digest}}", images[1]).stdout.strip()
        created = podman(*argv.network_internal(TOPO)[1:])
        networks.append(argv.NET_INTERNAL)  # this call made it: the check above found none
        use_cni_0_4(Path(created.stdout.strip().splitlines()[-1]))
        proxy = podman("run", "-d", "--name", argv.PROXY_NAME, "--network", argv.NET_INTERNAL,
                       "docker.io/library/alpine:3.20", "sleep", "3600")  # fmt: skip
        containers.append(proxy.stdout.strip().splitlines()[-1])
        yield {"image": f"{STUB_TAG}@{digest}"}
    finally:
        for ident in containers:
            podman("rm", "-f", ident, check=False)
        for name in networks:
            podman("network", "rm", name, check=False)
        for ident in reversed(images):
            podman("rmi", ident, check=False)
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
        tester="p2", layer="L3", persona="P2", group="run", platform="linux-x86_64",
        cli_version="1.0.0", engine_version="1.0.0", bundle_digest="sha256:ab",
        corpus_item="single-csv-s",
    )  # fmt: skip
    corpus = run / "pass-1" / "corpus" / "single-csv-s"
    corpus.mkdir(parents=True)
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
        image=node["image"], bundle=bundle, docs=docs, corpus=[corpus], evidence=None, dist=None,
        briefs=BRIEFS, ids=2, time_box=1,
    )  # fmt: skip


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
