from typing import Final, Literal, assert_never, final
lazy from collections.abc import Sequence

from standards_runtime.collections import FrozenList, FrozenOrderedSet
from standards_runtime.records import record

from checks.base.schema import closed_record
from checks.base.values import Reason, reason_of, status_name
lazy from checks.base import values
lazy from checks.base.values import Finding

type Kind = Literal["check", "command"]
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
    status: values.Status


@final
@record
class LoggedRun:
    status: values.Status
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
class LanguageCheckResult:
    language: str
    check: str
    scope: str
    key: str | None
    decision: Decision
    findings: Sequence[Finding]


@final
@record
class CommandCheckResult:
    language: str
    check: str
    scope: str
    key: str | None
    decision: Decision
    findings: Sequence[Finding]


type CheckResult = LanguageCheckResult | CommandCheckResult


@final
@closed_record
@record
class CheckLine:
    language: str
    kind: Kind
    check: str
    scope: str
    key: str | None
    status: Status
    reason: Reason | None
    logged: Logged | None
    findings: Sequence[Finding]
    record: Literal["check"] = "check"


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


def kind_of(result: CheckResult) -> Kind:
    match result:
        case LanguageCheckResult():
            return "check"
        case CommandCheckResult():
            return "command"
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


def check_line(result: CheckResult) -> CheckLine:
    return CheckLine(
        language=result.language,
        kind=kind_of(result),
        check=result.check,
        scope=result.scope,
        key=result.key,
        status=status_of(result.decision),
        reason=reason_in(result.decision),
        logged=logged_in(result.decision),
        findings=result.findings,
    )
