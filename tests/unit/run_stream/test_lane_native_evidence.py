"""ROA C1: `classify_route` is a thin reader of the engine's `route_summary`.

The lane's compiled-kernel evidence reaches the CLI as `compiled_kernel_ran`, and `--native`
passes on it. The CLI computes no state of its own (engine #1095, #1102).
"""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from decoy import _native_gate

_LANE = {"execution": {"execution_mode": "full_frame"}}


def _summary(
    *, ran: bool, state: str | None, label: str | None = "chunked (native)"
) -> SimpleNamespace:
    return SimpleNamespace(
        label=label,
        native_applicable=state is not None,
        native_state=state,
        compiled_kernel_ran=ran,
        planned_route=None,
        transitions=(),
    )


@pytest.mark.parametrize(
    ("ran", "state"), [(True, "native"), (False, "python"), (False, "arrow"), (True, "mixed")]
)
def test_lane_run_takes_state_from_the_engine_summary(
    monkeypatch: pytest.MonkeyPatch, ran: bool, state: str
) -> None:
    monkeypatch.setattr("decoy_engine.route_summary", lambda qm: _summary(ran=ran, state=state))
    route = _native_gate.classify_route(_LANE)
    assert route.applicable and route.state == state and route.compiled_kernel_ran is ran


def test_native_lane_passes_the_require_check(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("decoy_engine.route_summary", lambda qm: _summary(ran=True, state="mixed"))
    _native_gate.post_run_verify(intent="require", route=_native_gate.classify_route(_LANE))


def test_lane_without_compiled_evidence_refuses_require(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        "decoy_engine.route_summary", lambda qm: _summary(ran=False, state="python")
    )
    route = _native_gate.classify_route(_LANE)
    with pytest.raises(_native_gate.NativeGateError, match="no output was written"):
        _native_gate.post_run_verify(intent="require", route=route)


def test_a_run_with_no_backend_has_no_native_view(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        "decoy_engine.route_summary", lambda qm: _summary(ran=False, state=None, label=None)
    )
    route = _native_gate.classify_route(_LANE)
    assert (route.applicable, route.state, route.label) == (False, None, None)
