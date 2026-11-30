from importlib.metadata import version
from typing import TypedDict

from checks.core.decoding import decode_toml
from checks.core.package_json import load_package_json
from checks.core.units import pins_of
from checks.core.values import required
from tests.helpers import STANDARDS


class PackageVersion(TypedDict):
    version: str


class ManifestVersion(TypedDict):
    package: PackageVersion


def test_rust_decisions_is_pinned_at_the_version_of_rust_measure() -> None:
    pins = pins_of((STANDARDS / "tools.env").read_text(encoding="utf-8"))
    manifest = decode_toml(
        (STANDARDS / "rust/measure/Cargo.toml").read_text(encoding="utf-8"),
        ManifestVersion,
    )
    package = manifest.get("package")
    assert required(pins, "RUST_DECISIONS") == package.get("version")


def test_ts_measure_is_pinned_at_the_version_of_typescript_measure() -> None:
    pins = pins_of((STANDARDS / "tools.env").read_text(encoding="utf-8"))
    manifest = load_package_json(
        (STANDARDS / "typescript/measure/package.json").read_text(
            encoding="utf-8"
        )
    )
    assert required(pins, "TS_MEASURE") == manifest.get("version")


def test_pins_are_the_name_and_version_lines() -> None:
    text = "# NODE=1\nNODE=26.13.1\nlower=1\nUV=0.13.8\n"
    assert dict(pins_of(text)) == {"NODE": "26.13.1", "UV": "0.13.8"}


def test_the_checks_run_vulture_at_its_pin() -> None:
    pins = pins_of((STANDARDS / "tools.env").read_text(encoding="utf-8"))
    assert version("vulture") == required(pins, "VULTURE")
