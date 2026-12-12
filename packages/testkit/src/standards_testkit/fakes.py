from typing import Final, NamedTuple, final
lazy from collections.abc import Mapping, Sequence
lazy from pathlib import PurePath

from checks.base.git_index import project_entries
from checks.plan.declaration import Check, Command
from checks.plan.digests import digest
from checks.plan.selection import Selection
from librarian.core.holds import Aspect, Read
from librarian.core.keys import Key
from librarian.core.selection import Exactly, all_symbols
from librarian.core.symbols import extract, owner_of
from librarian.core.tree import RepoPath, Untracked, file_tree, parse_path
from std.collections import FrozenList, FrozenOrderedDict
from std.record import record
lazy from checks.base.git_index import Taken
lazy from checks.plan.declaration import ProgramLookup
lazy from checks.runtime.stream import CheckLine, RunResult
lazy from librarian.core.holds import CheckRun
lazy from librarian.core.selection import Defines
lazy from librarian.core.symbols import Symbol
lazy from librarian.core.tree import File, FileTree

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
    scope: str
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
            Status(told.check, told.scope, told.status) for told in self.checks
        )

    def missing(self) -> FrozenList[str]:
        return FrozenList(
            where
            for line in self.stderr.splitlines()
            for where, _, _ in (
                line.removeprefix("no pass for ").partition(" at key "),
            )
        )


def installed(lookup: ProgramLookup) -> str | None:
    return None if lookup.program == ABSENT else lookup.program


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


@final
@record
class FakeKeys:
    tree: FileTree
    sources: FrozenOrderedDict[RepoPath, bytes]

    @classmethod
    def of(cls, sources: Mapping[str, str]) -> FakeKeys:
        parsed = FrozenOrderedDict(
            (path, text.encode())
            for name, text in sources.items()
            if isinstance(path := parse_path(name), RepoPath)
        )
        return cls(tree=file_tree(FrozenList(parsed)), sources=parsed)

    @property
    def all_symbols(self) -> Defines:
        return all_symbols(self.tree)

    def symbols_in(self, file: File) -> FrozenList[Symbol] | Untracked:
        match self.sources.get(file.path):
            case bytes() as source:
                return FrozenList(extract(file.path, source=source).values())
            case _:
                return Untracked(path=file.path)

    def owner(self, file: File, *, line: int) -> Symbol | Untracked:
        match self.symbols_in(file):
            case FrozenList() as found if (
                held := owner_of(found, line=line)
            ) is not None:
                return held
            case _:
                return Untracked(path=file.path)

    @staticmethod
    def key(run: CheckRun, *, reads: Sequence[Read]) -> Key:
        return Key(repr((run, FrozenList(reads))))

    def test_key(self, run: CheckRun, *, test: File) -> Key:
        return self.key(
            run, reads=(Read(selection=Exactly(file=test), aspect=Aspect.BODY),)
        )
