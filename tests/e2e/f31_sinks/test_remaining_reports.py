"""AC3b-2: `report` commands print typed manifest text, never an exception's own words.

Each case injects a marker where the code used to copy exception text (the JSON decoder's `msg`,
a layout error's `message`, a `ManifestError`'s `message`, the `compare_data` RuntimeError) and
checks the refusal itself as well as the command's streams, so a restored producer copy cannot
hide behind a clean consumer. A control per case keeps the ordinary typed sentence.
"""

from __future__ import annotations

import json
import types
from pathlib import Path
from typing import NoReturn
from unittest import mock

import pytest
from typer.testing import CliRunner

from decoy.__main__ import app
from decoy.cli import evidence
from decoy.cli.evidence import ManifestError, build_manifest, manifest_refusal, read_manifest
from decoy.cli.exit_codes import EXIT_INPUT
from decoy.cli.manifest import text as mtext

CANARY = "DECOY_CANARY_F31_AC3B2"
FIXED = "the evidence manifest could not be read"
CODE = "layout.project_not_found"
runner = CliRunner()


def _both(argv: list[str]):
    return runner.invoke(app, [*argv, "--json"]), runner.invoke(app, argv)


def _clean(*results) -> None:
    for r in results:
        assert CANARY not in r.stdout + r.stderr, r.stderr


def _manifest(d: Path, project: bool = False) -> Path:
    """A real `build_manifest` file; `project` writes it inside a Decoy project."""
    d.mkdir(parents=True, exist_ok=True)
    if project:
        (d / "decoy.yaml").write_text("kind: decoy-project/v1\n", encoding="utf-8")
    pipeline = d / "pipeline.yaml"
    pipeline.write_text("version: 2\n", encoding="utf-8")
    (d / "in.csv").write_text("id\n1\n", encoding="utf-8")
    (d / "out.csv").write_text("id\n2\n", encoding="utf-8")
    config = {
        "sources": {"people": {"type": "file", "path": "in.csv"}},
        "targets": {"people": {"type": "file", "format": "csv", "path": "out.csv"}},
        "tables": [{"name": "people", "columns": [{"name": "id", "strategy": "hash"}]}],
    }
    out = d / "ev" / "evidence.json"
    out.parent.mkdir(exist_ok=True)
    manifest = build_manifest(
        pipeline_path=pipeline,
        config_dict=config,
        run_result={"row_counts": {"people": 1}},
        cli_version="0",
        engine_version="0",
        key_label="label",
        warnings=[],
        timings=[],
        engine_warnings=[],
        project_root=d if project else None,
        evidence_path=out if project else None,
    )
    out.write_text(json.dumps(manifest), encoding="utf-8")
    return out


# --- read_manifest: the decoder's message is replaced by a fixed reason ------------------------


def _parse_text(path: Path) -> str:
    """The parse refusal for `path`: its name when the whole path passes the path rule, else none."""
    from decoy._safe_messages import path_text

    if path_text(str(path)) is None:
        return "could not parse the manifest as JSON"
    return f"could not parse {path.name} as JSON: not valid JSON"


def _decoder_error(monkeypatch: pytest.MonkeyPatch) -> None:
    def boom(*_a: object, **_k: object) -> NoReturn:
        raise json.JSONDecodeError(CANARY, "doc", 0)

    shim = types.SimpleNamespace(**vars(json))
    shim.loads = boom
    monkeypatch.setattr(evidence, "_json", shim)


def test_unparsable_manifest_refusal_has_a_fixed_reason(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Mutation: put `exc.msg` back in the `read_manifest` parse refusal."""
    file = _manifest(tmp_path / "a")
    _decoder_error(monkeypatch)
    with pytest.raises(ManifestError) as caught:
        read_manifest(file)
    assert CANARY not in caught.value.message
    assert CANARY not in manifest_refusal(caught.value)
    assert manifest_refusal(caught.value) == _parse_text(file)
    as_json, human = _both(["report", "show", str(file)])
    assert as_json.exit_code == human.exit_code == EXIT_INPUT
    _clean(as_json, human)
    assert json.loads(as_json.stdout)["error"] == manifest_refusal(caught.value)
    assert manifest_refusal(caught.value) in " ".join(human.stderr.split())


def test_really_invalid_json_gets_the_same_fixed_reason(tmp_path: Path) -> None:
    """Control: a real syntax error in a real file."""
    bad = tmp_path / "bad.json"
    bad.write_text("{not json", encoding="utf-8")
    with pytest.raises(ManifestError) as caught:
        read_manifest(bad)
    assert manifest_refusal(caught.value) == _parse_text(bad)
    assert caught.value.kind == "unreadable"


def test_url_shaped_file_shows_no_location(tmp_path: Path) -> None:
    bad = tmp_path / "https:" / "h" / "hook" / "zqsentinelqz"
    bad.parent.mkdir(parents=True)
    bad.write_text("{not json", encoding="utf-8")
    with pytest.raises(ManifestError) as caught:
        read_manifest(bad)
    assert manifest_refusal(caught.value) == "could not parse the manifest as JSON"


# --- the whole operand is checked before its base name is shown ---------------------------------


def test_share_shaped_manifest_path_shows_no_file_name(tmp_path: Path) -> None:
    """Mutation: take the base name before the whole operand goes through the path rule."""
    name = "F31_CANARY_NAME"
    real = tmp_path / name
    real.write_text("{", encoding="utf-8")
    operand = "/" + str(real)  # a leading `//` reads as a share, yet reaches the real file
    with pytest.raises(ManifestError) as caught:
        read_manifest(Path(operand))
    assert manifest_refusal(caught.value) == "could not parse the manifest as JSON"
    as_json, human = _both(["report", "show", operand])
    assert as_json.exit_code == human.exit_code == EXIT_INPUT
    for r in (as_json, human):
        assert name not in r.stdout + r.stderr
    assert json.loads(as_json.stdout)["error"] == "could not parse the manifest as JSON"


def test_verify_mismatch_line_shows_no_name_for_a_share_shaped_path(tmp_path: Path) -> None:
    """Mutation: print the base name of the evidence file without the whole-operand check."""
    name = "zqsharenameqz.json"
    src = _manifest(tmp_path / "a")
    moved = tmp_path / name
    moved.write_text(src.read_text(encoding="utf-8"), encoding="utf-8")
    (tmp_path / "a" / "in.csv").write_text("id\n9\n", encoding="utf-8")  # drift
    operand = "/" + str(moved)
    human = runner.invoke(app, ["report", "verify", operand])
    assert human.exit_code == 4  # EXIT_FINDINGS: the drift is found
    assert "fingerprint" in human.stdout + human.stderr
    assert name not in human.stdout + human.stderr, human.stderr


# --- a table key is a name, never schema syntax -------------------------------------------------


def test_star_table_key_is_withheld_in_a_malformed_field(tmp_path: Path) -> None:
    """Mutation: render the field through `loc_text`, which reads `*` as a wildcard."""
    base = json.loads(_manifest(tmp_path / "a").read_text(encoding="utf-8"))
    base["row_counts"]["*"] = "many"
    with pytest.raises(ManifestError) as caught:
        evidence.check_manifest(base)
    assert manifest_refusal(caught.value) == (
        "evidence manifest is malformed: `row_counts.<withheld>` must be an integer."
    )


def test_star_table_key_is_withheld_in_an_outside_project_refusal(tmp_path: Path) -> None:
    """The same key through `resolve_manifest_path`, the other field-naming refusal."""
    file = _manifest(tmp_path / "p", project=True)
    manifest = json.loads(file.read_text(encoding="utf-8"))
    with pytest.raises(ManifestError) as caught:
        evidence.resolve_manifest_path(
            manifest, "../x", manifest_file=file, field=("input_fingerprints", "*", "path")
        )
    assert manifest_refusal(caught.value) == (
        "evidence manifest is malformed: `input_fingerprints.<withheld>.path` must name a file "
        'inside the project, written with "/".'
    )


# --- the exported resolver keeps accepting its old string argument -------------------------------


def test_legacy_string_field_is_one_segment_not_a_run_of_characters(tmp_path: Path) -> None:
    """Mutation: join a string `field` character by character."""
    file = _manifest(tmp_path / "p", project=True)
    manifest = json.loads(file.read_text(encoding="utf-8"))
    for legacy, shown in (("pipeline_path", "pipeline_path"), ("a.b", "<withheld>")):
        with pytest.raises(ManifestError) as caught:
            evidence.resolve_manifest_path(manifest, "../x", manifest_file=file, field=legacy)
        want = (
            f"evidence manifest is malformed: `{shown}` must name a file inside the project, "
            'written with "/".'
        )
        assert manifest_refusal(caught.value) == want
        assert caught.value.kind == "path_outside_project"


# --- implicit project discovery ----------------------------------------------------------------


def test_bare_layout_error_in_discovery_keeps_the_code_not_the_text(tmp_path: Path) -> None:
    """Mutation: put `failure.message` back in the implicit-discovery refusal."""
    from decoy.cli.io import LayoutError

    file = _manifest(tmp_path / "p", project=True)
    with mock.patch.object(evidence, "find_project", side_effect=LayoutError(CODE, CANARY)):
        with pytest.raises(ManifestError) as caught:
            read_manifest(file)
        assert caught.value.kind == CODE
        assert CANARY not in caught.value.message
        assert manifest_refusal(caught.value) == f"{CODE}: LayoutError"
        as_json, human = _both(["report", "show", str(file)])
    assert as_json.exit_code == human.exit_code == EXIT_INPUT
    _clean(as_json, human)
    assert json.loads(as_json.stdout)["error"] == f"{CODE}: LayoutError"
    assert human.stderr.split() == ["error:", f"{CODE}:", "LayoutError"]


def test_descriptor_layout_error_in_discovery_keeps_its_authored_sentence(tmp_path: Path) -> None:
    """Control: a real descriptor refusal forwards its stored body, not the bare-class label."""
    from decoy.cli.io._layout_errors import PROJECT_NOT_FOUND, Phrase

    file = _manifest(tmp_path / "p", project=True)
    failure = PROJECT_NOT_FOUND.error(where=Phrase.CURRENT_FOLDER)
    with mock.patch.object(evidence, "find_project", side_effect=failure):
        with pytest.raises(ManifestError) as caught:
            read_manifest(file)
        shown = manifest_refusal(caught.value)
        assert caught.value.kind == CODE
        assert shown != "LayoutError" and not shown.endswith("LayoutError")
        assert len(shown.split()) > 3
        as_json, human = _both(["report", "show", str(file)])
    assert as_json.exit_code == human.exit_code == EXIT_INPUT
    assert json.loads(as_json.stdout)["error"] == shown
    assert shown in " ".join(human.stderr.split())


# --- a raw ManifestError shows one fixed sentence ----------------------------------------------


def test_raw_manifest_error_at_read_manifest_shows_the_fixed_sentence(tmp_path: Path) -> None:
    """Mutation: print `exc.message` in `_load_manifest`."""
    file = _manifest(tmp_path / "a")
    raw = ManifestError("malformed", CANARY)
    assert manifest_refusal(raw) == FIXED
    with mock.patch("decoy.cli.report._shared.read_manifest", side_effect=raw):
        as_json, human = _both(["report", "show", str(file)])
    assert as_json.exit_code == human.exit_code == EXIT_INPUT
    _clean(as_json, human)
    assert json.loads(as_json.stdout)["error"] == FIXED
    assert FIXED in " ".join(human.stderr.split())


def test_raw_manifest_error_at_verify_shows_the_fixed_sentence(tmp_path: Path) -> None:
    """Mutation: print `exc.message` in the `verify_manifest` handler of `_verify`."""
    file = _manifest(tmp_path / "a")
    raw = ManifestError("project_mismatch", CANARY)
    with mock.patch("decoy.cli.report._verify.verify_manifest", side_effect=raw):
        as_json, human = _both(["report", "verify", str(file)])
    assert as_json.exit_code == human.exit_code == EXIT_INPUT
    _clean(as_json, human)
    assert json.loads(as_json.stdout)["error"] == FIXED
    assert FIXED in " ".join(human.stderr.split())


def test_missing_file_refusal_keeps_its_kind_and_the_hint(tmp_path: Path) -> None:
    """Control: the `missing` kind still selects the hint line."""
    with pytest.raises(ManifestError) as caught:
        read_manifest(tmp_path / "gone.json")
    assert caught.value.kind == "missing"
    assert manifest_refusal(caught.value).startswith("evidence file not found")
    with mock.patch("decoy.cli.report._shared.read_manifest", side_effect=caught.value):
        as_json, human = _both(["report", "show", str(_manifest(tmp_path / "a"))])
    assert as_json.exit_code == human.exit_code == EXIT_INPUT
    assert json.loads(as_json.stdout)["error"] == manifest_refusal(caught.value)
    assert "produce an evidence file with" in " ".join(human.stderr.split())


def test_typed_text_matches_the_plain_message_for_bare_names(tmp_path: Path) -> None:
    """A producer's typed sentence is the plain one wherever no key needs withholding."""
    base = json.loads(_manifest(tmp_path / "a").read_text(encoding="utf-8"))
    base["row_counts"]["people"] = "many"
    with pytest.raises(ManifestError) as caught:
        evidence.check_manifest(base)
    assert manifest_refusal(caught.value) == caught.value.message
    assert caught.value.message == (
        "evidence manifest is malformed: `row_counts.people` must be an integer."
    )


def test_a_url_shaped_table_key_is_withheld_in_the_printed_text(tmp_path: Path) -> None:
    secret = "zqcredqz"
    base = json.loads(_manifest(tmp_path / "a").read_text(encoding="utf-8"))
    base["row_counts"][f"https://svc:{secret}@h.example/t"] = "many"
    with pytest.raises(ManifestError) as caught:
        evidence.check_manifest(base)
    shown = manifest_refusal(caught.value)
    assert shown == "evidence manifest is malformed: `row_counts.<withheld>` must be an integer."
    assert secret not in shown and "h.example" not in shown


def test_every_schema_wording_has_a_typed_sentence() -> None:
    """The typed rule set is closed: each wording the schema can name is in it."""
    rules = mtext.known_rules()
    wordings = {w for _t, _r, w in [*evidence._FIELDS.values(), *evidence._ENTRY_FIELDS.values()]}
    assert {f"must be {w}" for w in wordings} <= rules


# --- report diff: a fixed diagnosis for the data comparison ------------------------------------


def _pair(tmp_path: Path) -> tuple[Path, Path]:
    return _manifest(tmp_path / "a"), _manifest(tmp_path / "b")


NOTE = "data-level comparison is unavailable."


def test_diff_optional_comparison_skips_with_a_fixed_note(tmp_path: Path) -> None:
    """Mutation: store `str(exc)` as the data-comparison note."""
    a, b = _pair(tmp_path)
    with mock.patch("decoy.cli.report._diff.compare_data", side_effect=RuntimeError(CANARY)):
        as_json, human = _both(["report", "diff", str(a), str(b)])
    assert as_json.exit_code == human.exit_code == 0
    _clean(as_json, human)
    body = json.loads(as_json.stdout)
    assert body["data_level"] == "skipped" and body["data_note"] == NOTE
    assert NOTE in " ".join(human.stderr.split())


def test_diff_required_comparison_fails_with_the_fixed_diagnosis(tmp_path: Path) -> None:
    """Mutation: put `data_dep_error = str(exc)` back, which the strict branch prints."""
    a, b = _pair(tmp_path)
    with mock.patch("decoy.cli.report._diff.compare_data", side_effect=RuntimeError(CANARY)):
        as_json, human = _both(["report", "diff", str(a), str(b), "--require-data"])
    assert as_json.exit_code == human.exit_code == EXIT_INPUT
    _clean(as_json, human)
    assert json.loads(as_json.stdout)["error"] == NOTE
    assert NOTE in " ".join(human.stderr.split())


def test_diff_with_real_files_still_compares(tmp_path: Path) -> None:
    """Control: no injected error, the data level runs."""
    a, b = _pair(tmp_path)
    result = runner.invoke(app, ["report", "diff", str(a), str(b), "--json"])
    assert result.exit_code == 0, result.stderr
    assert json.loads(result.stdout)["data_level"] in ("compared", "skipped")
