from itertools import dropwhile
from re import Match
from re import compile as regex
from typing import Final, assert_never, final
lazy from collections.abc import Callable, Iterator, Sequence

from standards_runtime.collections import FrozenList, FrozenOrderedDict
from standards_runtime.records import record
from standards_runtime.results import Err, Ok, Result, bound, collected, mapped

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
@record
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
@record
class Document:
    path: str
    occurrences: FrozenList[Occurrence]


@final
@record
class Field:
    number: int
    wire: int
    value: int = 0
    data: bytes = b""


@final
@record
class MalformedIndex:
    problem: str

    @property
    def message(self) -> str:
        return f"the SCIP index {self.problem}"


type Parsed[T] = Result[T, MalformedIndex]
type Reader[T] = Callable[[bytes, int], Parsed[tuple[T, int]]]

VARINT_END: Final = MalformedIndex(problem="ends inside a varint")
FIELD_END: Final = MalformedIndex(problem="ends inside a field")


def varint(data: bytes, *, start: int) -> Parsed[tuple[int, int]]:
    window = data[start : start + LONGEST_VARINT]
    ends = (
        offset + 1 for offset, byte in enumerate(window) if byte < CONTINUED
    )
    if not (end := next(ends, 0)):
        return Err(error=VARINT_END)
    payload = enumerate(window[:end])
    value = sum(
        (byte & PAYLOAD_BITS) << (7 * offset) for offset, byte in payload
    )
    return Ok(value=(value, start + end))


def sized(data: bytes, *, at: int, wire: int) -> Parsed[tuple[int, int]]:
    if wire == LENGTH:
        return varint(data, start=at)
    match WIDTHS.get(wire):
        case None:
            return Err(
                error=MalformedIndex(problem=f"has an unknown wire type {wire}")
            )
        case width:
            return Ok(value=(width, at))


def payload(
    data: bytes, *, number: int, wire: int, at: int
) -> Parsed[tuple[Field, int]]:
    if wire == VARINT:
        return mapped(
            varint(data, start=at),
            change=lambda step: valued(step, number=number, wire=wire),
        )
    return bound(
        sized(data, at=at, wire=wire),
        then=lambda step: spanned(data, number=number, wire=wire, step=step),
    )


def valued(
    step: tuple[int, int], *, number: int, wire: int
) -> tuple[Field, int]:
    value, at = step
    return Field(number=number, wire=wire, value=value), at


def spanned(
    data: bytes, *, number: int, wire: int, step: tuple[int, int]
) -> Parsed[tuple[Field, int]]:
    size, at = step
    if at + size > len(data):
        return Err(error=FIELD_END)
    found = Field(number=number, wire=wire, data=data[at : at + size])
    return Ok(value=(found, at + size))


def field_at(data: bytes, at: int) -> Parsed[tuple[Field, int]]:
    return bound(
        varint(data, start=at), then=lambda step: keyed(data, step=step)
    )


def keyed(data: bytes, *, step: tuple[int, int]) -> Parsed[tuple[Field, int]]:
    key, at = step
    return payload(data, number=key >> 3, wire=key & 7, at=at)


def varint_at(data: bytes, at: int) -> Parsed[tuple[int, int]]:
    return varint(data, start=at)


def steps[T](data: bytes, *, read: Reader[T]) -> Iterator[Parsed[T]]:
    at = 0
    for _ in data:
        if at >= len(data):
            return
        match step := read(data, at):
            case Ok(value=(found, at)):
                yield Ok(value=found)
            case Err():
                yield step
                return
            case _:
                assert_never(step)


def fields(data: bytes) -> Parsed[FrozenList[Field]]:
    return mapped(collected(steps(data, read=field_at)), change=FrozenList)


def positions(found: Field) -> Parsed[FrozenList[int]]:
    if found.wire == VARINT:
        return Ok(value=FrozenList((found.value,)))
    return mapped(
        collected(steps(found.data, read=varint_at)), change=FrozenList
    )


def occurrence_of(found: Sequence[Field]) -> Parsed[Occurrence]:
    symbol = next(
        (part.data.decode() for part in found if part.number == SYMBOL), ""
    )
    roles = next((part.value for part in found if part.number == ROLES), 0)
    return mapped(
        collected(positions(part) for part in found if part.number == RANGE),
        change=lambda spans: spanned_occurrence(
            spans, symbol=symbol, roles=roles
        ),
    )


def spanned_occurrence(
    spans: Sequence[Sequence[int]], *, symbol: str, roles: int
) -> Occurrence:
    line, column, *_ = (
        *(position for span in spans for position in span),
        0,
        0,
    )
    return Occurrence(line=line, column=column, symbol=symbol, roles=roles)


def occurrence(data: bytes) -> Parsed[Occurrence]:
    return bound(fields(data), then=occurrence_of)


def document_of(found: Sequence[Field]) -> Parsed[Document]:
    path = next(
        (part.data.decode() for part in found if part.number == RELATIVE_PATH),
        "",
    )
    return mapped(
        collected(
            occurrence(part.data)
            for part in found
            if part.number == OCCURRENCES and part.wire == LENGTH
        ),
        change=lambda occurrences: Document(
            path=path, occurrences=FrozenList(occurrences)
        ),
    )


def documents_of(found: Sequence[Field]) -> Parsed[FrozenList[Document]]:
    return mapped(
        collected(
            document(part.data)
            for part in found
            if part.number == DOCUMENTS and part.wire == LENGTH
        ),
        change=FrozenList,
    )


def document(data: bytes) -> Parsed[Document]:
    return bound(fields(data), then=document_of)


def index(data: bytes) -> Parsed[FrozenList[Document]]:
    return bound(fields(data), then=documents_of)


@final
@record
class Descriptor:
    name: str
    suffix: str


@final
@record
class Implementation:
    target: str
    trait: str


def descriptor(match: Match[str]) -> Descriptor:
    parameter = match.group("parameter")
    if parameter is not None:
        return Descriptor(name=parameter.strip("`"), suffix="[")
    name = match.group("name").strip("`")
    return Descriptor(
        name=name,
        suffix="()" if match.group("method") else match.group("suffix"),
    )


def descriptors(text: str) -> FrozenList[Descriptor]:
    return FrozenList(map(descriptor, DESCRIPTOR.finditer(text)))


@final
@record
class Symbol:
    package: str
    path: FrozenList[Descriptor]

    @property
    def last(self) -> Descriptor:
        return next(reversed(self.path), Descriptor(name="", suffix=""))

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
        return Implementation(target=target, trait=trait)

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
    return Symbol(package=package, path=descriptors(path))


def base(name: str) -> str:
    plain, *_ = name.split("<")
    *_, last = plain.split("::")
    return last.strip()
