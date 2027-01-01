"""`decoy validate` -- the pre-run validation gate (config / compile / preflight).

CLI.2 commit 1 (2026-06-02): rewired against the V2 choke point. Pre-fix the
module imported `validate_graph` (deleted under S22) from `decoy_engine`
and `ConfigError` + `PipelineValidationError` from `decoy_engine.exceptions`
(wrong module; the engine path is `decoy_engine.errors`, exported at the
top-level). Both broke import at runtime. The `_is_graph_yaml` helper +
its branch handled a V1-only `mode: graph` value the V2 schema rejects
at the model layer; deleted.

The V2 choke point is `decoy_engine.PipelineConfig.model_validate(dict)`
followed by `decoy_engine.run_config_only_checks(dict)` (audit H5,
2026-06-12). Schema validation alone green-lit configs that were
guaranteed to crash at `decoy run` (e.g. `strategy: faker` on a
non-poolable provider); the config-only checks are the profile-free
subset of run's plan-compile checks, so validate now rejects exactly
what run would reject without needing source data.

SP-16 (2026-06-28):
- Added `--fail-on-warning`: exits non-zero when any advisory warning is
  present. Enables CI gates that treat warnings as blocking.
- Multi-message JSON output: `--json` now emits a `messages` list with
  ALL validation messages (severity/code/message/location). Previously the
  envelope carried only the first error string. Pydantic ValidationError
  can surface multiple field errors simultaneously; they all appear now.
- CLI-level advisory: warns when a configured output target file already
  exists on disk (overwrite risk). Not an error; blocking only with
  --fail-on-warning.

Sprint 5 (BF1, 2026-07-04): `validate` is promoted from a flat command to
a Typer group so sibling subcommands can sit beside the original check. Under
the pre-GA rule ("Pre-GA = hard delete"), the old `decoy validate <cfg>`
invocation is renamed to `decoy validate config <cfg>`; the `config`
subcommand's body is the pre-promotion `validate()` function, moved unchanged
(same envelope shape, same exit-code contract).

S4b (CLI redesign): `validate` is now purely PRE-RUN -- it owns
`config` / `compile` / `preflight` only. The former post-run distribution
fidelity check relocated to `decoy report fidelity`
(`decoy.cli.report._fidelity`), beside the other post-run verbs.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import typer

from decoy._config_file import config_refusal, is_decoy_path
from decoy.cli._default_group import make_default_group
from decoy.cli.exit_codes import EXIT_OK, exit_code_for
from decoy.cli.gate import (
    GateFinding,
    GateResult,
    finding_message,
    gate_exit_code,
    is_advice,
    run_config_gate,
    run_gate,
)
from decoy.cli.io import pipeline_argument, resolve_pipeline
from decoy.cli.lang import dismissal_text
from decoy.cli.preflight._capacity import with_memory_finding
from decoy.ui.output import (
    OutputMode,
    OutputState,
    emit_error,
    emit_json,
    is_reason_code,
    setup_output,
)
from decoy.ui.theme import accent, code, error, hint, success, warn
from decoy.ui.unmasked import YAML_ENTRIES, EntryForm, PreScanVerdictView, print_unmasked

_DECOY_ENTRIES = EntryForm(
    "in scan after(dismissed: [...])",
    lambda entries: [", ".join(dismissal_text(entry) for entry in entries)],
)

_VALIDATE_EPILOG = """\
Options of `decoy validate CONFIG` (the whole gate; the subcommands below have
their own):

  --fail-on-warning            Exit non-zero when any advisory warning fires.
  --json                       Emit one aggregate JSON envelope on stdout.
  -q, --quiet / -v, --verbose  Less or more output.

Examples:

  decoy validate pipeline.yaml
    Run the whole pre-run gate (config + compile + preflight): one report
    grouped by layer, one aggregated exit code.

  decoy validate config pipeline.yaml
    Schema + config-only checks (fast, no source read).

  decoy validate compile pipeline.yaml --explain
    Compile the plan, run plan-compile checks, explain per-column decisions.

  decoy validate preflight pipeline.yaml
    Source / file / schema readiness + capacity estimate + native probe.

See also: decoy run, decoy fit, decoy report fidelity.
"""

validate_app = typer.Typer(
    name="validate",
    cls=make_default_group("_gate"),
    help=(
        "Pre-run validation gate. `decoy validate CONFIG` runs the whole gate "
        "(config + compile + preflight) and emits one report + one exit code. "
        "Subcommands run a single layer: schema + config checks (`config`), plan "
        "compilation + checks (`compile`), and source/capacity readiness "
        "(`preflight`). Post-run fidelity checks moved to `decoy report fidelity`."
    ),
    epilog=_VALIDATE_EPILOG,
    no_args_is_help=True,
)

_CONFIG_EPILOG = """\
Examples:

  decoy validate config pipeline.yaml
    Print OK on stdout when the config parses.

  decoy validate config pipeline.yaml --json
    Emit a structured JSON result (multi-message) for scripting.

  decoy validate config pipeline.yaml --quiet
    Stay silent on success; exit code carries the result.

  decoy validate config pipeline.yaml --fail-on-warning
    Exit non-zero if any advisory warning fires (e.g. output target exists).

See also: decoy run, decoy report fidelity.
"""


# ---------------------------------------------------------------------------
# `decoy validate config`
# ---------------------------------------------------------------------------


def config(
    config: str = pipeline_argument(
        help="Path or name of the pipeline file (.yaml or .decoy) to validate."
    ),
    json_: bool = typer.Option(
        False,
        "--json",
        help="Emit a structured JSON result on stdout. Errors still go to stderr.",
    ),
    quiet: bool = typer.Option(
        False,
        "--quiet",
        "-q",
        help="Suppress stdout. Errors still go to stderr; exit code carries the result.",
    ),
    verbose: bool = typer.Option(
        False,
        "--verbose",
        "-v",
        help="Enable debug-level CLI logs on stderr.",
    ),
    fail_on_warning: bool = typer.Option(
        False,
        "--fail-on-warning",
        help=(
            "Exit non-zero if any advisory warning fires (e.g. output target exists). "
            "Enables CI gates that treat warnings as blocking."
        ),
    ),
) -> None:
    """Validate a decoy pipeline config without running it.

    Use this in CI or before a long run to fail fast on a bad YAML. Exits 0
    on a well-formed config, 1 on a parse / schema error or a config-level
    plan-compile error (unknown provider, non-poolable provider on the
    faker/pool path, missing deterministic namespace).

    With --fail-on-warning, also exits non-zero when advisory warnings fire
    (e.g. an output file already exists and would be overwritten on run).
    """
    state = setup_output(json_, quiet, verbose)
    config_path = resolve_pipeline(config, state, "validate config").yaml

    try:
        result = run_config_gate(config_path)
    except OSError as exc:
        emit_error(state, "validate config", **config_refusal(exc))
        raise typer.Exit(code=exit_code_for(exc))
    _emit_result(state, result.findings, str(config), result.checks_run, fail_on_warning)
    code = gate_exit_code(result, fail_on_warning)
    if code != EXIT_OK:
        raise typer.Exit(code=code)


def validation_body(
    findings: list[GateFinding],
    config_str: str,
    checks_run: tuple[str, ...],
    *,
    fail_on_warning: bool,
    config_only: bool = False,
) -> dict[str, Any]:
    """The members after `command` of the one `--json` document of `validate` and `validate config`.

    Each caller writes its own `command` literal (the command-name sentry reads it), then spreads
    this: `{command, status, config, messages, checks_run}`. `status` is `error` when any finding is
    an error, `warn` when a warning fired under `--fail-on-warning`, else `ok`. `checks_run`
    is always present (empty when the config layer failed). There is no top-level `error` key:
    findings are a result. An I/O error while the gate reads the file is a `decoy-error/v1` object instead. A missing,
    folder or unreadable path is refused earlier, by the argument check, as stderr text with no
    `--json` document.
    """
    if any(f.severity == "error" for f in findings):
        status = "error"
    elif fail_on_warning and any(
        f.severity == "warning" and not is_advice(f.code) for f in findings
    ):
        status = "warn"
    else:
        status = "ok"
    return {
        "status": status,
        "config": config_str,
        "messages": [finding_message(f, config_only=config_only) for f in findings],
        "checks_run": list(checks_run),
    }


def _quiet_refusal(
    state: OutputState, command: str, findings: list[GateFinding], fail_on_warning: bool
) -> None:
    """The one line a refused gate keeps under `--quiet`: its first error, or its first warning
    when `--fail-on-warning` refuses for one."""
    refusing = ("error", "warning") if fail_on_warning else ("error",)
    for severity in refusing:
        for found in findings:
            if found.severity == severity and not is_advice(found.code):
                code = found.code if is_reason_code(found.code) else None
                emit_error(state, command, found.message, code=code)
                return


def _emit_result(
    state: Any,
    findings: list[GateFinding],
    config_str: str,
    checks_run: tuple[str, ...],
    fail_on_warning: bool,
) -> None:
    """Render the config-layer result of `validate config` to the chosen output mode."""
    errors = [f for f in findings if f.severity == "error"]
    if state.mode is OutputMode.json:
        emit_json(
            state,
            {
                "command": "validate config",
                **validation_body(
                    findings,
                    config_str,
                    checks_run,
                    fail_on_warning=fail_on_warning,
                    config_only=True,
                ),
            },
        )
        return

    if state.mode is OutputMode.quiet:
        _quiet_refusal(state, "validate config", findings, fail_on_warning)
        return

    # Human-readable output.
    if errors:
        first_error = errors[0]
        # Include the error code so plan-compile codes (non_poolable_provider_with_pool_backend,
        # unknown_provider, etc.) remain visible in human output -- matches old behavior
        # where PlanCompileError emitted "{exc.code}: {exc.message}".
        # markup=False: first_error.message is arbitrary text, not authored UI
        # copy -- a missing-extra install line legitimately contains `[ner]`
        # / `[cloud]`, which Rich's markup parser silently drops as an
        # unrecognized tag without markup=False (matches the run.py fix).
        state.err_console.print(
            error("error:"),
            f"Invalid config: {first_error.code}: {first_error.text}"
            + (f" ({first_error.location})" if first_error.location else ""),
            markup=False,
        )
        state.err_console.print(
            " ",
            hint("hint:"),
            first_error.hint_text or "see `decoy validate config --help` for the expected schema.",
            markup=False,
        )
        return

    # Success path: show warnings then OK.
    for f in findings:
        if f.severity == "warning":
            loc_hint = f" ({f.location})" if f.location else ""
            # markup=False: same reason as the error print above; a warning
            # message can quote a user path or other bracketed text.
            state.err_console.print(warn("warning:"), f.text + loc_hint, markup=False)

    state.console.print(success("OK"), code(config_str))


# ---------------------------------------------------------------------------
# `decoy validate CONFIG` -- the default pre-run gate (config + compile + preflight)
# ---------------------------------------------------------------------------


# Canonical layer order for the grouped human report.
_GATE_LAYERS: tuple[tuple[str, str], ...] = (
    ("config", "Config"),
    ("compile", "Compile"),
    ("preflight", "Preflight"),
)


def _gate(
    config: str = pipeline_argument(
        help="Path or name of the pipeline file (.yaml or .decoy) to run the whole gate on.",
    ),
    json_: bool = typer.Option(
        False,
        "--json",
        help="Emit one aggregate JSON envelope on stdout (command/status/config/messages/checks_run).",
    ),
    quiet: bool = typer.Option(
        False,
        "--quiet",
        "-q",
        help="Suppress stdout. Errors still go to stderr; exit code carries the result.",
    ),
    verbose: bool = typer.Option(
        False,
        "--verbose",
        "-v",
        help="Enable debug-level CLI logs on stderr.",
    ),
    fail_on_warning: bool = typer.Option(
        False,
        "--fail-on-warning",
        help="Exit non-zero (EXIT_WARNINGS) when any advisory warning fires across the gate.",
    ),
) -> None:
    """Run the whole pre-run gate: config + compile + preflight in one pass.

    This is `decoy validate CONFIG` with no subcommand. It runs the shared
    config base once (YAML parse + schema + the profile-free plan-compile
    checks); if that fails it reports the error and exits EXIT_INPUT without
    running compile/preflight. Otherwise it runs BOTH the compile layer and the
    preflight layer, aggregates every finding into one report grouped by layer,
    and exits by precedence: a capacity refusal (fan-in, out-of-core memory or generated
    output over the memory budget) -> EXIT_CAPACITY (it
    outranks a co-occurring compile failure); any other failure -> EXIT_INPUT;
    warnings with --fail-on-warning -> EXIT_WARNINGS; otherwise 0.

    The subcommands (`config`, `compile`, `preflight`) run a single layer
    each and keep their own output and exit semantics.
    """
    state = setup_output(json_, quiet, verbose)
    config_path = resolve_pipeline(config, state, "validate").yaml
    config_str = str(config)

    try:
        result = with_memory_finding(run_gate(config_path), config_path)
    except OSError as exc:
        emit_error(state, "validate", **config_refusal(exc))
        raise typer.Exit(code=exit_code_for(exc))
    unmasked = _check_unmasked(state.mode, result, config_path)
    _emit_gate(
        state,
        result.findings,
        config_str,
        fail_on_warning,
        ran_layers=set(result.ran_layers),
        checks_run=result.checks_run,
        unmasked=unmasked,
    )
    if unmasked is not None and state.mode is OutputMode.default:
        form = _DECOY_ENTRIES if is_decoy_path(config_path) else YAML_ENTRIES
        print_unmasked(state.err_console, unmasked, entries=form)
    code = gate_exit_code(result, fail_on_warning)
    if code != EXIT_OK:
        raise typer.Exit(code=code)


def _check_unmasked(
    mode: OutputMode, result: GateResult, config_path: Path
) -> PreScanVerdictView | None:
    """The unmasked sensitive columns of a config that passed the gate, else None.

    It only reports: no gate finding, so the exit code is the same with it or without."""
    if mode is OutputMode.quiet or result.config is None:
        return None
    if any(f.severity == "error" for f in result.findings):
        return None
    from decoy.cli.run import PreScanModelRefused, check_pre_scan

    outcome = check_pre_scan(result.config, config_path.parent, default=True, report_only=True)
    # A check that only reports gives no model refusal; the test keeps the type honest.
    return None if isinstance(outcome, PreScanModelRefused) else outcome


def _emit_gate(
    state: Any,
    findings: list[GateFinding],
    config_str: str,
    fail_on_warning: bool,
    ran_layers: set[str],
    checks_run: tuple[str, ...],
    unmasked: PreScanVerdictView | None = None,
) -> None:
    """Render the aggregate gate result: a grouped human report, or the one
    validation-result document (`validation_body`) with `messages[]` items
    `{layer, severity, code, message, location}`.

    Coarser by design than `validate preflight --json`: no structured
    capacity/native_companion blocks, just the flat `messages` list.
    """
    has_error = any(f.severity == "error" for f in findings)
    has_warning = any(f.severity == "warning" and not is_advice(f.code) for f in findings)

    if state.mode is OutputMode.json:
        member: dict[str, Any] = {}
        if unmasked is not None:
            from decoy.cli.run import pre_scan_member

            member = {"pre_scan": pre_scan_member(unmasked)}
        emit_json(
            state,
            {
                "command": "validate",
                **validation_body(
                    findings, config_str, checks_run, fail_on_warning=fail_on_warning
                ),
                **member,
            },
        )
        return

    if state.mode is OutputMode.quiet:
        _quiet_refusal(state, "validate", findings, fail_on_warning)
        return

    # Human-readable: group by layer, in canonical order. Only layers that
    # actually ran are shown (so a config short-circuit does not claim
    # compile/preflight "passed" when they never ran).
    for key, label in _GATE_LAYERS:
        if key not in ran_layers:
            continue
        layer_findings = [f for f in findings if f.layer == key]
        errs = [f for f in layer_findings if f.severity == "error"]
        warns = [f for f in layer_findings if f.severity == "warning"]
        if not errs and not warns:
            state.console.print(success("OK"), f"{label}: passed")
            continue
        state.console.print(accent(f"{label}:"))
        # markup=False throughout: a finding message is not authored markup --
        # it can carry a user path or an install hint like `decoy-cli[ner]`.
        for f in errs:
            loc_hint = f" ({f.location})" if f.location else ""
            state.err_console.print(error("  fail:"), f.text + loc_hint, markup=False)
            if f.hint_text:
                state.err_console.print("   ", hint("hint:"), f.hint_text, markup=False)
        for f in warns:
            loc_hint = f" ({f.location})" if f.location else ""
            state.err_console.print(warn("  warning:"), f.text + loc_hint, markup=False)

    if has_error:
        state.err_console.print(
            error("FAIL"), code(config_str), hint("- fix the errors above, then rerun.")
        )
        return

    state.console.print(success("OK"), code(config_str))
    if has_warning and fail_on_warning:
        state.err_console.print(warn("warning:"), "warnings present and --fail-on-warning is set.")


validate_app.command(name="config", epilog=_CONFIG_EPILOG)(config)
# The hidden default command: `decoy validate CONFIG` (no subcommand) routes
# here via `_DefaultCommandGroup`. Hidden so it stays out of help / the
# generated reference / completion, while the group can still dispatch to it.
validate_app.command(name="_gate", hidden=True)(_gate)

# S2: the top-level `compile` and `preflight` commands were re-parented under
# `validate` (and `plan` was folded into `validate compile`). Their bodies
# stay in their own modules; register them here beside config.
from decoy.cli.compile_explain import COMPILE_EPILOG  # noqa: E402
from decoy.cli.compile_explain import compile as _compile_command  # noqa: E402
from decoy.cli.preflight import PREFLIGHT_EPILOG  # noqa: E402
from decoy.cli.preflight import preflight as _preflight_command  # noqa: E402

validate_app.command(name="compile", epilog=COMPILE_EPILOG)(_compile_command)
validate_app.command(name="preflight", epilog=PREFLIGHT_EPILOG)(_preflight_command)

VALIDATE_EPILOG = _VALIDATE_EPILOG

__all__ = ["VALIDATE_EPILOG", "validate_app"]
