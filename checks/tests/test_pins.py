from typing import TypedDict

from standards_testkit.helpers import STANDARDS, decode_json, decode_toml

from checks.base.package_json import PackageManifest
from checks.base.schema import JsonValue, TomlValue
from checks.base.values import required
from checks.plan.units import pins_of


class PackageVersion(TypedDict, extra_items=JsonValue):
    version: str


class ManifestVersion(TypedDict, extra_items=TomlValue):
    package: PackageVersion


def test_rust_decisions_is_pinned_at_the_version_of_rust_measure() -> None:
    pins = pins_of((STANDARDS / "tools.env").read_text(encoding="utf-8"))
    manifest = decode_toml(
        (STANDARDS / "packages/rust/measure/Cargo.toml").read_text(
            encoding="utf-8"
        ),
        ManifestVersion,
    )
    package = manifest.get("package")
    assert required(pins, "RUST_DECISIONS") == package.get("version")


def test_ts_measure_is_pinned_at_the_version_of_typescript_measure() -> None:
    pins = pins_of((STANDARDS / "tools.env").read_text(encoding="utf-8"))
    manifest = decode_json(
        (
            STANDARDS / "packages/typescript/config/measure/package.json"
        ).read_text(encoding="utf-8"),
        PackageManifest,
    )
    assert required(pins, "TS_MEASURE") == manifest.get("version")


def test_pins_are_the_name_and_version_lines() -> None:
    text = "# NODE=1\nNODE=26.13.1\nlower=1\nUV=0.13.8\n"
    assert dict(pins_of(text)) == {"NODE": "26.13.1", "UV": "0.13.8"}
