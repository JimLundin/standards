from standards_testkit.cases import gaps, own

from standards_python.rules.catalog import PYTHON_RULES
from tests.cases import CASES


def test_every_rule_has_a_failing_and_a_passing_case() -> None:
    assert gaps(PYTHON_RULES, own(PYTHON_RULES), CASES) == ()
