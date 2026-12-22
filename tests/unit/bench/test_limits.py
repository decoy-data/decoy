"""AT-6 of PERF-GUIDE: the class check (host identity, cgroup chain, rlimits, bundle values, env).

Every host fact is faked: `/proc/meminfo`, `/proc/cpuinfo`, the cgroup files, the GCP metadata call, the rlimits
and `sysctl` are files or callables under `tmp_path`, so the tests run on any node. The one
real-host case runs only on macOS and pins `hw.memsize` of the Mac mini.

The GCP cases start from one baseline host that passes Large, and change one fact each, so
a check that is removed turns exactly its case red.
"""

from __future__ import annotations

import dataclasses
import os
import resource
import stat
import subprocess
import sys
import urllib.request
from pathlib import Path
from unittest import mock

import pytest
from scripts.bench import _limits as lim
from scripts.bench import scenarios as sc

GIB = 2**30
LARGE_KIB = 64_000_000  # about 61 GiB, a GCP n2-standard-16
MEDIUM_KIB = 32_900_000
DELL_KIB = 45_199_856  # MemTotal of the Dell WSL2 VM, read on 2026-12-22
INF = resource.RLIM_INFINITY


def _meminfo(tmp: Path, kib: int) -> Path:
    path = tmp / "meminfo"
    path.write_text(f"MemTotal:       {kib} kB\nMemFree:        1000 kB\n")
    return path


def _mount(mountpoint: Path | str, fstype: str, options: str = "rw", root: str = "/") -> str:
    return f"31 25 0:27 {root} {mountpoint} rw,nosuid - {fstype} {fstype} {options}"


def _put(base: Path, rel: str, name: str, text: str | None) -> None:
    directory = base / rel.strip("/")
    directory.mkdir(parents=True, exist_ok=True)
    if text is not None:
        (directory / name).write_text(text + "\n")


def _cgroup_v2(
    tmp: Path,
    chain: dict[str, str | None] | None = None,
    own: str = "/a/b",
    cpu: dict[str, str | None] | None = None,
    high: dict[str, str | None] | None = None,
) -> dict:
    """A pure v2 host at a real root. `chain` maps a cgroup path to its `memory.max`."""
    root = tmp / "cg"
    for rel, text in (chain or {"/": None, "/a": "max", "/a/b": "max"}).items():
        _put(root, rel, "memory.max", text)
    for rel, text in (cpu or {}).items():
        _put(root, rel, "cpu.max", text)
    for rel, text in (high or {}).items():
        _put(root, rel, "memory.high", text)
    (tmp / "mountinfo").write_text(_mount(root, "cgroup2") + "\n")
    (tmp / "proc_cgroup").write_text(f"0::{own}\n")
    return {
        "proc_cgroup": tmp / "proc_cgroup",
        "mountinfo": tmp / "mountinfo",
        "cgroup_root": root,
    }


def _other_files(tmp: Path) -> dict:
    """A CPU and kernel that match no pin, so a node that is itself pinned cannot leak in."""
    return _dell_files(tmp, "Some Other CPU", "6.8.0-generic")


def _gcp_host(
    tmp: Path,
    *,
    kib: int = LARGE_KIB,
    cpus: int = 16,
    machine: str | None = "n2-standard-16",
    rlimits: dict[str, int] | None = None,
    **cgroup,
) -> lim.HostFacts:
    """The baseline: a GCP n2-standard-16 with no limit anywhere. It passes Large."""
    layout = _cgroup_v2(tmp, **cgroup)
    values = {"RLIMIT_AS": INF, "RLIMIT_NOFILE": 1_048_576} | (rlimits or {})
    return lim.read_host(
        "linux",
        meminfo=_meminfo(tmp, kib),
        cpu_count=lambda: cpus,
        machine_type=lambda: machine,
        getrlimit=lambda name: values.get(name, INF),
        rlimit_names=lambda: sorted(values),
        **_other_files(tmp),
        **layout,
    )


# --- Linux: baseline and one wrong fact at a time ----------------------------------------------


def test_baseline_gcp_host_passes_large(tmp_path):
    facts = _gcp_host(tmp_path)
    assert facts.mem_bytes == LARGE_KIB * 1024
    assert facts.cgroup_unlimited is True
    assert lim.check_host(sc.CLASSES["Large"], facts) == []


@pytest.mark.parametrize(
    ("code", "change"),
    [
        ("machine_type", {"machine": None}),
        ("machine_type", {"machine": "e2-standard-4"}),
        ("cgroup_root", {"events": True}),
        ("cgroup_limit", {"high": {"/a": str(8 * GIB)}}),
        ("cgroup_limit", {"chain": {"/": None, "/a": str(8 * GIB), "/a/b": "max"}}),
        ("cgroup_limit", {"chain": {"/": None, "/a": "max", "/a/b": str(GIB)}}),
        ("cpu_quota", {"cpu": {"/a": "200000 100000", "/a/b": "max 100000"}}),
        ("rlimit", {"rlimits": {"RLIMIT_AS": 8 * GIB}}),
        ("cpus", {"cpus": 15}),
        ("memory_total", {"kib": MEDIUM_KIB}),
    ],
)
def test_one_wrong_fact_gives_exactly_that_code(tmp_path, code, change):
    events = change.pop("events", False)
    if events:
        (tmp_path / "cg").mkdir()
        (tmp_path / "cg" / "cgroup.events").write_text("populated 1\n")
    facts = _gcp_host(tmp_path, **change)
    assert lim.check_host(sc.CLASSES["Large"], facts) == [code]


def test_unnamed_container_fails(tmp_path):
    # Everything is right except `cgroup.events` at the namespace root: no runtime is named.
    (tmp_path / "cg").mkdir()
    (tmp_path / "cg" / "cgroup.events").write_text("populated 1\nfrozen 0\n")
    facts = _gcp_host(tmp_path)
    assert lim.check_host(sc.CLASSES["Large"], facts) == ["cgroup_root"]
    assert "cgroup.events" in facts.cgroup_reason


def test_large_shape_passes_large_and_a_wrong_machine_type_fails(tmp_path):
    facts = _gcp_host(tmp_path, kib=64_000_000, cpus=16, machine="n2-standard-16")
    assert lim.check_host(sc.CLASSES["Large"], facts) == []
    (tmp_path / "hm").mkdir()
    highmem = _gcp_host(tmp_path / "hm", kib=64_000_000, cpus=16, machine="n2-highmem-16")
    assert lim.check_host(sc.CLASSES["Large"], highmem) == ["machine_type"]


def test_an_unknown_class_is_still_refused(tmp_path):
    facts = _gcp_host(tmp_path, kib=64_000_000, cpus=16, machine="n2-standard-16")
    unknown = sc.MachineClass("Huge", 64, 256 * GIB, "256 GiB", "gcp")
    assert lim.check_host(unknown, facts) == ["platform"]


def test_a_linux_host_cannot_stand_in_for_the_laptop(tmp_path):
    assert lim.check_host(sc.CLASSES["Laptop"], _gcp_host(tmp_path)) == ["platform"]


def test_missing_limit_files_count_as_no_limit(tmp_path):
    facts = _gcp_host(tmp_path, chain={"/": None, "/a": None, "/a/b": None})
    assert facts.cgroup_unlimited is True


def test_unreadable_memory_max_fails_closed(tmp_path):
    facts = _gcp_host(tmp_path, chain={"/": None, "/a": "max", "/a/b": "not a number"})
    assert facts.cgroup_unlimited is False
    assert lim.check_host(sc.CLASSES["Large"], facts) == ["cgroup_layout"]


def test_unreadable_ancestor_directory_fails_closed(tmp_path):
    # The cgroup `/a/b` has no directory, so the walk cannot read that level of the chain.
    facts = _gcp_host(tmp_path, chain={"/": None, "/a": "max"})
    assert lim.check_host(sc.CLASSES["Large"], facts) == ["cgroup_layout"]


def _with_mountinfo(tmp: Path, *lines: str) -> lim.HostFacts:
    layout = _cgroup_v2(tmp)
    (tmp / "mountinfo").write_text("\n".join(lines) + "\n")
    return lim.read_host(
        "linux",
        meminfo=_meminfo(tmp, LARGE_KIB),
        cpu_count=lambda: 16,
        machine_type=lambda: "n2-standard-16",
        getrlimit=lambda name: INF,
        rlimit_names=lambda: ["RLIMIT_AS"],
        **_other_files(tmp),
        **layout,
    )


def test_cgroup_layouts_other_than_pure_v2_at_the_root_are_refused(tmp_path):
    root = tmp_path / "cg"
    cases = {
        "v1": [_mount(root / "memory", "cgroup", "rw,memory")],
        "hybrid": [
            _mount(root / "unified", "cgroup2"),
            _mount(root / "memory", "cgroup", "rw,memory"),
        ],
        "v2 off the root": [_mount(tmp_path / "elsewhere", "cgroup2")],
        "v2 and v1": [_mount(root, "cgroup2"), _mount(root / "memory", "cgroup", "rw,memory")],
        "none": [],
        "non-root mount root": [_mount(root, "cgroup2", root="/lxc/101")],
    }
    for name, lines in cases.items():
        facts = _with_mountinfo(tmp_path, *lines)
        assert lim.check_host(sc.CLASSES["Large"], facts) == ["cgroup_layout"], name


def test_extra_hierarchy_lines_in_proc_cgroup_fail_closed(tmp_path):
    layout = _cgroup_v2(tmp_path)
    (tmp_path / "proc_cgroup").write_text("4:memory:/a/b\n0::/a/b\n")
    facts = lim.read_host(
        "linux",
        meminfo=_meminfo(tmp_path, LARGE_KIB),
        cpu_count=lambda: 16,
        machine_type=lambda: "n2-standard-16",
        getrlimit=lambda name: INF,
        rlimit_names=lambda: [],
        **_other_files(tmp_path),
        **layout,
    )
    assert lim.check_host(sc.CLASSES["Large"], facts) == ["cgroup_layout"]


def test_unlimited_cpu_max_and_memory_high_pass(tmp_path):
    facts = _gcp_host(
        tmp_path,
        cpu={"/a": "max 100000", "/a/b": "max 100000"},
        high={"/a": "max", "/a/b": "max"},
    )
    assert lim.check_host(sc.CLASSES["Large"], facts) == []


# --- Linux: the capped Dell scope (S5a) --------------------------------------------------------

DELL_MODEL = "Intel(R) Core(TM) i9-10940X CPU @ 3.30GHz"
DELL_OSRELEASE = "6.18.58.1-microsoft-standard-WSL2"
SCOPE_PATH = "/user.slice/user-1000.slice/user@1000.service/app.slice/run-u7.scope"
SCOPE_PARTS = ("/", "/user.slice", "/user.slice/user-1000.slice")


def _scope_chain(path: str, scope: str | None, parent: str | None = "max") -> dict:
    """`memory.max` per level: the root has none, the scope is `scope`, every ancestor `parent`."""
    levels = ["/"]
    for part in [p for p in path.split("/") if p]:
        levels.append(f"{levels[-1].rstrip('/')}/{part}")
    chain: dict[str, str | None] = {lvl: parent for lvl in levels}
    chain["/"], chain[levels[-1]] = None, scope
    return chain


def _dell_files(tmp: Path, cpuinfo: str = DELL_MODEL, osrelease: str = DELL_OSRELEASE) -> dict:
    (tmp / "cpuinfo").write_text(f"processor\t: 0\nmodel name\t: {cpuinfo}\n")
    (tmp / "osrelease").write_text(osrelease + "\n")
    return {"cpuinfo": tmp / "cpuinfo", "osrelease": tmp / "osrelease"}


def _dell_host(
    tmp: Path,
    *,
    cpus: int = 8,
    kib: int = DELL_KIB,
    scope: str | None = str(32 * GIB),
    parent: str | None = "max",
    swap: str | None = "0",
    path: str = SCOPE_PATH,
    uid: int = 1000,
    machine: str | None = None,
    cpu: dict[str, str | None] | None = None,
    high: dict[str, str | None] | None = None,
    model: str = DELL_MODEL,
    osrelease: str = DELL_OSRELEASE,
) -> lim.HostFacts:
    """The Dell inside `systemd-run --user --scope -p MemoryMax=32G -p MemorySwapMax=0`."""
    chain = _scope_chain(path, scope, parent)
    layout = _cgroup_v2(tmp, chain=chain, own=path, cpu=cpu, high=high)
    cg = layout["cgroup_root"]
    (cg / "cgroup.events").write_text("populated 1\nfrozen 0\n")
    leaf = cg / path.strip("/")
    if swap is not None and leaf.is_dir():
        (leaf / "memory.swap.max").write_text(swap + "\n")
    return lim.read_host(
        "linux",
        meminfo=_meminfo(tmp, kib),
        cpu_count=lambda: cpus,
        machine_type=lambda: machine,
        getrlimit=lambda name: INF,
        rlimit_names=lambda: ["RLIMIT_AS"],
        getuid=lambda: uid,
        **_dell_files(tmp, model, osrelease),
        **layout,
    )


def test_dell_scope_passes_medium(tmp_path):
    facts = _dell_host(tmp_path)
    assert lim.check_host(sc.CLASSES["Medium"], facts) == []


def test_dell_class_small_fails_on_the_medium_scope(tmp_path):
    facts = _dell_host(tmp_path)
    assert lim.check_host(sc.CLASSES["Small"], facts) == ["cpus", "cgroup_limit"]


def test_dell_scope_passes_small(tmp_path):
    facts = _dell_host(tmp_path, cpus=4, scope=str(16 * GIB))
    assert lim.check_host(sc.CLASSES["Small"], facts) == []


_SLICE = "/user.slice/user-1000.slice/user@1000.service/app.slice"


@pytest.mark.parametrize(
    ("code", "change"),
    [
        ("cgroup_limit", {"scope": str(33 * GIB)}),
        # A cap on a shared parent slice with an uncapped scope is not the job's own cap.
        ("cgroup_limit", {"scope": None, "parent": str(32 * GIB)}),
        ("cgroup_limit", {"parent": str(16 * GIB)}),
        ("cgroup_limit", {"swap": "max"}),
        ("cgroup_limit", {"high": {_SLICE: str(40 * GIB)}}),
        ("cpu_quota", {"cpu": {SCOPE_PATH: "400000 100000"}}),
        ("cgroup_root", {"path": "/"}),
        ("cgroup_root", {"path": _SLICE + "/session-13614.scope"}),
        ("cgroup_root", {"uid": 1001}),
        ("memory_total", {"kib": 30 * GIB // 1024}),
        ("cpus", {"cpus": 26}),
    ],
)
def test_dell_one_wrong_fact_gives_exactly_that_code(tmp_path, code, change):
    facts = _dell_host(tmp_path, **change)
    assert lim.check_host(sc.CLASSES["Medium"], facts) == [code]


def test_a_path_with_a_trailing_newline_is_not_the_scope(tmp_path):
    good = _dell_host(tmp_path)
    bad = dataclasses.replace(good, cgroup_path=good.cgroup_path + "\n")
    assert lim.check_host(sc.CLASSES["Medium"], bad) == ["cgroup_root"]


def test_a_gcp_shaped_container_still_fails_on_cgroup_events(tmp_path):
    (tmp_path / "cg").mkdir()
    (tmp_path / "cg" / "cgroup.events").write_text("populated 1\n")
    facts = _gcp_host(tmp_path)
    assert lim.check_host(sc.CLASSES["Large"], facts) == ["cgroup_root"]


def test_dell_facts_fail_every_gcp_fact_for_large(tmp_path):
    facts = _dell_host(tmp_path, cpus=8)
    assert lim.check_host(sc.CLASSES["Large"], facts) == [
        "machine_type", "memory_total", "cpus", "cgroup_root", "cgroup_limit",
    ]  # fmt: skip


def test_dell_host_block_records_the_scope(tmp_path):
    facts = _dell_host(tmp_path)
    block = lim.host_block(facts, None)
    assert block["cgroup_unlimited"] is False
    assert block["machine_type"] == "dell-5820-wsl2"
    assert block["memory_limit_bytes"] == 32 * GIB
    assert block["swap_max"] == "0"
    assert block["mem_bytes"] == DELL_KIB * 1024


def test_published_machine_ids_are_exactly_the_dell_and_the_large_gcp_type():
    assert lim.PUBLISHED_MACHINE_IDS == frozenset({"dell-5820-wsl2", "n2-standard-16"})


def test_the_pin_names_the_dell_without_the_metadata_server(tmp_path):
    def metadata():
        raise AssertionError("metadata server called")

    layout = _cgroup_v2(tmp_path, chain=_scope_chain(SCOPE_PATH, str(32 * GIB)), own=SCOPE_PATH)
    facts = lim.read_host(
        "linux",
        meminfo=_meminfo(tmp_path, DELL_KIB),
        cpu_count=lambda: 8,
        machine_type=metadata,
        getrlimit=lambda name: INF,
        rlimit_names=lambda: [],
        getuid=lambda: 1000,
        **_dell_files(tmp_path),
        **layout,
    )
    assert facts.machine_type == "dell-5820-wsl2"


@pytest.mark.parametrize(
    "change",
    [{"model": "Intel(R) Core(TM) i9-10900X CPU @ 3.70GHz"}, {"osrelease": "6.8.0-generic"}],
)
def test_a_host_that_only_half_matches_the_pin_is_not_the_dell(tmp_path, change):
    facts = _dell_host(tmp_path, **change)
    assert facts.machine_type is None
    assert lim.check_host(sc.CLASSES["Medium"], facts) == ["machine_type", "cgroup_root"]


# --- rlimits and CPU count ---------------------------------------------------------------------


def test_unknown_rlimit_fails_closed():
    problems = lim._rlimit_problems(lambda name: 1_000, ["RLIMIT_FUTURE"])
    assert problems == ("RLIMIT_FUTURE is 1000",)


def test_default_finite_rlimits_pass():
    # The real limits of the test process: whatever a default node sets must be on the allowlist.
    names = [n for n in dir(resource) if n.startswith("RLIMIT_")]
    problems = lim._rlimit_problems(lim._getrlimit, names)
    assert problems == ()


def test_as_data_and_rss_must_be_infinite():
    for name in ("RLIMIT_AS", "RLIMIT_DATA", "RLIMIT_RSS"):
        assert lim._rlimit_problems(lambda n: 8 * GIB, [name])
        assert lim._rlimit_problems(lambda n: INF, [name]) == ()


def test_os_cpus_ignores_python_cpu_count():
    with mock.patch.object(os, "cpu_count", return_value=1):
        if hasattr(os, "sched_getaffinity"):
            expected = len(os.sched_getaffinity(0))
        else:
            expected = int(lim._sysctl("hw.logicalcpu"))
        assert lim._os_cpus() == expected


class _FailingOpener:
    def open(self, request, timeout):
        raise OSError("no route")


def test_gcp_machine_type_is_none_on_any_error(monkeypatch):
    monkeypatch.setattr(urllib.request, "build_opener", lambda *handlers: _FailingOpener())
    assert lim._gcp_machine_type() is None


def test_gcp_machine_type_never_uses_the_callers_proxy(monkeypatch):
    # A caller's HTTP_PROXY must not carry the metadata call (169.254.169.254) off the box.
    monkeypatch.setenv("HTTP_PROXY", "http://127.0.0.1:9")
    monkeypatch.setenv("http_proxy", "http://127.0.0.1:9")
    built = []

    def spy(*handlers):
        built.append(handlers)
        return _FailingOpener()

    monkeypatch.setattr(urllib.request, "build_opener", spy)
    assert lim._gcp_machine_type() is None
    (handlers,) = built
    proxies = [h for h in handlers if isinstance(h, urllib.request.ProxyHandler)]
    assert len(proxies) == 1
    assert proxies[0].proxies == {}


# --- macOS ------------------------------------------------------------------------------------


MAC_MODEL = "Mac16,10"  # the Mac mini M4, read by a real run on that Mac (S2b)
M2_PRO_MINI = "Mac14,12"  # same 16 GB and 10 logical CPUs, a different chip


def _mac_host(
    memsize: int, cpus: int = 10, rlimit: int = INF, model: str = MAC_MODEL
) -> lim.HostFacts:
    values = {"hw.memsize": str(memsize), "hw.model": model}
    return lim.read_host(
        "darwin",
        sysctl=lambda name: values[name],
        cpu_count=lambda: cpus,
        getrlimit=lambda name: rlimit,
        rlimit_names=lambda: ["RLIMIT_AS"],
    )


def test_mac_matches_the_pinned_memsize():
    facts = _mac_host(lim.LAPTOP_HW_MEMSIZE)
    assert facts.cgroup_unlimited is None
    assert lim.check_host(sc.CLASSES["Laptop"], facts) == []


def test_an_m2_pro_mini_with_the_same_memory_and_cpus_fails():
    facts = _mac_host(lim.LAPTOP_HW_MEMSIZE, model=M2_PRO_MINI)
    assert lim.check_host(sc.CLASSES["Laptop"], facts) == ["machine_type"]


def test_mac_with_another_memsize_fails():
    facts = _mac_host(lim.LAPTOP_HW_MEMSIZE * 2)
    assert lim.check_host(sc.CLASSES["Laptop"], facts) == ["memory_total"]


def test_mac_with_a_finite_address_space_limit_fails():
    assert lim.check_host(sc.CLASSES["Laptop"], _mac_host(lim.LAPTOP_HW_MEMSIZE, rlimit=GIB)) == [
        "rlimit"
    ]


def test_mac_cannot_stand_in_for_a_linux_class():
    assert "platform" in lim.check_host(sc.CLASSES["Large"], _mac_host(lim.LAPTOP_HW_MEMSIZE))


@pytest.mark.skipif(sys.platform != "darwin", reason="reads the real hw.memsize")
def test_real_mac_reports_the_pinned_memsize():
    facts = lim.read_host("darwin")
    assert facts.mem_bytes == lim.LAPTOP_HW_MEMSIZE
    assert facts.model == MAC_MODEL
    assert lim.check_host(sc.CLASSES["Laptop"], facts) == []


# --- bundle-Python values ---------------------------------------------------------------------


def _resources(memory: object, threads: object, source: str = "auto") -> dict:
    return {
        "max_memory_bytes": memory,
        "threads": threads,
        "max_memory_source": source,
        "threads_source": source,
    }


def test_child_values_equal_the_bundle_values_pass():
    bundle = lim.BundleValues(budget_bytes=4 * GIB, cpus=4)
    assert lim.check_resources(sc.CLASSES["Small"], _resources(4 * GIB, 4), bundle) == []


def test_child_budget_differing_from_the_bundle_resolver_fails():
    bundle = lim.BundleValues(budget_bytes=4 * GIB, cpus=4)
    # 0.25 * MemTotal is what a hardcoded share would give; the resolver says otherwise.
    quarter = int(0.25 * LARGE_KIB * 1024)
    assert quarter != bundle.budget_bytes
    assert lim.check_resources(sc.CLASSES["Small"], _resources(quarter, 4), bundle) == [
        "max_memory_bytes"
    ]


def test_threads_differing_from_the_bundle_detect_usable_cpus_fails():
    bundle = lim.BundleValues(budget_bytes=4 * GIB, cpus=3)
    assert lim.check_resources(sc.CLASSES["Small"], _resources(4 * GIB, 4), bundle) == [
        "threads_bundle"
    ]


def test_threads_differing_from_the_class_cpus_fails():
    bundle = lim.BundleValues(budget_bytes=4 * GIB, cpus=8)
    assert lim.check_resources(sc.CLASSES["Small"], _resources(4 * GIB, 8), bundle) == [
        "threads_class"
    ]


def test_missing_child_fields_fail():
    bundle = lim.BundleValues(budget_bytes=4 * GIB, cpus=4)
    assert lim.check_resources(sc.CLASSES["Small"], {}, bundle) == [
        "max_memory_bytes",
        "threads_bundle",
        "threads_class",
        "max_memory_source",
        "threads_source",
    ]


# Finding 3: both values must come from `auto`, not from a flag or a config.


@pytest.mark.parametrize("field", ["max_memory_source", "threads_source"])
def test_a_source_other_than_auto_fails(field):
    bundle = lim.BundleValues(budget_bytes=4 * GIB, cpus=4)
    resources = _resources(4 * GIB, 4) | {field: "flag"}
    assert lim.check_resources(sc.CLASSES["Small"], resources, bundle) == [field]


# Finding 4: values compare as JSON integers, so a float or a bool never equals an int.


def test_a_float_or_bool_child_value_fails():
    bundle = lim.BundleValues(budget_bytes=4 * GIB, cpus=4)
    assert lim.check_resources(sc.CLASSES["Small"], _resources(4 * GIB, 4.0), bundle) == [
        "threads_bundle",
        "threads_class",
    ]
    assert lim.check_resources(sc.CLASSES["Small"], _resources(float(4 * GIB), 4), bundle) == [
        "max_memory_bytes"
    ]
    one = lim.BundleValues(budget_bytes=1, cpus=1)
    assert "max_memory_bytes" in lim.check_resources(sc.CLASSES["Small"], _resources(True, 1), one)


@pytest.mark.parametrize(
    "text",
    [
        '{"budget_bytes": 1, "cpus": 4.9}',
        '{"budget_bytes": 1.5, "cpus": 4}',
        '{"budget_bytes": true, "cpus": 4}',
        '{"budget_bytes": 1, "cpus": "4"}',
    ],
)
def test_non_integer_bundle_output_is_refused(text):
    assert lim.parse_bundle_output(text) is None


def _fake_python(tmp: Path, body: str) -> Path:
    script = tmp / "python3"
    script.write_text(f"#!/bin/sh\n{body}\n")
    script.chmod(script.stat().st_mode | stat.S_IXUSR)
    return script


def test_bundle_values_run_under_the_child_env_in_isolated_mode(tmp_path):
    # The fake interpreter records its HOME and first argument, then prints the JSON the code would.
    python = _fake_python(
        tmp_path,
        'echo "$HOME $1" > "$HOME/seen"; echo \'{"budget_bytes": 123, "cpus": 4}\'',
    )
    home = lim.fresh_home(tmp_path / "run")
    env = lim.child_env(home, base={"PATH": "/usr/bin:/bin", "HOME": "/nonexistent"})
    assert lim.bundle_values(python, env) == lim.BundleValues(budget_bytes=123, cpus=4)
    seen = (Path(env["HOME"]) / "seen").read_text().split()
    assert seen == [env["HOME"], "-I"]


def test_bundle_values_are_none_when_the_interpreter_fails_or_prints_junk(tmp_path):
    env = {"PATH": "/usr/bin:/bin"}
    assert lim.bundle_values(_fake_python(tmp_path, "exit 3"), env) is None
    assert lim.bundle_values(_fake_python(tmp_path, "echo nope"), env) is None
    assert lim.bundle_values(tmp_path / "missing", env) is None


def test_bundle_code_runs_the_public_engine_functions(tmp_path):
    engine = tmp_path / "decoy_engine.py"
    engine.write_text(
        "def resolve_conservative_ooc_budget_bytes():\n    return 77\n"
        "def detect_usable_cpus():\n    return 5\n"
    )
    run = subprocess.run(
        [sys.executable, "-c", lim.BUNDLE_CODE],
        env={"PYTHONPATH": str(tmp_path), "PATH": "/usr/bin:/bin"},
        capture_output=True,
        text=True,
    )
    assert run.returncode == 0, run.stderr
    assert lim.parse_bundle_output(run.stdout) == lim.BundleValues(budget_bytes=77, cpus=5)


# --- env allowlist and fresh home -------------------------------------------------------------


def test_child_env_keeps_only_the_allowlist(tmp_path):
    home = lim.fresh_home(tmp_path / "run")
    base = {
        "PATH": "/usr/bin",
        "LANG": "C.UTF-8",
        "LC_ALL": "de_DE",
        "LC_CTYPE": "de_DE",
        "TZ": "Asia/Tokyo",
        "HOME": "/real/home",
        "PYTHONPATH": "/checkout/src",
        "DECOY_HOME": "/real/decoy",
        "DECOY_TELEMETRY_URL": "http://leak",
        "XDG_CONFIG_HOME": "/real/xdg",
        "AWS_SECRET_ACCESS_KEY": "s3cret",
        sc.KEY_ENV: "ff" * 32,
    }
    env = lim.child_env(home, base=base)
    assert env["PATH"] == "/usr/bin"
    assert env["LANG"] == "C.UTF-8"
    assert set(env) == {"PATH", "LANG", "HOME", "DECOY_HOME", "TMPDIR", "DECOY_NO_UPDATE_CHECK"}
    for leaked in (
        "LC_ALL",
        "LC_CTYPE",
        "TZ",
        "PYTHONPATH",
        "DECOY_TELEMETRY_URL",
        "XDG_CONFIG_HOME",
        "AWS_SECRET_ACCESS_KEY",
    ):
        assert leaked not in env
    assert sc.KEY_ENV not in env  # the mask key goes in only when the caller passes it
    assert env["DECOY_NO_UPDATE_CHECK"] == "1"


def test_child_env_points_home_and_temp_at_the_fresh_home(tmp_path):
    home = lim.fresh_home(tmp_path / "run")
    env = lim.child_env(home, base={"PATH": "/usr/bin", "HOME": "/real/home"})
    for key in ("HOME", "DECOY_HOME", "TMPDIR"):
        path = Path(env[key])
        assert path.is_dir()
        assert path.is_relative_to(tmp_path / "run")
    assert len({env["HOME"], env["DECOY_HOME"], env["TMPDIR"]}) == 3


def test_child_env_passes_the_mask_key_only_when_given(tmp_path):
    home = lim.fresh_home(tmp_path / "run")
    env = lim.child_env(home, base={"PATH": "/usr/bin"}, mask_key="ab" * 32)
    assert env[sc.KEY_ENV] == "ab" * 32


def test_fresh_home_refuses_an_existing_folder(tmp_path):
    lim.fresh_home(tmp_path / "run")
    with pytest.raises(FileExistsError):
        lim.fresh_home(tmp_path / "run")
