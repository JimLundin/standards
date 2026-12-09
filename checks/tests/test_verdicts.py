from typing import Final

from standards_runtime.collections import FrozenList

from checks.base.values import Finding, Verdict
from checks.plan.verdicts import NOT_STARTED, exited

MISSING: Final = Verdict(
    status="skipped", reason="tool not installed", fix="install the tool"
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
