from dataclasses import dataclass, field
from typing import Protocol
lazy from collections.abc import Callable, Iterable, Mapping, Sequence

from ordered.types import FrozenList, FrozenOrderedDict

lazy from checks.base.comments import Source
lazy from checks.base.exceptions import Exceptions, Issue
lazy from checks.plan.declaration import Context, Unit
lazy from checks.plan.selection import Selection
lazy from checks.plan.tools import Tool
lazy from checks.rules.repository.drift import Snapshot

type Write = Callable[[str], object]


class Planning(Protocol):
    def tools(self, standards: str, /) -> FrozenList[Tool]: ...


class Shell(Protocol):
    def toolchain(self, context: Context, /) -> str: ...

    def packages(self, context: Context, /) -> FrozenOrderedDict[str, str]: ...

    def generated(self, context: Context, /) -> str | None: ...

    def unready(
        self, standards: str, pins: Mapping[str, str], /
    ) -> str | None: ...


class Gate(Protocol):
    def units(self, context: Context, /) -> FrozenList[Unit]: ...


@dataclass(frozen=True, slots=True)
class Readers:
    parse: Callable[[str, str], Source]
    findings: Callable[[Snapshot, Mapping[str, Source]], Iterable[Issue]]
    suppressions: Callable[[Mapping[str, Source], Exceptions], Iterable[Issue]]


@dataclass(frozen=True, slots=True)
class Subcommand:
    name: str
    summary: str
    run: Callable[[Sequence[str], Write, Write], int]


@dataclass(frozen=True, slots=True)
class Package:
    language: str
    plan: Planning
    runtime: Shell
    gate: Gate
    suite_packages: bool = False
    commands: FrozenList[Subcommand] = field(default_factory=FrozenList)


@dataclass(frozen=True, slots=True)
class Run:
    package: Package
    selection: Selection
    project: str
    home: str
    pins: FrozenOrderedDict[str, str]
    logs: str
    duplication_base: str | None = None
