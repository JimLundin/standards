import pytest

from checks.base.package_json import load_package_json
from checks.base.schema import InvalidInputError, Malformed


def test_a_missing_manifest_is_empty_and_a_valid_one_is_kept() -> None:
    assert load_package_json(None) == {}
    assert load_package_json({"name": "a"}) == {"name": "a"}


def test_a_malformed_manifest_is_refused_at_its_path() -> None:
    with pytest.raises(InvalidInputError) as default:
        _ = load_package_json(Malformed(message="bad"))
    assert str(default.value) == "package.json: bad"
    with pytest.raises(InvalidInputError) as named:
        _ = load_package_json(Malformed(message="bad"), path="a/package.json")
    assert str(named.value) == "a/package.json: bad"
