"""The finished manifest as it is hashed and stored."""

from __future__ import annotations

import json
from typing import Any

from decoy.safe_url import display_safe


def shown_manifest(manifest: dict[str, Any]) -> dict[str, Any]:
    """`manifest` with every key and text through the display boundary. Paths keep the rule that
    recorded them, so `report verify` finds the files."""
    shown = display_safe(manifest)
    for key in ("pipeline_path", "project_manifest"):
        if key in manifest:
            shown[key] = manifest[key]
    for group in ("input_fingerprints", "output_fingerprints"):
        for before, after in zip(manifest[group].values(), shown[group].values(), strict=True):
            after["path"] = before["path"]
    # Plain dicts again: the manifest check takes no subclass. The file is written as JSON.
    plain: dict[str, Any] = json.loads(json.dumps(shown))
    return plain
