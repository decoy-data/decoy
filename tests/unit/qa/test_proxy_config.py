"""AT-14: the shape of the Squid and pf configs, and the entrypoint's lack of egress literals.

The live allow and deny run against a real Squid is a Dell test in `tests/e2e/qa/` (slice S3).
Here the config is parsed as text: a reorder or a dropped rule turns a test red even though
Squid's implicit default would hide it at run time.
"""

from __future__ import annotations

import re

import pytest
from tests.unit.qa._paths import QA_SCRIPTS

SQUID = QA_SCRIPTS / "proxy" / "squid.conf"
PF = QA_SCRIPTS / "proxy" / "pf.qa.conf"
ENTRY = QA_SCRIPTS / "image" / "qa-entry.sh"

SUBNETS = {"10.89.7.0/24", "192.168.64.0/24"}
MODEL_HOST = "api.anthropic.com"


def _directives(path) -> list[list[str]]:
    rows = []
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line and not line.startswith("#"):
            rows.append(line.split())
    return rows


def _acl(rows: list[list[str]], name: str) -> list[list[str]]:
    return [r[2:] for r in rows if r[0] == "acl" and r[1] == name]


def _access(rows: list[list[str]]) -> list[list[str]]:
    return [r[1:] for r in rows if r[0] == "http_access"]


def test_squid_has_one_plain_port_and_no_tls_interception() -> None:
    rows = _directives(SQUID)
    assert [r for r in rows if r[0] == "http_port"] == [["http_port", "3128"]]
    names = {r[0] for r in rows}
    assert not names & {"https_port", "ssl_bump", "tls_outgoing_options", "sslcrtd_program"}


def test_the_source_acl_lists_only_the_two_qa_subnets() -> None:
    rows = _directives(SQUID)
    sources = [r for r in rows if r[0] == "acl" and r[2] == "src"]
    assert len(sources) == 1
    assert set(sources[0][3:]) == SUBNETS


def test_the_one_allow_line_is_connect_to_the_model_host_on_443() -> None:
    rows = _directives(SQUID)
    allows = [r for r in _access(rows) if r[0] == "allow"]
    assert len(allows) == 1
    names = allows[0][1:]
    assert names == ["connect_method", "model_api", "tls_port"]
    assert _acl(rows, "connect_method") == [["method", "CONNECT"]]
    assert _acl(rows, "model_api") == [["dstdomain", "-n", MODEL_HOST]]
    assert _acl(rows, "tls_port") == [["port", "443"]]


def test_the_last_access_line_is_deny_all() -> None:
    rows = _directives(SQUID)
    access = _access(rows)
    assert access[-1] == ["deny", "all"]
    allow_at = next(i for i, r in enumerate(access) if r[0] == "allow")
    assert allow_at < len(access) - 1
    assert all(r[0] == "deny" for i, r in enumerate(access) if i != allow_at)


def test_the_denies_before_the_allow_close_the_other_routes() -> None:
    access = _access(_directives(SQUID))
    assert access[:-2] == [
        ["deny", "!qa_nodes"],
        ["deny", "ip_literal"],
        ["deny", "!connect_method"],
        ["deny", "!tls_port"],
    ]


def test_squid_holds_no_node_path_and_no_disk_cache() -> None:
    rows = _directives(SQUID)
    by_name = {r[0]: r[1:] for r in rows}
    assert by_name["pid_filename"] == ["none"]
    assert by_name["cache"] == ["deny", "all"]
    assert "cache_dir" not in by_name
    for target in ("access_log", "cache_log"):
        assert by_name[target][0].startswith(("stdio:/dev/", "/dev/")), target
    text = SQUID.read_text(encoding="utf-8")
    assert not re.search(r"/(home|Users|var|opt|usr|etc)/", text)


def test_pf_blocks_everything_then_allows_only_the_proxy_and_dhcp() -> None:
    rows = _directives(PF)
    assert rows[0] == ["set", "skip", "on", "lo0"]
    assert rows[1] == ["block", "drop", "all"]
    passes = [" ".join(r) for r in rows[2:]]
    assert len(passes) == 2
    assert any("proto tcp" in p and "to 192.168.64.1 port 3128" in p for p in passes)
    dhcp = [p for p in passes if "proto udp" in p and "port 68" in p and "port 67" in p]
    # DHCP goes to the host and the limited broadcast only, never "any" host (M2).
    assert len(dhcp) == 1 and "to { 192.168.64.1, 255.255.255.255 } port 67" in dhcp[0]
    text = PF.read_text(encoding="utf-8")
    addresses = set(re.findall(r"\b\d{1,3}(?:\.\d{1,3}){3}\b", text))
    assert addresses == {"192.168.64.1", "255.255.255.255"}


def test_the_entrypoint_holds_no_address_or_port_literal() -> None:
    text = ENTRY.read_text(encoding="utf-8")
    assert text.startswith("#!")
    assert "HTTPS_PROXY" in text
    code = "\n".join(line for line in text.splitlines() if not line.lstrip().startswith("#"))
    assert not re.search(r"\b\d{1,3}(?:\.\d{1,3}){3}\b", code)
    assert not re.search(r"\b(3128|443|80)\b", code)
    assert not re.search(r":\d{2,5}\b", code)


@pytest.mark.parametrize("name", ["squid.conf", "pf.qa.conf"])
def test_the_configs_are_not_empty(name: str) -> None:
    assert (QA_SCRIPTS / "proxy" / name).stat().st_size > 0


def _run_entry(tmp_path, uid: str):
    import os
    import subprocess

    fake = tmp_path / "bin"
    fake.mkdir(exist_ok=True)
    (fake / "id").write_text(f"#!/bin/sh\necho {uid}\n", encoding="utf-8")
    (fake / "id").chmod(0o755)
    env = {"PATH": f"{fake}:{os.environ['PATH']}", "QA_INBOX": "/nowhere"}
    return subprocess.run(
        ["/bin/sh", str(ENTRY), "charter.md", "f-tester1-001"],
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )


def test_the_entrypoint_refuses_to_run_as_root(tmp_path) -> None:
    root = _run_entry(tmp_path, "0")
    assert root.returncode == 78
    assert root.stderr.strip() == "qa-entry: refusing to run as root"
    other = _run_entry(tmp_path, "1000")
    assert other.returncode == 78
    assert "root" not in other.stderr
