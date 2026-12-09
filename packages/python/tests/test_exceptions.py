from typing import Final

import pytest
from checks.base.catalog import validate
from checks.base.exceptions import Issue, RuleKey
from checks.base.values import required
from ordered.types import FrozenOrderedDict
from standards_testkit.helpers import entry, load

from standards_python.rules.catalog import PYTHON_RULES

CATALOGS: Final = FrozenOrderedDict({"python": PYTHON_RULES})


def test_python_rules_validate_against_their_definitions() -> None:
    rules = (
        "for-range-len",
        "no-such-rule",
        "STR001",
        "STR002:Class.method",
        "STR009",
    )
    exceptions = load("".join(entry("src/a.py", rule) for rule in rules))
    defined = (RuleKey("for-range-len"),)
    issues = validate(PYTHON_RULES, exceptions, ("src/a.py",), (), defined)
    assert issues == (
        Issue(
            "exceptions.toml (src/a.py, no-such-rule)",
            "unknown rule for python; fix: name a rule the python checks print, or remove the entry",
        ),
        Issue(
            "exceptions.toml (src/a.py, STR009)",
            "unknown rule for python; fix: name a rule the python checks print, or remove the entry",
        ),
    )


def test_names_over_a_typescript_file_are_refused_with_the_fix() -> None:
    exceptions = load(entry("src/*", "unused") + 'names = ["f"]\n')
    issues = validate(PYTHON_RULES, exceptions, ("src/a.py", "src/b.ts"), ())
    assert issues == (
        Issue(
            "exceptions.toml (src/*, unused)",
            (
                "names items, which `unused` reads only in Python files and"
                " one package.json, and its path covers `src/b.ts`; fix:"
                " narrow the path to Python files or one package.json, or"
                " remove `names`"
            ),
        ),
    )


def test_names_on_a_rule_whose_findings_carry_no_item_are_refused() -> None:
    exceptions = load(
        entry("src/a.py", "E501")
        + 'names = ["f"]\n'
        + entry("src/a.py", "for-range-len")
        + 'names = ["f"]\n'
        + entry("src/a.py", "unused")
        + 'names = ["f"]\n'
    )
    defined = (RuleKey("for-range-len"),)
    issues = validate(PYTHON_RULES, exceptions, ("src/a.py",), (), defined)
    assert issues == (
        Issue(
            "exceptions.toml (src/a.py, E501)",
            (
                "names items, but only ast-grep rules and `unused` name the"
                " item of a finding; fix: remove `names`"
            ),
        ),
    )


def test_an_entry_without_names_may_cover_several_manifests() -> None:
    exceptions = load(entry("*/package.json", "unused"))
    files = ("a/package.json", "b/package.json")
    assert not validate(PYTHON_RULES, exceptions, files, ())


@pytest.mark.parametrize(
    ("language", "rule", "expected"),
    [
        ("python", "mutation", "mutation"),
        ("python", "flaky", ""),
        ("python", "std", "rules"),
        ("python", "drift:tool.ruff", "drift"),
        ("python", "IMM002", "immutability"),
        ("python", "IMM02", "ruff"),
        ("python", "PUR001", "purity"),
        ("python", "PUR001:attrs.x", "purity"),
        ("python", "PUR001:", ""),
        ("python", "unused", "unused"),
        ("python", "for-range-len", "rules"),
        ("python", "STR001", "structure"),
        ("python", "STR002", "structure"),
        ("python", "STR002:Class.method", "structure"),
        ("python", "STR002:", ""),
        ("python", "STR01", ""),
        ("python", "", ""),
        ("python", "bogus.rule", ""),
        ("python", "rules", "rules"),
        ("python", "STR002:C..method", ""),
        ("python", "simplify-boolean-expression", "rules"),
        ("python", "E501", "ruff"),
        ("python", "purity:lodash", ""),
        ("python", "workflows/shellcheck/SC2086", "workflows"),
        ("python", "workflows/Expression", ""),
    ],
)
def test_kind(language: str, rule: str, expected: str) -> None:
    assert required(CATALOGS, language).kind(rule) == expected
