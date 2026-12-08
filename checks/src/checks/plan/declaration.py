from dataclasses import dataclass, field
from pathlib import PurePosixPath
from typing import Literal
lazy from collections.abc import Callable, Mapping

from ordered.types import FrozenList, FrozenOrderedDict

lazy from checks.base.git_index import Snapshot
lazy from checks.base.sides import Side
lazy from checks.base.values import Verdict
lazy from checks.plan.results import Tier

type Scope = Literal["project", "packages", "modules"]
type Fingerprint = Callable[[Context], str | None]
type PackageInputs = Callable[[Context], Mapping[str, str] | None]
type Reach = Callable[[Context], Mapping[str, FrozenList[str]] | None]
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


def program_path(command: Command) -> str:
    program, *_ = command.argv
    if PurePosixPath(program).name == program:
        return program
    return str(PurePosixPath(command.cwd, program))


@dataclass(frozen=True, slots=True)
class Sources:
    host: str
    available: Probe
    proven: Probe
    inputs: Fingerprint


@dataclass(frozen=True, slots=True)
class Rule[Judge]:
    judge: Judge
    tier: Tier = "commit"
    scope: Scope = "project"
    side: Side | None = None
    inputs: Fingerprint | None = None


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
    reached: Reach | None = None
    package_inputs: PackageInputs | None = None
