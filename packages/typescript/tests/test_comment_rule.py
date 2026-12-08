lazy from collections.abc import Mapping

import pytest
from checks.base.values import required
from checks.rules.repository.policy import Policy
from ordered.types import FrozenList, FrozenOrderedDict
from standards_testkit.helpers import entry, lines

from standards_typescript.rules.drift import TYPESCRIPT
from tests.texts import policy_run as run

STD = "C:/standards"
CONFIGURATIONS = FrozenOrderedDict({"typescript": TYPESCRIPT})


RESHAPE = (
    "fix: name, type or restructure the code so it needs none,"
    " or, if it explains what we can't reshape, a `comment` exception with"
    " its reason"
)


def checked(language: str, texts: Mapping[str, str]) -> FrozenList[str]:
    files = FrozenList(path for path in texts if path != "exceptions.toml")
    found = run(Policy(required(CONFIGURATIONS, language), STD, files), texts)
    return lines(found)


def failed(*places: str, why: str = "comment") -> FrozenList[str]:
    return FrozenList((
        *(f"{place}: {why}; {RESHAPE}" for place in places),
        f"Found {len(places)} issues",
    ))


HEADER = "// SPDX-License-Identifier: MIT\n// Copyright 2026 Someone\n"


def test_a_biome_ignore_suppresses_nothing_so_it_is_reported_as_a_comment() -> (
    None
):
    text = "const a = 1;\n// biome-ignore lint: x\n"
    assert checked("typescript", {"a.ts": text}) == failed("a.ts:2")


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


@pytest.mark.parametrize(
    ("language", "file", "text", "why"),
    [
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
        ("typescript", "a.ts", 'const a = "// not a comment";\n'),
        ("typescript", "a.ts", "const a = `// not ${b} a comment`;\n"),
        ("typescript", "a.ts", "const a = /\\/\\/ not a comment/;\n"),
    ],
)
def test_a_comment_marker_inside_a_literal_passes(
    language: str, file: str, text: str
) -> None:
    assert checked(language, {file: text}) == ("All checks passed",)


@pytest.mark.parametrize(
    ("file", "text"), [("a.ts", HEADER + "const a = 1;\n")]
)
def test_a_licence_header_passes(file: str, text: str) -> None:
    language = {"rs": "rust", "ts": "typescript", "py": "python"}
    _, _, extension = file.rpartition(".")
    checks = checked(required(language, extension), {file: text})
    assert checks == ("All checks passed",)


@pytest.mark.parametrize(
    ("language", "file", "text", "marker", "tool"),
    [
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


def test_a_comment_exception_is_a_known_rule_in_every_language() -> None:
    for language, file in (("typescript", "a.ts"),):
        texts = {"exceptions.toml": entry(file, "comment"), file: "// x\n"}
        assert checked(language, texts) == ("All checks passed",)
