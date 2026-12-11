from std.collections import FrozenOrderedDict
from std.result import Err, Ok
from std.schema import Malformed

from checks.base.package_json import PackageManifest, load_package_json


def test_a_missing_manifest_is_empty_and_a_valid_one_is_kept() -> None:
    assert load_package_json(None) == Ok(value=PackageManifest())
    assert load_package_json(Ok(value=PackageManifest(name="a"))) == Ok(
        value=FrozenOrderedDict({"name": "a"})
    )


def test_a_malformed_manifest_is_refused_at_its_path() -> None:
    assert load_package_json(Err(error=Malformed(message="bad"))) == Err(
        error=Malformed(message="package.json: bad")
    )
    assert load_package_json(
        Err(error=Malformed(message="bad")), path="a/package.json"
    ) == Err(error=Malformed(message="a/package.json: bad"))
