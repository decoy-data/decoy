"""F31 AC1g7: typed text for `show`, the root crash guard, `demo` and the report target.

Each case plants a value-shaped word where the old text carried raw text and checks the exact
text and the missing canary. The planted word has a space: not a bare word, so the display rule
withholds it.
"""

from __future__ import annotations

import errno
import json
from pathlib import Path

from typer.testing import CliRunner

from decoy.__main__ import _env_flag_text, app
from decoy._atomic import AtomicWriteError
from decoy.cli.io import ReportTarget

CANARY = "pw CANARY-F31-G3"
runner = CliRunner()


def test_show_schema_names_a_typed_word_only_when_it_is_a_bare_word() -> None:
    bare = runner.invoke(app, ["show", "schema", "word", "--json"])
    assert json.loads(bare.stdout)["error"] == (
        "`show schema` takes no NAME (got 'word'); use `show schema [--output FILE]`."
    )
    odd = runner.invoke(app, ["show", "schema", CANARY, "--json"])
    assert CANARY not in odd.output
    assert "got '<withheld>'" in json.loads(odd.stdout)["error"]


def test_the_env_flag_text_names_the_variable_and_the_accepted_spellings() -> None:
    assert str(_env_flag_text("DECOY_WORKERS")) == (
        "DECOY_WORKERS must be 1, true, yes, on, 0, false, no, off or empty (any case)"
    )


def test_a_coded_demo_refusal_is_the_engine_text_for_its_code_and_never_the_message() -> None:
    from decoy_engine import PipelineValidationError

    from decoy.cli.demo import _coded_refusal_text

    exc = PipelineValidationError(
        f"source_file.file_not_found: {CANARY}", code="source_file.file_not_found"
    )
    assert CANARY not in str(_coded_refusal_text(exc))


def test_a_failed_typed_report_write_says_the_code_and_the_os_reason(tmp_path: Path) -> None:
    target = ReportTarget(tmp_path / "report.md", False)
    with target.recording():
        raise AtomicWriteError("atomic_write_failed", errno.ENOSPC)
    assert target.error is not None
    assert str(target.error) == (
        f"could not write {tmp_path / 'report.md'}: atomic_write_failed (No space left on device)"
    )
