"""STUB for red-first evidence; replaced by the real module in the next commit."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable

from decoy.distribution import release_key
from decoy.distribution.errors import InstallError, TrustCode

STATEMENT_SCHEMA = "cli-key-rotation/v1"
_STATEMENT_FILE = Path(__file__).resolve().parent / "key_rotation.json"


class TrustRefusal(InstallError):
    def __init__(self, code: TrustCode) -> None:
        super().__init__(f"refusing ({code.value})")
        self.code = code


@dataclass(frozen=True)
class TrustDecision:
    main_pem: str
    epoch: int
    revoked: frozenset[str]
    serial_floor: int


@dataclass(frozen=True)
class Extract:
    statement: dict[str, Any] | None
    field_present: bool
    schema_version: str | None


def decode(document: bytes) -> Extract:
    return Extract(None, False, None)


def validate_statement(envelope: dict[str, Any], *, backup_pem: str) -> Any:
    return None


def check_release_pins(main_text: str, backup_text: str, statement: bytes | None) -> list[str]:
    return []


def resolve_main_key(document: bytes, signature_b64: str, home: Path) -> TrustDecision:
    return TrustDecision(release_key.pinned_public_pem(), 1, frozenset(), 0)


def local_key(home: Path, verify: Callable[[str], bool]) -> str:
    return release_key.pinned_public_pem()


def committed_statement() -> str | None:
    return None
