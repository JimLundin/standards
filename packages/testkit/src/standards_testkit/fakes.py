from pathlib import PurePath, PurePosixPath
from typing import Final, NamedTuple, Unpack, final
lazy from collections.abc import Sequence

from checks.base.git_index import project_entries
from checks.plan.declaration import Check, Command
from checks.plan.digests import digest
from checks.plan.selection import Selection
from std.collections import FrozenList, FrozenOrderedDict
from std.record import record
lazy from checks.base.git_index import Taken
lazy from checks.plan.declaration import Environment
lazy from checks.runtime.stream import CheckLine, RunResult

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
    check: str
    scope: PurePosixPath
    status: str


@final
@record
class Told:
    checks: FrozenList[CheckLine]
    run: RunResult
    status: int
    stderr: str

    def of(self, name: str) -> FrozenList[CheckLine]:
        return FrozenList(told for told in self.checks if told.check == name)

    def statuses(self) -> FrozenList[Status]:
        return FrozenList(
            Status(told.check, PurePosixPath(told.scope), told.status)
            for told in self.checks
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


def check(name: str, *, command: Command = PASS) -> Check:
    return Check(name=name, scope="project", run=command)


def digests(
    snapshot: Taken, *, folders: Sequence[str]
) -> FrozenOrderedDict[str, str]:
    files = project_entries(snapshot)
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
