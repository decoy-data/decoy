"""AC1g4: the install family (`upgrade`, `first_install`, `setup`, `init` presets) prints typed text.

Each case plants a canary where the code used to read an operand or exception text, and checks
the exact line, the exit code, and that the canary is absent from stderr and from `--json`.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from decoy_engine.safe_output import SafeText, strict_checks
from typer.testing import CliRunner

from decoy.__main__ import app
from decoy._resources import _reason_text
from decoy._safe_messages import SinkMissError
from decoy.cli.setup import _text as setup_text
from decoy.distribution import first_install, install_text
from decoy.distribution import version_document as vd
from decoy.distribution.errors import TrustCode

CANARY = "DECOY_CANARY_F31_G4Y1"
runner = CliRunner()


def _both(argv: list[str]):
    return runner.invoke(app, [*argv, "--json"]), runner.invoke(app, argv)


def _clean(*results) -> None:
    for r in results:
        assert CANARY not in r.stdout + r.stderr, r.stderr


# --- first_install: the installer's own refusal line (boundary B1) ----------------------------


def test_first_install_refusal_prints_the_exact_line_and_returns_its_exit(capsys) -> None:
    """Mutation: print the reason without `checked`."""
    code = first_install._refuse(install_text.reason_document_rejected())
    assert code == first_install.EXIT_STALE
    assert capsys.readouterr().err == "first_install: refused (document rejected)\n"


def test_first_install_replace_without_runtime_keeps_its_exit_and_line(capsys) -> None:
    code = first_install._refuse(
        install_text.reason_replace_no_existing_install(), first_install.EXIT_REFUSED
    )
    assert code == first_install.EXIT_REFUSED
    assert capsys.readouterr().err == "first_install: refused (replace_no_existing_install)\n"


@pytest.mark.parametrize("trust", list(TrustCode), ids=lambda c: c.value)
def test_first_install_prints_each_trust_code_as_its_value(trust: TrustCode, capsys) -> None:
    first_install._refuse(install_text.reason_trust_code(trust))
    assert capsys.readouterr().err == f"first_install: refused ({trust.value})\n"


def test_first_install_plain_str_is_a_sink_miss_under_strict_and_withheld_otherwise(capsys) -> None:
    """Mutation: let a plain `str` through the writer."""
    with strict_checks(), pytest.raises(SinkMissError) as caught:
        first_install._refuse(CANARY)  # type: ignore[arg-type]
    assert caught.value.site == "first_install.refuse"
    first_install._refuse(CANARY)  # type: ignore[arg-type]
    err = capsys.readouterr().err
    assert CANARY not in err
    assert err == "first_install: refused (Operation failed.)\n"


# --- upgrade ----------------------------------------------------------------------------------


def test_upgrade_scheme_refusal_names_the_allowed_schemes_not_the_url() -> None:
    """Mutation: echo the `--url` operand in the scheme refusal."""
    as_json, human = _both(["upgrade", "--url", f"ftp://user:{CANARY}@host.example/v.json"])
    assert as_json.exit_code == human.exit_code == 1
    _clean(as_json, human)
    payload = json.loads(as_json.stdout)
    assert payload["error"].startswith("the version-document URL scheme is not allowed (use ")


def test_upgrade_failure_line_names_the_class_label_only() -> None:
    """Mutation: print `str(exc)` after the message."""
    line = install_text.failure_line(install_text.endpoint_unreachable(), OSError(CANARY))
    assert CANARY not in str(line)
    assert str(line).startswith("could not reach the version endpoint: ")


def test_upgrade_failure_line_refuses_a_plain_str_message() -> None:
    with strict_checks(), pytest.raises(TypeError):
        install_text.failure_line(CANARY, OSError())  # type: ignore[arg-type]
    assert CANARY not in str(install_text.failure_line(CANARY, OSError()))  # type: ignore[arg-type]


def test_the_installer_hint_names_the_download_page() -> None:
    assert vd.DOWNLOAD_PAGE_URL in str(install_text.installer_hint())


def test_every_trust_code_text_is_typed_and_value_free() -> None:
    for code, build in install_text.TRUST_TEXT.items():
        assert type(build()) is SafeText, code
    assert set(install_text.TRUST_TEXT) == set(TrustCode)


# --- setup ------------------------------------------------------------------------------------


def test_setup_settings_refusal_is_chosen_by_code_and_never_reads_the_error_text(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Mutation: print `str(exc)` of the `ResourceError`."""
    monkeypatch.setenv("DECOY_HOME", str(tmp_path))
    (tmp_path / "settings.json").write_text(
        json.dumps({"schema_version": f"9.{CANARY}"}), encoding="utf-8"
    )
    as_json, human = _both(["setup", "--yes"])
    assert as_json.exit_code == human.exit_code == 1
    _clean(as_json, human)
    assert json.loads(as_json.stdout)["error"] == (
        'settings.json: schema_version must be a string like "1.0" with major version 1'
    )


RESOURCE_CODES = (
    "size",
    "count",
    "version",
    "table",
    "fit_table",
    "rows",
    "unreadable",
    "invalid",
    "over_limit",
    "busy",
    "detect",
)


@pytest.mark.parametrize("code", RESOURCE_CODES)
def test_setup_texts_equal_the_resource_reason_words(code: str) -> None:
    assert str(_reason_text(code)) in str(setup_text.settings_refused(code))


# --- init presets -----------------------------------------------------------------------------


def test_init_unknown_preset_goes_through_the_display_rule(tmp_path: Path, monkeypatch) -> None:
    """Mutation: print `{preset!r}` again."""
    monkeypatch.chdir(tmp_path)
    as_json, human = _both(["init", "--preset", f"https://u:{CANARY}@h/x", "-o", "o.yaml"])
    assert as_json.exit_code == human.exit_code == 1
    # The JSON `context` member still echoes the operand; the typed line must not.
    assert json.loads(as_json.stdout)["error"] == "unknown preset <withheld>."
    assert CANARY not in human.stderr


def test_init_unsupported_extension_names_the_suffix_as_a_path(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.chdir(tmp_path)
    (tmp_path / "data.xlsx").write_bytes(b"not a table")
    result = runner.invoke(app, ["init", "data.xlsx", "--json"])
    assert result.exit_code == 1
    assert json.loads(result.stdout)["error"] == (
        "unsupported file extension .xlsx; expected .csv, .tsv, or .parquet"
    )


def test_first_install_busy_line_is_the_lock_message(capsys, tmp_path: Path, monkeypatch) -> None:
    """Mutation: print `str(exc)` of the busy error again, with a changed word set."""
    from decoy.distribution import lock

    assert str(install_text.install_busy()) == lock.BUSY_MESSAGE
    monkeypatch.setenv("DECOY_HOME", str(tmp_path))
    bundle = tmp_path / "bundle"
    bundle.mkdir()
    with lock.exclusive(tmp_path):
        code = first_install.main([str(bundle), "0.1.0"])
    assert code == first_install.EXIT_REFUSED
    assert capsys.readouterr().err.strip() == lock.BUSY_MESSAGE
