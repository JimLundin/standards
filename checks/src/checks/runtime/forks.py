import os
import sys
import tempfile
import traceback
from contextlib import ExitStack
from dataclasses import dataclass, replace
from itertools import batched
from typing import IO, Final, Never, final
lazy from collections.abc import Callable, Sequence

from ordered.types import FrozenList, FrozenOrderedDict

from checks.runtime import pool
lazy from checks.runtime.shell import Shell

UNFINISHED: Final = 2
ALONE: Final = 1

type Task = Callable[[Shell], int]


@final
@dataclass(frozen=True, slots=True)
class Forked:
    name: str
    pid: int
    output: IO[str]
    errors: IO[str]


def ended(task: Task, shell: Shell, forked: Forked) -> Never:
    status = UNFINISHED
    try:
        status = task(
            replace(shell, write=forked.output.write, tell=forked.errors.write)
        )
    finally:
        if (error := sys.exception()) is not None:
            traceback.print_exception(error, file=forked.errors)
        forked.output.flush()
        forked.errors.flush()
        os._exit(status)


def opened(stack: ExitStack) -> IO[str]:
    return stack.enter_context(tempfile.TemporaryFile("w+", encoding="utf-8"))


def forked(name: str, task: Task, shell: Shell, stack: ExitStack) -> Forked:
    output, errors = opened(stack), opened(stack)
    started = Forked(name, os.fork(), output, errors)
    if started.pid == 0:
        ended(task, shell, started)
    return started


def told(file: IO[str], write: Callable[[str], object]) -> None:
    _ = file.seek(0)
    if text := file.read():
        _ = write(text)


def joined(started: Forked, shell: Shell) -> int:
    _, status = os.waitpid(started.pid, 0)
    told(started.output, shell.write)
    told(started.errors, shell.tell)
    code = os.waitstatus_to_exitcode(status)
    return code if code >= 0 else UNFINISHED


def together(
    tasks: Sequence[tuple[str, Task]], shell: Shell
) -> FrozenList[tuple[str, int]]:
    with ExitStack() as stack:
        started = FrozenList(
            forked(name, task, shell, stack) for name, task in tasks
        )
        return FrozenList((each.name, joined(each, shell)) for each in started)


def concurrently(
    tasks: Sequence[tuple[str, Task]], shell: Shell
) -> FrozenOrderedDict[str, int]:
    if len(tasks) <= ALONE:
        return FrozenOrderedDict((name, task(shell)) for name, task in tasks)
    return FrozenOrderedDict(
        done
        for group in batched(tasks, pool.cores(), strict=False)
        for done in together(group, shell)
    )
