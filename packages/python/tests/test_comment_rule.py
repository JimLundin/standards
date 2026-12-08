lazy from collections.abc import Mapping

import pytest
from checks.base.values import required
from checks.rules.repository.policy import Policy
from ordered.types import FrozenList, FrozenOrderedDict
from standards_testkit.helpers import entry, lines

from standards_python.gates.python import STANDARD_POLICY
from tests.texts import policy_run as run

STD = "C:/standards"
CONFIGURATIONS = FrozenOrderedDict({"python": STANDARD_POLICY.configuration})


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


def test_a_licence_header_ends_at_the_first_line_holding_code() -> None:
    text = "# SPDX-License-Identifier: MIT\nimport os  # x\n"
    assert checked("python", {"a.py": text}) == failed("a.py:2")


def test_a_docstring_naming_copyright_is_no_licence_header() -> None:
    text = '"""Copyright 2026 Someone."""\n'
    assert checked("python", {"a.py": text}) == failed(
        "a.py:1", why="docstring"
    )


def test_a_python_type_comment_fails_naming_annotations() -> None:
    text = "def f(a):\n    # type: (int) -> None\n    return a\n"
    assert checked("python", {"a.py": text}) == (
        "a.py:2: type comment; fix: use an annotation",
        "Found 1 issues",
    )


def test_a_knip_tag_outside_typescript_passes() -> None:
    texts = {"exceptions.toml": entry("a.py", "comment"), "a.py": "# @public\n"}
    assert checked("python", texts) == ("All checks passed",)


@pytest.mark.parametrize(
    ("language", "file", "text", "why"),
    [
        ("python", "a.py", "x = 1\n# note\n", "comment"),
        ("python", "a.py", 'def f():\n    """Note."""\n', "docstring"),
    ],
)
def test_a_comment_fails_by_file_and_line_with_the_fix(
    language: str, file: str, text: str, why: str
) -> None:
    assert checked(language, {file: text}) == failed(f"{file}:2", why=why)


@pytest.mark.parametrize(
    ("file", "text"),
    [("a.py", "#!/usr/bin/env python\n# Copyright 2026 Someone\nx = 1\n")],
)
def test_a_licence_header_passes(file: str, text: str) -> None:
    language = {"rs": "rust", "ts": "typescript", "py": "python"}
    _, _, extension = file.rpartition(".")
    checks = checked(required(language, extension), {file: text})
    assert checks == ("All checks passed",)


@pytest.mark.parametrize(
    ("language", "file", "text", "marker", "tool"),
    [("python", "a.py", "x = 1  # noqa\n", "# noqa", "ruff")],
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
    for language, file in (("python", "a.py"),):
        texts = {"exceptions.toml": entry(file, "comment"), file: "// x\n"}
        assert checked(language, texts) == ("All checks passed",)
