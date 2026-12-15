"""Unit tests for `decoy._native_gate` (Phase 3.1: CLI native
packaging default-on-when-present).

These exercise the shared gate module directly, with injected
`NativeCompanionStatus` values and synthetic `quality_metrics` dicts, rather
than a real compiled `decoy-engine-native` companion (unavailable in this
dev/test environment -- no paired PyPI release exists yet, per the plan's
packaging section). `tests/e2e/test_run_native.py` and
`tests/e2e/test_mask_api_native.py` cover the same behavior wired end-to-end
through `decoy run` / `decoy.mask()`, using the REAL (absent) companion in
this environment plus targeted monkeypatching of
`decoy_engine.native_companion_status` for the CLI-side gate decision.

See docs/plans/2026-09-24-cli-native-packaging-default-on.md, "Acceptance
tests (define-first)".
"""

from __future__ import annotations

import pytest
from decoy_engine import NativeCompanionStatus

from decoy._native_gate import (
    FALLBACK_HINT,
    NativeGateError,
    PreGateResult,
    classify_route,
    fallback_notice,
    is_unified_slice_candidate,
    post_run_verify,
    pre_execution_gate,
    run_pipeline_kwargs,
    sanitize_abi,
)

_ABI = "decoy-native-abi-2"


def _status(
    reason: str, *, present: bool, ok: bool, abi_actual: str | None = None
) -> NativeCompanionStatus:
    return NativeCompanionStatus(
        present=present,
        ok=ok,
        abi_expected=_ABI,
        abi_actual=abi_actual,
        version="9.9.9" if present else None,
        reason=reason,
        cause=None,
    )


_ABSENT = _status("absent", present=False, ok=False)
_PRESENT_OK = _status("present-ok", present=True, ok=True, abi_actual=_ABI)
_ABI_MISMATCH = _status("abi-mismatch", present=True, ok=False, abi_actual="decoy-native-abi-1")
_KAT_CORRUPT = _status("kat-corrupt", present=True, ok=False, abi_actual=_ABI)
_LOAD_ERROR = _status("load-error", present=True, ok=False, abi_actual=_ABI)


def _eligible_config() -> dict:
    """Single non-FK Parquet mask table, passthrough + hash columns."""
    return {
        "tables": [
            {
                "name": "customers",
                "columns": [
                    {"name": "id", "strategy": "passthrough"},
                    {"name": "email", "strategy": "hash"},
                ],
            }
        ],
        "sources": {"customers": {"type": "file", "format": "parquet", "path": "in.parquet"}},
    }


# ---------------------------------------------------------------------------
# sanitize_abi
# ---------------------------------------------------------------------------


def test_sanitize_abi_none_passthrough():
    assert sanitize_abi(None) is None


def test_sanitize_abi_normal_string_unchanged():
    assert sanitize_abi(_ABI) == _ABI


def test_sanitize_abi_caps_length():
    huge = "x" * 10_000
    result = sanitize_abi(huge)
    assert result is not None
    assert len(result) <= 200


def test_sanitize_abi_strips_non_printable():
    result = sanitize_abi("abi\x00\x01-2\n")
    assert result is not None
    assert "\x00" not in result
    assert "\x01" not in result


@pytest.mark.parametrize("bad", [2, 2.5, b"decoy-native-abi-2", ["abi"], {"abi": 2}, object()])
def test_sanitize_abi_non_string_returns_bounded_marker(bad):
    """dennis re-verify MEDIUM-2: `abi_actual`/`version` come from the
    companion's own `abi_version()` call, which is untrusted on a broken
    install. A non-string must yield a fixed marker, never a TypeError, so
    `decoy info` / `decoy preflight` can still diagnose the install."""
    result = sanitize_abi(bad)
    assert result == "<non-string value>"


# ---------------------------------------------------------------------------
# is_unified_slice_candidate
# ---------------------------------------------------------------------------


def test_candidate_requires_non_chunked_and_mask_only():
    assert is_unified_slice_candidate(chunked=False, any_generate=False) is True
    assert is_unified_slice_candidate(chunked=True, any_generate=False) is False
    assert is_unified_slice_candidate(chunked=False, any_generate=True) is False
    assert is_unified_slice_candidate(chunked=True, any_generate=True) is False


# ---------------------------------------------------------------------------
# classify_route
# ---------------------------------------------------------------------------


_KERNEL = "rust_companion"
_ARROW = "arrow_python"
_ORACLE = "pandas_oracle"


def _table(*backends: str, reason: str | None = None) -> dict:
    """One table's `chunked_route` block: a column per executed backend, as the engine writes it."""
    return {
        "native_admitted": _KERNEL in backends,
        "reroute_reason": reason,
        "columns": [
            {"column": f"c{i}", "planned_backend": b, "executed_backend": b}
            for i, b in enumerate(backends)
        ],
    }


def _chunked_label(*tables: dict) -> str:
    metrics = {"chunked_route_by_table": {f"t{i}": t for i, t in enumerate(tables)}}
    route = classify_route(chunked=True, any_generate=False, quality_metrics=metrics)
    assert route.applicable is False
    assert route.state is None
    return route.label


def test_classify_route_chunked_without_evidence_is_pandas():
    assert _chunked_label() == "chunked stream (pandas)"
    route = classify_route(chunked=True, any_generate=False, quality_metrics=None)
    assert route.label == "chunked stream (pandas)"


def test_classify_route_chunked_reads_executed_backends_not_admission():
    # admitted but nothing executed is pandas (M-C5)
    assert _chunked_label(_table()) == "chunked stream (pandas)"
    assert _chunked_label(_table(_KERNEL)) == "chunked stream (native)"
    assert _chunked_label(_table(_KERNEL, _ARROW)) == "chunked stream (native)"


def test_classify_route_chunked_mixed_reads_every_table():
    native = _table(_KERNEL)
    pandas = _table(_ORACLE, reason="adapter_requested")
    assert _chunked_label(native, pandas) == "chunked stream (mixed)"
    assert _chunked_label(pandas, native) == "chunked stream (mixed)"  # M-C9: not first only
    assert _chunked_label(native, native) == "chunked stream (native)"
    assert _chunked_label(pandas, pandas) == "chunked stream (pandas)"


def test_classify_route_chunked_one_mixed_table_is_mixed():
    # Engine 0.28.11 (#941): native columns and a `pandas_oracle` column in ONE table.
    mixed = _table(_KERNEL, _ORACLE)
    assert _chunked_label(mixed) == "chunked stream (mixed)"
    assert _chunked_label(mixed, _table(_KERNEL)) == "chunked stream (mixed)"
    # A table whose only executed work is Python reads pandas, as before.
    assert _chunked_label(_table(_ORACLE)) == "chunked stream (pandas)"


def test_classify_route_chunked_an_arrow_plus_python_table_is_pandas():
    # No compiled kernel ran, so the table is pandas whatever else it ran (Dennis R1, V2-LOG 6).
    assert _chunked_label(_table(_ARROW, _ORACLE)) == "chunked stream (pandas)"
    assert _chunked_label(_table(_ARROW)) == "chunked stream (pandas)"


def test_classify_route_chunked_leaves_empty_input_tables_out():
    empty = _table(reason="empty_input")
    assert _chunked_label(empty, _table(_KERNEL)) == "chunked stream (native)"  # M-C12
    assert _chunked_label(empty) == "chunked stream (pandas)"
    assert _chunked_label(empty, empty) == "chunked stream (pandas)"


def test_classify_route_chunked_reads_the_single_table_and_mixed_route_blocks():
    one = classify_route(
        chunked=True,
        any_generate=False,
        quality_metrics={"chunked_route": _table(_KERNEL)},
    )
    assert one.label == "chunked stream (native)"
    mixed_route = {
        "mixed_route": {
            "mask_tables": {
                "a": {"chunked_route": _table(_KERNEL)},
                "b": {"chunked_route": _table(_ORACLE)},
            }
        }
    }
    got = classify_route(chunked=True, any_generate=False, quality_metrics=mixed_route)
    assert got.label == "chunked stream (mixed)"


def test_classify_route_generate_only_reports_execution_mode():
    route = classify_route(
        chunked=False,
        any_generate=True,
        quality_metrics={"execution": {"execution_mode": "sequential"}},
    )
    assert route.applicable is False
    assert route.state is None
    assert route.label == "sequential"


def test_classify_route_generate_only_without_execution_metrics_is_neutral():
    route = classify_route(chunked=False, any_generate=True, quality_metrics=None)
    assert route.applicable is False
    assert route.label == "n/a (not a unified-slice candidate)"


def test_classify_route_non_full_frame_mask_only_reports_execution_mode():
    """A mask-only job that routed out-of-core/sequential (FK fan-out) is
    NOT a unified-slice candidate either -- see plan approach 4's
    "full-frame job" qualifier."""
    route = classify_route(
        chunked=False,
        any_generate=False,
        quality_metrics={"execution": {"execution_mode": "out_of_core"}},
    )
    assert route.applicable is False
    assert route.label == "out_of_core"


def test_classify_route_full_frame_without_activation_is_pandas_legacy():
    route = classify_route(
        chunked=False,
        any_generate=False,
        quality_metrics={"execution": {"execution_mode": "full_frame"}},
    )
    assert route.applicable is True
    assert route.state == "pandas"
    assert route.label == "pandas (legacy adapter)"


def test_classify_route_activation_with_no_compiled_kernel_is_unified_slice_state():
    """Build-time correction P1-2: passthrough/redact/truncate-only jobs
    activate the unified slice WITHOUT the companion; never label this
    'pandas'."""
    route = classify_route(
        chunked=False,
        any_generate=False,
        quality_metrics={
            "execution": {"execution_mode": "full_frame"},
            "unified_slice_activation": {
                "activated": True,
                "nodes": {
                    "n1": {"operator": "native_passthrough", "compiled_kernel_executed": False},
                    "n2": {"operator": "native_redact", "compiled_kernel_executed": False},
                },
            },
        },
    )
    assert route.applicable is True
    assert route.state == "unified_slice"
    assert route.label == "unified slice (no compiled kernel)"
    assert "pandas" not in route.label


def test_classify_route_activation_with_compiled_kernel_is_native():
    route = classify_route(
        chunked=False,
        any_generate=False,
        quality_metrics={
            "execution": {"execution_mode": "full_frame"},
            "unified_slice_activation": {
                "activated": True,
                "nodes": {
                    "n1": {"operator": "native_passthrough", "compiled_kernel_executed": False},
                    "n2": {"operator": "native_keyed_hash", "compiled_kernel_executed": True},
                },
            },
        },
    )
    assert route.applicable is True
    assert route.state == "native"
    assert route.label == "native (compiled kernel)"


# ---------------------------------------------------------------------------
# pre_execution_gate -- require (--native)
# ---------------------------------------------------------------------------


def test_require_rejects_chunked_before_dispatch():
    with pytest.raises(NativeGateError) as exc_info:
        pre_execution_gate(
            intent="require", chunked=True, any_generate=False, config_dict={}, status=_ABSENT
        )
    assert exc_info.value.code == "native_require_not_a_candidate"
    text = str(exc_info.value)
    assert "--native is not supported with --chunked" in text
    assert "could never" not in text


def test_chunked_default_gate_does_not_check_the_companion():
    """A broken companion does not refuse a chunked run: the engine downgrades a table whose
    kernel fails to load, and the label says pandas (AT-C16, M-C11)."""
    result = pre_execution_gate(
        intent="default",
        chunked=True,
        any_generate=False,
        config_dict=_eligible_config(),
        status=_KAT_CORRUPT,
    )
    assert result.unified_slice_enabled is True


def test_require_rejects_generate_config_before_dispatch():
    with pytest.raises(NativeGateError) as exc_info:
        pre_execution_gate(
            intent="require", chunked=False, any_generate=True, config_dict={}, status=_ABSENT
        )
    assert exc_info.value.code == "native_require_not_a_candidate"


def test_require_never_probes_when_not_a_candidate(monkeypatch):
    """Stage 0 rejects before Stage 1's companion probe ever runs. `_boom`
    is actually installed (L1 fix, Codex round 3): a prior version of this
    test defined it but never wired it in, so it proved nothing about
    probing -- only that the chunked+require combo raises, which the
    dedicated `test_require_rejects_chunked_before_dispatch` already
    covers."""

    def _boom():
        raise AssertionError("probe should not run for a non-candidate --native request")

    monkeypatch.setattr("decoy._native_gate._probe_status", _boom)
    with pytest.raises(NativeGateError) as exc_info:
        pre_execution_gate(
            intent="require",
            chunked=True,
            any_generate=False,
            config_dict={},
            status=None,
        )
    assert exc_info.value.code == "native_require_not_a_candidate"


@pytest.mark.parametrize("status", [_ABSENT, _ABI_MISMATCH, _KAT_CORRUPT, _LOAD_ERROR])
def test_require_refuses_absent_or_broken_companion(status):
    with pytest.raises(NativeGateError) as exc_info:
        pre_execution_gate(
            intent="require",
            chunked=False,
            any_generate=False,
            config_dict=_eligible_config(),
            status=status,
        )
    assert exc_info.value.code == f"native_require_{status.reason}".replace("-", "_")


def test_require_proceeds_on_healthy_companion():
    result = pre_execution_gate(
        intent="require",
        chunked=False,
        any_generate=False,
        config_dict=_eligible_config(),
        status=_PRESENT_OK,
    )
    assert result.unified_slice_enabled is True
    assert result.info_message is None
    assert result.warn_message is None


def test_require_refuses_live_vault_writer_before_probing():
    """L5: admission always declines a live vault writer regardless of
    companion health (`resident_contract_admission`), so `--native --vault`
    is a Stage-0-style refusal, not a companion check -- status=None here
    would blow up in `_probe_status()` if the short-circuit were missing."""
    with pytest.raises(NativeGateError) as exc_info:
        pre_execution_gate(
            intent="require",
            chunked=False,
            any_generate=False,
            config_dict=_eligible_config(),
            vault_active=True,
            status=None,
        )
    assert exc_info.value.code == "native_require_vault_active"


# ---------------------------------------------------------------------------
# pre_execution_gate -- disable (--no-native)
# ---------------------------------------------------------------------------


def test_disable_forces_unified_slice_off():
    result = pre_execution_gate(
        intent="disable",
        chunked=False,
        any_generate=False,
        config_dict=_eligible_config(),
        status=_PRESENT_OK,
    )
    assert result.unified_slice_enabled is False


def test_disable_warns_on_broken_companion():
    result = pre_execution_gate(
        intent="disable",
        chunked=False,
        any_generate=False,
        config_dict=_eligible_config(),
        status=_KAT_CORRUPT,
    )
    assert result.unified_slice_enabled is False
    assert result.warn_message is not None
    assert "kat-corrupt" in result.warn_message


def test_disable_does_not_warn_on_absent_companion():
    result = pre_execution_gate(
        intent="disable",
        chunked=False,
        any_generate=False,
        config_dict=_eligible_config(),
        status=_ABSENT,
    )
    assert result.warn_message is None


def test_disable_on_non_candidate_never_probes():
    # chunked=True -> not a candidate; status=None would blow up in
    # _probe_status() (a real decoy_engine import) if the short-circuit
    # were missing, so passing None here proves the probe never fires.
    result = pre_execution_gate(
        intent="disable", chunked=True, any_generate=False, config_dict={}, status=None
    )
    assert result.unified_slice_enabled is False
    assert result.warn_message is None


# ---------------------------------------------------------------------------
# pre_execution_gate -- default (no flag)
# ---------------------------------------------------------------------------


def test_default_on_non_candidate_never_probes_and_stays_enabled():
    result = pre_execution_gate(
        intent="default", chunked=False, any_generate=True, config_dict={}, status=None
    )
    assert result.unified_slice_enabled is True
    assert result.info_message is None


def test_default_with_a_redact_only_config_stays_enabled():
    ineligible = {"tables": [{"name": "t", "columns": [{"name": "c", "strategy": "redact"}]}]}
    result = pre_execution_gate(
        intent="default", chunked=False, any_generate=False, config_dict=ineligible, status=None
    )
    assert result.unified_slice_enabled is True
    assert result.info_message is None


def test_default_with_absent_companion_is_silent():
    result = pre_execution_gate(
        intent="default",
        chunked=False,
        any_generate=False,
        config_dict=_eligible_config(),
        status=_ABSENT,
    )
    assert result.unified_slice_enabled is True
    assert result.info_message is None


def test_default_with_healthy_companion_is_silent():
    result = pre_execution_gate(
        intent="default",
        chunked=False,
        any_generate=False,
        config_dict=_eligible_config(),
        status=_PRESENT_OK,
    )
    assert result.unified_slice_enabled is True
    assert result.info_message is None
    assert result.warn_message is None


def test_default_with_live_vault_writer_never_probes(monkeypatch):
    """A live `--vault` writer declines admission regardless of config
    shape (`resident_contract_admission`); the default gate must not probe
    the companion at all, with or without a live writer."""

    def _boom():
        raise AssertionError("probe should not run when vault_active=True")

    monkeypatch.setattr("decoy._native_gate._probe_status", _boom)
    result = pre_execution_gate(
        intent="default",
        chunked=False,
        any_generate=False,
        config_dict=_eligible_config(),
        vault_active=True,
    )
    assert result.unified_slice_enabled is True
    assert result.info_message is None


@pytest.mark.parametrize("status", [_ABI_MISMATCH, _KAT_CORRUPT, _LOAD_ERROR])
def test_default_with_broken_companion_runs_on_python_and_never_refuses(status):
    """The CLI keeps no copy of the engine's native rules, so a default run is
    never refused for a broken companion: it stays enabled, the engine falls
    back to Python and its fallback notice reports it."""
    result = pre_execution_gate(
        intent="default",
        chunked=False,
        any_generate=False,
        config_dict=_eligible_config(),
        status=status,
    )
    assert result.unified_slice_enabled is True
    assert result.warn_message is None
    assert result.info_message is None


def test_default_never_probes_the_companion(monkeypatch):
    def _boom():
        raise AssertionError("a default run needs no companion probe")

    monkeypatch.setattr("decoy._native_gate._probe_status", _boom)
    result = pre_execution_gate(
        intent="default", chunked=False, any_generate=False, config_dict=_eligible_config()
    )
    assert result.unified_slice_enabled is True


# ---------------------------------------------------------------------------
# post_run_verify -- Stage 2 (--native's post-run evidence check)
# ---------------------------------------------------------------------------


def _route(state):
    return classify_route(
        chunked=False,
        any_generate=False,
        quality_metrics=(
            {"execution": {"execution_mode": "full_frame"}}
            if state == "pandas"
            else {
                "execution": {"execution_mode": "full_frame"},
                "unified_slice_activation": {
                    "activated": True,
                    "nodes": {
                        "n1": {
                            "operator": "native_keyed_hash",
                            "compiled_kernel_executed": state == "native",
                        }
                    },
                },
            }
        ),
    )


def test_post_run_verify_noop_for_default_intent():
    post_run_verify(intent="default", route=_route("pandas"))  # must not raise


def test_post_run_verify_noop_for_disable_intent():
    post_run_verify(intent="disable", route=_route("pandas"))  # must not raise


def test_post_run_verify_passes_require_intent_on_native_route():
    post_run_verify(intent="require", route=_route("native"))  # must not raise


@pytest.mark.parametrize("state", ["pandas", "unified_slice"])
def test_post_run_verify_fails_closed_require_intent_without_native_evidence(state):
    with pytest.raises(NativeGateError) as exc_info:
        post_run_verify(intent="require", route=_route(state))
    assert exc_info.value.code == "native_require_no_evidence"


def test_post_run_verify_fails_closed_on_non_applicable_route():
    non_candidate_route = classify_route(
        chunked=False,
        any_generate=False,
        quality_metrics={"execution": {"execution_mode": "sequential"}},
    )
    with pytest.raises(NativeGateError) as exc_info:
        post_run_verify(intent="require", route=non_candidate_route)
    assert exc_info.value.code == "native_require_no_evidence"


def _run_pipeline_without_the_keywords(config, sources=None, *, engine_version):
    raise AssertionError("never called")


def test_no_native_passes_the_keyword_whatever_the_run_pipeline_signature(monkeypatch):
    monkeypatch.setattr("decoy_engine.run_pipeline", _run_pipeline_without_the_keywords)
    assert run_pipeline_kwargs(PreGateResult(unified_slice_enabled=False)) == {
        "unified_slice_enabled": False
    }
    assert run_pipeline_kwargs(PreGateResult(unified_slice_enabled=True)) == {}


def test_fallback_notice_default_intent_gives_summary_and_hint():
    from types import SimpleNamespace

    from decoy_engine import reasons

    code = str(reasons.warning.NATIVE_COMPANION_MISSING)
    spec = reasons.find("warning", code)
    assert spec is not None
    result = SimpleNamespace(native_fallback_code=code)
    assert fallback_notice(result, intent="default") == f"{spec.summary} {FALLBACK_HINT}"


def test_fallback_notice_is_none_for_require_disable_and_no_code():
    from types import SimpleNamespace

    from decoy_engine import reasons

    code = str(reasons.warning.NATIVE_COMPANION_MISSING)
    assert fallback_notice(SimpleNamespace(native_fallback_code=code), intent="require") is None
    assert fallback_notice(SimpleNamespace(native_fallback_code=code), intent="disable") is None
    assert fallback_notice(SimpleNamespace(native_fallback_code=None), intent="default") is None


# AT-15: every code a native refusal promotes to the `--json` envelope is a valid reason code,
# at the producer. The literal spellings are the frozen contract (plan 7.3).
_BROKEN_CODES = {
    "abi-mismatch": "abi_mismatch",
    "kat-corrupt": "kat_corrupt",
    "load-error": "load_error",
}


def _refusal(intent: str, status, **kwargs):
    with pytest.raises(NativeGateError) as info:
        pre_execution_gate(
            intent=intent,  # type: ignore[arg-type]
            chunked=kwargs.pop("chunked", False),
            any_generate=False,
            config_dict=_eligible_config(),
            status=status,
            **kwargs,
        )
    return info.value


@pytest.mark.parametrize("reason", sorted(_BROKEN_CODES))
def test_the_broken_companion_code_is_a_valid_reason_code_under_native(reason):
    from decoy.ui.output import is_reason_code

    status = _status(reason, present=True, ok=False, abi_actual=_ABI)
    require = _refusal("require", status)

    assert require.code == f"native_require_{_BROKEN_CODES[reason]}"
    assert is_reason_code(require.code)
    assert reason in str(require)  # the message keeps the engine reason


def test_require_with_an_absent_companion_has_a_valid_code():
    from decoy.ui.output import is_reason_code

    assert _refusal("require", _ABSENT).code == "native_require_absent"
    assert is_reason_code("native_require_absent")


def test_every_other_native_refusal_code_is_a_valid_reason_code():
    from decoy.ui.output import is_reason_code

    codes = {
        _refusal("require", _PRESENT_OK, chunked=True).code: "native_require_not_a_candidate",
        _refusal("require", _PRESENT_OK, vault_active=True).code: "native_require_vault_active",
    }
    for got, expected in codes.items():
        assert got == expected
        assert is_reason_code(got)
