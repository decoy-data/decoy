"""AT-10 (lifecycle): the one-shot Linux session with a fake command runner. No container starts.

A session is sweep, run, remove, intake, result. Intake opens the inbox only after the final
`podman ps -a` for the session exits 0 and lists nothing; any other state publishes nothing and
leaves no `result.toml`.
"""

from __future__ import annotations

import errno
import hashlib
import os
from collections.abc import Callable
from pathlib import Path

import pytest
from scripts.qa import io
from scripts.qa.sandbox import (
    QA_DIR,
    Result,
    SandboxError,
    argv,
    candidates,
    podman,
    result,
)
from tests.unit.qa.test_candidates import Env, candidate_text

TOPO = argv.load_topology()
IMAGE = "docker.io/library/ubuntu@sha256:" + "ab" * 32
NAME = "qa-pass-1-p1-s1"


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

    def __call__(self, cmd: list[str], **kw: object) -> Result:
        self.calls.append(cmd)
        got = self.hook(cmd)
        return got if got is not None else self.default(cmd, kw)

    def default(self, cmd: list[str], kw: dict[str, object]) -> Result:
        if cmd[:2] == ["podman", "ps"]:
            return Result(0, " ".join(self.listed).encode())
        if cmd[:3] == ["podman", "rm", "-f"]:
            self.listed = [i for i in self.listed if i != cmd[3]]
            if cmd[3].startswith("qa-"):
                self.listed = []
        return Result(0)

    def ran(self, *prefix: str) -> list[int]:
        return [i for i, c in enumerate(self.calls) if c[: len(prefix)] == list(prefix)]


class Linux(Node):
    def __init__(
        self, env: Env, inbox_files: dict[str, bytes], capture: bytes = b"", code: int = 0
    ):
        super().__init__()
        self.env, self.files, self.capture, self.code = env, inbox_files, capture, code
        self.hash_out = module_sums("/opt/qa")
        self.inbox_at_stop: list[bool] = []

    def default(self, cmd: list[str], kw: dict[str, object]) -> Result:
        if cmd[:2] == ["podman", "run"] and "sha256sum" in cmd:
            return Result(0, self.hash_out)
        if cmd[:2] == ["podman", "run"]:
            for name, blob in self.files.items():
                (self.env.session.inbox / name).write_bytes(blob)
            os.write(kw["stdout_fd"], self.capture)  # type: ignore[arg-type]
            self.listed = ["abc123def456"]
            return Result(self.code)
        if cmd[:2] == ["podman", "stop"]:
            self.inbox_at_stop.append(self.env.session.inbox.exists())
        return super().default(cmd, kw)


def spec(env: Env) -> argv.TesterSpec:
    return argv.TesterSpec(
        "pass-1", "p1", IMAGE, 1000, 1000, "10.89.7.2", tuple(env.ids), Path("/b"), Path("/d"),
        (), env.session.inbox, Path("/t"), "p1-solo-developer", Path("/br/p1-solo-developer.md"),
        env.session.name, "1.0.0", Path("/dist"),
    )  # fmt: skip


def run_linux(env: Env, node: Node) -> result.SessionResult:
    return podman.run_session(env.pub, spec(env), TOPO, run=node, timeout=60)


@pytest.fixture()
def env(tmp_path: Path) -> Env:
    return Env(tmp_path)


def test_a_normal_run_publishes_the_inbox_and_writes_the_result_last(env: Env) -> None:
    node = Linux(env, finding_files())
    done = run_linux(env, node)
    assert done == result.SessionResult(result.OK, 1, 0, ("p1-aaaaaa",)) and done.exit_code() == 0
    assert env.published() == ["p1-aaaaaa.toml"] and not env.session.inbox.exists()
    assert env.session.result.read_bytes() == done.dumps()
    assert all(node.inbox_at_stop), "the inbox exists while the container is removed"
    assert node.ran("podman", "run", "--rm")[0] < node.ran("podman", "rm", "-f")[0]


def test_the_container_name_and_labels_carry_the_session(env: Env) -> None:
    node = Linux(env, finding_files())
    run_linux(env, node)
    run = next(c for c in node.calls if c[:3] == ["podman", "run", "--rm"] and "--name" in c)
    assert run[run.index("--name") + 1] == NAME and "qa.session=s1" in run


@pytest.mark.parametrize("final", [Result(125, b""), Result(1, b"")])
def test_a_final_listing_that_fails_with_empty_output_opens_no_inbox(
    env: Env, final: Result
) -> None:
    """The producer's state is unknown, so nothing is read, published or written."""
    node = Linux(env, finding_files())
    seen = {"ps": 0}

    def hook(cmd: list[str]) -> Result | None:
        if cmd[:2] == ["podman", "ps"]:
            seen["ps"] += 1
            return final  # every listing fails, including the last one
        return None

    node.hook = hook
    with pytest.raises(SandboxError, match="nothing was published"):
        run_linux(env, node)
    assert env.published() == [] and env.events() == []
    assert (env.session.inbox / "p1-aaaaaa.toml").exists() and not env.session.result.exists()


def test_a_container_that_will_not_go_publishes_nothing(env: Env) -> None:
    node = Linux(env, finding_files())
    node.hook = lambda cmd: Result(0, b"abc123def456") if cmd[:2] == ["podman", "ps"] else None
    with pytest.raises(SandboxError, match="container is left"):
        run_linux(env, node)
    assert env.published() == [] and not env.session.result.exists()


def test_a_label_lookup_finds_a_container_the_name_lookup_missed(env: Env) -> None:
    node = Linux(env, finding_files())
    run_linux(env, node)
    ps = next(c for c in node.calls if c[:2] == ["podman", "ps"])
    assert {"label=qa.pass=pass-1", "label=qa.tester=p1", "label=qa.session=s1"} <= set(ps)
    assert "-a" in ps


def test_a_launcher_signal_removes_the_container_and_publishes_nothing(env: Env) -> None:
    node = Linux(env, finding_files())

    def hook(cmd: list[str]) -> Result | None:
        if cmd[:3] == ["podman", "run", "--rm"] and "sha256sum" not in cmd:
            node.default(cmd, {"stdout_fd": os.open(os.devnull, os.O_WRONLY)})
            raise KeyboardInterrupt
        return None

    node.hook = hook
    with pytest.raises(KeyboardInterrupt):
        run_linux(env, node)
    assert node.ran("podman", "rm", "-f") and node.listed == []
    assert env.published() == [] and not env.session.result.exists()


def test_a_timeout_records_a_stall_publishes_and_exits_nonzero(env: Env) -> None:
    done = run_linux(env, Linux(env, finding_files(), code=124))
    assert done.state == result.FAILED and done.exit_code() == 1
    assert env.published() == ["p1-aaaaaa.toml"] and "p1-stall-1.toml" in env.events()


def test_a_usage_limit_is_a_paused_result_with_the_delay_and_a_nonzero_exit(env: Env) -> None:
    node = Linux(env, finding_files(), capture=b"usage limit reached", code=1)
    done = run_linux(env, node)
    assert done.state == result.PAUSED and done.retry_after_seconds == result.FALLBACK_RETRY
    assert done.exit_code() == result.EXIT_PAUSED != 0
    assert env.events() == ["p1-paused-1.toml"] and env.published() == ["p1-aaaaaa.toml"]
    assert b"retry_after_seconds = 3600" in env.session.result.read_bytes()


def test_another_nonzero_exit_is_a_failed_event(env: Env) -> None:
    done = run_linux(env, Linux(env, {}, capture=b"boom", code=3))
    assert done.state == result.FAILED and env.events() == ["p1-failed-1.toml"]


def test_a_stale_image_copy_refuses_before_any_container_starts(env: Env) -> None:
    node = Linux(env, finding_files())
    node.hash_out = module_sums("/opt/qa").replace(b"a", b"b", 1)
    with pytest.raises(SandboxError, match="differs"):
        run_linux(env, node)
    assert not [c for c in node.calls if c[:3] == ["podman", "run", "--rm"] and "--name" in c]


def test_a_publish_failure_keeps_the_inbox_and_writes_no_result(
    env: Env, monkeypatch: pytest.MonkeyPatch
) -> None:
    def broken(inbox: Path):
        raise SandboxError("the inbox cannot be listed")

    monkeypatch.setattr(candidates, "read_inbox", broken)
    with pytest.raises(SandboxError):
        run_linux(env, Linux(env, finding_files()))
    assert (env.session.inbox / "p1-aaaaaa.toml").exists() and not env.session.result.exists()


def test_a_read_fault_on_a_submitted_file_keeps_the_inbox_and_writes_no_result(
    env: Env, monkeypatch: pytest.MonkeyPatch
) -> None:
    """An I/O error is not a refusal: the file is not moved to `refused/` and nothing is deleted."""

    def denied(path: Path) -> int:
        raise PermissionError(errno.EACCES, "denied")

    monkeypatch.setattr(io, "open_read_nofollow", denied)
    with pytest.raises(SandboxError, match="could not be read"):
        run_linux(env, Linux(env, finding_files()))
    assert (env.session.inbox / "p1-aaaaaa.toml").exists() and not env.session.result.exists()
    assert not env.session.refused.exists() or not list(env.session.refused.iterdir())


# The startup sweep -----------------------------------------------------------------------------
def test_the_sweep_removes_every_labelled_container_then_requires_an_empty_list() -> None:
    node = Node()
    node.listed = ["aaa111", "bbb222"]
    podman.sweep(node)
    assert node.listed == [] and len(node.ran("podman", "rm", "-f")) == 2
    assert node.calls[0] == ["podman", "ps", "-a", "-q", "--filter", "label=qa.tester"]


def test_a_failing_list_refuses_the_launch_and_removes_nothing() -> None:
    node = Node()
    node.hook = lambda cmd: Result(125, b"aaa111") if cmd[:2] == ["podman", "ps"] else None
    with pytest.raises(SandboxError, match="launch is refused"):
        podman.sweep(node)
    assert not node.ran("podman", "rm", "-f")


def test_a_container_that_survives_the_sweep_refuses_the_launch() -> None:
    node = Node()
    node.hook = lambda cmd: Result(0, b"aaa111") if cmd[:2] == ["podman", "ps"] else None
    with pytest.raises(SandboxError, match="launch is refused"):
        podman.sweep(node)


def test_an_unreadable_second_list_refuses_the_launch() -> None:
    node = Node()
    lists = iter([Result(0, b""), Result(1, b"")])
    node.hook = lambda cmd: next(lists) if cmd[:2] == ["podman", "ps"] else None
    with pytest.raises(SandboxError, match="launch is refused"):
        podman.sweep(node)
