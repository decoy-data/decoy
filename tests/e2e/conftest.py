"""Fixtures shared by the e2e tests that drive the native companion."""

from __future__ import annotations

import sys
from collections.abc import Iterable
from dataclasses import dataclass, field
from types import SimpleNamespace
from typing import TYPE_CHECKING, Any

import pytest

if TYPE_CHECKING:
    import pandas as pd


@pytest.fixture
def force_absent_companion(monkeypatch: pytest.MonkeyPatch) -> None:
    """The companion is genuinely absent for the CLI probe and the engine's own admission.

    Setting the module to None makes any import of it raise ImportError, whether or not a real
    companion is installed in this environment.
    """
    monkeypatch.setitem(sys.modules, "decoy_engine_native", None)


# ---------------------------------------------------------------------------------------------
# Fake detector models (INIT-SCAN-SCAFFOLD C12; C3a reuses them).
#
# A scan or init test that needs model evidence asks for `fake_models`. The fake stands in at the
# two places the CLI and the engine look a model up, so the real engine scan code runs on real
# data and only the model scores are fixed:
#   - `decoy.cli.scanning._detectors.load_detector_set`, the CLI preflight (it records its calls);
#   - the engine's model pass: `load_detectors`, `classify_frame` and `ner_rates`.
# The classifier is `lgbm-v1 0.1.0` (band `high`) and the NER model `en_core_web_sm 3.8.0`
# (bucket `>=50%`). The classifier hits any column named `email`; NER hits columns named `notes`
# and `email`, so `email` carries two hits and `notes` one.
# The scores read the column names, never a cell, so a marker in a cell cannot reach the evidence.
# ---------------------------------------------------------------------------------------------

CLASSIFIER_ID, CLASSIFIER_VERSION = "lgbm-v1", "0.1.0"
NER_ID, NER_VERSION = "en_core_web_sm", "3.8.0"
FAKE_CLASSIFIER_COLUMN, FAKE_NER_COLUMNS = "email", ("notes", "email")
FAKE_NER_DETECTOR = "person_name"


@dataclass
class FakeModels:
    """The recorded calls of the fake detector loaders."""

    loads: list[tuple[tuple[str, ...], str]] = field(default_factory=list)
    refusal: Any = None  # a `ModelStatus` the fake preflight returns instead of a loaded set


def _fake_detector_set(sources: Iterable[str]) -> object:
    from decoy_engine.detection import ModelRef
    from decoy_engine.profiling.model_pack._detectors import DetectorSet

    manifest = SimpleNamespace(pack_id=CLASSIFIER_ID, version=CLASSIFIER_VERSION)
    return DetectorSet(
        sources=tuple(sources),
        classifier_pack={"manifest": manifest} if "classifier" in sources else None,
        ner=ModelRef(NER_ID, NER_VERSION) if "ner" in sources else None,
    )


@pytest.fixture
def fake_models(monkeypatch: pytest.MonkeyPatch) -> FakeModels:
    from decoy_engine.profiling import _model_pass

    fake = FakeModels()

    def load_detector_set(detectors: Iterable[str], ner_model: str) -> tuple[object, object]:
        fake.loads.append((tuple(detectors), ner_model))
        if fake.refusal is not None:
            return None, fake.refusal
        return _fake_detector_set(tuple(detectors)), None

    def load_detectors(sources: Iterable[str], **_: object) -> object:
        return _fake_detector_set(tuple(sources))

    def classify_frame(
        pack: object, frame: pd.DataFrame, *, subsample: bool = False
    ) -> dict[str, Any]:
        return {
            str(c): {"label": "email" if c == FAKE_CLASSIFIER_COLUMN else None, "band": "high"}
            for c in frame.columns
        }

    def ner_rates(series: pd.Series, *, model: str) -> dict[str, Any]:
        if series.name not in FAKE_NER_COLUMNS:
            return {}
        rate = SimpleNamespace(hit=True, bucket=">=50%", scanned_cells=len(series))
        return {FAKE_NER_DETECTOR: rate}

    monkeypatch.setattr(
        "decoy.cli.scanning._detectors.load_detector_set", load_detector_set, raising=True
    )
    monkeypatch.setattr(_model_pass, "load_detectors", load_detectors)
    monkeypatch.setattr(_model_pass, "classify_frame", classify_frame)
    monkeypatch.setattr(_model_pass, "ner_rates", ner_rates)
    return fake
