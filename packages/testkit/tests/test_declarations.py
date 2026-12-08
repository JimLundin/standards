import checks.base
import checks.rules.repository
from checks.base.exceptions import EXCEPTION_DOCUMENT
from checks.base.schema import JSON_TABLE
from checks.rules.repository import workflows

from standards_testkit.declarations import declared_schemas, members


def test_a_module_s_members_are_the_values_it_binds() -> None:
    found = members("checks.rules.repository.workflows")
    assert workflows.run in found
    assert len(found) == len(vars(workflows))


def test_the_declared_schemas_are_those_the_packages_modules_bind() -> None:
    base = declared_schemas(checks.base)
    assert EXCEPTION_DOCUMENT in base
    assert JSON_TABLE in base
    both = declared_schemas(checks.base, checks.rules.repository)
    assert all(schema in both for schema in base)
    assert len(both) > len(base)
    assert not declared_schemas()
