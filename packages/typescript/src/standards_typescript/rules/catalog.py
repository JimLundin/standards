from re import compile as regex
from typing import Final

from checks.base.catalog import RULE_FAMILY, Family, Rule, catalog
from checks.base.exceptions import UNUSED

OXLINT_PLUGIN: Final = r"(?:@[\w-]+/[\w-]+|@[\w-]+|[\w-]+)"
OXLINT: Final = regex(rf"lint/({OXLINT_PLUGIN}/[\w-]+)")
TYPESCRIPT_PURITY: Final = regex(r"purity:((?:@[\w.-]+/)?[\w.-]+(?:/[\w.-]+)*)")


def oxlint_rule(rule: str) -> str:
    found = OXLINT.fullmatch(rule)
    return found.group(1) if found else ""


TYPESCRIPT_RULES: Final = catalog(
    "typescript",
    entries=(
        Family("oxlint", "Code passes the standards' oxlint rules.", OXLINT),
        Family(
            "purity",
            "The core imports no module that performs effects.",
            TYPESCRIPT_PURITY,
        ),
        Rule(UNUSED, "No code is unused outside tests."),
        RULE_FAMILY,
    ),
)
