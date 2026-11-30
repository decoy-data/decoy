"""AT-6 of PERF-GUIDE: the class check (host memory, cgroup chain, bundle-Python values, env).

Every host fact is faked: `/proc/meminfo`, the cgroup files and `sysctl` are files or callables
under `tmp_path`, so the tests run on any node. The one real-host case runs only on macOS and
pins `hw.memsize` of the Mac mini.
"""

from __future__ import annotations

import stat
import subprocess
import sys
from pathlib import Path

import pytest
from scripts.bench import _limits as lim
from scripts.bench import scenarios as sc

GIB = 2**30
SMALL_KIB = 16_374_000  # MemTotal of a GCP n2-standard-4, about 15.6 GiB
MEDIUM_KIB = 32_900_000
UNLIMITED_V1 = "9223372036854771712"


def _meminfo(tmp: Path, kib: int) -> Path:
    path = tmp / "meminfo"
    path.write_text(f"MemTotal:       {kib} kB\nMemFree:        1000 kB\n")
    return path


def _mount(mountpoint: Path | str, fstype: str, options: str = "rw", root: str = "/") -> str:
    return f"31 25 0:27 {root} {mountpoint} rw,nosuid - {fstype} {fstype} {options}"


def _layout(tmp: Path, mounts: list[str], proc_lines: list[str], root: Path) -> dict:
    (tmp / "mountinfo").write_text("\n".join(mounts) + "\n")
    (tmp / "proc_cgroup").write_text("\n".join(proc_lines) + "\n")
    return {
        "proc_cgroup": tmp / "proc_cgroup",
        "mountinfo": tmp / "mountinfo",
        "cgroup_root": root,
    }


def _put(base: Path, rel: str, name: str, text: str | None) -> None:
    directory = base / rel.strip("/")
    directory.mkdir(parents=True, exist_ok=True)
    if text is not None:
        (directory / name).write_text(text + "\n")


def _cgroup_v2(
    tmp: Path,
    chain: dict[str, str | None],
    own: str = "/a/b",
    cpu: dict[str, str | None] | None = None,
) -> dict:
    """A pure v2 host. `chain` maps a cgroup path to its `memory.max`, `cpu` to its `cpu.max`."""
    root = tmp / "cg"
    for rel, text in chain.items():
        _put(root, rel, "memory.max", text)
    for rel, text in (cpu or {}).items():
        _put(root, rel, "cpu.max", text)
    return _layout(tmp, [_mount(root, "cgroup2")], [f"0::{own}"], root)


def _cgroup_v1(
    tmp: Path,
    limits: dict[str, str],
    own: str = "/a/b",
    quota: dict[str, str] | None = None,
) -> dict:
    """A pure v1 host: a memory mount and a cpu mount, no cgroup2 mount."""
    root = tmp / "cg"
    for rel, text in limits.items():
        _put(root / "memory", rel, "memory.limit_in_bytes", text)
    for rel in limits:
        _put(root / "cpu", rel, "cpu.cfs_quota_us", (quota or {}).get(rel, "-1"))
    mounts = [
        _mount(root / "memory", "cgroup", "rw,memory"),
        _mount(root / "cpu", "cgroup", "rw,cpu,cpuacct"),
    ]
    return _layout(tmp, mounts, [f"4:memory:{own}", f"3:cpu,cpuacct:{own}"], root)


def _read(tmp: Path, layout: dict, *, kib: int = SMALL_KIB, cpus: int = 4, markers=None):
    # The marker paths point at files that do not exist, so a Docker or systemd-nspawn test node
    # does not turn every case into a container.
    markers = (tmp / "no-systemd-container", tmp / "no-dockerenv") if markers is None else markers
    return lim.read_host(
        "linux",
        meminfo=_meminfo(tmp, kib),
        cpu_count=lambda: cpus,
        container_markers=markers,
        **layout,
    )


def _linux_host(tmp: Path, *, kib: int = SMALL_KIB, cpus: int = 4, chain=None) -> lim.HostFacts:
    layout = _cgroup_v2(tmp, chain or {"/": None, "/a": "max", "/a/b": "max"})
    return _read(tmp, layout, kib=kib, cpus=cpus)


# --- uncapped Linux ---------------------------------------------------------------------------


def test_gcp_shape_host_passes_small(tmp_path):
    facts = _linux_host(tmp_path)
    assert facts.mem_bytes == SMALL_KIB * 1024
    assert facts.cgroup_unlimited is True
    assert lim.check_host(sc.CLASSES["Small"], facts) == []


def test_same_host_fails_medium(tmp_path):
    facts = _linux_host(tmp_path)
    assert lim.check_host(sc.CLASSES["Medium"], facts) == ["memory_total", "cpus"]


def test_cpu_count_must_match_the_class(tmp_path):
    facts = _linux_host(tmp_path, cpus=8)
    assert lim.check_host(sc.CLASSES["Small"], facts) == ["cpus"]


def test_medium_shape_passes_medium_and_fails_small(tmp_path):
    medium = _linux_host(tmp_path, kib=MEDIUM_KIB, cpus=8)
    assert lim.check_host(sc.CLASSES["Medium"], medium) == []
    assert lim.check_host(sc.CLASSES["Small"], medium) == ["memory_total", "cpus"]


def test_finite_memory_max_at_one_ancestor_fails_small(tmp_path):
    facts = _linux_host(tmp_path, chain={"/": None, "/a": str(8 * GIB), "/a/b": "max"})
    assert facts.mem_bytes == SMALL_KIB * 1024  # MemTotal alone would pass
    assert facts.cgroup_unlimited is False
    assert lim.check_host(sc.CLASSES["Small"], facts) == ["cgroup_limit"]


def test_finite_memory_max_at_the_leaf_fails(tmp_path):
    facts = _linux_host(tmp_path, chain={"/": None, "/a": "max", "/a/b": str(GIB)})
    assert lim.check_host(sc.CLASSES["Small"], facts) == ["cgroup_limit"]


def test_missing_memory_max_files_count_as_no_limit(tmp_path):
    facts = _linux_host(tmp_path, chain={"/": None, "/a": None, "/a/b": None})
    assert facts.cgroup_unlimited is True


def test_unreadable_memory_max_fails_closed(tmp_path):
    layout = _cgroup_v2(tmp_path, {"/": None, "/a": "max", "/a/b": "max"})
    (layout["cgroup_root"] / "a" / "b" / "memory.max").write_text("not a number\n")
    assert _read(tmp_path, layout).cgroup_unlimited is False


def test_v1_limit_below_memtotal_fails(tmp_path):
    layout = _cgroup_v1(tmp_path, {"/": UNLIMITED_V1, "/a": str(2 * GIB), "/a/b": UNLIMITED_V1})
    facts = _read(tmp_path, layout)
    assert facts.cgroup_unlimited is False
    assert lim.check_host(sc.CLASSES["Small"], facts) == ["cgroup_limit"]


def test_v1_unset_limits_pass(tmp_path):
    layout = _cgroup_v1(tmp_path, {"/": UNLIMITED_V1, "/a": UNLIMITED_V1, "/a/b": UNLIMITED_V1})
    assert lim.check_host(sc.CLASSES["Small"], _read(tmp_path, layout)) == []


# Finding 1: only the two pure layouts are accepted, and the mounts come from mountinfo.


def test_hybrid_layout_with_cgroup2_off_the_root_fails_closed(tmp_path):
    layout = _cgroup_v2(tmp_path, {"/": None, "/a": "max", "/a/b": "max"})
    root = layout["cgroup_root"]
    layout = _layout(
        tmp_path,
        [_mount(root / "unified", "cgroup2"), _mount(root / "memory", "cgroup", "rw,memory")],
        ["4:memory:/a/b", "0::/a/b"],
        root,
    )
    facts = _read(tmp_path, layout)
    assert facts.cgroup_unlimited is False
    assert "hybrid" in facts.cgroup_reason or "layout" in facts.cgroup_reason
    assert lim.check_host(sc.CLASSES["Small"], facts) == ["cgroup_layout"]


def test_v2_with_extra_v1_lines_in_proc_cgroup_fails_closed(tmp_path):
    layout = _cgroup_v2(tmp_path, {"/": None, "/a": "max", "/a/b": "max"})
    (tmp_path / "proc_cgroup").write_text("4:memory:/a/b\n0::/a/b\n")
    facts = _read(tmp_path, layout)
    assert lim.check_host(sc.CLASSES["Small"], facts) == ["cgroup_layout"]


def test_v1_with_a_cgroup2_mount_anywhere_fails_closed(tmp_path):
    layout = _cgroup_v1(tmp_path, {"/": UNLIMITED_V1, "/a": UNLIMITED_V1, "/a/b": UNLIMITED_V1})
    with (tmp_path / "mountinfo").open("a") as out:
        out.write(_mount(tmp_path / "elsewhere", "cgroup2") + "\n")
    assert lim.check_host(sc.CLASSES["Small"], _read(tmp_path, layout)) == ["cgroup_layout"]


def test_no_cgroup_mount_at_all_fails_closed(tmp_path):
    layout = _cgroup_v2(tmp_path, {"/": None, "/a": "max", "/a/b": "max"})
    (tmp_path / "mountinfo").write_text("")
    assert lim.check_host(sc.CLASSES["Small"], _read(tmp_path, layout)) == ["cgroup_layout"]


def test_unreadable_ancestor_directory_fails_closed(tmp_path):
    # The cgroup `/a/b` has no directory, so the walk cannot read that level of the chain.
    layout = _cgroup_v2(tmp_path, {"/": None, "/a": "max"})
    facts = _read(tmp_path, layout)
    assert facts.cgroup_unlimited is False
    assert lim.check_host(sc.CLASSES["Small"], facts) == ["cgroup_layout"]


# Finding 2: a CPU quota anywhere in the chain fails the class.


def test_finite_v2_cpu_max_at_an_ancestor_fails(tmp_path):
    layout = _cgroup_v2(
        tmp_path,
        {"/": None, "/a": "max", "/a/b": "max"},
        cpu={"/": None, "/a": "200000 100000", "/a/b": "max 100000"},
    )
    assert lim.check_host(sc.CLASSES["Small"], _read(tmp_path, layout)) == ["cpu_quota"]


def test_unlimited_v2_cpu_max_passes(tmp_path):
    layout = _cgroup_v2(
        tmp_path,
        {"/": None, "/a": "max", "/a/b": "max"},
        cpu={"/a": "max 100000", "/a/b": "max 100000"},
    )
    assert lim.check_host(sc.CLASSES["Small"], _read(tmp_path, layout)) == []


def test_v1_cpu_quota_at_an_ancestor_fails(tmp_path):
    layout = _cgroup_v1(
        tmp_path,
        {"/": UNLIMITED_V1, "/a": UNLIMITED_V1, "/a/b": UNLIMITED_V1},
        quota={"/a": "50000"},
    )
    assert lim.check_host(sc.CLASSES["Small"], _read(tmp_path, layout)) == ["cpu_quota"]


# Dennis R2: a cgroup-namespaced container fakes the memory and CPU facts, so it fails closed.


def _append_mount(tmp: Path, line: str) -> None:
    with (tmp / "mountinfo").open("a") as out:
        out.write(line + "\n")


def test_lxcfs_mount_over_proc_meminfo_fails_small(tmp_path):
    layout = _cgroup_v2(tmp_path, {"/": None, "/a": "max", "/a/b": "max"})
    _append_mount(tmp_path, "40 25 0:50 /proc/meminfo /proc/meminfo rw - fuse.lxcfs lxcfs rw")
    facts = _read(tmp_path, layout)
    assert facts.cgroup_unlimited is False
    assert lim.check_host(sc.CLASSES["Small"], facts) == ["container"]


@pytest.mark.parametrize("target", ["/proc/meminfo", "/proc/cpuinfo", "/sys/devices/system/cpu"])
def test_a_mount_over_a_faked_host_file_fails(tmp_path, target):
    layout = _cgroup_v2(tmp_path, {"/": None, "/a": "max", "/a/b": "max"})
    _append_mount(tmp_path, f"40 25 0:50 / {target} rw - tmpfs tmpfs rw")
    assert lim.check_host(sc.CLASSES["Small"], _read(tmp_path, layout)) == ["container"]


@pytest.mark.parametrize("name", ["systemd-container", "dockerenv"])
def test_a_container_marker_file_fails(tmp_path, name):
    layout = _cgroup_v2(tmp_path, {"/": None, "/a": "max", "/a/b": "max"})
    marker = tmp_path / name
    marker.write_text("lxc\n")
    facts = _read(tmp_path, layout, markers=(marker,))
    assert lim.check_host(sc.CLASSES["Small"], facts) == ["container"]


def test_a_cgroup2_mount_with_a_non_root_mount_root_fails_layout(tmp_path):
    layout = _cgroup_v2(tmp_path, {"/": None, "/a": "max", "/a/b": "max"})
    root = layout["cgroup_root"]
    (tmp_path / "mountinfo").write_text(_mount(root, "cgroup2", root="/lxc/101") + "\n")
    assert lim.check_host(sc.CLASSES["Small"], _read(tmp_path, layout)) == ["cgroup_layout"]


def test_a_linux_host_cannot_stand_in_for_the_laptop(tmp_path):
    assert "platform" in lim.check_host(sc.CLASSES["Laptop"], _linux_host(tmp_path))


# --- macOS ------------------------------------------------------------------------------------


def _mac_host(memsize: int, cpus: int = 10) -> lim.HostFacts:
    return lim.read_host("darwin", sysctl=lambda name: str(memsize), cpu_count=lambda: cpus)


def test_mac_matches_the_pinned_memsize():
    facts = _mac_host(lim.LAPTOP_HW_MEMSIZE)
    assert facts.cgroup_unlimited is None
    assert lim.check_host(sc.CLASSES["Laptop"], facts) == []


def test_mac_with_another_memsize_fails():
    facts = _mac_host(lim.LAPTOP_HW_MEMSIZE * 2)
    assert lim.check_host(sc.CLASSES["Laptop"], facts) == ["memory_total"]


def test_mac_cannot_stand_in_for_a_linux_class():
    assert "platform" in lim.check_host(sc.CLASSES["Small"], _mac_host(lim.LAPTOP_HW_MEMSIZE))


@pytest.mark.skipif(sys.platform != "darwin", reason="reads the real hw.memsize")
def test_real_mac_reports_the_pinned_memsize():
    facts = lim.read_host("darwin")
    assert facts.mem_bytes == lim.LAPTOP_HW_MEMSIZE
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
    quarter = int(0.25 * SMALL_KIB * 1024)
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
