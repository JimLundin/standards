from typing import Final, TypedDict
lazy from collections.abc import Mapping

from checks.base.pins import PinName, Pins, version_of
from checks.base.schema import JsonValue
from standards_runtime.collections import FrozenOrderedDict

LOCKED: Final[FrozenOrderedDict[str, PinName]] = FrozenOrderedDict({
    "@cloudflare/oxlint-config": "CLOUDFLARE_OXLINT_CONFIG",
    "@effect/tsgo": "EFFECT_TSGO",
    "knip": "KNIP",
    "oxfmt": "OXFMT",
    "oxlint": "OXLINT",
    "oxlint-tsgolint": "OXLINT_TSGOLINT",
    "typescript": "TYPESCRIPT",
})


class LockedPackage(TypedDict, total=False, extra_items=JsonValue):
    version: str
    dependencies: Mapping[str, str]


class ToolsLock(TypedDict, extra_items=JsonValue):
    packages: Mapping[str, LockedPackage]


def lock_mismatch(lock: ToolsLock, *, pins: Pins) -> str | None:
    packages = lock.get("packages")
    root = packages.get("", LockedPackage())
    declared = root.get("dependencies", {})
    for package, name in LOCKED.items():
        pin = version_of(pins, pin=name)
        resolved = packages.get(f"node_modules/{package}", LockedPackage())
        found = (declared.get(package), resolved.get("version"))
        if found != (pin, pin):
            locked = " and ".join(
                dict.fromkeys(version or "nothing" for version in found)
            )
            return f"locks {package} at {locked}, not {name}={pin}"
    return None
