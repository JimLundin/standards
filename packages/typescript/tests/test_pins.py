from typing import TypedDict
lazy from collections.abc import Mapping
lazy from pathlib import Path

import pytest
from checks.base.schema import JsonValue
from checks.base.values import required
from checks.plan.units import pins_of
from standards_runtime.collections import FrozenOrderedDict
from standards_testkit.helpers import STANDARDS, decode_json

from standards_typescript.rules.config_data import json_table
from standards_typescript.rules.tool_lock import LOCKED


class NpmLock(TypedDict, extra_items=JsonValue):
    packages: Mapping[str, Mapping[str, JsonValue]]


def npm_file(path: str) -> Path:
    return STANDARDS / "packages/typescript/config" / path


@pytest.mark.parametrize(("package", "pin"), LOCKED.items())
def test_npm_install_uses_the_tool_pin(package: str, pin: str) -> None:
    pins = pins_of((STANDARDS / "tools.env").read_text(encoding="utf-8"))
    expected = required(pins, key=pin)
    lock = decode_json(
        npm_file("tools/package-lock.json").read_text(encoding="utf-8"),
        schema=NpmLock,
    )
    packages = lock.get("packages")
    declared = json_table(required(packages, key="").get("dependencies"))
    assert declared.get(package) == expected, "lock declaration"
    assert (
        required(packages, key=f"node_modules/{package}").get("version")
        == expected
    ), "lock resolution"
    manifest = decode_json(
        npm_file("tools/package.json").read_text(encoding="utf-8"),
        schema=dict[str, JsonValue],
    )
    manifest_pins = json_table(manifest.get("dependencies"))
    assert manifest_pins.get(package) == expected, "manifest"


def test_package_fragment_uses_the_tool_pins() -> None:
    pins = pins_of((STANDARDS / "tools.env").read_text(encoding="utf-8"))
    fragment = decode_json(
        npm_file("package.fragment.json").read_text(encoding="utf-8"),
        schema=dict[str, JsonValue],
    )
    assert fragment.get("dependencies") == FrozenOrderedDict({
        "effect": required(pins, key="EFFECT")
    })
    assert fragment.get("devDependencies") == FrozenOrderedDict({
        "@effect/vitest": required(pins, key="EFFECT"),
        "@stryker-mutator/core": required(pins, key="STRYKER"),
        "@stryker-mutator/vitest-runner": required(pins, key="STRYKER"),
        "@vitest/coverage-v8": required(pins, key="VITEST"),
        "knip": required(pins, key="KNIP"),
        "typescript": required(pins, key="TYPESCRIPT"),
        "vitest": required(pins, key="VITEST"),
    })
