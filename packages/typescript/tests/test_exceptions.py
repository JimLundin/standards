import pytest
from checks.base.values import required
from ordered.types import FrozenOrderedDict

from standards_typescript.rules.catalog import TYPESCRIPT_RULES

CATALOGS = FrozenOrderedDict({"typescript": TYPESCRIPT_RULES})


def test_a_known_rule_is_exceptable_and_an_unknown_one_is_not() -> None:
    assert TYPESCRIPT_RULES.exceptable("lint/eslint/no-bitwise")
    assert not TYPESCRIPT_RULES.exceptable("no-such-rule")


@pytest.mark.parametrize(
    ("language", "rule", "expected"),
    [
        ("typescript", "mutation", "mutation"),
        ("typescript", "flaky", ""),
        ("typescript", "shell", "shell"),
        ("typescript", "api", "api"),
        ("typescript", "unused", "unused"),
        ("typescript", "lint/typescript/no-floating-promises", "oxlint"),
        ("typescript", "lint/eslint/no-bitwise", "oxlint"),
        ("typescript", "lint/standards/no-module-state", "oxlint"),
        ("typescript", "lint/@nkzw/no-instanceof", "oxlint"),
        ("typescript", "lint/@scope/plugin/a-rule", "oxlint"),
        ("typescript", "lint/@/no-instanceof", ""),
        ("typescript", "lint/no-bitwise", ""),
        ("typescript", "typescript/no-floating-promises", ""),
        ("typescript", "purity:lodash", "purity"),
        ("typescript", "purity:@effect/platform-node/NodeRuntime", "purity"),
        ("typescript", "purity:", ""),
        ("typescript", "slop:schema-any", "slop"),
        ("typescript", "workflows/shellcheck", "workflows"),
    ],
)
def test_kind(language: str, rule: str, expected: str) -> None:
    assert required(CATALOGS, language).kind(rule) == expected
