"""The signed bundle carries every runtime extra, and the NER model pin agrees with the engine.

The release locks come from `lock.sh --release` with `--extra all --extra otel`. This sentry reads
the committed locks, so a lock regenerated without an extra, or an engine repin that moves the
model without `[ner_model]`, fails here before a release is built.
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

import pytest
from packaging.specifiers import SpecifierSet
from packaging.utils import canonicalize_name
from packaging.version import Version

from decoy.distribution import release_identity

if sys.version_info >= (3, 11):
    import tomllib
else:
    import tomli as tomllib

ROOT = Path(__file__).resolve().parents[3]
LOCKS = sorted((ROOT / "packaging_tools" / "locks").glob("runtime-*.lock"))
INPUTS = tomllib.loads((ROOT / "packaging_tools" / "release_inputs.toml").read_text("utf-8"))
MODEL = INPUTS["ner_model"]
# The packages each bundled extra must put in a lock.
REQUIRED = ("spacy", "boto3", "google-cloud-storage", "opentelemetry-sdk", "h3", "mimesis")
# Extras the bundle leaves out on purpose: no CLI feature calls them.
EXCLUDED = ("hvac", "paramiko")
_PIN = re.compile(r"^([A-Za-z0-9_.-]+)==(\S+)", re.MULTILINE)


def _pins(lock: Path) -> dict[str, Version]:
    return {
        canonicalize_name(name): Version(version.rstrip("\\"))
        for name, version in _PIN.findall(lock.read_text("utf-8"))
    }


def test_the_three_target_locks_exist() -> None:
    assert [p.name for p in LOCKS] == [
        "runtime-linux-aarch64.lock",
        "runtime-linux-x86_64.lock",
        "runtime-macos-arm64.lock",
    ]


@pytest.mark.parametrize("lock", LOCKS, ids=lambda p: p.name)
def test_each_release_lock_pins_every_bundled_extra(lock: Path) -> None:
    pins = _pins(lock)
    assert [name for name in REQUIRED if name not in pins] == []


@pytest.mark.parametrize("lock", LOCKS, ids=lambda p: p.name)
def test_the_unbundled_extras_stay_out(lock: Path) -> None:
    pins = _pins(lock)
    assert [name for name in EXCLUDED if name in pins] == []


@pytest.mark.parametrize("lock", LOCKS, ids=lambda p: p.name)
def test_the_locked_spacy_loads_the_bundled_model(lock: Path) -> None:
    spacy = _pins(lock)["spacy"]
    assert spacy in SpecifierSet(MODEL["spacy_range"])


def test_the_model_pin_equals_the_engine_pin() -> None:
    from decoy_engine.detection import ner

    wheel = ner.NER_MODEL_WHEELS[(ner.DEFAULT_NER_MODEL, ner.DEFAULT_NER_MODEL_VERSION)]
    url = (
        f"https://github.com/{release_identity.NER_MODEL_REPO}/releases/download/"
        f"{MODEL['tag']}/{MODEL['asset']}"
    )
    assert (MODEL["name"], MODEL["version"]) == (
        ner.DEFAULT_NER_MODEL,
        ner.DEFAULT_NER_MODEL_VERSION,
    )
    assert wheel.url == url
    assert wheel.sha256 == MODEL["sha256"]
    assert wheel.spacy_range == MODEL["spacy_range"]
