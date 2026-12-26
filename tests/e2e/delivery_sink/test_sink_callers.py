"""C4: `decoy tokenize`, `api.mask()` and `decoy demo` deliver through the sink.

AT-14 (the three outside callers), AT-39 and AT-41. A spy on `DeliverySink.deliver` proves each
caller reaches the stage; before C4 none of them did.
"""

from __future__ import annotations

import stat
import sys
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from unittest import mock

import pytest
import yaml

import decoy
from decoy.__main__ import app
from decoy.cli.exit_codes import EXIT_RUNTIME
from decoy.cli.io import DeliverySink, LayoutError
from tests.e2e.delivery_sink._support import RUN_ID, project, runner
from tests.e2e.test_tokenize_cli import _TOKENIZE_COLS
from tests.e2e.test_tokenize_cli import _pipeline as tokenize_pipeline


@contextmanager
def through_the_sink() -> Iterator[mock.MagicMock]:
    """The real `deliver`, with its calls recorded."""
    real = DeliverySink.deliver
    with mock.patch.object(DeliverySink, "deliver", autospec=True, side_effect=real) as spy:
        yield spy


def tokenize_project(tmp_path: Path) -> tuple[Path, Path, Path]:
    """A project whose tokenize target is relative, so the run opens a run folder."""
    root = tmp_path / "proj"
    root.mkdir()
    (root / "decoy.yaml").write_text("kind: decoy-project/v1\n", encoding="utf-8")
    cfg = tokenize_pipeline(root, _TOKENIZE_COLS)
    doc = yaml.safe_load(cfg.read_text(encoding="utf-8"))
    doc["targets"]["people"]["path"] = "tokenized.csv"
    cfg.write_text(yaml.safe_dump(doc), encoding="utf-8")
    return root, cfg, root / "tokens.db"


def run_folders(root: Path) -> list[Path]:
    return sorted(p for p in (root / "out").glob("*/*") if RUN_ID.fullmatch(p.name))


def test_at14_tokenize_delivers_through_the_sink(tmp_path: Path) -> None:
    root, cfg, vault = tokenize_project(tmp_path)
    with through_the_sink() as spy:
        result = runner.invoke(app, ["tokenize", str(cfg), "--vault", str(vault)])
    assert result.exit_code == 0, result.output
    assert spy.call_count == 1
    (folder,) = run_folders(root)
    assert (folder / "tokenized.csv").is_file()
    assert (folder.parent / "LATEST").read_text(encoding="utf-8").strip() == folder.name
    assert stat.S_IMODE(folder.stat().st_mode) == 0o700


def test_at14_api_mask_delivers_every_table_through_the_sink(tmp_path: Path) -> None:
    _root, yml = project(tmp_path, targets="absolute")
    with through_the_sink() as spy:
        decoy.mask(config=str(yml))
    assert spy.call_count == 1
    assert sorted(p.name for p in (tmp_path / "abs").glob("*.csv")) == ["t1.csv", "t2.csv"]


def test_at14_demo_delivers_through_the_sink(tmp_path: Path) -> None:
    with through_the_sink() as spy:
        result = runner.invoke(app, ["demo", "--dir", str(tmp_path / "demo")])
    assert result.exit_code == 0, result.output
    assert spy.call_count == 1
    assert (tmp_path / "demo" / "customers_masked.csv").is_file()


def test_at39_api_mask_refuses_outputs_in_two_folders_at_open(tmp_path: Path) -> None:
    _root, yml = project(tmp_path, targets="absolute")
    out = {"t1": tmp_path / "one" / "t1.csv", "t2": tmp_path / "two" / "t2.csv"}
    with pytest.raises(Exception) as caught:
        decoy.mask(config=str(yml), out=out)
    assert getattr(caught.value, "code", None) == "layout.delivery_root_split"
    assert not any(p.exists() for p in out.values())


def test_at39_api_mask_refuses_a_nested_relative_out(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _root, yml = project(tmp_path, targets="absolute")
    monkeypatch.chdir(tmp_path)
    with pytest.raises(Exception) as caught:
        decoy.mask(config=str(yml), out={"t1": "nested/t1.csv", "t2": "t2.csv"})
    assert getattr(caught.value, "code", None) == "layout.delivery_root_split"
    assert not (tmp_path / "nested").exists() and not (tmp_path / "t2.csv").exists()


def test_at41_tokenize_commits_the_token_map_before_the_outputs_are_visible(
    tmp_path: Path,
) -> None:
    from decoy.cli._token_vault import LocalTokenVault

    root, cfg, vault = tokenize_project(tmp_path)
    events: list[str] = []
    real_commit, real_deliver = LocalTokenVault.commit, DeliverySink.deliver

    def commit(self) -> None:
        events.append("commit")
        assert not list(root.glob("out/*/*/tokenized.csv")), "output visible before the commit"
        real_commit(self)

    def deliver(self, decision, ledger):
        events.append("deliver")
        return real_deliver(self, decision, ledger)

    with (
        mock.patch.object(LocalTokenVault, "commit", commit),
        mock.patch.object(DeliverySink, "deliver", deliver),
    ):
        result = runner.invoke(app, ["tokenize", str(cfg), "--vault", str(vault)])
    assert result.exit_code == 0, result.output
    assert events == ["commit", "deliver"]


def test_at41_a_failed_publish_leaves_the_prior_mappings(tmp_path: Path) -> None:
    from decoy.cli._token_vault import LocalTokenVault

    root, cfg, vault = tokenize_project(tmp_path)
    assert runner.invoke(app, ["tokenize", str(cfg), "--vault", str(vault)]).exit_code == 0
    with LocalTokenVault(vault, create=False) as before:
        prior = before.count()
    assert prior > 0
    (folder,) = run_folders(root)
    kept = (folder / "tokenized.csv").read_bytes()

    def refuse(self, decision, ledger):
        raise OSError(28, "no space")

    with mock.patch.object(DeliverySink, "deliver", refuse):
        result = runner.invoke(app, ["tokenize", str(cfg), "--vault", str(vault)])
    assert result.exit_code == EXIT_RUNTIME, result.output
    with LocalTokenVault(vault, create=False) as after:
        assert after.count() >= prior
    assert (folder / "tokenized.csv").read_bytes() == kept
    assert run_folders(root) == [folder]


def _relative_split_config(tmp_path: Path) -> Path:
    """A config whose two targets are relative and sit in two folders of the config's folder."""
    _root, yml = project(tmp_path, targets="absolute")
    doc = yaml.safe_load(yml.read_text(encoding="utf-8"))
    for name, rel in (("t1", "one/a.csv"), ("t2", "two/b.csv")):
        doc["targets"][name]["path"] = rel
    yml.write_text(yaml.safe_dump(doc), encoding="utf-8")
    return yml


def _tree(folder: Path) -> list[str]:
    return sorted(p.relative_to(folder).as_posix() for p in folder.rglob("*"))


def test_at39_api_mask_refuses_relative_targets_in_two_folders(tmp_path: Path) -> None:
    yml = _relative_split_config(tmp_path)
    before = _tree(yml.parent)
    with pytest.raises(LayoutError) as caught:
        decoy.mask(config=str(yml))
    assert caught.value.code == "layout.delivery_root_split"
    assert _tree(yml.parent) == before, "a file or a stage was left behind"


def test_at39_api_mask_keeps_one_subfolder_and_a_parent_reference(tmp_path: Path) -> None:
    _root, yml = project(tmp_path, targets="absolute")
    doc = yaml.safe_load(yml.read_text(encoding="utf-8"))
    doc["targets"]["t1"]["path"] = "sub/a.csv"
    doc["targets"]["t2"]["path"] = "sub/b.csv"
    yml.write_text(yaml.safe_dump(doc), encoding="utf-8")
    decoy.mask(config=str(yml))
    assert sorted(p.name for p in (yml.parent / "sub").glob("*.csv")) == ["a.csv", "b.csv"]
    doc["targets"]["t1"]["path"] = "../up/a.csv"
    doc["targets"]["t2"]["path"] = "../up/b.csv"
    yml.write_text(yaml.safe_dump(doc), encoding="utf-8")
    decoy.mask(config=str(yml))
    assert sorted(p.name for p in (yml.parent.parent / "up").glob("*.csv")) == ["a.csv", "b.csv"]


def test_at39_tokenize_out_dir_keeps_nested_targets_in_the_one_folder(tmp_path: Path) -> None:
    """`--out-dir` is the delivery root, so nested relative targets are not a split."""
    _root, cfg, vault = tokenize_project(tmp_path)
    doc = yaml.safe_load(cfg.read_text(encoding="utf-8"))
    doc["targets"]["people"]["path"] = "one/a.csv"
    cfg.write_text(yaml.safe_dump(doc), encoding="utf-8")
    out = tmp_path / "chosen"
    result = runner.invoke(
        app, ["tokenize", str(cfg), "--vault", str(vault), "--out-dir", str(out)]
    )
    assert result.exit_code == 0, result.output
    assert (out / "one" / "a.csv").is_file()


@pytest.mark.skipif(sys.platform == "win32", reason="the strict stage is POSIX only")
def test_tokenize_says_that_its_run_is_not_the_latest(tmp_path: Path) -> None:
    root, cfg, vault = tokenize_project(tmp_path)
    assert runner.invoke(app, ["tokenize", str(cfg), "--vault", str(vault)]).exit_code == 0
    (first,) = run_folders(root)
    (first.parent / "LATEST").write_text("99990101T000000000000Z-deadbeef\n", encoding="utf-8")
    result = runner.invoke(app, ["tokenize", str(cfg), "--vault", str(root / "second.db")])
    assert result.exit_code == 0, result.output
    assert " ".join(result.output.split()).count("LATEST names a run with a later id") == 1
    assert len(run_folders(root)) == 2
