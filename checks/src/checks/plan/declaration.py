from dataclasses import dataclass, field
from pathlib import PurePosixPath
from typing import Final, Literal, Protocol, TypedDict, Unpack, final
lazy from collections.abc import Callable, Mapping, Sequence

from standards_runtime.ordered import FrozenList, FrozenOrderedDict

from checks.plan.verdicts import NOT_STARTED
lazy from checks.base.git_index import Snapshot
lazy from checks.base.sides import Side
lazy from checks.base.values import Verdict

type Scope = Literal["project", "packages", "modules", "files"]
type Fingerprint = Callable[[Context], str | None]
type Reach = Callable[[Context], Mapping[str, FrozenList[str]] | None]
type Probe = Callable[[Context], bool]
type Launch = Callable[[Invocation], Finished]


class Selected(TypedDict, closed=True):
    selected: Sequence[str]


class Step(Protocol):
    @staticmethod
    def __call__(
        context: Context, /, **selected: Unpack[Selected]
    ) -> Verdict: ...


class Environment(TypedDict, closed=True):
    environment: Mapping[str, str]


class Locate(Protocol):
    @staticmethod
    def __call__(
        program: str, /, **environment: Unpack[Environment]
    ) -> str | None: ...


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


def unlocated(_program: str, **_: Unpack[Environment]) -> None:
    return None


NO_TOOLS: Final = Tools(lambda _: Finished(NOT_STARTED), unlocated)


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
