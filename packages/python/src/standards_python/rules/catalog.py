from re import compile as regex
from typing import Final
lazy from collections.abc import Container

from checks.base.catalog import RULE_FAMILY, Family, Rule, catalog
from checks.base.exceptions import (
    PURITY,
    STRUCTURE_CODES,
    UNUSED,
    RuleKey,
    StructureKey,
    read_python_key,
)

IMMUTABILITY: Final = regex(r"IMM\d{3}")
IDENTIFIER: Final = r"[^\W\d]\w*"
STRUCTURE: Final = regex(rf"STR\d{{3}}(?::{IDENTIFIER}(?:\.{IDENTIFIER})*)?")
RUFF: Final = regex(r"(?!STR)[A-Z]+[0-9]*")


def python_rule_is_known(rule: str, defined: Container[RuleKey]) -> bool:
    match read_python_key(rule):
        case StructureKey(code=code):
            return code in STRUCTURE_CODES
        case RuleKey() as key:
            return key in defined
        case _:
            return True


PYTHON_RULES: Final = catalog(
    "python",
    entries=(
        Family(
            "immutability", "Values are immutable once built.", IMMUTABILITY
        ),
        Family("purity", "The core performs no effects.", PURITY),
        Family(
            "structure",
            "A function and a file stay within their size.",
            STRUCTURE,
        ),
        Rule(UNUSED, "No code is unused outside tests."),
        RULE_FAMILY,
        Family("ruff", "Code passes the standards' ruff rules.", RUFF),
    ),
    known=python_rule_is_known,
)
