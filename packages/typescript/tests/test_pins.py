from typing import TypedDict
lazy from collections.abc import Mapping
lazy from pathlib import Path

import pytest
from checks.base.schema import JsonValue
from checks.base.values import required
from checks.plan.units import pins_of
from standards_testkit.helpers import STANDARDS, decode_json

from standards_typescript.rules.config_data import json_table
from standards_typescript.rules.tool_lock import LOCKED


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
