from dataclasses import field
from enum import StrEnum, auto
from pathlib import PurePosixPath
from typing import Final, assert_never, final
lazy from collections.abc import Callable, Hashable

from std.collections import FrozenList, FrozenOrderedSet
from std.record import record
lazy from librarian.core.edges import EdgeKind
lazy from librarian.core.keys import CheckName, Key, Part
lazy from librarian.core.settings import ConfigKey, KeyPath
lazy from librarian.core.symbols import Symbol
lazy from librarian.core.tree import File, RepoPath, Segment


@final
@record
class Nearest:
    name: Segment


@final
@record
class AtRoot:
    name: Segment


type ConfigFile = Nearest | AtRoot


@final
@record
class Body: ...


@final
@record
class ModuleBody: ...


@final
@record
class Signatures:
    kinds: FrozenOrderedSet[EdgeKind]


@final
@record
class Users: ...


@final
@record
class Config:
    file: ConfigFile
    under: KeyPath
    without: FrozenList[KeyPath]


@final
@record
class PathKeyed:
    file: ConfigFile
    under: KeyPath
    field: ConfigKey | None = None


@final
@record
class LockedImports: ...


@final
@record
class Presence: ...


@final
@record
class WholeTree: ...


class Base(StrEnum):
    PART = auto()
    ROOT = auto()


@final
@record
class Named:
    base: Base
    paths: FrozenList[PurePosixPath]


class Aspect(StrEnum):
    CONTENT = auto()
    PRESENCE = auto()


@final
@record
class Companion:
    path: RepoPath
    aspect: Aspect


type Finder = Callable[[File], FrozenList[Companion]]
type Wanted = Callable[[str], bool]


@final
@record
class Companions:
    find: Finder


type Reading = (
    Body
    | ModuleBody
    | Signatures
    | Users
    | Config
    | PathKeyed
    | LockedImports
    | Presence
    | WholeTree
    | Named
    | Companions
)


@final
@record
class LanguageFiles: ...


@final
@record
class Matching:
    wanted: Wanted


type SubjectFiles = LanguageFiles | Matching


class Grain(StrEnum):
    FILE = auto()
    SYMBOL = auto()


@final
@record
class Claims:
    grain: Grain
    readings: FrozenList[Reading]
    files: SubjectFiles = field(default_factory=LanguageFiles)


@final
@record
class TestRuns: ...


@final
@record
class Covered:
    readings: FrozenList[Reading]


@final
@record
class Corpus:
    readings: FrozenList[Reading]


type Keying = Claims | TestRuns | Covered | Corpus

CORPUS: Final = Corpus(readings=FrozenList((WholeTree(),)))


@final
@record
class WholeFile:
    file: File


@final
@record
class Held:
    file: File
    symbol: Symbol


@final
@record
class TestFile:
    file: File


@final
@record
class WholePart:
    part: Part


type Subject = WholeFile | Held | TestFile | WholePart


@final
@record
class Unit[S: Hashable]:
    check: CheckName
    subject: S


@final
@record
class Keyed[S: Hashable, K: Hashable]:
    unit: Unit[S]
    key: K


@final
@record
class Recorded: ...


@final
@record
class Unrecorded: ...


type Standing = Recorded | Unrecorded


@final
@record
class Passes:
    keyed: FrozenList[Keyed[Subject, Key]]
    recorded: FrozenOrderedSet[Key]

    def standing(self, keyed: Keyed[Subject, Key]) -> Standing:
        return Recorded() if keyed.key in self.recorded else Unrecorded()


def named(subject: Subject) -> str:
    match subject:
        case WholeFile(file=file) | TestFile(file=file):
            return str(file.path)
        case Held(symbol=symbol):
            return str(symbol.id)
        case WholePart(part=part):
            return str(part.path) or "."
        case _:
            assert_never(subject)
