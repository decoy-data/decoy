"""Run policy beside the gate: turn a `GateResult` into what `decoy run` needs.

`check_before_run` is the one place `decoy run` consults the gate. It returns the validated
config dict or raises `PreRunCheckError`, which `run`'s single error handler maps to an exit
code and a `--json` envelope. Messages here are the gate's own (names and locations, never
data values); this module only caps their length for the run envelope.
"""

from __future__ import annotations

from collections.abc import Collection
from pathlib import Path
from typing import TYPE_CHECKING, Any, cast

from decoy import operands
from decoy._safe_messages import (
    checked,
    loc_text,
    message_of,
    render,
    store_text,
    token_text,
)
from decoy._safe_slots import count_slot
from decoy.cli.exit_codes import EXIT_CAPACITY
from decoy.cli.gate._config_rules import cloud_endpoint_findings
from decoy.cli.gate._layers import (
    GateFinding,
    GateResult,
    GateRoute,
    gate_exit_code,
    run_gate_on_config,
    run_static_gate,
    validated_or_findings,
)
from decoy.cli.gate._messages import finding_entry
from decoy.ui.output import ErrorContext, error_context

if TYPE_CHECKING:
    from decoy_engine.safe_output import SafeText

    from decoy.cli.io import OutputPlacement

# `decoy run` caps every error text it emits (CLI QA F8): an engine exception can quote
# source-row content verbatim, so the cap bounds what reaches a log aggregator.
ERROR_TEXT_CAP = 500


def capacity_codes() -> frozenset[str]:
    """The engine's capacity-refusal codes, from its one public registry.

    Imported on call so the engine stays off the `--help` path.
    """
    from decoy_engine.errors import CAPACITY_REASON_CODES

    return CAPACITY_REASON_CODES


def cap_error_text(text: str) -> str:
    """Cut `text` to `ERROR_TEXT_CAP` characters plus `...`."""
    return text[:ERROR_TEXT_CAP] + "..." if len(text) > ERROR_TEXT_CAP else text


class PreRunCheckError(Exception):
    """The gate refused the run. Carries the exit code and the members `--json` adds.

    Build it with `from_result`; raise it outside any `except` block so it has no cause
    or context to leak.
    """

    def __init__(
        self,
        summary: SafeText,
        *,
        exit_code: int,
        error_kind: str,
        code: str | None,
        extra: str | None,
        messages: list[ErrorContext],
        summary_code: str | None = None,
    ) -> None:
        # The run sink reads the typed text back with `message_of`; `str(exc)` reads the same.
        store_text(self, summary, site="gate.refusal")
        kept = message_of(self)
        super().__init__(*(() if kept is None else (str(kept),)))
        self.exit_code = exit_code
        self.error_kind = error_kind
        self.code = code
        self.extra = extra
        self.messages = messages
        # The first finding's code, for the human line of a summary. JSON carries it in
        # `messages`, so the envelope's own `code` is unchanged.
        self.summary_code = summary_code

    @classmethod
    def from_findings(cls, findings: list[GateFinding]) -> PreRunCheckError:
        """A refusal from config-layer findings alone (a YAML syntax error saved at parse)."""
        return cls.from_result(GateResult(findings, frozenset({"config"}), False))

    @classmethod
    def from_result(cls, result: GateResult) -> PreRunCheckError:
        """The one run-envelope error builder for a refused `GateResult`."""
        errors = [f for f in result.findings if f.severity == "error"]
        exit_code = gate_exit_code(result, fail_on_warning=False)
        code: str | None = None
        extra: str | None = None
        error_kind = "validation"
        first = errors[0]
        if exit_code == EXIT_CAPACITY:
            error_kind = "capacity"
            capacity = next((f for f in errors if f.code in capacity_codes()), None)
            if capacity is not None:
                code, first = capacity.code, capacity
        else:
            extra = next((f.extra for f in errors if f.extra is not None), None)
            if extra is not None:
                error_kind = "missing_extra"
        if first.layer == "preflight" and first.code.startswith("source_file."):
            # The engine's own refusal text, "code: reason", as `decoy run` printed it before
            # the gate carried this check; the findings still hold every error.
            return cls(
                first.message,
                exit_code=exit_code,
                error_kind=error_kind,
                code=first.code,
                extra=extra,
                messages=[_message(f) for f in result.findings],
            )
        return cls(
            _summary(len(errors), first),
            summary_code=str(first.code),
            exit_code=exit_code,
            error_kind=error_kind,
            code=code,
            extra=extra,
            messages=[_message(f) for f in result.findings],
        )

    def context_members(self) -> ErrorContext:
        """The members a refusal adds to a command's `--json` error object, beside the code.

        The code is not among them: `emit_error` owns it as a fixed member, and a caller passes
        `self.code` as `code=`.
        """
        # The kind and the extra are the gate's own words, never operand text.
        members = error_context(error_kind=token_text(operands.owned(self.error_kind)))
        if self.extra is not None:
            members["extra"] = token_text(operands.owned(self.extra))
        members["messages"] = self.messages
        return members


def _summary(count: int, first: GateFinding) -> SafeText:
    """The one-line refusal text, built from the first finding's typed text."""
    from decoy_engine.safe_output import SafeText

    shown = checked(first.message, site="gate.refusal")
    head = checked(shown.clipped(ERROR_TEXT_CAP), site="gate.refusal")
    place = (
        SafeText.literal_template(" (at {place})", texts={"place": loc_text(first.location)})
        if first.location
        else SafeText.const("")
    )
    # A summary that ends its own sentence gets no second period.
    closed = not first.location and render(head).endswith(".")
    stop = SafeText.const("") if closed else SafeText.const(".")
    return cast(
        "SafeText",
        SafeText.literal_template(
            "{count} error(s) found before the run; first: {head}{where}{stop} "
            "Run `decoy validate CONFIG` for the full report.",
            counts={"count": count_slot(count)},
            texts={"head": head, "where": place, "stop": stop},
        ),
    )


def _message(f: GateFinding) -> ErrorContext:
    """One `messages[]` entry for the run envelope: the shared entry, message cut to the cap."""
    return finding_entry(f, cap=ERROR_TEXT_CAP)


def check_before_run(
    raw: Any,
    config_path: Path,
    route: GateRoute,
    state: Any,
    placement: OutputPlacement | None = None,
    *,
    skip_subset: bool = False,
) -> dict[str, Any]:
    """Run the gate on the parsed YAML; return the validated config or raise.

    Warnings never stop a run. In human mode one stderr line gives their count and the
    command that lists them; `--quiet` and `--json` print nothing extra. `skip_subset` is
    `--no-subset`: the capacity estimate then prices the full sources.
    """
    result = run_gate_on_config(raw, config_path, route, placement, skip_subset=skip_subset)
    if gate_exit_code(result, fail_on_warning=False) != 0:
        raise PreRunCheckError.from_result(result)
    from decoy_engine.reasons.warning import DERIVED_PASSTHROUGH_OF_HIDDEN

    # The run lists this one itself, with the engine's warnings, so it is not counted here.
    shown = str(DERIVED_PASSTHROUGH_OF_HIDDEN)
    warnings = sum(1 for f in result.findings if f.severity == "warning" and f.code != shown)
    if warnings and _is_human(state):
        from decoy.ui.theme import warn

        state.err_console.print(
            warn("warning:"),
            f"{warnings} pre-run warning(s); run `decoy validate CONFIG` to list them.",
            markup=False,
        )
    if result.config is None:  # a passing gate always carries its config; kept under -O
        raise RuntimeError("pre-run gate passed without a parsed config")
    return result.config


def check_config_before_admit(raw: dict[str, Any]) -> dict[str, Any]:
    """The schema-validated config of `raw`, refused as the gate refuses it, before the key is
    admitted.

    Only the schema runs. The config layer's other checks read files (a generate snapshot), so
    they stay with `check_before_run`, after admission. Reads no source and no footer.

    Raises `PreRunCheckError` for a schema fault and returns the validated dump otherwise."""
    validated, findings = validated_or_findings(raw)
    if validated is None:
        raise PreRunCheckError.from_findings(findings)
    return validated


def check_endpoints_before_admit(validated: dict[str, Any]) -> None:
    """Refuse a cloud source or target, as the gate does, before the mask secret is read."""
    findings = cloud_endpoint_findings(validated)
    if findings:
        raise PreRunCheckError.from_findings(findings)


def check_static_before_acquire(
    raw: Any,
    config_path: Path,
    placement: OutputPlacement | None = None,
    staged: Collection[str] = (),
) -> dict[str, Any]:
    """Refuse a config the config and compile layers reject, before any source is acquired.

    The compile layer reads the footer of each local Parquet source and no row. A table in
    `staged` is a placeholder whose file does not exist yet, so it gets no schema.

    Raises `PreRunCheckError` exactly as `check_before_run` does for those layers and returns the
    validated config otherwise. Preflight (source readiness, capacity) is source-dependent and
    stays with `check_before_run`."""
    static = run_static_gate(raw, config_path, placement, staged)
    result = GateResult(
        static.config_findings + static.compile_findings,
        static.layers,
        False,
        static.checks_run,
        static.config,
    )
    if gate_exit_code(result, fail_on_warning=False) != 0:
        raise PreRunCheckError.from_result(result)
    if static.config is None:  # a passing static gate carries its config; kept under -O
        raise RuntimeError("static gate passed without a parsed config")
    return static.config


def _is_human(state: Any) -> bool:
    from decoy.ui.output import OutputMode

    return state.mode is OutputMode.default
