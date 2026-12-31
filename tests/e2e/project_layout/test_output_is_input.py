"""A typed output that is a file the command reads is refused.

`unmask`, `detokenize`, `report render|show|integrity|fidelity`, `validate compile`, `fit` and
`ci check` refuse with `layout.output_path_is_source` before anything is written or a key is
read. "Same file" is the rule of a run: spelling, `..`, symlinks, hard links and case folding
where the disk folds.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from collections.abc import Iterator
from pathlib import Path

import pandas as pd
import pytest
import yaml
from typer.testing import CliRunner

from decoy.__main__ import app
from decoy._safe_messages import STRICT_PLAIN_TEXT
from decoy.cli.exit_codes import EXIT_INPUT, EXIT_OK
from tests.keyed_secret import TEST_MASK_SECRET, TEST_MASK_SECRET_ENV, TEST_MASK_SECRET_REF
from tests.native_waiver import waive_companion_requirement

runner = CliRunner()
CODE = "layout.output_path_is_source"
posix_only = pytest.mark.skipif(sys.platform == "win32", reason="symlinks need POSIX here")
SOURCE = "card,email\n4111111111111111,a@example.com\n4222222222222,b@example.com\n"


def _pipeline(columns: list[dict], target: Path, secret: str) -> str:
    return yaml.safe_dump(
        {
            "version": 2,
            "global_settings": {"seed": 3, "mask_secret_ref": secret},
            "sources": {
                "a": {"type": "file", "path": "in.csv", "format": "csv", "has_header": True}
            },
            "tables": [{"name": "a", "columns": columns}],
            "targets": {"a": {"type": "file", "format": "csv", "path": str(target)}},
        }
    )


def _ok(*args: str) -> None:
    result = runner.invoke(app, list(args))
    assert result.exit_code == EXIT_OK, result.output


def _build(folder: Path, secret: str) -> None:
    """A source, a masking and a tokenize pipeline, and what their runs write, in `folder`."""
    (folder / "in.csv").write_text(SOURCE, encoding="utf-8")
    fpe = {"charset": "digits"}
    mask = [
        {"name": "card", "strategy": "fpe", "namespace": "n", "provider_config": fpe},
        {"name": "email", "strategy": "redact", "vault": True, "namespace": "m"},
    ]
    token = [
        {"name": "card", "strategy": "passthrough"},
        {"name": "email", "strategy": "tokenize", "namespace": "e"},
    ]
    (folder / "p.yaml").write_text(_pipeline(mask, folder / "masked.csv", secret), encoding="utf-8")
    (folder / "t.yaml").write_text(_pipeline(token, folder / "tok.csv", secret), encoding="utf-8")
    (folder / "policy.yaml").write_text("mode: report\n", encoding="utf-8")
    (folder / "old.csv").write_text("kept\n", encoding="utf-8")
    _ok("run", "p.yaml", "--vault", "v.bin", "--evidence-out", "ev.json")
    _ok("tokenize", "t.yaml", "--vault", "tok.db")
    (folder / ".decoy-ci.yaml").write_text(
        "schema_version: decoy-ci/v1\npipelines: [{id: a, path: p.yaml}]\n", encoding="utf-8"
    )


@pytest.fixture(scope="module")
def built(tmp_path_factory) -> tuple[Path, Path]:
    """The runs of `_build`, done once: (the folder tests work in, an untouched copy of it).

    The evidence manifest and the library record name files by absolute path, so every test has to
    work in the folder the runs ran in. `work` puts it back from the copy before each test.
    """
    folder, pristine = tmp_path_factory.mktemp("work"), tmp_path_factory.mktemp("pristine")
    with pytest.MonkeyPatch.context() as patch:
        # What `tests/conftest.py` does for each test, which a module fixture runs before.
        waive_companion_requirement(patch)
        patch.setenv(STRICT_PLAIN_TEXT, "1")
        patch.setenv("TMPDIR", str(tmp_path_factory.mktemp("scratch")))
        patch.chdir(folder)
        patch.setenv(TEST_MASK_SECRET_ENV, TEST_MASK_SECRET)
        _build(folder, TEST_MASK_SECRET_REF)
    shutil.copytree(folder, pristine, dirs_exist_ok=True)
    return folder, pristine


@pytest.fixture
def work(built: tuple[Path, Path], monkeypatch, mask_secret) -> Iterator[Path]:
    """The built folder, fresh for this test, as the current folder."""
    folder, pristine = built
    before = _tree(pristine)
    shutil.rmtree(folder)
    shutil.copytree(pristine, folder)
    monkeypatch.chdir(folder)
    yield folder
    assert _tree(pristine) == before, "a test reached the untouched copy"


def _tree(root: Path) -> dict[str, bytes]:
    return {str(p.relative_to(root)): p.read_bytes() for p in root.rglob("*") if p.is_file()}


UNMASK = ["unmask", "p.yaml", "masked.csv", "--vault", "v.bin", "--same-run"]
DETOK = ["detokenize", "t.yaml", "tok.csv", "--vault", "tok.db"]
INTEGRITY = ["report", "integrity", "masked.csv", "--source", "in.csv", "--config", "p.yaml"]
FIDELITY = ["report", "fidelity", "in.csv", "masked.csv", "--config", "p.yaml"]
FIDELITY += ["--policy", "policy.yaml"]
COMPILE = ["validate", "compile", "p.yaml"]
FIT = ["fit", "--has-header", "in.csv"]
CI = ["ci", "check", "--context", "pre-commit"]

REFUSED = [
    *[(UNMASK, name) for name in ("masked.csv", "in.csv", "v.bin", "p.yaml")],
    *[(DETOK, name) for name in ("tok.csv", "in.csv", "tok.db", "t.yaml")],
    (["report", "render", "ev.json"], "ev.json"),
    (["report", "show", "ev.json", "--format", "html"], "ev.json"),
    *[(INTEGRITY, name) for name in ("masked.csv", "in.csv", "p.yaml")],
    *[(FIDELITY, name) for name in ("in.csv", "masked.csv", "p.yaml", "policy.yaml")],
    (COMPILE, "p.yaml"),
    (COMPILE, "in.csv"),
    (FIT, "in.csv"),
    *[(CI, name) for name in (".decoy-ci.yaml", "p.yaml", "in.csv")],
]


def _refused(root: Path, args: list[str], output: str) -> None:
    before = _tree(root)
    result = runner.invoke(app, [*args, "--output", output])
    assert result.exit_code == EXIT_INPUT, result.output
    flat = "".join(result.output.split())
    assert CODE in flat, result.output
    assert "--output" in flat
    assert "example.com" not in result.output
    assert _tree(root) == before


@pytest.mark.parametrize(("args", "name"), REFUSED, ids=lambda v: v if isinstance(v, str) else v[0])
def test_an_output_on_an_input_is_refused(work: Path, args: list[str], name: str) -> None:
    _refused(work, args, name)


def _spelling(root: Path, name: str, kind: str) -> str:
    """Another name for the file `name` in `root`."""
    file = root / name
    if kind == "absolute":
        return str(file)
    if kind == "dotdot":
        (root / "sub").mkdir()
        return str(Path("sub") / ".." / name)
    if kind == "symlink":
        (root / "link.csv").symlink_to(file)
        return "link.csv"
    if kind == "folder-symlink":
        (root / "alias").symlink_to(root, target_is_directory=True)
        return str(Path("alias") / name)
    if kind == "hardlink":
        os.link(file, root / "hard.csv")
        return "hard.csv"
    assert kind == "case"
    if not (root / name.upper()).exists():
        pytest.skip("the disk tells letter case apart")
    return name.upper()


@pytest.mark.parametrize("name", ["masked.csv", "in.csv", "v.bin", "p.yaml"])
@pytest.mark.parametrize(
    "kind",
    [
        "absolute",
        "dotdot",
        pytest.param("symlink", marks=posix_only),
        pytest.param("folder-symlink", marks=posix_only),
        "hardlink",
        "case",
    ],
)
def test_unmask_refuses_another_spelling_of_an_input(work: Path, name: str, kind: str) -> None:
    _refused(work, UNMASK, _spelling(work, name, kind))


def test_unmask_refuses_before_a_key_is_read(work: Path, monkeypatch) -> None:
    def _no_key(*_args, **_kwargs):
        raise AssertionError("a key was read before the refusal")

    monkeypatch.setattr("decoy._mask_secret.admitted_key_provider", _no_key)
    monkeypatch.setattr("decoy.cli.unmask.read_file", _no_key)
    _refused(work, UNMASK, "in.csv")


def test_unmask_refuses_a_default_output_that_is_a_source(work: Path) -> None:
    (work / "in.csv").rename(work / "masked.unmasked.csv")
    text = (work / "p.yaml").read_text(encoding="utf-8")
    (work / "p.yaml").write_text(text.replace("in.csv", "masked.unmasked.csv"), encoding="utf-8")
    before = _tree(work)
    result = runner.invoke(app, UNMASK)
    assert result.exit_code == EXIT_INPUT, result.output
    assert CODE in "".join(result.output.split())
    assert _tree(work) == before


def test_the_json_refusal_carries_the_code(work: Path) -> None:
    result = runner.invoke(app, [*UNMASK, "--output", "in.csv", "--json"])
    assert result.exit_code == EXIT_INPUT, result.output
    assert CODE in result.output
    assert "sources.a.path" in result.output


LEGAL = [UNMASK, DETOK, ["report", "render", "ev.json"], INTEGRITY, FIDELITY, COMPILE, FIT, CI]
LEGAL.append(["report", "show", "ev.json", "--format", "html"])


@pytest.mark.parametrize("output", ["new.csv", "old.csv"])
@pytest.mark.parametrize("args", LEGAL, ids=lambda v: " ".join(v[:2]))
def test_a_new_file_and_an_unrelated_file_are_written(
    work: Path, args: list[str], output: str
) -> None:
    before = _tree(work)
    result = runner.invoke(app, [*args, "--output", output])
    assert CODE not in "".join(result.output.split()), result.output
    after = _tree(work)
    assert after[output] != before.get(output), result.output
    assert {k: after[k] for k in before if k != output} == {
        k: v for k, v in before.items() if k != output
    }


def test_ci_check_writes_to_stdout(work: Path) -> None:
    result = runner.invoke(app, [*CI, "--output", "-"])
    assert CODE not in result.output
    assert "decoy-ci-report/v1" in result.output


def test_ci_check_refuses_a_debug_log_on_a_pipeline(work: Path) -> None:
    before = _tree(work)
    result = runner.invoke(app, [*CI, "--unsafe-debug-log", "p.yaml"])
    assert result.exit_code == EXIT_INPUT, result.output
    assert CODE in "".join(result.output.split())
    assert _tree(work) == before


def test_tokenize_refuses_a_vault_that_is_an_input(work: Path) -> None:
    for name in ("in.csv", "t.yaml"):
        before = _tree(work)
        result = runner.invoke(app, ["tokenize", "t.yaml", "--vault", name])
        assert result.exit_code == EXIT_INPUT, result.output
        assert "layout.output_path_collision" in "".join(result.output.split())
        assert _tree(work) == before


@pytest.mark.parametrize("name", ["in.csv", "p.yaml"])
def test_subset_writes_nothing_over_an_input(work: Path, name: str) -> None:
    subset = yaml.safe_load((work / "p.yaml").read_text(encoding="utf-8"))
    pd.read_csv(work / "in.csv", dtype=str).to_parquet(work / "in.parquet")
    subset["sources"]["a"] = {"type": "file", "path": "in.parquet", "format": "parquet"}
    subset["targets"]["a"] = {"type": "file", "format": "parquet", "path": "out.parquet"}
    subset["tables"][0]["columns"] = [
        {"name": n, "strategy": "passthrough"} for n in ("card", "email")
    ]
    subset["subset"] = {
        "seeds": [{"table": "a", "mode": "sample", "key_columns": ["card"], "count": 1}]
    }
    (work / "s.yaml").write_text(yaml.safe_dump(subset), encoding="utf-8")
    before = _tree(work)
    for output in (name, "in.parquet", "s.yaml", "."):
        result = runner.invoke(app, ["subset", "s.yaml", "--output", output])
        assert result.exit_code != EXIT_OK, result.output
        assert _tree(work) == before


def _without_engine(
    work: Path, *args: str, engine: str = "raise ImportError('blocked')"
) -> subprocess.CompletedProcess[str]:
    """`decoy` in a child whose `decoy_engine` cannot be imported."""
    probe = work / "probe"
    probe.mkdir(exist_ok=True)
    (probe / "decoy_engine.py").write_text(engine + "\n", encoding="utf-8")
    path = os.pathsep.join(filter(None, [str(probe), os.environ.get("PYTHONPATH")]))
    return subprocess.run(
        [sys.executable, "-m", "decoy", "--no-update-check", *args],
        capture_output=True,
        text=True,
        env={**os.environ, "PYTHONPATH": path, "DECOY_HOME": str(work / "probe" / "home")},
        check=False,
    )


def test_ci_check_still_reports_without_the_engine(tmp_path: Path) -> None:
    pipeline = "sources: {a: {type: file, path: in.csv}}\n"
    (tmp_path / "p.yaml").write_text(pipeline, encoding="utf-8")
    manifest = tmp_path / "ci.yaml"
    manifest.write_text(
        "schema_version: decoy-ci/v1\npipelines: [{id: a, path: p.yaml}]\n", encoding="utf-8"
    )
    args = ["ci", "check", str(manifest), "--output"]
    _without_engine(tmp_path, *args, str(tmp_path / "report.json"))
    assert "decoy-ci-report/v1" in (tmp_path / "report.json").read_text(encoding="utf-8")
    refused = _without_engine(tmp_path, *args, str(tmp_path / "p.yaml"))
    assert refused.returncode != EXIT_OK
    assert (tmp_path / "p.yaml").read_text(encoding="utf-8") == pipeline


def _second_source(path: str):
    """A pipeline that loads, with a second source whose path cannot be resolved."""

    def _edit(text: str) -> str:
        config = yaml.safe_load(text)
        config["sources"]["b"] = {"type": "file", "path": path, "format": "csv"}
        return yaml.safe_dump(config)

    return _edit


# Each makes the list of a pipeline's sources raise; the comment names what is raised.
UNLISTABLE = {
    "unparseable": lambda _text: "a: [\n",  # ConfigFileError
    "nul-path": _second_source("x\0y"),  # ValueError
    "surrogate-path": _second_source("\ud800"),  # UnicodeEncodeError, a ValueError
    "link-loop": _second_source("loop/x"),  # RuntimeError
}
# An engine that cannot be imported raises its own error where the pipeline loads.
ENGINE_BREAKS = {
    "engine-import": "raise ImportError('blocked')",
    "engine-oserror": "raise OSError('blocked')",
    "engine-valueerror": "raise ValueError('blocked')",
    "engine-truncated": "x = (",  # SyntaxError
}
OVER_SOURCE = {
    "unmask": UNMASK,
    "detokenize": DETOK,
    "integrity": INTEGRITY,
    "fidelity": FIDELITY,
    "compile": COMPILE,
    "ci": CI,
}


# The pipeline loads and only the list of its sources cannot be made.
SOURCES_UNLISTABLE = ("nul-path", "surrogate-path", "link-loop")


@posix_only
@pytest.mark.parametrize("broken", [*UNLISTABLE, *ENGINE_BREAKS])
@pytest.mark.parametrize("command", OVER_SOURCE)
def test_a_source_is_kept_when_the_sources_cannot_be_listed(
    work: Path, command: str, broken: str
) -> None:
    if command == "ci" and broken not in SOURCES_UNLISTABLE:
        return  # `ci check` reports on a pipeline that does not load; see the test below
    args = [*OVER_SOURCE[command], "--output", "in.csv"]
    source = (work / "in.csv").read_bytes()
    if broken in ENGINE_BREAKS:
        result = _without_engine(work, *args, engine=ENGINE_BREAKS[broken])
        code, shown = result.returncode, result.stdout + result.stderr
    else:
        (work / "loop").symlink_to("loop")
        for name in ("p.yaml", "t.yaml"):
            text = (work / name).read_text(encoding="utf-8")
            (work / name).write_text(UNLISTABLE[broken](text), encoding="utf-8")
        ran = runner.invoke(app, args)
        code, shown = ran.exit_code, ran.output
    assert (work / "in.csv").read_bytes() == source, shown
    assert code != EXIT_OK, shown


@posix_only
@pytest.mark.parametrize("broken", ["nul-path", "surrogate-path", "link-loop"])
def test_a_new_output_is_written_when_the_sources_cannot_be_listed(work: Path, broken: str) -> None:
    (work / "loop").symlink_to("loop")
    text = (work / "p.yaml").read_text(encoding="utf-8")
    (work / "p.yaml").write_text(UNLISTABLE[broken](text), encoding="utf-8")
    result = runner.invoke(app, [*UNMASK, "--output", "new.csv"])
    assert result.exit_code == EXIT_OK, result.output
    assert (work / "new.csv").is_file()


def test_ci_check_replaces_an_old_report_when_a_pipeline_does_not_load(work: Path) -> None:
    (work / "p.yaml").write_text(UNLISTABLE["unparseable"](""), encoding="utf-8")
    (work / "report.json").write_text("an earlier report", encoding="utf-8")
    result = runner.invoke(app, [*CI, "--output", "report.json"])
    assert CODE not in "".join(result.output.split()), result.output
    assert "decoy-ci-report/v1" in (work / "report.json").read_text(encoding="utf-8")


def _run_output(tmp_path: Path) -> tuple[Path, Path, Path]:
    """A project run; returns the source, the masked file and the run's reports folder."""
    root = tmp_path / "proj"
    (root / "pipelines" / "orders").mkdir(parents=True)
    (root / "decoy.yaml").write_text("kind: decoy-project/v1\n", encoding="utf-8")
    src = root / "a.csv"
    src.write_text("email\na@example.com\nb@example.com\n", encoding="utf-8")
    config = {
        "version": 2,
        "global_settings": {"seed": 3},
        "sources": {"a": {"type": "file", "path": str(src), "format": "csv", "has_header": True}},
        "tables": [{"name": "a", "columns": [{"name": "email", "strategy": "redact"}]}],
        "targets": {"a": {"type": "file", "format": "csv", "path": "masked.csv"}},
    }
    pipeline = root / "pipelines" / "orders" / "pipeline.yaml"
    pipeline.write_text(yaml.safe_dump(config), encoding="utf-8")
    _ok("run", str(pipeline))
    (masked,) = (root / "out" / "orders").glob("[0-9]*/masked.csv")
    (masked.parent / "reports").mkdir(mode=0o700)
    return src, masked, masked.parent / "reports"


@pytest.mark.parametrize("kind", ["integrity", "fidelity"])
def test_a_default_report_path_that_is_a_source_is_refused(tmp_path: Path, kind: str) -> None:
    src, masked, reports = _run_output(tmp_path)
    held = reports / f"{kind}.json"
    held.write_bytes(src.read_bytes())
    args = [str(masked), "--source", str(held)] if kind == "integrity" else [str(held), str(masked)]
    result = runner.invoke(app, ["report", kind, *args])
    assert result.exit_code == EXIT_INPUT, result.output
    assert CODE in "".join(result.output.split()), result.output
    assert held.read_bytes() == src.read_bytes()


@pytest.mark.parametrize("kind", ["absolute", "dotdot", "hardlink", "case"])
def test_another_name_for_the_source_is_refused_without_a_run(
    tmp_path: Path, monkeypatch, kind: str
) -> None:
    """Needs no run and no vault, so it holds on every platform."""
    monkeypatch.chdir(tmp_path)
    (tmp_path / "in.csv").write_text(SOURCE, encoding="utf-8")
    _refused(tmp_path, ["fit", "--has-header", "in.csv"], _spelling(tmp_path, "in.csv", kind))


def _key_file(work: Path) -> Path:
    key = work / "mask.key"
    key.write_bytes(b"k" * 40)
    key.chmod(0o600)
    return key


def _edit(path: Path, change) -> None:
    config = yaml.safe_load(path.read_text(encoding="utf-8"))
    change(config)
    path.write_text(yaml.safe_dump(config), encoding="utf-8")


def _set_secret(work: Path, name: str, ref: str | None) -> None:
    def change(config: dict) -> None:
        config["global_settings"].pop("mask_secret_ref")
        if ref is not None:
            config["global_settings"]["mask_secret_ref"] = ref

    _edit(work / name, change)


def _refused_run(work: Path, args: list[str], *kept: Path) -> str:
    before = {path: path.read_bytes() for path in kept}
    result = runner.invoke(app, args)
    assert result.exit_code == EXIT_INPUT, result.output
    flat = "".join(result.output.split())
    assert CODE in flat, result.output
    assert {path: path.read_bytes() for path in kept} == before
    return flat


@pytest.mark.parametrize("given", ["yaml", "flag"])
def test_unmask_keeps_the_key_file(work: Path, given: str) -> None:
    key = _key_file(work)
    _set_secret(work, "p.yaml", f"file:{key}" if given == "yaml" else None)
    flag = [] if given == "yaml" else ["--mask-secret", f"file:{key}"]
    shown = _refused_run(work, [*UNMASK, *flag, "--output", "mask.key"], key)
    assert "maskkeyfile" in shown


def test_detokenize_keeps_the_key_file(work: Path) -> None:
    key = _key_file(work)
    _set_secret(work, "t.yaml", f"file:{key}")
    _refused_run(work, [*DETOK, "--output", "mask.key"], key)


@pytest.mark.parametrize("given", ["yaml", "flag"])
@pytest.mark.parametrize("command", ["run", "tokenize"])
def test_a_target_that_is_the_key_file_is_refused(work: Path, command: str, given: str) -> None:
    key = _key_file(work)
    name = "p.yaml" if command == "run" else "t.yaml"
    _set_secret(work, name, f"file:{key}" if given == "yaml" else None)
    _edit(work / name, lambda c: c["targets"]["a"].update(path=str(key)))
    args = [command, name] + (["--vault", "new.db"] if command == "tokenize" else [])
    args += [] if given == "yaml" else ["--mask-secret", f"file:{key}"]
    _refused_run(work, args, key)


@pytest.mark.parametrize("command", ["run", "tokenize"])
def test_a_target_that_is_the_loaded_pipeline_is_refused(work: Path, command: str) -> None:
    name = "p.yaml" if command == "run" else "t.yaml"
    _edit(work / name, lambda c: c["targets"]["a"].update(path=name))
    args = [command, name, "--out-dir", "."]
    args += ["--vault", "new.db"] if command == "tokenize" else []
    _refused_run(work, args, work / name)


def test_compile_keeps_a_snapshot_file_it_reads(work: Path) -> None:
    _ok("fit", "--has-header", "in.csv", "--output", "snap.json")
    config = {
        "version": 2,
        "global_settings": {"seed": 3},
        "tables": [
            {
                "name": "g",
                "row_count": 3,
                "generate_columns": [
                    {"name": "card", "type": "statistical", "snapshot_file": "snap.json"}
                ],
            }
        ],
        "targets": {"g": {"type": "file", "format": "csv", "path": "gen.csv"}},
    }
    (work / "g.yaml").write_text(yaml.safe_dump(config), encoding="utf-8")
    _ok("validate", "compile", "g.yaml", "--output", "plan.yaml")
    _refused(work, ["validate", "compile", "g.yaml"], "snap.json")


@pytest.mark.parametrize("flag", ["--output", "--unsafe-debug-log"])
@pytest.mark.parametrize("name", ["masked.csv", "in.csv", "p.yaml"])
def test_ci_check_keeps_a_file_an_evidence_check_hashes(work: Path, flag: str, name: str) -> None:
    (work / ".decoy-ci.yaml").write_text(
        "schema_version: decoy-ci/v1\npipelines: [{id: a, path: t.yaml}]\n"
        "checks: {evidence: [{id: e, manifest: ev.json}]}\n",
        encoding="utf-8",
    )
    _refused_run(work, [*CI[:2], "--context", "ci", flag, name], work / name)


@pytest.mark.parametrize("mode", ["--json", "--quiet"])
def test_report_show_that_writes_nothing_is_not_refused(work: Path, mode: str) -> None:
    before = _tree(work)
    result = runner.invoke(app, ["report", "show", "ev.json", mode, "--output", "ev.json"])
    assert result.exit_code == EXIT_OK, result.output
    assert _tree(work) == before


def test_an_existing_default_detokenize_output_is_refused_without_its_path(work: Path) -> None:
    (work / "tok.detokenized.csv").write_text("kept\\n", encoding="utf-8")
    result = runner.invoke(app, DETOK)
    assert result.exit_code == EXIT_INPUT, result.output
    flat = "".join(result.output.split())
    assert "detokenize_output_exists" in flat
    assert str(work) not in flat and "tok.detokenized.csv" not in flat


def test_compile_keeps_the_snapshot_of_a_fitted_reference(work: Path) -> None:
    (work / "fanout.json").write_text("{}", encoding="utf-8")
    column = {
        "name": "parent",
        "type": "reference",
        "distribution": "fitted",
        "snapshot_file": "fanout.json",
    }
    config = {"version": 2, "tables": [{"name": "g", "generate_columns": [column]}]}
    (work / "g.yaml").write_text(yaml.safe_dump(config), encoding="utf-8")
    _refused(work, ["validate", "compile", "g.yaml"], "fanout.json")


@pytest.mark.parametrize("flag", ["--output", "--unsafe-debug-log"])
def test_ci_check_writes_a_file_that_only_a_skipped_evidence_check_names(
    work: Path, flag: str
) -> None:
    (work / ".decoy-ci.yaml").write_text(
        "schema_version: decoy-ci/v1\npipelines: [{id: a, path: t.yaml}]\n"
        "checks: {evidence: [{id: e, manifest: ev.json}]}\n",
        encoding="utf-8",
    )
    (work / "masked.csv").unlink()
    result = runner.invoke(app, [*CI, flag, "masked.csv"])
    assert CODE not in "".join(result.output.split()), result.output
    assert (work / "masked.csv").is_file()
