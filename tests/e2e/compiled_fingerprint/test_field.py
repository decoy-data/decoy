"""The compiled pipeline fingerprint in the evidence of a `.decoy` run."""

from __future__ import annotations

import json
import os
import re
import stat
import subprocess
import sys
import tempfile
from pathlib import Path

import pytest

from decoy.__main__ import app
from decoy.cli.evidence import (
    check_manifest,
    compute_manifest_hash,
    manifest_hash_ok,
    verify_manifest_issues,
)
from decoy.cli.exit_codes import EXIT_INPUT
from decoy.cli.io import _pointer
from decoy.cli.manifest import ManifestError
from decoy.cli.run import _evidence, _prepare
from tests.ci_support import MANIFEST_NAME, ci_check
from tests.e2e.compiled_fingerprint._support import (
    FIELD,
    PIPELINE,
    invoke,
    make_project,
    pipeline_text,
    read_manifest,
    runner,
    sha256_hex,
    use_env,
)
from tests.keyed_secret import secret_env

posix_only = pytest.mark.skipif(sys.platform == "win32", reason="POSIX modes and devices")


def _convert_digest(pipeline: Path, *args: str, encoding: str = "utf-8") -> tuple[str, int]:
    """The documented check: `convert -o` to a new file in a fresh 0700 folder."""
    with tempfile.TemporaryDirectory() as folder:
        Path(folder).chmod(0o700)
        out = Path(folder) / "compiled.yaml"
        done = subprocess.run(
            [sys.executable, "-m", "decoy", "convert", str(pipeline), "-o", str(out), *args],
            capture_output=True,
            env={**os.environ, "PYTHONIOENCODING": encoding},
            check=False,
        )
        assert done.returncode == 0, done.stderr
        return sha256_hex(out.read_bytes()), stat.S_IMODE(out.stat().st_mode)


# --- F-1 -------------------------------------------------------------------------------------


@posix_only
def test_the_field_is_the_digest_of_the_convert_output(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = tmp_path / "proj"
    text = pipeline_text(
        'where status != "ñandú"\n    email : redact\n    keep id, country, status'
    )
    pipeline = make_project(root, text)
    use_env(monkeypatch, root)
    invoke("run", PIPELINE, "--evidence-out", "ev.json")

    manifest = read_manifest(root / "ev.json")
    assert re.fullmatch(r"[0-9a-f]{64}", manifest[FIELD])
    digest, mode = _convert_digest(pipeline)
    assert manifest[FIELD] == digest
    assert mode == 0o600
    assert _convert_digest(pipeline, encoding="latin-1")[0] == digest
    assert manifest_hash_ok(manifest)
    invoke("report", "verify", "ev.json")
    (root / MANIFEST_NAME).write_text(
        f"schema_version: decoy-ci/v1\npipelines:\n  - id: p\n    path: {PIPELINE}\n"
        "checks:\n  evidence:\n    - {id: run, manifest: ev.json}\n",
        encoding="utf-8",
    )
    done = ci_check(root, "--format", "json")
    assert done.returncode == 0, done.stdout + done.stderr


# --- F-2 -------------------------------------------------------------------------------------


def test_a_yaml_run_has_no_such_key(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    root = tmp_path / "proj"
    pipeline = make_project(root)
    use_env(monkeypatch, root)
    yaml_path = pipeline.with_suffix(".yaml")
    invoke("convert", PIPELINE, "-o", str(yaml_path))
    pipeline.unlink()
    invoke("run", str(yaml_path), "--evidence-out", "ev.json")
    assert FIELD not in read_manifest(root / "ev.json")


def test_a_manifest_without_the_field_verifies(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The manifest a `.decoy` run wrote before the field existed: same keys, none of it."""
    root = tmp_path / "proj"
    make_project(root)
    use_env(monkeypatch, root)
    invoke("run", PIPELINE, "--evidence-out", "ev.json")
    old = read_manifest(root / "ev.json")
    del old[FIELD]
    old["manifest_hash"] = compute_manifest_hash(old)
    (root / "ev.json").write_text(json.dumps(old, indent=2), encoding="utf-8")
    assert check_manifest(old) == old
    invoke("report", "verify", "ev.json")


# --- F-3 -------------------------------------------------------------------------------------


def _files(folder: Path) -> set[str]:
    """The names in `folder`, without the lock every side file has beside it."""
    return {p.name for p in folder.iterdir() if not p.name.endswith(".decoy-lock")}


@pytest.mark.parametrize(
    ("args", "writer"),
    [
        ((), "write_attempts"),
        (("--out-dir", "fixed"), "write_attempts"),
        (("--chunked",), "write_attempts"),
        ((), "write_evidence"),
    ],
    ids=["run_folder", "out_dir", "chunked", "in_place_tail"],
)
def test_every_route_writes_the_field_and_no_other_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, args: tuple[str, ...], writer: str
) -> None:
    root = tmp_path / "proj"
    pipeline = make_project(root)
    use_env(monkeypatch, root)
    evidence = tmp_path / "evidence"
    evidence.mkdir()
    if writer == "write_evidence":  # a host with no strict stage
        monkeypatch.setattr(_pointer, "_pointer_supported", lambda: False)
    reached: list[str] = []
    real = getattr(_evidence, writer)
    monkeypatch.setattr(
        _evidence, writer, lambda *a, **k: (reached.append(writer), real(*a, **k))[1]
    )
    invoke("run", PIPELINE, "--evidence-out", str(evidence / "ev.json"), *args)
    assert reached == [writer]
    assert read_manifest(evidence / "ev.json")[FIELD] == _convert_digest(pipeline)[0]
    assert _files(evidence) == {"ev.json"}


@posix_only
@pytest.mark.skipif(not Path("/dev/stdout").exists(), reason="needs /dev/stdout")
def test_a_write_through_destination_gets_the_field(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = tmp_path / "proj"
    pipeline = make_project(root)
    use_env(monkeypatch, root)
    before = _files(root)
    captured = tmp_path / "stdout.json"
    with captured.open("wb") as stream:
        done = subprocess.run(
            [
                sys.executable,
                *("-m", "decoy", "run", PIPELINE, "--no-native", "-q"),
                *("--evidence-out", "/dev/stdout"),
            ],
            stdout=stream,
            stderr=subprocess.PIPE,
            env={**os.environ, **secret_env()},
            check=False,
        )
    assert done.returncode == 0, done.stderr
    assert read_manifest(captured)[FIELD] == _convert_digest(pipeline)[0]
    assert _files(root) - before <= {"out", ".decoy"}


# --- F-5 -------------------------------------------------------------------------------------

CANARY = "zzcanary7"
SCAN = "scan after(regex, integrity: true)"


def _canary_pipelines() -> dict[str, str]:
    subset = f"subset {{\n    start people keys id in [{CANARY!r}]\n    allow dangling\n  }}"
    generated = (
        "decoy 1\n\npipeline {\n  seed 42\n  " + SCAN + "\n"
        '  generate g rows 3 to csv("g.csv") {\n'
        f'    code = constant("{CANARY}")\n  }}\n}}\n'
    )
    return {
        "when": pipeline_text(
            f'email : redact when country != "{CANARY}"\n    keep id, country, status',
            SCAN,
        ),
        "where": pipeline_text(
            f'where status != "{CANARY}"\n    email : redact\n    keep id, country, status',
            SCAN,
        ),
        "subset_keys": pipeline_text(extra=f"{SCAN}\n  {subset}"),
        "constant": generated,
    }


@pytest.mark.parametrize("construct", ["when", "where", "subset_keys", "constant"])
def test_no_evidence_file_holds_a_value_of_the_pipeline(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, construct: str
) -> None:
    root = tmp_path / "proj"
    pipeline = make_project(root, _canary_pipelines()[construct])
    use_env(monkeypatch, root)
    invoke("run", PIPELINE, "--evidence-out", "ev.json", "--integrity-out", "integrity.json")
    with tempfile.TemporaryDirectory() as folder:
        compiled = Path(folder) / "compiled.yaml"
        invoke("convert", str(pipeline), "-o", str(compiled))
        assert CANARY in compiled.read_text(encoding="utf-8")  # the pipeline does hold it
    assert FIELD in read_manifest(root / "ev.json")
    stored = [p for p in (root / ".decoy" / "library").rglob("*") if p.is_file()]
    assert stored
    for path in [root / "ev.json", root / "integrity.json", *stored]:
        assert CANARY.encode() not in path.read_bytes(), path.name


# --- F-6 -------------------------------------------------------------------------------------


def _minimal(**extra: object) -> dict:
    return {
        "schema_version": "cli-evidence/v1",
        "pipeline_path": "p.decoy",
        "pipeline_fingerprint": "sha256:" + "0" * 64,
        "input_fingerprints": {},
        "output_fingerprints": {},
        "manifest_hash": "sha256:" + "0" * 64,
        **extra,
    }


def test_check_manifest_accepts_the_field_and_its_absence() -> None:
    assert check_manifest(_minimal())
    assert check_manifest(_minimal(**{FIELD: "0123456789abcdef" * 4}))


@pytest.mark.parametrize(
    "value",
    ["", "a" * 63, "a" * 65, "A" * 64, "sha256:" + "a" * 64, "a" * 64 + "\n", None, 7],
    ids=["empty", "short", "long", "upper", "prefixed", "newline", "null", "number"],
)
def test_check_manifest_refuses_another_form(value: object) -> None:
    with pytest.raises(ManifestError) as refused:
        check_manifest(_minimal(**{FIELD: value}))
    assert refused.value.kind == "malformed"
    assert FIELD in str(refused.value)


# --- F-8 -------------------------------------------------------------------------------------


def test_the_value_depends_on_the_text_only(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    values = []
    for name, cwd_of, args in (
        ("one", lambda r: r, ()),
        ("two", lambda r: r / "pipelines", ()),
        ("three", lambda r: r, ("--chunked",)),
    ):
        root = tmp_path / name
        pipeline = make_project(root)
        use_env(monkeypatch, cwd_of(root))
        invoke("run", str(pipeline), "--evidence-out", str(root / "ev.json"), *args)
        values.append(read_manifest(root / "ev.json")[FIELD])
    assert len(set(values)) == 1


# --- F-9 -------------------------------------------------------------------------------------


def test_convert_checks_the_layout_as_the_run_did(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = tmp_path / "proj"
    pipeline = make_project(root)
    (root / "decoy.yaml").write_text("kind: other\n", encoding="utf-8")
    use_env(monkeypatch, root)
    build = tmp_path / "build"
    invoke("run", PIPELINE, "--out-dir", str(build), "--evidence-out", "ev.json")
    out = tmp_path / "compiled.yaml"
    invoke("convert", str(pipeline), "--out-dir", str(build), "-o", str(out))
    assert read_manifest(root / "ev.json")[FIELD] == sha256_hex(out.read_bytes())

    refused = runner.invoke(
        app,
        ["convert", str(pipeline), "-o", str(tmp_path / "no.yaml"), "--json"],
    )
    assert refused.exit_code == EXIT_INPUT, refused.output
    assert "layout.project_marker_invalid" in refused.output
    assert not (tmp_path / "no.yaml").exists()


# --- F-10 ------------------------------------------------------------------------------------


def test_both_fingerprints_describe_the_bytes_the_run_parsed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = tmp_path / "proj"
    pipeline = make_project(root)
    use_env(monkeypatch, root)
    first = pipeline.read_bytes()
    compiled_first = _convert_digest(pipeline)[0]
    second = pipeline_text("email : hash\n    keep id, country, status")
    real = _prepare.prepare

    def prepare_then_replace(*args: object) -> None:
        real(*args)
        pipeline.write_text(second, encoding="utf-8")

    monkeypatch.setattr(_prepare, "prepare", prepare_then_replace)
    invoke("run", PIPELINE, "--evidence-out", "ev.json")
    assert pipeline.read_text(encoding="utf-8") == second

    manifest = read_manifest(root / "ev.json")
    assert manifest["pipeline_fingerprint"] == "sha256:" + sha256_hex(first)
    assert manifest[FIELD] == compiled_first
    issues = verify_manifest_issues(manifest, manifest_file=root / "ev.json")
    assert [issue.kind for issue in issues] == ["pipeline_fingerprint_changed"]
