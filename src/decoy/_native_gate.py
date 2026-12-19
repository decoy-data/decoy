"""Shared fail-closed gate for the CLI `--native`/`--no-native` flags and the
`decoy.mask(native=...)` library argument (Phase 3.1 approach 3).

`decoy run` and `decoy.mask()` each call `run_pipeline` independently, so a
gate implemented only in `decoy/cli/run.py` would leave `decoy.mask(native=
True)` free to silently write an ineligible-shape result the CLI would
refuse. Both call sites route through the two functions here instead:

- `pre_execution_gate`: resolves the native intent (default / require /
  disable) plus the installed companion's probe status into a decision
  (what `unified_slice_enabled` to pass, and any info/warn text to show)
  BEFORE `run_pipeline` is ever called. Raises `NativeGateError` for a
  refusal that must happen before any compute (an absent/broken companion
  under `--native`, or `--native` on a shape that can never route through
  the unified slice).
- `post_run_verify`: after `run_pipeline` returns and BEFORE either write
  point (the delivery sink / `mask()`'s own return), asserts
  that `--native` actually got a compiled kernel to run. Raises
  `NativeGateError` otherwise, so nothing is written.

This module does no I/O (printing, exiting) itself -- it returns structured
results and raises a typed exception; each caller decides how to surface
that in its own idiom (the CLI via Rich/typer.Exit, the library by letting
the exception propagate).

See docs/plans/2026-09-24-cli-native-packaging-default-on.md, approach
sections 2-4, for the full design this module implements.

Known, accepted gap (post-build-time correction, remediation round 1): admission
gates a table's companion dependency PER OPERATOR (`native_kernel_availability()`
-- a companion missing only the additive raw-hex symbol still runs hash /
categorical / bucket_perturb natively and declines only group_key). That
per-kernel probe is not re-exported at the engine's public boundary (only
`native_companion_status()`'s blanket ok/not-ok is), and the plan's own
reuse-only mandate ("reuse the engine's native_companion_status() probe ...
do not re-implement companion detection in the CLI") argues against reaching
into the engine's private `execution.native._companion_status` module to get
it. This module therefore gates on the blanket probe: a companion that is
only PARTIALLY broken (e.g. missing raw-hex only) is treated as fully broken
here, which can fail closed a job that the engine would have run natively.
That is the safe direction (over-conservative, never a silent false native
claim), not the unsafe one -- but it is a real, known precision gap, not a
design decision to hide.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Literal, cast

from decoy._safe_messages import store_text, token_text

if TYPE_CHECKING:
    from decoy_engine import ExecutionResult, NativeCompanionStatus
    from decoy_engine.safe_output import SafeText

NativeIntent = Literal["default", "require", "disable"]

# `abi_actual` comes from the companion's own `abi_version()` call -- an
# installed third-party artifact, not something the engine or CLI controls --
# so it is untrusted for direct display (known failure mode: an over-long or
# non-printable value; see the plan's "Known failure modes" section).
_ABI_DISPLAY_MAX_LEN = 200


class NativeGateError(Exception):
    """A fail-closed refusal from the shared native gate.

    Raised at one of three points (plan approach 2's Stage 0/1/2): before
    dispatch for a `--native`-incompatible shape or an absent/broken
    companion, or after a run for `--native` with no compiled-kernel
    evidence. Every case here is something the caller can fix by changing
    the request (drop `--native`, fix the install, rerun with
    `--no-native`) rather than a CLI/engine defect -- both call sites
    classify it as a usage-level refusal, not a runtime crash.
    """

    def __init__(self, text: SafeText, *, code: str) -> None:
        self.code = code
        super().__init__(str(text))
        store_text(self, text, site="NativeGateError")


def _const_text(which: str) -> SafeText:
    """The fixed sentences of the gate, as typed text. Every sentence is a literal here."""
    from decoy_engine.safe_output import SafeText

    texts = {
        "chunked": SafeText.const(
            "--native is not supported with --chunked: the chunked route does not verify "
            "compiled-kernel evidence before it publishes. Drop --native; the route label shows "
            "whether a compiled kernel ran."
        ),
        "generate": SafeText.const(
            "--native applies only to a mask-only run: this invocation includes a "
            "generate table, which never routes through the unified slice, so it could "
            "never show compiled-kernel evidence. Drop --native, or drop the generate "
            "table."
        ),
        "vault": SafeText.const(
            "--native cannot be satisfied together with --vault: the "
            "unified slice always declines a job with a live vault writer, "
            "so this run could never show compiled-kernel evidence. Drop "
            "--native, or drop --vault."
        ),
        "absent_hint": SafeText.const("see `decoy explain native` for current install status"),
        "reinstall_hint": SafeText.const(
            "reinstall a decoy-engine-native companion matching this engine's ABI, "
            "or force the legacy pandas adapter (--no-native on the CLI, "
            "native=False for decoy.mask())"
        ),
        "not_installed": SafeText.const("it is not installed. Install Decoy"),
    }
    return texts[which]


def _opt_out_text(opt_out: str) -> SafeText:
    """The caller's spelling of the opt-out: one of the two the callers use, else by the token rule."""
    from decoy_engine.safe_output import SafeText

    if opt_out == "--no-native":
        return cast("SafeText", SafeText.const("--no-native"))
    if opt_out == "native=False":
        return cast("SafeText", SafeText.const("native=False"))
    return token_text(opt_out)


def _required_text(*, present: bool, token: str, opt_out: str) -> SafeText:
    """The refusal of a default run that has no healthy companion."""
    from decoy_engine.safe_output import SafeText

    problem = (
        SafeText.literal_template(
            "the installed one is not usable ({token}). Reinstall Decoy",
            texts={"token": token_text(token)},
        )
        if present
        else _const_text("not_installed")
    )
    return cast(
        "SafeText",
        SafeText.literal_template(
            "decoy needs the decoy-engine-native companion, and {problem} from the signed "
            "bundle, which includes it (see `decoy explain native`), or rerun with "
            "{opt_out} to run on the Python path.",
            texts={"problem": problem, "opt_out": _opt_out_text(opt_out)},
        ),
    )


def _probe_text(reason: str) -> SafeText:
    """`--native` with a companion that is not healthy: the engine's reason and what to do."""
    from decoy_engine.safe_output import SafeText

    hint = _const_text("absent_hint" if reason == "absent" else "reinstall_hint")
    return cast(
        "SafeText",
        SafeText.literal_template(
            "--native requires a healthy decoy-engine-native companion, but "
            "the probe reports '{reason}' ({hint}).",
            texts={"reason": token_text(reason), "hint": hint},
        ),
    )


def _no_evidence_text(label: str) -> SafeText:
    from decoy_engine.safe_output import SafeText

    return cast(
        "SafeText",
        SafeText.literal_template(
            "--native required a compiled kernel to execute, but this run finished "
            "via '{label}' with no positive compiled-kernel evidence; no output "
            "was written.",
            texts={"label": token_text(label)},
        ),
    )


@dataclass(frozen=True)
class PreGateResult:
    """What the caller should do before invoking `run_pipeline`."""

    unified_slice_enabled: bool
    info_message: str | None = None
    warn_message: str | None = None


@dataclass(frozen=True)
class RouteClassification:
    """The engine's route view of one run, as the CLI reports it.

    Every field is read from `decoy_engine.route_summary` (ROA E1/E2, engine #1095 and #1102);
    the CLI keeps no route or backend words of its own. `label` is the engine's
    `<route> (<backend>)` text, or `None` when the run recorded no route. `applicable` is True
    when the run recorded a backend. `state` is `native`, `arrow`, `python`, `mixed` or `None`.
    """

    applicable: bool
    state: Literal["native", "arrow", "python", "mixed"] | None
    label: str | None
    compiled_kernel_ran: bool = False
    planned_route: str | None = None
    transitions: tuple[dict[str, str], ...] = ()


def _probe_status() -> Any:
    import decoy_engine

    return decoy_engine.native_companion_status()


_NON_STRING_ABI_MARKER = "<non-string value>"


def sanitize_abi(value: Any) -> str | None:
    """Bound and printable-filter an untrusted `abi_actual` / `version` value.

    Never raises on a malformed value. The value comes straight from the
    companion's own `abi_version()` call, so a broken install can hand back
    anything: a non-string yields the fixed `_NON_STRING_ABI_MARKER` rather
    than a TypeError (the diagnostic commands must survive exactly that
    case). A string is capped in length first (so a pathological
    multi-megabyte string is not scanned character-by-character) and then
    stripped of non-printable characters, per the plan's "Unsanitized ABI
    string in output" known failure mode.
    """
    if value is None:
        return None
    if not isinstance(value, str):
        return _NON_STRING_ABI_MARKER
    truncated = value[:_ABI_DISPLAY_MAX_LEN]
    return "".join(ch for ch in truncated if ch.isprintable())


def is_unified_slice_candidate(*, chunked: bool, any_generate: bool) -> bool:
    """The COARSE, pre-run candidate check: non-chunked and mask-only.

    This is deliberately cheap: it is
    what Stage 0 uses to reject `--native --chunked` and `--native` on a
    generate/mixed config before any dispatch (plan approach 2), without
    knowing yet whether the shape will actually be admitted."""
    return not chunked and not any_generate


def source_is_materialized(entry: Any) -> bool:
    """Whether the CLI loader (`decoy.cli.run._load_sources_from_config`)
    reads this `sources:` entry into a resident table. The loader calls this
    same predicate, so the static eligibility check and the tables actually
    handed to `run_pipeline` cannot drift apart."""
    return isinstance(entry, dict) and isinstance(entry.get("path"), str)


def _code_token(reason: str) -> str:
    """The engine's companion reason as a reason-code token: `-` becomes `_`.

    The engine spells some reasons with hyphens (`kat-corrupt`), which `emit_error` refuses in
    a `code`. The message text keeps the engine's own spelling.
    """
    return reason.replace("-", "_")


def require_companion(
    *, intent: NativeIntent, opt_out: str, status: NativeCompanionStatus | None = None
) -> None:
    """COMPANION-REQUIRED: a default-intent run needs a healthy companion.

    Returns at once for `require` (Stage 1 checks it) and `disable` (the opt-out). For
    `default`, probes once (or uses the injected `status`) and raises `NativeGateError`
    with code `native_required_<reason>` unless `status.ok`. `opt_out` is the caller's own
    spelling of the opt-out: "--no-native" for the CLI, "native=False" for mask().

    The message holds fixed text and the engine's reason token only. It never carries
    `status.cause`, `abi_actual` or a path: those come from the installed artifact."""
    if intent != "default":
        return
    if status is None:
        status = _probe_status()
    if status.ok:
        return
    token = _code_token(status.reason)
    raise NativeGateError(
        _required_text(present=status.present, token=token, opt_out=opt_out),
        code=f"native_required_{token}",
    )


def pre_execution_gate(
    *,
    intent: NativeIntent,
    chunked: bool,
    any_generate: bool,
    config_dict: dict[str, Any],
    vault_active: bool = False,
    status: Any = None,
) -> PreGateResult:
    """Resolve `intent` + the companion probe into what to pass
    `run_pipeline`, before it is ever called. May raise `NativeGateError`
    (Stage 0/1 of approach 2) and only under `--native`. A default run is
    never refused here: `require_companion` makes that call earlier. `status` is
    accepted for test injection; omit it to probe the real companion. `vault_active` is whether the CALLER actually
    built a vault writer for this run (`decoy run --vault`): admission
    declines a live vault writer regardless of config shape, so `--native`
    refuses it. `config_dict` is kept for the callers' signature; the gate
    holds no copy of the engine's native rules."""
    candidate = is_unified_slice_candidate(chunked=chunked, any_generate=any_generate)

    if intent == "require":
        if not candidate:
            if chunked and not any_generate:
                raise NativeGateError(_const_text("chunked"), code="native_require_not_a_candidate")
            raise NativeGateError(_const_text("generate"), code="native_require_not_a_candidate")
        if vault_active:
            # Admission always declines a job with a live vault writer
            # (`resident_contract_admission`), regardless of companion
            # health -- a Stage 0-style refusal, not a companion check.
            raise NativeGateError(_const_text("vault"), code="native_require_vault_active")
        if status is None:
            status = _probe_status()
        if not status.ok:
            raise NativeGateError(
                _probe_text(status.reason),
                code=f"native_require_{_code_token(status.reason)}",
            )
        return PreGateResult(unified_slice_enabled=True)

    if intent == "disable":
        warn_message = None
        if candidate:
            if status is None:
                status = _probe_status()
            if status.present and not status.ok:
                warn_message = (
                    "the decoy-engine-native companion is present but not usable "
                    f"({status.reason}); moot here since disabling native already "
                    "forces the legacy pandas adapter."
                )
        return PreGateResult(unified_slice_enabled=False, warn_message=warn_message)

    # intent == "default": inherit the engine's own default (unified slice
    # stays enabled; admission decides). The CLI keeps no copy of the native
    # rules. The companion requirement runs earlier, in `require_companion`; a default run
    # that reaches this point has a healthy companion.
    return PreGateResult(unified_slice_enabled=True)


FALLBACK_HINT = (
    "Compiled kernels come with the signed bundle; run `decoy explain native` "
    "to see what is missing."
)


def fallback_notice(result: ExecutionResult, *, intent: NativeIntent) -> str | None:
    """The line to print after a run, or None. Only the default intent prints.

    The text is the engine's registered summary plus one fixed hint; an
    unregistered code (a newer engine) prints nothing.
    """
    if intent != "default":
        return None
    from decoy_engine import reasons

    spec = reasons.find("warning", result.native_fallback_code)
    if spec is None:
        return None
    return f"{spec.summary} {FALLBACK_HINT}"


def classify_route(quality_metrics: dict[str, Any] | None) -> RouteClassification:
    """Read the engine's route summary; the CLI builds no label or state itself."""
    from decoy_engine import route_summary

    summary = route_summary(quality_metrics or {})
    return RouteClassification(
        applicable=summary.native_applicable is True,
        state=summary.native_state,  # type: ignore[arg-type]
        label=summary.label,
        compiled_kernel_ran=summary.compiled_kernel_ran,
        planned_route=summary.planned_route,
        transitions=tuple(dict(t) for t in summary.transitions),
    )


def post_run_verify(*, intent: NativeIntent, route: RouteClassification) -> None:
    """Stage 2 of approach 2: after the run, before either write point,
    assert `--native` actually got positive compiled-kernel evidence. A
    no-op for `default`/`disable` intent -- those never promise native
    happened, so there is nothing to verify."""
    if intent != "require":
        return
    if route.compiled_kernel_ran:
        return
    raise NativeGateError(
        _no_evidence_text(route.label or "not observed"), code="native_require_no_evidence"
    )


def run_pipeline_kwargs(gate_result: PreGateResult) -> dict[str, bool]:
    """The `run_pipeline` kwargs to pass for `gate_result`.

    `unified_slice_enabled=True` is already the engine's own default, so it is passed only to
    force it `False` (`--no-native` / `native=False`). Both `decoy run` and `decoy.mask()` call
    this instead of building the kwargs dict themselves, so neither can independently regress
    this."""
    if gate_result.unified_slice_enabled:
        return {}
    return {"unified_slice_enabled": False}


__all__ = [
    "NativeGateError",
    "NativeIntent",
    "PreGateResult",
    "RouteClassification",
    "classify_route",
    "is_unified_slice_candidate",
    "post_run_verify",
    "pre_execution_gate",
    "require_companion",
    "run_pipeline_kwargs",
    "sanitize_abi",
    "source_is_materialized",
]
