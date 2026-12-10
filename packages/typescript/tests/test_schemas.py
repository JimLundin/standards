from typing import Final

from checks.runtime import schemas
from standards_runtime.collections import FrozenOrderedSet
from standards_testkit.declarations import declared_schemas

import standards_typescript.rules
from standards_typescript.languages.typescript import KINDS

PACKAGES: Final = (standards_typescript.rules,)


def test_the_language_adds_every_schema_its_rules_declare() -> None:
    declared = FrozenOrderedSet(
        schema
        for schema in declared_schemas(*PACKAGES)
        if schema.name not in schemas.KINDS
    )
    names = FrozenOrderedSet(schema.name for schema in declared)
    added = FrozenOrderedSet(KINDS) - FrozenOrderedSet(schemas.KINDS)
    assert sorted(names) == sorted(added)
    assert len(declared) == len(added)
