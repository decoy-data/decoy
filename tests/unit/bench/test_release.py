"""AT-4 campaign part of PERF-GUIDE (S3a-2): the campaign manifest and the release entry.

The install is a fake (`_FakeInstall`) that lays down a launcher and a bundle Python under the
install root; the launcher replays the real 1k result of the installed dev CLI with the CLI
version, invocation id and config digest the release guard expects. Everything else is the real
code: manifest reader, host and class checks, attempt, guard and records.
"""

from __future__ import annotations

import copy
import dataclasses
import hashlib
import json
import shutil
import socket
import sys
import textwrap
import types
from pathlib import Path

import pytest
from packaging_tools import _verified_install as vi
from packaging_tools import candidate as cand
from scripts.bench import _attempt as at
from scripts.bench import _limits as lim
from scripts.bench import _release as rel
from scripts.bench import fixtures as fx
from scripts.bench import run as bench_run
from scripts.bench import scenarios as sc
from tests.unit.bench.test_attempt import canned, fixture_dir  # noqa: F401  (module fixtures)

ROWS = sc.SUBSET_1K_ROWS
BUDGET = 8 * 2**30
HOST = "h1"
SUMS = "c" * 64
RECORD = {
    "schema": cand.SCHEMA,
    "cli_version": "1.0.0",
    "cli_sha": "a" * 40,
    "engine_tag": "v0.28.22",
    "engine_commit": "b" * 40,
    "sha256sums_sha256": SUMS,
}


@pytest.fixture(autouse=True)
def _one_k_cells(monkeypatch):
    for name in ("MASK", "SUBSET-MASK"):
        monkeypatch.setitem(
            sc.SCENARIOS, name, dataclasses.replace(sc.SCENARIOS[name], sizes=("1k", "1M"))
        )


# --- manifest and candidate files --------------------------------------------------------------


def _manifest_doc(fixture_sha: dict[str, dict[str, str]], **changes) -> dict:
    doc = {
        "schema": 1,
        "campaign": "c1",
        "candidate": RECORD,
        **rel.frozen_values(),
        "cells": [{"scenario": "MASK", "size": "1k", "class": "Small", "host": HOST}],
        "fixture_sha256": fixture_sha,
        "subset_references": {},
    }
    return {**doc, **changes}


def _write(path: Path, doc: object) -> Path:
    path.write_text(json.dumps(doc))
    return path


def _digest(directory: Path) -> dict[str, dict[str, str]]:
    return {"1k": {"customers.parquet": fx._sha256(directory / "customers.parquet")}}


# --- a fake verified install -------------------------------------------------------------------


class _FakeInstall(vi.VerifiedInstall):
    """The real `VerifiedInstall` with its four steps replaced: they lay down (or fail to lay
    down) a bundle, so the executable accessors and the containment check are the real ones."""

    made: list[_FakeInstall] = []
    config: dict = {}

    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self.kwargs = {"dist": kwargs["dist"], "target": kwargs["target"]}
        _FakeInstall.made.append(self)

    def candidate(self) -> None:
        self.record = dict(self.config.get("record", RECORD))

    def version_document(self) -> None:
        pass

    def installer_key(self) -> None:
        pass

    def install(self) -> None:
        if self.config.get("fail_install"):
            raise vi.StepFailed("smoke_install_failed")
        bin_dir = self.root / "bin"
        bin_dir.mkdir()
        py_dir = self.root / "home" / "current" / "python" / "bin"
        py_dir.mkdir(parents=True)
        script = self.root / "fake_decoy.py"
        script.write_text(_FAKE.format(**self.config["fake"]))
        launcher = bin_dir / "decoy"
        launcher.write_text(f'#!/bin/sh\nexec {sys.executable} {script} "$@"\n')
        launcher.chmod(0o755)
        python = py_dir / "python3"
        budget = self.config["fake"]["bundle_budget"]
        python.write_text(f'#!/bin/sh\necho \'{{"budget_bytes": {budget}, "cpus": 4}}\'\n')
        python.chmod(0o755)
        for name, link in (("outward_launcher", launcher), ("outward_python", python)):
            if self.config.get(name):  # the real file stays outside; the root holds a link to it
                outside = self.config["outside"] / link.name
                shutil.copyfile(link, outside)
                outside.chmod(0o755)
                link.unlink()
                link.symlink_to(outside)


_FAKE = textwrap.dedent(
    """\
    import hashlib, json, shutil, sys, uuid
    from pathlib import Path
    CANNED = Path({canned!r})
    argv = sys.argv[1:]
    if "validate" in argv:
        sys.exit(0)
    pipeline = Path(argv[argv.index("run") + 1])
    doc = json.loads((CANNED / "result.json").read_text())
    doc["invocation_id"] = str(uuid.uuid4())
    doc["producer"]["cli_version"] = {cli_version!r}
    doc["producer"]["engine_version"] = {engine_version!r}
    doc["config"]["file_sha256"] = "sha256:" + hashlib.sha256(pipeline.read_bytes()).hexdigest()
    Path("result.json").write_text(json.dumps(doc))
    shutil.copytree(CANNED / "out", "out", dirs_exist_ok=True)
    print(json.dumps({{"resources": {{"max_memory_bytes": {run_budget}, "threads": 4,
        "max_memory_source": "auto", "threads_source": "auto"}}}}))
    """
)


@pytest.fixture
def env(tmp_path, canned, fixture_dir, monkeypatch):  # noqa: F811
    """Everything a release run needs; `env.argv()` is a valid command line."""
    monkeypatch.setattr(rel.vi, "VerifiedInstall", _FakeInstall)
    monkeypatch.setattr(socket, "gethostname", lambda: HOST)
    outside = tmp_path / "outside"
    outside.mkdir()
    _FakeInstall.made = []
    _FakeInstall.config = {
        "outside": outside,
        "fake": {
            "canned": str(canned),
            "cli_version": "1.0.0",
            "engine_version": "0.28.22",
            "run_budget": BUDGET,
            "bundle_budget": BUDGET,
        },
    }
    facts = lim.HostFacts("linux", 16 * 2**30 - 2**20, 4, (), "dell-5820-wsl2")
    monkeypatch.setattr(rel._limits, "read_host", lambda platform: facts)
    monkeypatch.setattr(rel._limits, "check_host", lambda cls, f: [])
    paths = {
        "candidate": _write(tmp_path / "candidate.json", RECORD),
        "manifest": _write(tmp_path / "manifest.json", _manifest_doc(_digest(fixture_dir))),
    }

    class Env:
        tmp = tmp_path
        fixture = fixture_dir
        records = tmp_path / "records"
        files = paths

        def argv(
            self, *extra: str, cell: str = "MASK/1k", manifest: Path | None = None,
            host: str | None = HOST,
        ):  # fmt: skip
            args = [
                "--manifest", str(manifest or paths["manifest"]),
                "--dist", str(tmp_path / "dist"),
                "--candidate", str(paths["candidate"]),
                "--pubkey", str(tmp_path / "key.pem"),
                "--target", "linux-x86_64",
                "--cell", cell, "--class", "Small",
                "--records", str(self.records), "--fixtures", str(fixture_dir.parent),
                *extra,
            ]  # fmt: skip
            return args if host is None else [*args, "--host", host]

        def cell_folder(self) -> Path:
            return self.records / "c1" / "MASK" / "1k" / "Small" / HOST

        def set_manifest(self, doc: dict) -> None:
            _write(paths["manifest"], doc)

    return Env()


# --- the Q3 version, identity -------------------------------------------------------------------


def test_the_q3_version_passes_both_readers_and_identity(env, canned, tmp_path):  # noqa: F811
    record = cand.read_candidate(env.files["candidate"])
    assert record["cli_version"] == "1.0.0"
    folder = tmp_path / "inv"
    shutil.copytree(canned, folder)
    doc = json.loads((folder / "result.json").read_text())
    doc["producer"].update(cli_version="1.0.0", engine_version="0.28.22")
    (folder / "result.json").write_text(json.dumps(doc))
    facts = at.read_result(folder / "result.json", folder / "out", ["customers"])
    ok = {"sha256sums_sha256": SUMS, "engine_version": facts["engine_version"]}
    assert cand.identity_matches(record, cli_version=facts["cli_version"], **ok)
    assert not cand.identity_matches(record, cli_version="1.0.1", **ok)


def test_a_result_from_another_cli_version_is_not_measured(env):
    _FakeInstall.config["fake"]["cli_version"] = "1.0.1"
    assert bench_run.main(env.argv()) == 1
    doc = json.loads((env.cell_folder() / "attempt.json").read_text())
    assert (doc["state"], doc["reason"]) == ("not_measured", "guard failed: result_doc")


def test_a_result_from_another_engine_is_not_measured(env):
    _FakeInstall.config["fake"]["engine_version"] = "0.28.5"
    assert bench_run.main(env.argv()) == 1
    doc = json.loads((env.cell_folder() / "attempt.json").read_text())
    assert doc["reason"] == "guard failed: result_doc"


def test_two_candidates_cannot_mix_in_one_campaign(env):
    other = {**RECORD, "sha256sums_sha256": "d" * 64}
    _write(env.files["candidate"], other)
    assert bench_run.main(env.argv()) == 2
    assert _FakeInstall.made == [] and not env.records.exists()


# --- the campaign record ------------------------------------------------------------------------


def test_a_campaign_attempt_records_release_input_and_host(env):
    assert bench_run.main(env.argv()) == 0
    folder = env.cell_folder()
    doc = json.loads((folder / "attempt.json").read_text())
    assert doc["provisional"] is False and doc["state"] == "ok"
    assert doc["release"] == {
        "cli_version": "1.0.0",
        "engine_tag": "v0.28.22",
        "sha256sums_sha256": SUMS,
        "manifest_sha256": hashlib.sha256(env.files["manifest"].read_bytes()).hexdigest(),
    }
    source = env.fixture / "customers.parquet"
    assert doc["input"] == [
        {
            "table": "customers",
            "file": "customers.parquet",
            "rows": ROWS,
            "bytes": source.stat().st_size,
            "sha256": hashlib.sha256(source.read_bytes()).hexdigest(),
        }
    ]
    assert doc["pipeline_sha256"] == sc.pipeline_sha256("MASK")
    assert doc["host"] == {
        "platform": "linux",
        "cpus": 4,
        "mem_bytes": 16 * 2**30 - 2**20,
        "machine_type": "dell-5820-wsl2",
        "model": None,
        "cgroup_unlimited": True,
        "memory_limit_bytes": None,
        "swap_max": None,
        "resolver_budget_bytes": BUDGET,
        "bundle_cpus": 4,
    }
    # The launcher is the one the verified install laid down, never a caller's.
    launcher = (folder / "commands.txt").read_text().split()[0]
    assert launcher == str(_FakeInstall.made[0].root / "bin" / "decoy")
    assert not _FakeInstall.made[0].root.exists()  # the root is gone after the run


def test_a_provisional_record_has_the_same_keys_with_no_release_block(env, canned):  # noqa: F811
    doc = at.run_attempt(
        env.tmp / "p", {"campaign": "x", "scenario": "MASK", "size": "1k", "cls": "Small",
                        "host": HOST}, fixture_dir=env.fixture, scratch=env.tmp / "s" / "a",
        launcher=["x"], commit="c", provisional=True, rows=ROWS, class_failures=["cpus"],
        check=lambda f, c: at.GuardOutcome({}),
    )  # fmt: skip
    assert doc["release"] is None and doc["input"] == []
    assert doc["pipeline_sha256"] == sc.pipeline_sha256("MASK")


# --- refusals before started.json --------------------------------------------------------------


def test_a_cell_not_in_the_manifest_exits_2_with_no_started_json(env):
    assert bench_run.main(env.argv(cell="MASK/1M")) == 2
    assert _FakeInstall.made == [] and not env.records.exists()


def test_a_failed_install_step_exits_2_with_no_started_json(env):
    _FakeInstall.config["fail_install"] = True
    assert bench_run.main(env.argv()) == 2
    assert not env.records.exists()
    assert not _FakeInstall.made[0].root.exists()


def test_a_host_class_failure_refuses_before_started_json(env, monkeypatch):
    monkeypatch.setattr(rel._limits, "check_host", lambda cls, f: ["cpus"])
    assert bench_run.main(env.argv()) == 2
    assert not env.records.exists()


def test_another_bundle_budget_is_not_measured_with_the_class_check_code(env):
    _FakeInstall.config["fake"]["bundle_budget"] = BUDGET + 1
    assert bench_run.main(env.argv()) == 1
    doc = json.loads((env.cell_folder() / "attempt.json").read_text())
    assert (doc["state"], doc["reason"]) == ("not_measured", "class check: max_memory_bytes")


def test_provisional_and_release_share_one_class_check_helper(env, monkeypatch):
    class Called(Exception):
        pass

    def boom(*args):
        raise Called

    monkeypatch.setattr(lim, "class_check", boom)
    with pytest.raises(Called):
        bench_run.main(env.argv())
    with pytest.raises(Called):
        bench_run.main(
            ["--provisional", "--decoy", "x", "--cell", "MASK/1k", "--class", "Small",
             "--records", str(env.records), "--fixtures", str(env.fixture.parent)]
        )  # fmt: skip


def test_a_leftover_install_root_exits_3_after_the_record_is_written(env, monkeypatch):
    monkeypatch.setattr(vi, "_remove_root", lambda root: None)
    assert bench_run.main(env.argv()) == 3
    assert (env.cell_folder() / "attempt.json").is_file()
    left = _FakeInstall.made[0].root
    assert left.is_dir()  # the message says the root is left, so it must really be there
    shutil.rmtree(left)


def test_the_installer_record_is_the_manifest_candidate_before_timing(env):
    # Same CLI and engine versions, other sums: only a record compare can tell them apart.
    _FakeInstall.config["record"] = {**RECORD, "sha256sums_sha256": "d" * 64}
    assert bench_run.main(env.argv()) == 2
    assert _FakeInstall.made and not env.records.exists()


@pytest.mark.parametrize("which", ["outward_launcher", "outward_python"])
def test_an_installed_executable_that_resolves_outside_the_root_is_refused(env, which):
    _FakeInstall.config[which] = True
    assert bench_run.main(env.argv()) == 2
    assert not env.records.exists()


def test_the_installed_executables_come_from_the_install_public_api(env, tmp_path):
    root = tmp_path / "root"
    root.mkdir()
    fake = _FakeInstall(
        dist=tmp_path, candidate_path=tmp_path, pubkey_path=tmp_path, target="t", root=root
    )
    with pytest.raises(vi.StepFailed):  # nothing laid down yet
        fake.launcher()
    fake.install()
    assert fake.launcher() == root / "bin" / "decoy"
    assert fake.bundle_python() == root / "home" / "current" / "python" / "bin" / "python3"
    assert rel.vi.__name__ == "packaging_tools.verified_install"  # the public module
    assert "_verified_install" not in Path(rel.__file__).read_text()


# --- the release host ---------------------------------------------------------------------------


def test_a_host_that_is_not_this_machine_is_refused_before_install(env):
    cells = [{"scenario": "MASK", "size": "1k", "class": "Small", "host": h} for h in (HOST, "h2")]
    env.set_manifest(_manifest_doc(_digest(env.fixture), cells=cells))  # h2 is a listed host
    assert bench_run.main(env.argv(host="h2")) == 2
    assert _FakeInstall.made == [] and not env.records.exists()


def test_the_release_host_defaults_to_this_machine(env):
    assert bench_run.main(env.argv(host=None)) == 0
    assert (env.cell_folder() / "attempt.json").is_file()


# --- disk and fixture path before started.json -------------------------------------------------


def _free_space(monkeypatch, free: dict) -> None:
    """The disk check sees `free["bytes"]`; the output budget is 1,000,000 bytes."""
    monkeypatch.setattr(sc, "disk_budget", lambda scenario, rows: {"fixture": 1, "output": 10**6})
    monkeypatch.setattr(
        fx.os,
        "statvfs",
        lambda path: types.SimpleNamespace(f_bavail=free["bytes"], f_frsize=1),
    )


def test_a_short_output_disk_exits_2_with_no_started_json(env, monkeypatch):
    _free_space(monkeypatch, {"bytes": 10**5})
    assert bench_run.main(env.argv()) == 2
    assert not env.records.exists()


def test_space_lost_during_the_install_exits_2_with_no_started_json(env, monkeypatch):
    free = {"bytes": 2 * 10**6}  # enough before the install, not after
    _free_space(monkeypatch, free)
    real_install = _FakeInstall.install

    def eats_space(self) -> None:
        real_install(self)
        free["bytes"] = 10**5

    monkeypatch.setattr(_FakeInstall, "install", eats_space)
    assert bench_run.main(env.argv()) == 2
    assert not env.records.exists()


def test_a_relative_fixtures_path_is_rendered_absolute(env, monkeypatch):
    seen = []
    real = sc.render_pipeline
    monkeypatch.setattr(
        sc, "render_pipeline", lambda *a, **k: seen.append(k["src"]) or real(*a, **k)
    )
    monkeypatch.chdir(env.fixture.parent.parent)
    relative = env.fixture.parent.relative_to(Path.cwd())
    argv = env.argv()
    argv[argv.index("--fixtures") + 1] = str(relative)
    assert bench_run.main(argv) == 0
    assert seen and all(Path(src).is_absolute() for src in seen)


# --- fixture digests of the campaign -----------------------------------------------------------


def test_a_fixture_whose_digest_differs_from_the_manifest_is_refused(env, capsys):
    env.set_manifest(_manifest_doc({"1k": {"customers.parquet": "0" * 64}}))
    assert bench_run.main(env.argv()) == 2
    assert "fixture differs from its pins" in capsys.readouterr().err
    assert not env.records.exists()


def test_attempt_preflight_refuses_a_digest_that_the_fixture_record_agrees_with(env):
    key = {"campaign": "x", "scenario": "MASK", "size": "1k", "cls": "Small", "host": HOST}
    doc = at.run_attempt(
        env.tmp / "p", key, fixture_dir=env.fixture, scratch=env.tmp / "s" / "a",
        launcher=["x"], commit="c", provisional=False, rows=ROWS,
        check=lambda f, c: at.GuardOutcome({}),
        expected_sha256={"customers.parquet": "0" * 64},
    )  # fmt: skip
    assert (doc["state"], doc["reason"]) == ("refused", "fixture differs from its pins")


def test_expected_digests_are_keyed_by_file_name_not_table(env):
    good = _digest(env.fixture)["1k"]
    root = env.fixture.parent
    assert fx.write_fixture(root, ("customers",), ROWS, expected_sha256=good) == env.fixture
    with pytest.raises(fx.FixtureError):
        fx.write_fixture(
            root, ("customers",), ROWS, expected_sha256={"customers": good["customers.parquet"]}
        )


# --- the manifest ------------------------------------------------------------------------------


def _mutations():
    pins = {**rel.frozen_values()["fixture_pins"], "seed": 1}
    pipelines = {**rel.frozen_values()["pipelines"], "MASK": "0" * 64}
    return {
        "pipeline": {"pipelines": pipelines},
        "pins": {"fixture_pins": pins},
        "checks": {"required_checks": {**rel.frozen_values()["required_checks"], "MASK": []}},
        "classes": {"classes": {}},
        "timed_runs": {"timed_runs": 3},
        "timeout_s": {"timeout_s": 60},
        "extra_field": {"surplus": 1},
        "campaign_path": {"campaign": "../x"},
        "schema": {"schema": 2},
        "schema_true": {"schema": True},
        "pin_dictionary_as_int": {
            "fixture_pins": {**rel.frozen_values()["fixture_pins"], "dictionary": 1}
        },
        "class_is_a_list": {
            "cells": [{"scenario": "MASK", "size": "1k", "class": [], "host": HOST}]
        },
        "bad_candidate": {"candidate": {**RECORD, "cli_version": "1"}},
        "subset_without_reference": {
            "cells": [{"scenario": "SUBSET-MASK", "size": "1M", "class": "Small", "host": HOST}]
        },
        "reference_not_hex": {
            "cells": [{"scenario": "SUBSET-MASK", "size": "1M", "class": "Small", "host": HOST}],
            "subset_references": {"1M": "zz"},
        },
    }


@pytest.mark.parametrize("name", sorted(_mutations()))
def test_a_manifest_that_differs_from_the_frozen_values_is_refused_before_install(env, name):
    env.set_manifest(_manifest_doc(_digest(env.fixture), **_mutations()[name]))
    assert bench_run.main(env.argv()) == 2
    assert _FakeInstall.made == [] and not env.records.exists()


def test_a_subset_cell_with_its_reference_is_read(env):
    doc = _manifest_doc(
        _digest(env.fixture),
        cells=[{"scenario": "SUBSET-MASK", "size": "1M", "class": "Small", "host": HOST}],
        subset_references={"1M": "ab" * 32},
    )
    env.set_manifest(doc)
    manifest = rel.read_manifest(env.files["manifest"])
    assert manifest.subset_references == {"1M": "ab" * 32}


def test_a_duplicate_key_or_bad_json_is_refused(env):
    text = env.files["manifest"].read_text()
    env.files["manifest"].write_text(text[:-1] + ', "campaign": "c2"}')
    with pytest.raises(rel.ManifestRefused):
        rel.read_manifest(env.files["manifest"])
    env.files["manifest"].write_bytes(b"\xff")
    with pytest.raises(rel.ManifestRefused):
        rel.read_manifest(env.files["manifest"])
    assert copy.deepcopy(rel.frozen_values()) == rel.frozen_values()


# --- usage -------------------------------------------------------------------------------------


@pytest.mark.parametrize("extra", [["--decoy", "x"], ["--campaign", "c1"], ["--python", "p"]])
def test_provisional_only_arguments_are_a_usage_error_with_a_manifest(env, extra):
    with pytest.raises(SystemExit) as stop:
        bench_run.main(env.argv(*extra))
    assert stop.value.code == 2 and _FakeInstall.made == []


def test_manifest_and_provisional_are_mutually_exclusive(env):
    with pytest.raises(SystemExit) as stop:
        bench_run.main(env.argv("--provisional"))
    assert stop.value.code == 2


def test_release_arguments_are_a_usage_error_in_provisional_mode(env):
    with pytest.raises(SystemExit) as stop:
        bench_run.main(
            [
                "--provisional",
                "--decoy",
                "x",
                "--dist",
                "d",
                "--cell",
                "MASK/1k",
                "--class",
                "Small",
            ]
        )
    assert stop.value.code == 2


# --- one table-to-file mapping -----------------------------------------------------------------


def test_one_mapping_names_the_fixture_files_for_every_reader(tmp_path, monkeypatch):
    monkeypatch.setattr(fx, "PARQUET_FILES", {"customers": "cust.parquet", "orders": "ord.parquet"})
    folder = fx.write_fixture(tmp_path, ("customers",), ROWS)
    assert (folder / "cust.parquet").is_file() and not (folder / "customers.parquet").exists()
    fx.verify_fixture(folder, fx.fixture_pins(), tables=("customers",), rows=ROWS)
    assert fx.describe_inputs(folder, ("customers",))[0]["file"] == "cust.parquet"
    assert rel.fixture_files() == {"cust.parquet", "ord.parquet"}
    digest = fx._sha256(folder / "cust.parquet")
    wrong = {"customers": digest}
    with pytest.raises(fx.FixtureError):
        fx.verify_fixture(
            folder, fx.fixture_pins(), tables=("customers",), rows=ROWS, expected_sha256=wrong
        )
    fx.verify_fixture(
        folder, fx.fixture_pins(), tables=("customers",), rows=ROWS,
        expected_sha256={"cust.parquet": digest},
    )  # fmt: skip
