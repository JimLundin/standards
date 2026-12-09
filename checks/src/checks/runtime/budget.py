from contextlib import contextmanager, suppress
from os import getpid, kill
from signal import ITIMER_REAL, SIGALRM, SIGKILL, setitimer, signal
lazy from collections.abc import Generator, Sequence

lazy from standards_runtime.collections import FrozenList

from checks.plan.budget import descendants, parents_of
from checks.runtime.process import run


class OverBudgetError(Exception):
    ended: FrozenList[int]

    def __init__(self, ended: Sequence[int]) -> None:
        super().__init__(f"over budget; ended {len(ended)} processes")
        self.ended = FrozenList(ended)


def family() -> FrozenList[int]:
    table = run("ps", "-e", "-o", "pid=", "-o", "ppid=").stdout
    return descendants(parents_of(table), root=getpid())


def killed(pids: Sequence[int]) -> None:
    for pid in pids:
        with suppress(ProcessLookupError, PermissionError):
            kill(pid, SIGKILL)


def ended(*_: object) -> None:
    members = family()
    killed(members)
    raise OverBudgetError(members)


@contextmanager
def bounded(seconds: float) -> Generator[None]:
    previous = signal(SIGALRM, ended)
    _ = setitimer(ITIMER_REAL, seconds)
    try:
        yield
    finally:
        _ = setitimer(ITIMER_REAL, 0)
        _ = signal(SIGALRM, previous)
