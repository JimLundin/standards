from dataclasses import dataclass
lazy from collections.abc import Sequence

from ordered.types import FrozenList

from checks.base.decoding import (
    DecodeError,
    JsonRoot,
    closed_record,
    decode_json,
)
lazy from checks.rules.typescript.typescript_layers import Layer


@closed_record
@dataclass(frozen=True, slots=True)
class Function:
    layer: Layer
    root: str
    path: str
    line: int
    function: str
    decisions: int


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


@closed_record
@dataclass(frozen=True, slots=True)
class Reached:
    layer: Layer
    root: str
    path: str
    line: int
    export: str
    api: str


@closed_record
@dataclass(frozen=True, slots=True)
class Failure:
    layer: Layer
    root: str
    path: str
    error: str


type Record = Entry | Reached | Failure | Function


class Measurement(JsonRoot[Record]):
    pass


def decoded(line: str, number: int) -> Record:
    try:
        return decode_json(line, Measurement).root
    except DecodeError as error:
        message = f"typescript-measure line {number}: {error}"
        raise DecodeError(message) from None


def records(text: str) -> FrozenList[Record]:
    return FrozenList(
        dict.fromkeys(
            decoded(line, number)
            for number, line in enumerate(text.splitlines(), 1)
            if line.strip() and not line.startswith("warning: ")
        )
    )


def entries(items: Sequence[Record]) -> FrozenList[Entry]:
    return FrozenList(item for item in items if isinstance(item, Entry))
