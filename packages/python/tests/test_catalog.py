import pytest
from checks.base.catalog import supported_kind
from checks.base.exceptions import SlopKey

from standards_python.rules.catalog import PYTHON_RULES, python_rule_is_known

SLOP = (SlopKey("bare-except"),)


@pytest.mark.parametrize(
    ("rule", "expected"),
    [
        ("STR001", True),
        ("STR002:Reader.read", True),
        ("STR003", False),
        ("slop:bare-except", True),
        ("slop:print-call", False),
        ("E501", True),
        ("shell", True),
    ],
)
def test_a_python_rule_is_known_by_its_code_or_its_slop_rule(
    rule: str, *, expected: bool
) -> None:
    assert python_rule_is_known(rule, SLOP) is expected


@pytest.mark.parametrize(
    ("rule", "expected"),
    [
        ("STR001", "structure"),
        ("STR003", ""),
        ("slop:bare-except", "slop"),
        ("slop:print-call", ""),
        ("IMM001", "immutability"),
        ("PUR003:os.environ", "purity"),
        ("E501", "ruff"),
        ("mutation", "mutation"),
    ],
)
def test_the_python_rules_name_the_kind_of_each_known_rule(
    rule: str, expected: str
) -> None:
    assert supported_kind(PYTHON_RULES, rule, SLOP) == expected
