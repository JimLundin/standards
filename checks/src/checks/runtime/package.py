from dataclasses import field
from typing import Protocol, TypedDict, Unpack, final
lazy from collections.abc import Callable, Iterable, Mapping

from standards_runtime.collections import FrozenList, FrozenOrderedDict
from standards_runtime.records import record
lazy from standards_runtime.results import Result

lazy from checks.base.comments import Source
lazy from checks.base.exceptions import Excepted, Issue
lazy from checks.base.pins import Pins
lazy from checks.base.schema import Malformed
lazy from checks.base.sides import Files
lazy from checks.plan.declaration import Check, Context, Tools
lazy from checks.plan.selection import Selection
lazy from checks.plan.tools import Tool
lazy from checks.rules.repository.drift import Snapshot


class Parse(Protocol):
    @staticmethod
    def __call__(file: str, /, *, text: str) -> Source: ...


class Findings(Protocol):
    @staticmethod
    def __call__(
        snapshot: Snapshot, /, *, parsed: Mapping[str, Source]
    ) -> Iterable[Issue]: ...


class Suppressions(Protocol):
    @staticmethod
    def __call__(
        parsed: Mapping[str, Source], /, **excepted: Unpack[Excepted]
    ) -> Iterable[Issue]: ...


class Project(TypedDict, closed=True):
    project: str


class ToolsOf(Protocol):
    @staticmethod
    def __call__(
        standards: str, /, **project: Unpack[Project]
    ) -> Result[FrozenList[Tool], Malformed]: ...


class Pinned(TypedDict, closed=True):
    pins: Pins


class Unready(Protocol):
    @staticmethod
    def __call__(standards: str, /, **pinned: Unpack[Pinned]) -> str | None: ...


def always_ready(_standards: str, **_: Unpack[Pinned]) -> None:
    return None


@final
@record
class Readers:
    parse: Parse
    findings: Findings
    suppressions: Suppressions


@final
@record
class Package:
    language: str
    files: Files
    tools: ToolsOf
    checks: Callable[[Context], FrozenList[Check]]
    toolchain: Callable[[Context], str]
    packages: Callable[[Context], FrozenOrderedDict[str, str]] = lambda _: (
        FrozenOrderedDict[str, str]()
    )
    generated: Callable[[Context], str | None] = lambda _: ""
    unready: Unready = always_ready
    command_check_packages: bool = False
    config: FrozenList[str] = field(default_factory=FrozenList)


type Loader = Callable[[], Result[Package, Malformed]]


@final
@record
class Run:
    package: Package
    selection: Selection
    project: str
    home: str
    pins: Pins
    logs: str
    tools: Tools
    environment: FrozenOrderedDict[str, str]
    languages: FrozenOrderedDict[str, Files]
