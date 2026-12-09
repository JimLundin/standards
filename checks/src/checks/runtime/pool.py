from contextlib import contextmanager
from fcntl import LOCK_EX, LOCK_NB, flock
from os import O_CREAT, O_RDWR, close, process_cpu_count
from os import open as open_descriptor
from time import sleep
from typing import Final
lazy from collections.abc import Callable, Generator, Sequence
lazy from pathlib import Path

from standards_runtime.collections import FrozenList

FOLDER: Final = "slots"
PAUSE: Final = 0.1


def cores() -> int:
    return process_cpu_count() or 1


def held(path: Path) -> FrozenList[int]:
    descriptor = open_descriptor(path, O_RDWR | O_CREAT, 0o600)
    try:
        flock(descriptor, LOCK_EX | LOCK_NB)
    except BlockingIOError:
        close(descriptor)
        return FrozenList()
    return FrozenList((descriptor,))


def taken(paths: Sequence[Path], *, wanted: int) -> Sequence[int]:
    found = FrozenList[int]()
    for path in paths:
        if len(found) == wanted:
            break
        found += held(path)
    return found


@contextmanager
def granted(
    folder: Path,
    *,
    wanted: int | None = None,
    size: int | None = None,
    pause: Callable[[float], object] = sleep,
) -> Generator[int]:
    count = size or cores()
    folder.mkdir(parents=True, exist_ok=True)
    paths = FrozenList(folder / str(index) for index in range(count))
    limit = min(wanted or count, count)
    while not (descriptors := taken(paths, wanted=limit)):
        _ = pause(PAUSE)
    try:
        yield len(descriptors)
    finally:
        for descriptor in descriptors:
            close(descriptor)
