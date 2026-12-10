from typing import Final, Literal, assert_never, final
lazy from collections.abc import Sequence

from standards_runtime.collections import FrozenList, FrozenOrderedSet
from standards_runtime.records import record

from checks.base.schema import closed_record
from checks.base.values import Reason, reason_of, status_name
lazy from checks.base.values import Finding
lazy from checks.base.values import Status as VerdictStatus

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
@record
class Judged:
    status: VerdictStatus


@final
@record
class LoggedRun:
    status: VerdictStatus
    logged: Logged


@final
@record
class Recorded: ...


@final
@record
class Unproven: ...


type Decision = Judged | LoggedRun | Recorded | Unproven


@final
@record
class CheckResult:
    language: str
    unit: str
    scope: str
    key: str | None
    decision: Decision
    findings: Sequence[Finding]


@final
@record
class SuiteResult:
    language: str
    unit: str
    scope: str
    key: str | None
    decision: Decision
    findings: Sequence[Finding]


type UnitResult = CheckResult | SuiteResult


@final
@closed_record
@record
class UnitLine:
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


def kind_of(result: UnitResult) -> Kind:
    match result:
        case CheckResult():
            return "check"
        case SuiteResult():
            return "suite"
        case _:
            assert_never(result)


def status_of(decision: Decision) -> Status:
    match decision:
        case Judged(status=status) | LoggedRun(status=status):
            return status_name(status)
        case Recorded():
            return "recorded"
        case Unproven():
            return "unproven"
        case _:
            assert_never(decision)


def reason_in(decision: Decision) -> Reason | None:
    match decision:
        case Judged(status=status) | LoggedRun(status=status):
            return reason_of(status)
        case Recorded() | Unproven():
            return None
        case _:
            assert_never(decision)


def logged_in(decision: Decision) -> Logged | None:
    match decision:
        case LoggedRun(logged=logged):
            return logged
        case Judged() | Recorded() | Unproven():
            return None
        case _:
            assert_never(decision)


def unit_line(result: UnitResult) -> UnitLine:
    return UnitLine(
        language=result.language,
        kind=kind_of(result),
        unit=result.unit,
        scope=result.scope,
        key=result.key,
        status=status_of(result.decision),
        reason=reason_in(result.decision),
        logged=logged_in(result.decision),
        findings=result.findings,
    )
