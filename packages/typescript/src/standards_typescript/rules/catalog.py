import re
from typing import Final

from checks.base.catalog import RULE_FAMILY, Family, Rule, catalog
from checks.base.exceptions import SHELL, UNUSED

API: Final = "api"
UNUSED_MEMBERS: Final = "unused-members"

OXLINT_PLUGIN: Final = r"(?:@[\w-]+/[\w-]+|@[\w-]+|[\w-]+)"
OXLINT: Final = re.compile(rf"lint/({OXLINT_PLUGIN}/[\w-]+)")
MEMBER: Final = re.compile(rf"{UNUSED_MEMBERS}:[\w$]+\.\S+")
TYPESCRIPT_PURITY: Final = re.compile(
    r"purity:((?:@[\w.-]+/)?[\w.-]+(?:/[\w.-]+)*)"
)


def oxlint_rule(rule: str) -> str:
    found = OXLINT.fullmatch(rule)
    return found.group(1) if found else ""


TYPESCRIPT_RULES: Final = catalog(
    "typescript",
    (
        Rule(API, "A core module's public API takes and returns only data."),
        Rule(
            SHELL, "Shell functions stay simple and a small share of the code."
        ),
        Family("oxlint", "Code passes the standards' oxlint rules.", OXLINT),
        Family(
            "purity",
            "The core imports no module that performs effects.",
            TYPESCRIPT_PURITY,
        ),
        Rule(UNUSED, "No code is unused outside tests."),
        Family(
            UNUSED_MEMBERS,
            (
                "A public class member, interface property or exported"
                " object's property is used by code other than tests."
            ),
            MEMBER,
        ),
        RULE_FAMILY,
    ),
)
