from checks.runtime import schemas
from standards_testkit.declarations import declared_schema_names
from std.collections import FrozenOrderedSet

import standards_rust.rules
from standards_rust.languages.rust import KINDS


def test_the_language_adds_every_schema_its_rules_declare() -> None:
    declared = declared_schema_names(standards_rust.rules)
    added = FrozenOrderedSet(KINDS) - FrozenOrderedSet(schemas.KINDS)
    assert sorted(declared) == sorted(added)
