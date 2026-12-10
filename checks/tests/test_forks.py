from dataclasses import replace
from functools import partial
from os import getpid
lazy from pathlib import Path

from standards_runtime.collections import FrozenOrderedDict
from standards_testkit.fakes import Spy
from standards_testkit.shells import shell

from checks.runtime.forks import UNFINISHED, concurrently
lazy from checks.runtime.shell import Shell


def telling(name: str, status: int, given: Shell) -> int:
    _ = given.write(f"{name} {getpid()}\n")
    _ = given.tell(f"{name} told\n")
    _ = given.write(f"{name} done\n")
    return status


def broken(given: Shell) -> int:
    message = f"{given.folder} broke"
    raise ValueError(message)


def collected(tmp_path: Path) -> tuple[Shell, Spy[str]]:
    seen: Spy[str] = Spy()
    return replace(shell(tmp_path), write=seen.record, tell=seen.record), seen


def test_tasks_run_in_their_own_processes_keeping_their_lines_together(
    tmp_path: Path,
) -> None:
    given, seen = collected(tmp_path)
    tasks = (
        ("a", partial(telling, "a", 0)),
        ("b", partial(telling, "b", 3)),
        ("c", broken),
    )
    assert concurrently(tasks, shell=given) == FrozenOrderedDict({
        "a": 0,
        "b": 3,
        "c": UNFINISHED,
    })
    *lines, crash = seen.seen()
    first, told, second, other = lines
    assert told == "a told\n"
    assert other == "b told\n"
    assert first.startswith("a ")
    assert first.endswith("\na done\n")
    assert second.startswith("b ")
    assert f" {getpid()}\n" not in first + second
    assert crash.startswith("Traceback")
    assert crash.endswith(f"ValueError: {tmp_path} broke\n")


def test_one_task_runs_in_this_process(tmp_path: Path) -> None:
    given, seen = collected(tmp_path)
    assert concurrently(
        (("a", partial(telling, "a", 1)),), shell=given
    ) == FrozenOrderedDict({"a": 1})
    assert seen.seen() == (f"a {getpid()}\n", "a told\n", "a done\n")
