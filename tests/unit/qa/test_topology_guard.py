"""AT-15: the egress constants in every file equal the topology descriptor.

`scripts/qa/proxy/topology.toml` is the one source of the proxy port, both subnets, the Mac proxy
address and the model endpoint. This guard parses the real files (Squid config, pf config, the
rows the argv table builds, the entrypoint and the node notes) and compares each with the
descriptor. No expected value is written in this test: a changed file or a changed descriptor
makes it red.
"""

from __future__ import annotations

import re
import shlex
import shutil
from collections.abc import Callable
from pathlib import Path

import pytest
from scripts.qa.sandbox import argv
from tests.unit.qa._paths import QA_SCRIPTS

SQUID = Path("proxy/squid.conf")
PF = Path("proxy/pf.qa.conf")
ENTRY = Path("image/qa-entry.sh")
NODES = Path("nodes.md")
ARGV = Path("sandbox/argv.py")
TOPOLOGY = Path("proxy/topology.toml")
GUARDED = (SQUID, PF, ENTRY, NODES, ARGV, TOPOLOGY)

IPV4 = re.compile(r"\b\d{1,3}(?:\.\d{1,3}){3}(?:/\d{1,2})?\b")
SPEC_BASE = dict(
    pass_id="pass-1",
    tester="p1",
    image="docker.io/library/ubuntu@sha256:" + "ab" * 32,
    uid=1000,
    gid=1000,
    proxy_address="10.89.7.2",
    ids=("p1-aaaaaa",),
    bundle=Path("/srv/qa/bundle"),
    docs=Path("/srv/qa/docs"),
    corpus=(),
    inbox=Path("/srv/qa/inbox"),
    token_file=Path("/srv/qa/token"),
    charter="p1-solo-developer",
    brief=Path("/srv/qa/briefs/p1-solo-developer.md"),
)


def _rows(path: Path) -> list[list[str]]:
    lines = (ln.strip() for ln in path.read_text(encoding="utf-8").splitlines())
    return [ln.split() for ln in lines if ln and not ln.startswith("#")]


def _literals(path: Path) -> set[str]:
    return set(IPV4.findall(path.read_text(encoding="utf-8")))


def _proxy_url_parts(url: str) -> tuple[str, int]:
    match = re.fullmatch(r"http://([^:/]+):(\d+)", url)
    assert match, "a proxy URL is not http://host:port"
    return match[1], int(match[2])


def _squid(root: Path, topo: argv.Topology) -> list[str]:
    rows = _rows(root / SQUID)
    bad: list[str] = []
    ports = [r for r in rows if r[0] == "http_port"]
    if [r[1:] for r in ports] != [[str(topo.proxy_port)]]:
        bad.append("squid http_port")
    sources = [r[3:] for r in rows if r[:3] == ["acl", "qa_nodes", "src"]]
    if len(sources) != 1 or sorted(sources[0]) != sorted([topo.linux_subnet, topo.mac_subnet]):
        bad.append("squid qa_nodes src")
    hosts = [r[3:] for r in rows if r[:2] == ["acl", "model_api"] and r[2] == "dstdomain"]
    if hosts != [["-n", topo.model_host]]:
        bad.append("squid dstdomain")
    tls = [r[3:] for r in rows if r[:2] == ["acl", "tls_port"] and r[2] == "port"]
    if tls != [[str(topo.model_port)]]:
        bad.append("squid port acl")
    return bad


BROADCAST = "255.255.255.255"  # DHCP's limited broadcast: a protocol constant, not a topology value


def _pf(root: Path, topo: argv.Topology) -> list[str]:
    rule = re.compile(r"pass out quick proto tcp to (\S+) port (\d+) keep state")
    dhcp = re.compile(r"pass quick proto udp from any port 68 to \{ ([^}]*) \} port 67 keep state")
    rows = [" ".join(r) for r in _rows(root / PF)]
    found = [m.groups() for r in rows if (m := rule.fullmatch(r))]
    bad = []
    if found != [(topo.mac_proxy_address, str(topo.proxy_port))]:
        bad.append("pf allowed address and port")
    hosts = [
        sorted(h.replace(",", " ").split())
        for r in rows
        if (m := dhcp.fullmatch(r))
        for h in m.groups()
    ]
    if hosts != [sorted([topo.mac_proxy_address, BROADCAST])]:
        bad.append("pf dhcp hosts")
    return bad


def _spec() -> argv.TesterSpec:
    return argv.TesterSpec(**SPEC_BASE)  # type: ignore[arg-type]


def _argv(topo: argv.Topology) -> list[str]:
    bad: list[str] = []
    cmd = argv.network_internal(topo)
    if _flag(cmd, "--subnet") != [topo.linux_subnet]:
        bad.append("argv internal network subnet")
    if "--disable-dns" not in cmd:
        bad.append("argv internal network dns")
    mac = argv.exec_run("clone", "p1-solo-developer", ("p1-aaaaaa",), topo)
    env = [a for a in mac if a.startswith("HTTPS_PROXY=")]
    if [_proxy_url_parts(e.split("=", 1)[1]) for e in env] != [
        (topo.mac_proxy_address, topo.proxy_port)
    ]:
        bad.append("argv guest proxy url")
    run = argv.tester_run(_spec(), topo)
    urls = [v.split("=", 1)[1] for v in _flag(run, "--env") if v.startswith("HTTPS_PROXY=")]
    if [_proxy_url_parts(u) for u in urls] != [(SPEC_BASE["proxy_address"], topo.proxy_port)]:
        bad.append("argv container proxy url")
    probe = argv.exec_direct_probe("clone", topo)
    if probe[-1] != f"https://{topo.model_host}:{topo.model_port}/":
        bad.append("argv direct probe endpoint")
    return bad


def _flag(cmd: list[str], flag: str) -> list[str]:
    return [cmd[i + 1] for i, a in enumerate(cmd[:-1]) if a == flag]


def _entry(root: Path, topo: argv.Topology) -> list[str]:
    text = (root / ENTRY).read_text(encoding="utf-8")
    code = "\n".join(ln for ln in text.splitlines() if not ln.lstrip().startswith("#"))
    bad = [
        needle
        for needle in (topo.model_host, topo.linux_subnet, topo.mac_subnet, topo.mac_proxy_address)
        if needle in text
    ]
    bad += [str(n) for n in (topo.proxy_port, topo.model_port) if re.search(rf"\b{n}\b", text)]
    if IPV4.search(text) or re.search(r"\blocalhost\b|://[^\s\"']+:\d+", code):
        bad.append("address literal")
    return [f"entrypoint holds a literal: {b}" for b in bad]


def _nodes(root: Path, topo: argv.Topology) -> list[str]:
    text = (root / NODES).read_text(encoding="utf-8")
    bad: list[str] = []
    lines = [ln.strip() for ln in text.splitlines() if "podman network create --internal" in ln]
    if [shlex.split(ln) for ln in lines] != [argv.network_internal(topo)]:
        bad.append("nodes.md internal network command")
    para = re.search(r"Check the NAT network\..*?\n\n", text, re.S)
    if para is None or set(IPV4.findall(para[0])) != {topo.mac_proxy_address, topo.mac_subnet}:
        bad.append("nodes.md NAT network values")
    return bad


def _everywhere(root: Path, topo: argv.Topology) -> list[str]:
    """Every address or subnet written in any guarded file, comments included, is a descriptor value."""
    allowed = {topo.linux_subnet, topo.mac_subnet, topo.mac_proxy_address, BROADCAST}
    bad: list[str] = []
    for rel in (SQUID, PF, ENTRY, NODES, ARGV):
        # The proxy container address in the test spec is a runtime value, not a guarded one.
        stray = _literals(root / rel) - allowed
        if stray:
            bad.append(f"{rel}: stray address literal")
    return bad


def mismatches(root: Path) -> list[str]:
    topo = argv.load_topology(root / TOPOLOGY)
    return [
        *_squid(root, topo),
        *_pf(root, topo),
        *_argv(topo),
        *_entry(root, topo),
        *_nodes(root, topo),
        *_everywhere(root, topo),
    ]


def _copy_tree(tmp_path: Path) -> Path:
    root = tmp_path / "qa"
    for rel in GUARDED:
        (root / rel).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(QA_SCRIPTS / rel, root / rel)
    return root


def test_every_file_equals_the_descriptor() -> None:
    assert mismatches(QA_SCRIPTS) == []


def test_the_descriptor_is_parsed_not_copied() -> None:
    topo = argv.load_topology(QA_SCRIPTS / TOPOLOGY)
    assert topo.proxy_port and topo.linux_subnet and topo.mac_subnet and topo.model_host


def _edit(rel: Path, old: str, new: str) -> Callable[[Path], None]:
    def apply(root: Path) -> None:
        path = root / rel
        text = path.read_text(encoding="utf-8")
        assert old in text, f"{rel} does not hold {old!r}"
        path.write_text(text.replace(old, new), encoding="utf-8")

    return apply


def _topology_value(key: str, new: str) -> Callable[[Path], None]:
    def apply(root: Path) -> None:
        path = root / TOPOLOGY
        text = path.read_text(encoding="utf-8")
        text, count = re.subn(rf"^{key} = .*$", f"{key} = {new}", text, flags=re.M)
        assert count == 1
        path.write_text(text, encoding="utf-8")

    return apply


def _descriptor(key: str) -> str:
    text = (QA_SCRIPTS / TOPOLOGY).read_text(encoding="utf-8")
    match = re.search(rf"^{key} = \"?([^\"\n]+)\"?$", text, re.M)
    assert match
    return match[1]


MUTATIONS = {
    "M6 squid port": _edit(SQUID, f"http_port {_descriptor('proxy_port')}", "http_port 3129"),
    "M7 squid subnet": _edit(SQUID, _descriptor("linux_subnet"), "10.99.7.0/24"),
    "squid mac subnet": _edit(SQUID, _descriptor("mac_subnet"), "192.168.65.0/24"),
    "squid host": _edit(SQUID, f"-n {_descriptor('model_host')}", "-n example.com"),
    "squid port acl": _edit(SQUID, "acl tls_port port 443", "acl tls_port port 8443"),
    "M7 pf address": _edit(PF, f"to {_descriptor('mac_proxy_address')} ", "to 192.168.64.2 "),
    "pf port": _edit(PF, f"port {_descriptor('proxy_port')} keep", "port 3129 keep"),
    "pf dhcp any host": _edit(PF, "to { 192.168.64.1, 255.255.255.255 } port 67", "to any port 67"),
    "pf dhcp other host": _edit(PF, "255.255.255.255 }", "192.168.64.77 }"),
    "entry address": _edit(
        ENTRY, '[ -n "${HTTPS_PROXY:-}"', 'p=192.168.64.1\n[ -n "${HTTPS_PROXY:-}"'
    ),
    "entry port": _edit(ENTRY, "NO_PROXY= ", "NO_PROXY=x:3128 "),
    "nodes subnet": _edit(
        NODES, f"--subnet {_descriptor('linux_subnet')}", "--subnet 10.89.8.0/24"
    ),
    "nodes mac address": _edit(
        NODES, f"give `{_descriptor('mac_proxy_address')}`", "give `192.168.64.9`"
    ),
    "descriptor port": _topology_value("proxy_port", "3129"),
    "descriptor linux subnet": _topology_value("linux_subnet", '"10.89.9.0/24"'),
    "descriptor mac address": _topology_value("mac_proxy_address", '"192.168.64.7"'),
    "descriptor model port": _topology_value("model_port", "8443"),
    "descriptor model host": _topology_value("model_host", '"example.com"'),
}


@pytest.mark.parametrize("name", sorted(MUTATIONS))
def test_a_changed_file_or_descriptor_turns_the_guard_red(tmp_path: Path, name: str) -> None:
    root = _copy_tree(tmp_path)
    assert mismatches(root) == []
    MUTATIONS[name](root)
    assert mismatches(root) != []
