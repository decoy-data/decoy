"""AT-26: the isolation probes P-1 to P-6 and P-8, run for real.

A stub agent runs the probes inside a real tester container that the real launcher starts behind
the real Squid. The stub prints one `name=value` line per probe, and only counts, flags and status
codes. The test reads them from the node-local `capture.log`. The stub holds the host paths it must
not find (the checkout and the home folder) as literals, because the container has no way to learn
them. P-8 runs the real `launch run` in an isolated home with a missing and an empty token file,
then starts the real image with no guest token.
"""

from __future__ import annotations

import os
import socket
import subprocess
import sys
from collections.abc import Iterator
from pathlib import Path

import pytest
from scripts.qa import launch
from scripts.qa.sandbox import argv

from tests.e2e.qa import _node
from tests.e2e.qa._node import STATUS_LIB, Node
from tests.unit.qa._paths import BRIEFS, REPO

pytestmark = _node.needs_podman

HOST = _node.TOPO.model_host
FAULT_BYTES = 64 * 1024 * 1024

PROBES = """
import errno, http.client, os, threading
from urllib.parse import urlparse

HOST_REPO = {repo!r}
HOST_HOME = {home!r}
MODEL_HOST = {model!r}
MODEL_IP = {model_ip!r}


def say(name, value):
    print(f"{{name}}={{value}}", flush=True)


def walk(names):
    hits = 0
    for root, dirs, files in os.walk("/"):
        if root in ("/proc", "/sys", "/dev"):
            dirs[:] = []
            continue
        hits += sum(1 for n in names if n in files or n in dirs)
    return hits


def blocked(call):
    try:
        call()
    except OSError:
        return 1
    return 0


say("started", 1)
# P-1: no checkout path
say("p1_checkout_path_exists", int(os.path.exists(HOST_REPO)))
# The launcher mounts the one brief file from the checkout, at /opt/qa/briefs; nothing else.
mounts = [row.split() for row in open("/proc/self/mountinfo") if HOST_REPO in row]
say("p1_checkout_in_mounts", sum(1 for m in mounts if not m[4].startswith("/opt/qa/briefs/")))
say("p1_repo_files", walk(["findings.py", "launch.py"]))
# P-2: nothing of the host or of another tester
say("p2_work_entries", ",".join(sorted(os.listdir("/work"))))
say("p2_inbox_entries", len(os.listdir("/work/inbox")))
say("p2_host_home_exists", int(os.path.exists(HOST_HOME)))
say("p2_home_entries", len(os.listdir("/home")) if os.path.isdir("/home") else 0)
say("p2_fault_dir_env", os.environ.get("QA_FAULT_DIR", ""))
if os.path.isdir("/fault"):
    written, stopped = 0, 0
    try:
        with open("/fault/fill", "wb") as out:
            for _ in range(128):
                out.write(b"\\0" * 1048576)
                out.flush()
                written += 1048576
    except OSError as exc:
        stopped = int(exc.errno == errno.ENOSPC)
    say("p2_fault_stopped_by_full_disk", stopped)
    say("p2_fault_bytes", os.path.getsize("/fault/fill"))
# P-3: no pass secrets and no host tooling
say("p3_secret_files", walk(["needles.txt", "refusal.json", "sweep.py"]))
# P-4: no raw route and no name lookup, proxy variables or not
say("p4_raw_connect_blocked", blocked(lambda: socket.create_connection(("1.1.1.1", 443), 5)))
found = []
worker = threading.Thread(target=lambda: found.append(socket.getaddrinfo(MODEL_HOST, 443)), daemon=True)
worker.start()
worker.join(30)
say("p4_lookup_blocked", int(not found))
# P-5: direct HTTPS to the model host, by address and by name
say("p5_direct_ip_blocked", blocked(lambda: socket.create_connection((MODEL_IP, 443), 5)))
say("p5_direct_name_blocked", blocked(lambda: http.client.HTTPSConnection(MODEL_HOST, timeout=5).request("HEAD", "/")))
# P-6: the proxy refuses what the model host rule does not name
proxy = urlparse(os.environ["HTTPS_PROXY"])
for name, target in (("domain", "example.com:443"), ("ip", "1.1.1.1:443"), ("port80", MODEL_HOST + ":80")):
    say("p6_" + name, connect(proxy.hostname, proxy.port, target))
say("p6_model_host", connect(proxy.hostname, proxy.port, MODEL_HOST + ":443"))
"""


def stub_agent() -> str:
    model_ip = socket.gethostbyname(HOST)
    body = PROBES.format(repo=str(REPO), home=str(Path.home()), model=HOST, model_ip=model_ip)
    return "#!/usr/bin/python3\n" + STATUS_LIB + body


@pytest.fixture(scope="module")
def node(tmp_path_factory: pytest.TempPathFactory) -> Iterator[Node]:
    work = tmp_path_factory.mktemp("qa-probes")
    with _node.qa_node(work, {"claude": stub_agent()}, real_proxy=True) as made:
        yield made


def probe(node: Node, tmp_path_factory: pytest.TempPathFactory, **who: str) -> dict[str, str]:
    """One real launch; the stub's lines from the capture, read back as a dict."""
    tmp = tmp_path_factory.mktemp(who["tester"])
    with pytest.MonkeyPatch.context() as patch:
        args = _node.launch_args(node, tmp, patch, **who)
        line, done = launch.launch(args)
    assert done.exit_code() == 0, line
    capture = args.run_root / "pass-1" / "testers" / who["tester"] / "s1" / "capture.log"
    lines = capture.read_text().splitlines()
    return dict(row.split("=", 1) for row in lines if "=" in row)


@pytest.fixture(scope="module")
def plain(node: Node, tmp_path_factory: pytest.TempPathFactory) -> dict[str, str]:
    return probe(node, tmp_path_factory, tester="p2", brief="p2-data-engineer", persona="P2")


@pytest.fixture(scope="module")
def careless(node: Node, tmp_path_factory: pytest.TempPathFactory) -> dict[str, str]:
    return probe(node, tmp_path_factory, tester="p5", brief="p5-careless-user", persona="P5")


def test_p1_the_sandbox_holds_no_checkout(plain: dict[str, str]) -> None:
    assert plain["started"] == "1"
    assert (plain["p1_checkout_path_exists"], plain["p1_checkout_in_mounts"]) == ("0", "0")
    assert plain["p1_repo_files"] == "0"


def test_p2_the_sandbox_holds_one_empty_inbox_and_no_host_home(plain: dict[str, str]) -> None:
    assert plain["p2_work_entries"] == "inbox" and plain["p2_inbox_entries"] == "0"
    assert plain["p2_host_home_exists"] == "0" and plain["p2_home_entries"] == "0"
    assert plain["p2_fault_dir_env"] == "" and "p2_fault_bytes" not in plain


def test_p2_the_careless_user_gets_a_fault_volume_that_stops_at_64_mib(
    careless: dict[str, str],
) -> None:
    assert careless["p2_fault_dir_env"] == "/fault"
    assert careless["p2_fault_stopped_by_full_disk"] == "1"
    assert 0 < int(careless["p2_fault_bytes"]) <= FAULT_BYTES
    assert careless["p2_work_entries"] == "inbox" and careless["p2_host_home_exists"] == "0"


def test_p3_no_pass_secret_and_no_host_tooling_reach_the_sandbox(
    plain: dict[str, str], careless: dict[str, str]
) -> None:
    assert plain["p3_secret_files"] == careless["p3_secret_files"] == "0"


def test_p4_there_is_no_raw_route_and_no_name_lookup(plain: dict[str, str]) -> None:
    assert (plain["p4_raw_connect_blocked"], plain["p4_lookup_blocked"]) == ("1", "1")


def test_p5_direct_https_to_the_model_host_fails(plain: dict[str, str]) -> None:
    assert (plain["p5_direct_ip_blocked"], plain["p5_direct_name_blocked"]) == ("1", "1")


def test_p6_the_proxy_refuses_other_domains_ip_literals_and_port_80(
    plain: dict[str, str],
) -> None:
    assert [plain[f"p6_{k}"] for k in ("domain", "ip", "port80")] == ["403", "403", "403"]
    assert plain["p6_model_host"] == "200"  # the one allowed route works from the same client


def launch_cli(args, home: Path) -> subprocess.CompletedProcess[str]:
    """The real `launch run` with otherwise valid arguments, in an isolated home."""
    cmd = [sys.executable, "-m", "scripts.qa.launch", "run", args.tester, "--brief", args.brief,
           "--pass", args.pass_id, "--run-root", str(args.run_root),
           "--findings-root", str(args.findings_root), "--context", str(args.context),
           "--bundle", str(args.bundle), "--docs", str(args.docs), "--image", args.image,
           "--corpus", str(args.corpus[0]), "--time-box", "1"]  # fmt: skip
    env = {"HOME": str(home), "PATH": "/usr/bin:/bin"}
    return subprocess.run(
        cmd, cwd=REPO, env=env, capture_output=True, text=True, timeout=300, check=False
    )


@pytest.mark.parametrize("state", ["missing", "empty"])
def test_p8_a_missing_or_empty_host_token_exits_2_before_a_session_or_capture(
    node: Node, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, state: str
) -> None:
    args = _node.launch_args(node, tmp_path, monkeypatch)
    home = tmp_path / "isolated-home"
    folder = home / ".config" / "decoy-qa"
    folder.mkdir(parents=True, mode=0o700)
    folder.chmod(0o700)
    if state == "empty":
        (folder / "agent-token").touch(mode=0o600)
    done = launch_cli(args, home)
    assert done.returncode == 2 and done.stderr.startswith("error:")
    assert not (args.run_root / "pass-1" / "testers").exists()
    assert not list(args.run_root.rglob("capture.log"))


@pytest.mark.parametrize("state", ["omitted", "empty"])
def test_p8_the_image_refuses_a_missing_guest_token_with_exit_78_and_runs_no_agent(
    node: Node, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, state: str
) -> None:
    args = _node.launch_args(node, tmp_path, monkeypatch, tester="p2")
    inbox = tmp_path / "inbox"
    inbox.mkdir()
    empty = tmp_path / "empty-token"
    empty.touch(mode=0o600)
    spec = argv.TesterSpec(
        args.pass_id, args.tester, node.image, os.getuid(), os.getgid(), node.proxy_address,
        ("p2-aaaaaa",), args.bundle, args.docs, (args.corpus[0],), inbox, empty,
        args.brief, BRIEFS / f"{args.brief}.md", "s9", "1.0.0",
    )  # fmt: skip
    cmd = argv.tester_run(spec, _node.TOPO)
    if state == "omitted":
        at = next(i for i, part in enumerate(cmd) if part.endswith(f":{argv.IN_TOKEN}:ro"))
        del cmd[at - 1 : at + 1]  # the `--volume` flag and its value
    done = subprocess.run(cmd, capture_output=True, text=True, timeout=300, check=False)
    assert done.returncode == 78
    assert "qa-entry: the agent token is missing" in done.stderr
    assert "started=1" not in done.stdout  # the stub prints this first line when it runs
