import re
lazy from collections.abc import Container

from checks.base.catalog import Family, Rule, catalog
from checks.base.exceptions import (
    PURITY,
    SHELL,
    STRUCTURE_CODES,
    UNUSED,
    SlopKey,
    StructureKey,
    read_python_key,
)

IMMUTABILITY = re.compile(r"IMM\d{3}")
IDENTIFIER = r"[^\W\d]\w*"
STRUCTURE = re.compile(rf"STR\d{{3}}(?::{IDENTIFIER}(?:\.{IDENTIFIER})*)?")
SLOP = re.compile(r"slop:[\w-]+")
RUFF = re.compile(r"(?!STR|slop(?::|$)).*", re.DOTALL)


def python_rule_is_known(rule: str, slop: Container[SlopKey]) -> bool:
    match read_python_key(rule):
        case StructureKey(code=code):
            return code in STRUCTURE_CODES
        case SlopKey() as key:
            return key in slop
        case _:
            return True


PYTHON_RULES = catalog(
    "python",
    (
        Rule(
            SHELL, "Shell functions stay simple and a small share of the code."
        ),
        Family(
            "immutability", "Values are immutable once built.", IMMUTABILITY
        ),
        Family("purity", "The core performs no effects.", PURITY),
        Family(
            "structure",
            "A function and a file stay within their size.",
            STRUCTURE,
        ),
        Family("slop", "Code avoids the patterns the slop rules name.", SLOP),
        Rule(UNUSED, "No code is unused outside tests."),
        Family("ruff", "Code passes the standards' ruff rules.", RUFF),
    ),
    python_rule_is_known,
)
