from contextlib import ExitStack
from dataclasses import replace
from itertools import batched
from os import _exit, fork, waitpid, waitstatus_to_exitcode
from sys import exception
from tempfile import TemporaryFile
from traceback import print_exception
from typing import IO, Final, Never, final
lazy from collections.abc import Callable, Sequence

from standards_runtime.collections import FrozenList, FrozenOrderedDict
from standards_runtime.records import record

from checks.runtime import pool
lazy from checks.runtime.shell import Shell

UNFINISHED: Final = 2
ALONE: Final = 1

type Task = Callable[[Shell], int]


@final
@record
class Forked:
    name: str
    pid: int
    output: IO[str]
    errors: IO[str]


def flushed(forked: Forked, *, status: int) -> int:
    forked.output.flush()
    forked.errors.flush()
    return status


def ended(task: Task, *, shell: Shell, forked: Forked) -> Never:
    try:
        _exit(
            flushed(
                forked,
                status=task(
                    replace(
                        shell,
                        write=forked.output.write,
                        tell=forked.errors.write,
                    )
                ),
            )
        )
    finally:
        if error := exception():
            print_exception(error, file=forked.errors)
        _exit(flushed(forked, status=UNFINISHED))


def opened(stack: ExitStack) -> IO[str]:
    return stack.enter_context(TemporaryFile("w+", encoding="utf-8"))


def forked(name: str, *, task: Task, shell: Shell, stack: ExitStack) -> Forked:
    output, errors = opened(stack), opened(stack)
    started = Forked(name=name, pid=fork(), output=output, errors=errors)
    if started.pid == 0:
        ended(task, shell=shell, forked=started)
    return started


def told(file: IO[str], *, write: Callable[[str], object]) -> None:
    _ = file.seek(0)
    if text := file.read():
        _ = write(text)


def joined(started: Forked, *, shell: Shell) -> int:
    _, status = waitpid(started.pid, 0)
    told(started.output, write=shell.write)
    told(started.errors, write=shell.tell)
    code = waitstatus_to_exitcode(status)
    return code if code >= 0 else UNFINISHED


def together(
    tasks: Sequence[tuple[str, Task]], *, shell: Shell
) -> FrozenList[tuple[str, int]]:
    with ExitStack() as stack:
        started = FrozenList(
            forked(name, task=task, shell=shell, stack=stack)
            for name, task in tasks
        )
        return FrozenList(
            (each.name, joined(each, shell=shell)) for each in started
        )


def concurrently(
    tasks: Sequence[tuple[str, Task]], *, shell: Shell
) -> FrozenOrderedDict[str, int]:
    if len(tasks) <= ALONE:
        return FrozenOrderedDict((name, task(shell)) for name, task in tasks)
    return FrozenOrderedDict(
        done
        for group in batched(tasks, pool.cores(), strict=False)
        for done in together(group, shell=shell)
    )
