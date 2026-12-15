"""AT-R1 to AT-R3 and AT-R6: the SBOM of a release set is the one inside each bundle.

`sign_set` makes no SBOM and runs no SBOM tool. For each opened stage it reads `sbom.cdx.json`,
checks its root, its declared CycloneDX version (1.6) and its inventory (names, versions and package URLs) against the stage's own `dist-info`
records, and copies the checked bytes. Every refusal comes before the key is loaded. The `sbom.sh`
here is a stub that records each call.
"""

from __future__ import annotations

import json
import re
import shutil
from collections.abc import Callable
from pathlib import Path

import pytest
from packaging_tools import candidate
from packaging_tools.verified_install import StepFailed
from tests.conftest import ReleasePins
from tests.unit.release._rel_loader import load_rel
from tests.unit.release._set_fixture import TARGETS, target_dependency
from tests.unit.release._sign_fixture import SITE, Run, build_run, rel_inputs
from tests.unit.release._stage_fixture import write_dist_info

TARGET = TARGETS[0]
SBOM = "sbom.cdx.json"


@pytest.fixture
def run(tmp_path: Path, release_pins: ReleasePins, monkeypatch: pytest.MonkeyPatch) -> Run:
    return build_run(tmp_path, release_pins, monkeypatch)


def _edit_sbom(change: Callable[[dict], object]) -> Callable[[Path], None]:
    """A stage edit that rewrites the SBOM document. The manifest is made after it, so the stage
    stays manifest-consistent and only the inventory is wrong."""

    def edit(stage: Path) -> None:
        document = json.loads((stage / SBOM).read_bytes())
        change(document)
        (stage / SBOM).write_bytes(json.dumps(document).encode("utf-8"))

    return edit


def _refuses_before_the_key(run: Run, code: str, mutate: Callable[[Path], None]) -> None:
    tars = [run.make_stage(TARGET, mutate=mutate), *run.tars[1:3]]
    run.refused(code, stage_tars=tars)
    assert run.key_calls == []
    assert not (run.out / candidate.CANDIDATE_NAME).exists()


def test_the_set_holds_one_sbom_per_target_copied_from_its_bundle(run: Run) -> None:
    out = run.sign()
    listing = candidate.parse_sums((out / "SHA256SUMS").read_text())
    names = set()
    for target in TARGETS:
        name = candidate.sbom_name(run.version, target)
        names.add(name)
        assert (out / name).read_bytes() == run.sboms[target]
        assert {name, name + ".sig", name + ".sshsig", name + ".sha256"} <= set(listing)
    assert len(names) == len(TARGETS)
    assert not (out / f"decoy-{run.version}-sbom.cdx.json").exists()


def test_the_signer_runs_no_sbom_tool(run: Run) -> None:
    run.sign()
    assert run.sbom_calls() == []


def test_the_signer_signs_without_uv(run: Run, monkeypatch: pytest.MonkeyPatch) -> None:
    real = shutil.which
    monkeypatch.setattr(
        rel_inputs.shutil,
        "which",
        lambda name, *a, **k: None if name == "uv" else real(name, *a, **k),
    )
    assert run.sign().is_dir()
    assert run.sbom_calls() == []


@pytest.mark.parametrize(
    "mutate",
    [
        lambda stage: (stage / SBOM).unlink(),
        _edit_sbom(lambda d: d["metadata"]["component"].update(name="other-project")),
        _edit_sbom(lambda d: d["metadata"]["component"].update(version="0.9.0")),
        lambda stage: (stage / SBOM).write_bytes(b"not json"),
        lambda stage: (stage / SBOM).unlink() or (stage / SBOM).symlink_to("payload.txt"),
    ],
    ids=["missing", "wrong-root-name", "wrong-root-version", "not-json", "symlink"],
)
def test_a_stage_without_a_valid_sbom_is_refused_before_the_key(
    run: Run, mutate: Callable[[Path], None]
) -> None:
    _refuses_before_the_key(run, "candidate_sbom_invalid", mutate)


def _no_spec_version(document: dict) -> None:
    del document["specVersion"]


def _spec_version_1_5(document: dict) -> None:
    document["specVersion"] = "1.5"


@pytest.mark.parametrize("change", [_no_spec_version, _spec_version_1_5], ids=["missing", "1.5"])
def test_an_sbom_that_does_not_declare_1_6_is_refused_before_the_key(
    run: Run, change: Callable[[dict], object]
) -> None:
    # Manifest-consistent, right root, right inventory: only the declared version is wrong.
    _refuses_before_the_key(run, "candidate_sbom_invalid", _edit_sbom(change))


def _dependency_version(document: dict) -> None:
    document["components"][0]["version"] = "2.0"


def _drop_dependency(document: dict) -> None:
    document["components"] = []


def _extra_dependency(document: dict) -> None:
    document["components"].append({"type": "library", "name": "extra", "version": "1.0"})


def _duplicate_dependency(document: dict) -> None:
    document["components"].append(dict(document["components"][0]))


@pytest.mark.parametrize(
    "change",
    [
        _dependency_version,
        _drop_dependency,
        _extra_dependency,
        _duplicate_dependency,
        lambda d: d.update(components="not a list"),
        lambda d: d["components"].append("not an object"),
        lambda d: d["components"][0].update(version=7),
        lambda d: d["components"][0].pop("name"),
    ],
    ids=[
        "version",
        "missing",
        "extra",
        "duplicate",
        "not-list",
        "not-object",
        "int-version",
        "no-name",
    ],
)
def test_an_sbom_that_differs_from_the_stage_inventory_is_refused(
    run: Run, change: Callable[[dict], object]
) -> None:
    # The root is right and the manifest matches the changed file: only the inventory is wrong.
    _refuses_before_the_key(run, "candidate_sbom_invalid", _edit_sbom(change))


def _stale_purl_version(document: dict) -> None:
    document["components"][0]["purl"] = document["components"][0]["purl"].replace("@1.0", "@0.9")


def _stale_purl_name(document: dict) -> None:
    document["components"][0]["purl"] = "pkg:pypi/another-package@1.0"


def _no_purl(document: dict) -> None:
    del document["components"][0]["purl"]


def _kelvin_name(document: dict) -> None:
    # U+212A lowercases to "k": after normalization this is the installed name, in a spelling the
    # stage inventory refuses.
    component = document["components"][0]
    component["name"] = component["name"].replace("k", "\u212a", 1)


@pytest.mark.parametrize(
    "change",
    [_stale_purl_version, _stale_purl_name, _no_purl, _kelvin_name],
    ids=["stale-purl-version", "stale-purl-name", "missing-purl", "non-ascii-name"],
)
def test_a_component_that_names_another_package_is_refused_before_the_key(
    run: Run, change: Callable[[dict], object]
) -> None:
    _refuses_before_the_key(run, "candidate_sbom_invalid", _edit_sbom(change))


def test_the_dependency_name_is_compared_after_normalization(run: Run) -> None:
    name, _ = target_dependency(TARGET)
    rename = _edit_sbom(lambda d: d["components"][0].update(name=name.upper().replace("-", "_")))
    tars = [run.make_stage(TARGET, mutate=rename), *run.tars[1:3]]
    assert run.sign(stage_tars=tars).is_dir()


@pytest.mark.parametrize(
    "mutate",
    [
        lambda stage: (stage / "LICENSE.md").unlink(),
        lambda stage: (stage / "NOTICE").unlink(),
        lambda stage: (stage / "NOTICE").write_bytes(b"another notice\n"),
        lambda stage: (
            (stage / "LICENSE.md").unlink() or (stage / "LICENSE.md").symlink_to("NOTICE")
        ),
    ],
    ids=["no-licence", "no-notice", "changed-notice", "licence-symlink"],
)
def test_a_stage_without_the_checkout_legal_files_is_refused_before_the_key(
    run: Run, mutate: Callable[[Path], None]
) -> None:
    _refuses_before_the_key(run, "candidate_bundle_identity", mutate)


def test_a_fault_in_the_last_stage_still_stops_before_the_key(
    run: Run,
) -> None:
    bad = run.make_stage("macos-arm64", mutate=_edit_sbom(_dependency_version))
    run.refused("candidate_sbom_invalid", stage_tars=[*run.tars[:2], bad])
    assert run.key_calls == []


def test_a_dependency_installed_but_not_listed_is_refused(run: Run) -> None:
    # A dependency installed in the stage but absent from its SBOM is the same fault as a missing one.
    def install_extra(stage: Path) -> None:
        record = stage / SITE / "extra-1.0.dist-info"
        record.mkdir()
        (record / "METADATA").write_text("Metadata-Version: 2.1\nName: extra\nVersion: 1.0\n")
        (record / "LICENSE").write_text("licence text\n")

    _refuses_before_the_key(run, "candidate_sbom_invalid", install_extra)


def test_other_shapes_are_refused(run: Run, tmp_path: Path) -> None:
    bash, script = shutil.which("bash"), str(rel_inputs.sbom_script())
    other = tmp_path / "other.sh"
    other.write_text("exit 0\n")
    elsewhere = tmp_path / "elsewhere" / "sbom.sh"
    elsewhere.parent.mkdir()
    elsewhere.write_text("exit 0\n")
    cwd = tmp_path
    refused = [
        ([bash, str(other), "a", "b"], cwd),
        ([bash, str(elsewhere), "a", "b"], cwd),
        ([bash, script, "--validate"], cwd),
        ([bash, script, "a", "b"], None),
        ([bash, script, "--validate", "a"], None),
    ]
    git = shutil.which("git")
    refused += [
        ([git, "rev-parse", "HEAD"], run.root),
        ([git, "status", "--porcelain"], run.root),
        ([git, "rev-parse", "--verify", "HEAD"], tmp_path),
        ([git, "rev-parse", "--verify", "HEAD"], None),
        ([git, "status", "--porcelain", "--untracked-files=all", "--ignored"], run.root),
        ([git, "status", "--porcelain", "--ignored", "--", "x"], run.root),
        ([git, "status", "--porcelain", "--untracked-files=all", "--ignored", "--", "x"], tmp_path),
        (
            [git, "status", "--porcelain", "--untracked-files=all", "--ignored", "--", "-x"],
            run.root,
        ),
    ]
    for argv, where in refused:
        with pytest.raises(StepFailed) as err:
            rel_inputs._run_tool(argv, cwd=where)
        assert err.value.code == "release_tool_refused"
    # The two accepted shapes run the stub and nothing else.
    assert rel_inputs._run_tool([bash, script, "a", "b"], cwd=cwd).returncode == 0


def test_a_git_read_never_takes_the_index_lock(run: Run, monkeypatch: pytest.MonkeyPatch) -> None:
    envs = []
    real = rel_inputs.subprocess.run

    def spy(argv, **kw):
        envs.append(kw["env"])
        return real(argv, **kw)

    monkeypatch.setattr(rel_inputs.subprocess, "run", spy)
    run.refused("candidate_set_incomplete", stage_tars=run.tars[:2])
    reads = [e for e in envs if "GIT_OPTIONAL_LOCKS" in e]
    assert len(reads) == 2 and all(e["GIT_OPTIONAL_LOCKS"] == "0" for e in reads)


@pytest.mark.parametrize(
    ("version", "encoded"),
    [("1!2.0", "1%212.0"), ("2.1.0+cpu", "2.1.0%2Bcpu"), ("1.0", "1.0")],
    ids=["epoch", "local", "plain"],
)
def test_the_expected_purl_percent_encodes_the_version(version: str, encoded: str) -> None:
    # The pinned generator (packageurl-python) quotes the version; "!" and "+" are not kept.
    expected = load_rel("sbom_checks").expected_purl("Widget_X", version)
    assert expected == f"pkg:pypi/widget-x@{encoded}"


def _epoch_pin(document: dict) -> None:
    component = document["components"][0]
    component["version"] = "1!2.0"
    name = re.sub(r"[-_.]+", "-", target_dependency(TARGET)[0]).lower()
    component["purl"] = f"pkg:pypi/{name}@1%212.0"


def _epoch_dist_info(stage: Path) -> None:
    name, version = target_dependency(TARGET)
    shutil.rmtree(stage / SITE / f"{name.replace('-', '_')}-{version}.dist-info")
    write_dist_info(stage / SITE, name, "1!2.0")
    _edit_sbom(_epoch_pin)(stage)


def test_an_sbom_with_the_encoded_purl_of_an_epoch_pin_is_signed(run: Run) -> None:
    tars = [run.make_stage(TARGET, mutate=_epoch_dist_info), *run.tars[1:3]]
    assert run.sign(stage_tars=tars).is_dir()


def test_an_sbom_with_the_raw_purl_of_an_epoch_pin_is_refused(run: Run) -> None:
    def raw(stage: Path) -> None:
        _epoch_dist_info(stage)
        _edit_sbom(
            lambda d: d["components"][0].update(purl=d["components"][0]["purl"].replace("%21", "!"))
        )(stage)

    _refuses_before_the_key(run, "candidate_sbom_invalid", raw)
