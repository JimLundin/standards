import json
import re
from dataclasses import asdict, dataclass
from itertools import batched
from typing import Literal
lazy from collections.abc import Sequence

from ordered.types import FrozenList, FrozenOrderedSet

from checks.core.exceptions import EXCEPTIONS, EXCEPTIONS_FILE
from checks.core.schema import closed_record
from checks.core.suites import NAME
from checks.core.units import SHA1_OBJECT_NAME_LENGTH
from checks.core.values import (
    Inputs,
    InvalidInputError,
    Outcome,
    Request,
    Schema,
    Wanted,
    accepted,
)

type Status = Literal["proven", "missing", "error"]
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


VERIFICATION_PLAN: Schema[VerificationPlan] = Schema("VerificationPlan")


def request(arguments: Sequence[str], inputs: Inputs) -> Request:
    return Request(
        FrozenList((EXCEPTIONS,)),
        stdin=True,
        documents=FrozenList((EXCEPTIONS_FILE,)),
        wanted=FrozenList(
            Wanted(VERIFICATION_PLAN, inputs.stdin)
            for mode in tuple(arguments)[:1]
            if mode != "emit"
        ),
    )


def run(arguments: Sequence[str], inputs: Inputs) -> Outcome:
    match tuple(arguments):
        case ("emit", code):
            status = exit_status(code)
            plan = verify(status, emit(status, inputs.stdin))
        case ("validate", code) | ("github", code):
            plan = verify(
                exit_status(code),
                accepted(inputs.records, VERIFICATION_PLAN, inputs.stdin),
            )
        case _:
            message = "Use verify-plan emit, validate or github with the process exit status"
            raise InvalidInputError(message)
    if tuple(arguments)[:1] == ("github",):
        return Outcome(
            FrozenList((
                f"missing={'true' if plan.status == 'missing' else 'false'}",
                f"checks={','.join(plan.checks)}",
                f"suites={','.join(plan.suites)}",
            ))
        )
    return Outcome(FrozenList((json.dumps(asdict(plan)),)))
