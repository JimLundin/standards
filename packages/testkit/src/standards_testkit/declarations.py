from importlib import import_module
from pkgutil import iter_modules
lazy from collections.abc import Mapping
lazy from types import ModuleType

from checks.base.schema import Schema
from standards_runtime.collections import FrozenList, FrozenOrderedSet


def members(module: str) -> FrozenList[object]:
    found: Mapping[str, object] = vars(import_module(module))
    return FrozenList(found.values())


def package_members(package: ModuleType) -> FrozenList[object]:
    return FrozenList(
        value
        for module in iter_modules(package.__path__)
        for value in members(f"{package.__name__}.{module.name}")
    )


def declared_schemas(*packages: ModuleType) -> FrozenOrderedSet[Schema[object]]:
    return FrozenOrderedSet(
        value
        for package in packages
        for value in package_members(package)
        if isinstance(value, Schema)
    )
