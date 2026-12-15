"""Checks on a resident run's result, before anything is published."""

from decoy.cli.io.resident._target_set import (
    TARGET_TABLE_MISSING as TARGET_TABLE_MISSING,
)
from decoy.cli.io.resident._target_set import (
    TargetTableMissingError as TargetTableMissingError,
)
from decoy.cli.io.resident._target_set import (
    file_targets as file_targets,
)
from decoy.cli.io.resident._target_set import (
    missing_target_tables as missing_target_tables,
)
from decoy.cli.io.resident._target_set import (
    refuse_missing_targets as refuse_missing_targets,
)
