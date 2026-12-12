"""AT-18 and AT-19: `passes init` makes a checked pass folder, `launch preflight` checks the node.

The commands run against the real manifest and the real generator (S tier items, a small docs
folder) and a fake command runner, so no container starts.
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import stat
import zipfile
from pathlib import Path

import pytest
from scripts.qa import checklist, derived_ids, findings, io, passes
from scripts.qa.corpus import generate
from scripts.qa.corpus.manifest import Item, load_manifest
from scripts.qa.sandbox import QA_DIR, Result, SandboxError, argv, candidates, preflight
from scripts.qa.sandbox.session import Paths
from scripts.qa.sweep import NothingRead, RefusalSet, read_needles
from scripts.qa.textio import Refused

SEED = 7
ITEM = "single-csv-s"
LINES = 5
SPEC_TEXT = f"""
pass_id = "pass-1"
platform = "linux-x86_64"
bundle_digest = "sha256:00ab"
cli_version = "1.0.0"
engine_version = "1.0.0"
corpus_seed = {SEED}
corpus_items = ["{ITEM}"]

[[testers]]
id = "l1-lib"
layer = "L1"
persona = ""
group = "library"
brief = "checklist-pass"
checklist_group = "LIB"

[[testers]]
id = "l2-docs"
layer = "L2"
persona = ""
group = "run"
brief = "doc-walk"
pages = ["docs/cli-reference.md"]
"""
MANIFEST = {i.id: i for i in load_manifest(findings.MANIFEST)}
CORPUS_LINE = f"Corpus item: {ITEM}. It is the only item mounted for you."


@pytest.fixture
def world(tmp_path: Path) -> dict[str, Path]:
    run_root = tmp_path / "runs"
    run_root.mkdir(mode=0o700)
    corpus = tmp_path / "corpus"
    generate.generate_item(MANIFEST[ITEM], corpus, SEED)
    docs = tmp_path / "docs"
    docs.mkdir()
    (docs / "cli-reference.md").write_text("".join(f"line {n}\n" for n in range(1, LINES + 1)))
    return {"run": run_root, "corpus": corpus, "docs": docs, "tmp": tmp_path}


def spec(text: str = SPEC_TEXT, **swap: str) -> passes.PassSpec:
    for old, new in swap.items():
        assert old in text
        text = text.replace(old, new)
    return passes.load_spec(text)


def init(world: dict[str, Path], **kw: object) -> Path:
    the_spec = kw.pop("spec", None) or spec()
    return passes.init(the_spec, world["run"], world["corpus"], world["docs"], **kw)  # type: ignore[arg-type]


def mode(path: Path) -> int:
    return stat.S_IMODE(path.stat().st_mode)


# AT-18: init ----------------------------------------------------------------------------------


def test_init_writes_private_files_and_the_scan_inputs(world: dict[str, Path]) -> None:
    folder = init(world)
    assert mode(folder) == 0o700
    for name in ("needles.txt", "refusal.json", "pass.json", "contexts/l1-lib.toml"):
        assert mode(folder / name) == 0o600, name
    needles = read_needles((folder / "needles.txt").read_text())
    built = generate.build_item(MANIFEST[ITEM], SEED)
    markers = {v for t in built.tables for c in t.columns for v in c.values if isinstance(v, str)}
    wanted = {m.encode() for m in passes.MARKER.findall(" ".join(markers))}
    assert wanted and wanted <= set(needles)
    assert RefusalSet.loads((folder / "refusal.json").read_text()).found_in(sorted(markers)[0])


def test_a_planted_item_scalar_is_refused_in_free_text_by_the_writer(
    world: dict[str, Path],
) -> None:
    folder = init(world)
    refusal = RefusalSet.loads((folder / "refusal.json").read_text())
    ctx = spec().testers[0].context(spec())
    ids = [
        v
        for t in generate.build_item(MANIFEST[ITEM], SEED).tables
        for c in t.columns
        for v in c.values
    ]
    one_char = next(str(v) for v in ids if isinstance(v, int) and len(str(v)) == 1)
    candidate = {
        "id": "l1-lib-0001", "kind": "usability", "actual": f"step {one_char} failed",
        "expected": "a clear message", "command": "decoy run",
    }  # fmt: skip
    needles = read_needles((folder / "needles.txt").read_text())
    with pytest.raises(Refused):
        findings.write(world["tmp"] / "out", "pass-1", candidate, needles, refusal, context=ctx,
                       docs=folder / findings.DOCS_SNAPSHOT)  # fmt: skip


def test_each_context_file_passes_the_launchers_check(world: dict[str, Path]) -> None:
    folder = init(world)
    for tester in ("l1-lib", "l2-docs"):
        got = candidates.checked_context(
            Paths(world["run"], "pass-1", tester), folder / "contexts" / f"{tester}.toml"
        )
        assert got.tester == tester
    assert got.layer == "L2" and got.checklist_group == ""


def test_each_brief_is_the_checked_in_brief_plus_one_assignment_line(
    world: dict[str, Path],
) -> None:
    folder = init(world)
    for tester, brief, line in (
        (
            "l1-lib",
            "checklist-pass",
            f"{CORPUS_LINE}\nAssignment: checklist group LIB, LIB-01 to LIB-10.",
        ),
        (
            "l2-docs",
            "doc-walk",
            f"{CORPUS_LINE}\nAssignment: walk these pages in this order: docs/cli-reference.md.",
        ),
    ):
        source = (passes.BRIEF_DIR / f"{brief}.md").read_text().rstrip("\n")
        assert (folder / "briefs" / tester / f"{brief}.md").read_text() == f"{source}\n\n{line}\n"


def test_assignments_hold_the_checks_and_pages(world: dict[str, Path]) -> None:
    saved = passes.read_assignments(init(world))
    assert saved["l1-lib"]["checks"] == list(checklist.checks_of("LIB"))
    assert saved["l2-docs"]["pages"] == ["docs/cli-reference.md"]


def test_the_docs_copy_is_the_one_the_writer_checks_against(world: dict[str, Path]) -> None:
    folder = init(world)
    snapshot = folder / findings.DOCS_SNAPSHOT
    (world["docs"] / "cli-reference.md").write_text("changed\n")  # the source moves on
    assert findings.doc_ref_ok(f"docs/cli-reference.md:{LINES}", snapshot)
    assert not findings.doc_ref_ok(f"docs/cli-reference.md:{LINES + 1}", snapshot)


def refuses(world: dict[str, Path], **kw: object) -> None:
    with pytest.raises(Refused) as caught:
        init(world, **kw)
    assert caught.value.__cause__ is None
    assert not (world["run"] / "pass-1").exists(), "a refusal leaves no partial folder"


def test_a_generated_item_that_differs_from_its_render_refuses(world: dict[str, Path]) -> None:
    target = next((world["corpus"] / ITEM).iterdir())
    target.write_bytes(target.read_bytes() + b"x")
    refuses(world)


def test_a_missing_generated_item_refuses(world: dict[str, Path]) -> None:
    for p in (world["corpus"] / ITEM).iterdir():
        p.unlink()
    refuses(world)


def test_a_public_item_with_a_wrong_hash_refuses(world: dict[str, Path]) -> None:
    item = MANIFEST["synthea-csv-apr2020"]
    path = world["corpus"] / item.id / "synthea_sample_data_csv_apr2020.zip"
    path.parent.mkdir()
    path.write_bytes(b"not the file")
    the_spec = spec(**{f'["{ITEM}"]': f'["{ITEM}", "{item.id}"]'})
    refuses(world, spec=the_spec)


def test_an_item_that_still_needs_conversion_refuses(world: dict[str, Path]) -> None:
    the_spec = spec(**{f'["{ITEM}"]': f'["{ITEM}", "chinook-sqlite"]'})
    refuses(world, spec=the_spec)


@pytest.mark.parametrize(
    "swap",
    [
        {'group = "library"': 'group = "nope"'},
        {'layer = "L1"': 'layer = "L9"'},
        {'platform = "linux-x86_64"': 'platform = "windows-x86_64"'},
        {'checklist_group = "LIB"': 'checklist_group = "SCAN"'},  # SCAN maps to scan, not library
        {'checklist_group = "LIB"': 'checklist_group = "ZZZ"'},
        {'pages = ["docs/cli-reference.md"]': 'pages = ["docs/missing.md"]'},
        {'pages = ["docs/cli-reference.md"]': 'pages = ["docs/../cli-reference.md"]'},
        {'corpus_items = ["single-csv-s"]': 'corpus_items = ["no-such-item"]'},
        {'brief = "doc-walk"': 'brief = "checklist-pass"'},
        {'layer = "L2"': 'layer = "L4"'},
    ],
)
def test_a_bad_spec_value_refuses_and_leaves_no_folder(
    world: dict[str, Path], swap: dict[str, str]
) -> None:
    refuses(world, spec=spec(**swap))


def test_a_spec_with_an_unknown_or_mistyped_member_is_refused() -> None:
    for text in (
        SPEC_TEXT + "extra = 1\n",
        SPEC_TEXT.replace("corpus_seed = 7", 'corpus_seed = "7"'),
        SPEC_TEXT.replace("corpus_seed = 7", "corpus_seed = true"),
        SPEC_TEXT.replace('persona = ""\ngroup = "library"', 'group = "library"'),
        "not toml [",
    ):
        with pytest.raises(Refused):
            passes.load_spec(text)


def test_a_second_init_of_the_same_pass_refuses_and_keeps_the_first(world: dict[str, Path]) -> None:
    folder = init(world)
    before = (folder / "needles.txt").read_bytes()
    with pytest.raises(Refused):
        init(world)
    assert (folder / "needles.txt").read_bytes() == before


def test_a_secrets_file_adds_needles_only_when_it_is_private(world: dict[str, Path]) -> None:
    secrets = world["tmp"] / "secrets.txt"
    secrets.write_text("S3cretValueXYZ\n")
    secrets.chmod(0o644)
    refuses(world, secrets=secrets)
    secrets.chmod(0o600)
    folder = init(world, secrets=secrets)
    assert b"S3cretValueXYZ" in read_needles((folder / "needles.txt").read_text())


def test_the_zip_reader_returns_scalars_and_checks_the_hash(tmp_path: Path) -> None:
    archive = tmp_path / "x.zip"
    with zipfile.ZipFile(archive, "w") as z:
        z.writestr("people.csv", "name,age\nZelda,31\n")
    digest = hashlib.sha256(archive.read_bytes()).hexdigest()
    item = Item(
        "pub", "https://example.invalid/x.zip", "MIT", digest, "S", "csv-zip", ("single",), (),
        max_bytes=1000,
    )  # fmt: skip
    (tmp_path / "pub").mkdir()
    (tmp_path / "pub" / "x.zip").write_bytes(archive.read_bytes())
    names, scalars = passes.check_item(item, tmp_path, SEED)
    assert names == ["x.zip"] and list(scalars) == ["Zelda", "31"]  # no header row
    (tmp_path / "pub" / "x.zip").write_bytes(b"changed")
    with pytest.raises(ValueError):
        passes.check_item(item, tmp_path, SEED)


def test_an_item_format_init_cannot_read_refuses(tmp_path: Path) -> None:
    (tmp_path / "pub").mkdir()
    (tmp_path / "pub" / "x.bin").write_bytes(b"data")
    digest = hashlib.sha256(b"data").hexdigest()
    item = Item(
        "pub", "https://example.invalid/x.bin", "MIT", digest, "S", "weird", (), (), max_bytes=9
    )
    with pytest.raises(ValueError):
        passes.check_item(item, tmp_path, SEED)


# AT-19: preflight -----------------------------------------------------------------------------

BUNDLE = Path("/srv/qa/bundle")
IMAGE = "registry.invalid/qa@sha256:" + "ab" * 32


def module_lines() -> bytes:
    out = []
    for name in argv.MODULE_NAMES:
        digest = hashlib.sha256((QA_DIR / name).read_bytes()).hexdigest()
        out.append(f"{digest}  {argv.IMAGE_MODULES}/{name}")
    return ("\n".join(out) + "\n").encode()


class Node:
    """A fake command runner that answers the preflight's commands."""

    def __init__(self, tmp: Path) -> None:
        self.copy = tmp / "squid-copy.conf"
        self.copy.write_bytes(argv.PROXY_CONF.read_bytes())
        self.running = b"true\n"
        self.source = str(self.copy)
        self.modules = module_lines()
        self.version = b"decoy 1.0.0\n"
        self.calls: list[list[str]] = []

    def __call__(self, cmd: list[str], **_kw: object) -> Result:
        self.calls.append(cmd)
        if cmd == argv.inspect_proxy_running():
            return Result(0 if self.running else 1, self.running)
        if cmd == argv.inspect_proxy_conf_source():
            return Result(0, self.source.encode() + b"\n")
        if cmd[:2] == ["podman", "run"] and "sha256sum" in cmd:
            return Result(0, self.modules)
        if cmd[-1] == "--version":
            return Result(0, self.version)
        raise AssertionError(cmd)


@pytest.fixture
def token(tmp_path: Path) -> Path:
    folder = tmp_path / "tok"
    folder.mkdir(mode=0o700)
    path = folder / "agent-token"
    path.write_text("tok-preflight-secret\n")
    path.chmod(0o600)
    return path


def run_preflight(world: dict[str, Path], node: Node, token: Path, **kw: object) -> list[str]:
    return preflight.preflight(
        world["run"], "pass-1", kw.pop("image", IMAGE), BUNDLE, world["tmp"] / "findings",  # type: ignore[arg-type]
        run=node, token_path=token, **kw,  # type: ignore[arg-type]
    )  # fmt: skip


def test_a_ready_node_prints_one_launch_line_per_tester_and_no_token(
    world: dict[str, Path], token: Path
) -> None:
    folder = init(world)
    lines = run_preflight(world, Node(world["tmp"]), token)
    assert len(lines) == 2 and all(
        line.startswith("python -m scripts.qa.launch run ") for line in lines
    )
    assert all("tok-preflight-secret" not in line for line in lines)
    assert all(str(folder / findings.DOCS_SNAPSHOT) in line for line in lines)
    assert f"--briefs {folder}/briefs/l1-lib" in lines[0] and "--brief checklist-pass" in lines[0]


@pytest.mark.parametrize(
    "break_it",
    [
        lambda n: setattr(n, "running", b"false\n"),
        lambda n: setattr(n, "source", str(argv.PROXY_CONF)),  # the repository file itself
        lambda n: n.copy.write_bytes(b"http_access allow all\n"),
        lambda n: setattr(n, "modules", b"f" * 64 + n.modules[64:]),
        lambda n: setattr(n, "version", b"decoy 9.9.9\n"),
    ],
    ids=["no-proxy", "repo-file-mounted", "stale-config", "module-differs", "bundle-version"],
)
def test_preflight_refuses_each_node_fault(world: dict[str, Path], token: Path, break_it) -> None:
    init(world)
    node = Node(world["tmp"])
    break_it(node)
    with pytest.raises((Refused, SandboxError)) as caught:
        run_preflight(world, node, token)
    assert caught.value.__cause__ is None and "tok-preflight-secret" not in str(caught.value)


def test_preflight_refuses_an_image_not_named_by_digest(
    world: dict[str, Path], token: Path
) -> None:
    init(world)
    with pytest.raises(SandboxError):
        run_preflight(world, Node(world["tmp"]), token, image="registry.invalid/qa:latest")


def test_preflight_refuses_a_token_file_with_the_wrong_mode(
    world: dict[str, Path], token: Path
) -> None:
    init(world)
    token.chmod(0o640)
    with pytest.raises(Exception, match="mode"):
        run_preflight(world, Node(world["tmp"]), token)


def test_preflight_refuses_empty_scan_inputs(world: dict[str, Path], token: Path) -> None:
    folder = init(world)
    (folder / "needles.txt").write_text("")
    with pytest.raises(Exception, match="empty"):
        run_preflight(world, Node(world["tmp"]), token)


def test_preflight_uses_only_the_saved_pass_and_names_every_corpus_item(
    world: dict[str, Path], token: Path
) -> None:
    folder = init(world)
    lines = run_preflight(world, Node(world["tmp"]), token)
    assert all(f"--corpus {folder}/corpus/{ITEM}" in line for line in lines)
    saved = passes.read_saved(folder)
    assert saved.spec == spec()
    assert set(saved.corpus[ITEM]) and all(len(h) == 64 for h in saved.corpus[ITEM].values())


def test_preflight_refuses_a_file_added_to_a_verified_corpus_folder(
    world: dict[str, Path], token: Path
) -> None:
    folder = init(world)
    (folder / "corpus" / ITEM / "extra.csv").write_text("secret,value\n")
    with pytest.raises(Refused, match="not what init verified"):
        run_preflight(world, Node(world["tmp"]), token)


def test_preflight_refuses_a_verified_file_changed_after_init(
    world: dict[str, Path], token: Path
) -> None:
    folder = init(world)
    target = next((folder / "corpus" / ITEM).iterdir())
    target.write_bytes(target.read_bytes() + b"x")
    with pytest.raises(Refused, match="not what init verified"):
        run_preflight(world, Node(world["tmp"]), token)


def test_preflight_refuses_a_pass_that_was_never_initialised(
    world: dict[str, Path], token: Path
) -> None:
    with pytest.raises((Refused, OSError)):
        run_preflight(world, Node(world["tmp"]), token)


def test_the_pass_folder_and_private_files_belong_to_this_user(world: dict[str, Path]) -> None:
    folder = init(world)
    assert folder.stat().st_uid == os.getuid()


def test_preflight_refuses_a_platform_the_sandbox_does_not_run(
    world: dict[str, Path], token: Path
) -> None:
    init(world, spec=spec(**{'platform = "linux-x86_64"': 'platform = "macos-arm64"'}))
    with pytest.raises(Refused, match="Linux"):
        run_preflight(world, Node(world["tmp"]), token)


# Codex R1 regressions ---------------------------------------------------------------------------


def test_the_context_init_writes_names_the_testers_corpus_item(world: dict[str, Path]) -> None:
    folder = init(world)
    got = findings.read_context((folder / "contexts" / "l1-lib.toml").read_text())
    assert got.corpus_item == ITEM
    saved = passes.read_assignments(folder)
    assert saved["l1-lib"]["corpus_item"] == ITEM


def test_a_tester_must_name_its_corpus_item_when_the_pass_has_several(
    world: dict[str, Path],
) -> None:
    two = spec(**{f'["{ITEM}"]': f'["{ITEM}", "single-tsv-s"]'})
    refuses(world, spec=two)
    text = SPEC_TEXT.replace(f'["{ITEM}"]', f'["{ITEM}", "single-tsv-s"]')
    text = text.replace(
        'checklist_group = "LIB"', 'checklist_group = "LIB"\ncorpus_item = "single-tsv-s"'
    )
    text = text.replace(
        'pages = ["docs/cli-reference.md"]',
        f'pages = ["docs/cli-reference.md"]\ncorpus_item = "{ITEM}"',
    )
    generate.generate_item(MANIFEST["single-tsv-s"], world["corpus"], SEED)
    folder = init(world, spec=passes.load_spec(text))
    saved = passes.read_assignments(folder)
    assert (saved["l1-lib"]["corpus_item"], saved["l2-docs"]["corpus_item"]) == (
        "single-tsv-s",
        ITEM,
    )


def test_a_docs_source_that_holds_the_run_folder_or_the_secrets_is_refused(
    world: dict[str, Path],
) -> None:
    inside = world["docs"] / "runs"
    inside.mkdir(mode=0o700)
    with pytest.raises(Refused, match="docs source"):
        passes.init(spec(), inside, world["corpus"], world["docs"])
    secrets = world["docs"] / "secrets.txt"
    secrets.write_text("S3cretValueXYZ\n")
    secrets.chmod(0o600)
    refuses(world, secrets=secrets)


def test_a_missing_docs_source_is_refused_not_snapshotted_as_empty(world: dict[str, Path]) -> None:
    with pytest.raises(Refused, match="docs source"):
        passes.init(spec(), world["run"], world["corpus"], world["tmp"] / "no-such-docs")
    assert not (world["run"] / "pass-1").exists()


def test_a_tester_named_like_a_pass_folder_cannot_put_a_session_in_the_docs_mount(
    tmp_path: Path,
) -> None:
    from scripts.qa.sandbox.session import Paths, Session

    run = tmp_path / "run"
    run.mkdir(mode=0o700)
    paths = Paths(run, "pass-1", "docs-snapshot")
    paths.prepare()
    (paths.pass_dir / "docs-snapshot").mkdir(mode=0o700)  # what init makes
    session = Session.create(paths)
    assert (paths.pass_dir / "docs-snapshot") not in session.dir.parents
    assert not list((paths.pass_dir / "docs-snapshot").iterdir())


def test_the_refusal_set_holds_a_float_as_the_file_writes_it(world: dict[str, Path]) -> None:
    folder = init(world)
    refusal = RefusalSet.loads((folder / "refusal.json").read_text())
    built = generate.build_item(MANIFEST[ITEM], SEED)
    odd = next(
        v
        for t in built.tables
        for c in t.columns
        if c.kind == "float"
        for v in c.values
        if v is not None and f"{v:.2f}" != str(v)
    )
    assert refusal.found_in(f"the balance {odd:.2f} looks wrong")


def test_init_refuses_a_pass_the_scan_loader_would_refuse(
    world: dict[str, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    """A public-only pass with no secrets has a refusal set and no needles: `init` says so."""
    item = MANIFEST["synthea-csv-apr2020"]
    monkeypatch.setattr(passes, "check_item", lambda *a: (["x.zip"], iter(["Zelda", "31"])))
    monkeypatch.setattr(passes, "corpus_hashes", lambda *a: {"x.zip": "0" * 64})
    only = spec(**{f'["{ITEM}"]': f'["{item.id}"]'})
    (world["corpus"] / item.id).mkdir()
    (world["corpus"] / item.id / "synthea_sample_data_csv_apr2020.zip").write_bytes(
        b"stand-in"
    )  # the snapshot has a source
    with pytest.raises(NothingRead):
        init(world, spec=only)
    assert not (world["run"] / "pass-1").exists()


def test_the_runbook_names_the_real_preflight_command_and_a_private_token_folder() -> None:
    text = (QA_DIR / "nodes.md").read_text()
    assert "scripts.qa.passes preflight" not in text and "scripts.qa.launch preflight" in text
    assert "chmod 700 ~/.config/decoy-qa" in text


# Codex R2 regressions ---------------------------------------------------------------------------


def two_item_spec(world: dict[str, Path]) -> passes.PassSpec:
    text = SPEC_TEXT.replace(f'["{ITEM}"]', f'["{ITEM}", "single-tsv-s"]')
    text = text.replace(
        'checklist_group = "LIB"', 'checklist_group = "LIB"\ncorpus_item = "single-tsv-s"'
    )
    text = text.replace(
        'pages = ["docs/cli-reference.md"]',
        f'pages = ["docs/cli-reference.md"]\ncorpus_item = "{ITEM}"',
    )
    generate.generate_item(MANIFEST["single-tsv-s"], world["corpus"], SEED)
    return passes.load_spec(text)


def test_init_copies_each_item_into_the_pass_and_hashes_the_copy(world: dict[str, Path]) -> None:
    folder = init(world)
    copy = folder / "corpus" / ITEM
    assert sorted(p.name for p in copy.iterdir()) == sorted(
        p.name for p in (world["corpus"] / ITEM).iterdir()
    )
    assert mode(folder / "corpus") == 0o700 and mode(copy) == 0o700
    assert all(mode(p) == 0o600 for p in copy.iterdir())
    saved = passes.read_saved(folder)
    assert saved.corpus[ITEM] == passes.corpus_hashes(
        MANIFEST[ITEM], folder / "corpus", list(saved.corpus[ITEM])
    )
    assert "corpus_root" not in json.loads((folder / passes.SAVED).read_text())


def test_the_source_folder_can_change_after_init_without_reaching_a_tester(
    world: dict[str, Path], token: Path
) -> None:
    folder = init(world)
    before = run_preflight(world, Node(world["tmp"]), token)
    shutil.rmtree(world["corpus"])  # the live corpus is gone, or rewritten with other bytes
    (world["corpus"] / ITEM).mkdir(parents=True)
    (world["corpus"] / ITEM / "extra.csv").write_text("secret,value\n")
    assert run_preflight(world, Node(world["tmp"]), token) == before
    assert all(str(world["corpus"]) not in line for line in before)
    assert all(f"--corpus {folder}/corpus/{ITEM}" in line for line in before)


def test_a_symlink_inside_a_corpus_item_refuses_at_init(world: dict[str, Path]) -> None:
    (world["corpus"] / ITEM / "link").symlink_to(world["docs"] / "cli-reference.md")
    refuses(world)


def test_a_tester_is_launched_with_only_its_assigned_item(
    world: dict[str, Path], token: Path
) -> None:
    folder = init(world, spec=two_item_spec(world))
    lines = run_preflight(world, Node(world["tmp"]), token)
    by_tester = {line.split()[4]: line for line in lines}
    assert by_tester["l1-lib"].count("--corpus") == 1
    assert f"--corpus {folder}/corpus/single-tsv-s " in by_tester["l1-lib"] + " "
    assert by_tester["l2-docs"].count("--corpus") == 1
    assert f"--corpus {folder}/corpus/{ITEM} " in by_tester["l2-docs"] + " "
    brief = (folder / "briefs" / "l1-lib" / "checklist-pass.md").read_text()
    assert "Corpus item: single-tsv-s." in brief and ITEM not in brief.split("Corpus item:")[1]


def test_the_longest_tester_id_is_accepted_and_one_more_is_refused(world: dict[str, Path]) -> None:
    longest = "t" * derived_ids.TESTER_ID_MAX
    folder = init(world, spec=spec(**{'id = "l1-lib"': f'id = "{longest}"'}))
    assert (folder / "contexts" / f"{longest}.toml").is_file()
    Paths(world["run"], "pass-1", longest)  # the launcher's own id check agrees
    too_long = "t" * (derived_ids.TESTER_ID_MAX + 1)
    with pytest.raises(Refused):
        passes.check_spec(spec(**{'id = "l1-lib"': f'id = "{too_long}"'}), list(MANIFEST.values()))
    with pytest.raises(SandboxError):
        Paths(world["run"], "pass-1", too_long)


def test_the_corpus_snapshot_is_not_held_to_the_docs_size_cap(
    world: dict[str, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    """A supported L-tier item is far over the docs cap; the check of the item bounds it instead."""
    monkeypatch.setattr(io, "MAX_TREE_BYTES", 1000)
    assert sum(p.stat().st_size for p in (world["corpus"] / ITEM).iterdir()) > 1000
    folder = init(world)  # the docs copy (a few dozen bytes) is under the cap; the item is not
    assert (folder / "corpus" / ITEM).is_dir()


def test_a_tree_copy_keeps_its_cap_unless_the_caller_lifts_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(io, "MAX_TREE_BYTES", 10)
    src = tmp_path / "src"
    src.mkdir()
    (src / "a.bin").write_bytes(b"x" * (3 * io.COPY_CHUNK // 2))  # more than one chunk
    with pytest.raises(ValueError, match="size cap"):
        io.copy_private_tree(src, tmp_path / "capped")
    io.copy_private_tree(src, tmp_path / "free", unbounded=True)
    assert (tmp_path / "free" / "a.bin").read_bytes() == (src / "a.bin").read_bytes()
    assert mode(tmp_path / "free" / "a.bin") == 0o600


@pytest.mark.parametrize("how", ["stray-sparse-file", "oversized-verified-file", "stray-folder"])
def test_a_source_that_is_not_the_registered_files_is_refused_before_any_copy(
    world: dict[str, Path], monkeypatch: pytest.MonkeyPatch, how: str
) -> None:
    source = world["corpus"] / ITEM
    if how == "stray-sparse-file":
        with (source / "stray.bin").open("wb") as handle:
            handle.truncate(10 * 1024**3)  # ten GiB of apparent size, no bytes on disk
    elif how == "oversized-verified-file":
        target = next(source.iterdir())
        with target.open("ab") as handle:
            handle.write(b"x")
    else:
        (source / "folder").mkdir()
    copied: list[Path] = []
    real = io.copy_private_tree
    monkeypatch.setattr(
        io, "copy_private_tree", lambda s, d, **kw: copied.append(d) or real(s, d, **kw)
    )
    refuses(world)
    assert copied == [], "no byte is copied from a source the registry does not describe"
