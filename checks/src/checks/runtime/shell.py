from typing import final
lazy from collections.abc import Callable
lazy from pathlib import Path

from standards_runtime.records import record
lazy from standards_runtime.collections import FrozenOrderedDict
lazy from standards_runtime.results import Result

lazy from checks.base.schema import Malformed
lazy from checks.plan.declaration import Tools
lazy from checks.runtime.notes import Failure
lazy from checks.runtime.package import Package


@final
@record
class Shell:
    folder: str
    environment: FrozenOrderedDict[str, str]
    tools: Tools
    home: Path
    languages: FrozenOrderedDict[str, Callable[[], Result[Package, Malformed]]]
    clock: Callable[[], float]
    write: Callable[[str], object]
    tell: Callable[[str], object]
    unfetched: Failure | None = None
