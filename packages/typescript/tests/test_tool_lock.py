from typing import Final
lazy from collections.abc import Mapping

import pytest
from checks.base.schema import EMPTY_MAPPING
from checks.base.values import required
from standards_runtime.collections import FrozenList, FrozenOrderedDict

from standards_typescript.rules.tool_lock import (
    LOCKED,
    LockedPackage,
    ToolsLock,
    lock_mismatch,
)

PINS: Final = FrozenOrderedDict(
    (name, f"1.{index}.0") for index, name in enumerate(LOCKED.values())
)
PINNED: Final = FrozenOrderedDict(
    (package, required(PINS, key=name)) for package, name in LOCKED.items()
)


def lock_at(
    declared: Mapping[str, str], resolved: Mapping[str, str]
) -> ToolsLock:
    root = FrozenOrderedDict({"": LockedPackage(dependencies=declared)})
    return ToolsLock(
        packages=root
        | FrozenOrderedDict({
            f"node_modules/{package}": LockedPackage(version=version)
            for package, version in resolved.items()
        })
    )


def without(package: str) -> Mapping[str, str]:
    return FrozenOrderedDict(
        (name, pin) for name, pin in PINNED.items() if name != package
    )


def test_a_lock_of_every_tool_at_its_pin_matches() -> None:
    assert lock_mismatch(lock_at(PINNED, PINNED), pins=PINS) is None


@pytest.mark.parametrize(("package", "name"), FrozenList(LOCKED.items()))
def test_each_tool_is_checked_against_its_own_pin(
    package: str, name: str
) -> None:
    pin = required(PINS, key=name)
    off = PINNED | FrozenOrderedDict({package: "9.9.9"})
    assert lock_mismatch(lock_at(off, PINNED), pins=PINS) == (
        f"locks {package} at 9.9.9 and {pin}, not {name}={pin}"
    )
    assert lock_mismatch(lock_at(PINNED, off), pins=PINS) == (
        f"locks {package} at {pin} and 9.9.9, not {name}={pin}"
    )


def test_a_tool_off_its_pin_on_both_sides_names_the_version_once() -> None:
    off = PINNED | FrozenOrderedDict({"knip": "9.9.9"})
    pin = required(PINS, key="KNIP")
    assert lock_mismatch(lock_at(off, off), pins=PINS) == (
        f"locks knip at 9.9.9, not KNIP={pin}"
    )


def test_the_first_tool_off_its_pin_is_named() -> None:
    off = PINNED | FrozenOrderedDict({"knip": "9.9.9", "typescript": "9.9.9"})
    pin = required(PINS, key="KNIP")
    assert lock_mismatch(lock_at(off, PINNED), pins=PINS) == (
        f"locks knip at 9.9.9 and {pin}, not KNIP={pin}"
    )


def test_a_tool_neither_declared_nor_resolved_is_locked_at_nothing() -> None:
    gone = without("oxfmt")
    pin = required(PINS, key="OXFMT")
    assert lock_mismatch(lock_at(gone, gone), pins=PINS) == (
        f"locks oxfmt at nothing, not OXFMT={pin}"
    )


def test_a_lock_without_a_root_or_its_dependencies_declares_nothing() -> None:
    (first, name), *_ = LOCKED.items()
    pin = required(PINS, key=name)
    expected = f"locks {first} at nothing and {pin}, not {name}={pin}"
    resolved = lock_at(EMPTY_MAPPING, PINNED).get("packages")
    rootless = FrozenOrderedDict(
        (path, package) for path, package in resolved.items() if path
    )
    assert lock_mismatch(ToolsLock(packages=rootless), pins=PINS) == expected
    bare = rootless | FrozenOrderedDict({"": LockedPackage(version="1.0.0")})
    assert lock_mismatch(ToolsLock(packages=bare), pins=PINS) == expected


def test_a_tool_without_a_pin_is_refused() -> None:
    pins = FrozenOrderedDict(
        (name, pin) for name, pin in PINS.items() if name != "OXLINT"
    )
    with pytest.raises(KeyError, match="OXLINT"):
        _ = lock_mismatch(lock_at(PINNED, PINNED), pins=pins)
