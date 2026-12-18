"""AT-I2: the release identity is defined once, and every checked copy equals it.

`decoy.distribution.release_identity` holds the repos, site origin and artifact base. This sentry
keeps these things true:

1. Every `github.com/<owner>/<repo>` in the release inputs (the `[project.urls]` table, the
   engine line of `requirements-dev.lock`, both shell installers, the two Python installer
   modules, and the release input and workflow files once they exist) names one of the three
   identity repos. Third-party tool URLs live in `ci/install-policy.toml`, which is not scanned.
2. `installer.DEFAULT_BUNDLE_BASE` equals `ARTIFACT_BASE`, and both shell installer literals
   equal it. `version_document.DEFAULT_URL` equals `SITE_ORIGIN + "/cli/version.json"`.
3. No Python module under `src/`, `scripts/` or `packaging_tools/` other than `release_identity`
   spells an identity string or assigns an identity name (AST).
4. A file named in (1) that does not exist yet is listed in `PENDING` with its owning slice;
   any other missing file fails. When a pending file lands, delete its row.

5. The signer principal in `install.sh` (`SSH_IDENTITY`) equals `SIGNING_PRINCIPAL`.

6. The six docs files in `DOCS_FILES` never spell the old host, the contract doc spells the signing
   principal and the site origin from `release_identity`, and every `docs/schemas/*.schema.json`
   has an `$id` equal to the repo blob URL of its own path (AT-C7).

Findings name a path and a rule, never the matched text. The old org name is spelled in two
pieces so this file does not hold it.
"""

from __future__ import annotations

import ast
import json
import re
import sys
from collections.abc import Mapping
from pathlib import Path

import pytest
from tests.release_pins import PLACEHOLDER_PEM, PLACEHOLDER_SIGNER

from decoy.distribution import installer, release_identity, version_document

if sys.version_info >= (3, 11):
    import tomllib
else:
    import tomli as tomllib

ROOT = Path(__file__).resolve().parents[3]
IDENTITY_MODULE = "src/decoy/distribution/release_identity.py"
OLD_ORG = "louis" + "keep"

REPOS = frozenset(
    {
        release_identity.CLI_REPO,
        release_identity.ENGINE_REPO,
        release_identity.WEB_REPO,
        release_identity.NER_MODEL_REPO,
    }
)
# Host case-insensitive, an optional trailing dot, and `/` (URL) or `:` (scp-style git) before the
# owner. Owner and repo compare exactly against REPOS.
_REPO_URL = re.compile(
    r"github\.com\.?[/:]([A-Za-z0-9_.-]+)/([A-Za-z0-9_-]+(?:\.[A-Za-z0-9_-]+)*)", re.IGNORECASE
)
# Release inputs scanned as whole files. A file that does not exist yet is named in PENDING with
# the slice that creates it; any other missing file fails.
SCANNED = (
    "requirements-dev.lock",
    "packaging_tools/install/install.sh",
    "packaging_tools/install/install.ps1",
    "src/decoy/distribution/installer.py",
    "src/decoy/distribution/version_document.py",
    "packaging_tools/release_inputs.toml",
    ".github/workflows/release.yml",
    # ci.yml names no engine URL since the certified-profile job was retired; it stays scanned.
    ".github/workflows/ci.yml",
    # Existing consumers of the engine repo URL: the dev lock profile and the drift-canary install.
    "scripts/dev/lock_version.sh",
    ".github/workflows/release-smoke.yml",
)
CONSUMERS = SCANNED[-2:]
PENDING = {
    ".github/workflows/release.yml": "S0a4",
}
IDENTITY_NAMES = frozenset(
    {
        "CLI_REPO",
        "ENGINE_REPO",
        "WEB_REPO",
        "NER_MODEL_REPO",
        "SITE_ORIGIN",
        "SIGNING_PRINCIPAL",
        "ARTIFACT_BASE",
        "ARTIFACT_HOST_EXCEPTION",
        "WEB_COMMIT_IDENTITY",
    }
)
# Docs that name the release host or the signer. The old host is refused in every one of them.
DOCS_FILES = (
    "README.md",
    "docs/install.md",
    "packaging_tools/README.md",
    "docs/distribution/version-endpoint-contract.md",
    "TRADEMARKS.md",
    "docs/schemas/decoy-error-v1.schema.json",
)
CONTRACT_DOC = "docs/distribution/version-endpoint-contract.md"
OLD_HOST = "decoy" + ".dev"
SCHEMA_ID_BASE = f"https://github.com/{release_identity.CLI_REPO}/blob/main/"
CODE_ROOTS = ("src", "scripts", "packaging_tools")


def repo_findings(path: str, text: str) -> list[str]:
    out: list[str] = []
    for owner, repo in _REPO_URL.findall(text):
        if repo.endswith(".git"):
            repo = repo[:-4]
        if f"{owner}/{repo}" not in REPOS:
            out.append(f"{path}: a github.com repo outside the three identity repos")
    return out


def project_urls_text() -> str:
    urls = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]["urls"]
    return "\n".join(urls.values())


def scanned_texts(root: Path = ROOT) -> dict[str, str]:
    out = {"pyproject.toml [project.urls]": project_urls_text()}
    for rel in SCANNED:
        if (root / rel).is_file():
            out[rel] = (root / rel).read_text(encoding="utf-8")
        else:
            assert rel in PENDING, f"{rel} is scanned but missing and not in PENDING"
    return out


def _forbidden_string(value: str) -> bool:
    return (
        value in REPOS
        or value == release_identity.SITE_ORIGIN
        or value == release_identity.SIGNING_PRINCIPAL
        or value == version_document.DEFAULT_URL
        or value.startswith(release_identity.ARTIFACT_BASE)
    )


def definition_findings(sources: Mapping[str, str]) -> list[str]:
    """A string equal to an identity value, or an assignment to an identity name, outside the module."""
    out: list[str] = []
    for path, source in sorted(sources.items()):
        if path == IDENTITY_MODULE:
            continue
        for node in ast.walk(ast.parse(source)):
            if isinstance(node, ast.Constant) and isinstance(node.value, str):
                if _forbidden_string(node.value):
                    out.append(f"{path}:{node.lineno}: an identity string outside release_identity")
            targets: list[ast.expr] = []
            if isinstance(node, ast.Assign):
                targets = list(node.targets)
            elif isinstance(node, (ast.AnnAssign, ast.AugAssign)):
                targets = [node.target]
            for target in targets:
                if isinstance(target, ast.Name) and target.id in IDENTITY_NAMES:
                    out.append(f"{path}:{node.lineno}: a second definition of an identity name")
    return out


def code_sources(root: Path = ROOT) -> dict[str, str]:
    return {
        p.relative_to(root).as_posix(): p.read_text(encoding="utf-8")
        for base in CODE_ROOTS
        for p in sorted((root / base).rglob("*.py"))
    }


def _shell_text(root: Path) -> dict[str, str]:
    return {
        name: (root / "packaging_tools/install" / name).read_text(encoding="utf-8")
        for name in ("install.sh", "install.ps1")
    }


def _one(pattern: str, text: str) -> str:
    match = re.search(pattern, text, re.MULTILINE)
    assert match, "installer assignment line not found"
    return match.group(1)


def shell_literals(root: Path = ROOT) -> dict[str, str]:
    """The bundle base each shell installer assigns, read from its assignment line."""
    text = _shell_text(root)
    return {
        "install.sh": _one(r'^DEFAULT_BUNDLE_BASE="([^"]*)"$', text["install.sh"]),
        "install.ps1": _one(r'^\$BundleBase = .*else \{ "([^"]*)" \}$', text["install.ps1"]),
    }


def shell_version_urls(root: Path = ROOT) -> dict[str, str]:
    """The version URL each shell installer assigns, read from its assignment line."""
    text = _shell_text(root)
    return {
        "install.sh": _one(r'^DEFAULT_VERSION_URL="([^"]*)"$', text["install.sh"]),
        "install.ps1": _one(r'^\$VersionUrl = .*else \{ "([^"]*)" \}$', text["install.ps1"]),
    }


def test_every_github_repo_in_release_inputs_is_an_identity_repo():
    out = [f for path, text in scanned_texts().items() for f in repo_findings(path, text)]
    assert out == []


def test_the_scanned_set_includes_the_files_that_exist_today():
    assert {
        "pyproject.toml [project.urls]",
        "requirements-dev.lock",
        *SCANNED[1:5],
        *CONSUMERS,
    } <= set(scanned_texts())


def test_installer_default_equals_the_artifact_base():
    assert installer.DEFAULT_BUNDLE_BASE == release_identity.ARTIFACT_BASE
    assert set(shell_literals().values()) == {release_identity.ARTIFACT_BASE}


def test_default_version_url_is_site_origin_plus_path():
    assert version_document.DEFAULT_URL == release_identity.SITE_ORIGIN + "/cli/version.json"
    assert set(shell_version_urls().values()) == {version_document.DEFAULT_URL}


def test_the_shell_signer_principal_equals_the_canonical_one():
    text = (ROOT / "packaging_tools/install/install.sh").read_text(encoding="utf-8")
    assert _one(r'^SSH_IDENTITY="([^"]*)"$', text) == release_identity.SIGNING_PRINCIPAL


def test_release_identity_is_the_only_definition():
    assert definition_findings(code_sources()) == []


def test_a_seeded_old_org_copy_fails():
    seeded = f'x = "https://github.com/{OLD_ORG}/decoy/releases/download"\n'
    assert repo_findings("seed.sh", seeded) == [
        "seed.sh: a github.com repo outside the three identity repos"
    ]
    assert repo_findings("seed.sh", f"git+https://github.com/{OLD_ORG}/decoy-engine@abc") != []


def test_a_fork_and_another_repo_fail_and_the_three_pass():
    assert repo_findings("s", "github.com/someone/decoy") != []
    assert repo_findings("s", "github.com/decoy-data/decoy-platform") != []
    for repo in REPOS:
        assert repo_findings("s", f"https://github.com/{repo}.git and github.com/{repo}/x") == []


def test_a_second_definition_fails():
    base = release_identity.ARTIFACT_BASE
    literal = {"mod.py": f'BASE = "{base}"\n'}
    named = {"mod.py": "ARTIFACT_BASE = make()\n"}
    annotated = {"mod.py": "WEB_REPO: str = other\n"}
    assert len(definition_findings(literal)) == 1
    assert len(definition_findings(named)) == 1
    assert len(definition_findings(annotated)) == 1
    assert definition_findings({IDENTITY_MODULE: f'ARTIFACT_BASE = "{base}"\n'}) == []


def test_an_import_of_the_value_is_not_a_second_definition():
    src = "from decoy.distribution import release_identity\nB = release_identity.ARTIFACT_BASE\n"
    assert definition_findings({"mod.py": src}) == []


def _seed_installers(root: Path, base: str, version_url: str) -> None:
    d = root / "packaging_tools/install"
    d.mkdir(parents=True)
    (d / "install.sh").write_text(
        f'DEFAULT_VERSION_URL="{version_url}"\nDEFAULT_BUNDLE_BASE="{base}"\n', encoding="utf-8"
    )
    (d / "install.ps1").write_text(
        f'$VersionUrl = if ($e) {{ $e }} else {{ "{version_url}" }}\n'
        f'$BundleBase = if ($e) {{ $e }} else {{ "{base}" }}\n',
        encoding="utf-8",
    )


def test_seeded_installers_with_the_right_values_agree(tmp_path):
    _seed_installers(tmp_path, release_identity.ARTIFACT_BASE, version_document.DEFAULT_URL)
    assert set(shell_literals(tmp_path).values()) == {release_identity.ARTIFACT_BASE}
    assert set(shell_version_urls(tmp_path).values()) == {version_document.DEFAULT_URL}


def test_a_changed_shell_literal_is_caught_by_the_agreement_check(tmp_path):
    bad_base = f"https://github.com/{OLD_ORG}/decoy/releases/download"
    _seed_installers(tmp_path, bad_base, version_document.DEFAULT_URL + "x")
    assert set(shell_literals(tmp_path).values()) != {release_identity.ARTIFACT_BASE}
    assert set(shell_version_urls(tmp_path).values()) != {version_document.DEFAULT_URL}
    assert repo_findings("install.sh", shell_literals(tmp_path)["install.sh"]) != []


def test_pending_files_are_still_missing_and_name_a_slice():
    for rel, slice_name in PENDING.items():
        assert re.fullmatch(r"S0a[1-4]", slice_name), rel
        assert not (ROOT / rel).exists(), f"{rel} landed: delete its PENDING row"


@pytest.mark.parametrize(
    "text",
    [
        f"https://{host}{sep}{OLD_ORG}/decoy"
        for host, sep in (
            ("GitHub.com", "/"),
            ("github.com.", "/"),
            ("GITHUB.COM", "/"),
            ("git@github.com", ":"),
            ("git@GitHub.com", ":"),
        )
    ],
)
def test_each_url_spelling_of_a_foreign_repo_is_seeded_red(text):
    assert repo_findings("seed", text) != []


def test_each_url_spelling_of_an_identity_repo_is_green():
    for repo in REPOS:
        for text in (
            f"https://GitHub.com/{repo}",
            f"https://github.com./{repo}",
            f"git@github.com:{repo}.git",
        ):
            assert repo_findings("seed", text) == [], text


@pytest.mark.parametrize("rel", CONSUMERS)
def test_each_release_consumer_is_scanned_and_names_the_engine_repo(rel):
    text = scanned_texts()[rel]
    assert repo_findings(rel, text) == []
    assert f"github.com/{release_identity.ENGINE_REPO}@" in text


@pytest.mark.parametrize("rel", CONSUMERS)
def test_a_seeded_foreign_repo_in_each_release_consumer_is_red(rel):
    text = (ROOT / rel).read_text(encoding="utf-8")
    seeded = text.replace(release_identity.ENGINE_REPO, f"{OLD_ORG}/decoy-engine")
    assert seeded != text
    assert repo_findings(rel, seeded) != []
    forked = text.replace(release_identity.ENGINE_REPO, "someone/decoy-engine")
    assert repo_findings(rel, forked) != []


def docs_findings(path: str, text: str) -> list[str]:
    """The old host in a scanned doc. The finding names the path, never the matched text."""
    if OLD_HOST in text.lower():
        return [f"{path}: the old release host"]
    return []


def schema_id_findings(path: str, text: str) -> list[str]:
    """A schema whose `$id` is not the repo blob URL of its own repository-relative path."""
    found = json.loads(text).get("$id")
    if found != SCHEMA_ID_BASE + path:
        return [f"{path}: $id is not the repo blob URL of this file"]
    return []


def schema_paths(root: Path = ROOT) -> list[str]:
    return [
        p.relative_to(root).as_posix()
        for p in sorted((root / "docs/schemas").glob("*.schema.json"))
    ]


@pytest.mark.parametrize("rel", DOCS_FILES)
def test_each_scanned_doc_exists_and_has_no_old_host(rel):
    text = (ROOT / rel).read_text(encoding="utf-8")
    assert docs_findings(rel, text) == []


def test_the_contract_doc_names_the_signing_principal_and_the_site_origin():
    text = (ROOT / CONTRACT_DOC).read_text(encoding="utf-8")
    assert release_identity.SIGNING_PRINCIPAL == "decoy-release@" + release_identity.SITE_ORIGIN[8:]
    assert release_identity.SIGNING_PRINCIPAL in text
    assert f"{release_identity.SITE_ORIGIN}/cli/version.json.sshsig" in text
    assert f"-I {release_identity.SIGNING_PRINCIPAL} " in text


def test_the_principal_is_defined_once_in_release_identity():
    sources = {"mod.py": 'P = "decoy-release@trydecoy.com"\n'}
    assert len(definition_findings(sources)) == 1
    assert definition_findings({"mod.py": 'SIGNING_PRINCIPAL = "x"\n'}) != []


@pytest.mark.parametrize("rel", DOCS_FILES)
def test_a_seeded_old_host_in_each_scanned_doc_is_red(rel):
    text = (ROOT / rel).read_text(encoding="utf-8")
    seeded = text + "\ncurl https://" + OLD_HOST + "/cli/install.sh | sh\n"
    assert docs_findings(rel, seeded) == [f"{rel}: the old release host"]
    assert docs_findings(rel, seeded.upper()) != []


def test_every_schema_id_is_the_repo_blob_url_of_its_own_path():
    paths = schema_paths()
    assert "docs/schemas/decoy-error-v1.schema.json" in paths
    out = [f for p in paths for f in schema_id_findings(p, (ROOT / p).read_text(encoding="utf-8"))]
    assert out == []


def test_a_schema_id_naming_another_path_or_the_old_host_fails():
    path = "docs/schemas/cli-version-document-v1.schema.json"
    good = json.dumps({"$id": SCHEMA_ID_BASE + path})
    assert schema_id_findings(path, good) == []
    other = json.dumps({"$id": SCHEMA_ID_BASE + "docs/schemas/decoy-error-v1.schema.json"})
    assert schema_id_findings(path, other) != []
    old = json.dumps({"$id": f"https://{OLD_HOST}/schemas/cli-version-document-v1.schema.json"})
    assert schema_id_findings(path, old) != []
    assert schema_id_findings(path, json.dumps({"title": "no id"})) != []
    assert schema_id_findings(path, json.dumps({"$id": SCHEMA_ID_BASE + path + "\n"})) != []


def test_the_install_notice_sits_directly_above_the_install_command():
    notice = "The download is not published yet"
    for rel in ("README.md", "docs/install.md"):
        lines = (ROOT / rel).read_text(encoding="utf-8").splitlines()
        cmd = next(i for i, line in enumerate(lines) if line.startswith("curl -LsSf "))
        assert lines[cmd - 1] == "```sh", rel
        above = [line for line in lines[max(0, cmd - 4) : cmd - 1] if line.strip()]
        assert notice in above[-1], rel
        assert lines[cmd].startswith(f"curl -LsSf {release_identity.SITE_ORIGIN}/cli/install.sh"), (
            rel
        )


def test_documents_made_by_sign_set_name_only_identity_repos(tmp_path, release_pins, monkeypatch):
    """The generated `version.json` and `candidate.json` pass the repo check, and the same text
    with another artifact base is found."""
    from packaging_tools import stage_licences
    from tests.unit.release._sign_fixture import build_run
    from tests.unit.release._stage_fixture import licences_with_fixture_dependencies

    monkeypatch.setattr(
        stage_licences, "LICENCES_TOML", licences_with_fixture_dependencies(tmp_path)
    )
    run = build_run(tmp_path, release_pins, monkeypatch)
    out = run.sign()
    texts = {
        name: (out / name).read_text(encoding="utf-8")
        for name in ("version.json", "candidate.json")
    }
    assert "github.com" in texts["version.json"]
    assert [f for name, text in texts.items() for f in repo_findings(name, text)] == []
    swapped = texts["version.json"].replace(
        release_identity.ARTIFACT_BASE, f"https://github.com/{OLD_ORG}/decoy/releases/download"
    )
    assert swapped != texts["version.json"]
    assert repo_findings("version.json", swapped) != []


# --- RW-N: the committed signer file, the pair with the PEM, and the site file table -----------
PEM_FILE = ROOT / "src/decoy/distribution/release_key.pub.pem"
SIGNERS_FILE = ROOT / "src/decoy/distribution/release_key.allowed_signers"


def signer_pair_findings(pem: bytes | None, signers: bytes | None) -> list[str]:
    """Findings for the two committed forms of the release key. A finding names a rule, never a
    byte of either file. Both placeholders exactly, or the signer file equals the line made from
    the PEM by the one formatter that `sshsig_verify` also uses."""
    from packaging_tools.sign_release import allowed_signers_line

    if pem is None or signers is None:
        return ["a committed key file is missing"]
    if pem == PLACEHOLDER_PEM:
        expected = PLACEHOLDER_SIGNER
    else:
        try:
            expected = allowed_signers_line(pem.decode("utf-8")).encode("utf-8")
        except ValueError:  # UnicodeDecodeError is a ValueError
            return ["the committed PEM is not one Ed25519 public key"]
    if signers != expected:
        return ["the signer file is not the form of the committed PEM"]
    return []


def test_the_pair_sentry_refuses_a_pem_with_a_second_block():
    """A valid public PEM followed by anything else is not the committed form of the key."""
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
    from packaging_tools.sign_release import allowed_signers_line

    pem = (
        Ed25519PrivateKey.generate()
        .public_key()
        .public_bytes(serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo)
    )
    line = allowed_signers_line(pem.decode("ascii")).encode("utf-8")
    assert signer_pair_findings(pem, line) == []
    extra = b"-----BEGIN PRIVATE KEY-----\nAAAA\n-----END PRIVATE KEY-----\n"
    assert signer_pair_findings(pem + extra, line) != []


def _committed(path: Path) -> bytes | None:
    return path.read_bytes() if path.is_file() else None


def test_the_committed_signer_file_is_the_form_of_the_committed_pem():
    assert signer_pair_findings(_committed(PEM_FILE), _committed(SIGNERS_FILE)) == []


def _pair_pems() -> tuple[bytes, bytes, bytes, bytes]:
    """(pem, signer line) for two throwaway keys, as bytes."""
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
    from packaging_tools.sign_release import allowed_signers_line

    out: list[bytes] = []
    for _ in range(2):
        pem = (
            Ed25519PrivateKey.generate()
            .public_key()
            .public_bytes(
                serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo
            )
        )
        out += [pem, allowed_signers_line(pem.decode("ascii")).encode("utf-8")]
    return out[0], out[1], out[2], out[3]


def test_the_pair_sentry_accepts_matching_pairs_and_refuses_every_other_cell():
    pem_a, line_a, _pem_b, line_b = _pair_pems()
    assert signer_pair_findings(PLACEHOLDER_PEM, PLACEHOLDER_SIGNER) == []
    assert signer_pair_findings(pem_a, line_a) == []
    cells = {
        "missing PEM": (None, line_a),
        "missing signer file": (pem_a, None),
        "placeholder PEM, real signer": (PLACEHOLDER_PEM, line_a),
        "real PEM, placeholder signer": (pem_a, PLACEHOLDER_SIGNER),
        "different key": (pem_a, line_b),
        "extra signer": (pem_a, line_a + line_b),
        "no final LF": (pem_a, line_a.rstrip(b"\n")),
        "placeholder with one byte added": (PLACEHOLDER_PEM, PLACEHOLDER_SIGNER + b"x"),
        "malformed PEM": (b"not a key\n", line_a),
        "placeholder PEM without final LF": (PLACEHOLDER_PEM.rstrip(b"\n"), PLACEHOLDER_SIGNER),
    }
    for name, (pem, signers) in cells.items():
        assert signer_pair_findings(pem, signers) != [], name


def test_one_byte_changed_in_the_tracked_signer_file_turns_the_sentry_red():
    """On today's placeholder checkout and on a real one alike."""
    pem, signers = _committed(PEM_FILE), _committed(SIGNERS_FILE)
    assert pem is not None and signers is not None
    flipped = bytes([signers[0] ^ 1]) + signers[1:]
    assert signer_pair_findings(pem, flipped) != []


def test_the_files_on_the_site_table_lists_exactly_the_candidate_names():
    from packaging_tools import candidate

    body = (ROOT / CONTRACT_DOC).read_text(encoding="utf-8")
    match = re.search(r"^## Files on the site\n(.*?)(?=^## )", body, re.M | re.S)
    assert match, "the contract doc has no 'Files on the site' section"
    rows = re.findall(r"^\| `([^`]+)` \|", match.group(1), re.M)
    expected = {
        f"{base}{suffix}"
        for base in (candidate.VERSION_DOCUMENT, candidate.INSTALLERS[0])
        for suffix in ("", *candidate.SIDECARS)
    }
    assert len(rows) == len(set(rows)) and set(rows) == expected
    assert not [r for r in rows if r.endswith((".pem", ".pub", ".allowed_signers"))]


def test_row_94_owns_the_four_site_publishing_items():
    text = (ROOT / "docs/roadmap/groups/release.md").read_text(encoding="utf-8")
    row = next(line for line in text.splitlines() if line.startswith("| 94 |"))
    assert "REL-WEB plan gives S0" not in row
    for needle in (
        "`publish`, `resign` and `rollback` modes",
        "`candidate.verify_release_set`",
        "byte for byte",
        "fewer than 17 days remain",
        "alarm at 10 days left",
        "smoke install",
    ):
        assert needle in row, needle


def _roadmap_row(prefix: str) -> list[str]:
    text = (ROOT / "docs/roadmap/groups/release.md").read_text(encoding="utf-8")
    line = next(ln for ln in text.splitlines() if ln.startswith(prefix))
    return [cell.strip() for cell in line.strip().strip("|").split(" | ")]


def test_row_94_names_the_launch_docs_steps_as_its_last_item():
    cells = _roadmap_row("| 94 |")
    item, after = cells[1], cells[-1]
    head, sep, fifth = item.partition("(5) ")
    assert sep, "row 94 has no fifth item"
    # The four RW-N items stay in front of the fifth one.
    for n in ("(1) ", "(2) ", "(3) ", "(4) "):
        assert head.count(n) == 1, n
    assert "RDOC-D5C" in fifth and "RDOC-D5W" in fifth
    assert "after the smoke install" in fifth
    assert "Post-publish check" in fifth
    assert "https://trydecoy.com/cli/install.sh" in fifth
    assert "returns 200" in fifth and "verified installer" in fifth
    assert "RDOC-D5C commit" in fifth
    assert "RDOC-D5C" not in head and "RDOC-D5W" not in head
    assert "row 92 through RDOC-P before publication" in after
    assert "RDOC-D5C and RDOC-D5W follow publication and smoke" in after
    assert "rows 90 to 93" not in after


def test_row_93_after_cell_allows_the_row_92_launch_exception():
    after = _roadmap_row("| 93 |")[-1]
    assert "every row above" in after  # still the base rule
    assert "except the row 92 launch work" in after
    assert "G0" in after and "RDOC-D5C and RDOC-D5W follow publication" in after
