"""AT-UK3-1: the key rotation runbook stays true to the signer and the repository.

Every `python -m packaging_tools.sign_release` line in the runbook must parse with the real
argument parser, key files must go to absolute paths outside the checkout, and the sections the
plan names must exist.
"""

from __future__ import annotations

import argparse
import re
import shlex
from pathlib import Path

import pytest
from packaging_tools import sign_release

ROOT = Path(__file__).resolve().parents[3]
RUNBOOK = ROOT / "docs" / "distribution" / "key-rotation.md"
PATH_FLAGS = ("--out", "--pub", "--key", "--backup-key-file")
SIGNER = "python -m packaging_tools.sign_release "


class _Parsed(Exception):
    def __init__(self, ns: argparse.Namespace) -> None:
        super().__init__()
        self.ns = ns


def signer_lines(text: str) -> list[str]:
    return [ln.strip() for ln in text.splitlines() if ln.strip().startswith(SIGNER)]


def parse(line: str) -> argparse.Namespace | None:
    """Run the real parser on one runbook line, without running the command."""
    argv = shlex.split(line.removeprefix(SIGNER))
    real = argparse.ArgumentParser.parse_args

    def capture(self: argparse.ArgumentParser, args=None, namespace=None):  # type: ignore[no-untyped-def]
        raise _Parsed(real(self, args, namespace))

    argparse.ArgumentParser.parse_args = capture  # type: ignore[method-assign]
    try:
        try:
            sign_release.main(argv)
        except _Parsed as done:
            return done.ns
        except SystemExit:
            return None
        return None
    finally:
        argparse.ArgumentParser.parse_args = real  # type: ignore[method-assign]


def parses(line: str) -> bool:
    return parse(line) is not None


def outside_repo(line: str) -> list[str]:
    """Parsed path values that are not absolute paths outside the repository. Reading the parsed
    namespace covers every spelling (`--out K`, `--out=K`, a unique prefix)."""
    ns = parse(line)
    if ns is None:
        return [line]
    bad = []
    for dest in ("out", "pub", "key", "backup_key_file"):
        value = getattr(ns, dest, None)
        if value is None:
            continue
        path = Path(value).expanduser()
        if not path.is_absolute() or path.is_relative_to(ROOT):
            bad.append(value)
    return bad


def gitignore_ok(text: str) -> bool:
    lines = text.splitlines()
    return "*.key" in lines and "*.enc" in lines


def section(text: str, heading: str) -> str:
    m = re.search(rf"^## {re.escape(heading)}\n(.*?)(?=^## |\Z)", text, re.S | re.M)
    assert m, heading
    return m.group(1)


def steps(body: str) -> dict[int, str]:
    """The numbered top-level steps of a section, by number."""
    parts = re.split(r"^(\d+)\. ", body, flags=re.M)
    return {int(n): text for n, text in zip(parts[1::2], parts[2::2], strict=True)}


OPEN_STATUSES = ("queued", "waiting", "pending", "requested", "in_progress")


def ceremony_problems(text: str) -> list[str]:
    """Ordering and freeze rules of the Ceremony and Recovery release sections."""
    bad: list[str] = []
    body = section(text, "Ceremony")
    st = steps(body)
    one, eleven, twelve, thirteen, fourteen = (st.get(n, "") for n in (1, 11, 12, 13, 14))
    if "RELEASE_RESIGN_PAUSED --body true" not in one:
        bad.append("step 1 does not pause resign")
    if "--status" not in one or not all(x in one for x in OPEN_STATUSES):
        bad.append("step 1 queue check lacks --status and the five open statuses")
    if "--limit 50" in one:
        bad.append("step 1 queue check reads only the newest runs")
    if "sign-doc" not in one or "publish" not in one:
        bad.append("step 1 does not freeze sign-doc and publish")
    tag = eleven.find("native-v")
    pin = eleven.find("release_inputs.toml")
    cli = eleven.find("next `v*` tag")
    if not (0 <= tag < pin < cli):
        bad.append("step 11 order is not companion tag, pin, CLI tag")
    if "step 1 d check" not in eleven or eleven.find("step 1 d check") > cli:
        bad.append("step 11 c does not run the queue check before the CLI tag")
    if "Dispatch `publish`" in "".join(st.get(n, "") for n in range(1, 13)):
        bad.append("a publish dispatch comes before step 13")
    if "Dispatch `publish`" not in thirteen or not twelve:
        bad.append("publish is not in step 13 after step 12")
    if "gh variable delete RELEASE_RESIGN_PAUSED" not in fourteen:
        bad.append("step 14 does not resume resign")
    if "gh variable delete" in "".join(st.get(n, "") for n in range(2, 14)).replace(
        "delete `RELEASE_RESIGN_PAUSED`", ""
    ):
        bad.append("resign is resumed before step 14")
    if "K2.key" not in fourteen or "Delete" not in fourteen:
        bad.append("step 14 does not delete K2.key")
    if "base64" not in st.get(12, "") or "Decode" not in st.get(12, ""):
        bad.append("step 12 d does not decode key_rotation before the compare")
    rec = section(text, "Recovery release")
    if "gh variable delete RELEASE_RESIGN_PAUSED" not in rec or "K3.key" not in rec:
        bad.append("recovery does not resume resign and delete K3.key")
    if rec.find("Publish.") > rec.find("gh variable delete"):
        bad.append("recovery resumes resign before publishing")
    return bad


@pytest.fixture(scope="module")
def runbook() -> str:
    return RUNBOOK.read_text(encoding="utf-8")


def test_status_and_sections(runbook: str) -> None:
    assert "Status: current" in runbook
    for heading in ("Ceremony", "Stop and resume", "Lost or leaked keys", "Recovery release"):
        assert section(runbook, heading).strip()


def test_ceremony_has_fourteen_numbered_steps(runbook: str) -> None:
    steps = re.findall(r"^(\d+)\. ", section(runbook, "Ceremony"), re.M)
    assert [int(s) for s in steps] == list(range(1, 15))


def test_stop_and_resume_has_six_rows(runbook: str) -> None:
    rows = [r for r in section(runbook, "Stop and resume").splitlines() if r.startswith("| ")]
    assert len(rows) - 1 == 6


def test_every_signer_line_parses(runbook: str) -> None:
    lines = signer_lines(runbook)
    assert len(lines) >= 7
    assert [ln for ln in lines if not parses(ln)] == []


def test_a_flag_the_parser_lacks_turns_it_red() -> None:
    assert not parses(SIGNER + "rotation --no-such-flag 1")


def test_key_paths_are_outside_the_repository(runbook: str) -> None:
    assert [ln for ln in signer_lines(runbook) if outside_repo(ln)] == []


def test_a_path_inside_the_repository_turns_it_red() -> None:
    assert outside_repo(SIGNER + "keygen --out K2.key")


def test_gitignore_holds_key_patterns() -> None:
    assert gitignore_ok((ROOT / ".gitignore").read_text(encoding="utf-8"))
    assert not gitignore_ok("*.enc\n")


def test_editable_install_check_before_first_signer_command(runbook: str) -> None:
    for heading in ("Ceremony", "Recovery release"):
        body = section(runbook, heading)
        first = body.index(SIGNER)
        head = body[:first]
        assert "pip install -e ." in head and "print(d.__file__)" in head


def test_contract_docs_carry_the_rotation_rules() -> None:
    contract = (ROOT / "docs/distribution/version-endpoint-contract.md").read_text("utf-8")
    for needle in (
        "key_rotation",
        "opaque",
        "cli-key-rotation/v1",
        "upgrade_format_unknown",
        "key_rotation_v2",
    ):
        assert needle in contract
    assert "--replace" in (ROOT / "docs/install.md").read_text("utf-8")
    frozen = (ROOT / "docs/release/frozen-surfaces.md").read_text("utf-8")
    for needle in ("key_rotation", "cli-key-rotation/v1", "key_epoch", "revoked_keys", "D12"):
        assert needle in frozen
    assert "check-keys" in (ROOT / "docs/release/release-readiness.md").read_text("utf-8")


def test_ceremony_order_and_freeze(runbook: str) -> None:
    assert ceremony_problems(runbook) == []


@pytest.mark.parametrize(
    ("old", "new"),
    [
        ("gh variable set RELEASE_RESIGN_PAUSED --body true", "gh variable list"),
        (
            "gh variable delete RELEASE_RESIGN_PAUSED --repo <CLI repo>`.\n    Delete",
            "true`.\n    Delete",
        ),
        ("--status $s --limit 1000", "--limit 50"),
        ("run the step 1 d check again", "run a check again"),
        ("11. Sign the candidate set", "11. Dispatch `publish` first. Sign the candidate set"),
        ("Decode it, and the decoded", "The"),
    ],
)
def test_seeded_runbook_drift_turns_it_red(runbook: str, old: str, new: str) -> None:
    assert old in runbook
    assert ceremony_problems(runbook.replace(old, new, 1))


def test_cli_tag_before_the_companion_pin_turns_it_red(runbook: str) -> None:
    body = section(runbook, "Ceremony")
    swapped = body.replace("release_inputs.toml", "XX", 1)
    assert ceremony_problems(runbook.replace(body, swapped))


def test_recovery_without_cleanup_turns_it_red(runbook: str) -> None:
    rec = section(runbook, "Recovery release")
    stripped = rec.replace("gh variable delete RELEASE_RESIGN_PAUSED", "gh variable list")
    assert ceremony_problems(runbook.replace(rec, stripped))


def test_equals_spelling_of_a_key_path_turns_it_red() -> None:
    assert outside_repo(SIGNER + "keygen --out=K2.key")
    assert not outside_repo(SIGNER + "keygen --out=~/decoy-ceremony/K2.key")
