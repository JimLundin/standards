import json
import re
from dataclasses import asdict, dataclass
from itertools import batched
from typing import Literal
lazy from collections.abc import Sequence

from ordered import FrozenList, FrozenOrderedSet

from checks.base.decoding import DecodeError, closed_record, decode_json
from checks.base.values import Inputs, Outcome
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


def emit(status: Status, records: str) -> VerificationPlan:
    if status != "missing":
        return VerificationPlan(status=status, missing=(), checks=(), suites=())
    fields = FrozenList(
        batched(records.removesuffix("\0").split("\0"), 4, strict=True)
    )
    return VerificationPlan(
        status=status,
        missing=tuple(
            MissingPass(scope=scope, unit=name, key=key)
            for _, scope, name, key in fields
        ),
        checks=tuple(
            sorted(
                FrozenOrderedSet(
                    name for kind, _, name, _ in fields if kind == "check"
                )
            )
        ),
        suites=tuple(
            sorted(
                FrozenOrderedSet(
                    name for kind, _, name, _ in fields if kind == "suite"
                )
            )
        ),
    )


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
        raise DecodeError(message)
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
        raise DecodeError(message)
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
            raise DecodeError(message)


def run(arguments: Sequence[str], inputs: Inputs) -> Outcome:
    match tuple(arguments):
        case ("emit", code):
            status = exit_status(code)
            plan = verify(status, emit(status, inputs.stdin))
        case ("validate", code) | ("github", code):
            plan = verify(
                exit_status(code), decode_json(inputs.stdin, VerificationPlan)
            )
        case _:
            message = "Use verify-plan emit, validate or github with the process exit status"
            raise DecodeError(message)
    if tuple(arguments)[:1] == ("github",):
        return Outcome(
            FrozenList((
                f"missing={'true' if plan.status == 'missing' else 'false'}",
                f"checks={','.join(plan.checks)}",
                f"suites={','.join(plan.suites)}",
            ))
        )
    return Outcome(FrozenList((json.dumps(asdict(plan)),)))
