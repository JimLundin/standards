import fcntl
import os
import time
from contextlib import contextmanager
from typing import Final
lazy from collections.abc import Callable, Generator, Sequence
lazy from pathlib import Path

from ordered.types import FrozenList

from checks.runtime.cache import cache_root

FOLDER: Final = "slots"
PAUSE: Final = 0.1


def cores() -> int:
    return os.process_cpu_count() or 1


def held(path: Path) -> FrozenList[int]:
    descriptor = os.open(path, os.O_RDWR | os.O_CREAT, 0o600)
    try:
        fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        os.close(descriptor)
        return FrozenList()
    return FrozenList((descriptor,))


def taken(paths: Sequence[Path], wanted: int) -> list[int]:
    found: list[int] = []
    for path in paths:
        if len(found) == wanted:
            break
        found.extend(held(path))
    return found


@contextmanager
def granted(
    wanted: int | None = None,
    size: int | None = None,
    folder: Path | None = None,
    pause: Callable[[float], object] = time.sleep,
) -> Generator[int]:
    count = size or cores()
    where = folder or cache_root() / FOLDER
    where.mkdir(parents=True, exist_ok=True)
    paths = [where / str(index) for index in range(count)]
    limit = min(wanted or count, count)
    descriptors = taken(paths, limit)
    while not descriptors:
        _ = pause(PAUSE)
        descriptors = taken(paths, limit)
    try:
        yield len(descriptors)
    finally:
        for descriptor in descriptors:
            os.close(descriptor)
