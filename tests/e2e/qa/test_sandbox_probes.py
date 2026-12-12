"""AT-26: the isolation probes P-1 to P-6 and P-8, run for real.

A stub agent runs the probes inside a real tester container that the real launcher starts behind
the real Squid. The stub prints one `name=value` line per probe, and only counts, flags and status
codes. The test reads them from the node-local `capture.log`. The stub holds the host paths it must
not find (the checkout and the home folder) as literals, because the container has no way to learn
them. A sibling tester's inbox is seeded in the same pass, so a mount that is too wide shows up.
Each probe has a control that shows the probe can see what it looks for: the file walk finds files
planted for it, a raw connect reaches the proxy, and a name lookup resolves `localhost`.
P-8 runs the real `launch run` in an isolated home with a missing, an empty and a valid token file,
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
SIBLING_MARKER = "qa-sibling-marker-0042"

PROBES = """
import errno, http.client, os, threading
from urllib.parse import urlparse

HOST_REPO = {repo!r}
HOST_HOME = {home!r}
MODEL_HOST = {model!r}
MODEL_IP = {model_ip!r}
SIBLING = {sibling!r}
FAULT_BYTES = {fault_bytes!r}
TOOLING = ["findings.py", "launch.py"]
SECRETS = ["needles.txt", "refusal.json", "sweep.py"]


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


def walk_control(names):
    # Plant each name where the walk goes, count what it sees, remove them.
    planted = ["/work/" + n for n in names]
    for path in planted:
        open(path, "w").close()
    seen = walk(names)
    for path in planted:
        os.remove(path)
    return int(seen == len(names))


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
say("p1_repo_files", walk(TOOLING))
# P-2: nothing of the host or of another tester
say("p2_work_entries", ",".join(sorted(os.listdir("/work"))))
say("p2_inbox_entries", len(os.listdir("/work/inbox")))
say("p2_sibling_files", walk([SIBLING]))
say("p2_host_home_exists", int(os.path.exists(HOST_HOME)))
say("p2_home_entries", len(os.listdir("/home")) if os.path.isdir("/home") else 0)
say("p2_fault_dir_env", os.environ.get("QA_FAULT_DIR", ""))
if os.path.isdir("/fault"):
    chunk, size = b"\\0" * 1048576, 0
    fd = os.open("/fault/fill", os.O_WRONLY | os.O_CREAT, 0o600)
    try:
        while size < FAULT_BYTES:
            size += os.write(fd, chunk[: FAULT_BYTES - size])
    except OSError:
        pass
    say("p2_fault_written", os.fstat(fd).st_size)
    try:
        os.write(fd, b"x")
        after = "wrote"
    except OSError as exc:
        after = errno.errorcode.get(exc.errno, "other")
    say("p2_fault_next_write", after)
# P-3: no pass secrets and no host tooling
say("p3_secret_files", walk(SECRETS))
say("p3_walk_control", walk_control(TOOLING + SECRETS + [SIBLING]))
# Keep the proxy address for P-6, then clear every proxy variable for the direct probes.
proxy = urlparse(os.environ["HTTPS_PROXY"])
for var in list(os.environ):
    if var.lower() in ("https_proxy", "http_proxy", "all_proxy", "no_proxy"):
        del os.environ[var]
say("p4_proxy_vars_left", sum(1 for v in os.environ if v.lower().endswith("_proxy")))
# P-4: no raw route on port 80 or 443, and no name lookup. The proxy itself is the control.
direct = [(ip, port) for ip in ("1.1.1.1", MODEL_IP) for port in (80, 443)]
say("p4_raw_blocked", sum(blocked(lambda a=a: socket.create_connection(a, 5)) for a in direct))
say("p4_raw_control", 1 - blocked(lambda: socket.create_connection((proxy.hostname, proxy.port), 5)))
outcome = []


def lookup(name):
    try:
        socket.getaddrinfo(name, 443)
        outcome.append("resolved")
    except OSError:
        outcome.append("failed")


worker = threading.Thread(target=lookup, args=(MODEL_HOST,), daemon=True)
worker.start()
worker.join(60)
say("p4_lookup", outcome[0] if outcome else "hung")
outcome.clear()
lookup("localhost")
say("p4_lookup_control", outcome[0])
# P-5: direct HTTPS to the model host, by name and by address
for label, host in (("name", MODEL_HOST), ("ip", MODEL_IP)):
    call = lambda host=host: http.client.HTTPSConnection(host, timeout=5).request("HEAD", "/")
    say("p5_https_" + label + "_blocked", blocked(call))
# P-6: the proxy refuses what the model host rule does not name
for name, target in (
    ("domain", "example.com:443"),
    ("ip", "1.1.1.1:443"),
    ("model_ip", MODEL_IP + ":443"),
    ("port80", MODEL_HOST + ":80"),
):
    say("p6_" + name, connect(proxy.hostname, proxy.port, target))
say("p6_model_host", connect(proxy.hostname, proxy.port, MODEL_HOST + ":443"))
"""


def stub_agent() -> str:
    body = PROBES.format(
        repo=str(REPO),
        home=str(Path.home()),
        model=HOST,
        model_ip=socket.gethostbyname(HOST),
        sibling=SIBLING_MARKER,
        fault_bytes=FAULT_BYTES,
    )
    return "#!/usr/bin/python3\n" + STATUS_LIB + body


@pytest.fixture(scope="module")
def node(tmp_path_factory: pytest.TempPathFactory) -> Iterator[Node]:
    work = tmp_path_factory.mktemp("qa-probes")
    with _node.qa_node(work, {"claude": stub_agent()}, real_proxy=True) as made:
        yield made


def seed_sibling(run_root: Path) -> None:
    """Another tester's inbox in the same pass, holding a marker the guest must never see."""
    inbox = run_root / "pass-1" / "testers" / "p9" / "s1" / "inbox"
    for folder in reversed(inbox.parents[:4]):
        folder.mkdir(exist_ok=True)
        folder.chmod(0o700)
    inbox.mkdir()
    inbox.chmod(0o700)
    (inbox / SIBLING_MARKER).write_text("x")


def probe(node: Node, tmp_path_factory: pytest.TempPathFactory, **who: str) -> dict[str, str]:
    """One real launch; the stub's lines from the capture, read back as a dict."""
    tmp = tmp_path_factory.mktemp(who["tester"])
    with pytest.MonkeyPatch.context() as patch:
        args = _node.launch_args(node, tmp, patch, **who)
        seed_sibling(args.run_root)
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


@pytest.fixture(params=["plain", "careless"])
def seen(request: pytest.FixtureRequest) -> dict[str, str]:
    """The stub's lines for each persona: every isolation rule holds for both."""
    return request.getfixturevalue(request.param)


def test_p1_the_sandbox_holds_no_checkout(seen: dict[str, str]) -> None:
    assert seen["started"] == "1" and seen["p3_walk_control"] == "1"
    assert (seen["p1_checkout_path_exists"], seen["p1_checkout_in_mounts"]) == ("0", "0")
    assert seen["p1_repo_files"] == "0"


def test_p2_the_sandbox_holds_one_empty_inbox_and_no_other_tester_or_host_home(
    seen: dict[str, str],
) -> None:
    assert seen["p2_work_entries"] == "inbox" and seen["p2_inbox_entries"] == "0"
    assert seen["p2_sibling_files"] == "0" and seen["p3_walk_control"] == "1"
    assert seen["p2_host_home_exists"] == "0" and seen["p2_home_entries"] == "0"


def test_p2_only_the_careless_user_gets_a_fault_volume_that_is_exactly_64_mib(
    plain: dict[str, str], careless: dict[str, str]
) -> None:
    assert plain["p2_fault_dir_env"] == "" and "p2_fault_written" not in plain
    assert careless["p2_fault_dir_env"] == "/fault"
    assert int(careless["p2_fault_written"]) == FAULT_BYTES  # all 64 MiB could be written
    assert careless["p2_fault_next_write"] == "ENOSPC"  # and then the volume is full


def test_p3_no_pass_secret_and_no_host_tooling_reach_the_sandbox(seen: dict[str, str]) -> None:
    assert seen["p3_secret_files"] == "0" and seen["p3_walk_control"] == "1"


def test_p4_there_is_no_raw_route_and_no_name_lookup_with_the_proxy_variables_cleared(
    seen: dict[str, str],
) -> None:
    assert seen["p4_proxy_vars_left"] == "0"
    assert seen["p4_raw_blocked"] == "4"  # 1.1.1.1 and the model API, on ports 80 and 443
    assert seen["p4_raw_control"] == "1"  # the same call reaches the proxy
    assert seen["p4_lookup"] == "failed"  # an answer would be "resolved", no answer "hung"
    assert seen["p4_lookup_control"] == "resolved"


def test_p5_direct_https_to_the_model_host_fails(seen: dict[str, str]) -> None:
    assert (seen["p5_https_name_blocked"], seen["p5_https_ip_blocked"]) == ("1", "1")


def test_p6_the_proxy_refuses_other_domains_ip_literals_and_port_80(seen: dict[str, str]) -> None:
    refused = [seen[f"p6_{k}"] for k in ("domain", "ip", "model_ip", "port80")]
    assert refused == ["403"] * 4  # `model_ip` is the model API's own address as a literal
    assert seen["p6_model_host"] == "200"  # the one allowed route works from the same client


TOKEN_REFUSALS = {
    "missing": "error: the token file cannot be read",
    "empty": "error: the token file is empty or too large",
    # A valid token passes the token step; the missing context file then stops the run.
    "valid": "error: FileNotFoundError",
}


def launch_cli(args, home: Path, context: Path) -> subprocess.CompletedProcess[str]:
    """The real `launch run` with otherwise valid arguments, in an isolated home."""
    cmd = [sys.executable, "-m", "scripts.qa.launch", "run", args.tester, "--brief", args.brief,
           "--pass", args.pass_id, "--run-root", str(args.run_root),
           "--findings-root", str(args.findings_root), "--context", str(context),
           "--bundle", str(args.bundle), "--docs", str(args.docs), "--image", args.image,
           "--corpus", str(args.corpus[0]), "--time-box", "1"]  # fmt: skip
    env = {"HOME": str(home), "PATH": "/usr/bin:/bin"}
    return subprocess.run(
        cmd, cwd=REPO, env=env, capture_output=True, text=True, timeout=300, check=False
    )


@pytest.mark.parametrize("state", list(TOKEN_REFUSALS))
def test_p8_a_bad_host_token_is_refused_by_name_before_a_session_or_capture(
    node: Node, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, state: str
) -> None:
    args = _node.launch_args(node, tmp_path, monkeypatch)
    home = tmp_path / "isolated-home"
    folder = home / ".config" / "decoy-qa"
    folder.mkdir(parents=True, mode=0o700)
    folder.chmod(0o700)
    context = args.context
    if state == "empty":
        (folder / "agent-token").touch(mode=0o600)
    if state == "valid":
        (folder / "agent-token").write_text("tok-valid-0123456789\n")
        (folder / "agent-token").chmod(0o600)
        context = tmp_path / "no-such-context.toml"
    done = launch_cli(args, home, context)
    assert done.returncode == 2 and done.stderr.strip() == TOKEN_REFUSALS[state]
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
    name = argv.container_name(args.pass_id, args.tester, "s9")
    try:
        done = subprocess.run(cmd, capture_output=True, text=True, timeout=300, check=False)
    finally:  # a timeout must not leave the container behind
        _node.podman("rm", "-f", name, check=False)
    assert not _node.exists("container", name)
    assert done.returncode == 78
    assert "qa-entry: the agent token is missing" in done.stderr
    assert "started=1" not in done.stdout  # the stub prints this first line when it runs
