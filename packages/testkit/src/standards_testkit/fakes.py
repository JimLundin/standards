from typing import Final, NamedTuple, Unpack, final
lazy from collections.abc import Sequence
lazy from pathlib import PurePath

from checks.base.git_index import project
from checks.plan.declaration import Command, Unit
from checks.plan.selection import Selection
from checks.plan.units import digest
from standards_runtime.collections import FrozenList, FrozenOrderedDict
from standards_runtime.records import record
lazy from checks.base.git_index import Snapshot
lazy from checks.plan.declaration import Environment
lazy from checks.plan.results import RunResult, UnitResult

PINS: Final = FrozenOrderedDict({"PYTHON": "3.15.2", "NODE": "26.13.1"})

ABSENT: Final = "no-such-program-of-checks"


PASS: Final = Command(argv=FrozenList(("pass",)))


@final
class Spy[T]:
    __slots__: Sequence[str] = ("recorded",)

    def __init__(self) -> None:
        self.recorded = FrozenList[T]()

    def record(self, item: T) -> None:
        self.recorded += (item,)

    def seen(self) -> FrozenList[T]:
        return self.recorded


class Status(NamedTuple):
    unit: str
    scope: str
    status: str


@final
@record
class Told:
    units: FrozenList[UnitResult]
    run: RunResult
    status: int
    stderr: str

    def of(self, name: str) -> FrozenList[UnitResult]:
        return FrozenList(told for told in self.units if told.unit == name)

    def statuses(self) -> FrozenList[Status]:
        return FrozenList(
            Status(told.unit, told.scope, told.status) for told in self.units
        )

    def missing(self) -> FrozenList[str]:
        return FrozenList(
            where
            for line in self.stderr.splitlines()
            for where, _, _ in (
                line.removeprefix("no pass for ").partition(" at key "),
            )
        )


def installed(program: str, **_: Unpack[Environment]) -> str | None:
    return None if program == ABSENT else program


def unit(check: str, *, command: Command = PASS) -> Unit:
    return Unit(check=check, scope="project", run=command)


def digests(
    snapshot: Snapshot | None, *, folders: Sequence[str]
) -> FrozenOrderedDict[str, str]:
    files = project(snapshot) if snapshot else ()
    return FrozenOrderedDict(
        (
            name,
            digest(
                FrozenList(
                    f"{entry.blob} {entry.path}"
                    for entry in files
                    if entry.path.startswith(f"{name}/")
                )
            ),
        )
        for name in folders
    )


def edited(argv: Sequence[str]) -> FrozenList[str]:
    program, *arguments = argv
    return FrozenList(arguments if program == "edit" else ())


def chosen(selection: Selection | None) -> Selection:
    return selection or Selection()


def path_of(path: PurePath | str | None) -> str:
    return str(path or "")


def keys_of(found: Sequence[str] | None) -> FrozenList[str]:
    return FrozenList(found or ())
