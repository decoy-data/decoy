"""Class check for the PERF-GUIDE benchmark: is this host the box the class names? (S2b)

Three jobs, all read-only and each testable with fake files:

1. Host facts. On Linux, `MemTotal` plus a walk of the harness's own cgroup chain up to the
   root: every `memory.max` must be `max` (cgroup v2), or every `memory.limit_in_bytes` at least
   `MemTotal` (v1). The child runs in the same cgroup, so a finite limit anywhere would shrink the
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

_ENV_ALLOWLIST = ("PATH", "LANG", "LC_ALL", "LC_CTYPE", "TZ")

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
    cgroup_unlimited: bool | None  # None on macOS, where there is no cgroup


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
    cgroup_root: Path = Path("/sys/fs/cgroup"),
    sysctl: Callable[[str], str] | None = None,
    cpu_count: Callable[[], int | None] = os.cpu_count,
) -> HostFacts:
    cpus = cpu_count() or 0
    if platform == "darwin":
        run = sysctl or _sysctl
        return HostFacts("darwin", int(run("hw.memsize").strip()), cpus, None)
    mem = _mem_total(meminfo)
    return HostFacts("linux", mem, cpus, _cgroup_unlimited(proc_cgroup, cgroup_root, mem))


def _sysctl(name: str) -> str:
    return subprocess.run(
        ["/usr/sbin/sysctl", "-n", name], capture_output=True, text=True, check=True
    ).stdout


def _mem_total(meminfo: Path) -> int:
    for line in meminfo.read_text().splitlines():
        if line.startswith("MemTotal:"):
            return int(line.split()[1]) * 1024
    raise ValueError("no MemTotal line")


def _cgroup_unlimited(proc_cgroup: Path, root: Path, mem_total: int) -> bool:
    """True when no level of the harness's cgroup chain limits memory. Unreadable means False."""
    lines = [line.split(":", 2) for line in proc_cgroup.read_text().splitlines() if line]
    v1 = [path for _, controllers, path in lines if "memory" in controllers.split(",")]
    try:
        if v1:
            return all(_v1_unlimited(d, mem_total) for d in _chain(root / "memory", v1[0]))
        v2 = [path for hierarchy, _, path in lines if hierarchy == "0"]
        return bool(v2) and all(_v2_max(d) for d in _chain(root, v2[0]))
    except (OSError, ValueError):
        return False


def _chain(base: Path, cgroup_path: str) -> list[Path]:
    """The cgroup directory and every ancestor up to `base` itself."""
    parts = [p for p in cgroup_path.split("/") if p]
    return [base.joinpath(*parts[:n]) for n in range(len(parts), -1, -1)]


def _v2_max(directory: Path) -> bool:
    """A missing `memory.max` means the controller is off at that level: no limit."""
    file = directory / "memory.max"
    if not file.exists():
        return True
    text = file.read_text().strip()
    if text == "max":
        return True
    int(text)  # a number is a finite limit; junk raises ValueError, which fails closed
    return False


def _v1_unlimited(directory: Path, mem_total: int) -> bool:
    file = directory / "memory.limit_in_bytes"
    return not file.exists() or int(file.read_text().strip()) >= mem_total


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
    if facts.cgroup_unlimited is False:
        failures.append("cgroup_limit")
    return failures


# --- bundle values ----------------------------------------------------------------------------


def parse_bundle_output(text: str) -> BundleValues | None:
    try:
        data = json.loads(text.strip().splitlines()[-1])
        return BundleValues(budget_bytes=int(data["budget_bytes"]), cpus=int(data["cpus"]))
    except (IndexError, KeyError, TypeError, ValueError):
        return None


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
    failures = []
    if resources.get("max_memory_bytes") != bundle.budget_bytes:
        failures.append("max_memory_bytes")
    threads = resources.get("threads")
    if threads != bundle.cpus:
        failures.append("threads_bundle")
    if threads != cls.cpus:
        failures.append("threads_class")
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
