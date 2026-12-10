from itertools import dropwhile
from re import Match
from re import compile as regex
from typing import Final, assert_never, final
lazy from collections.abc import Callable, Iterator

from standards_runtime.collections import FrozenList, FrozenOrderedDict
from standards_runtime.records import record
from standards_runtime.results import Err, Ok, Result, collected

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
        step = varint(data, start=at)
        if isinstance(step, Err):
            return step
        value, end = step.value
        return Ok(value=(Field(number=number, wire=wire, value=value), end))
    step = sized(data, at=at, wire=wire)
    if isinstance(step, Err):
        return step
    return spanned(data, number=number, wire=wire, step=step.value)


def spanned(
    data: bytes, *, number: int, wire: int, step: tuple[int, int]
) -> Parsed[tuple[Field, int]]:
    size, at = step
    if at + size > len(data):
        return Err(error=FIELD_END)
    found = Field(number=number, wire=wire, data=data[at : at + size])
    return Ok(value=(found, at + size))


def field_at(data: bytes, at: int) -> Parsed[tuple[Field, int]]:
    step = varint(data, start=at)
    if isinstance(step, Err):
        return step
    key, start = step.value
    return payload(data, number=key >> 3, wire=key & 7, at=start)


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
    return collected(steps(data, read=field_at))


def positions(found: Field) -> Parsed[FrozenList[int]]:
    if found.wire == VARINT:
        return Ok(value=FrozenList((found.value,)))
    return collected(steps(found.data, read=varint_at))


def occurrence(data: bytes) -> Parsed[Occurrence]:
    found = fields(data)
    if isinstance(found, Err):
        return found
    parts = found.value
    spans = collected(positions(part) for part in parts if part.number == RANGE)
    if isinstance(spans, Err):
        return spans
    line, column, *_ = (
        *(position for span in spans.value for position in span),
        0,
        0,
    )
    return Ok(
        value=Occurrence(
            line=line,
            column=column,
            symbol=next(
                (part.data.decode() for part in parts if part.number == SYMBOL),
                "",
            ),
            roles=next(
                (part.value for part in parts if part.number == ROLES), 0
            ),
        )
    )


def document(data: bytes) -> Parsed[Document]:
    found = fields(data)
    if isinstance(found, Err):
        return found
    occurrences = collected(
        occurrence(part.data)
        for part in found.value
        if part.number == OCCURRENCES and part.wire == LENGTH
    )
    if isinstance(occurrences, Err):
        return occurrences
    path = next(
        (
            part.data.decode()
            for part in found.value
            if part.number == RELATIVE_PATH
        ),
        "",
    )
    return Ok(value=Document(path=path, occurrences=occurrences.value))


def index(data: bytes) -> Parsed[FrozenList[Document]]:
    found = fields(data)
    if isinstance(found, Err):
        return found
    return collected(
        document(part.data)
        for part in found.value
        if part.number == DOCUMENTS and part.wire == LENGTH
    )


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
