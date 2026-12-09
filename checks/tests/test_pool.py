from contextlib import ExitStack
lazy from pathlib import Path

import pytest

from checks.runtime.pool import PAUSE, cores, granted


def test_two_runs_started_together_share_a_pool_of_two(tmp_path: Path) -> None:
    seen: list[tuple[int, float]] = []
    with ExitStack() as first:
        held = first.enter_context(granted(None, 2, tmp_path))

        def waited(seconds: float) -> None:
            seen.append((held, seconds))
            first.close()

        with granted(None, 2, tmp_path, waited) as second:
            assert second == 2
    assert seen == [(2, PAUSE)]


def test_a_run_takes_the_free_slots_it_wants_and_waits_for_one(
    tmp_path: Path,
) -> None:
    pauses: list[float] = []

    def waited(seconds: float) -> None:
        pauses.append(seconds)
        if len(pauses) == 2:
            raise TimeoutError

    with granted(1, 3, tmp_path) as first, granted(None, 3, tmp_path) as rest:
        assert (first, rest) == (1, 2)
        with pytest.raises(TimeoutError), granted(1, 3, tmp_path, waited):
            pass
    assert pauses == [PAUSE, PAUSE]
    assert sorted(path.name for path in tmp_path.iterdir()) == ["0", "1", "2"]
    with granted(5, 3, tmp_path) as again:
        assert again == 3


def test_the_pool_is_one_slot_per_core(tmp_path: Path) -> None:
    with granted(None, None, tmp_path) as jobs:
        assert jobs == cores() >= 1
