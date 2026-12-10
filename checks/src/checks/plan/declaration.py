from dataclasses import dataclass, field
from pathlib import PurePosixPath
from typing import Final, Literal, final
lazy from collections.abc import Callable, Mapping

from ordered.types import FrozenList, FrozenOrderedDict

from checks.plan.verdicts import NOT_STARTED
lazy from checks.base.git_index import Snapshot
lazy from checks.base.sides import Side
lazy from checks.base.values import Verdict

type Scope = Literal["project", "packages", "modules", "files"]
type Fingerprint = Callable[[Context], str | None]
type Reach = Callable[[Context], Mapping[str, FrozenList[str]] | None]
type Probe = Callable[[Context], bool]
type Step = Callable[[Context, FrozenList[str]], Verdict]
type Launch = Callable[[Invocation], Finished]
type Locate = Callable[[str, Mapping[str, str]], str | None]


@final
@dataclass(frozen=True, slots=True)
class Invocation:
    argv: FrozenList[str]
    cwd: str
    env: FrozenOrderedDict[str, str]
    stdin: bytes | None = None
    merged: bool = False


@final
@dataclass(frozen=True, slots=True)
class Finished:
    status: int
    stdout: bytes = b""
    stderr: bytes = b""


@final
@dataclass(frozen=True, slots=True)
class Tools:
    run: Launch
    locate: Locate


NO_TOOLS: Final = Tools(
    lambda _: Finished(NOT_STARTED), lambda _program, _env: None
)


@final
@dataclass(frozen=True, slots=True)
class Context:
    project: str
    standards: str
    pins: FrozenOrderedDict[str, str]
    snapshot: Snapshot | None
    logs: str
    jobs: int = 1
    tools: Tools = NO_TOOLS
    environment: FrozenOrderedDict[str, str] = field(
        default_factory=FrozenOrderedDict
    )


@final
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


@final
@dataclass(frozen=True, slots=True)
class Sources:
    host: str
    available: Probe
    proven: Probe
    inputs: Fingerprint


@final
@dataclass(frozen=True, slots=True)
class Rule[Judge]:
    judge: Judge
    scope: Scope = "project"
    side: Side | None = None
    inputs: Fingerprint | None = None


@final
@dataclass(frozen=True, slots=True)
class Unit:
    check: str
    scope: Scope
    run: Command | Step | Verdict
    tools: FrozenList[str] = field(default_factory=FrozenList)
    version: Fingerprint | None = None
    side: Side | None = None
    paths: FrozenList[str] = field(default_factory=FrozenList)
    inputs: Fingerprint | None = None
    packages: FrozenList[str] = field(default_factory=FrozenList)
    sources: Sources | None = None
    reached: Reach | None = None
    parallel: bool = False
    config: FrozenList[str] = field(default_factory=FrozenList)
    fix: Command | Step | None = None
