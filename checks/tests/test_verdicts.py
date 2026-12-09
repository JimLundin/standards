from typing import Final

import pytest
from ordered.types import FrozenList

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

MISSING: Final = Verdict("skipped", "tool not installed", "install the tool")
FINDING: Final = Finding("rule", "message", "a.ts", 3)


def stopped_with(error: pytest.ExceptionInfo[StoppedError]) -> Verdict:
    return error.value.verdict


def test_a_stop_carries_its_verdict_and_names_its_reason() -> None:
    stop = StoppedError(MISSING)
    assert stop.verdict is MISSING
    assert str(stop) == "tool not installed"
    assert Verdict("failed") == FAILED


@pytest.mark.parametrize(("found", "kept"), [(MISSING, None)])
def test_settled_and_present_stop_on_a_verdict_or_none(
    found: int | Verdict, kept: str | None
) -> None:
    assert settled("value") == "value"
    assert settled(0) == 0
    with pytest.raises(StoppedError) as stop:
        _ = settled(found)
    assert stopped_with(stop) is MISSING
    with pytest.raises(StoppedError) as stop:
        _ = present(kept, MISSING)
    assert stopped_with(stop) is MISSING


def test_present_passes_a_found_value() -> None:
    assert present("/bin/npm", MISSING) == "/bin/npm"
    assert not present("", MISSING)
    assert present(0, MISSING) == 0


def test_started_stops_only_on_a_command_that_did_not_start() -> None:
    assert NOT_STARTED == 127
    for status in (0, 1, 2, 126, 128):
        assert started(status, MISSING) == status
    with pytest.raises(StoppedError) as stop:
        _ = started(NOT_STARTED, MISSING)
    assert stopped_with(stop) is MISSING


def test_succeeded_stops_on_any_nonzero_status() -> None:
    succeeded(0, FAILED)
    for status in (1, 2, -1, NOT_STARTED):
        with pytest.raises(StoppedError) as stop:
            succeeded(status, MISSING)
        assert stopped_with(stop) is MISSING


def test_exited_judges_the_status_with_the_findings() -> None:
    assert exited(0, MISSING) == Verdict("passed")
    assert exited(0, MISSING, (FINDING,)) == Verdict(
        "passed", findings=FrozenList((FINDING,))
    )
    assert exited(1, MISSING, (FINDING,)) == Verdict(
        "failed", findings=FrozenList((FINDING,))
    )
    assert exited(2, MISSING) == Verdict("failed")
    with pytest.raises(StoppedError) as stop:
        _ = exited(NOT_STARTED, MISSING, (FINDING,))
    assert stopped_with(stop) is MISSING


def test_ensured_stops_only_when_the_condition_fails() -> None:
    ensured(MISSING, condition=True)
    with pytest.raises(StoppedError) as stop:
        ensured(MISSING, condition=False)
    assert stopped_with(stop) is MISSING
