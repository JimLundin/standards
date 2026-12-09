from dataclasses import dataclass
from typing import Final, Literal, final
lazy from collections.abc import Sequence

from standards_runtime.ordered import FrozenList, FrozenOrderedSet

from checks.base.schema import closed_record
lazy from checks.base.values import Finding

type Kind = Literal["check", "suite"]
type Status = Literal[
    "passed", "failed", "flaky", "skipped", "recorded", "unproven"
]
type RunStatus = Literal["passed", "failed", "error"]

FAILING: Final[FrozenOrderedSet[Status]] = FrozenOrderedSet((
    "failed",
    "unproven",
))
PASSING: Final[FrozenOrderedSet[Status]] = FrozenOrderedSet(("passed", "flaky"))
EXIT_CODES: Final[FrozenList[RunStatus]] = FrozenList((
    "passed",
    "failed",
    "error",
))


@final
@closed_record
@dataclass(frozen=True, slots=True)
class UnitResult:
    language: str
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


@final
@closed_record
@dataclass(frozen=True, slots=True)
class RunResult:
    status: RunStatus
    errors: Sequence[str]
    logs: str
    record: Literal["run"] = "run"


def run_status(
    statuses: Sequence[Status], *, errors: Sequence[str]
) -> RunStatus:
    if errors:
        return "error"
    return (
        "failed" if any(status in FAILING for status in statuses) else "passed"
    )


def exit_code(status: RunStatus) -> int:
    return EXIT_CODES.index(status)
