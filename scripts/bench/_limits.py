"""Class check for the PERF-GUIDE benchmark: is this host the box the class names? (S2b)

Three jobs, all read-only and each testable with fake files:

1. Host facts. On Linux, `MemTotal` plus a walk of the harness's own cgroup chain up to the
   root, on a pure v2 or pure v1 layout only (read from mountinfo, never guessed): every
   `memory.max` must be `max` and every `cpu.max` quota `max` (v2), or every
   `memory.limit_in_bytes` at least `MemTotal` and every `cpu.cfs_quota_us` -1 (v1). The child runs in the same cgroup, so a finite limit anywhere would shrink the
   box the page claims. On macOS, `hw.memsize` must equal the pinned bytes.
2. Bundle values. The engine's public `resolve_conservative_ooc_budget_bytes()` and
   `detect_usable_cpus()` run in the installed bundle's Python under the child's environment, so
   the harness never copies the engine's memory share (RUN-STREAM may change it). The child's
   `resources` block must equal them.
3. The child environment: an allowlist and a fresh home, so no setting of the caller's reaches
   the run.

Standard library only, plus `scenarios` for the class table.
"""

from __future__ import annotations

import json
import os
import subprocess
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path

from scripts.bench import scenarios

# `hw.memsize` of the Mac mini M4 (16 GB), read by a real run on that Mac (S2b).
LAPTOP_HW_MEMSIZE = 17_179_869_184

# MemTotal is the installed memory minus what the kernel reserves, so a Linux host sits just
# below its nominal size. A host below this share of the class is a smaller machine type.
MEMTOTAL_MIN_SHARE = 0.9

# A container (LXC, Docker) sees its own cgroup as the root and often a faked `/proc/meminfo`
# and CPU count, so neither the chain walk nor `MemTotal` can prove the box. It is never a class.
CONTAINER_MARKERS = (Path("/run/systemd/container"), Path("/.dockerenv"))
_FAKED_HOST_FILES = ("/proc/meminfo", "/proc/cpuinfo", "/sys/devices/system/cpu")

_NON_ROOT = "<non-root mount>"
_ENV_ALLOWLIST = ("PATH", "LANG")

# Run in the bundle's Python: print one JSON line with the two engine values.
BUNDLE_CODE = (
    "import json, decoy_engine; "
    "print(json.dumps({'budget_bytes': decoy_engine.resolve_conservative_ooc_budget_bytes(), "
    "'cpus': decoy_engine.detect_usable_cpus()}))"
)


@dataclass(frozen=True)
class HostFacts:
    platform: str  # "linux" or "darwin"
    mem_bytes: int  # `MemTotal` or `hw.memsize`
    cpus: int
    # (code, reason) per cgroup problem; None on macOS, where there is no cgroup.
    cgroup_problems: tuple[tuple[str, str], ...] | None = None

    @property
    def cgroup_unlimited(self) -> bool | None:
        return None if self.cgroup_problems is None else not self.cgroup_problems

    @property
    def cgroup_reason(self) -> str:
        return "; ".join(reason for _, reason in self.cgroup_problems or ())


@dataclass(frozen=True)
class BundleValues:
    budget_bytes: int
    cpus: int


# --- host facts -------------------------------------------------------------------------------


def read_host(
    platform: str,
    *,
    meminfo: Path = Path("/proc/meminfo"),
    proc_cgroup: Path = Path("/proc/self/cgroup"),
    mountinfo: Path = Path("/proc/self/mountinfo"),
    cgroup_root: Path = Path("/sys/fs/cgroup"),
    container_markers: tuple[Path, ...] = CONTAINER_MARKERS,
    sysctl: Callable[[str], str] | None = None,
    cpu_count: Callable[[], int | None] = os.cpu_count,
) -> HostFacts:
    cpus = cpu_count() or 0
    if platform == "darwin":
        run = sysctl or _sysctl
        return HostFacts("darwin", int(run("hw.memsize").strip()), cpus, None)
    mem = _mem_total(meminfo)
    problems = _container_problems(mountinfo, container_markers) + _cgroup_problems(
        proc_cgroup, mountinfo, cgroup_root, mem
    )
    return HostFacts("linux", mem, cpus, tuple(problems))


def _sysctl(name: str) -> str:
    return subprocess.run(
        ["/usr/sbin/sysctl", "-n", name], capture_output=True, text=True, check=True
    ).stdout


def _mem_total(meminfo: Path) -> int:
    for line in meminfo.read_text().splitlines():
        if line.startswith("MemTotal:"):
            return int(line.split()[1]) * 1024
    raise ValueError("no MemTotal line")


def _container_problems(mountinfo: Path, markers: tuple[Path, ...]) -> list[tuple[str, str]]:
    try:
        for line in mountinfo.read_text().splitlines():
            left, _, right = line.partition(" - ")
            fields, rest = left.split(), right.split()
            if rest and rest[0] == "fuse.lxcfs":
                return [("container", "an lxcfs mount fakes the host facts")]
            if len(fields) >= 5 and fields[4] in _FAKED_HOST_FILES:
                return [("container", f"{fields[4]} is a mount, not the host file")]
    except OSError:
        return [("container", "cannot read mountinfo")]
    found = [m for m in markers if m.exists()]
    return [("container", f"container marker {found[0]} exists")] if found else []


def _mounts(mountinfo: Path) -> list[tuple[Path, str, set[str]]]:
    """(mount point, fstype, options) for each cgroup or cgroup2 mount in `mountinfo`.

    A mount whose root (field 4) is not `/` is a slice of a bigger hierarchy, which this check
    cannot walk to the top; it is reported as an unexpected layout by `_cgroup_problems`.
    """
    found = []
    for line in mountinfo.read_text().splitlines():
        left, sep, right = line.partition(" - ")
        fields, rest = left.split(), right.split()
        if sep and len(fields) >= 5 and rest and rest[0] in ("cgroup", "cgroup2"):
            options = set(rest[2].split(",")) if len(rest) > 2 else set()
            if fields[3] != "/":
                options.add(_NON_ROOT)
            found.append((Path(fields[4]), rest[0], options))
    return found


def _cgroup_problems(
    proc_cgroup: Path, mountinfo: Path, v2_root: Path, mem_total: int
) -> list[tuple[str, str]]:
    """Problems of the harness's cgroup chain. Only pure v2 and pure v1 layouts are accepted.

    Any other layout (hybrid, no mount, an unreadable ancestor) fails closed with a reason: a
    guessed mount point could miss the limit that shrinks the box.
    """
    try:
        lines = [line.split(":", 2) for line in proc_cgroup.read_text().splitlines() if line]
        mounts = _mounts(mountinfo)
        if any(_NON_ROOT in m[2] for m in mounts):
            return [("cgroup_layout", "a cgroup mount whose root is not /")]
        v2 = [m for m in mounts if m[1] == "cgroup2"]
        if v2:
            if len(v2) != 1 or v2[0][0] != v2_root or any(h != "0" for h, _, _ in lines):
                return [("cgroup_layout", "hybrid or unexpected cgroup layout")]
            return _v2_problems(v2_root, lines[0][2])
        memory = [m for m in mounts if "memory" in m[2]]
        cpu = [m for m in mounts if "cpu" in m[2]]
        paths = {c: path for _, controllers, path in lines for c in controllers.split(",")}
        if len(memory) != 1 or len(cpu) != 1 or "memory" not in paths or "cpu" not in paths:
            return [("cgroup_layout", "no pure v1 memory and cpu mounts")]
        return _v1_problems(memory[0][0], paths["memory"], cpu[0][0], paths["cpu"], mem_total)
    except (OSError, ValueError, IndexError) as exc:
        return [("cgroup_layout", f"cannot read the cgroup chain ({type(exc).__name__})")]


def _chain(base: Path, cgroup_path: str) -> list[Path]:
    """The cgroup directory and every ancestor up to `base` itself. Each one must be readable."""
    parts = [p for p in cgroup_path.split("/") if p]
    chain = [base.joinpath(*parts[:n]) for n in range(len(parts), -1, -1)]
    for directory in chain:
        if not directory.is_dir() or not os.access(directory, os.R_OK | os.X_OK):
            raise OSError(f"cannot read {directory}")
    return chain


def _text(directory: Path, name: str) -> str | None:
    """File text, or None when the file is absent (the controller is off at that level)."""
    file = directory / name
    return file.read_text().strip() if file.exists() else None


def _v2_problems(root: Path, cgroup_path: str) -> list[tuple[str, str]]:
    problems = []
    for directory in _chain(root, cgroup_path):
        memory = _text(directory, "memory.max")
        if memory is not None and memory != "max":
            int(memory)  # junk raises ValueError: the chain is unreadable, so fail closed
            problems.append(("cgroup_limit", f"memory.max is {memory} at {directory}"))
        cpu = _text(directory, "cpu.max")
        if cpu is not None and cpu.split()[0] != "max":
            problems.append(("cpu_quota", f"cpu.max is {cpu} at {directory}"))
    return problems


def _v1_problems(
    memory_root: Path, memory_path: str, cpu_root: Path, cpu_path: str, mem_total: int
) -> list[tuple[str, str]]:
    problems = []
    for directory in _chain(memory_root, memory_path):
        limit = _text(directory, "memory.limit_in_bytes")
        if limit is not None and int(limit) < mem_total:
            problems.append(("cgroup_limit", f"memory.limit_in_bytes is {limit} at {directory}"))
    for directory in _chain(cpu_root, cpu_path):
        quota = _text(directory, "cpu.cfs_quota_us")
        if quota is not None and int(quota) != -1:
            problems.append(("cpu_quota", f"cpu.cfs_quota_us is {quota} at {directory}"))
    return problems


def check_host(cls: scenarios.MachineClass, facts: HostFacts) -> list[str]:
    """Failure codes for running class `cls` on this host; empty means the host is the class."""
    wanted = "darwin" if cls.name == "Laptop" else "linux"
    if facts.platform != wanted:
        return ["platform"]
    failures = []
    if facts.platform == "darwin":
        if facts.mem_bytes != LAPTOP_HW_MEMSIZE:
            failures.append("memory_total")
    elif not cls.nominal_bytes or not (
        MEMTOTAL_MIN_SHARE * cls.nominal_bytes <= facts.mem_bytes <= cls.nominal_bytes
    ):
        failures.append("memory_total")
    if facts.cpus != cls.cpus:
        failures.append("cpus")
    for code in ("container", "cgroup_layout", "cgroup_limit", "cpu_quota"):
        if any(c == code for c, _ in facts.cgroup_problems or ()):
            failures.append(code)
    return failures


# --- bundle values ----------------------------------------------------------------------------


def parse_bundle_output(text: str) -> BundleValues | None:
    try:
        data = json.loads(text.strip().splitlines()[-1])
        budget, cpus = data["budget_bytes"], data["cpus"]
    except (IndexError, KeyError, TypeError, ValueError):
        return None
    return BundleValues(budget, cpus) if _is_int(budget) and _is_int(cpus) else None


def _is_int(value: object) -> bool:
    """A JSON integer: not a bool, not a float that happens to equal one."""
    return type(value) is int


def bundle_values(python: Path, env: Mapping[str, str]) -> BundleValues | None:
    """Run the engine's public resolver and CPU count in the bundle Python, under `env`."""
    try:
        run = subprocess.run(
            [str(python), "-I", "-c", BUNDLE_CODE], env=dict(env), capture_output=True, text=True
        )
    except OSError:
        return None
    return parse_bundle_output(run.stdout) if run.returncode == 0 else None


def check_resources(
    cls: scenarios.MachineClass, resources: Mapping[str, object], bundle: BundleValues
) -> list[str]:
    """Failure codes when the child's `resources` block differs from the bundle's own values."""
    memory, threads = resources.get("max_memory_bytes"), resources.get("threads")
    failures = []
    if not _is_int(memory) or memory != bundle.budget_bytes:
        failures.append("max_memory_bytes")
    if not _is_int(threads) or threads != bundle.cpus:
        failures.append("threads_bundle")
    if not _is_int(threads) or threads != cls.cpus:
        failures.append("threads_class")
    for field in ("max_memory_source", "threads_source"):
        if resources.get(field) != "auto":
            failures.append(field)
    return failures


# --- child environment ------------------------------------------------------------------------


def fresh_home(root: Path) -> Path:
    """Create `root` (it must not exist) with an empty home, decoy home and temp folder inside."""
    root.mkdir(parents=True)
    for name in ("user", "decoy", "tmp"):
        (root / name).mkdir()
    return root


def child_env(
    home: Path, *, base: Mapping[str, str] | None = None, mask_key: str | None = None
) -> dict[str, str]:
    """The allowlisted environment of the child and the bundle-Python call."""
    source = os.environ if base is None else base
    env = {k: source[k] for k in _ENV_ALLOWLIST if k in source}
    env.update(
        HOME=str(home / "user"),
        DECOY_HOME=str(home / "decoy"),
        TMPDIR=str(home / "tmp"),
        DECOY_NO_UPDATE_CHECK="1",
    )
    if mask_key is not None:
        env[scenarios.KEY_ENV] = mask_key
    return env
