"""AT-30 (S3a half): the real corpus, a real `passes init` and the writers accept good records.

A positive case that the writers refuse a good example is a defect in the merged code, not a reason
to weaken this test: the slice stops and reports it.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from scripts.qa import findings, passes
from scripts.qa.corpus import generate
from scripts.qa.corpus.manifest import load_manifest
from scripts.qa.sweep import RefusalSet, read_needles
from tests.unit.qa._paths import REPO
from tests.unit.qa.test_passes import SEED, SPEC_TEXT

try:
    import tomllib
except ModuleNotFoundError:  # Python 3.10
    import tomli as tomllib

TEMPLATE = REPO / "docs" / "qa" / "finding-template.toml"
S_ITEMS = [i for i in load_manifest(findings.MANIFEST) if i.generated and i.tier == "S"]


@pytest.fixture(scope="module")
def pass_folder(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """`init` over every generated S-tier item of the manifest, with the repository docs."""
    base = tmp_path_factory.mktemp("accepts")
    corpus, runs = base / "corpus", base / "runs"
    runs.mkdir(mode=0o700)
    for item in S_ITEMS:
        generate.generate_item(item, corpus, SEED)
    items = ", ".join(f'"{i.id}"' for i in S_ITEMS)
    text = SPEC_TEXT.replace('corpus_items = ["single-csv-s"]', f"corpus_items = [{items}]")
    text = text.replace(
        'brief = "checklist-pass"', 'brief = "checklist-pass"\ncorpus_item = "single-csv-s"'
    )
    text = text.replace('brief = "doc-walk"', 'brief = "doc-walk"\ncorpus_item = "single-csv-s"')
    docs = base / "docs-src"
    docs.mkdir()
    (docs / "cli-reference.md").write_text((REPO / "docs" / "cli-reference.md").read_text())
    return passes.init(passes.load_spec(text), runs, corpus, docs)


def _context(kind: str) -> findings.HarnessContext:
    example = tomllib.loads(TEMPLATE.read_text())[kind]
    names = {*findings.CONTEXT_FIELDS, "tester"}
    fields = {k: str(v) for k, v in example.items() if k in names}
    return findings.HarnessContext(tester=str(example["id"]).split("-")[0], **fields)  # type: ignore[arg-type]


@pytest.mark.parametrize("kind", sorted(findings.KINDS))
def test_each_template_example_is_accepted_over_the_real_corpus(
    pass_folder: Path, tmp_path: Path, kind: str
) -> None:
    example = tomllib.loads(TEMPLATE.read_text())[kind]
    context = _context(kind)
    candidate = {k: v for k, v in example.items() if k not in findings.CONTEXT_FIELDS}
    needles = (*read_needles((pass_folder / "needles.txt").read_text()), b"token-not-in-docs")
    refusal = RefusalSet.loads((pass_folder / "refusal.json").read_text())
    arts = {"repro.sh": b"decoy run\n"} if findings.KINDS[kind].repro == "required" else {}
    path = findings.write(
        tmp_path, "pass-1", candidate, needles, refusal, context=context, artifacts=arts,
        docs=pass_folder / findings.DOCS_SNAPSHOT,
    )  # fmt: skip
    assert findings.read_record(path.read_text())["kind"] == kind


def test_the_mounted_cli_reference_line_one_passes_and_a_line_past_its_end_does_not(
    pass_folder: Path,
) -> None:
    snapshot = pass_folder / findings.DOCS_SNAPSHOT
    assert findings.doc_ref_ok("docs/cli-reference.md:1", snapshot)
    count = len((snapshot / "cli-reference.md").read_text().splitlines())
    assert not findings.doc_ref_ok(f"docs/cli-reference.md:{count + 1}", snapshot)


def test_an_l1_example_passes_with_its_stamped_checklist_group(
    pass_folder: Path, tmp_path: Path
) -> None:
    example = tomllib.loads(TEMPLATE.read_text())["usability"]
    candidate = {k: v for k, v in example.items() if k not in findings.CONTEXT_FIELDS}
    context = findings.HarnessContext(
        tester="l1", layer="L1", persona="", group="library", platform="linux-x86_64",
        cli_version="1.0.0", engine_version="1.0.0", bundle_digest="sha256:00ab",
        checklist_group="LIB",
    )  # fmt: skip
    needles = (*read_needles((pass_folder / "needles.txt").read_text()), b"token-not-in-docs")
    refusal = RefusalSet.loads((pass_folder / "refusal.json").read_text())
    candidate["id"] = "l1-0123456789ab"
    path = findings.write(
        tmp_path, "pass-1", candidate, needles, refusal, context=context,
        docs=pass_folder / findings.DOCS_SNAPSHOT,
    )  # fmt: skip
    assert findings.read_record(path.read_text())["checklist_group"] == "LIB"


def test_a_bug_finding_publishes_through_the_context_init_wrote(
    pass_folder: Path, tmp_path: Path
) -> None:
    """The template examples build their own context; this one reads the file `init` saved."""
    context = findings.read_context((pass_folder / "contexts" / "l1-lib.toml").read_text())
    example = tomllib.loads(TEMPLATE.read_text())["bug"]
    candidate = {k: v for k, v in example.items() if k not in findings.CONTEXT_FIELDS}
    candidate["id"] = "l1-lib-0123456789ab"
    candidate["coordinate"] = "c12"
    needles = (*read_needles((pass_folder / "needles.txt").read_text()), b"token-not-in-docs")
    refusal = RefusalSet.loads((pass_folder / "refusal.json").read_text())
    path = findings.write(
        tmp_path, "pass-1", candidate, needles, refusal, context=context,
        artifacts={"repro.sh": b"decoy run\n"}, docs=pass_folder / findings.DOCS_SNAPSHOT,
    )  # fmt: skip
    assert findings.read_record(path.read_text())["corpus_item"] == context.corpus_item
