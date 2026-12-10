from dataclasses import replace
from typing import Final
lazy from collections.abc import Sequence

from standards_runtime.collections import FrozenList

from checks.base.values import Reason, Verdict
lazy from checks.base.values import Finding

NOT_STARTED: Final = 127
FAILED: Final = Verdict(status="failed")


def stopped(
    status: int, *, missing: Verdict, failure: Verdict, tolerated: int = 0
) -> Verdict | None:
    match status:
        case _ if status == NOT_STARTED:
            return missing
        case _ if status > tolerated:
            return failure
        case _:
            return None


def verdict_of(status: int, *, findings: Sequence[Finding] = ()) -> Verdict:
    return Verdict(
        status="passed" if status == 0 else "failed",
        findings=FrozenList(findings),
    )


def exited(
    status: int, *, missing: Verdict, findings: Sequence[Finding] = ()
) -> Verdict:
    if status == NOT_STARTED:
        return missing
    return verdict_of(status, findings=findings)


def explained(verdict: Verdict, *, log: str) -> Verdict:
    if verdict.status != "failed" or verdict.reason or verdict.findings:
        return verdict
    *_, ending = ("", *(line for line in log.splitlines() if line.strip()))
    told = ending.strip()
    return replace(verdict, reason=Reason(text=told) if told else None)
