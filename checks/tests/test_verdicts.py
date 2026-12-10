from typing import Final

from standards_runtime.collections import FrozenList

from checks.base.values import Finding, Reason, Verdict
from checks.plan.verdicts import FAILED, NOT_STARTED, exited, stopped

MISSING: Final = Verdict(
    status="skipped",
    reason=Reason(text="tool not installed", fix="install the tool"),
)
FINDING: Final = Finding(rule="rule", message="message", path="a.ts", line=3)


def test_exited_judges_the_status_with_the_findings() -> None:
    assert exited(0, missing=MISSING) == Verdict(status="passed")
    assert exited(0, missing=MISSING, findings=(FINDING,)) == Verdict(
        status="passed", findings=FrozenList((FINDING,))
    )
    assert exited(1, missing=MISSING, findings=(FINDING,)) == Verdict(
        status="failed", findings=FrozenList((FINDING,))
    )
    assert exited(2, missing=MISSING) == Verdict(status="failed")
    assert exited(NOT_STARTED, missing=MISSING, findings=(FINDING,)) is MISSING


def test_stopped_names_the_stop_a_status_calls_for() -> None:
    assert stopped(NOT_STARTED, missing=MISSING, failure=FAILED) is MISSING
    assert stopped(1, missing=MISSING, failure=FAILED) is FAILED
    assert stopped(0, missing=MISSING, failure=FAILED) is None
    assert stopped(1, missing=MISSING, failure=FAILED, tolerated=1) is None
    assert stopped(2, missing=MISSING, failure=FAILED, tolerated=1) is FAILED
