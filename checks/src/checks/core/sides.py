from dataclasses import dataclass
from typing import Literal
lazy from collections.abc import Sequence

from ordered import FrozenList, FrozenOrderedDict

from checks.core.values import (
    Inputs,
    Outcome,
    Request,
    listing,
    matches,
    required,
)

type Side = Literal["sources", "tests"]
type Language = Literal["python", "rust", "typescript"]

SIDES: FrozenOrderedDict[str, Side] = FrozenOrderedDict({
    "sources": "sources",
    "tests": "tests",
})
OTHER: FrozenOrderedDict[Side, Side] = FrozenOrderedDict({
    "sources": "tests",
    "tests": "sources",
})
TYPESCRIPT_EXTENSIONS = FrozenList((
    "js",
    "mjs",
    "cjs",
    "jsx",
    "ts",
    "tsx",
    "mts",
    "cts",
))
TEST_FOLDERS = FrozenList(("**/test/**", "**/tests/**", "**/__tests__/**"))
PYTEST_MODULES = FrozenList(("**/test_*.py",))


@dataclass(frozen=True, slots=True)
class Files:
    files: FrozenList[str]
    tests: FrozenList[str]


LANGUAGES: FrozenOrderedDict[Language, Files] = FrozenOrderedDict({
    "python": Files(
        FrozenList(("**/*.py", "**/*.pyw")),
        PYTEST_MODULES + FrozenList(("**/conftest.py",)),
    ),
    "rust": Files(
        FrozenList(("**/*.rs",)), FrozenList(("**/tests.rs", "**/*_tests.rs"))
    ),
    "typescript": Files(
        FrozenList(f"**/*.{extension}" for extension in TYPESCRIPT_EXTENSIONS),
        FrozenList(("**/*.test.*", "**/*.spec.*")),
    ),
})


def tests_of(language: Language) -> FrozenList[str]:
    return TEST_FOLDERS + required(LANGUAGES, language).tests


def collected(path: str) -> bool:
    return any(matches(path, glob) for glob in PYTEST_MODULES)


def language_of(path: str) -> Language | None:
    return next(
        (
            language
            for language, files in LANGUAGES.items()
            if any(matches(path, glob) for glob in files.files)
        ),
        None,
    )


def side_of(path: str) -> Side | None:
    language = language_of(path)
    if language is None:
        return None
    if any(matches(path, glob) for glob in tests_of(language)):
        return "tests"
    return "sources"


def request(_: Sequence[str], _inputs: Inputs) -> Request:
    return Request(stdin=True)


def run(_: Sequence[str], inputs: Inputs) -> Outcome:
    return listing(
        FrozenList(
            f"{side}\t{path}"
            for path in inputs.stdin.splitlines()
            if (side := side_of(path))
        )
    )
