"""A run that is refused never writes `--result` onto a file the run reads or writes."""

from __future__ import annotations

from pathlib import Path

import pytest
import yaml

from tests.e2e.output_contract._project import decoy, document


def _config(project: Path) -> dict:
    return yaml.safe_load((project / "pipelines" / "p" / "pipeline.yaml").read_text("utf-8"))


def _save(project: Path, config: dict) -> None:
    (project / "pipelines" / "p" / "pipeline.yaml").write_text(yaml.safe_dump(config), "utf-8")


def _key_file(project: Path) -> str:
    path = project / "key.secret"
    path.write_text("b" * 64, "utf-8")
    path.chmod(0o600)
    config = _config(project)
    config["global_settings"]["mask_secret_ref"] = f"file:{path}"
    _save(project, config)
    return str(path)


def _latest(project: Path) -> str:
    assert decoy("run", "p").exit_code == 0
    return str(project / "out" / "p" / "LATEST")


def _snapshot(project: Path) -> str:
    path = project / "shape.json"
    path.write_text('{"kept": true}', "utf-8")
    config = _config(project)
    column = {"name": "n", "type": "statistical", "snapshot_file": str(path)}
    config["tables"].append({"name": "g", "row_count": 2, "generate_columns": [column]})
    config["targets"]["g"] = {"type": "file", "format": "csv", "path": "g.csv"}
    _save(project, config)
    return str(path)


def _vault(project: Path) -> str:
    path = project / "vault.db"
    path.write_bytes(b"kept vault bytes")
    return str(path)


_PROTECTED = {
    "pipeline": lambda project: str(project / "pipelines" / "p" / "pipeline.yaml"),
    "source": lambda project: str(project / "p.csv"),
    "vault": _vault,
    "key file": _key_file,
    "latest": _latest,
    "snapshot": _snapshot,
}


@pytest.mark.parametrize("kind", sorted(_PROTECTED))
def test_a_refused_run_leaves_a_protected_file_byte_identical(kind: str, project: Path) -> None:
    onto = Path(_PROTECTED[kind](project))
    before = onto.read_bytes()
    extra = ("--vault", str(onto)) if kind == "vault" else ()
    result = decoy("run", "p", "--out-dir", "no/such/x", "--result", str(onto), "--json", *extra)
    assert result.exit_code == 1, result.output
    assert onto.read_bytes() == before
    assert document(result)["result_status"]["file"] == "failed", result.stdout


def test_a_refused_run_writes_a_new_result_file(project: Path) -> None:
    result = decoy("run", "p", "--out-dir", "no/such/x", "--result", "r.json", "--json")
    assert result.exit_code == 1, result.output
    assert (project / "r.json").is_file(), result.stdout


def test_a_pipeline_that_does_not_parse_replaces_no_file(project: Path) -> None:
    (project / "broken.yaml").write_text("version: [", "utf-8")
    before = (project / "p.csv").read_bytes()
    result = decoy("run", "broken.yaml", "--result", "p.csv", "--json")
    assert result.exit_code == 1, result.output
    assert (project / "p.csv").read_bytes() == before
