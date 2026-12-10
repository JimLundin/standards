from typing import Final, Literal, final
lazy from collections.abc import Sequence

from standards_runtime.collections import FrozenList, FrozenOrderedSet
from standards_runtime.records import record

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
@record
class Logged:
    log: str
    seconds: float


@final
@closed_record
@record
class Reason:
    text: str
    fix: str | None


def reason_of(reason: str | None, *, fix: str | None) -> Reason | None:
    return Reason(text=reason, fix=fix) if reason is not None else None


@final
@closed_record
@record
class UnitResult:
    language: str
    kind: Kind
    unit: str
    scope: str
    key: str | None
    status: Status
    reason: Reason | None
    logged: Logged | None
    findings: Sequence[Finding]
    record: Literal["unit"] = "unit"


@final
@closed_record
@record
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
