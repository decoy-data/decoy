"""AT-UK3-1: the key rotation runbook stays true to the signer and the repository.

Every `python -m packaging_tools.sign_release` line in the runbook must parse with the real
argument parser, key files must go to absolute paths outside the checkout, and the sections the
plan names must exist.
"""

from __future__ import annotations

import argparse
import hashlib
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
    # argparse takes `--out=~/x` literally, so the shell never expands the tilde and the file
    # lands in a directory named `~` under the current one, which is the checkout.
    bad = [tok for tok in shlex.split(line) if re.match(r"^--[a-z-]+=~", tok)]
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


def step_digests(text: str) -> dict[tuple[str, int], str]:
    """sha256 of each step's text, whitespace collapsed, by (section, number)."""
    found: dict[tuple[str, int], str] = {}
    for heading in ("Ceremony", "Recovery release"):
        for number, body in steps(section(text, heading)).items():
            flat = " ".join(body.split())
            found[(heading, number)] = hashlib.sha256(flat.encode("utf-8")).hexdigest()
    return found


# A digest change is the review trigger: re-check AT-UK3-1 C2-V1, C3-V1 and C4-V1 (the freeze,
# the pause and the queue check, the 11 a, 11 b, 11 c order, publish only in step 13, the resume
# and the key cleanup) against the new text, then update the digest.
STEP_DIGESTS: dict[tuple[str, int], str] = {
    ("Ceremony", 1): ("f505a4444afa2fdf6973ea9403cbec8cfa442ca8c1f4f9153affc85d648bc992"),
    ("Ceremony", 2): ("375870796c9e7bcb25e57bf49adff561663603b0f11881f5953c6f16683b31f6"),
    ("Ceremony", 3): ("aef83c9e83d8573291cec999433cebb28c48636d9a1f1283cbcc38e461c5bede"),
    ("Ceremony", 4): ("21f7d2c107bd89b59dcf1a1f063e31f79a7c031c4fc5b7ad5463de7fe538a362"),
    ("Ceremony", 5): ("7ed37fc40d783f5cacb6d878df506d0be510def5e8aa39c39d76ea330e1e9994"),
    ("Ceremony", 6): ("bf81f8c1390ae875ed677a017ad953d464202a52455165ccf2afb868e6e9de94"),
    ("Ceremony", 7): ("c974b135e16cfd10c14fc302c0b5d4a754c7fb32d415d66211f4afb60b438a30"),
    ("Ceremony", 8): ("ace34aafc041bb24cad0dab3b21b8ca1a88bea86405269d80474eb3f0bb57521"),
    ("Ceremony", 9): ("6c2190721b737f3a478277cff27437e4297d871c855772ad08647f1603601b0e"),
    ("Ceremony", 10): ("4929b640f7d9608fe581031f71c6818b5331ceb4704e8f8ee9b75e770103bb9c"),
    ("Ceremony", 11): ("f9c3fe3c4d9c62ff65877d1810f9f699479af917871b062a71e9ebe659b721ba"),
    ("Ceremony", 12): ("772e57be36b11e5d1b2dd38ae62859e261c18cf95d6b272993ea6baad0246a69"),
    ("Ceremony", 13): ("dc47ee409d1390bcd1bbc8eb4ace5bf4fd7e41bb51481f6ebdfe9e4f8b879d6f"),
    ("Ceremony", 14): ("792efaa6587e369663daec295f339768ab0be07f6eb2f81286bfcf99d3fadb92"),
    ("Recovery release", 1): ("14d9613e0a2fc66b791d270e6e892f6c83b72dba6e9e03c577dbb98b6db0af75"),
    ("Recovery release", 2): ("4a5d080db13485a1df788615418bb88ec3d826ad94fc493f309830fea322aca8"),
    ("Recovery release", 3): ("bb5fd02cbc62d8b1fa7935f3fc4e40fe56c0d8fb7b55051efe76e1d0cfb06bc5"),
    ("Recovery release", 4): ("334845e965ef5cacc572185bc6355cde747b27a14ebf8c6fb3eb45f3d83c04f3"),
    ("Recovery release", 5): ("687a6d27012238e77a0f5e006769c4cc8d4c014c5c16f111365205e1708831a1"),
    ("Recovery release", 6): ("2176ca0e822de26a9912b1280ff72b8b2a3b10416e9a5efbf68f8f44799ec3f6"),
    ("Recovery release", 7): ("8269b6d4b3313407d7d80cbb92f000b580454d0193694a3e453fb109c2aa8977"),
    ("Recovery release", 8): ("1a724572a6518d6aaf1bac71bb33ddb91da9aae11a656d33214f67c8e6e14dba"),
}


def test_step_text_matches_the_reviewed_digests(runbook: str) -> None:
    assert step_digests(runbook) == STEP_DIGESTS


def _replace_once(text: str, old: str, new: str) -> str:
    assert old in text, old
    return text.replace(old, new, 1)


def _swap(text: str, first: str, second: str) -> str:
    """Swap two exact passages."""
    assert first in text and second in text
    return text.replace(first, "\0", 1).replace(second, first, 1).replace("\0", second, 1)


def _mutations(text: str) -> dict[str, str]:
    st = steps(section(text, "Ceremony"))
    s11b = re.search(r"    b\. CLI: merge.*?(?=    c\. CLI:)", st[11], re.S)
    s11c = re.search(r"    c\. CLI: run.*", st[11], re.S)
    assert s11b and s11c
    pause = "   a. Pause the schedule:\n      `gh variable set RELEASE_RESIGN_PAUSED --body true --repo <CLI repo>`\n"
    delete14 = "    `gh variable delete RELEASE_RESIGN_PAUSED --repo <CLI repo>`.\n"
    k3_sentence = "Delete\n   `~/decoy-ceremony/K3.key` from the workstation, if the verify steps did not already. "
    check = "--status $s --limit 1000"
    return {
        "no approval at all": _replace_once(
            text,
            "approve no `native-release`\n   deployment of the `sign-doc` or `publish` job.",
            "approve no `native-release` deployment at all.",
        ),
        "11 b and 11 c swapped": _swap(text, s11b.group(0), s11c.group(0)),
        "publish moved to step 12": _replace_once(
            _replace_once(
                text,
                "13. Lift the freeze. Dispatch `publish`",
                "13. Lift the freeze.",
            ),
            "12. All six checks must pass:",
            "12. Dispatch `publish`, approve `sign-doc` and `publish` and publish the retained set. All six checks must pass:",
        ),
        "pause dropped": _replace_once(text, pause, ""),
        "step 14 resume dropped": _replace_once(text, delete14, ""),
        "K3.key delete dropped": _replace_once(text, k3_sentence, ""),
        "limit 50 without status": _replace_once(text, check, "--limit 50"),
    }


def test_seeded_runbook_drift_changes_a_digest(runbook: str) -> None:
    for name, mutated in _mutations(runbook).items():
        assert mutated != runbook, name
        assert step_digests(mutated) != STEP_DIGESTS, name


def test_a_removed_or_renumbered_step_changes_the_digests(runbook: str) -> None:
    body = section(runbook, "Ceremony")
    assert step_digests(runbook.replace(body, body.replace("\n14. Turn", "\n15. Turn"))) != (
        STEP_DIGESTS
    )


def test_equals_tilde_spelling_of_a_key_path_turns_it_red() -> None:
    assert outside_repo(SIGNER + "keygen --out=~/decoy-ceremony/K2.key")
    assert outside_repo(SIGNER + "keygen --out=K2.key")
    ok = SIGNER + "keygen --out ~/decoy-ceremony/K2.key --pub ~/decoy-ceremony/K2.pub"
    assert not outside_repo(ok)
