import pytest
from checks.base.comments import Comment
from checks.rules.repository.policy import is_source
lazy from standards_runtime.ordered import FrozenList

from standards_python.rules.drift import PYTHON
from standards_python.rules.policy import parse


def found(file: str, text: str) -> FrozenList[Comment]:
    return parse(file, text=text).comments


@pytest.mark.parametrize(
    ("file", "expected"), [("a.py", True), ("a.pyw", True), ("a.pyi", False)]
)
def test_is_source(file: str, *, expected: bool) -> None:
    assert is_source(PYTHON, file=file) is expected


def test_python_comments_and_docstrings() -> None:
    text = (
        '"""Module."""\n'
        "x = '# not a comment'  # a comment\n"
        "class A:\n"
        "    '''Class.'''\n"
        "    async def f(self):\n"
        '        """Method."""\n'
        "        y = 1\n"
        '        "not a docstring"\n'
        "# last\n"
    )
    assert found("a.py", text) == (
        Comment(1, "docstring", '"""Module."""'),
        Comment(2, "line", "# a comment"),
        Comment(4, "docstring", "'''Class.'''"),
        Comment(6, "docstring", '"""Method."""'),
        Comment(9, "line", "# last"),
    )


def test_python_that_does_not_parse_has_no_docstrings() -> None:
    assert found("a.py", '"""Doc."""\nx = = 1\ny = 2  # c\n') == (
        Comment(3, "line", "# c"),
    )


def test_a_python_shebang_is_no_comment() -> None:
    assert found("a.py", "#!/usr/bin/env python\nx = 1  # c\n") == (
        Comment(2, "line", "# c"),
    )


def test_a_python_docstring_keeps_all_its_lines() -> None:
    assert found("a.py", '"""Doc.\n\nMore."""\n') == (
        Comment(1, "docstring", '"""Doc.\n\nMore."""'),
    )
