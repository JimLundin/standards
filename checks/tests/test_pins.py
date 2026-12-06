from importlib.metadata import version
from typing import TypedDict
lazy from collections.abc import Mapping
lazy from pathlib import Path

import pytest
from standards_testkit.helpers import STANDARDS, decode_json, decode_toml
from standards_typescript.rules.config_data import json_table
from standards_typescript.rules.tool_lock import LOCKED

from checks.base.package_json import PackageManifest
from checks.base.schema import JsonValue
from checks.base.values import required
from checks.plan.units import pins_of


class PackageVersion(TypedDict):
    version: str


class ManifestVersion(TypedDict):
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


def test_the_checks_run_vulture_at_its_pin() -> None:
    pins = pins_of((STANDARDS / "tools.env").read_text(encoding="utf-8"))
    assert version("vulture") == required(pins, "VULTURE")


class NpmLock(TypedDict):
    packages: Mapping[str, Mapping[str, JsonValue]]


def npm_file(path: str) -> Path:
    return STANDARDS / "packages/typescript/config" / path


@pytest.mark.parametrize(
    ("folder", "package", "pin"),
    [
        *(("tools", package, pin) for package, pin in LOCKED.items()),
        ("oxlint-plugins", "oxlint", "OXLINT"),
        ("oxlint-plugins", "@oxlint/plugins", "OXLINT"),
        ("oxlint-plugins", "@stryker-mutator/core", "STRYKER"),
    ],
)
def test_npm_install_uses_the_tool_pin(
    folder: str, package: str, pin: str
) -> None:
    pins = pins_of((STANDARDS / "tools.env").read_text(encoding="utf-8"))
    expected = required(pins, pin)
    lock = decode_json(
        npm_file(f"{folder}/package-lock.json").read_text(encoding="utf-8"),
        NpmLock,
    )
    packages = lock.get("packages")
    root = required(packages, "")
    group = "devDependencies" if folder == "oxlint-plugins" else "dependencies"
    declared = json_table(root.get(group))
    assert declared.get(package) == expected, f"{folder} lock declaration"
    assert (
        required(packages, f"node_modules/{package}").get("version") == expected
    ), f"{folder} lock resolution"
    manifest = decode_json(
        npm_file(f"{folder}/package.json").read_text(encoding="utf-8"),
        dict[str, JsonValue],
    )
    manifest_pins = json_table(manifest.get(group))
    assert manifest_pins.get(package) == expected, f"{folder} manifest"


def test_package_fragment_uses_the_tool_pins() -> None:
    pins = pins_of((STANDARDS / "tools.env").read_text(encoding="utf-8"))
    fragment = decode_json(
        npm_file("package.fragment.json").read_text(encoding="utf-8"),
        dict[str, JsonValue],
    )
    assert fragment.get("dependencies") == {"effect": required(pins, "EFFECT")}
    assert fragment.get("devDependencies") == {
        "@effect/vitest": required(pins, "EFFECT"),
        "@stryker-mutator/core": required(pins, "STRYKER"),
        "@stryker-mutator/vitest-runner": required(pins, "STRYKER"),
        "@vitest/coverage-v8": required(pins, "VITEST"),
        "knip": required(pins, "KNIP"),
        "typescript": required(pins, "TYPESCRIPT"),
        "vitest": required(pins, "VITEST"),
    }
