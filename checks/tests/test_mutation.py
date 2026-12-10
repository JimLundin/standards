import pytest
from standards_runtime.collections import FrozenList

from checks.base.mutation import MUTATION_SCORE, Tally, tallied


def test_a_check_passes_at_the_score_and_fails_below_it() -> None:
    assert MUTATION_SCORE == 80
    assert Tally(killed=4, survived=1).passes()
    assert not Tally(killed=79, survived=20, uncovered=1).passes()
    assert Tally(killed=80, survived=19, uncovered=1).passes()


@pytest.mark.parametrize(
    "tally", FrozenList((Tally(), Tally(killed=4), Tally(killed=1)))
)
def test_a_small_check_without_survivors_passes(tally: Tally) -> None:
    assert tally.passes()


@pytest.mark.parametrize(
    "tally",
    FrozenList((
        Tally(killed=3, survived=1),
        Tally(uncovered=1),
        Tally(killed=2, uncovered=1),
    )),
)
def test_a_small_check_with_survivors_is_scored(tally: Tally) -> None:
    assert not tally.passes()


def test_a_tally_counts_each_fate() -> None:
    fates = ("killed", "survived", "killed", "uncovered", "killed")
    assert tallied(fates) == Tally(killed=3, survived=1, uncovered=1)
    assert tallied(()) == Tally()


def test_a_tally_reports_its_score_and_judgement() -> None:
    assert Tally(killed=56, survived=12).text() == (
        "kill score 82% (56 of 68 counted mutants killed) passes"
    )
    assert Tally(killed=3, uncovered=1).text() == (
        "kill score 75% (3 of 4 counted mutants killed) is below 80%"
    )
    assert Tally().text() == (
        "kill score 100% (0 of 0 counted mutants killed) passes"
    )
