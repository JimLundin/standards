import pytest
from ordered.types import FrozenList, FrozenOrderedDict

from checks.core.comments import Comment, comments, is_source, sources
from checks.core.exceptions import Issue
from checks.core.suppressions import suppressions
from checks.core.values import required
from tests.helpers import exceptions_of


def found(file: str, text: str) -> FrozenList[Comment]:
    return FrozenList(comments(file, text))


@pytest.mark.parametrize(
    ("language", "file", "expected"),
    [
        ("python", "a.py", True),
        ("python", "a.pyw", True),
        ("python", "a.pyi", False),
        ("rust", "a.rs", True),
        ("rust", "a.py", False),
        ("typescript", "a.ts", True),
        ("typescript", "a.tsx", True),
        ("typescript", "a.mts", True),
        ("typescript", "a.cts", True),
        ("typescript", "a.js", True),
        ("typescript", "a.jsx", True),
        ("typescript", "a.mjs", True),
        ("typescript", "a.json", False),
        ("go", "a.go", False),
    ],
)
def test_is_source(language: str, file: str, *, expected: bool) -> None:
    assert is_source(language, file) is expected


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


def test_rust_strings_hold_no_comments() -> None:
    text = (
        'let s = "// not a comment"; // real\n'
        'let r = r#"/* not a comment */"#; /* block */\n'
        "let c = '/'; let b = b\"// no\";\n"
    )
    assert found("a.rs", text) == (
        Comment(1, "line", "// real", precedes="let_declaration"),
        Comment(2, "block", "/* block */", precedes="let_declaration"),
    )


@pytest.mark.parametrize(
    "literal",
    [
        '"// not a comment"',
        "'/* not a comment */'",
        "`// not ${a} a comment */`",
        "/\\/\\/ not a comment/",
    ],
)
def test_typescript_literals_hold_no_comments(literal: str) -> None:
    text = f"const a = {literal}; // real\n"
    assert found("a.tsx", text) == (Comment(1, "line", "// real"),)


def test_typescript_comment_kinds() -> None:
    text = "/** Doc. */\nconst a = <div>{/* block */}</div>;\n/**/\n"
    assert found("a.tsx", text) == (
        Comment(1, "doc", "/** Doc. */"),
        Comment(2, "block", "/* block */"),
        Comment(3, "block", "/**/"),
    )


def test_a_lint_disable_inside_a_typescript_string_is_no_suppression() -> None:
    texts = FrozenOrderedDict({
        "a.ts": 'const a = "// eslint-disable";\n// eslint-disable\n'
    })
    assert tuple(
        suppressions(
            "typescript", sources("typescript", texts), exceptions_of(None)
        )
    ) == (
        Issue(
            "a.ts:2",
            (
                "`// eslint-disable` silences oxlint; fix: change the code so"
                " oxlint passes, or, if the rule can't apply, an exception for"
                " that rule with its reason"
            ),
        ),
    )


def test_a_typescript_type_assertion_is_no_comment() -> None:
    text = "const x = 1;\nconst n = <number>x; // real\nconst m = 2;\n"
    assert found("a.ts", text) == (Comment(2, "line", "// real"),)


def test_a_python_shebang_is_no_comment() -> None:
    assert found("a.py", "#!/usr/bin/env python\nx = 1  # c\n") == (
        Comment(2, "line", "# c"),
    )


def test_a_rust_comment_names_what_it_precedes() -> None:
    text = (
        "fn f() {\n"
        "    // SAFETY: one\n"
        "    // and two\n"
        "    unsafe { g() }\n"
        "    // SAFETY: three\n"
        "    let x = unsafe { g() };\n"
        "    /* SAFETY: four */\n"
        "    let y =\n"
        "        unsafe { g() };\n"
        "    // five\n"
        "    g();\n"
        "}\n"
    )
    assert FrozenList(
        (comment.line, comment.precedes) for comment in found("a.rs", text)
    ) == (
        (2, "unsafe_block"),
        (3, "unsafe_block"),
        (5, "unsafe_block"),
        (7, "let_declaration"),
        (10, "expression_statement"),
    )


def inline_modules(text: str) -> FrozenList[int]:
    return required(sources("rust", {"a.rs": text}), "a.rs").test_modules


@pytest.mark.parametrize(
    ("text", "line"),
    [
        ("#[cfg(test)]\n// c\n#[expect(x)]\nmod t {}\n", 4),
        ('#[cfg(all(test, feature = "y"))]\nmod t {}\n', 2),
        ("#[cfg(all(unix, all(test)))]\nmod t {}\n", 2),
        ("mod t {\n    #![cfg(test)]\n}\n", 1),
        ("mod outer {\n    #[cfg(test)]\n    mod t {}\n}\n", 3),
    ],
)
def test_a_test_only_module_with_a_body_is_inline(text: str, line: int) -> None:
    assert inline_modules(text) == (line,)


@pytest.mark.parametrize(
    "text",
    [
        "#[cfg(not(test))]\nmod t {}\n",
        "#[expect(test)]\nmod t {}\n",
        '#[cfg(any(test, feature = "y"))]\nmod t {}\n',
        '#[cfg(feature = "test")]\nmod t {}\n',
        "#[cfg(test)]\nmod t;\n",
        "#[cfg(test)]\nfn f() {}\nmod t {}\n",
        "mod t {\n    #[cfg(test)]\n    fn f() {}\n}\n",
    ],
)
def test_a_module_cfg_test_does_not_require_is_not_inline(text: str) -> None:
    assert inline_modules(text) == ()
