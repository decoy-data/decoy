"""Class check for the PERF-GUIDE benchmark: is this host the box the class names? (S2b)

A positive allowlist. A host passes only when every fact below holds; anything else is refused,
so an unknown container runtime fails without being named.

1. Identity. Linux: the machine id equals the class's (`_CLASS_MACHINE`: a pinned local host,
   or the GCP metadata machine type), `MemTotal` fits the class and the CPUs in this process's
   affinity equal the class CPUs (never `os.cpu_count()`, which `PYTHON_CPU_COUNT` can change).
   macOS: `hw.memsize` equals the pinned bytes, `hw.model` is the pinned Mac mini model and
   `hw.logicalcpu` equals the class CPUs.
2. A real cgroup root (Linux). One cgroup2 mount at `/sys/fs/cgroup` with mount root `/`, and no
   `cgroup.events` there: a private cgroup namespace (Podman, Docker, LXC, whatever comes next)
   shows that file at its fake root, where the walk cannot see the limits above it. cgroup v1 and
   hybrid layouts are refused. The one exception is a pinned local host (a WSL2 distro always runs
   in a cgroup namespace): there the harness must run in its own `systemd-run --user` scope, which
   the cgroup path proves (`_SCOPE_PATH`); a container shows `/` and fails.
3. The limits. GCP classes: every level of the harness's cgroup chain has `memory.max`,
   `memory.high` and `cpu.max` at `max` (a missing file is no limit). Pinned local classes: the
   scope's own `memory.max` equals the class bytes and its `memory.swap.max` is 0, no ancestor
   caps memory below the class, no `memory.high` or `cpu.max` quota anywhere. In both, no
   `RLIMIT_*` has a finite soft limit except the named ones that are finite on a default host.
   The child inherits all of it.

Then the bundle values: the engine's public `resolve_conservative_ooc_budget_bytes()` and
`detect_usable_cpus()` run in the installed bundle's Python under the child's environment, so the
harness never copies the engine's memory share (RUN-STREAM may change it). The child's
`resources` block must equal them. Last, the child environment: an allowlist and a fresh home.

Standard library only, plus `scenarios` for the class table.
"""

from __future__ import annotations

import json
import os
import re
import resource
import subprocess
import sys
import urllib.request
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass
from pathlib import Path

from scripts.bench import scenarios

# `hw.memsize` of the Mac mini M4 (16 GB), read by a real run on that Mac (S2b).
LAPTOP_HW_MEMSIZE = 17_179_869_184

# `hw.model` of the Mac mini M4 (4P+6E), read by a real run on that Mac (S2b). An M2 Pro mini
# (Mac14,12) has the same memory and logical CPUs, so those two facts alone do not name the box.
_LAPTOP_MODELS = frozenset({"Mac16,10"})


@dataclass(frozen=True)
class LocalHost:
    """A box this repo owns, named by its CPU model and kernel (PERF-GUIDE S5a)."""

    cpu_model: str
    kernel_suffix: str


# The Dell 5820 WSL2 distro, read on 2026-12-22. Small and Medium run capped inside it.
LOCAL_HOSTS = {
    "dell-5820-wsl2": LocalHost(
        cpu_model="Intel(R) Core(TM) i9-10940X CPU @ 3.30GHz",
        kernel_suffix="-microsoft-standard-WSL2",
    ),
}

# The machine id of each Linux class that V1 measures: a LOCAL_HOSTS key or a GCP machine type.
_CLASS_MACHINE = {
    "Small": "dell-5820-wsl2",
    "Medium": "dell-5820-wsl2",
    "Large": "n2-standard-16",
}
# The only machine ids the publisher shows on the page.
PUBLISHED_MACHINE_IDS = frozenset(_CLASS_MACHINE.values())

# The cgroup of a harness started by `systemd-run --user --scope`: a run-*.scope below the
# user's own manager. `fullmatch` and an exact uid, so a container (`/`) or a login session fails.
_SCOPE_PATH = re.compile(
    r"/user\.slice/user-(\d+)\.slice/user@\1\.service/([^/\n]+\.slice/)*run-[^/\n]+\.scope"
)
# Every code `check_host`, `check_resources` and `class_check` can return, so the publisher can
# tell a real class-check reason from text it must not copy into the site file.
CLASS_FAILURE_CODES = frozenset(
    {
        "platform", "machine_type", "memory_total", "cpus", "cgroup_layout", "cgroup_root",
        "cgroup_limit", "cpu_quota", "rlimit", "max_memory_bytes", "threads_bundle",
        "threads_class", "max_memory_source", "threads_source", "bundle_values",
    }
)  # fmt: skip
_METADATA_URL = "http://169.254.169.254/computeMetadata/v1/instance/machine-type"

# MemTotal is the installed memory minus what the kernel reserves, so a Linux host sits just
# below its nominal size. A host below this share of the class is a smaller machine type.
MEMTOTAL_MIN_SHARE = 0.9

# Limits that are finite on a default Linux or macOS host. Any other finite soft limit, and any
# `RLIMIT_*` this list does not know, is a problem: AS, DATA and RSS in particular must be infinite.
_RLIMIT_FINITE_OK = frozenset(
    {
        "RLIMIT_NOFILE",
        "RLIMIT_OFILE",  # an alias of NOFILE on some platforms
        "RLIMIT_NPROC",
        "RLIMIT_STACK",
        "RLIMIT_CORE",
        "RLIMIT_MEMLOCK",
        "RLIMIT_MSGQUEUE",
        "RLIMIT_NICE",
        "RLIMIT_RTPRIO",
        "RLIMIT_SIGPENDING",
    }
)

_ENV_ALLOWLIST = ("PATH", "LANG")

# Run in the bundle's Python: print one JSON line with the two engine values.
BUNDLE_CODE = (
    "import json, decoy_engine; "
    "print(json.dumps({'budget_bytes': decoy_engine.resolve_conservative_ooc_budget_bytes(), "
    "'cpus': decoy_engine.detect_usable_cpus()}))"
)


@dataclass(frozen=True)
class CgroupLevel:
    """The limit files of one cgroup directory. None means no file or the text `max`."""

    memory_max: int | None
    memory_high: int | None
    swap_max: str | None
    cpu_max: str | None


@dataclass(frozen=True)
class HostFacts:
    platform: str  # "linux" or "darwin"
    mem_bytes: int  # `MemTotal` or `hw.memsize`
    cpus: int
    # (code, reason) per cgroup problem; None on macOS, where there is no cgroup.
    cgroup_problems: tuple[tuple[str, str], ...] | None = None
    machine_type: str | None = None  # GCP metadata machine type; None off GCP or on macOS
    rlimit_problems: tuple[str, ...] = ()
    model: str | None = None  # `hw.model` on macOS
    # The harness's own cgroup path, its levels (leaf first) and the user id, for a pinned local
    # host. Empty off a valid cgroup2 layout.
    cgroup_path: str | None = None
    cgroup_chain: tuple[CgroupLevel, ...] = ()
    uid: int | None = None

    @property
    def scope_memory_max(self) -> int | None:
        return self.cgroup_chain[0].memory_max if self.cgroup_chain else None

    @property
    def scope_swap_max(self) -> str | None:
        return self.cgroup_chain[0].swap_max if self.cgroup_chain else None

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


def _sysctl(name: str) -> str:
    return subprocess.run(
        ["/usr/sbin/sysctl", "-n", name], capture_output=True, text=True, check=True
    ).stdout


def _os_cpus() -> int:
    """CPUs this process may use. Not `os.cpu_count()`: `PYTHON_CPU_COUNT` overrides that."""
    if sys.platform == "darwin":
        return int(_sysctl("hw.logicalcpu").strip())
    return len(os.sched_getaffinity(0))


def _metadata_opener() -> urllib.request.OpenerDirector:
    """An opener with an empty proxy table: a caller's HTTP_PROXY never carries the call."""
    return urllib.request.build_opener(urllib.request.ProxyHandler({}))


def _gcp_machine_type(
    opener_factory: Callable[[], urllib.request.OpenerDirector] = _metadata_opener,
) -> str | None:
    """The machine type from the GCP metadata server, or None on any error."""
    request = urllib.request.Request(_METADATA_URL, headers={"Metadata-Flavor": "Google"})
    try:
        with opener_factory().open(request, timeout=2) as reply:
            return reply.read().decode().strip().rsplit("/", 1)[-1] or None
    except Exception:
        return None


def _getrlimit(name: str) -> int:
    return resource.getrlimit(getattr(resource, name))[0]


def _rlimit_problems(getrlimit: Callable[[str], int], names: Iterable[str]) -> tuple[str, ...]:
    return tuple(
        f"{name} is {getrlimit(name)}"
        for name in names
        if getrlimit(name) != resource.RLIM_INFINITY and name not in _RLIMIT_FINITE_OK
    )


def _all_rlimit_names() -> list[str]:
    return sorted(n for n in dir(resource) if n.startswith("RLIMIT_"))


def _pinned_host(cpuinfo: Path, osrelease: Path) -> str | None:
    """The `LOCAL_HOSTS` name whose CPU model and kernel suffix both match, else None."""
    try:
        model = next(
            line.partition(":")[2].strip()
            for line in cpuinfo.read_text().splitlines()
            if line.startswith("model name")
        )
        kernel = osrelease.read_text().strip()
    except (OSError, StopIteration):
        return None
    for name, pin in LOCAL_HOSTS.items():
        if model == pin.cpu_model and kernel.endswith(pin.kernel_suffix):
            return name
    return None


def read_host(
    platform: str,
    *,
    meminfo: Path = Path("/proc/meminfo"),
    cpuinfo: Path = Path("/proc/cpuinfo"),
    osrelease: Path = Path("/proc/sys/kernel/osrelease"),
    proc_cgroup: Path = Path("/proc/self/cgroup"),
    mountinfo: Path = Path("/proc/self/mountinfo"),
    cgroup_root: Path = Path("/sys/fs/cgroup"),
    machine_type: Callable[[], str | None] = _gcp_machine_type,
    getrlimit: Callable[[str], int] = _getrlimit,
    rlimit_names: Callable[[], Iterable[str]] = _all_rlimit_names,
    sysctl: Callable[[str], str] | None = None,
    cpu_count: Callable[[], int] = _os_cpus,
    getuid: Callable[[], int] = os.getuid,
) -> HostFacts:
    cpus = cpu_count()
    rlimits = _rlimit_problems(getrlimit, rlimit_names())
    if platform == "darwin":
        run = sysctl or _sysctl
        return HostFacts(
            "darwin",
            int(run("hw.memsize").strip()),
            cpus,
            None,
            None,
            rlimits,
            run("hw.model").strip(),
        )
    mem = _mem_total(meminfo)
    problems, path, chain = _cgroup_facts(proc_cgroup, mountinfo, cgroup_root)
    # A pinned local host never calls the metadata server: the network is not part of its identity.
    kind = _pinned_host(cpuinfo, osrelease) or machine_type()
    return HostFacts("linux", mem, cpus, problems, kind, rlimits, None, path, chain, getuid())


def _mem_total(meminfo: Path) -> int:
    for line in meminfo.read_text().splitlines():
        if line.startswith("MemTotal:"):
            return int(line.split()[1]) * 1024
    raise ValueError("no MemTotal line")


def _mounts(mountinfo: Path) -> list[tuple[Path, str, str]]:
    """(mount point, fstype, mount root) for each cgroup or cgroup2 mount in `mountinfo`."""
    found = []
    for line in mountinfo.read_text().splitlines():
        left, sep, right = line.partition(" - ")
        fields, rest = left.split(), right.split()
        if sep and len(fields) >= 5 and rest and rest[0] in ("cgroup", "cgroup2"):
            found.append((Path(fields[4]), rest[0], fields[3]))
    return found


def _cgroup_facts(
    proc_cgroup: Path, mountinfo: Path, v2_root: Path
) -> tuple[tuple[tuple[str, str], ...], str | None, tuple[CgroupLevel, ...]]:
    """(problems, cgroup path, levels leaf first). Only a pure v2 layout at a real root is read."""
    try:
        lines = [line.split(":", 2) for line in proc_cgroup.read_text().splitlines() if line]
        mounts = _mounts(mountinfo)
        layout = (
            len(mounts) == 1
            and mounts[0][1:] == ("cgroup2", "/")
            and mounts[0][0] == v2_root
            and len(lines) == 1
            and lines[0][0] == "0"
        )
        if not layout:
            return (("cgroup_layout", "not one cgroup2 mount at the root with root /"),), None, ()
        path = lines[0][2]
        dirs = _chain(v2_root, path)
        chain = tuple(_level(directory) for directory in dirs)
        problems = _v2_problems(chain, dirs)
        if (v2_root / "cgroup.events").exists():
            problems.append(
                ("cgroup_root", "cgroup.events at the root: a private cgroup namespace")
            )
        return tuple(problems), path, chain
    except (OSError, ValueError, IndexError) as exc:
        reason = f"cannot read the cgroup chain ({type(exc).__name__})"
        return (("cgroup_layout", reason),), None, ()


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


def _limit(directory: Path, name: str) -> int | None:
    """A byte limit file: None for `max` or a missing file; junk raises ValueError (fail closed)."""
    text = _text(directory, name)
    return None if text is None or text == "max" else int(text)


def _level(directory: Path) -> CgroupLevel:
    cpu = _text(directory, "cpu.max")
    if cpu is not None:
        cpu.split()[0]  # an empty file raises IndexError: the chain is unreadable, fail closed
    return CgroupLevel(
        _limit(directory, "memory.max"),
        _limit(directory, "memory.high"),
        _text(directory, "memory.swap.max"),
        cpu,
    )


def _v2_problems(levels: tuple[CgroupLevel, ...], dirs: list[Path]) -> list[tuple[str, str]]:
    """The strict rule of an unlimited host: no memory cap, no high mark and no CPU quota."""
    problems = []
    for level, directory in zip(levels, dirs, strict=True):
        for name, value in (("memory.max", level.memory_max), ("memory.high", level.memory_high)):
            if value is not None:
                problems.append(("cgroup_limit", f"{name} is {value} at {directory}"))
        if level.cpu_max is not None and level.cpu_max.split()[0] != "max":
            problems.append(("cpu_quota", f"cpu.max is {level.cpu_max} at {directory}"))
    return problems


def _scope_limit_fails(cls: scenarios.MachineClass, facts: HostFacts) -> bool:
    """True when the harness's own scope is not exactly the capped class (local hosts)."""
    chain = facts.cgroup_chain
    if not chain or cls.nominal_bytes is None:
        return True
    scope, ancestors = chain[0], chain[1:]
    return (
        scope.memory_max != cls.nominal_bytes
        or scope.swap_max != "0"
        or any(level.memory_high is not None for level in chain)
        or any(
            level.memory_max is not None and level.memory_max < cls.nominal_bytes
            for level in ancestors
        )
    )


def _scope_path_ok(facts: HostFacts) -> bool:
    match = _SCOPE_PATH.fullmatch(facts.cgroup_path or "")
    return match is not None and facts.uid is not None and match.group(1) == str(facts.uid)


def check_host(cls: scenarios.MachineClass, facts: HostFacts) -> list[str]:
    """Failure codes for running class `cls` on this host; empty means the host is the class."""
    laptop = cls.name == "Laptop" and facts.platform == "darwin"
    linux = cls.name in _CLASS_MACHINE and facts.platform == "linux"
    if not (laptop or linux):
        return ["platform"]
    local = linux and _CLASS_MACHINE[cls.name] in LOCAL_HOSTS
    failures = []
    if laptop:
        if facts.model not in _LAPTOP_MODELS:
            failures.append("machine_type")
        if facts.mem_bytes != LAPTOP_HW_MEMSIZE:
            failures.append("memory_total")
    else:
        if facts.machine_type != _CLASS_MACHINE[cls.name]:
            failures.append("machine_type")
        if not cls.nominal_bytes:
            failures.append("memory_total")
        elif local:
            # The VM holds more memory than the class: the scope's cap makes it the class.
            if facts.mem_bytes < cls.nominal_bytes:
                failures.append("memory_total")
        elif not MEMTOTAL_MIN_SHARE * cls.nominal_bytes <= facts.mem_bytes <= cls.nominal_bytes:
            failures.append("memory_total")
    if facts.cpus != cls.cpus:
        failures.append("cpus")
    failures += _cgroup_codes(cls, facts, local)
    if facts.rlimit_problems:
        failures.append("rlimit")
    return failures


def _cgroup_codes(cls: scenarios.MachineClass, facts: HostFacts, local: bool) -> list[str]:
    """Cgroup failure codes in a fixed order. A local class judges the scope, not an empty chain."""
    codes = {c for c, _ in facts.cgroup_problems or ()}
    if local and "cgroup_layout" not in codes:
        events = "cgroup_root" in codes
        codes -= {"cgroup_limit", "cgroup_root"}
        # `cgroup.events` at the root is accepted only on the pinned host, for its own user scope.
        pinned = facts.machine_type in LOCAL_HOSTS
        if not _scope_path_ok(facts) or (events and not pinned):
            codes.add("cgroup_root")
        elif _scope_limit_fails(cls, facts):
            codes.add("cgroup_limit")
    return [c for c in ("cgroup_layout", "cgroup_root", "cgroup_limit", "cpu_quota") if c in codes]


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


def host_block(facts: HostFacts, bundle: BundleValues | None) -> dict[str, object]:
    """The `host` block of an attempt record: the host facts plus the bundle's own values."""
    return {
        "platform": facts.platform,
        "cpus": facts.cpus,
        "mem_bytes": facts.mem_bytes,
        "machine_type": facts.machine_type,
        "model": facts.model,
        "cgroup_unlimited": facts.cgroup_unlimited,
        "memory_limit_bytes": facts.scope_memory_max,
        "swap_max": facts.scope_swap_max,
        "resolver_budget_bytes": bundle.budget_bytes if bundle else None,
        "bundle_cpus": bundle.cpus if bundle else None,
    }


def class_check(
    cls: scenarios.MachineClass, facts: HostFacts, python: Path, workdir: Path
) -> tuple[dict[str, object], Callable[[Mapping[str, object]], list[str]]]:
    """The host block and the per-invocation resource check, for the provisional and the release
    entry alike: one place reads the bundle values and compares the child's `resources` block."""
    probe = child_env(fresh_home(workdir / "probe"))
    bundle = bundle_values(python, probe)

    def resource_check(resources: Mapping[str, object]) -> list[str]:
        return ["bundle_values"] if bundle is None else check_resources(cls, resources, bundle)

    return host_block(facts, bundle), resource_check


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
