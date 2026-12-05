import os
import sys

import pytest
from ordered.types import FrozenList, FrozenOrderedDict

from checks.plan.budget import (
    CEILING,
    FLOOR,
    Ceiling,
    budget_of,
    ceiling_of,
    descendants,
    durations_of,
    durations_text,
    estimate,
    over_budget,
    parents_of,
    place_of,
    run_line,
    span,
    took,
)
from checks.runtime.budget import OverBudgetError, bounded
from checks.runtime.process import run


def test_a_budget_is_four_times_the_last_run_within_its_bounds() -> None:
    assert budget_of(None, CEILING) == CEILING
    assert budget_of(10, CEILING) == FLOOR
    assert budget_of(300, CEILING) == 1200
    assert budget_of(3000, CEILING) == CEILING
    assert budget_of(3000, 7200) == 7200
    assert budget_of(None, 7200) == 7200


def test_the_ceiling_is_an_hour_unless_the_variable_gives_seconds() -> None:
    assert ceiling_of(None) == Ceiling(CEILING)
    assert ceiling_of("7200") == Ceiling(7200)
    assert ceiling_of("1.5").error is not None


@pytest.mark.parametrize(
    ("seconds", "told"),
    [
        (0, "0s"),
        (59, "59s"),
        (60, "1m 00s"),
        (3599, "59m 59s"),
        (3661, "1h 01m"),
    ],
)
def test_a_span_reads_as_hours_minutes_and_seconds(
    seconds: int, told: str
) -> None:
    assert span(seconds) == told


def test_a_unit_over_its_budget_names_its_time_budget_and_log() -> None:
    assert over_budget(1300, 1200, "/logs/test.log") == (
        "over budget: 21m 40s of 20m 00s; log: /logs/test.log"
    )


def test_durations_round_trip_and_skip_malformed_lines() -> None:
    lasted = FrozenOrderedDict({"lint": 12, "test": 300})
    assert durations_of(durations_text(lasted)) == lasted
    assert durations_of("x\tlint\n12\t\n5\tformat\n7\ta\tb\n") == {
        "format": 5,
        "a\tb": 7,
    }
    assert took(lasted, "lint", 3.6) == {"lint": 4, "test": 300}


def test_a_place_is_one_per_origin_folder_and_language() -> None:
    first = place_of("git@host:a.git", "", "python")
    assert len(first) == 32
    assert first != place_of("git@host:a.git", "sub/", "python")
    assert first != place_of("git@host:a.git", "", "rust")


def test_a_plan_line_gives_the_last_duration_and_the_budget() -> None:
    assert run_line("test", 300, CEILING) == (
        "plan: test run; last took 5m 00s; budget 20m 00s"
    )
    assert run_line("test", None, CEILING) == (
        "plan: test run; no recorded duration; budget 1h 00m"
    )


def test_the_estimate_sums_the_known_durations() -> None:
    lasted = FrozenOrderedDict({"lint": 30, "test": 90})
    assert estimate((), lasted) == "nothing"
    assert estimate(("lint",), lasted) == "1 unit, about 30s"
    assert estimate(("lint", "test"), lasted) == "2 units, about 2m 00s"
    assert estimate(("lint", "new"), lasted) == (
        "2 units, about 30s, not counting 1 with no recorded duration"
    )
    assert estimate(("new",), lasted) == "1 unit, none with a recorded duration"


def test_the_family_of_a_process_is_its_descendants() -> None:
    parents = parents_of(
        "  1     0\n 10     1\n 11    10\n 12    11\n 20     1\nbad\n 30 x\n"
    )
    assert descendants(parents, 10) == FrozenList((11, 12))
    assert descendants(parents, 1) == FrozenList((10, 11, 12, 20))
    assert descendants(parents, 12) == FrozenList()


def test_a_unit_past_its_budget_has_its_processes_ended() -> None:
    with pytest.raises(OverBudgetError) as over, bounded(0.5):
        _ = run(sys.executable, "-c", "import time; time.sleep(30)")
    assert over.value.ended
    for pid in over.value.ended:
        with pytest.raises(ProcessLookupError):
            os.kill(pid, 0)
    with bounded(30):
        assert run(sys.executable, "-c", "pass").returncode == 0
