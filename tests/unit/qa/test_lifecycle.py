"""AT-10 (lifecycles): the Linux and Tart steps with a fake command runner. No container and no
guest starts. A failure injected at each step must still run that step's cleanup, and the inbox
is published before anything is deleted."""

from __future__ import annotations

import hashlib
import io as _io
import os
import tarfile
from collections.abc import Callable
from pathlib import Path

import pytest
from scripts.qa.sandbox import (
    QA_DIR,
    Result,
    SandboxError,
    argv,
    candidates,
    capacity,
    podman,
    tart,
)
from tests.unit.qa.test_candidates import Env, candidate_text

TOPO = argv.load_topology()
IMAGE = "docker.io/library/ubuntu@sha256:" + "ab" * 32
NAME = "qa-pass-1-p1"


def module_sums(prefix: str) -> bytes:
    return "\n".join(
        f"{hashlib.sha256((QA_DIR / n).read_bytes()).hexdigest()}  {prefix}/{n}"
        for n in ("io.py", "submission.py")
    ).encode()


def finding_files(ident: str = "p1-aaaaaa", **over: object) -> dict[str, bytes]:
    return {f"{ident}.toml": candidate_text(id=ident, **over).encode()}


class Node:
    """A scriptable fake of one node. `hook(argv)` may return a Result or raise to inject faults."""

    def __init__(self) -> None:
        self.calls: list[list[str]] = []
        self.hook: Callable[[list[str]], Result | None] = lambda cmd: None
        self.listed: list[str] = []  # container ids (Linux) or clone names (Tart)
        self.hash_out = b""

    def __call__(self, cmd: list[str], **kw: object) -> Result:
        self.calls.append(cmd)
        got = self.hook(cmd)
        return got if got is not None else self.default(cmd, kw)

    def default(self, cmd: list[str], kw: dict[str, object]) -> Result:
        return Result(0)

    def ran(self, *prefix: str) -> list[int]:
        return [i for i, c in enumerate(self.calls) if c[: len(prefix)] == list(prefix)]


# Linux -------------------------------------------------------------------------------------
class Linux(Node):
    def __init__(
        self, env: Env, inbox_files: dict[str, bytes], capture: bytes = b"", code: int = 0
    ):
        super().__init__()
        self.env, self.files, self.capture, self.code = env, inbox_files, capture, code
        self.hash_out = module_sums("/opt/qa")
        self.inbox_at_stop: list[bool] = []
        self.rm_name_code = 0
        self.left_after_rm = False

    def default(self, cmd: list[str], kw: dict[str, object]) -> Result:
        if cmd[:2] == ["podman", "run"] and "sha256sum" in cmd:
            return Result(0, self.hash_out)
        if cmd[:2] == ["podman", "run"]:
            for name, blob in self.files.items():
                (self.env.paths.inbox / name).write_bytes(blob)
            os.write(kw["stdout_fd"], self.capture)  # type: ignore[arg-type]
            self.listed = ["abc123def456"]
            return Result(self.code)
        if cmd[:2] == ["podman", "stop"]:
            self.inbox_at_stop.append(self.env.paths.inbox.exists())
        if cmd[:3] == ["podman", "rm", "-f"]:
            if cmd[3] == NAME:
                return Result(self.rm_name_code)
            self.listed = []
        if cmd[:2] == ["podman", "ps"]:
            return Result(0, " ".join(self.listed).encode())
        return Result(0)


def run_linux(env: Env, node: Linux) -> capacity.Exit:
    spec = argv.TesterSpec(
        "pass-1", "p1", IMAGE, 1000, 1000, "10.89.7.2", tuple(env.ids), Path("/b"), Path("/d"),
        (), env.paths.inbox, Path("/t"), "p1-solo-developer", Path("/br/p1-solo-developer.md"),
    )  # fmt: skip
    return podman.run_tester(env.pub, spec, TOPO, run=node, timeout=60)


@pytest.fixture()
def env(tmp_path: Path) -> Env:
    return Env(tmp_path)


def test_linux_a_normal_run_publishes_the_inbox_then_deletes_it(env: Env) -> None:
    node = Linux(env, finding_files())
    assert run_linux(env, node) == capacity.Exit(capacity.OK)
    assert env.published() == ["p1-aaaaaa.toml"] and not env.paths.inbox.exists()
    assert all(node.inbox_at_stop), "the inbox must still exist while the container is removed"
    assert node.ran("podman", "run", "--rm")[0] < node.ran("podman", "rm", "-f")[0]


def test_linux_a_launcher_signal_still_removes_the_container_and_publishes(env: Env) -> None:
    node = Linux(env, finding_files())

    def hook(cmd: list[str]) -> Result | None:
        if cmd[:3] == ["podman", "run", "--rm"] and "sha256sum" not in cmd:
            node.default(cmd, {"stdout_fd": os.open(os.devnull, os.O_WRONLY)})
            raise KeyboardInterrupt
        return None

    node.hook = hook
    with pytest.raises(KeyboardInterrupt):
        run_linux(env, node)
    assert node.ran("podman", "rm", "-f") and env.published() == ["p1-aaaaaa.toml"]
    assert not env.paths.inbox.exists()


def test_linux_a_timeout_records_a_stall_and_still_publishes(env: Env) -> None:
    node = Linux(env, finding_files(), code=124)
    assert run_linux(env, node).state == capacity.FAILED
    assert env.published() == ["p1-aaaaaa.toml"]
    assert "p1-stall-1.toml" in env.events()


def test_linux_when_the_name_lookup_fails_the_labels_find_the_container(env: Env) -> None:
    node = Linux(env, finding_files())
    node.rm_name_code = 125
    run_linux(env, node)
    removed = [c[3] for c in node.calls if c[:3] == ["podman", "rm", "-f"]]
    assert NAME in removed and "abc123def456" in removed
    assert node.listed == []
    ps = [c for c in node.calls if c[:2] == ["podman", "ps"]]
    assert "label=qa.pass=pass-1" in ps[0] and "label=qa.tester=p1" in ps[0]


def test_linux_a_container_that_will_not_go_keeps_the_inbox_and_publishes_nothing(env: Env) -> None:
    """M3: a container still there could still write the inbox, so nothing is read or published."""
    node = Linux(env, finding_files())
    node.hook = lambda cmd: Result(0, b"abc123def456") if cmd[:2] == ["podman", "ps"] else None
    with pytest.raises(SandboxError, match="container is left"):
        run_linux(env, node)
    assert env.published() == [] and env.events() == []
    assert (env.paths.inbox / "p1-aaaaaa.toml").exists()


def test_linux_a_publish_failure_keeps_the_inbox(env: Env) -> None:
    node = Linux(env, finding_files())
    original = candidates.read_inbox

    def broken(inbox: Path):
        raise SandboxError("the inbox cannot be listed")

    candidates.read_inbox = broken  # type: ignore[assignment]
    try:
        with pytest.raises(SandboxError):
            run_linux(env, node)
    finally:
        candidates.read_inbox = original
    assert env.paths.inbox.exists() and (env.paths.inbox / "p1-aaaaaa.toml").exists()


def test_linux_a_usage_limit_is_a_paused_event_and_a_nonzero_exit_is_failed(env: Env) -> None:
    node = Linux(env, finding_files(), capture=b"usage limit reached", code=1)
    assert run_linux(env, node).state == capacity.PAUSED
    assert env.events() == ["p1-paused-1.toml"] and env.published() == ["p1-aaaaaa.toml"]


def test_linux_another_nonzero_exit_is_a_failed_event(tmp_path: Path) -> None:
    env = Env(tmp_path)
    assert run_linux(env, Linux(env, {}, capture=b"boom", code=3)).state == capacity.FAILED
    assert env.events() == ["p1-failed-1.toml"]


def test_linux_a_stale_image_copy_refuses_before_any_container_starts(env: Env) -> None:
    node = Linux(env, finding_files())
    node.hash_out = module_sums("/opt/qa").replace(b"a", b"b", 1)
    with pytest.raises(SandboxError, match="differs"):
        run_linux(env, node)
    assert not [c for c in node.calls if c[:3] == ["podman", "run", "--rm"] and "--name" in c]


def test_linux_a_second_launcher_on_the_same_tester_is_refused(env: Env) -> None:
    from scripts.qa import io

    with io.exclusive_claim(env.paths.tester_dir / candidates.LOCK_KEY):
        with pytest.raises(BlockingIOError):
            run_linux(env, Linux(env, {}))


def test_linux_recovery_publishes_a_stale_inbox_and_skips_a_live_tester(tmp_path: Path) -> None:
    env = Env(tmp_path)
    (env.paths.inbox / "p1-aaaaaa.toml").write_bytes(finding_files()["p1-aaaaaa.toml"])
    node = Node()
    from scripts.qa import io

    with io.exclusive_claim(env.paths.tester_dir / candidates.LOCK_KEY):
        assert podman.recover(node, env.paths.run_root, env.paths.findings_root, "tok-1") == []
    assert env.paths.inbox.exists()
    done = podman.recover(node, env.paths.run_root, env.paths.findings_root, "tok-1")
    assert done == ["pass-1/p1"] and env.published() == ["p1-aaaaaa.toml"]
    assert not env.paths.inbox.exists()


# Tart --------------------------------------------------------------------------------------
def make_tar(files: dict[str, bytes], *, keep: int = 0, extra: Callable | None = None) -> bytes:
    buf = _io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w") as tar:
        info = tarfile.TarInfo("inbox")
        info.type = tarfile.DIRTYPE
        tar.addfile(info)
        for name, blob in files.items():
            info = tarfile.TarInfo(f"inbox/{name}")
            info.size = len(blob)
            tar.addfile(info, _io.BytesIO(blob))
        if extra:
            extra(tar)
    data = buf.getvalue()
    return data[:keep] if keep else data


class FakeChild:
    def __init__(self) -> None:
        self.killed = False

    def poll(self) -> int | None:
        return None

    def kill(self) -> None:
        self.killed = True


PF = hashlib.sha256(b"pf").hexdigest()


class Mac(Node):
    def __init__(self, env: Env, files: dict[str, bytes] | None = None) -> None:
        super().__init__()
        self.env = env
        self.tar = make_tar(files if files is not None else finding_files())
        self.clones: list[str] = []
        self.keychain = 0
        self.vmnet = {"Shared_Net_Address": "192.168.64.1", "Shared_Net_Mask": "255.255.255.0"}
        self.gateway = "gateway: 192.168.64.1"
        self.pf_sha = PF
        self.direct = 7  # curl exit: a failed direct call is the good outcome
        self.ready_after = 0
        self.export_code = 0
        self.run_code = 0
        self.capture = b""
        self.children: list[FakeChild] = []
        self.polls = 0

    def spawn(self, cmd: list[str]) -> FakeChild:
        self.calls.append(cmd)
        child = FakeChild()
        self.children.append(child)
        return child

    def default(self, cmd: list[str], kw: dict[str, object]) -> Result:
        head = cmd[0]
        if head == "security":
            return Result(self.keychain)
        if head == "defaults":
            return Result(0, self.vmnet[cmd[-1]].encode())
        if cmd[:2] == ["tart", "clone"]:
            self.clones.append(cmd[3])
        elif cmd[:2] == ["tart", "delete"]:
            self.clones = [c for c in self.clones if c != cmd[2]]
        elif cmd[:2] == ["tart", "list"]:
            return Result(
                0, ("Source Name\n" + "\n".join(f"local {c}" for c in self.clones)).encode()
            )
        elif cmd[:2] == ["tart", "exec"]:
            return self.guest(cmd[3:] if cmd[2] != "-i" else cmd[4:], cmd, kw)
        return Result(0)

    def guest(self, rest: list[str], cmd: list[str], kw: dict[str, object]) -> Result:
        if rest == ["true"]:
            self.polls += 1
            return Result(0 if self.polls > self.ready_after else 1)
        if rest[0] == "shasum":
            return Result(0, module_sums("/usr/local/lib/qa"))
        if rest[0] == "route":
            return Result(0, self.gateway.encode())
        if rest[:3] == ["sudo", "-n", "shasum"]:
            return Result(0, f"{self.pf_sha}  /etc/pf.qa.conf".encode())
        if rest[:3] == ["sudo", "-n", "pfctl"]:
            return Result(0, b"Status: Enabled" if rest[3] == "-s" else b"")
        if "curl" in rest:
            return Result(self.direct)
        if "tar" in rest:
            os.write(kw["stdout_fd"], self.tar)  # type: ignore[arg-type]
            return Result(self.export_code)
        if argv.ENTRY in rest:
            assert kw["stdin"] and b"tok-1" in kw["stdin"]  # type: ignore[operator]
            os.write(kw["stdout_fd"], self.capture)  # type: ignore[arg-type]
            return Result(self.run_code)
        return Result(0)


def run_mac(env: Env, mac: Mac, ids: tuple[str, ...] = ("p1-aaaaaa",)) -> capacity.Exit:
    plan = tart.Plan("p1-solo-developer", ids, PF, "tok-1", 60)
    return tart.run_guest(
        env.pub, plan, TOPO, env.paths.share, run=mac, spawn=mac.spawn, sleep=lambda s: None
    )


@pytest.fixture()
def menv(tmp_path: Path) -> Env:
    return Env(tmp_path, inbox=False)


def test_tart_a_normal_run_exports_publishes_then_deletes_the_clone(menv: Env) -> None:
    mac = Mac(menv)
    assert run_mac(menv, mac) == capacity.Exit(capacity.OK)
    assert menv.published() == ["p1-aaaaaa.toml"]
    assert mac.clones == [] and not menv.paths.tar.exists() and mac.children[0].killed
    names = [" ".join(c[:2]) for c in mac.calls]
    assert names.index("tart delete") > names.index("tart stop")


@pytest.mark.parametrize("code", [1, 124])
def test_tart_a_locked_keychain_or_a_timed_out_probe_refuses_before_clone(
    menv: Env, code: int
) -> None:
    mac = Mac(menv)
    mac.keychain = code
    with pytest.raises(SandboxError, match="keychain"):
        run_mac(menv, mac)
    assert not mac.ran("tart", "clone")


@pytest.mark.parametrize(
    "change",
    [
        {"Shared_Net_Address": "192.168.99.1"},
        {"Shared_Net_Mask": "255.255.0.0"},
        {"Shared_Net_Address": "junk"},
    ],
)
def test_tart_a_nat_address_or_subnet_that_differs_refuses_before_clone(
    menv: Env, change: dict
) -> None:
    mac = Mac(menv)
    mac.vmnet |= change
    with pytest.raises(SandboxError, match="NAT"):
        run_mac(menv, mac)
    assert not mac.ran("tart", "clone")


def test_tart_an_absent_vmnet_key_means_the_default_network(menv: Env) -> None:
    mac = Mac(menv)
    mac.hook = lambda c: Result(1) if c[0] == "defaults" else None
    run_mac(menv, mac)
    assert mac.ran("tart", "clone")


def test_tart_a_gateway_mismatch_refuses_before_pf_and_deletes_the_clone(menv: Env) -> None:
    mac = Mac(menv)
    mac.gateway = "gateway: 192.168.64.254"
    with pytest.raises(SandboxError, match="gateway"):
        run_mac(menv, mac)
    assert not [c for c in mac.calls if "pfctl" in c] and mac.clones == []
    assert "p1-failed-1.toml" in menv.events() and not [c for c in mac.calls if argv.ENTRY in c]


@pytest.mark.parametrize("what", ["sha", "direct"])
def test_tart_a_wrong_pf_file_or_a_working_direct_call_refuses_before_the_charter(
    menv: Env, what: str
) -> None:
    mac = Mac(menv)
    if what == "sha":
        mac.pf_sha = "0" * 64
    else:
        mac.direct = 0
    with pytest.raises(SandboxError):
        run_mac(menv, mac)
    assert mac.clones == [] and not [c for c in mac.calls if argv.ENTRY in c]


def test_tart_a_stale_guest_module_copy_refuses_before_pf(menv: Env) -> None:
    mac = Mac(menv)
    mac.hook = lambda c: (
        Result(0, b"0" * 64 + b"  /usr/local/lib/qa/io.py")
        if "shasum" in c and "/usr/local/lib/qa/io.py" in c
        else None
    )
    with pytest.raises(SandboxError, match="differs"):
        run_mac(menv, mac)
    assert not [c for c in mac.calls if "pfctl" in c] and mac.clones == []


def test_tart_a_guest_that_never_boots_is_deleted_and_its_child_killed(menv: Env) -> None:
    mac = Mac(menv)
    mac.ready_after = 10_000
    with pytest.raises(SandboxError, match="ready"):
        run_mac(menv, mac)
    assert mac.clones == [] and mac.children[0].killed
    assert mac.polls == tart.BOOT_POLLS


def test_tart_a_failed_clone_deletes_it_and_stops(menv: Env) -> None:
    mac = Mac(menv)
    mac.hook = lambda c: Result(1) if c[:2] == ["tart", "clone"] else None
    with pytest.raises(SandboxError, match="clone"):
        run_mac(menv, mac)
    assert mac.ran("tart", "delete") and not mac.children


@pytest.mark.parametrize("mode", ["exit", "incomplete"])
def test_tart_an_export_that_fails_or_is_cut_short_keeps_the_clone(menv: Env, mode: str) -> None:
    mac = Mac(menv)
    if mode == "exit":
        mac.export_code = 1
    else:
        mac.tar = make_tar(finding_files(), keep=1536)
    run_mac(menv, mac)
    assert mac.clones == [NAME] and menv.published() == []
    assert "p1-export-failed-1.toml" in menv.events()
    assert mac.ran("tart", "stop") and mac.children[0].killed


def test_tart_a_signal_during_the_charter_still_exports_publishes_and_deletes(menv: Env) -> None:
    mac = Mac(menv)

    def hook(cmd: list[str]) -> Result | None:
        if argv.ENTRY in cmd:
            raise KeyboardInterrupt
        return None

    mac.hook = hook
    with pytest.raises(KeyboardInterrupt):
        run_mac(menv, mac)
    assert menv.published() == ["p1-aaaaaa.toml"] and mac.clones == []


def test_tart_a_clone_is_not_deleted_when_publish_fails(menv: Env) -> None:
    mac = Mac(menv)
    original = candidates.publish

    def boom(*a: object, **k: object):
        raise SandboxError("publish failed")

    candidates.publish = boom  # type: ignore[assignment]
    try:
        with pytest.raises(SandboxError):
            run_mac(menv, mac)
    finally:
        candidates.publish = original
    assert mac.clones == [NAME]


def test_tart_the_export_parser_refuses_links_folders_nested_names_and_oversize(menv: Env) -> None:
    def extra(tar: tarfile.TarFile) -> None:
        link = tarfile.TarInfo("inbox/link")
        link.type = tarfile.SYMTYPE
        link.linkname = "/etc/passwd"
        tar.addfile(link)
        deep = tarfile.TarInfo("inbox/sub/x")
        deep.size = 1
        tar.addfile(deep, _io.BytesIO(b"x"))
        up = tarfile.TarInfo("../escape")
        up.size = 1
        tar.addfile(up, _io.BytesIO(b"x"))
        big = tarfile.TarInfo("inbox/big")
        big.size = candidates.MAX_FILE + 1
        tar.addfile(big, _io.BytesIO(b"x" * big.size))

    files, skipped = tart.parse_export(make_tar({"p1-aaaaaa.toml": b"ok"}, extra=extra))
    assert files == {"p1-aaaaaa.toml": b"ok"} and skipped == 4
    with pytest.raises(SandboxError):
        tart.parse_export(b"not a tar" + b"\0" * 1024)


def test_tart_recovery_publishes_a_stale_clone_and_deletes_it_only_after(menv: Env) -> None:
    mac = Mac(menv)
    mac.clones = [NAME]
    done = tart.recover(
        mac, mac.spawn, lambda s: None, menv.paths.run_root, menv.paths.findings_root, "tok-1", TOPO
    )
    assert done == ["pass-1/p1"] and menv.published() == ["p1-aaaaaa.toml"] and mac.clones == []


def test_tart_recovery_boot_failure_keeps_the_clone_and_blocks_after_three_tries(menv: Env) -> None:
    mac = Mac(menv)
    mac.clones = [NAME]
    mac.ready_after = 10_000

    def again() -> list[str]:
        return tart.recover(
            mac,
            mac.spawn,
            lambda s: None,
            menv.paths.run_root,
            menv.paths.findings_root,
            "tok-1",
            TOPO,
        )

    for tries in (1, 2):
        assert again() == [] and mac.clones == [NAME]
        assert "p1-recovery-blocked-1.toml" not in menv.events(), tries
    assert again() == [] and mac.clones == [NAME]
    assert "p1-recovery-blocked-1.toml" in menv.events()
    boots = len(mac.ran("tart", "run"))
    assert again() == [] and len(mac.ran("tart", "run")) == boots  # blocked: no further boot
    assert mac.clones == [NAME]


def test_tart_recovery_with_an_incomplete_export_keeps_the_clone(menv: Env) -> None:
    mac = Mac(menv)
    mac.clones = [NAME]
    mac.tar = make_tar(finding_files(), keep=1536)
    done = tart.recover(
        mac, mac.spawn, lambda s: None, menv.paths.run_root, menv.paths.findings_root, "tok-1", TOPO
    )
    assert done == [] and mac.clones == [NAME] and menv.published() == []


def test_tart_the_share_is_one_read_only_folder_copy(tmp_path: Path) -> None:
    bundle, docs, item = tmp_path / "b", tmp_path / "d", tmp_path / "c"
    for folder in (bundle, docs, item):
        folder.mkdir()
        (folder / "f").write_text("x")
    run = tmp_path / "run"
    run.mkdir(mode=0o700)
    run.chmod(0o700)
    brief = tmp_path / "p1-solo-developer.md"
    brief.write_text("mission")
    tart.make_share(run / "ro", bundle, docs, (item,), brief)
    assert (run / "ro" / "bundle" / "f").is_file() and (run / "ro" / "corpus" / "c" / "f").is_file()
    assert (run / "ro" / "briefs" / "p1-solo-developer.md").read_text() == "mission"


def test_tart_a_cut_short_archive_is_not_complete() -> None:
    with pytest.raises(SandboxError):
        tart.parse_export(make_tar(finding_files(), keep=1536))


# B2: recovery isolates each tester folder -----------------------------------------------------
def _poisoned_tester(env: Env, name: str = "p0") -> candidates.Paths:
    """A stale tester folder whose recovery fails: it has an inbox and no context file."""
    paths = candidates.Paths(env.paths.run_root, env.paths.findings_root, PASS_ID, name)
    paths.prepare()
    (paths.inbox / f"{name}-aaaaaa.toml").write_text("x")
    return paths


PASS_ID = "pass-1"


def test_linux_recovery_marks_a_failing_folder_and_still_recovers_the_others(
    tmp_path: Path,
) -> None:
    env = Env(tmp_path)
    (env.paths.inbox / "p1-aaaaaa.toml").write_bytes(finding_files()["p1-aaaaaa.toml"])
    bad = _poisoned_tester(env)  # sorts before p1, so a raise would stop p1
    root, found = env.paths.run_root, env.paths.findings_root
    assert podman.recover(Node(), root, found, "tok-1") == ["pass-1/p1"]
    assert env.published() == ["p1-aaaaaa.toml"] and bad.inbox.exists()
    for _ in range(2):  # the third failed try marks the folder
        assert podman.recover(Node(), root, found, "tok-1") == []
    assert (bad.tester_dir / candidates.BLOCKED).exists()
    assert "p0-recovery-blocked-1.toml" in env.events()
    again = Node()
    assert podman.recover(again, root, found, "tok-1") == [] and again.calls == []
    assert bad.inbox.exists(), "nothing is deleted on a doubt"


def test_linux_recovery_survives_a_folder_that_cannot_even_be_locked(tmp_path: Path) -> None:
    env = Env(tmp_path)
    (env.paths.inbox / "p1-aaaaaa.toml").write_bytes(finding_files()["p1-aaaaaa.toml"])
    bad = _poisoned_tester(env)
    (bad.tester_dir / f".{candidates.LOCK_KEY}.lock").mkdir()  # the claim raises an OSError
    root, found = env.paths.run_root, env.paths.findings_root
    assert podman.recover(Node(), root, found, "tok-1") == ["pass-1/p1"]
    assert (bad.tester_dir / candidates.BLOCKED).exists() and bad.inbox.exists()


def test_tart_recovery_marks_a_failing_folder_and_still_recovers_the_others(menv: Env) -> None:
    mac = Mac(menv)
    bad = _poisoned_tester(menv, "p0")
    mac.clones = ["qa-pass-1-p0", NAME]
    done = tart.recover(
        mac, mac.spawn, lambda s: None, menv.paths.run_root, menv.paths.findings_root, "tok-1", TOPO
    )
    assert done == ["pass-1/p1"] and menv.published() == ["p1-aaaaaa.toml"]
    assert (bad.tester_dir / "recovery-try-1").exists()


def test_tart_run_and_recovery_use_the_one_share_of_the_tester(menv: Env) -> None:
    """H2: both paths name `<tester folder>/ro`, never a pass-wide share."""
    mac = Mac(menv)
    run_mac(menv, mac)
    mac.clones = [NAME]
    tart.recover(
        mac, mac.spawn, lambda s: None, menv.paths.run_root, menv.paths.findings_root, "tok-1", TOPO
    )
    runs = [c for c in mac.calls if c[:2] == ["tart", "run"]]
    assert runs and {c[3] for c in runs} == {f"--dir=qa-ro:{menv.paths.tester_dir / 'ro'}:ro"}
