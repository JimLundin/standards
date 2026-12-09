import os
import signal
from contextlib import contextmanager, suppress
lazy from collections.abc import Generator, Sequence

lazy from ordered.types import FrozenList

from checks.plan.budget import descendants, parents_of
from checks.runtime.process import run


class OverBudgetError(Exception):
    ended: FrozenList[int]

    def __init__(self, ended: Sequence[int]) -> None:
        super().__init__(f"over budget; ended {len(ended)} processes")
        self.ended = FrozenList(ended)


def family() -> FrozenList[int]:
    table = run("ps", "-e", "-o", "pid=", "-o", "ppid=").stdout
    return descendants(parents_of(table), os.getpid())


def killed(pids: Sequence[int]) -> None:
    for pid in pids:
        with suppress(ProcessLookupError, PermissionError):
            os.kill(pid, signal.SIGKILL)


def ended(*_: object) -> None:
    members = family()
    killed(members)
    raise OverBudgetError(members)


@contextmanager
def bounded(seconds: float) -> Generator[None]:
    previous = signal.signal(signal.SIGALRM, ended)
    _ = signal.setitimer(signal.ITIMER_REAL, seconds)
    try:
        yield
    finally:
        _ = signal.setitimer(signal.ITIMER_REAL, 0)
        _ = signal.signal(signal.SIGALRM, previous)
