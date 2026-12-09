from dataclasses import dataclass
from typing import final
lazy from collections.abc import Callable
lazy from pathlib import Path

lazy from standards_runtime.ordered import FrozenOrderedDict

lazy from checks.plan.declaration import Tools
lazy from checks.runtime.notes import Failure
lazy from checks.runtime.package import Package


@final
@dataclass(frozen=True, slots=True)
class Shell:
    folder: str
    environment: FrozenOrderedDict[str, str]
    tools: Tools
    home: Path
    languages: FrozenOrderedDict[str, Callable[[], Package]]
    clock: Callable[[], float]
    write: Callable[[str], object]
    tell: Callable[[str], object]
    unfetched: Failure | None = None
