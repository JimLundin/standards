from typing import Final, Literal, final

from standards_runtime.collections import FrozenList, FrozenOrderedDict
from standards_runtime.records import record

from checks.base.values import matches, required

type Side = Literal["sources", "tests"]
type Language = Literal["python", "rust", "typescript"]

SIDES: Final[FrozenOrderedDict[str, Side]] = FrozenOrderedDict({
    "sources": "sources",
    "tests": "tests",
})
OTHER: Final[FrozenOrderedDict[Side, Side]] = FrozenOrderedDict({
    "sources": "tests",
    "tests": "sources",
})
TYPESCRIPT_EXTENSIONS: Final = FrozenList((
    "js",
    "mjs",
    "cjs",
    "jsx",
    "ts",
    "tsx",
    "mts",
    "cts",
))
TEST_FOLDERS: Final = FrozenList((
    "**/test/**",
    "**/tests/**",
    "**/__tests__/**",
))
PYTEST_MODULES: Final = FrozenList(("**/test_*.py",))


@final
@record
class Files:
    files: FrozenList[str]
    tests: FrozenList[str]


LANGUAGES: Final[FrozenOrderedDict[Language, Files]] = FrozenOrderedDict({
    "python": Files(
        files=FrozenList(("**/*.py", "**/*.pyw")),
        tests=PYTEST_MODULES + FrozenList(("**/conftest.py",)),
    ),
    "rust": Files(
        files=FrozenList(("**/*.rs",)),
        tests=FrozenList(("**/tests.rs", "**/*_tests.rs")),
    ),
    "typescript": Files(
        files=FrozenList(
            f"**/*.{extension}" for extension in TYPESCRIPT_EXTENSIONS
        ),
        tests=FrozenList(("**/*.test.*", "**/*.spec.*")),
    ),
})


def tests_of(language: Language) -> FrozenList[str]:
    return TEST_FOLDERS + required(LANGUAGES, key=language).tests


def collected(path: str) -> bool:
    return any(matches(path, glob=glob) for glob in PYTEST_MODULES)


def language_of(path: str) -> Language | None:
    return next(
        (
            language
            for language, files in LANGUAGES.items()
            if any(matches(path, glob=glob) for glob in files.files)
        ),
        None,
    )


def side_of(path: str) -> Side | None:
    language = language_of(path)
    if language is None:
        return None
    if any(matches(path, glob=glob) for glob in tests_of(language)):
        return "tests"
    return "sources"
