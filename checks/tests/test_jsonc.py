import pytest
from standards_runtime.collections import FrozenList, FrozenOrderedDict
from standards_testkit.helpers import decode_jsonc


def test_jsonc_preserves_comment_markers_and_commas_in_strings() -> None:
    source = r"""{
        // compiler paths
        "paths": [["a,]", "https://a/b/*x*/", "quoted\"://",], /* end */],
    }"""
    assert decode_jsonc(
        source, schema=dict[str, list[list[str]]]
    ) == FrozenOrderedDict({
        "paths": [["a,]", "https://a/b/*x*/", 'quoted"://']]
    })


@pytest.mark.parametrize(
    "source",
    FrozenList(("[,]", "[1,,]", "[1/* unfinished]", "[1/**/2]", "[false,]")),
)
def test_invalid_jsonc_or_wrong_value_type_fails(source: str) -> None:
    with pytest.raises(ValueError, match=r".+"):
        _ = decode_jsonc(source, schema=list[int])
