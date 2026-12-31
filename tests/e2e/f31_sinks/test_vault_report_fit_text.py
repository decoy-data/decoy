"""F31 AC1g1 and AC1g2: the vault, report and fit commands show typed text, never exception text.

Each case plants a canary in the text of an exception the command catches and asserts the exact
line the user sees, the exit code, and that the canary is in neither stream nor the JSON object.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pandas as pd
import pytest
from click.testing import Result
from decoy_engine.safe_output import SafeText, strict_checks
from typer.testing import CliRunner

from decoy.__main__ import app
from decoy.cli.exit_codes import EXIT_INPUT, EXIT_RUNTIME

CANARY = "DECOY_CANARY_F31_G1_8K2M"
runner = CliRunner()


def _csv(path: Path) -> Path:
    pd.DataFrame({"a": ["1", "2"]}).to_csv(path, index=False)
    return path


def _streams(result) -> str:
    return result.output + getattr(result, "stderr", "")


def test_integrity_read_error_shows_the_label_not_the_text(tmp_path, monkeypatch) -> None:
    src, masked = _csv(tmp_path / "s.csv"), _csv(tmp_path / "m.csv")

    def boom(*_a, **_k):
        raise ValueError(f"cell {CANARY} could not be parsed")

    monkeypatch.setattr("decoy.cli.report._integrity.read_report_source", boom)
    result = runner.invoke(
        app, ["report", "integrity", str(masked), "--source", str(src), "--json"]
    )
    assert result.exit_code == EXIT_RUNTIME
    assert CANARY not in _streams(result)
    assert json.loads(result.stdout.strip().splitlines()[-1])["status"] == "error"


def test_fidelity_config_parse_error_shows_no_exception_text(tmp_path, monkeypatch) -> None:
    src, out = _csv(tmp_path / "s.csv"), _csv(tmp_path / "o.csv")
    cfg = tmp_path / "p.yaml"
    cfg.write_text("name: p\ntables: []\n", encoding="utf-8")

    def boom(_raw):
        raise ValueError(f"input_value={CANARY}")

    monkeypatch.setattr("decoy_engine.parse_pipeline_config", boom)
    result = runner.invoke(
        app, ["report", "fidelity", str(src), str(out), "--config", str(cfg), "--json"]
    )
    assert result.exit_code == EXIT_INPUT
    assert CANARY not in _streams(result)
    assert "could not parse --config" in json.loads(result.stdout)["error"]


def test_fit_usage_error_is_typed_text_and_names_no_operand(tmp_path) -> None:
    src = _csv(tmp_path / "s.csv")
    result = runner.invoke(app, ["fit", "--has-header", str(src), "--rows", CANARY, "--json"])
    assert result.exit_code == EXIT_INPUT
    body = json.loads(result.stdout)
    assert body["error"] == "--rows must be a whole number of 1 or more."
    assert body["code"] == "fit_rows_invalid"
    assert CANARY not in _streams(result)


# --- AC1h S4: fit, fidelity and verify error text ------------------------------------------------


def _both(args: list[str]) -> tuple[Result, Result]:
    """The same command in default mode and with `--json`."""
    return runner.invoke(app, args), runner.invoke(app, [*args, "--json"])


def _error_line(result: Result) -> str:
    return next(line for line in _streams(result).splitlines() if line.startswith("error:"))


def _json_error(result: Result) -> dict[str, Any]:
    return json.loads(result.stdout.strip().splitlines()[-1])


def test_fit_joint_max_cells_names_the_bound_not_the_operand(tmp_path) -> None:
    src = _csv(tmp_path / "s.csv")
    human, js = _both(
        ["fit", "--has-header", str(src), "--joint", "a,a", "--joint-max-cells", CANARY]
    )
    assert human.exit_code == js.exit_code == EXIT_INPUT
    assert "--joint-max-cells must be a whole number from 1 to 1000." in _error_line(human)
    assert _json_error(js)["error"] == "--joint-max-cells must be a whole number from 1 to 1000."
    assert CANARY not in _streams(human) + _streams(js)


_UNCLOSED = (
    "could not read the source file as a CSV. The source file has a quoted field with no "
    "closing quote. Add the quote, then run again."
)


def test_fit_unreadable_csv_names_an_ordinary_file(tmp_path) -> None:
    bad = tmp_path / "bad.csv"
    bad.write_text(f'a,b\n1,"{CANARY}\n', encoding="utf-8")
    human, js = _both(["fit", "--has-header", str(bad)])
    assert human.exit_code == js.exit_code == EXIT_INPUT
    assert _error_line(human) == f"error: [source_file.unterminated_quote] {_UNCLOSED}"
    assert _json_error(js)["error"] == _UNCLOSED
    assert CANARY not in _streams(human) + _streams(js)


def test_fit_unreadable_csv_with_a_refused_path_gets_the_fixed_line(tmp_path) -> None:
    bad = tmp_path / "bad[vault].csv"
    bad.write_text(f'a,b\n1,"{CANARY}\n', encoding="utf-8")
    human, js = _both(["fit", "--has-header", str(bad)])
    assert human.exit_code == js.exit_code == EXIT_INPUT
    assert _error_line(human) == f"error: [source_file.unterminated_quote] {_UNCLOSED}"
    assert _json_error(js)["error"] == _UNCLOSED
    assert CANARY not in _streams(human) + _streams(js)


def _dp_args(*extra: str) -> list[str]:
    return ["--epsilon", "1", "--delta", "1e-6", "--dp-allow-omit", *extra]


def _pass_dp_request_check(monkeypatch) -> None:
    monkeypatch.setattr("decoy_engine.quality.check_dp_fit_request", lambda *a, **k: None)


def test_fit_dp_read_failure_shares_the_csv_refusal(tmp_path, monkeypatch) -> None:
    _pass_dp_request_check(monkeypatch)
    src = _csv(tmp_path / "s.csv")
    import decoy.cli.fit._command as command

    real = command.read_fit_csv

    def read(path, **kwargs):
        if kwargs.get("nrows") == 0:
            return real(path, **kwargs)
        raise ValueError(f"cell {CANARY}")

    monkeypatch.setattr(command, "read_fit_csv", read)
    human, js = _both(["fit", "--has-header", str(src), *_dp_args("--dp-text", "a")])
    assert human.exit_code == js.exit_code == EXIT_INPUT
    assert _error_line(human) == "error: could not read the source file as a CSV."
    assert _json_error(js)["error"] == "could not read the source file as a CSV."
    assert CANARY not in _streams(human) + _streams(js)


def test_fit_dp_changed_source_and_missing_columns_are_typed(tmp_path, monkeypatch) -> None:
    _pass_dp_request_check(monkeypatch)
    src = _csv(tmp_path / "s.csv")
    human, js = _both(
        ["fit", "--has-header", str(src), *_dp_args("--dp-text", "a", "--dp-text", "a.b")]
    )
    assert human.exit_code == js.exit_code == EXIT_INPUT
    # the rejected names are never echoed
    assert _json_error(js)["error"] == "declared DP column(s) not in the CSV."
    assert _json_error(js)["code"] == "dp_schema_column_missing"
    human, js = _both(
        ["fit", "--has-header", str(src), *_dp_args("--dp-text", "a", "--dp-text", "zed")]
    )
    assert _json_error(js)["error"] == "declared DP column(s) not in the CSV."
    assert _json_error(js)["hint"].startswith("each --dp-number/--dp-flag/--dp-text column")

    import decoy.cli.fit._command as command

    real = command.read_fit_csv

    def read(path, **kwargs):
        frame = real(path, **kwargs)
        return frame if kwargs.get("nrows") == 0 else frame.rename(columns={"a": "z"})

    monkeypatch.setattr(command, "read_fit_csv", read)
    human, js = _both(["fit", "--has-header", str(src), *_dp_args("--dp-text", "a")])
    assert _json_error(js)["error"] == (
        "the CSV changed while it was being read; run the command again."
    )
    assert _json_error(js)["code"] == "dp_source_changed"


def test_fit_dp_omitted_columns_are_counted_with_a_typed_hint(tmp_path, monkeypatch) -> None:
    _pass_dp_request_check(monkeypatch)
    src = _csv(tmp_path / "s.csv")
    args = [
        "fit",
        "--has-header",
        str(src),
        "--epsilon",
        "1",
        "--delta",
        "1e-6",
        "--dp-text",
        "zed",
        "--json",
    ]
    body = _json_error(runner.invoke(app, args))
    assert body["error"] == "1 source column(s) not declared for the DP release."
    assert body["hint"].startswith("declare each with --dp-number/--dp-flag/--dp-text")


def test_fit_write_failure_names_the_reason_not_the_path(tmp_path) -> None:
    src = _csv(tmp_path / "s.csv")
    out = tmp_path / "missing_dir" / "snap.json"
    human, js = _both(["fit", "--has-header", str(src), "--output", str(out)])
    assert human.exit_code == js.exit_code == EXIT_RUNTIME
    line = _json_error(js)["error"]
    assert line.startswith("could not write the snapshot: ")
    assert str(out) not in line
    assert _error_line(human).endswith(line)


def test_fit_dp_refusal_text_is_typed(tmp_path) -> None:
    src = _csv(tmp_path / "s.csv")
    human, js = _both(["fit", "--has-header", str(src), *_dp_args("--dp-text", "a")])
    assert human.exit_code == js.exit_code
    assert _error_line(human).startswith("error: DP fit is not available on this install:")
    assert _json_error(js)["hint"].startswith("run decoy fit without --epsilon")


def test_fit_error_context_collapses_a_url_shaped_path(tmp_path, monkeypatch) -> None:
    """A rejected path is not echoed: no password in any stream, and no `source` member."""
    monkeypatch.chdir(tmp_path)
    folder = tmp_path / "https:" / "user:PW_CANARY@host"
    folder.mkdir(parents=True)
    _csv(folder / "in.csv")
    rel = "https://user:PW_CANARY@host/in.csv"
    human, js = _both(["fit", "--has-header", rel, "--rows", "x"])
    assert js.exit_code == EXIT_INPUT
    doc = _streams(js) + _streams(human)
    assert "PW_CANARY" not in doc
    assert "source" not in _json_error(js)


def test_fidelity_flag_errors_never_echo_the_value(tmp_path) -> None:
    src, out = _csv(tmp_path / "s.csv"), _csv(tmp_path / "o.csv")
    human, js = _both(["report", "fidelity", str(src), str(out), "--min-grade", CANARY])
    assert human.exit_code == js.exit_code == EXIT_INPUT
    assert _json_error(js)["error"] == "--min-grade must be one of A, B, C, D."
    assert CANARY not in _streams(human) + _streams(js)
    human, js = _both(["report", "fidelity", str(src), str(out), "--mode", CANARY])
    assert _json_error(js)["error"] == "--mode must be one of report, warn, fail."
    assert _error_line(human) == "error: --mode must be one of report, warn, fail."
    assert CANARY not in _streams(human) + _streams(js)


def test_fidelity_policy_refusals_are_typed(tmp_path, monkeypatch) -> None:
    src, out = _csv(tmp_path / "s.csv"), _csv(tmp_path / "o.csv")
    listed = tmp_path / "policy.yaml"
    listed.write_text("- a\n- b\n", encoding="utf-8")
    base = ["report", "fidelity", str(src), str(out), "--json", "--policy"]
    body = _json_error(runner.invoke(app, [*base, str(listed)]))
    assert body["error"] == "the --policy file must be a YAML/JSON mapping."
    bad = tmp_path / "bad.yaml"
    bad.write_text(f"version: 2\nsecret: [{CANARY}\n", encoding="utf-8")
    result = runner.invoke(app, [*base, str(bad)])
    assert CANARY not in _streams(result)
    assert _json_error(result)["error"].startswith("could not parse YAML: invalid syntax at line ")
    brackets = tmp_path / "po[l].yaml"
    brackets.write_text("- a\n", encoding="utf-8")
    body = _json_error(runner.invoke(app, [*base, str(brackets)]))
    assert body["error"] == "the --policy file must be a YAML/JSON mapping."

    real = Path.read_text

    def read(self, *a, **k):
        if self == listed:
            raise OSError(f"disk {CANARY}")
        return real(self, *a, **k)

    monkeypatch.setattr(Path, "read_text", read)
    result = runner.invoke(app, [*base, str(listed)])
    assert _json_error(result)["error"] == "could not read the --policy file."
    assert CANARY not in _streams(result)


@pytest.mark.parametrize("which", ["source", "output"])
def test_fidelity_read_failures_show_the_class_and_a_shown_path(
    tmp_path, monkeypatch, which
) -> None:
    src, out = _csv(tmp_path / "s.csv"), _csv(tmp_path / "o.csv")
    import decoy.cli.report._fidelity as fidelity

    real = fidelity.read_report_source
    target = src if which == "source" else out

    def read(path, *a, **k):
        if Path(path) == target:
            raise ValueError(f"cell {CANARY}")
        return real(path, *a, **k)

    monkeypatch.setattr(fidelity, "read_report_source", read)
    human, js = _both(["report", "fidelity", str(src), str(out)])
    assert human.exit_code == js.exit_code == EXIT_INPUT
    assert _json_error(js)["error"] == f"could not read the {which} CSV: ValueError."
    assert CANARY not in _streams(human) + _streams(js)


@pytest.mark.parametrize("which", ["source", "output"])
def test_fidelity_read_failure_of_a_refused_path_names_the_operand(
    tmp_path, monkeypatch, which
) -> None:
    """Both operands have a refused (bracketed) path and the same exception class: the line must
    still say which one failed, in the message and the JSON error, in both modes."""
    src = _csv(tmp_path / "s[x].csv")
    out = _csv(tmp_path / "o[y].csv")
    import decoy.cli.report._fidelity as fidelity

    real = fidelity.read_report_source
    target = src if which == "source" else out

    def read(path, *a, **k):
        if Path(path) == target:
            raise ValueError(f"cell {CANARY}")
        return real(path, *a, **k)

    monkeypatch.setattr(fidelity, "read_report_source", read)
    want = f"could not read the {which} CSV: ValueError."
    for strict in (False, True):
        with strict_checks() if strict else _nothing():
            human, js = _both(["report", "fidelity", str(src), str(out)])
        assert human.exit_code == js.exit_code == EXIT_INPUT
        assert _json_error(js)["error"] == want
        assert _error_line(human) == f"error: {want}"
        assert CANARY not in _streams(human) + _streams(js)


def _nothing():
    import contextlib

    return contextlib.nullcontext()


def test_verify_mismatch_line_is_typed_with_a_count_and_the_shown_name() -> None:
    from decoy.cli.report._verify import _mismatch_text

    plain = _mismatch_text(2, Path("dir/ev.json"))
    assert type(plain) is SafeText
    assert str(plain) == (
        "integrity check failed: fingerprint mismatch, 2 fingerprint(s) changed in ev.json"
    )
    for strict in (False, True):
        with strict_checks() if strict else _nothing():
            refused = _mismatch_text(1, Path("dir/ev[1].json"))
        assert (
            str(refused) == "integrity check failed: fingerprint mismatch, 1 fingerprint(s) changed"
        )
