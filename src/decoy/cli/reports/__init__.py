"""`decoy report` subcommands that live outside `report.py`, which is over the module-size cap.

Other packages import these names, never `decoy.cli.reports._vault`.
"""

from decoy.cli.reports import _vault_text as vault_text
from decoy.cli.reports._refusal import (
    is_vault_code,
    vault_failure_text,
    vault_hint,
    vault_kept_text,
)
from decoy.cli.reports._unmask_origin import judge_vault, refuse_changed
from decoy.cli.reports._vault import VAULT_EPILOG, vault_command

__all__ = [
    "VAULT_EPILOG",
    "is_vault_code",
    "judge_vault",
    "refuse_changed",
    "vault_command",
    "vault_failure_text",
    "vault_hint",
    "vault_kept_text",
    "vault_text",
]
