from importlib import import_module
from inspect import getmembers
from pkgutil import iter_modules
lazy from types import ModuleType

from checks.base.schema import Schema
from standards_runtime.collections import (
    FrozenList,
    FrozenOrderedDict,
    FrozenOrderedSet,
)


def members(module: str) -> FrozenList[object]:
    found = FrozenOrderedDict[str, object](getmembers(import_module(module)))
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
