"""Public entry to the verified install of a signed release candidate (PERF-GUIDE S3a-2).

The benchmark release run imports this module, not the private one the release smoke also uses,
so both consumers meet the same install steps, installed-executable accessors and root cleanup.
"""

from __future__ import annotations

from packaging_tools._verified_install import StepFailed, VerifiedInstall, verified_install

__all__ = ["StepFailed", "VerifiedInstall", "verified_install"]
