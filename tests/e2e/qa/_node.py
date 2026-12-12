"""The node setup the Dell tests of the QA sandbox share (AT-10, AT-25, AT-26).

A plain module, not a conftest: each test file builds its own fixture from `qa_node`. It builds the
real tester image with one stub agent on top, makes the networks under the names the launcher
reads, and starts either the real Squid (started by the `argv` table, with a copy of the checked-in
config) or a stand-in proxy. It removes only what it made, by id, so a node that holds a real
`qa-proxy` or `qa-internal` is never touched: the helper skips there before any command runs.
"""

from __future__ import annotations

import argparse
import datetime
import json
import os
import re
import shutil
import subprocess
import time
from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

import pytest
from scripts.qa import findings, io, sweep
from scripts.qa.sandbox import argv, capacity, token

from tests.unit.qa._paths import BRIEFS, QA_SCRIPTS, REPO

TOPO = argv.load_topology()
STUB_TAG = "localhost/qa-e2e-stub"
STUB_CONTAINERFILE = "FROM {base}\nCOPY claude /usr/local/bin/claude\n{extra}"
needs_podman = pytest.mark.skipif(shutil.which("podman") is None, reason="needs rootless Podman")

# One source for the Squid image: the node guide names it by tag and digest. `argv` takes a plain
# `name@sha256:` reference, so the tag is dropped.
_SQUID = re.search(
    r"(docker\.io/ubuntu/squid):[\w.-]+@(sha256:[0-9a-f]{64})",
    (QA_SCRIPTS / "nodes.md").read_text(encoding="utf-8"),
)
assert _SQUID is not None
SQUID_IMAGE = f"{_SQUID.group(1)}@{_SQUID.group(2)}"

# A tiny HTTP client the stub agent and the host-side checks both embed, so one definition decides
# what "the proxy answered" means. It returns the status code of the first response line.
STATUS_LIB = """
import socket


def status(host, port, request):
    with socket.create_connection((host, port), timeout=30) as sock:
        sock.settimeout(30)
        sock.sendall(request.replace("\\n", "\\r\\n").encode() + b"\\r\\n\\r\\n")
        head = b""
        while b"\\r\\n" not in head:
            chunk = sock.recv(256)
            if not chunk:
                break
            head += chunk
    return int(head.split(b" ")[1])


def connect(host, port, target):
    return status(host, port, f"CONNECT {target} HTTP/1.1\\nHost: {target}")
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
    """Why this node is not ours to use, or an empty string. The helper makes a proxy and networks
    under the names the launcher reads, so it never starts where a real one exists."""
    if podman("ps", "-a", "-q", "--filter", "label=qa.tester", check=False).stdout.strip():
        return "a QA session is running on this node; the sweep would remove it"
    if podman("container", "exists", argv.PROXY_NAME, check=False).returncode == 0:
        return "this node has its own qa-proxy; the test would collide with it"
    for name in (argv.NET_INTERNAL, argv.NET_EGRESS):
        if podman("network", "exists", name, check=False).returncode == 0:
            return f"this node has its own {name} network; the test would collide with it"
    if podman("image", "exists", STUB_TAG, check=False).returncode == 0:
        return "an image named like the test's stub already exists on this node"
    return ""


@dataclass(frozen=True)
class Node:
    image: str  # the stub image by digest, the form the launcher requires
    proxy_address: str  # the proxy's address on the internal network


def _address(network: str) -> str:
    fmt = '{{(index .NetworkSettings.Networks "%s").IPAddress}}' % network
    return podman("inspect", "--format", fmt, argv.PROXY_NAME).stdout.strip()


def _start_real_proxy(work: Path) -> str:
    conf = work / "squid.conf"  # a copy: the argv table refuses the repository file itself
    shutil.copyfile(argv.PROXY_CONF, conf)
    conf.chmod(0o644)
    started = podman(*argv.proxy_run(SQUID_IMAGE, conf)[1:])
    ident = started.stdout.strip().splitlines()[-1]
    for _ in range(60):
        logs = podman("logs", ident, check=False)
        if "Accepting HTTP Socket connections" in logs.stdout + logs.stderr:
            return ident
        if podman("inspect", "--format", "{{.State.Running}}", ident).stdout.strip() != "true":
            raise RuntimeError(f"the proxy exited: {(logs.stdout + logs.stderr)[-800:]}")
        time.sleep(1)
    raise RuntimeError("the proxy did not start listening within 60 seconds")


@contextmanager
def qa_node(work: Path, stub: Mapping[str, str], *, real_proxy: bool) -> Iterator[Node]:
    """Image, networks and a proxy. `stub` maps file names to text: `claude` is the stub agent,
    every other file is copied to `/opt/stub/`. Skips where the node is not ours to use."""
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
        build = work / "stub"
        build.mkdir()
        extra = ""
        for name, text in stub.items():
            (build / name).write_text(text)
            if name != "claude":
                extra += f"COPY {name} /opt/stub/{name}\n"
        (build / "claude").chmod(0o755)
        (build / "Containerfile").write_text(STUB_CONTAINERFILE.format(base=images[0], extra=extra))
        built = podman("build", "-q", "-f", "Containerfile", "-t", STUB_TAG, ".", cwd=build)
        images.append(built.stdout.strip().splitlines()[-1])
        digest = podman("image", "inspect", "--format", "{{.Digest}}", images[1]).stdout.strip()
        creates = [argv.network_internal(TOPO)] + ([argv.network_egress()] if real_proxy else [])
        for create in creates:
            made = podman(*create[1:])
            networks.append(create[-1])  # this call made it: the check above found none
            use_cni_0_4(Path(made.stdout.strip().splitlines()[-1]))
        if real_proxy:
            containers.append(_start_real_proxy(work))
        else:
            standin = podman("run", "-d", "--name", argv.PROXY_NAME, "--network", argv.NET_INTERNAL,
                             "docker.io/library/alpine:3.20", "sleep", "3600")  # fmt: skip
            containers.append(standin.stdout.strip().splitlines()[-1])
        yield Node(f"{STUB_TAG}@{digest}", _address(argv.NET_INTERNAL))
    finally:
        for ident in containers:
            podman("rm", "-f", ident, check=False)
        for name in networks:
            podman("network", "rm", name, check=False)
        for ident in reversed(images):
            podman("rmi", ident, check=False)
        os.environ.pop("CONTAINERS_CONF", None)


def egress_address() -> str:
    """The real proxy's address on the egress network: a client there is outside the source ACL."""
    return _address(argv.NET_EGRESS)


def run_python(network: str, source: str, *params: str) -> str:
    """Run `source` with python3 in a throwaway container of the stub image on `network`."""
    done = podman("run", "--rm", "--network", network, "--entrypoint", "python3",
                  STUB_TAG, "-c", source, *params)  # fmt: skip
    return done.stdout


def launch_args(
    node: Node,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    *,
    tester: str = "p2",
    brief: str = "p2-data-engineer",
    persona: str = "P2",
) -> argparse.Namespace:
    """Valid `launch` arguments for one tester: private run and token folders, a context file, a
    bundle in the shipped layout (the launcher at its root beside `python/`) and empty docs."""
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
        tester=tester, layer="L3", persona=persona, group="run", platform="linux-x86_64",
        cli_version="1.0.0", engine_version="1.0.0", bundle_digest="sha256:ab",
        corpus_item="single-csv-s",
    )  # fmt: skip
    corpus = run / "pass-1" / "corpus" / "single-csv-s"
    corpus.mkdir(parents=True)
    (tmp_path / "ctx.toml").write_bytes(ctx.dumps())
    bundle = tmp_path / "bundle"
    (bundle / "python").mkdir(parents=True)
    (bundle / "decoy").write_text('#!/bin/sh\necho "decoy 1.0.0"\n')
    (bundle / "decoy").chmod(0o755)
    docs = tmp_path / "docs"
    docs.mkdir()
    return argparse.Namespace(
        tester=tester, brief=brief, pass_id="pass-1", run_root=run,
        findings_root=tmp_path / "findings", context=tmp_path / "ctx.toml",
        image=node.image, bundle=bundle, docs=docs, corpus=[corpus], evidence=None, dist=None,
        briefs=BRIEFS, ids=2, time_box=1,
    )  # fmt: skip
