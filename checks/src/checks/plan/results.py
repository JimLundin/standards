from dataclasses import dataclass
from typing import Literal
lazy from collections.abc import Sequence

from checks.base.decoding import closed_record
lazy from checks.base.sides import Language

type Tier = Literal["commit", "step", "release"]
type Kind = Literal["check", "suite"]
type Status = Literal[
    "passed", "failed", "flaky", "skipped", "recorded", "unproven"
]


@closed_record
@dataclass(frozen=True, slots=True)
class Finding:
    rule: str
    message: str
    path: str | None = None
    line: int | None = None


@closed_record
@dataclass(frozen=True, slots=True)
class UnitResult:
    language: Language
    kind: Kind
    unit: str
    scope: str
    key: str | None
    status: Status
    reason: str | None
    fix: str | None
    log: str | None
    seconds: float | None
    findings: Sequence[Finding]
    record: Literal["unit"] = "unit"

    def __post_init__(self) -> None:
        if (self.log is None) != (self.seconds is None):
            message = "a unit that ran has both a log and its seconds"
            raise ValueError(message)
        if self.fix is not None and self.reason is None:
            message = "a fix stands beside the reason it answers"
            raise ValueError(message)
