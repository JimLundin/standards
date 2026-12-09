from dataclasses import dataclass, field
from typing import Protocol, TypedDict, Unpack, final
lazy from collections.abc import Callable, Iterable, Mapping

from ordered.types import FrozenList, FrozenOrderedDict

lazy from checks.base.comments import Source
lazy from checks.base.exceptions import Exceptions, Issue
lazy from checks.plan.declaration import Context, Tools, Unit
lazy from checks.plan.selection import Selection
lazy from checks.plan.tools import Tool
lazy from checks.rules.repository.drift import Snapshot


class Parse(Protocol):
    def __call__(self, file: str, /, *, text: str) -> Source: ...


class Findings(Protocol):
    def __call__(
        self, snapshot: Snapshot, /, *, parsed: Mapping[str, Source]
    ) -> Iterable[Issue]: ...


class Excepted(TypedDict, closed=True):
    exceptions: Exceptions


class Suppressions(Protocol):
    def __call__(
        self, parsed: Mapping[str, Source], /, **excepted: Unpack[Excepted]
    ) -> Iterable[Issue]: ...


class Project(TypedDict, closed=True):
    project: str


class ToolsOf(Protocol):
    def __call__(
        self, standards: str, /, **project: Unpack[Project]
    ) -> FrozenList[Tool]: ...


class Pinned(TypedDict, closed=True):
    pins: Mapping[str, str]


class Unready(Protocol):
    def __call__(
        self, standards: str, /, **pinned: Unpack[Pinned]
    ) -> str | None: ...


def always_ready(_standards: str, **_: Unpack[Pinned]) -> None:
    return None


@final
@dataclass(frozen=True, slots=True)
class Readers:
    parse: Parse
    findings: Findings
    suppressions: Suppressions


@final
@dataclass(frozen=True, slots=True)
class Package:
    language: str
    tools: ToolsOf
    units: Callable[[Context], FrozenList[Unit]]
    toolchain: Callable[[Context], str]
    packages: Callable[[Context], FrozenOrderedDict[str, str]] = lambda _: (
        FrozenOrderedDict[str, str]()
    )
    generated: Callable[[Context], str | None] = lambda _: ""
    unready: Unready = always_ready
    suite_packages: bool = False
    config: FrozenList[str] = field(default_factory=FrozenList)


@final
@dataclass(frozen=True, slots=True)
class Run:
    package: Package
    selection: Selection
    project: str
    home: str
    pins: FrozenOrderedDict[str, str]
    logs: str
    tools: Tools
    environment: FrozenOrderedDict[str, str]
