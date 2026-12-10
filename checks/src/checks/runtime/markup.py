from typing import Protocol
lazy from collections.abc import Iterator, Mapping

from defusedxml import DefusedXmlException
from defusedxml.ElementTree import ParseError, fromstring
from standards_runtime.collections import FrozenList, FrozenOrderedDict
from standards_runtime.results import Err, Ok, Result

from checks.base.markup import XmlElement
from checks.base.schema import Malformed


class Element(Protocol):
    @property
    def tag(self) -> str: ...

    @property
    def attrib(self) -> Mapping[str, str]: ...

    def __iter__(self) -> Iterator[Element]: ...


def xml_element(element: Element) -> XmlElement:
    return XmlElement(
        tag=element.tag,
        attributes=FrozenOrderedDict(element.attrib),
        children=FrozenList(xml_element(child) for child in element),
    )


def decode_xml(text: str) -> Result[XmlElement, Malformed]:
    try:
        root = fromstring(text)
    except ParseError as error:
        line, column = error.position
        message = f"Invalid XML at line {line}, column {column + 1}"
        return Err(error=Malformed(message=message))
    except DefusedXmlException as error:
        message = f"Refused XML: {error}"
        return Err(error=Malformed(message=message))
    return Ok(value=xml_element(root))
