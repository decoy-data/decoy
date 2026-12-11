"""AT-10 (lifecycle): the Linux steps with a fake command runner. No container starts. A failure
injected at each step must still run that step's cleanup, and the inbox
is published before anything is deleted."""

from __future__ import annotations

import hashlib
import os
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
        self.listed: list[str] = []  # container ids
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
