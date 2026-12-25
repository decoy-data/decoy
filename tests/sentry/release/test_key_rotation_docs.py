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


def test_no_step_pauses_a_schedule_that_does_not_exist() -> None:
    text = RUNBOOK.read_text(encoding="utf-8")
    assert "RELEASE_RESIGN_PAUSED" not in text and "weekly" not in text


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


def step_digests(text: str) -> list[tuple[str, int, str]]:
    """(section, step number, sha256) in document order. Trailing blanks are ignored, but line
    breaks are kept: two shell commands joined onto one line must change the digest."""
    found: list[tuple[str, int, str]] = []
    for heading in ("Ceremony", "Recovery release"):
        for number, body in steps(section(text, heading)).items():
            flat = "\n".join(line.rstrip() for line in body.strip().splitlines())
            found.append((heading, number, hashlib.sha256(flat.encode("utf-8")).hexdigest()))
    return found


# A digest change is the review trigger: re-check AT-UK3-1 C2-V1, C3-V1 and C4-V1 (the freeze,
# the queue check, the 11 a, 11 b, 11 c order, publish only in step 13 and the key cleanup) against the new text, then update the digest.
STEP_DIGESTS: list[tuple[str, int, str]] = [
    ("Ceremony", 1, "94cbbd835cb1dc728b0c7beb96ebe1cd1280dd85527fbefc8a6777479ec16ed5"),
    ("Ceremony", 2, "0aa6d178a3d93e4603583524c9420c954a28b7f48e561a81d427f88191ea0eff"),
    ("Ceremony", 3, "271424fb9e409b5a53750344cf819b66091f2a22bd88de6520addf18add5ad0c"),
    ("Ceremony", 4, "16bd3451ecf008f605d029ad21252d03a1d9dcc8eee1a5fea7a7b45757a04422"),
    ("Ceremony", 5, "5b462f113792613f8b167b170d8be56e3a47d7a620635eb5a2871b9d0e0e727e"),
    ("Ceremony", 6, "676f36ada23737b270869b9b642ea0c82c00a57611d2d316d982e9814de4073a"),
    ("Ceremony", 7, "7a689e06b0746d120cb3cbbfd5b8c8950ac5c90bc35de5d80ef1718fa18c87c9"),
    ("Ceremony", 8, "6537f880311a82357cb17b7bb1cfa84a2a04c62528b0a6cb4c7482109af9b5c4"),
    ("Ceremony", 9, "d0f80f3fc437497369d7387e738b7829dbf65fd4b09388194482c8989842ff0f"),
    ("Ceremony", 10, "f0c79939137248ab410ce356192e98e55a1875c74b3c8abc1b87f673e7a0af81"),
    ("Ceremony", 11, "e69634a1c0f81c981b6bf5d4cda02534cbf582953e4d82515bfeb6c42881c17e"),
    ("Ceremony", 12, "beffcd8fb645040c348c168462c4e42bd9178e1e77382adf4bd3e4c8238962c2"),
    ("Ceremony", 13, "612913b61cb39c2f9a3eb9719a372e829bc6a2f3f0e3f2a86e35c63ed187bb67"),
    ("Ceremony", 14, "6354af55df975a6f1d22a509e1f9c5bd1b68bf32ee2668068d094564a01055b9"),
    ("Recovery release", 1, "14d9613e0a2fc66b791d270e6e892f6c83b72dba6e9e03c577dbb98b6db0af75"),
    ("Recovery release", 2, "417f2699b832b20bfa88228482eac3605ca01e441d05a9c8835148acec555cdc"),
    ("Recovery release", 3, "da357e704213ae223bb6327b2af2ea3b59b4f998d8cf4bb3c267223fb78271cc"),
    ("Recovery release", 4, "a378e093da4bdbd71dd51954a91a79d3863612c5f532f0a98fb4f398f7150f62"),
    ("Recovery release", 5, "77f9576f8513cf6a9191776b3375b01326ca202ef709dd342533b5ccf74ea5d9"),
    ("Recovery release", 6, "0a905ed32d1e4b2f04b69694718baa2a8cb33812f7d47a075db601423bb82ac2"),
    ("Recovery release", 7, "a08b4531a704fd60930ae3292f97e5dfa98f7f6dd6b5bfbd4398c3122e8ba946"),
    ("Recovery release", 8, "e1396128b9e31c303be1d97bc895a8f5c9f2f9463102c8fcd79e0afa361c1674"),
]


def test_step_text_matches_the_reviewed_digests(runbook: str) -> None:
    assert step_digests(runbook) == STEP_DIGESTS


def _replace_once(text: str, old: str, new: str) -> str:
    assert old in text, old
    return text.replace(old, new, 1)


def _swap(text: str, first: str, second: str) -> str:
    """Swap two exact passages."""
    assert first in text and second in text
    return text.replace(first, "\0", 1).replace(second, first, 1).replace("\0", second, 1)


def _swap_steps(text: str, heading: str, first: int, second: int) -> str:
    """Move whole steps, number included, so the order in the file changes but the set of
    (number, text) pairs does not. An order-insensitive check would accept this."""
    st = steps(section(text, heading))
    return _swap(text, f"{first}. {st[first]}", f"{second}. {st[second]}")


def _mutations(text: str) -> dict[str, str]:
    st = steps(section(text, "Ceremony"))
    s11b = re.search(r"    b\. CLI: merge.*?(?=    c\. CLI:)", st[11], re.S)
    s11c = re.search(r"    c\. CLI: run.*", st[11], re.S)
    assert s11b and s11c
    no_dispatch = "   a. Start no `publish`, `resign` or `rollback` dispatch until step 13.\n"
    delete14 = "14. Delete `~/decoy-ceremony/K2.key` from the workstation"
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
            "12. Dispatch `publish`, approve `sign-doc` and `publish`. All six checks must pass:",
        ),
        "dispatch freeze dropped": _replace_once(text, no_dispatch, ""),
        "K2.key delete dropped": _replace_once(text, delete14, "14. Stop at the workstation"),
        "prior digest dropped": _replace_once(text, "Add `rotation_prior_sha256`", "Add nothing"),
        "floor dropped": _replace_once(
            text, "Set `min_supported` to the version", "Note the version"
        ),
        "K3.key delete dropped": _replace_once(text, k3_sentence, ""),
        "recovery step 3 commands joined": _replace_once(
            text,
            "release_backup_key.pub.pem > ~/decoy-ceremony/B.pub\ncp ",
            "release_backup_key.pub.pem > ~/decoy-ceremony/B.pub cp ",
        ),
        "recovery steps 6 and 7 swapped": _swap_steps(text, "Recovery release", 6, 7),
        "limit 50 without status": _replace_once(text, check, "--limit 50"),
    }


def test_seeded_runbook_drift_changes_a_digest(runbook: str) -> None:
    for name, mutated in _mutations(runbook).items():
        assert mutated != runbook, name
        assert step_digests(mutated) != STEP_DIGESTS, name


def test_a_removed_or_renumbered_step_changes_the_digests(runbook: str) -> None:
    body = section(runbook, "Ceremony")
    assert step_digests(runbook.replace(body, body.replace("\n14. Delete", "\n15. Delete"))) != (
        STEP_DIGESTS
    )


def test_equals_tilde_spelling_of_a_key_path_turns_it_red() -> None:
    assert outside_repo(SIGNER + "keygen --out=~/decoy-ceremony/K2.key")
    assert outside_repo(SIGNER + "keygen --out=K2.key")
    ok = SIGNER + "keygen --out ~/decoy-ceremony/K2.key --pub ~/decoy-ceremony/K2.pub"
    assert not outside_repo(ok)
