"""AT-W4 (S0a1 cells): the release input pins, the hashed release locks and the `release-locks` gate.

The three interpreters are `[[binary_tool]]` entries, the third-party wheels of each target come
from a hashed lock in packaging_tools/locks, and a hosted job that downloads or installs from one
must do it with hashes and wheels only. The route-per-job check for `release.yml` is in
`tests/sentry/release/workflow/test_release_routes.py`.
"""

from __future__ import annotations

import copy
import re
import shutil
import tomllib
from pathlib import Path

import pytest
from tests.sentry._ci_lock_scan import (
    ROOT,
    load_policy,
    policy_findings,
    release_lock_findings,
    scan_workflow,
)

POLICY = load_policy()
INPUTS = tomllib.loads((ROOT / "packaging_tools" / "release_inputs.toml").read_text("utf-8"))
TARGETS = {
    "linux_x86_64": "x86_64-unknown-linux-gnu",
    "linux_aarch64": "aarch64-unknown-linux-gnu",
    "macos_arm64": "aarch64-apple-darwin",
}
LOCKS = "packaging_tools/locks"
FETCH = 'python scripts/dev/fetch_ci_binary.py python-linux-x86_64 --extract-to "$RUNNER_TEMP/py"'
GOOD = (
    "python -m pip download --require-hashes --only-binary=:all: --no-deps "
    f"-d wheelhouse --platform manylinux_2_28_x86_64 --python-version 3.12 -r {LOCKS}/runtime-linux-x86_64.lock"
)


# Not a job of the real `release.yml`: the scanner takes the first route that matches.
JOB = "synthetic"


def _release_policy() -> dict:
    policy = copy.deepcopy(POLICY)
    policy["route"].append(
        {"workflow": "release.yml", "job": JOB, "gates": ["tool-binary", "release-locks"]}
    )
    return policy


def _scan(*steps: str) -> list[str]:
    wf = {"jobs": {JOB: {"steps": [{"run": s} for s in steps]}}}
    return scan_workflow(wf, policy=_release_policy(), name="release.yml")


def _has(found: list[str], text: str) -> bool:
    return any(text in f for f in found)


def test_three_interpreters_are_registered_with_the_pinned_python_version() -> None:
    tools = {t["name"]: t for t in POLICY["binary_tool"]}
    version = INPUTS["python"]
    assert re.fullmatch(r"3\.\d+\.\d+", version)
    for key, triple in TARGETS.items():
        entry = tools[f"python-{key.replace('_', '-', 1)}"]
        assert entry["member"] == "python/", "a tree entry"
        assert f"cpython-{version}+" in entry["url"] and triple in entry["url"]
        assert entry["url"].startswith("https://github.com/astral-sh/python-build-standalone/")
        assert entry["url"].endswith("install_only.tar.gz")
        assert entry["version"] == version and entry["reason"].strip()
    assert policy_findings(POLICY) == []


def test_every_release_lock_is_registered_on_disk_and_hashed() -> None:
    assert release_lock_findings(ROOT, POLICY) == []
    for key in TARGETS:
        path = POLICY["locks"][f"release_{key}"]
        assert path == f"{LOCKS}/runtime-{key.replace('_', '-', 1)}.lock"
    assert POLICY["locks"]["release_build"] == f"{LOCKS}/build.lock"


def test_a_target_lock_is_for_its_platform_and_leaves_out_our_own_packages() -> None:
    for key, triple in TARGETS.items():
        text = (ROOT / POLICY["locks"][f"release_{key}"]).read_text("utf-8")
        assert f"--python-platform {triple}" in "\n".join(text.splitlines()[:3])
        assert f"--python-version {INPUTS['python'].rsplit('.', 1)[0]}" in "\n".join(
            text.splitlines()[:3]
        )
        names = {m.lower() for m in re.findall(r"(?m)^([A-Za-z0-9_.-]+)==", text)}
        assert not names & {"decoy-engine", "decoy-cli", "decoy-engine-native"}
        assert {"typer", "duckdb"} <= names


def test_the_build_lock_pins_the_build_tools_the_ci_already_uses() -> None:
    text = (ROOT / POLICY["locks"]["release_build"]).read_text("utf-8")
    assert re.search(r"(?m)^build==1\.2\.2 ", text) or re.search(r"(?m)^build==1\.2\.2$", text)
    assert re.search(r"(?m)^hatchling==", text)
    assert "build==1.2.2" in (ROOT / ".github/workflows/ci.yml").read_text("utf-8")
    pyproject = tomllib.loads((ROOT / "pyproject.toml").read_text("utf-8"))
    assert pyproject["build-system"]["requires"] == ["hatchling>=1.29.0"]
    script = (ROOT / "scripts/dev/lock.sh").read_text("utf-8")
    assert "hatchling>=1.29.0" in script and "build==1.2.2" in script


def test_lock_sh_writes_and_checks_every_release_lock() -> None:
    script = (ROOT / "scripts/dev/lock.sh").read_text("utf-8")
    body = re.search(r"compile_release\(\) \{(.*?)\n\}", script, re.S)
    code = re.sub(r"#[^\n]*", "", body.group(1) if body else "")
    for flag in (
        "--generate-hashes",
        "--no-build",
        "--no-emit-package decoy-engine",
        "--python-version",
    ):
        assert flag in code, flag
    assert "release_inputs.toml" in script, "the python minor comes from the one input file"
    for key, triple in TARGETS.items():
        lock = f"{LOCKS}/runtime-{key.replace('_', '-', 1)}.lock"
        assert lock in script and triple in script, key
        assert f"check_one {lock}" in script.replace('"', ""), f"--check covers {lock}"
    assert f"{LOCKS}/build.lock" in script


def test_the_release_locks_gate_accepts_the_registered_download_and_install() -> None:
    assert _scan(FETCH, GOOD) == []
    build = f"pip install --require-hashes --only-binary :all: --no-deps -r {LOCKS}/build.lock"
    assert _scan(FETCH, build) == []


@pytest.mark.parametrize(
    ("label", "run", "expected"),
    [
        ("no hashes", GOOD.replace("--require-hashes ", ""), "--require-hashes"),
        ("sdists allowed", GOOD.replace("--only-binary=:all: ", ""), "--only-binary :all:"),
        ("only-binary other", GOOD.replace(":all:", ":none:"), "--only-binary :all:"),
        ("no-binary", GOOD + " --no-binary :all:", "--no-binary"),
        ("deps resolved", GOOD.replace("--no-deps ", ""), "--no-deps"),
        ("other lock", GOOD.replace("runtime-linux-x86_64.lock", "other.lock"), "unregistered"),
        ("a bare package", GOOD + " requests==2.0", "positional"),
        ("a constraint", GOOD + " -c requirements-dev.lock", "constraint"),
        ("an index", GOOD + " --index-url https://x/simple", "index override"),
        ("no lock", GOOD.split(" -r ")[0], "exactly one registered release lock"),
        ("two locks", GOOD + f" -r {LOCKS}/runtime-macos-arm64.lock", "exactly one registered"),
    ],
)
def test_seeded_download_bypasses_are_found(label: str, run: str, expected: str) -> None:
    assert _has(_scan(FETCH, run), expected), label


def test_the_download_gate_counts_toward_the_route_order() -> None:
    assert _has(_scan(GOOD, FETCH), "out of the registered order")
    policy = _release_policy()
    wf = {"jobs": {JOB: {"steps": [{"run": FETCH}, {"run": "pytest"}]}}}
    found = scan_workflow(wf, policy=policy, name="release.yml")
    assert _has(found, "before release-locks")


def _tree_with_locks(tmp_path: Path) -> Path:
    shutil.copytree(ROOT / LOCKS, tmp_path / LOCKS)
    return tmp_path


@pytest.mark.parametrize(
    ("label", "edit", "expected"),
    [
        (
            "an unhashed pin",
            lambda t: re.sub(r"(?m)^(\S+==\S+) \\\n(\s+--hash=\S+( \\)?\n)+", r"\1\n", t, count=1),
            "has no hash",
        ),
        ("an unpinned line", lambda t: t + "\nrequests>=2\n", "not an exact pin"),
        ("a git source", lambda t: t + "\ndecoy-engine @ git+https://x/y@z\n", "decoy-engine"),
        (
            "our own wheel",
            lambda t: t + "\ndecoy-cli==1.0.0 \\\n    --hash=sha256:" + "0" * 64 + "\n",
            "decoy-cli",
        ),
    ],
)
def test_a_damaged_release_lock_is_found(tmp_path: Path, label: str, edit, expected: str) -> None:
    root = _tree_with_locks(tmp_path)
    path = root / POLICY["locks"]["release_linux_x86_64"]
    path.write_text(edit(path.read_text("utf-8")), "utf-8")
    assert any(expected in f for f in release_lock_findings(root, POLICY)), label


def test_a_registered_lock_that_is_missing_or_unregistered_is_found(tmp_path: Path) -> None:
    root = _tree_with_locks(tmp_path)
    (root / POLICY["locks"]["release_macos_arm64"]).unlink()
    assert any("missing" in f for f in release_lock_findings(root, POLICY))
    stray = root / LOCKS / "extra.lock"
    stray.write_text("x==1 --hash=sha256:" + "0" * 64 + "\n")
    assert any("not registered" in f for f in release_lock_findings(root, POLICY))


# Lock shapes the check must accept or refuse.
BUILD = f"pip install --require-hashes --only-binary :all: --no-deps -r {LOCKS}/build.lock"
RUNTIME = BUILD.replace("build.lock", "runtime-linux-x86_64.lock")


def test_a_runtime_lock_install_is_accepted_like_the_build_lock() -> None:
    for key in ("release_linux_x86_64", "release_linux_aarch64", "release_macos_arm64"):
        assert (
            _scan(FETCH, BUILD.replace("packaging_tools/locks/build.lock", POLICY["locks"][key]))
            == []
        ), key


@pytest.mark.parametrize(
    "run",
    [
        "pip -q download -d wheelhouse requests",
        "python -m pip --quiet download -d wheelhouse requests",
        "pip --retries 2 download -d wheelhouse requests==1.0",
    ],
)
def test_a_pip_global_option_does_not_hide_an_unpinned_download(run: str) -> None:
    found = _scan(FETCH, GOOD, run)
    assert _has(found, "exactly one registered release lock") or _has(found, "positional"), found


@pytest.mark.parametrize(
    ("label", "run"),
    [
        ("download dry run", GOOD + " --dry-run"),
        ("install dry run", BUILD + " --dry-run"),
    ],
)
def test_a_dry_run_earns_no_gate_credit(label: str, run: str) -> None:
    assert _has(_scan(FETCH, run), "--dry-run"), label


@pytest.mark.parametrize("run", [GOOD, BUILD, RUNTIME])
def test_continue_on_error_on_the_gate_step_is_found(run: str) -> None:
    wf = {"jobs": {JOB: {"steps": [{"run": FETCH}, {"run": run, "continue-on-error": True}]}}}
    found = scan_workflow(wf, policy=_release_policy(), name="release.yml")
    assert _has(found, "continue-on-error"), found


@pytest.mark.parametrize(
    ("label", "edit", "expected"),
    [
        (
            "a wildcard version",
            lambda t: re.sub(r"(?m)^(\S+)==\S+ \\", r"\1==1.* \\", t, count=1),
            "not an exact pin",
        ),
        (
            "a truncated digest",
            lambda t: re.sub(r"--hash=sha256:[0-9a-f]{64}", "--hash=sha256:abc123", t, count=1),
            "full sha256",
        ),
        (
            "a non-sha256 hash",
            lambda t: re.sub(r"--hash=sha256:", "--hash=md5:", t, count=1),
            "full sha256",
        ),
    ],
)
def test_a_malformed_pin_or_digest_is_found(
    tmp_path: Path, label: str, edit, expected: str
) -> None:
    root = _tree_with_locks(tmp_path)
    path = root / POLICY["locks"]["release_linux_x86_64"]
    path.write_text(edit(path.read_text("utf-8")), "utf-8")
    assert any(expected in f for f in release_lock_findings(root, POLICY)), label


# Allowlist the command shape, no credit under masking, parse locks like pip.
@pytest.mark.parametrize(
    "run",
    [
        GOOD.replace("download", "--default-timeout 60 download"),
        GOOD.replace("download", "--resume-retries 3 download"),
        GOOD.replace("download", "-q download"),
        GOOD + " --extra-index-url https://x/simple",
        GOOD + " || true",
        GOOD + " ; echo done",
        GOOD + " && true",
        BUILD.replace("install", "--default-timeout 60 install"),
        BUILD + " --upgrade",
    ],
)
def test_a_release_lock_command_outside_the_allowed_shapes_earns_no_credit(run: str) -> None:
    found = _scan(FETCH, run, "pytest")
    assert _has(found, "allowed pip command shapes") or _has(found, "exactly one allowed"), found
    assert _has(found, "before release-locks"), "no gate credit"


def test_an_unpinned_download_with_a_valued_global_option_is_found() -> None:
    for run in (
        "pip --default-timeout 60 download -d wheelhouse requests",
        "pip --resume-retries 3 download -d wheelhouse requests",
    ):
        assert _has(_scan(FETCH, GOOD, run), "allowed pip command shapes"), run


@pytest.mark.parametrize("run", [GOOD, BUILD, RUNTIME])
def test_job_level_continue_on_error_or_if_on_the_gate_job_is_found(run: str) -> None:
    for key, value in (("continue-on-error", True), ("continue-on-error", "${{ x }}"), ("if", "x")):
        wf = {"jobs": {JOB: {key: value, "steps": [{"run": FETCH}, {"run": run}]}}}
        found = scan_workflow(wf, policy=_release_policy(), name="release.yml")
        assert _has(found, "the job that supplies release-locks"), (key, found)


def test_a_step_if_or_a_truthy_string_continue_on_error_on_the_gate_step_is_found() -> None:
    for extra in ({"if": "always()"}, {"continue-on-error": "${{ matrix.x }}"}):
        wf = {"jobs": {JOB: {"steps": [{"run": FETCH}, {"run": GOOD, **extra}]}}}
        found = scan_workflow(wf, policy=_release_policy(), name="release.yml")
        assert _has(found, "the step that supplies release-locks"), extra


def test_a_two_command_gate_step_is_found() -> None:
    assert _has(_scan(FETCH, GOOD + "\necho ok"), "exactly one allowed command")


@pytest.mark.parametrize(
    ("label", "edit", "expected"),
    [
        (
            "an invalid version",
            lambda t: t.replace("build==1.2.2", "build==1..2"),
            "not an exact pin",
        ),
        (
            "a dropped continuation backslash",
            lambda t: re.sub(r"(?m)^(\S+==\S+) \\\n", r"\1\n", t, count=1),
            "option line",
        ),
        (
            "a range beside the pin",
            lambda t: t.replace("build==1.2.2", "build==1.2.2,>=1", 1),
            "not an exact pin",
        ),
        ("a loose option line", lambda t: t + "\n--index-url https://x/simple\n", "option line"),
    ],
)
def test_a_lock_is_read_the_way_pip_reads_it(
    tmp_path: Path, label: str, edit, expected: str
) -> None:
    root = _tree_with_locks(tmp_path)
    path = root / POLICY["locks"]["release_build"]
    path.write_text(edit(path.read_text("utf-8")), "utf-8")
    assert any(expected in f for f in release_lock_findings(root, POLICY)), label


def test_a_hash_must_sit_on_the_same_logical_requirement(tmp_path: Path) -> None:
    root = _tree_with_locks(tmp_path)
    path = root / POLICY["locks"]["release_build"]
    text = path.read_text("utf-8")
    text = text.replace("build==1.2.2 \\\n", "build==1.2.2\n", 1)
    path.write_text(text, "utf-8")
    assert any("build" in f and "no hash" in f for f in release_lock_findings(root, POLICY))
