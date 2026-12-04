import re
from dataclasses import dataclass
from typing import Literal
lazy from collections.abc import Sequence

from ordered.types import FrozenList, FrozenOrderedSet

from checks.base.schema import (
    InvalidInputError,
    Malformed,
    closed_record,
    valid,
)
from checks.base.values import Outcome
from checks.plan.suites import NAME
from checks.plan.units import SHA1_OBJECT_NAME_LENGTH
lazy from checks.plan.results import Kind, UnitResult

type Status = Literal["proven", "missing", "error"]
STATUSES: FrozenList[Status] = FrozenList(("proven", "missing", "error"))
NO_KEY = "-"
KEY = re.compile(rf"-|[0-9A-Fa-f]{{{SHA1_OBJECT_NAME_LENGTH}}}")


@closed_record
@dataclass(frozen=True, slots=True)
class MissingPass:
    scope: str
    unit: str
    key: str


@closed_record
@dataclass(frozen=True, slots=True)
class VerificationPlan:
    status: Status
    missing: Sequence[MissingPass]
    checks: Sequence[str]
    suites: Sequence[str]


def named(unproven: Sequence[UnitResult], kind: Kind) -> FrozenList[str]:
    return FrozenList(
        sorted(
            FrozenOrderedSet(
                result.unit for result in unproven if result.kind == kind
            )
        )
    )


def projected(
    results: Sequence[UnitResult], errors: Sequence[str]
) -> VerificationPlan:
    unproven = FrozenList(
        result for result in results if result.status == "unproven"
    )
    if errors or not unproven:
        return VerificationPlan(
            status="error" if errors else "proven",
            missing=(),
            checks=(),
            suites=(),
        )
    return VerificationPlan(
        status="missing",
        missing=tuple(
            MissingPass(
                scope=result.scope, unit=result.unit, key=result.key or NO_KEY
            )
            for result in unproven
        ),
        checks=tuple(named(unproven, "check")),
        suites=tuple(named(unproven, "suite")),
    )


def exit_code(status: Status) -> int:
    return STATUSES.index(status)


def valid_record(record: MissingPass) -> bool:
    return bool(record.scope and KEY.fullmatch(record.key))


def verify(status: Status, plan: VerificationPlan) -> VerificationPlan:
    if plan.status != status:
        message = "Verification plan disagrees with the process exit status"
        raise InvalidInputError(message)
    missing = FrozenOrderedSet(record.unit for record in plan.missing)
    selected = FrozenOrderedSet((*plan.checks, *plan.suites))
    if (
        missing != selected
        or bool(missing) != (status == "missing")
        or not all(map(NAME.fullmatch, selected))
        or not all(map(valid_record, plan.missing))
    ):
        message = (
            "Verification plan has an invalid missing pass or unit selection"
        )
        raise InvalidInputError(message)
    return plan


def exit_status(value: str) -> Status:
    match value:
        case "0":
            return "proven"
        case "1":
            return "missing"
        case "2":
            return "error"
        case _:
            message = f"Invalid verification exit status {value}"
            raise InvalidInputError(message)


def github(code: str, sent: VerificationPlan | Malformed) -> Outcome:
    plan = verify(exit_status(code), valid(sent))
    return Outcome(
        FrozenList((
            f"missing={'true' if plan.status == 'missing' else 'false'}",
            f"checks={','.join(plan.checks)}",
            f"suites={','.join(plan.suites)}",
        ))
    )


def unclean(expected: str, actual: str, changes: str) -> str | None:
    if actual == expected and not changes:
        return None
    return f"::error::Expected a clean checkout of {expected}, found {actual}\n"


def invalid(error: InvalidInputError) -> str:
    return f"::error::Invalid verification plan: verify-plan: {error}\n"


def ended(status: int, *, required: bool) -> int | None:
    if status == 1 and not required:
        return None
    return status or None


def outputs(outcome: Outcome) -> str:
    return "".join(f"{line}\n" for line in outcome.lines)
