from dataclasses import dataclass
from typing import Final, Literal, final
lazy from collections.abc import Sequence

from checks.base.schema import Records, Schema, Wanted, accepted, closed_record
from ordered.types import FrozenList
from pydantic import RootModel

lazy from standards_typescript.rules.typescript_layers import Layer


@final
@closed_record
@dataclass(frozen=True, slots=True)
class Function:
    layer: Layer
    root: str
    path: str
    line: int
    function: str
    decisions: int


@final
@closed_record
@dataclass(frozen=True, slots=True)
class Entry:
    layer: Layer
    root: str
    path: str
    line: int
    entry: str
    provider: bool = False
    start: int = 0


@final
@closed_record
@dataclass(frozen=True, slots=True)
class Reached:
    layer: Layer
    root: str
    path: str
    line: int
    export: str
    api: str


@final
@closed_record
@dataclass(frozen=True, slots=True)
class Failure:
    layer: Layer
    root: str
    path: str
    error: str


@final
@closed_record
@dataclass(frozen=True, slots=True)
class Member:
    layer: Layer
    root: str
    path: str
    line: int
    character: int
    member: str
    kind: Literal["class", "interface", "object"]


@final
@closed_record
@dataclass(frozen=True, slots=True)
class Reference:
    path: str
    member: str
    reference: str


type Record = Entry | Reached | Failure | Function | Member | Reference


class Measurement(RootModel[Record]):
    pass


MEASUREMENT: Final[Schema[Measurement]] = Schema("Measurement")


def numbered(text: str) -> FrozenList[tuple[int, str]]:
    return FrozenList(
        (number, line)
        for number, line in enumerate(text.splitlines(), 1)
        if line.strip() and not line.startswith("warning: ")
    )


def wanted(text: str) -> FrozenList[Wanted]:
    return FrozenList(Wanted(MEASUREMENT, line) for _, line in numbered(text))


def records(text: str, known: Records) -> FrozenList[Record]:
    return FrozenList(
        dict.fromkeys(
            accepted(
                known, MEASUREMENT, line, f"typescript-measure line {number}"
            ).root
            for number, line in numbered(text)
        )
    )


def entries(items: Sequence[Record]) -> FrozenList[Entry]:
    return FrozenList(item for item in items if isinstance(item, Entry))


def members(items: Sequence[Record]) -> FrozenList[Member]:
    return FrozenList(item for item in items if isinstance(item, Member))


def references(items: Sequence[Record]) -> FrozenList[Reference]:
    return FrozenList(item for item in items if isinstance(item, Reference))
