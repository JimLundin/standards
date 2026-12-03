from xml.etree.ElementTree import Element, ParseError, fromstring

from ordered.types import FrozenList, FrozenOrderedDict

from checks.base.markup import XmlElement
from checks.base.schema import InvalidInputError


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
        raise InvalidInputError(message) from None
    return xml_element(root)
