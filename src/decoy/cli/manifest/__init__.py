"""The evidence-manifest refusal and its typed text. `decoy.cli.evidence` re-exports the names."""

from decoy.cli.manifest import _text as text
from decoy.cli.manifest._error import (
    ManifestError,
    malformed_error,
    manifest_refusal,
    manifest_text,
    outside_project_error,
)
from decoy.cli.manifest._quarantine import quarantine_warning, with_set_aside

__all__ = [
    "ManifestError",
    "malformed_error",
    "manifest_refusal",
    "manifest_text",
    "outside_project_error",
    "quarantine_warning",
    "text",
    "with_set_aside",
]
