"""AT-S1, AT-S2 and AT-RC of the S0a3 plan: `candidate.verify_release_set` is an allowlist.

Every cell breaks one file of a valid signed set and remakes only the layers above it, so the
named fault is the only one left. Keys are throwaway.
"""

from __future__ import annotations

import ast
import json
import os
import subprocess
import sys
import tempfile
import threading
from pathlib import Path

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from packaging_tools import candidate as cand
from packaging_tools import sign_release
from tests.unit.distribution._helpers import INSTALL_SH, needs_ssh_keygen
from tests.unit.release._set_fixture import (
    BASE,
    SetFixture,
    installer_text,
    make_set,
    new_member,
)

from decoy.distribution import manifest as manifest_mod
from decoy.distribution import release_identity
from decoy.distribution import version_document as vd

pytestmark = needs_ssh_keygen

ROOT = Path(__file__).resolve().parents[3]
CHECKED = ("packaging_tools", "scripts/release", "src/decoy/distribution")
NAMES = [
    "SHA256SUMS",
    "candidate.json",
    "candidate.json.sig",
    "candidate.json.sshsig",
    "decoy-1.0.0-linux-aarch64-sbom.cdx.json",
    "decoy-1.0.0-linux-aarch64-sbom.cdx.json.sha256",
    "decoy-1.0.0-linux-aarch64-sbom.cdx.json.sig",
    "decoy-1.0.0-linux-aarch64-sbom.cdx.json.sshsig",
    "decoy-1.0.0-linux-aarch64.tar.gz",
    "decoy-1.0.0-linux-aarch64.tar.gz.sha256",
    "decoy-1.0.0-linux-aarch64.tar.gz.sig",
    "decoy-1.0.0-linux-aarch64.tar.gz.sshsig",
    "decoy-1.0.0-linux-x86_64-sbom.cdx.json",
    "decoy-1.0.0-linux-x86_64-sbom.cdx.json.sha256",
    "decoy-1.0.0-linux-x86_64-sbom.cdx.json.sig",
    "decoy-1.0.0-linux-x86_64-sbom.cdx.json.sshsig",
    "decoy-1.0.0-linux-x86_64.tar.gz",
    "decoy-1.0.0-linux-x86_64.tar.gz.sha256",
    "decoy-1.0.0-linux-x86_64.tar.gz.sig",
    "decoy-1.0.0-linux-x86_64.tar.gz.sshsig",
    "decoy-1.0.0-macos-arm64-sbom.cdx.json",
    "decoy-1.0.0-macos-arm64-sbom.cdx.json.sha256",
    "decoy-1.0.0-macos-arm64-sbom.cdx.json.sig",
    "decoy-1.0.0-macos-arm64-sbom.cdx.json.sshsig",
    "decoy-1.0.0-macos-arm64.tar.gz",
    "decoy-1.0.0-macos-arm64.tar.gz.sha256",
    "decoy-1.0.0-macos-arm64.tar.gz.sig",
    "decoy-1.0.0-macos-arm64.tar.gz.sshsig",
    "install.sh",
    "install.sh.sha256",
    "install.sh.sig",
    "install.sh.sshsig",
    "version.json",
    "version.json.sha256",
    "version.json.sig",
    "version.json.sshsig",
]
X86 = "decoy-1.0.0-linux-x86_64.tar.gz"
ARM = "decoy-1.0.0-linux-aarch64.tar.gz"


@pytest.fixture
def fx(tmp_path, release_pins) -> SetFixture:
    return make_set(tmp_path, release_pins)


def verify(fx: SetFixture) -> frozenset[str]:
    return cand.verify_release_set(fx.dist, expected=fx.expected, artifact_base=fx.base)


def refuses(fx: SetFixture, code: str) -> None:
    with pytest.raises(ValueError) as caught:
        verify(fx)
    assert str(caught.value) == code


def flip(path: Path) -> None:
    data = bytearray(path.read_bytes())
    data[len(data) // 2] ^= 0x01
    path.write_bytes(bytes(data))


def doc_cell(fx: SetFixture, **edits: object) -> None:
    fx.write_document(fx.document(**edits))
    fx.sidecars("version.json")
    fx.refresh("candidate")


# ---------------------------------------------------------------------------------- (a) the set
def test_a_full_set_passes_and_names_are_the_literal_list(fx):
    assert len(NAMES) == 36
    assert sorted(verify(fx)) == NAMES
    expected = cand.expected_release_set("1.0.0", cand.release_targets())
    assert sorted(expected) == NAMES


def test_expected_release_set_opens_no_file(monkeypatch):
    def refuse(*_a, **_k):
        raise AssertionError("opened a file")

    monkeypatch.setattr("builtins.open", refuse)
    monkeypatch.setattr(os, "scandir", refuse)
    assert len(cand.expected_release_set("1.0.0", cand.release_targets())) == 36


# ------------------------------------------------------------------------------ (b) missing files
@pytest.mark.parametrize(
    "name", [f"{X86}.sshsig", f"{X86}.sha256", "candidate.json.sig", "candidate.json.sshsig"]
)
def test_b_a_removed_file_is_a_set_mismatch(fx, name):
    fx.path(name).unlink()
    refuses(fx, "candidate_set_mismatch")


def test_b_a_sshsig_line_missing_from_the_listing(fx):
    lines = fx.path("SHA256SUMS").read_text().splitlines(keepends=True)
    fx.rewrite_sums("".join(ln for ln in lines if not ln.endswith(f"{X86}.sshsig\n")))
    refuses(fx, "candidate_set_mismatch")


# --------------------------------------------------------------------------- (c) invalid sidecars
def test_c_a_sshsig_with_one_changed_byte(fx):
    flip(fx.path(f"{X86}.sshsig"))
    fx.refresh("candidate")
    refuses(fx, "candidate_sidecar_invalid")


def test_c_a_sshsig_from_another_key(fx):
    sign_release.sshsig_file(fx.path(X86), fx.path(f"{X86}.sshsig"), Ed25519PrivateKey.generate())
    fx.refresh("candidate")
    refuses(fx, "candidate_sidecar_invalid")


def test_c_a_sig_from_another_key(fx):
    sign_release.sign_file(fx.path(X86), Ed25519PrivateKey.generate())
    fx.refresh("candidate")
    refuses(fx, "candidate_sidecar_invalid")


def test_c_a_sha256_naming_another_digest(fx):
    fx.path(f"{X86}.sha256").write_text(f"{'0' * 64}  {X86}\n")
    fx.refresh("candidate")
    refuses(fx, "candidate_sidecar_invalid")


def test_c_a_signature_that_is_not_base64_text(fx):
    fx.path("install.sh.sig").write_bytes(b"\xff\xfe")
    fx.refresh("candidate")
    refuses(fx, "candidate_sidecar_invalid")


# ------------------------------------------------------------------------ (d) the directory itself
def test_d_a_bundle_changed_after_the_write(fx):
    flip(fx.path(X86))
    refuses(fx, "candidate_set_mismatch")


@pytest.mark.parametrize("name", ["extra.tar.gz", "notes.txt", "install.ps1", "install.ps1.sig"])
def test_d_an_extra_file(fx, name):
    fx.path(name).write_bytes(b"x")
    refuses(fx, "candidate_set_mismatch")


def test_d_install_ps1_with_all_three_sidecars_signed(fx):
    for suffix in ("", ".sig", ".sshsig", ".sha256"):
        fx.path("install.ps1" + suffix).write_bytes(b"x")
    fx.refresh("candidate")
    refuses(fx, "candidate_set_mismatch")


def test_d_a_listed_file_removed(fx):
    fx.path("install.sh").unlink()
    refuses(fx, "candidate_set_mismatch")


def test_d_an_empty_subdirectory(fx):
    (fx.dist / "sub").mkdir()
    refuses(fx, "candidate_set_mismatch")


def test_d_a_subdirectory_holding_a_listed_name(fx):
    (fx.dist / "sub").mkdir()
    (fx.dist / "sub" / "version.json").write_bytes(fx.path("version.json").read_bytes())
    refuses(fx, "candidate_set_mismatch")


def test_d_a_directory_under_a_listed_name(fx):
    fx.path("install.sh.sig").unlink()
    fx.path("install.sh.sig").mkdir()
    refuses(fx, "candidate_set_mismatch")


def test_d_a_symlink_with_an_expected_name(fx):
    fx.path("install.sh.sig").unlink()
    fx.path("install.sh.sig").symlink_to(fx.path("version.json.sig"))
    refuses(fx, "candidate_set_mismatch")


@pytest.mark.parametrize(
    "fifo", ["candidate.json", "candidate.json.sig", "SHA256SUMS", "notes.txt"]
)
def test_d_a_fifo_is_refused_without_a_read(fx, monkeypatch, fifo):
    path = fx.path(fifo)
    path.unlink(missing_ok=True)
    os.mkfifo(path)
    real_open = open

    def guarded(file, *a, **k):
        if Path(file).name == fifo:
            raise AssertionError(f"opened {fifo}")
        return real_open(file, *a, **k)

    monkeypatch.setattr("builtins.open", guarded)
    outcome: list[object] = []

    def run() -> None:
        try:
            verify(fx)
        except ValueError as exc:
            outcome.append(str(exc))

    worker = threading.Thread(target=run, daemon=True)
    worker.start()
    worker.join(5)
    assert not worker.is_alive(), "the check hung on a FIFO"
    assert outcome == ["candidate_set_mismatch"]


# ------------------------------------------------------------------------------ (e) origin and url
def other_artifacts(fx: SetFixture, rewrite) -> dict:
    artifacts = fx.document()["artifacts"]
    entry = artifacts["linux-x86_64"]
    entry.update(rewrite(entry))
    return artifacts


@pytest.mark.parametrize(
    "rewrite",
    [
        lambda e: {
            "url": "https://github.com/decoy-data/decoy/releases/download/v1.0.0/" + X86,
            "sig": "https://github.com/decoy-data/decoy/releases/download/v1.0.0/" + X86 + ".sig",
        },
        lambda e: {"url": e["url"].replace("dl.example.test", "evil.example.test")},
        lambda e: {"url": e["url"].replace("/v1.0.0/", "/v1.0.0/extra/")},
        lambda e: {"sig": e["url"]},
    ],
    ids=["github", "other-host", "extra-segment", "sig-equals-url"],
)
def test_e_artifact_urls_must_be_the_writers(fx, rewrite):
    doc_cell(fx, artifacts=other_artifacts(fx, rewrite))
    refuses(fx, "candidate_document_invalid")


def test_e_the_valid_sig_values_end_in_tar_gz_sig(fx):
    artifacts = vd.parse_document(fx.path("version.json").read_bytes())["artifacts"]
    assert artifacts["linux-x86_64"]["sig"] == f"{BASE}/v1.0.0/{X86}.sig"


def test_e_a_set_on_the_registered_github_base_passes_until_the_exception_is_withdrawn(
    tmp_path, release_pins, monkeypatch
):
    fx = make_set(tmp_path, release_pins, base=release_identity.ARTIFACT_BASE)
    assert len(cand.verify_release_set(fx.dist, expected=fx.expected)) == 36
    reads: list[Path] = []
    real = cand.read_candidate
    monkeypatch.setattr(cand, "read_candidate", lambda p: reads.append(p) or real(p))
    monkeypatch.setattr(release_identity, "ARTIFACT_HOST_EXCEPTION", None)
    with pytest.raises(ValueError, match=r"^release_identity_mismatch$"):
        cand.verify_release_set(fx.dist, expected=fx.expected)
    assert reads == []


def test_e_a_plain_http_base_is_refused(fx):
    with pytest.raises(ValueError, match=r"^release_identity_mismatch$"):
        cand.verify_release_set(
            fx.dist, expected=fx.expected, artifact_base="http://example.test/x"
        )


# ---------------------------------------------------------------------------------- (f) the writer
@pytest.mark.parametrize(
    "edits",
    [
        {"latest": "0.9.0"},
        {"min_supported": "9.9.9"},
        {"yanked": ["1.0.0"]},
        {"extra_top_level": 1},
    ],
    ids=["latest", "floor", "yanked-v", "extra-key"],
)
def test_f_document_fields_come_from_the_writer(fx, edits):
    doc_cell(fx, **edits)
    refuses(fx, "candidate_document_invalid")


def test_f_a_target_with_no_bundle(fx):
    artifacts = fx.document()["artifacts"]
    artifacts["windows-x86_64"] = dict(artifacts["linux-x86_64"])
    doc_cell(fx, artifacts=artifacts)
    refuses(fx, "candidate_document_invalid")


def test_f_a_target_with_no_artifact(fx):
    artifacts = fx.document()["artifacts"]
    del artifacts["macos-arm64"]
    doc_cell(fx, artifacts=artifacts)
    refuses(fx, "candidate_document_invalid")


def test_f_an_artifact_digest_that_differs(fx):
    artifacts = fx.document()["artifacts"]
    artifacts["linux-x86_64"]["sha256"] = "0" * 64
    doc_cell(fx, artifacts=artifacts)
    refuses(fx, "candidate_document_invalid")


def test_f_pretty_printed_bytes(fx):
    fx.write_document(raw=json.dumps(fx.document(), indent=2, sort_keys=True).encode())
    fx.sidecars("version.json")
    fx.refresh("candidate")
    refuses(fx, "candidate_document_invalid")


def test_f_a_document_that_is_not_json(fx):
    fx.write_document(raw=b"not json")
    fx.sidecars("version.json")
    fx.refresh("candidate")
    refuses(fx, "candidate_document_invalid")


def test_f_the_valid_bytes_are_canonical_and_yanked_with_a_message_passes(tmp_path, release_pins):
    fx = make_set(tmp_path, release_pins, yanked=("0.9.0",), message="old build pulled")
    data = fx.path("version.json").read_bytes()
    assert data == vd.canonical_document_bytes(vd.parse_document(data))
    assert len(verify(fx)) == 36


# -------------------------------------------------------------------------------------- (g) no tool
def test_g_a_missing_ssh_keygen_fails_closed(fx, monkeypatch):
    monkeypatch.setattr(sign_release, "SSH_KEYGEN", "decoy-no-such-tool")
    assert (
        sign_release.sshsig_verify(
            fx.path(X86), fx.path(f"{X86}.sshsig"), fx.pins.main_file.read_text()
        )
        is False
    )
    refuses(fx, "candidate_sidecar_invalid")


# --------------------------------------------------------------------------------- (h) AST guards
def walk_sources() -> dict[str, str]:
    out: dict[str, str] = {}
    for top in CHECKED:
        for path in sorted((ROOT / top).rglob("*.py")):
            out[path.relative_to(ROOT).as_posix()] = path.read_text(encoding="utf-8")
    return out


def sidecar_literals(sources: dict[str, str]) -> list[str]:
    found = []
    for name, text in sources.items():
        for node in ast.walk(ast.parse(text)):
            if isinstance(node, ast.Tuple) and [getattr(e, "value", None) for e in node.elts] == [
                ".sig",
                ".sshsig",
                ".sha256",
            ]:
                found.append(name)
    return found


def gated_subtractions(sources: dict[str, str]) -> list[tuple[str, str]]:
    found: set[tuple[str, str]] = set()

    def visit(node: ast.AST, owner: str, name: str) -> None:
        if isinstance(node, ast.FunctionDef):
            owner = node.name
        if (
            isinstance(node, ast.BinOp)
            and isinstance(node.op, ast.Sub)
            and any(isinstance(n, ast.Name) and n.id == "GATED_TARGETS" for n in ast.walk(node))
        ):
            found.add((name, owner))
        for child in ast.iter_child_nodes(node):
            visit(child, owner, name)

    for name, text in sources.items():
        visit(ast.parse(text), "<module>", name)
    return sorted(found)


def bundle_fstrings(sources: dict[str, str]) -> list[tuple[str, str]]:
    found = []
    for name, text in sources.items():
        tree = ast.parse(text)
        for fn in [n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef)]:
            for node in ast.walk(fn):
                if isinstance(node, ast.JoinedStr):
                    parts = [v.value for v in node.values if isinstance(v, ast.Constant)]
                    first = node.values[0]
                    last = node.values[-1]
                    if (
                        isinstance(first, ast.Constant)
                        and str(first.value).startswith("decoy-")
                        and isinstance(last, ast.Constant)
                        and str(last.value).endswith(".tar.gz")
                        and parts
                    ):
                        found.append((name, fn.name))
    return sorted(set(found))


def test_h_the_sidecar_tuple_is_written_once():
    sources = walk_sources()
    assert sidecar_literals(sources) == ["packaging_tools/candidate.py"]
    seeded = {**sources, "scripts/release/seed.py": 'S = (".sig", ".sshsig", ".sha256")\n'}
    assert len(sidecar_literals(seeded)) == 2


def test_h_gated_targets_are_subtracted_in_one_function():
    sources = walk_sources()
    assert gated_subtractions(sources) == [("packaging_tools/candidate.py", "release_targets")]
    seeded = {**sources, "scripts/release/seed.py": "def f():\n    return a - set(GATED_TARGETS)\n"}
    assert len(gated_subtractions(seeded)) == 2


def checksum_formatters(sources: dict[str, str]) -> list[tuple[str, str]]:
    """Functions that build a two-field checksum line: an f-string of exactly two fields, two
    spaces and a line feed, or a `%` or `.format` template of that shape."""
    found = []
    for name, text in sources.items():
        for fn in [n for n in ast.walk(ast.parse(text)) if isinstance(n, ast.FunctionDef)]:
            for node in ast.walk(fn):
                shape = ""
                if isinstance(node, ast.JoinedStr):
                    kinds = [type(v).__name__ for v in node.values]
                    consts = [v.value for v in node.values if isinstance(v, ast.Constant)]
                    if kinds == ["FormattedValue", "Constant", "FormattedValue", "Constant"]:
                        if consts == ["  ", "\n"]:
                            shape = "{}  {}\n"
                elif isinstance(node, ast.Constant) and isinstance(node.value, str):
                    shape = node.value
                if shape in ("{}  {}\n", "%s  %s\n"):
                    found.append((name, fn.name))
    return sorted(set(found))


def test_the_checksum_line_has_one_formatter():
    digest = "0123456789abcdef" * 4
    want = digest.encode() + b"  decoy.tar.gz\n"
    assert manifest_mod.checksum_line(digest, "decoy.tar.gz") == want
    assert checksum_formatters(walk_sources()) == [
        ("src/decoy/distribution/manifest.py", "checksum_line")
    ]
    seeded = {"packaging_tools/seed.py": 'def f(d, n):\n    return f"{d}  {n}\\n"\n'}
    assert len(checksum_formatters({**walk_sources(), **seeded})) == 2


def test_a_sidecar_and_its_listing_line_equal_the_formatter(fx):
    line = manifest_mod.checksum_line(manifest_mod.sha256_file(fx.path(X86)), X86)
    assert fx.path(f"{X86}.sha256").read_bytes() == line
    assert line in fx.path("SHA256SUMS").read_bytes()


def test_h_the_bundle_name_formula_is_written_once():
    sources = walk_sources()
    assert bundle_fstrings(sources) == [("src/decoy/distribution/targets.py", "bundle_name")]
    seed = 'def g(v, t):\n    return f"decoy-{v}-{t}.tar.gz"\n'
    assert len(bundle_fstrings({**sources, "scripts/release/seed.py": seed})) == 2


def test_h_the_walk_reaches_all_three_roots_and_sees_a_seed_in_the_distribution_package():
    sources = walk_sources()
    for root in CHECKED:
        assert any(name.startswith(root + "/") for name in sources)
    seed = 'def g(v, t):\n    return f"decoy-{v}-{t}.tar.gz"\n'
    seeded = {**sources, "src/decoy/distribution/seed.py": seed}
    assert len(bundle_fstrings(seeded)) == 2


def test_h_the_literals_and_the_smoke_platforms():
    from decoy.distribution import targets

    assert targets.bundle_name("1.0.0", "linux-x86_64") == "decoy-1.0.0-linux-x86_64.tar.gz"
    import importlib.util

    spec = importlib.util.spec_from_file_location(
        "record_smoke_h", ROOT / "scripts" / "release" / "record_smoke.py"
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    assert module.PLATFORMS == cand.release_targets()


# --------------------------------------------------------------------------------------- (i) listed
@pytest.mark.parametrize(
    "name",
    [
        X86,
        "install.sh",
        "install.ps1",
        "version.json",
        cand.sbom_name("1.0.0", "linux-x86_64"),
        f"{X86}.sig",
        f"{X86}.sshsig",
        f"{X86}.sha256",
        "version.json.sshsig",
    ],
)
def test_i_listed_accepts_a_primary_and_each_sidecar(name):
    assert cand.listed(name)


@pytest.mark.parametrize(
    "name",
    [f"{X86}.sig.sig", "notes.txt", "candidate.json", "candidate.json.sig", "SHA256SUMS", "x.sig"],
)
def test_i_listed_refuses_everything_else(name):
    assert not cand.listed(name)


# ------------------------------------------------------------------------------ (j) SHA256SUMS text
def good_lines(fx: SetFixture) -> list[str]:
    return fx.path("SHA256SUMS").read_text().splitlines(keepends=True)


def bad_sums(fx: SetFixture) -> dict[str, str]:
    lines = good_lines(fx)
    first = lines[0]
    digest, name = first.rstrip("\n").split("  ")
    return {
        "repeated": "".join(lines) + first,
        "dotdot": "".join(lines[1:]) + f"{digest}  ../x\n",
        "slash": "".join(lines[1:]) + f"{digest}  a/x\n",
        "short-digest": f"{digest[:63]}  {name}\n" + "".join(lines[1:]),
        "long-digest": f"{digest}0  {name}\n" + "".join(lines[1:]),
        "uppercase": f"{digest.upper()}  {name}\n" + "".join(lines[1:]),
        "crlf": "".join(lines).replace("\n", "\r\n"),
        "no-final-newline": "".join(lines).rstrip("\n"),
        "other-order": "".join(reversed(lines)),
    }


@pytest.mark.parametrize(
    "cell",
    ["repeated", "dotdot", "slash", "short-digest", "long-digest", "uppercase", "crlf"],
)
def test_j_a_bad_listing_is_refused_by_the_verifier_and_the_parser(fx, cell):
    text = bad_sums(fx)[cell]
    with pytest.raises(ValueError, match=r"^sha256sums_malformed$"):
        cand.parse_sums(text)
    fx.rewrite_sums(text)
    refuses(fx, "candidate_set_mismatch")


@pytest.mark.parametrize("cell", ["no-final-newline", "other-order"])
def test_j_a_listing_that_is_not_the_writers_bytes(fx, cell):
    fx.rewrite_sums(bad_sums(fx)[cell])
    refuses(fx, "candidate_set_mismatch")


# --------------------------------------------------------------------------------- (k) bundle names
@pytest.mark.parametrize(
    "name",
    [
        "foo.tar.gz",
        "decoy-0.9.0-linux-x86_64.tar.gz",
        "decoy-1.0.0-plan9-x86_64.tar.gz",
        "decoy-1.0.0-windows-x86_64.tar.gz",
    ],
)
def test_k_a_bundle_name_outside_the_release_targets(fx, name):
    fx.add_signed(name)
    refuses(fx, "candidate_set_mismatch")


@pytest.mark.parametrize("count", [1, 2])
def test_k_fewer_bundles_than_release_targets(tmp_path, release_pins, count):
    short = make_set(
        tmp_path, release_pins, targets=("linux-x86_64", "linux-aarch64", "macos-arm64")[:count]
    )
    refuses(short, "candidate_set_mismatch")


# ------------------------------------------------------------------------------ (l) candidate sigs
def test_l_engine_commit_changed_with_every_other_file_untouched(fx, monkeypatch):
    path = fx.path("candidate.json")
    record = json.loads(path.read_text())
    record["engine_commit"] = "c" * 40
    path.write_text(json.dumps(record, sort_keys=True, indent=2) + "\n")
    self_not_read(monkeypatch)
    refuses(fx, "candidate_sidecar_invalid")


def test_l_the_record_with_other_whitespace(fx, monkeypatch):
    path = fx.path("candidate.json")
    path.write_text(json.dumps(json.loads(path.read_text()), sort_keys=True))
    self_not_read(monkeypatch)
    refuses(fx, "candidate_sidecar_invalid")


def test_l_a_candidate_sig_from_another_key(fx, monkeypatch):
    sign_release.sign_file(fx.path("candidate.json"), Ed25519PrivateKey.generate())
    self_not_read(monkeypatch)
    refuses(fx, "candidate_sidecar_invalid")


def test_l_a_candidate_sshsig_from_another_key(fx, monkeypatch):
    other = Ed25519PrivateKey.generate()
    sign_release.sshsig_file(fx.path("candidate.json"), fx.path("candidate.json.sshsig"), other)
    self_not_read(monkeypatch)
    refuses(fx, "candidate_sidecar_invalid")


def self_not_read(monkeypatch) -> None:
    """The record is not read before both signatures over it hold."""
    monkeypatch.setattr(cand, "read_candidate", lambda p: pytest.fail("record read first"))


def test_l_the_candidate_signatures_are_not_listed():
    assert not cand.listed("candidate.json.sig")


# ------------------------------------------------------------------------------------ (m) wrong slot
def test_m_two_bundles_swapped_under_each_others_names(fx):
    a, b = fx.path(X86).read_bytes(), fx.path(ARM).read_bytes()
    fx.path(X86).write_bytes(b)
    fx.path(ARM).write_bytes(a)
    fx.refresh("primaries")
    refuses(fx, "candidate_bundle_identity")


def test_m_a_signed_manifest_naming_another_version(fx):
    fx.make_bundle("linux-x86_64", declared_version="0.9.0")
    fx.refresh("primaries")
    refuses(fx, "candidate_bundle_identity")


def test_m_an_in_archive_manifest_signature_from_another_key(fx):
    fx.make_bundle("linux-x86_64", manifest_key=Ed25519PrivateKey.generate())
    fx.refresh("primaries")
    refuses(fx, "candidate_bundle_identity")


def edit_members(fx: SetFixture, edit) -> None:
    top = fx.top("linux-x86_64")
    fx.edit_bundle("linux-x86_64", lambda members: edit(top, members))


def test_m_two_manifest_members(fx):
    def edit(top, members):
        manifest = next(m for m in members if m[0].name == f"{top}/manifest.json")
        return [*members, new_member(manifest[0].name, manifest[1])]

    edit_members(fx, edit)
    refuses(fx, "candidate_bundle_identity")


def test_m_a_listed_file_the_archive_lacks(fx):
    edit_members(fx, lambda top, ms: [m for m in ms if m[0].name != f"{top}/payload.txt"])
    refuses(fx, "candidate_bundle_identity")


def test_m_a_payload_file_with_other_bytes(fx):
    def edit(top, members):
        return [(m[0], b"changed\n") if m[0].name == f"{top}/payload.txt" else m for m in members]

    edit_members(fx, edit)
    refuses(fx, "candidate_bundle_identity")


def test_m_a_file_the_manifest_does_not_list(fx):
    edit_members(fx, lambda top, ms: [*ms, new_member(f"{top}/extra.txt", b"x")])
    refuses(fx, "candidate_bundle_identity")


def test_m_a_member_path_that_climbs_out(fx):
    edit_members(fx, lambda top, ms: [*ms, new_member(f"{top}/../x", b"x")])
    refuses(fx, "candidate_bundle_identity")


def test_m_a_bundle_that_is_not_an_archive(fx):
    fx.path(X86).write_bytes(b"not a tarball")
    fx.refresh("primaries")
    refuses(fx, "candidate_bundle_identity")


def test_m_no_extraction_directory_is_left(fx, tmp_path, monkeypatch):
    scratch = tmp_path / "scratch"
    scratch.mkdir()
    monkeypatch.setattr(tempfile, "tempdir", str(scratch))
    verify(fx)
    assert list(scratch.iterdir()) == []
    fx.make_bundle("linux-x86_64", declared_version="0.9.0")
    fx.refresh("primaries")
    refuses(fx, "candidate_bundle_identity")
    assert list(scratch.iterdir()) == []


# ------------------------------------------------------------------------------------- (n) dispatch
def test_n_every_kind_has_a_check_and_a_name():
    assert set(cand._CHECKS) == set(cand.Kind)
    kinds = {r.kind for r in cand.expected_release_set("1.0.0", cand.release_targets()).values()}
    assert kinds == set(cand.Kind)


def test_n_a_kind_without_a_check_does_not_pass(fx, monkeypatch):
    monkeypatch.delitem(cand._CHECKS, cand.Kind.SBOM)
    with pytest.raises(KeyError):
        verify(fx)


# ------------------------------------------------------------------------------------ SBOM and kinds
def test_an_sbom_that_is_not_cyclonedx(fx):
    fx.replace(fx.sbom_of(fx.targets[0]), json.dumps({"bomFormat": "SPDX"}))
    refuses(fx, "candidate_sbom_invalid")


# ------------------------------------------------------------------------------------------- AT-S2
def installer_cell(fx: SetFixture, text: str) -> None:
    fx.replace("install.sh", text)
    refuses(fx, "candidate_installer_key")


def test_installer_key_mismatch_refused(fx):
    other = Ed25519PrivateKey.generate()
    right = installer_text(fx.key)
    installer_cell(fx, installer_text(other))
    installer_cell(fx, INSTALL_SH.read_text())
    installer_cell(fx, right + "\nPINNED_PUBKEY=''\n")
    installer_cell(fx, right + "\nPINNED_SSH_PUBKEY=''\n")
    installer_cell(fx, installer_text(fx.key, other))


def test_a_signed_crlf_installer_is_refused(fx):
    text = installer_text(fx.key)
    fx.replace("install.sh", text.replace("\n", "\r\n").encode())
    refuses(fx, "candidate_installer_key")


@pytest.mark.parametrize("which", ["same", "placeholder", "other", "two-blocks", "none"])
def test_installer_pin_matches(fx, which):
    pem = fx.pins.main_file.read_text()
    other = Ed25519PrivateKey.generate()
    from tests.conftest import public_pem

    cases = {
        "same": (f"x\nPINNED='{pem}'\n", True),
        "placeholder": (INSTALL_SH.read_text(), False),
        "other": (f"PINNED='{public_pem(other)}'", False),
        "two-blocks": (f"A='{pem}'\nB='{public_pem(other)}'", False),
        "none": ("no key here", False),
    }
    text, want = cases[which]
    assert sign_release.installer_pin_matches(text, pem) is want


def test_the_pem_block_pattern_is_defined_once():
    found = []
    for path in sorted((ROOT / "packaging_tools").rglob("*.py")):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.Assign) and any(
                isinstance(t, ast.Name) and t.id == "_PEM_BLOCK" for t in node.targets
            ):
                found.append(path.name)
    assert found == ["sign_release.py"]


# -------------------------------------------------------------------------------------------- AT-RC
def record(version: str) -> dict[str, str]:
    return {
        "schema": cand.SCHEMA,
        "cli_version": version,
        "cli_sha": "a" * 40,
        "engine_tag": "v0.28.15",
        "engine_commit": "b" * 40,
        "sha256sums_sha256": "c" * 64,
    }


@pytest.mark.parametrize("version", ["1.0.0rc1", "1.0.0", "1.0.0-beta.1"])
def test_rc_grammar_accepts(version):
    assert cand.check_candidate(record(version))["cli_version"] == version


@pytest.mark.parametrize("version", ["1.0.0rc", "1.0rc1", "1.0.0rc1\n"])
def test_rc_grammar_refuses(version):
    with pytest.raises(ValueError, match=r"^candidate_field_type$"):
        cand.check_candidate(record(version))


def test_the_tool_check_runs_in_a_subprocess_import_order():
    # The verifier imports `sign_release` inside functions, so any import order works.
    for order in (
        "sign_release, candidate, build_bundle, _verified_install",
        "candidate, sign_release, _verified_install, build_bundle",
        "build_bundle, _verified_install, candidate, sign_release",
    ):
        code = f"from packaging_tools import {order}"
        run = subprocess.run(
            [sys.executable, "-c", code],
            cwd=ROOT,
            env={**os.environ, "PYTHONPATH": str(ROOT)},
            capture_output=True,
            text=True,
            check=False,
        )
        assert run.returncode == 0, run.stderr
