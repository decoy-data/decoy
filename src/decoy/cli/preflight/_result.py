"""The result of one preflight check and the accumulator that collects them."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

from decoy._display import Loc
from decoy._safe_messages import checked, render
from decoy._text_codes import ADVICE_CODE
from decoy._text_codes import CAPACITY_CHECK as CAPACITY_CHECK
from decoy._text_codes import DECLARED_COLUMNS_CHECK as DECLARED_COLUMNS_CHECK
from decoy._text_codes import NATIVE_COMPANION_CHECK as NATIVE_COMPANION_CHECK
from decoy._text_codes import PLAN_UNCOMPILABLE_CHECK as PLAN_UNCOMPILABLE_CHECK
from decoy._text_codes import SOURCE_UNREADABLE_CHECK as SOURCE_UNREADABLE_CHECK
from decoy.cli.gate._messages import is_advice

if TYPE_CHECKING:
    from decoy_engine.safe_output import SafeText

# The check names are spelled in `decoy._text_codes`; `decoy.cli.gate` keys its chunked-route rule
# on CAPACITY_CHECK, and PLAN_UNCOMPILABLE_CHECK is not it, so the downgrade leaves it a FAIL.
MEMORY_CHECK = ADVICE_CODE


def _checked(message: SafeText) -> SafeText:
    """The message after the safe-text check."""
    return checked(message, site="preflight.check_result")


@dataclass
class _CheckResult:
    name: str
    status: str  # "pass" | "warn" | "fail"
    message: SafeText
    location: str | None = None
    # OOM checker v1: the engine's capacity-refusal code (a member of its capacity set),
    # carried as its own field so a --json caller can assert on it directly
    # instead of parsing `message` text (R9).
    code: str | None = None
    # The capacity text without its verdict prefix, kept so the chunked route can rebuild the
    # advisory from typed text instead of cutting a prefix off a string.
    detail: SafeText | None = None

    def __post_init__(self) -> None:
        # The one constructor of a check. A source or target key can be a URL with a password, so
        # a location is built from its segments (`Loc.of`) and a plain string is refused. A name
        # or code that carries a key is built the same way.
        self.message = _checked(self.message)
        if self.location is not None and not isinstance(self.location, Loc):
            raise TypeError("a check location is built with Loc.of or Loc.parse")

    @property
    def text(self) -> str:
        """The plain text for a sink, after the safe-text check. The one reader of `message`."""
        return render(self.message)

    def to_dict(self) -> dict[str, Any]:
        d: dict[str, Any] = {
            "name": self.name,
            "status": self.status,
            "message": self.text,
        }
        if self.location is not None:
            d["location"] = self.location
        if self.code is not None:
            d["code"] = self.code
        return d


@dataclass
class _PreflightAccumulator:
    checks: list[_CheckResult] = field(default_factory=list)
    # OOM checker v1 (T7): an INSUFFICIENT capacity verdict must exit
    # EXIT_CAPACITY, not fold into the generic has_failures -> EXIT_INPUT
    # path -- tracked separately from `checks` status so the two exit
    # reasons can never be confused with each other.
    capacity_insufficient: bool = False

    def add_pass(
        self,
        name: str,
        message: SafeText,
        location: str | None = None,
        code: str | None = None,
    ) -> None:
        self.checks.append(
            _CheckResult(name=name, status="pass", message=message, location=location, code=code)
        )

    def add_warn(
        self,
        name: str,
        message: SafeText,
        location: str | None = None,
        code: str | None = None,
    ) -> None:
        self.checks.append(
            _CheckResult(name=name, status="warn", message=message, location=location, code=code)
        )

    def add_fail(
        self,
        name: str,
        message: SafeText,
        location: str | None = None,
        code: str | None = None,
        detail: SafeText | None = None,
    ) -> None:
        self.checks.append(
            _CheckResult(
                name=name,
                status="fail",
                message=message,
                location=location,
                code=code,
                detail=detail,
            )
        )

    @property
    def has_failures(self) -> bool:
        return any(c.status == "fail" for c in self.checks)

    @property
    def has_warnings(self) -> bool:
        """A warning that `--fail-on-warning` counts; the memory line is advice only."""
        return self.warn_count > 0

    @property
    def warn_count(self) -> int:
        """The warnings that count: advice is listed and counted nowhere."""
        return sum(1 for c in self.checks if c.status == "warn" and not is_advice(c.name))

    def to_dicts(self) -> list[dict[str, Any]]:
        return [c.to_dict() for c in self.checks]
