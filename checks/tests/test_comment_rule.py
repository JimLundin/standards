lazy from collections.abc import Mapping, Sequence

import pytest
from ordered.types import FrozenList

from checks.core.policy import request
from checks.core.policy import run as execute
from checks.core.values import required
from tests.helpers import entry, inputs, lines, ran
lazy from checks.core.values import Inputs, Outcome


def run(arguments: Sequence[str], given: Inputs) -> Outcome:
    return ran(request, execute, arguments, given)


STD = "C:/standards"
RESHAPE = (
    "fix: name, type or restructure the code so it needs none,"
    " or, if it explains what we can't reshape, a `comment` exception with"
    " its reason"
)


def checked(language: str, texts: Mapping[str, str]) -> FrozenList[str]:
    files = FrozenList(path for path in texts if path != "exceptions.toml")
    found = run((language, STD, *files), inputs(texts))
    return lines(found)


def failed(*places: str, why: str = "comment") -> FrozenList[str]:
    return FrozenList((
        *(f"{place}: {why}; {RESHAPE}" for place in places),
        f"Found {len(places)} issues",
    ))


@pytest.mark.parametrize(
    ("language", "file", "text", "why"),
    [
        ("python", "a.py", "x = 1\n# note\n", "comment"),
        ("python", "a.py", 'def f():\n    """Note."""\n', "docstring"),
        ("rust", "a.rs", "fn f() {}\n// note\n", "comment"),
        ("rust", "a.rs", "fn f() {}\n/* note */\n", "comment"),
        ("typescript", "a.ts", "const a = 1;\n// note\n", "comment"),
        ("typescript", "a.ts", "const a = 1;\n/** note */\n", "JSDoc comment"),
    ],
)
def test_a_comment_fails_by_file_and_line_with_the_fix(
    language: str, file: str, text: str, why: str
) -> None:
    assert checked(language, {file: text}) == failed(f"{file}:2", why=why)


@pytest.mark.parametrize(
    ("language", "file", "text"),
    [
        ("rust", "a.rs", 'const A: &str = "// not a comment";\n'),
        ("rust", "a.rs", 'const A: &str = r#"// not a comment"#;\n'),
        ("typescript", "a.ts", 'const a = "// not a comment";\n'),
        ("typescript", "a.ts", "const a = `// not ${b} a comment`;\n"),
        ("typescript", "a.ts", "const a = /\\/\\/ not a comment/;\n"),
    ],
)
def test_a_comment_marker_inside_a_literal_passes(
    language: str, file: str, text: str
) -> None:
    assert checked(language, {file: text}) == ("All checks passed",)


def test_a_rust_doc_comment_fails() -> None:
    text = "/// Public.\npub fn a() {}\n"
    assert checked("rust", {"src/lib.rs": text}) == failed(
        "src/lib.rs:1", why="doc comment"
    )


def test_an_inner_doc_comment_atop_a_library_root_fails() -> None:
    text = "//! The crate.\n\npub fn a() {}\n"
    assert checked("rust", {"src/lib.rs": text}) == failed(
        "src/lib.rs:1", why="doc comment"
    )


SAFE = (
    "fn f() {\n"
    "    // SAFETY: g has no preconditions\n"
    "    // beyond its signature.\n"
    "    unsafe { g() };\n"
    "    // SAFETY: g has no preconditions.\n"
    "    let x = unsafe { g() };\n"
    "    // SAFETY: g has no preconditions.\n"
    "    h(x);\n"
    "    // also\n"
    "    // SAFETY: g has no preconditions.\n"
    "    unsafe { g() };\n"
    "}\n"
)


def test_a_safety_comment_passes_only_directly_before_an_unsafe_block() -> None:
    assert checked("rust", {"a.rs": SAFE}) == failed(
        "a.rs:7", "a.rs:9", "a.rs:10"
    )


HEADER = "// SPDX-License-Identifier: MIT\n// Copyright 2026 Someone\n"


@pytest.mark.parametrize(
    ("file", "text"),
    [
        ("a.rs", HEADER + "fn f() {}\n"),
        ("a.ts", HEADER + "const a = 1;\n"),
        ("a.py", "#!/usr/bin/env python\n# Copyright 2026 Someone\nx = 1\n"),
    ],
)
def test_a_licence_header_passes(file: str, text: str) -> None:
    language = {"rs": "rust", "ts": "typescript", "py": "python"}
    _, _, extension = file.rpartition(".")
    checks = checked(required(language, extension), {file: text})
    assert checks == ("All checks passed",)


def test_a_licence_header_further_down_fails() -> None:
    text = "fn f() {}\n" + HEADER
    assert checked("rust", {"a.rs": text}) == failed("a.rs:2", "a.rs:3")


def test_a_licence_naming_comment_after_the_first_block_fails() -> None:
    text = "// note\n\n" + HEADER
    assert checked("rust", {"a.rs": text}) == failed(
        "a.rs:1", "a.rs:3", "a.rs:4"
    )


@pytest.mark.parametrize(
    ("language", "file", "text", "marker", "tool"),
    [
        ("python", "a.py", "x = 1  # noqa\n", "# noqa", "ruff"),
        (
            "typescript",
            "a.ts",
            "// eslint-disable\n",
            "// eslint-disable",
            "oxlint",
        ),
        (
            "typescript",
            "a.ts",
            "// oxlint-disable\n",
            "// oxlint-disable",
            "oxlint",
        ),
    ],
)
def test_a_suppression_is_reported_once_as_a_suppression(
    language: str, file: str, text: str, marker: str, tool: str
) -> None:
    assert checked(language, {file: text}) == (
        (
            f"{file}:1: `{marker}` silences {tool}; fix: change the code so"
            f" {tool} passes, or, if the rule can't apply, an exception for that"
            " rule with its reason"
        ),
        "Found 1 issues",
    )


def test_a_biome_ignore_suppresses_nothing_so_it_is_reported_as_a_comment() -> (
    None
):
    text = "const a = 1;\n// biome-ignore lint: x\n"
    assert checked("typescript", {"a.ts": text}) == failed("a.ts:2")


def test_a_comment_exception_passes_every_comment_of_its_path() -> None:
    texts = {
        "exceptions.toml": entry("src/*.py", "comment"),
        "src/a.py": '"""Doc."""\n# note\n',
        "b.py": "# note\n",
    }
    assert checked("python", texts) == failed("b.py:1")


def test_a_comment_exception_without_a_reason_fails() -> None:
    texts = {
        "exceptions.toml": entry("a.py", "comment", " "),
        "a.py": "x = 1\n",
    }
    assert checked("python", texts) == (
        (
            "exceptions.toml: exception 1 needs a path, a rule and a reason;"
            " fix: give it a non-empty `path`, `rule` and `reason`"
        ),
        "Found 1 issues",
    )


def test_a_comment_exception_is_a_known_rule_in_every_language() -> None:
    for language, file in (
        ("python", "a.py"),
        ("rust", "a.rs"),
        ("typescript", "a.ts"),
    ):
        texts = {"exceptions.toml": entry(file, "comment"), file: "// x\n"}
        assert checked(language, texts) == ("All checks passed",)


def test_a_licence_header_ends_at_the_first_line_holding_code() -> None:
    text = "# SPDX-License-Identifier: MIT\nimport os  # x\n"
    assert checked("python", {"a.py": text}) == failed("a.py:2")


def test_a_docstring_naming_copyright_is_no_licence_header() -> None:
    text = '"""Copyright 2026 Someone."""\n'
    assert checked("python", {"a.py": text}) == failed(
        "a.py:1", why="docstring"
    )


def test_an_attribute_inside_a_rust_comment_is_reported_once() -> None:
    text = "fn f() {}\n// #[allow(x)] was here\n"
    assert checked("rust", {"a.rs": text}) == failed("a.rs:2")


def test_an_attribute_inside_a_rust_string_is_not_reported() -> None:
    text = 'const A: &str = "#[allow(x)]";\n'
    assert checked("rust", {"a.rs": text}) == ("All checks passed",)


def test_a_python_type_comment_fails_naming_annotations() -> None:
    text = "def f(a):\n    # type: (int) -> None\n    return a\n"
    assert checked("python", {"a.py": text}) == (
        "a.py:2: type comment; fix: use an annotation",
        "Found 1 issues",
    )


DIRECTIVE = "triple-slash directive; fix: name it in `compilerOptions.types` in tsconfig.json"


def test_a_triple_slash_directive_fails_naming_compiler_options_types() -> None:
    text = '/// <reference types="x" />\nconst a = 1;\n'
    assert checked("typescript", {"a.ts": text}) == (
        f"a.ts:1: {DIRECTIVE}",
        "Found 1 issues",
    )


def hidden(place: str, tag: str) -> str:
    return (
        f"{place}: knip tag `{tag}` takes the code after it out of the"
        " dead-code checks; fix: remove it"
    )


@pytest.mark.parametrize("tag", ["@public", "@beta", "@alias", "@internal"])
def test_a_knip_tag_fails_even_under_a_comment_exception(tag: str) -> None:
    texts = {
        "exceptions.toml": entry("a.ts", "comment"),
        "a.ts": f"const a = 1;\n/** {tag} */\nexport const b = a;\n",
    }
    assert checked("typescript", texts) == (
        hidden("a.ts:2", tag),
        "Found 1 issues",
    )


def test_a_knip_tag_in_a_line_comment_fails() -> None:
    texts = {
        "exceptions.toml": entry("a.ts", "comment"),
        "a.ts": "// note\n// @internal\nexport const b = 1;\n",
    }
    assert checked("typescript", texts) == (
        hidden("a.ts:2", "@internal"),
        "Found 1 issues",
    )


def test_a_knip_tag_fails_beside_the_comment_it_sits_in() -> None:
    text = "/** @public */\nexport const b = 1;\n"
    assert checked("typescript", {"a.ts": text}) == (
        hidden("a.ts:1", "@public"),
        f"a.ts:1: JSDoc comment; {RESHAPE}",
        "Found 2 issues",
    )


@pytest.mark.parametrize(
    ("text", "exceptions"),
    [
        (
            "/** @publicly @param b */\nexport const b = 1;\n",
            entry("a.ts", "comment"),
        ),
        ('export const b = "@public";\n', ""),
    ],
    ids=["other-tag", "string"],
)
def test_text_that_is_no_knip_tag_passes(text: str, exceptions: str) -> None:
    texts = {"exceptions.toml": exceptions, "a.ts": text}
    assert checked("typescript", texts) == ("All checks passed",)


def test_a_knip_tag_outside_typescript_passes() -> None:
    texts = {"exceptions.toml": entry("a.py", "comment"), "a.py": "# @public\n"}
    assert checked("python", texts) == ("All checks passed",)
