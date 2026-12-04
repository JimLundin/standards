from dataclasses import dataclass, field
from typing import Literal, Protocol
lazy from collections.abc import Callable, Mapping

from ordered.types import FrozenList, FrozenOrderedDict

lazy from checks.base.git_index import Snapshot
lazy from checks.base.sides import Side
lazy from checks.base.values import Finding
lazy from checks.plan.results import Tier
lazy from checks.plan.tools import Tool

type Scope = Literal["project", "packages", "modules"]
type Fingerprint = Callable[[Context], str | None]
type Probe = Callable[[Context], bool]
type Step = Callable[[Context, FrozenList[str]], Verdict]


@dataclass(frozen=True, slots=True)
class Context:
    project: str
    standards: str
    pins: FrozenOrderedDict[str, str]
    snapshot: Snapshot | None
    logs: str
    duplication_base: str | None = None


@dataclass(frozen=True, slots=True)
class Command:
    argv: FrozenList[str]
    env: FrozenOrderedDict[str, str] = field(default_factory=FrozenOrderedDict)
    cwd: str = "."


@dataclass(frozen=True, slots=True)
class Verdict:
    status: Literal["passed", "failed", "flaky", "skipped"]
    reason: str | None = None
    fix: str | None = None
    findings: FrozenList[Finding] = field(default_factory=FrozenList)
    passed: FrozenList[str] = field(default_factory=FrozenList)


@dataclass(frozen=True, slots=True)
class Sources:
    host: str
    available: Probe
    proven: Probe


@dataclass(frozen=True, slots=True)
class Unit:
    check: str
    tier: Tier
    scope: Scope
    run: Command | Step | Verdict
    last: Tier = "release"
    tools: FrozenList[str] = field(default_factory=FrozenList)
    version: Fingerprint | None = None
    side: Side | None = None
    paths: FrozenList[str] = field(default_factory=FrozenList)
    inputs: Fingerprint | None = None
    packages: FrozenList[str] = field(default_factory=FrozenList)
    sources: Sources | None = None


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
