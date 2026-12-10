from typing import Final

import pytest
from checks.base.catalog import validate
from checks.base.exceptions import Issue, RuleKey
from checks.base.values import required
from standards_runtime.collections import FrozenList, FrozenOrderedDict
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
    exceptions = load("".join(entry("src/a.py", rule=rule) for rule in rules))
    defined = (RuleKey(rule_id="for-range-len"),)
    issues = validate(
        PYTHON_RULES,
        exceptions=exceptions,
        files=("src/a.py",),
        attributes=(),
        defined=defined,
    )
    assert issues == (
        Issue(
            path="exceptions.toml (src/a.py, no-such-rule)",
            message="unknown rule for python; fix: name a rule the python checks print, or remove the entry",
        ),
        Issue(
            path="exceptions.toml (src/a.py, STR009)",
            message="unknown rule for python; fix: name a rule the python checks print, or remove the entry",
        ),
    )


def test_names_over_a_typescript_file_are_refused_with_the_fix() -> None:
    exceptions = load(entry("src/*", rule="unused") + 'names = ["f"]\n')
    issues = validate(
        PYTHON_RULES,
        exceptions=exceptions,
        files=("src/a.py", "src/b.ts"),
        attributes=(),
    )
    assert issues == (
        Issue(
            path="exceptions.toml (src/*, unused)",
            message=(
                "names items, which only Python's unused checks and knip's"
                " package.json checks read, and its path covers `src/b.ts`;"
                " fix: narrow the path to Python files or one package.json, or"
                " remove `names`"
            ),
        ),
    )


def test_an_entry_without_names_may_cover_several_manifests() -> None:
    exceptions = load(entry("*/package.json", rule="unused"))
    files = ("a/package.json", "b/package.json")
    assert not validate(
        PYTHON_RULES, exceptions=exceptions, files=files, attributes=()
    )


@pytest.mark.parametrize(
    ("language", "rule", "expected"),
    FrozenList((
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
    )),
)
def test_kind(language: str, rule: str, expected: str) -> None:
    assert required(CATALOGS, key=language).kind(rule) == expected
