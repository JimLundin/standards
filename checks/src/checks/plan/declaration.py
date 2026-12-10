from dataclasses import field
from pathlib import PurePosixPath
from typing import Final, Literal, Protocol, TypedDict, Unpack, final, override
lazy from collections.abc import Callable, Mapping, Sequence

from standards_runtime.collections import FrozenList, FrozenOrderedDict
from standards_runtime.records import error, record

from checks.plan.verdicts import NOT_STARTED
lazy from checks.base.git_index import Taken
lazy from checks.base.pins import PinName, Pins
lazy from checks.base.sides import Files, Language, Side
lazy from checks.base.values import Verdict

type Scope = Literal["project", "packages", "modules", "files"]
type Fingerprint = Callable[[Context], str | None]
type Reach = Callable[[Context], Mapping[str, FrozenList[str]] | None]
type Probe = Callable[[Context], bool]
type Launch = Callable[[Invocation], Finished]


@final
@error
class UnreadableError(Exception):
    path: str
    cause: UnicodeDecodeError

    @override
    def __str__(self) -> str:
        return (
            f"{self.path} is not UTF-8: {self.cause.reason}"
            f" at byte {self.cause.start}"
        )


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
@record
class Invocation:
    argv: FrozenList[str]
    cwd: str
    env: FrozenOrderedDict[str, str]
    stdin: bytes | None = None
    merged: bool = False
    output: str | None = None


@final
@record
class Finished:
    status: int
    stdout: bytes = b""
    stderr: bytes = b""


@final
@record
class Tools:
    run: Launch
    locate: Locate


def unlocated(_program: str, **_: Unpack[Environment]) -> None:
    return None


NO_TOOLS: Final = Tools(
    run=lambda _: Finished(status=NOT_STARTED), locate=unlocated
)


@final
@record
class Context:
    project: str
    standards: str
    pins: Pins
    snapshot: Taken
    logs: str
    jobs: int = 1
    tools: Tools = NO_TOOLS
    environment: FrozenOrderedDict[str, str] = field(
        default_factory=FrozenOrderedDict
    )
    languages: FrozenOrderedDict[Language, Files] = field(
        default_factory=FrozenOrderedDict
    )


@final
@record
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
@record
class Sources:
    host: str
    available: Probe
    proven: Probe
    inputs: Fingerprint


@final
@record
class Rule[Judge]:
    judge: Judge
    scope: Scope = "project"
    side: Side | None = None
    inputs: Fingerprint | None = None
    tools: FrozenList[PinName] = field(default_factory=FrozenList)


@final
@record
class Check:
    name: str
    scope: Scope
    run: Command | Step | Verdict
    tools: FrozenList[PinName] = field(default_factory=FrozenList)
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
