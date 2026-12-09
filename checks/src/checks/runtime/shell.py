from dataclasses import dataclass
lazy from collections.abc import Callable
lazy from pathlib import Path

lazy from ordered.types import FrozenOrderedDict

lazy from checks.plan.declaration import Tools
lazy from checks.runtime.package import Package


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
