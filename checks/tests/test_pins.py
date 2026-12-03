from importlib.metadata import version
from typing import TypedDict
lazy from collections.abc import Mapping
lazy from pathlib import Path

import pytest

from checks.core.config_data import json_table
from checks.core.package_json import PackageManifest
from checks.core.schema import JsonValue
from checks.core.units import pins_of
from checks.core.values import required
from tests.helpers import STANDARDS, parsed_json, parsed_toml


class PackageVersion(TypedDict):
    version: str


class ManifestVersion(TypedDict):
    package: PackageVersion


def test_rust_decisions_is_pinned_at_the_version_of_rust_measure() -> None:
    pins = pins_of((STANDARDS / "tools.env").read_text(encoding="utf-8"))
    manifest = parsed_toml(
        (STANDARDS / "rust/measure/Cargo.toml").read_text(encoding="utf-8"),
        ManifestVersion,
    )
    package = manifest.get("package")
    assert required(pins, "RUST_DECISIONS") == package.get("version")


def test_ts_measure_is_pinned_at_the_version_of_typescript_measure() -> None:
    pins = pins_of((STANDARDS / "tools.env").read_text(encoding="utf-8"))
    manifest = parsed_json(
        (STANDARDS / "typescript/measure/package.json").read_text(
            encoding="utf-8"
        ),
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
    return STANDARDS / "typescript" / path


@pytest.mark.parametrize(
    ("folder", "package", "pin"),
    [
        ("oxlint-install", "oxlint", "OXLINT"),
        ("oxlint-install", "oxlint-tsgolint", "OXLINT_TSGOLINT"),
        (
            "oxlint-install",
            "@cloudflare/oxlint-config",
            "CLOUDFLARE_OXLINT_CONFIG",
        ),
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
    lock = parsed_json(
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
    if folder == "oxlint-plugins":
        manifest = parsed_json(
            npm_file(f"{folder}/package.json").read_text(encoding="utf-8"),
            dict[str, JsonValue],
        )
        manifest_pins = json_table(manifest.get(group))
        assert manifest_pins.get(package) == expected, f"{folder} manifest"


def test_package_fragment_uses_the_tool_pins() -> None:
    pins = pins_of((STANDARDS / "tools.env").read_text(encoding="utf-8"))
    fragment = parsed_json(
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
