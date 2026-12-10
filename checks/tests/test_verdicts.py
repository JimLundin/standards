from typing import Final

import pytest
from standards_runtime.collections import FrozenList

from checks.base.values import Finding, Verdict
from checks.plan.verdicts import (
    FAILED,
    NOT_STARTED,
    StoppedError,
    ensured,
    exited,
    present,
    settled,
    started,
    succeeded,
)

MISSING: Final = Verdict(
    status="skipped", reason="tool not installed", fix="install the tool"
)
FINDING: Final = Finding(rule="rule", message="message", path="a.ts", line=3)


def stopped_with(error: pytest.ExceptionInfo[StoppedError]) -> Verdict:
    return error.value.verdict


def test_a_stop_carries_its_verdict_and_names_its_reason() -> None:
    stop = StoppedError(MISSING)
    assert stop.verdict is MISSING
    assert str(stop) == "tool not installed"
    assert Verdict(status="failed") == FAILED


@pytest.mark.parametrize(("found", "kept"), FrozenList(((MISSING, None),)))
def test_settled_and_present_stop_on_a_verdict_or_none(
    found: int | Verdict, kept: str | None
) -> None:
    assert settled("value") == "value"
    assert settled(0) == 0
    with pytest.raises(StoppedError) as stop:
        _ = settled(found)
    assert stopped_with(stop) is MISSING
    with pytest.raises(StoppedError) as stop:
        _ = present(kept, missing=MISSING)
    assert stopped_with(stop) is MISSING


def test_present_passes_a_found_value() -> None:
    assert present("/bin/npm", missing=MISSING) == "/bin/npm"
    assert not present("", missing=MISSING)
    assert present(0, missing=MISSING) == 0


def test_started_stops_only_on_a_command_that_did_not_start() -> None:
    assert NOT_STARTED == 127
    for status in (0, 1, 2, 126, 128):
        assert started(status, missing=MISSING) == status
    with pytest.raises(StoppedError) as stop:
        _ = started(NOT_STARTED, missing=MISSING)
    assert stopped_with(stop) is MISSING


def test_succeeded_stops_on_any_nonzero_status() -> None:
    succeeded(0, failure=FAILED)
    for status in (1, 2, -1, NOT_STARTED):
        with pytest.raises(StoppedError) as stop:
            succeeded(status, failure=MISSING)
        assert stopped_with(stop) is MISSING


def test_exited_judges_the_status_with_the_findings() -> None:
    assert exited(0, missing=MISSING) == Verdict(status="passed")
    assert exited(0, missing=MISSING, findings=(FINDING,)) == Verdict(
        status="passed", findings=FrozenList((FINDING,))
    )
    assert exited(1, missing=MISSING, findings=(FINDING,)) == Verdict(
        status="failed", findings=FrozenList((FINDING,))
    )
    assert exited(2, missing=MISSING) == Verdict(status="failed")
    with pytest.raises(StoppedError) as stop:
        _ = exited(NOT_STARTED, missing=MISSING, findings=(FINDING,))
    assert stopped_with(stop) is MISSING


def test_ensured_stops_only_when_the_condition_fails() -> None:
    ensured(MISSING, condition=True)
    with pytest.raises(StoppedError) as stop:
        ensured(MISSING, condition=False)
    assert stopped_with(stop) is MISSING
