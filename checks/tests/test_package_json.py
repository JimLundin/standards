from std.collections import FrozenOrderedDict
from std.result import Err, Ok
from std.schema import Malformed

from checks.base.package_json import PackageManifest, load_package_json


def test_a_missing_manifest_is_empty_and_a_valid_one_is_kept() -> None:
    assert load_package_json(None) == Ok(PackageManifest())
    assert load_package_json(Ok(PackageManifest(name="a"))) == Ok(
        FrozenOrderedDict({"name": "a"})
    )


def test_a_malformed_manifest_is_refused_at_its_path() -> None:
    assert load_package_json(Err(Malformed(message="bad"))) == Err(
        Malformed(message="package.json: bad")
    )
    assert load_package_json(
        Err(Malformed(message="bad")), path="a/package.json"
    ) == Err(Malformed(message="a/package.json: bad"))
