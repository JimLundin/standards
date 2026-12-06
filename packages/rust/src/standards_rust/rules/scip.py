import re
from dataclasses import dataclass
from itertools import dropwhile
lazy from collections.abc import Iterator

from checks.base.schema import InvalidInputError
from checks.base.values import required
from ordered.types import FrozenList, FrozenOrderedDict

DOCUMENTS = 2
RELATIVE_PATH = 1
OCCURRENCES = 2
RANGE = 1
SYMBOL = 2
ROLES = 3
DEFINITION = 1
IMPORT = 2
VARINT = 0
LENGTH = 2
WIDTHS = FrozenOrderedDict({1: 8, 5: 4})
PAYLOAD_BITS = 0x7F
CONTINUED = 0x80
LONGEST_VARINT = 10
SYMBOL_WORDS = 5
DESCRIPTOR_PATTERN = (
    r"\[(?P<parameter>(?:`[^`]*`|[^\]`])*)\]"
    r"|(?P<name>`[^`]*`|[^/#.!:(\[`]*)"
    r"(?:(?P<method>\([^)]*\)\.)|(?P<suffix>[/#.!:]))"
)
DESCRIPTOR = re.compile(DESCRIPTOR_PATTERN)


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


@dataclass(frozen=True, slots=True)
class Document:
    path: str
    occurrences: FrozenList[Occurrence]


@dataclass(frozen=True, slots=True)
class Field:
    number: int
    wire: int
    value: int
    data: bytes


class MalformedIndexError(InvalidInputError):
    def __init__(self, problem: str) -> None:
        super().__init__(f"the SCIP index {problem}")


VARINT_END = "ends inside a varint"
FIELD_END = "ends inside a field"


def varint(data: bytes, start: int) -> tuple[int, int]:
    value = 0
    for offset, byte in enumerate(data[start : start + LONGEST_VARINT]):
        value |= (byte & PAYLOAD_BITS) << (7 * offset)
        if byte < CONTINUED:
            return value, start + offset + 1
    raise MalformedIndexError(VARINT_END)


def sized(data: bytes, at: int, wire: int) -> tuple[int, int]:
    if wire != LENGTH and wire not in WIDTHS:
        problem = f"has an unknown wire type {wire}"
        raise MalformedIndexError(problem)
    return varint(data, at) if wire == LENGTH else (required(WIDTHS, wire), at)


def field_at(data: bytes, start: int) -> tuple[Field, int]:
    key, at = varint(data, start)
    number, wire = key >> 3, key & 7
    if wire == VARINT:
        value, at = varint(data, at)
        return Field(number, wire, value, b""), at
    size, at = sized(data, at, wire)
    if at + size > len(data):
        raise MalformedIndexError(FIELD_END)
    return Field(number, wire, 0, data[at : at + size]), at + size


def fields(data: bytes) -> Iterator[Field]:
    at = 0
    while at < len(data):
        found, at = field_at(data, at)
        yield found


def packed(data: bytes) -> Iterator[int]:
    at = 0
    while at < len(data):
        value, at = varint(data, at)
        yield value


def positions(found: Field) -> Iterator[int]:
    if found.wire == LENGTH:
        yield from packed(found.data)
    else:
        yield found.value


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


@dataclass(frozen=True, slots=True)
class Descriptor:
    name: str
    suffix: str


@dataclass(frozen=True, slots=True)
class Implementation:
    target: str
    trait: str


def descriptor(match: re.Match[str]) -> Descriptor:
    parameter = match.group("parameter")
    if parameter is not None:
        return Descriptor(parameter.strip("`"), "[")
    name = (match.group("name") or "").strip("`")
    return Descriptor(
        name, "()" if match.group("method") else match.group("suffix")
    )


def descriptors(text: str) -> FrozenList[Descriptor]:
    return FrozenList(map(descriptor, DESCRIPTOR.finditer(text)))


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
    words = text.split(" ", SYMBOL_WORDS - 1)
    match words:
        case ["local", *_]:
            return None
        case [_, _, package, _, path]:
            return Symbol(package, descriptors(path))
        case _:
            return None


def base(name: str) -> str:
    plain, *_ = name.split("<", 1)
    *_, last = plain.rsplit("::", 1)
    return last.strip()
