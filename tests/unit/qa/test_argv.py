"""AT-10 (argv table): one case per row of plan 10a.5, and the topology descriptor reader.

Every address and port in an argv comes from `scripts/qa/proxy/topology.toml`; a case that changes
the descriptor must change the argv, so a hard-coded copy cannot hide.
"""

from __future__ import annotations

import dataclasses
import re
from pathlib import Path

import pytest
from scripts.qa.sandbox import SandboxError, argv

TOPO = argv.load_topology()
DIGEST = "docker.io/library/ubuntu@sha256:" + "ab" * 32
SQUID = "docker.io/ubuntu/squid@sha256:" + "cd" * 32
SPEC = argv.TesterSpec(
    pass_id="pass-1",
    tester="p1",
    image=DIGEST,
    uid=1000,
    gid=1000,
    proxy_address="10.89.7.2",
    ids=("p1-aaaaaa", "p1-bbbbbb"),
    bundle=Path("/srv/qa/bundle"),
    docs=Path("/srv/qa/docs"),
    corpus=(Path("/srv/qa/corpus/single-csv-s"),),
    inbox=Path("/home/u/decoy-qa-runs/pass-1/p1/inbox"),
    token_file=Path("/home/u/.config/decoy-qa/agent-token"),
    charter="p1-solo-developer",
    brief=Path("/srv/qa/briefs/p1-solo-developer.md"),
)
BRIEF_IN_IMAGE = "/opt/qa/briefs/p1-solo-developer.md"
BRIEF_IN_GUEST = "/Volumes/My Shared Files/qa-ro/briefs/p1-solo-developer.md"


def _flag_values(cmd: list[str], flag: str) -> list[str]:
    return [cmd[i + 1] for i, a in enumerate(cmd[:-1]) if a == flag]


def test_the_descriptor_holds_the_plan_values() -> None:
    assert TOPO.proxy_port == 3128 and TOPO.model_port == 443
    assert TOPO.linux_subnet == "10.89.7.0/24" and TOPO.mac_subnet == "192.168.64.0/24"
    assert TOPO.mac_proxy_address == "192.168.64.1" and TOPO.model_host


@pytest.mark.parametrize(
    "edit",
    [
        lambda t: t.replace("proxy_port = 3128", 'proxy_port = "3128"'),
        lambda t: t.replace("proxy_port = 3128", "proxy_port = 99999"),
        lambda t: t.replace("10.89.7.0/24", "10.89.7.0/33"),
        lambda t: t.replace("192.168.64.1", "not-an-address"),
        lambda t: t + "extra = 1\n",
        lambda t: t.replace("model_port = 443\n", ""),
        lambda t: t.replace("model_host", "model_host_x"),
    ],
)
def test_the_descriptor_reader_fails_closed(tmp_path: Path, edit) -> None:
    good = (argv.TOPOLOGY).read_text()
    bad = tmp_path / "topology.toml"
    bad.write_text(edit(good))
    with pytest.raises(SandboxError):
        argv.load_topology(bad)


def test_n1_the_internal_network_has_no_route_out_and_the_egress_one_does() -> None:
    internal = argv.network_internal(TOPO)
    assert internal == [
        "podman", "network", "create", "--internal", "--disable-dns",
        "--subnet", TOPO.linux_subnet, "qa-internal",
    ]  # fmt: skip
    assert "--disable-dns" in internal, "the tester network must have no name service"
    assert argv.network_egress() == ["podman", "network", "create", "qa-egress"]


def test_n2_the_proxy_is_dual_homed_read_only_and_publishes_nothing() -> None:
    cmd = argv.proxy_run(SQUID, Path("/srv/qa/squid.conf"))
    assert cmd[:3] == ["podman", "run", "-d"]
    assert _flag_values(cmd, "--name") == ["qa-proxy"]
    assert _flag_values(cmd, "--network") == ["qa-internal,qa-egress"]
    assert "--read-only" in cmd and "--cap-drop=ALL" in cmd and "--cap-add=SETUID,SETGID" in cmd
    assert _flag_values(cmd, "--volume") == ["/srv/qa/squid.conf:/etc/squid/squid.conf:ro"]
    assert "-p" not in cmd and "--publish" not in cmd and "--privileged" not in cmd
    assert cmd[-1] == SQUID


def test_images_must_be_named_by_digest() -> None:
    with pytest.raises(SandboxError):
        argv.proxy_run("docker.io/ubuntu/squid:latest", Path("/srv/qa/squid.conf"))
    with pytest.raises(SandboxError):
        argv.tester_run(dataclasses.replace(SPEC, image="ubuntu:22.04"), TOPO)


def test_n3_inspect_reads_the_proxy_address_and_an_image_digest() -> None:
    addr = argv.inspect_proxy_address()
    assert addr[:2] == ["podman", "inspect"] and addr[-1] == "qa-proxy"
    assert "qa-internal" in " ".join(addr)
    assert argv.inspect_image_digest(DIGEST)[:3] == ["podman", "image", "inspect"]


def test_n4_the_tester_container_flags() -> None:
    cmd = argv.tester_run(SPEC, TOPO)
    assert cmd[:3] == ["podman", "run", "--rm"]
    assert _flag_values(cmd, "--network") == ["qa-internal"]
    assert _flag_values(cmd, "--name") == ["qa-pass-1-p1"]
    assert _flag_values(cmd, "--userns") == ["keep-id"] or "--userns=keep-id" in cmd
    assert _flag_values(cmd, "--user") == ["1000:1000"]
    assert "--read-only" in cmd and "--cap-drop=ALL" in cmd
    assert _flag_values(cmd, "--security-opt") == ["no-new-privileges"]
    assert _flag_values(cmd, "--memory") and _flag_values(cmd, "--pids-limit")
    assert _flag_values(cmd, "--label") == ["qa.pass=pass-1", "qa.tester=p1"]
    assert "--tmpfs" in cmd and "/work:size=2g" in _flag_values(cmd, "--tmpfs")
    assert "/fault:size=64m" not in _flag_values(cmd, "--tmpfs")
    for forbidden in ("-p", "--publish", "--privileged", "--net", "--network=host", "-P"):
        assert forbidden not in cmd
    # The image has ENTRYPOINT qa-entry, so only its arguments follow the image: the brief file,
    # then the issued ids. The entry is not named a second time.
    assert cmd[cmd.index(DIGEST) :] == [DIGEST, BRIEF_IN_IMAGE, "p1-aaaaaa", "p1-bbbbbb"]
    assert argv.ENTRY not in cmd


def test_n4_mounts_are_read_only_except_the_inbox() -> None:
    mounts = _flag_values(argv.tester_run(SPEC, TOPO), "--volume")
    writable = [m for m in mounts if not m.endswith(":ro")]
    assert writable == [f"{SPEC.inbox}:/work/inbox"]
    assert f"{SPEC.token_file}:/run/qa/agent-token:ro" in mounts
    assert f"{SPEC.brief}:{BRIEF_IN_IMAGE}:ro" in mounts
    assert "/srv/qa/bundle:/opt/qa/bundle:ro" in mounts
    assert "/srv/qa/docs:/opt/qa/docs:ro" in mounts
    assert "/srv/qa/corpus/single-csv-s:/opt/qa/corpus/single-csv-s:ro" in mounts


def test_n4_the_environment_is_structural_and_holds_no_secret() -> None:
    env = dict(e.split("=", 1) for e in _flag_values(argv.tester_run(SPEC, TOPO), "--env"))
    assert env["HTTPS_PROXY"] == f"http://10.89.7.2:{TOPO.proxy_port}"
    # `qa-entry` sets the inbox and the id list itself; the ids have one source, the arguments.
    assert "QA_INBOX" not in env and "QA_FINDING_IDS" not in env
    assert not [k for k in env if re.search(r"KEY|TOKEN|SECRET|PASS(WORD)?$|AUTH", k)]


def test_n4_the_fault_volume_and_the_evidence_mount_are_opt_in() -> None:
    fault = argv.tester_run(dataclasses.replace(SPEC, fault=True), TOPO)
    assert "/fault:size=64m" in _flag_values(fault, "--tmpfs")
    evid = argv.tester_run(dataclasses.replace(SPEC, evidence=Path("/srv/qa/evidence")), TOPO)
    assert "/srv/qa/evidence:/opt/qa/evidence:ro" in _flag_values(evid, "--volume")


@pytest.mark.parametrize(
    "change",
    [
        {"pass_id": "Bad Pass"},
        {"pass_id": "../x"},
        {"tester": "p1;rm"},
        {"tester": ""},
        {"ids": ("NOT AN ID",)},
        {"ids": ("p1-a,b",)},
        {"charter": "../x"},
        {"proxy_address": "not-an-address"},
        {"inbox": Path("/a:b/inbox")},
        {"uid": -1},
        {"uid": 0},
    ],
)
def test_n4_invalid_ids_and_values_are_refused(change: dict[str, object]) -> None:
    with pytest.raises(SandboxError):
        argv.tester_run(dataclasses.replace(SPEC, **change), TOPO)


def test_n5_stop_and_remove_name_one_container() -> None:
    assert argv.stop("qa-pass-1-p1") == ["podman", "stop", "--time", "30", "qa-pass-1-p1"]
    assert argv.rm("qa-pass-1-p1") == ["podman", "rm", "-f", "qa-pass-1-p1"]
    for bad in ("", "-a", "--all", "x y", "a;b"):
        with pytest.raises(SandboxError):
            argv.stop(bad)
        with pytest.raises(SandboxError):
            argv.rm(bad)


def test_n6_the_label_lookup_names_the_pass_and_the_tester() -> None:
    both = argv.ps("pass-1", "p1")
    assert both[:4] == ["podman", "ps", "-a", "-q"]
    assert _flag_values(both, "--filter") == ["label=qa.pass=pass-1", "label=qa.tester=p1"]
    assert _flag_values(argv.ps("pass-1"), "--filter") == ["label=qa.pass=pass-1"]
    with pytest.raises(SandboxError):
        argv.ps("a b")


def test_h1_the_keychain_probe_and_the_vmnet_reads() -> None:
    assert argv.keychain_probe() == [
        "security", "find-generic-password", "-a", "decoy-qa", "-s", "decoy-qa-keychain-probe", "-w",
    ]  # fmt: skip
    assert argv.vmnet_read("Shared_Net_Address")[:2] == ["defaults", "read"]
    assert argv.vmnet_read("Shared_Net_Address")[-1] == "Shared_Net_Address"
    with pytest.raises(SandboxError):
        argv.vmnet_read("Anything_Else")


def test_t1_clone_from_the_base_image() -> None:
    assert argv.tart_clone("qa-pass-1-p1") == ["tart", "clone", "qa-macos15-base", "qa-pass-1-p1"]
    with pytest.raises(SandboxError):
        argv.tart_clone("qa-macos15-base --x")


def test_t2_run_has_one_read_only_share_and_no_writable_one() -> None:
    cmd = argv.tart_run("qa-pass-1-p1", Path("/srv/qa/ro"))
    assert cmd == ["tart", "run", "--no-graphics", "--dir=qa-ro:/srv/qa/ro:ro", "qa-pass-1-p1"]
    assert not [a for a in cmd if a.startswith("--net")]
    with pytest.raises(SandboxError):
        argv.tart_run("qa-pass-1-p1", Path("/srv/qa/r:o"))


def test_t3_the_guest_checks() -> None:
    c = "qa-pass-1-p1"
    assert argv.exec_true(c) == ["tart", "exec", c, "true"]
    assert argv.exec_gateway(c) == ["tart", "exec", c, "route", "-n", "get", "default"]
    assert argv.exec_shasum(c)[3:] == ["sudo", "-n", "shasum", "-a", "256", "/etc/pf.qa.conf"]
    assert argv.exec_pf_enable(c)[3:] == ["sudo", "-n", "pfctl", "-E", "-f", "/etc/pf.qa.conf"]
    assert argv.exec_pf_info(c)[3:] == ["sudo", "-n", "pfctl", "-s", "info"]
    probe = argv.exec_direct_probe(c, TOPO)
    assert probe[3:9] == ["sudo", "-n", "-u", "qa", "-H", "env"]
    assert probe[-1] == f"https://{TOPO.model_host}:{TOPO.model_port}/"
    assert "--noproxy" in probe and "HTTPS_PROXY" in " ".join(probe)  # unset, never set


def test_t4_the_run_takes_the_token_on_stdin_and_the_proxy_from_the_topology() -> None:
    cmd = argv.exec_run("qa-pass-1-p1", "p1-solo-developer", ("p1-aaaaaa", "p1-bbbbbb"), TOPO)
    assert cmd[:4] == ["tart", "exec", "-i", "qa-pass-1-p1"]
    assert cmd[4:9] == ["sudo", "-n", "-u", "qa", "-H"]
    assert f"HTTPS_PROXY=http://{TOPO.mac_proxy_address}:{TOPO.proxy_port}" in cmd
    assert cmd[-4:] == ["/usr/local/bin/qa-entry", BRIEF_IN_GUEST, "p1-aaaaaa", "p1-bbbbbb"]
    assert not [a for a in cmd if a.startswith(("QA_INBOX=", "QA_FINDING_IDS="))]
    with pytest.raises(SandboxError):
        argv.exec_run("qa-pass-1-p1", "x", ("a b",), TOPO)


def test_the_entry_arguments_are_one_brief_path_then_the_ids() -> None:
    assert argv.brief_path("p1-solo-developer", "/opt/qa") == BRIEF_IN_IMAGE
    assert argv.entry_args("p1-solo-developer", ("p1-aaaaaa",), "/opt/qa") == [
        BRIEF_IN_IMAGE, "p1-aaaaaa",
    ]  # fmt: skip
    linux = argv.tester_run(SPEC, TOPO)
    mac = argv.exec_run("qa-pass-1-p1", "p1-solo-developer", SPEC.ids, TOPO)
    assert linux[linux.index(DIGEST) + 1 :][1:] == mac[mac.index(argv.ENTRY) + 1 :][1:]


def test_t5_the_export_is_a_tar_stream_of_the_inbox() -> None:
    assert argv.exec_export("qa-pass-1-p1")[3:] == [
        "sudo", "-n", "tar", "-C", "/Users/qa", "-cf", "-", "inbox",
    ]  # fmt: skip


def test_t6_stop_delete_and_list() -> None:
    c = "qa-pass-1-p1"
    assert argv.tart_stop(c) == ["tart", "stop", "--timeout", "60", c]
    assert argv.tart_delete(c) == ["tart", "delete", c]
    assert argv.tart_list() == ["tart", "list"]


def test_s1_squid_runs_in_the_foreground_with_the_checked_in_config() -> None:
    assert argv.squid_run(Path("/srv/decoy")) == [
        "squid", "-N", "-f", "/srv/decoy/scripts/qa/proxy/squid.conf",
    ]  # fmt: skip


def test_k1_and_k2_the_token_travels_on_stdin_and_is_removed_by_a_fixed_command() -> None:
    copy = argv.ssh_token_copy("qa-node")
    assert copy[:3] == ["ssh", "--", "qa-node"] and len(copy) == 4
    assert "umask 077" in copy[3] and "mv " in copy[3] and "agent-token" in copy[3]
    assert argv.ssh_token_remove("qa-node") == [
        "ssh", "--", "qa-node", "rm -f ~/.config/decoy-qa/agent-token",
    ]  # fmt: skip
    for bad in ("", "-oProxyCommand=x", "a b", "a;b"):
        with pytest.raises(SandboxError):
            argv.ssh_token_copy(bad)


def test_the_table_has_a_case_for_every_public_builder() -> None:
    builders = {
        n for n, f in vars(argv).items()
        if callable(f) and getattr(f, "__module__", "") == argv.__name__
        and not n.startswith("_") and n not in {"load_topology", "check_ids", "container_name", "proxy_url"}
        and not isinstance(f, type)
    }  # fmt: skip
    text = Path(__file__).read_text()
    assert [n for n in sorted(builders) if f"argv.{n}(" not in text] == []


def test_n7_the_image_modules_are_hashed_with_no_network_and_no_mount() -> None:
    cmd = argv.image_hash(DIGEST)
    assert _flag_values(cmd, "--network") == ["none"] and "--volume" not in cmd
    assert _flag_values(cmd, "--entrypoint") == ["sha256sum"]
    assert cmd[-3:] == [DIGEST, "/opt/qa/io.py", "/opt/qa/submission.py"]
    with pytest.raises(SandboxError):
        argv.image_hash("ubuntu:22.04")


def test_t3_the_guest_module_copies_are_hashed() -> None:
    assert argv.exec_module_hash("qa-pass-1-p1")[3:] == [
        "shasum", "-a", "256", "/usr/local/lib/qa/io.py", "/usr/local/lib/qa/submission.py",
    ]  # fmt: skip


@pytest.mark.parametrize(
    "needed",
    ["--userns=keep-id", "--read-only", "--cap-drop=ALL", "no-new-privileges", "--memory",
     "--pids-limit", "--user"],
)  # fmt: skip
def test_n4_every_isolation_flag_is_in_the_row(needed: str) -> None:
    """The image has no USER line, so each flag is the only thing standing in for it."""
    cmd = argv.tester_run(SPEC, TOPO)
    stripped = [a for a in cmd if needed not in a]
    assert len(stripped) < len(cmd), needed


def test_n4_a_root_user_is_refused() -> None:
    for change in ({"uid": 0}, {"gid": -1}):
        with pytest.raises(SandboxError):
            argv.tester_run(dataclasses.replace(SPEC, **change), TOPO)
