import pkgutil
from importlib import import_module
lazy from collections.abc import Mapping

from checks.base.schema import Schema
from checks.runtime import schemas
from ordered.types import FrozenList, FrozenOrderedSet

import standards_typescript.rules
from standards_typescript.gates.typescript import KINDS

PACKAGES = (standards_typescript.rules,)


def members(module: str) -> FrozenList[object]:
    found: Mapping[str, object] = vars(import_module(module))
    return FrozenList(found.values())


def declared_schemas() -> FrozenOrderedSet[Schema[object]]:
    return FrozenOrderedSet(
        value
        for package in PACKAGES
        for module in pkgutil.iter_modules(package.__path__)
        for value in members(f"{package.__name__}.{module.name}")
        if isinstance(value, Schema)
    )


def test_the_gate_adds_every_schema_its_rules_declare() -> None:
    declared = FrozenOrderedSet(
        schema
        for schema in declared_schemas()
        if schema.name not in schemas.KINDS
    )
    names = FrozenOrderedSet(schema.name for schema in declared)
    added = FrozenOrderedSet(KINDS) - FrozenOrderedSet(schemas.KINDS)
    assert sorted(names) == sorted(added)
    assert len(declared) == len(added)
