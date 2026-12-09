from dataclasses import dataclass
from itertools import accumulate, dropwhile, repeat
from re import Match
from re import compile as regex
from typing import Final, final
lazy from collections.abc import Iterator

from checks.base.schema import InvalidInputError
from checks.base.values import required
from standards_runtime.ordered import FrozenList, FrozenOrderedDict

DOCUMENTS: Final = 2
RELATIVE_PATH: Final = 1
OCCURRENCES: Final = 2
RANGE: Final = 1
SYMBOL: Final = 2
ROLES: Final = 3
DEFINITION: Final = 1
IMPORT: Final = 2
VARINT: Final = 0
LENGTH: Final = 2
WIDTHS: Final = FrozenOrderedDict({1: 8, 5: 4})
PAYLOAD_BITS: Final = 0x7F
CONTINUED: Final = 0x80
LONGEST_VARINT: Final = 10
SYMBOL_WORDS: Final = 5
DESCRIPTOR_PATTERN: Final = (
    r"\[(?P<parameter>(?:`[^`]*`|[^\]`])*)\]"
    r"|(?P<name>`[^`]*`|[^/#.!:(\[`]*)"
    r"(?:(?P<method>\([^)]*\)\.)|(?P<suffix>[/#.!:]))"
)
DESCRIPTOR: Final = regex(DESCRIPTOR_PATTERN)


@final
@dataclass(frozen=True, slots=True)
class Occurrence:
    line: int
    column: int
    symbol: str
    roles: int

    @property
    def defines(self) -> bool:
        return bool(self.roles & DEFINITION)

    @property
    def imports(self) -> bool:
        return bool(self.roles & IMPORT)


@final
@dataclass(frozen=True, slots=True)
class Document:
    path: str
    occurrences: FrozenList[Occurrence]


@final
@dataclass(frozen=True, slots=True)
class Field:
    number: int
    wire: int
    value: int = 0
    data: bytes = b""


class MalformedIndexError(InvalidInputError):
    def __init__(self, problem: str) -> None:
        super().__init__(f"the SCIP index {problem}")


VARINT_END: Final = "ends inside a varint"
FIELD_END: Final = "ends inside a field"


def varint(data: bytes, *, start: int) -> tuple[int, int]:
    window = data[start : start + LONGEST_VARINT]
    ends = (
        offset + 1 for offset, byte in enumerate(window) if byte < CONTINUED
    )
    if not (end := next(ends, 0)):
        raise MalformedIndexError(VARINT_END)
    payload = enumerate(window[:end])
    value = sum(
        (byte & PAYLOAD_BITS) << (7 * offset) for offset, byte in payload
    )
    return value, start + end


def sized(data: bytes, *, at: int, wire: int) -> tuple[int, int]:
    if wire != LENGTH and wire not in WIDTHS:
        problem = f"has an unknown wire type {wire}"
        raise MalformedIndexError(problem)
    return (
        varint(data, start=at)
        if wire == LENGTH
        else (required(WIDTHS, key=wire), at)
    )


def field_at(data: bytes, *, start: int) -> tuple[Field, int]:
    key, at = varint(data, start=start)
    number, wire = key >> 3, key & 7
    if wire == VARINT:
        value, at = varint(data, start=at)
        return Field(number, wire, value), at
    size, at = sized(data, at=at, wire=wire)
    if at + size > len(data):
        raise MalformedIndexError(FIELD_END)
    return Field(number, wire, data=data[at : at + size]), at + size


def field_after(
    step: tuple[Field, int] | None, data: bytes
) -> tuple[Field, int] | None:
    match step:
        case (_, at) if at < len(data):
            return field_at(data, start=at)
        case _:
            return None


def varint_after(
    step: tuple[int, int] | None, data: bytes
) -> tuple[int, int] | None:
    match step:
        case (_, at) if at < len(data):
            return varint(data, start=at)
        case _:
            return None


def fields(data: bytes) -> Iterator[Field]:
    first = field_at(data, start=0) if data else None
    for step in accumulate(repeat(data), field_after, initial=first):
        match step:
            case (value, _):
                yield value
            case None:
                return


def packed(data: bytes) -> Iterator[int]:
    first = varint(data, start=0) if data else None
    for step in accumulate(repeat(data), varint_after, initial=first):
        match step:
            case (value, _):
                yield value
            case None:
                return


def positions(found: Field) -> Iterator[int]:
    if found.wire == VARINT:
        yield found.value
    else:
        yield from packed(found.data)


def occurrence(data: bytes) -> Occurrence:
    found = FrozenList(fields(data))
    span = FrozenList(
        position
        for part in found
        if part.number == RANGE
        for position in positions(part)
    )
    symbol = next(
        (part.data.decode() for part in found if part.number == SYMBOL), ""
    )
    roles = next((part.value for part in found if part.number == ROLES), 0)
    line, column, *_ = (*span, 0, 0)
    return Occurrence(line, column, symbol, roles)


def document(data: bytes) -> Document:
    found = FrozenList(fields(data))
    path = next(
        (part.data.decode() for part in found if part.number == RELATIVE_PATH),
        "",
    )
    return Document(
        path,
        FrozenList(
            occurrence(part.data)
            for part in found
            if part.number == OCCURRENCES and part.wire == LENGTH
        ),
    )


def index(data: bytes) -> FrozenList[Document]:
    return FrozenList(
        document(found.data)
        for found in fields(data)
        if found.number == DOCUMENTS and found.wire == LENGTH
    )


@final
@dataclass(frozen=True, slots=True)
class Descriptor:
    name: str
    suffix: str


@final
@dataclass(frozen=True, slots=True)
class Implementation:
    target: str
    trait: str


def descriptor(match: Match[str]) -> Descriptor:
    parameter = match.group("parameter")
    if parameter is not None:
        return Descriptor(parameter.strip("`"), "[")
    name = match.group("name").strip("`")
    return Descriptor(
        name, "()" if match.group("method") else match.group("suffix")
    )


def descriptors(text: str) -> FrozenList[Descriptor]:
    return FrozenList(map(descriptor, DESCRIPTOR.finditer(text)))


@final
@dataclass(frozen=True, slots=True)
class Symbol:
    package: str
    path: FrozenList[Descriptor]

    @property
    def last(self) -> Descriptor:
        return next(reversed(self.path), Descriptor("", ""))

    @property
    def name(self) -> str:
        return self.last.name

    @property
    def implementation(self) -> Implementation | None:
        after = FrozenList(
            dropwhile(lambda part: part.name != "impl", self.path)
        )
        if not after:
            return None
        target, trait, *_ = (
            *(part.name for part in after if part.suffix == "["),
            "",
            "",
        )
        return Implementation(target, trait)

    @property
    def owner(self) -> str:
        match self.path:
            case [*_, owner, _]:
                return owner.name
            case _:
                return ""


def symbol(text: str) -> Symbol | None:
    words = text.split(maxsplit=SYMBOL_WORDS - 1)
    if len(words) < SYMBOL_WORDS:
        return None
    *_, package, _, path = words
    return Symbol(package, descriptors(path))


def base(name: str) -> str:
    plain, *_ = name.split("<")
    *_, last = plain.split("::")
    return last.strip()
