from dataclasses import replace
from typing import Final
lazy from collections.abc import Sequence

from standards_runtime.collections import FrozenList

from checks.base.values import Verdict
lazy from checks.base.values import Finding

NOT_STARTED: Final = 127
FAILED: Final = Verdict(status="failed")


class StoppedError(Exception):
    verdict: Verdict

    def __init__(self, verdict: Verdict) -> None:
        super().__init__(verdict.reason)
        self.verdict = verdict


def settled[T](found: T | Verdict) -> T:
    if isinstance(found, Verdict):
        raise StoppedError(found)
    return found


def present[T](found: T | None, *, missing: Verdict) -> T:
    if found is None:
        raise StoppedError(missing)
    return found


def started(status: int, *, missing: Verdict) -> int:
    if status == NOT_STARTED:
        raise StoppedError(missing)
    return status


def succeeded(status: int, *, failure: Verdict) -> None:
    if status:
        raise StoppedError(failure)


def ensured(failure: Verdict, *, condition: bool) -> None:
    if not condition:
        raise StoppedError(failure)


def verdict_of(status: int, *, findings: Sequence[Finding] = ()) -> Verdict:
    return Verdict(
        status="passed" if status == 0 else "failed",
        findings=FrozenList(findings),
    )


def exited(
    status: int, *, missing: Verdict, findings: Sequence[Finding] = ()
) -> Verdict:
    return verdict_of(started(status, missing=missing), findings=findings)


def explained(verdict: Verdict, *, log: str) -> Verdict:
    if verdict.status != "failed" or verdict.reason or verdict.findings:
        return verdict
    *_, ending = ("", *(line for line in log.splitlines() if line.strip()))
    return replace(verdict, reason=ending.strip() or None)
