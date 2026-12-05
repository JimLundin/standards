import ast

import pytest

from checks.rules.python.python_source import dotted


@pytest.mark.parametrize(
    ("text", "expected"),
    [("name", "name"), ("a.b.c", "a.b.c"), ("f().b", None), ("a[0].b", None)],
)
def test_dotted_names_only_plain_attribute_chains(
    text: str, expected: str | None
) -> None:
    assert dotted(ast.parse(text, mode="eval").body) == expected
