import pytest
from standards_testkit.helpers import decode_jsonc

from checks.base.schema import Malformed
from checks.runtime import decoder


def test_jsonc_preserves_comment_markers_and_commas_in_strings() -> None:
    source = r"""{
        // compiler paths
        "paths": [["a,]", "https://a/b/*x*/", "quoted\"://",], /* end */],
    }"""
    assert decode_jsonc(source, schema=dict[str, list[list[str]]]) == {
        "paths": [["a,]", "https://a/b/*x*/", 'quoted"://']]
    }


@pytest.mark.parametrize(
    "source", ["[,]", "[1,,]", "[1/* unfinished]", "[1/**/2]", "[false,]"]
)
def test_invalid_jsonc_or_wrong_value_type_fails(source: str) -> None:
    found = decoder.decode_jsonc(source, schema=list[int])
    assert isinstance(found, Malformed)
    assert found.message
