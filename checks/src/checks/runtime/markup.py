from dataclasses import dataclass
from xml.etree.ElementTree import Element, ParseError, fromstring

from ordered import FrozenList, FrozenOrderedDict

from checks.base.decoding import DecodeError


@dataclass(frozen=True, slots=True)
class XmlElement:
    tag: str
    attributes: FrozenOrderedDict[str, str]
    children: FrozenList[XmlElement]


def xml_element(element: Element) -> XmlElement:
    return XmlElement(
        element.tag,
        FrozenOrderedDict(element.attrib),
        FrozenList(xml_element(child) for child in element),
    )


def decode_xml(text: str) -> XmlElement:
    try:
        root = fromstring(text)
    except ParseError as error:
        line, column = error.position
        message = f"Invalid XML at line {line}, column {column + 1}"
        raise DecodeError(message) from None
    return xml_element(root)
