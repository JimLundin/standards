import pytest
from ordered import FrozenList, FrozenOrderedDict

from checks.base.decoding import DecodeError
from checks.runtime.markup import XmlElement, decode_xml


def test_xml_decodes_into_nested_elements_with_their_attributes() -> None:
    leaf = XmlElement("b", FrozenOrderedDict({"x": "1"}), FrozenList())
    nested = XmlElement("c", FrozenOrderedDict(), FrozenList((leaf,)))
    assert decode_xml('<a><b x="1"/>text<c><b x="1"/></c></a>') == XmlElement(
        "a", FrozenOrderedDict(), FrozenList((leaf, nested))
    )


@pytest.mark.parametrize(
    ("text", "error"),
    [
        ("", "Invalid XML at line 1, column 1"),
        ("<a>", "Invalid XML at line 1, column 4"),
        ('<!DOCTYPE a [<!ENTITY x "y">]><a>&x;</a>', "document type"),
    ],
)
def test_xml_refuses_malformed_text_and_document_types(
    text: str, error: str
) -> None:
    with pytest.raises(DecodeError, match=error):
        _ = decode_xml(text)
