from dataclasses import dataclass
from functools import partial
from io import BytesIO
from xml.parsers import expat
lazy from collections.abc import Callable, Iterator, Mapping

from ordered import FrozenList, FrozenOrderedDict

from checks.base.decoding import DecodeError

type XmlStart = tuple[str, FrozenOrderedDict[str, str]]


@dataclass(frozen=True, slots=True)
class XmlElement:
    tag: str
    attributes: FrozenOrderedDict[str, str]
    children: FrozenList[XmlElement]


def xml_element(
    start: XmlStart, events: Iterator[XmlStart | None]
) -> XmlElement:
    tag, attributes = start
    children = FrozenList(
        xml_element(event, events)
        for event in iter(partial(next, events, None), None)
    )
    return XmlElement(tag, attributes, children)


def refuse_doctype(name: str, *_: object) -> None:
    message = f"Refused XML with a document type ({name})"
    raise DecodeError(message)


def decode_xml(text: str) -> XmlElement:
    events: list[XmlStart | None] = []
    parser = expat.ParserCreate()

    def started(tag: str, attributes: Mapping[str, str]) -> None:
        events.append((tag, FrozenOrderedDict(attributes)))

    def ended(_: str) -> None:
        events.append(None)

    handlers = FrozenOrderedDict[str, Callable[..., None]]({
        "StartDoctypeDeclHandler": refuse_doctype,
        "StartElementHandler": started,
        "EndElementHandler": ended,
    })
    for name, handler in handlers.items():
        setattr(parser, name, handler)
    try:
        _ = parser.ParseFile(BytesIO(text.encode()))
    except expat.ExpatError as error:
        message = (
            f"Invalid XML at line {error.lineno}, column {error.offset + 1}"
        )
        raise DecodeError(message) from None
    stream = iter(events)
    root = next(stream, None)
    if root is None:
        message = "Invalid XML without an element"
        raise DecodeError(message)
    return xml_element(root, stream)
